
import configparser, os, posixpath, re, regex, random, collections, sys, glob, copy, hashlib
from ptxprint.texmodel import TexModel, Borders, _periphids
from ptxprint.modelmap import ModelMap, ImportCategories
from ptxprint.ptsettings import ParatextSettings
from ptxprint.project import Project, ProjectList
from ptxprint.font import TTFont, cachepath, cacheremovepath, FontRef, getfontcache, writefontsconf
from ptxprint.utils import _, refKey, universalopen, local2globalhdr, chgsHeader, \
                            global2localhdr, asfloat, allbooks, books, bookcodes, chaps, f2s, pycodedir, Path, \
                            get_gitver, getcaller, runChanges, coltoonemax, nonScriptureBooks, saferelpath, \
                            zipopentext, xdvigetfonts, calledme, parseBookList, coverSeparator
from ptxprint.usxutils import UsfmCollection, Usfm, Sheets, simple_parse, merge_sty, out_sty
from ptxprint.module import Module
from ptxprint.piclist import Piclist, PicChecks, picCode, copyrightKey
from ptxprint.styleditor import StyleEditor
from ptxprint.xrefs import StrongsXrefs
from usfmtc.reference import RefList, RefRange, Ref
from ptxprint.texpert import TeXpert
from ptxprint.hyphen import Hyphenation
from ptxprint.xdv.getfiles import procxdv
from ptxprint.adjlist import AdjList
from ptxprint.polyglot import PolyglotConfig
from ptxprint.version import VersionStr, GitVersionStr, ConfigVersion
from ptxprint.report import Report
import ptxprint.pdfrw.errors
from configparser import NoSectionError, NoOptionError, _UNSET
import pathlib, posixpath
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
from io import StringIO, BytesIO
from shutil import rmtree
import datetime, time
import json, logging, hashlib
from shutil import copyfile, copytree, move
from difflib import Differ
from base64 import b64encode, b64decode
from typing import Dict, Optional

logger = logging.getLogger(__name__)


pdfre = re.compile(r".+[\\/](.+\.pdf)")

gitdir = os.path.join(os.path.dirname(__file__), '..', '..', '..', '.git')
if os.path.exists(gitdir):
    GitVersionStr = get_gitver(gitdir=gitdir, version=VersionStr)

FontModelMap = {
    "fontregular": ("bl_fontR", None),
    "fontbold":    ("bl_fontB", None),
    "fontitalic":  ("bl_fontI", None),
    "fontbolditalic": ("bl_fontBI", None),
    "fontextraregular": ("bl_fontExtraR", None)
}

posparms = ["alt", "src", "size", "pgpos", "copy", "caption", "ref", "x-xetex", "mirror", "scale"]
pos3parms = ["src", "size", "pgpos", "ref", "copy", "alt", "x-xetex", "mirror", "scale"]

_gladedefaults = None
_gladebounds = {}       # spin button: (lower, upper)
def gladeDefaults():
    """ The values the UI's controls start with, from the glade file, for those in the ModelMap.
        Headless, they stand in for settings a config doesn't have, as the controls do in the UI. """
    global _gladedefaults
    if _gladedefaults is not None:
        return _gladedefaults
    _gladedefaults = {}
    try:
        import xml.etree.ElementTree as et
        root = et.parse(os.path.join(os.path.dirname(__file__), "ptxprint.glade")).getroot()
    except (OSError, et.ParseError) as e:
        logger.warning(f"Can't read UI defaults: {e}")
        return _gladedefaults
    objs = {o.get("id"): o for o in root.iter("object") if o.get("id")}
    def prop(o, name, default=None):
        for p in o.findall("property"):
            if p.get("name") == name:
                return p.text
        return default
    widgets = {v.widget for v in ModelMap.values() if v.widget}
    radios = {}
    for wid, o in objs.items():
        if wid.startswith("r_") and wid.count("_") > 1:
            (_, grp, val) = wid.split("_", 2)
            if "r_"+grp in widgets and (prop(o, "active") == "True" or prop(o, "group") is None):
                radios.setdefault("r_"+grp, []).append((prop(o, "active") == "True", val))
    for k, v in radios.items():
        _gladedefaults[k] = max(v, key=lambda x:x[0])[1]
    for w in widgets:
        o = objs.get(w)
        if o is None:
            continue
        if w.startswith("c_"):
            _gladedefaults[w] = prop(o, "active") == "True"
        elif w.startswith("s_"):
            adj = objs.get(prop(o, "adjustment"))
            if adj is None:
                continue
            try:
                _gladedefaults[w] = f2s(float(prop(adj, "value", 0)))
                _gladebounds[w] = (float(prop(adj, "lower", "-inf")), float(prop(adj, "upper", "inf")))
            except (TypeError, ValueError):
                pass
        elif w.startswith("fcb_"):
            val = prop(o, "active-id")
            if prop(o, "model") in objs:
                # As GTK does, ignore an active-id that isn't in the model and fall back to active
                col = int(prop(o, "id-column", 0))
                ids = [([c.text for c in r.findall("col") if int(c.get("id")) == col] or [None])[0]
                            for r in objs[prop(o, "model")].iter("row")]
                if val not in ids:
                    try:
                        val = ids[int(prop(o, "active"))]
                    except (IndexError, ValueError, TypeError):
                        val = None
            if val is not None:
                _gladedefaults[w] = val
        elif w.startswith("t_"):
            _gladedefaults[w] = prop(o, "text", "")
        elif w.startswith("col_"):
            val = prop(o, "rgba")
            if val is not None:
                _gladedefaults[w] = val
    return _gladedefaults

_outputPDFtypes = {"Screen" : "", "Digital" : "RGB", "Transparent" : "CMYK-Transparent", "CMYK" : "CMYK", "Gray" : "BW", "Spot" : "Spot"}

def doError(txt, secondary=None, **kw):
    print(txt)
    logger.error(txt)
    if secondary is not None:
        print(secondary)
        logger.error(secondary)

def _deepupdate(base, updates):
    for k, v in updates.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deepupdate(base[k], v)
        else:
            base[k] = v

class ViewModel:
    _attributes = {
        # modelname: (attribute, isMultiple, label)
        # "project/importPDFsettings":("importPDFsettings", False, None),
        "project/frontincludes":    ("FrontPDFs", True, "lb_inclFrontMatter"),
        "project/backincludes":     ("BackPDFs", True, "lb_inclBackMatter"),
        "project/selectscript":     ("customScript", False, "btn_selectScript"),
        "project/selectxrfile":     ("customXRfile", False, "btn_customXrFile"),
        "project/modulefile":       ("moduleFile", False, "lb_bibleModule"),
        "paper/watermarkpdf":       ("watermarks", False, "lb_applyWatermark"),
        "fancy/pageborderpdf":      ("pageborder", False, "lb_inclPageBorder"),
        "fancy/sectionheaderpdf":   ("sectionheader", False, "lb_inclSectionHeader"),
        "fancy/endofbookpdf":       ("endofbook", False, "lb_inclEndOfBook"),
        "fancy/versedecoratorpdf":  ("versedecorator", False, "lb_inclVerseDecorator"),
        "document/diffPDF":         ("diffPDF", False, "lb_diffPDF"),
        "document/customfigfolder": ("customFigFolder", False, "lb_selectFigureFolder"),
        "import/impsourcepdf":      ("impSourcePDF", False, "lb_impSource_pdf"),
        "import/imptgtfolder":      ("impTargetFolder", False, "lb_tgtFolder"),
        "covergen/imagefile":       ("coverImage", False, "lb_coverImageFilename"),
        "document/customoutputfolder": ("customOutputFolder", False, None)
    }
    _settingmappings = {
        "notes/xrcallers": "crossrefs",
        "notes/fncallers": "footnotes"
    }
        # "document/diglotsecprj": "updateDiglotConfigList",
    _activekeys = {
        "import/project":        "updateimpProjectConfigList"
    }
    _nonresetcontrols = ["r_book", "r_book_multiple", "ecb_book", "ecb_booklist",
                       "t_chapfrom", "t_chapto", "btn_chooseBibleModule", "+uiChangeLevel"]

    _picFields = {
        "Captions": ('caption', 'captionR', 'ref'),
        "SizePosn": ('size', 'pgpos', 'scale', 'mirror', 'x-xetex'),
        "Copyright": ('copy', ),
    }

    def __init__(self, prjtree, userconfig, scriptsdir, args=None, odir=None):
        self.prjTree = prjtree
        self.project = None
        self.cfgid = None
        self.userconfig = userconfig        # user level .config
        self.scriptsdir = scriptsdir
        self.args = args
        # --readonly: print, but leave everything the project shares (config, styles, picture and
        # adjust lists) exactly as it is on disk
        self.readOnly = bool(getattr(args, 'readonly', False))
        self.styleSheetDir = None       # where this print's ptxprint.sty is, if not in the config's folder
        # importPDFsettings  (removed from list below)
        for v in ("""ptsettings FrontPDFs BackPDFs diffPDF customScript customXRfile 
                     moduleFile DBLfile watermarks pageborder sectionheader endofbook versedecorator 
                     customFigFolder customOutputFolder impSourcePDF impTargetFolder coverImage
                     prjid usfms picinfos bookrefs""").split():
            setattr(self, v, None)
        self.polyglots = {}
        self.diglotViews = {}
        self.digbasepics = {}
        self.digSuffix = ""
        self.isDiglot = False
        self.isDisplay = False
        self.isChanged = False
        self.tempFiles = []
        self.picChecksView = PicChecks(self)
        self.loadingConfig = False
        self.styleEditor = StyleEditor(self, basepath=os.path.join(self.scriptsdir, "usfm_sb.sty"))
        self.adjlists = {}
        self.triggervcs = False
        self.copyrightInfo = None
        self.pubvars = {}
        self.pubvars_publishable = {}
        self.publications = {}          # dict per pubid
        self.strongsvars = {}
        self.font2baselineRatio = 1.
        self.docreatediff = False
        self.strongs = None
        self.artpgs = None
        self.spine = 0
        self.periphs = {}
        self.hyphenation = None
        self.report = Report(collect=False)    # one per view: a logging handler each would repeat every line
        self.zf = None

        # private to this implementation
        self.dict = dict(gladeDefaults())
        self.dict.update(TeXpert.defaults())    # not in the glade file: built in code


    def __eq__(self, other):
        if self.project is None or other.project is None:
            return False
        if self.cfgid != other.cfgid:
            return False
        return self.project == other.project

    def setup_ini(self):
        self.setDate()
        self.report.clear()

    def setDate(self):
        t = datetime.datetime.now().astimezone()     # the offset in effect now (DST or not)
        offmins = int(t.utcoffset().total_seconds()) // 60
        if offmins == 0:
            tzstr = "Z"
        else:
            tzstr = "{0}{1:02}'{2:02}'".format("+" if offmins > 0 else "-", abs(offmins) // 60, abs(offmins) % 60)
        self.set("_pdfdate", t.strftime("%Y%m%d%H%M%S")+tzstr, skipmissing=True)
        self.set("_date", t.strftime("%Y-%m-%d %H:%M:%S ")+tzstr, skipmissing=True)
        self.set("_xmpdate", t.strftime("%Y-%m-%dT%H:%M:%S")+tzstr.replace("'", ":").rstrip(":"), skipmissing=True)

    def doError(self, txt, secondary=None, **kw):
        print(txt)
        if secondary is not None:
            print(secondary)

    def doStatus(self, txt="", warning=False):
        if txt:
            print("Status: ", txt)

    def waitThread(self, thread):
        thread.wait()

    def setPrintBtnStatus(self, idnty, txt=""):
        self.doStatus(txt)

    def onIdle(self, fn, *args, **kw):
        fn(*args, **kw)
        
    def msgQuestion(self, q1, q2, default=False):
        print("Answering \"no\" to: " + q1)
        print(q2)
        return default

    def resetToInitValues(self, updatebklist=True):
        if self.ptsettings is not None and self.ptsettings.dir == "right":
            self.set("fcb_textDirection", "rtl")

    def parse_fontname(self, font):
        m = re.match(r"^(.*?)(\d+(?:\.\d+?)?)$", font)
        if m:
            return [m.group(1), int(m.group(2))]
        else:
            return [font, 0]

    def changed(self, val=True):
        # if val != self.isChanged:
            # print(val, calledme(2))
        self.isChanged = val

    def get(self, wid, default=None, sub=-1, asstr=False, skipmissing=False):
        if sub >= 0:
            wid += "[" + str(sub) + "]"
        return self.dict.get(wid, default)

    def set(self, wid, value, sub=-1, skipmissing=False, mod=True):
        if sub >= 0:
            wid += "[" + str(sub) + "]"
        if wid.startswith("s_"):
            value = float(value)
            if wid in _gladebounds:     # clamp as the UI's spin button does
                value = min(max(value, _gladebounds[wid][0]), _gladebounds[wid][1])
            self.dict[wid] = f2s(value)
            return
        elif wid.startswith("r_"):
            bits = wid.split("_")[1:]
            if len(bits) > 1 and value:
                value = bits[1]
                wid = "r_"+bits[0]
        self.dict[wid] = value

    def getvar(self, k, default="", dest=None):
        if dest is None:
            return self.pubvars.get(k, default)
        elif dest == "strongs":
            return self.strongsvars.get(k, default)

    def setvar(self, k, v, dest=None, editable=True, colour=None, **kw):
        if dest is None:
            self.pubvars[k] = v
        elif dest == "strongs":
            self.strongsvars[k] = v

    def allvars(self, dest=None):
        if dest is None:
            return [k for k in self.pubvars.keys() if not k.startswith("__")]
        elif dest == "strongs":
            return self.strongsvars.keys()

    def clearvars(self):
        self.pubvars = {}

    def paintLock(self, wid, lock, editableOverride):
        pass

    def baseTeXPDFnames(self, bks=None, diff=False):
        components = {}
        if bks is None:
            bks = self.getBooks(files=True)
        if not len(bks):
            return [""]
        elif len(bks) > 1:
            components['bks'] = "{}-{}".format(bks[0], bks[-1])
        elif len(bks) and bks[0] is not None and len(bks[0]) and '.' in bks[0]:
            components['bks'] = os.path.splitext(os.path.basename(bks[0]))[0]
        elif len(bks):
            components['bks'] = bks[0]
        else:
            components['bks'] = ""
        cfgname = self.cfgid
        if cfgname is None:
            cfgname = ""
        else:
            cfgname = "_" + cfgname
        components['config'] = cfgname
        components['prjid'] = self.project.prjid
        fname = "{prjid}{config}_{bks}_ptxp".format(**components)
            
        if diff:
            return [fname, fname+"_diff"]
        else:
            return [fname]

    def getPDFname(self, bks=None, noext=False):
        bases = self.baseTeXPDFnames(bks=bks)
        if bases is None or not len(bases):
            return ""
        base = bases[0]
        pdfext = _outputPDFtypes.get(self.get("fcb_outputFormat", "")) or ""
        res = base + ("_"+pdfext if not noext and pdfext != "" else "") + ".pdf"
        return res
        
    def _bookrefsBooks(self, bl, local):
        res = []
        if not local:
            self.bookrefs = bl
        for r in bl:
            if not len(res) or r.first.book != res[-1]:
                res.append(r.first.book)
        return res

    def getBooks(self, scope=None, files=False, local=False, errors=False):
        if self.project is None:
            return []
        if scope is None:
            scope = self.get("r_book")
        if scope == "module":
            if self.moduleFile is None:
                return []
            res = Path(self.moduleFile).as_posix()
            return [res] if files and res else []
        elif scope != "single" and not local and self.bookrefs is not None:
            return self._bookrefsBooks(self.bookrefs, True)
        # This is where it is broken - it isn't coming back from RefList
        bl, err = parseBookList(self.get("ecb_booklist", "").strip(), sep=" ", strict=False)
        if err is not None:
            if errors:
                self.doError(_("Invalid book list or reference"),
                             secondary=err + "\n\n" + _("Book codes must be 3-letter USFM codes "
                                                        "(e.g. GEN, MAT, JHN, REV), optionally followed "
                                                        "by chapters and verses (e.g. MAT 5:3-7:29)."))
            return []
        bl.simplify(sort=False)
        # print(f"==> {scope=}  Booklist:{self.get("ecb_booklist", "")}\n{bl=}")
        if scope == "single" or not len(bl):
            bk = self.get("ecb_book")
            if bk:
                bname = self.getBookSrcPath(bk, self.project.prjid)
                if bname is not None and os.path.exists(bname):
                    fromchap = round(asfloat(self.get("t_chapfrom"), 0))
                    tochap = round(asfloat(self.get("t_chapto"), 200))
                    try:
                        res = RefList((RefRange(Ref(book=bk, chapter=fromchap, verse=0), Ref(book=bk, chapter=tochap, verse=200)), ))
                    except ValueError as e:
                        if fromchap > tochap:
                            res = RefList((RefRange(Ref(book=bk, chapter=tochap, verse=0), Ref(book=bk, chapter=tochap, verse=200)), ))
                        else:
                            raise e
                    return self._bookrefsBooks(res, local)
            return []
        elif scope == "multiple":
            res = RefList()
            self.bookrefs = RefList()
            for b in bl:
                bname = self.getBookSrcPath(b.first.book, self.project.prjid)
                # if bname is None:
                    # continue
                # if os.path.exists(bname):
                if b.first.book == "FRT":
                    self.switchFRTsettings()
                elif b.first.book == "INT" and self.get("c_useSectIntros"):
                    pass
                else:
                    res.append(b)
            res.simplify(sort=False)
            return self._bookrefsBooks(res, local)
        else:
            # return self.booklist
            return []

    def getRefEnv(self, **kw):
        pts = self._getPtSettings()
        res = pts.getRefEnvironment()
        if res is None:
            res = self.getScriptSnippet().getrefenv(self)
        if len(kw):
            res = res.copy(**kw)
        return res

    def switchFRTsettings(self):
        frtpath = self.configFRT()
        logger.debug(f"Front Matter file is {frtpath}")
        if not os.path.exists(frtpath) or os.path.getsize(frtpath) == 0:
            self.doError(_("FRT must not be included in the list of books"), \
                secondary = _("The 'Front Matter' option has now been enabled for you " + \
                              "on the Peripherals page and the contents of Paratext's " + \
                              "FRT book has been copied to the PTXprint settings " + \
                              "location for this publication. It can be edited if " + \
                              "needed on the View+Edit page."))
            self.set("c_frontmatter", self.generateFrontMatter(frtype="paratext"))

    def getAllBooks(self):
        ''' Returns a dict of all books in the project bkid: bookfile_path '''
        if self.project.prjid is None:
            return {}
        res = {}
        for bk in allbooks:
            fp = self.getBookSrcPath(bk)
            if fp is not None:
                res[bk] = fp
        if self.moduleFile is not None and os.path.isfile(self.moduleFile):
            res["MOD"] = self.moduleFile
        return res

    def getNewBooks(self):
        res = set()
        for r in self.getBooks():
            if "." not in r:
                srcname = self.getBookFilename(r)
                srcpath = self.getBookSrcPath(r)
                destname = self.getDraftFilename(r, ext="")
            else:
                srcpath = str(r)
                destname = os.path.basename(r)
            if srcpath is None or not os.path.exists(srcpath):
                continue
            destpath = os.path.join(self.project.printPath(self.cfgid), destname)
            srct = os.lstat(srcpath).st_mtime if os.path.exists(srcpath) else 0
            destt = os.lstat(destpath).st_mtime if os.path.exists(destpath) else 0
            if srct > destt:
                res.add(r)
        return res

    def _getPtSettings(self, prjid=None):
        if self.ptsettings is None and self.project.prjid is not None:
            self.ptsettings = ParatextSettings(self.project.path)
        if prjid is None:
            prjid = self.project.prjid
        if prjid != self.project.prjid:
            # should be guid based
            prjdir = self.prjTree.findProject(prjid)
            if prjdir is not None:
                ptsettings = ParatextSettings(prjdir)
            else:
                ptsettings = self.ptsettings
        else:
            ptsettings = self.ptsettings
        return ptsettings

    def getBookFilename(self, bk, prjid=None):
        if bk is None or any(x in "./\\" for x in bk):
            return None
        ptsettings = self._getPtSettings(prjid)
        if ptsettings is None:
            return None
        return ptsettings.getBookFilename(bk)

    def getBookSrcPath(self, bk, prjid=None, project=None):
        if project is None:
            project = self.project
        fname = self.getBookFilename(bk, prjid=prjid)
        if fname is None:
            return None
        for a in (project.srcPath(cfgid=self.cfgid), project.path):
            if a is None:
                continue
            fpath = os.path.join(a, fname)
            logger.log(5, f"Trying {bk} -> {fpath} {'success' if os.path.isfile(fpath) else 'failed'}")
            if os.path.isfile(fpath):        # not a folder that happens to have the book's file name
                return fpath
        return None

    def getScriptSnippet(self):
        import ptxprint.scriptsnippets as scriptsnippets
        script = self.get("fcb_script")
        gclass = getattr(scriptsnippets, script.lower(), None)
        if gclass is None:
            gclass = getattr(scriptsnippets, 'ScriptSnippet')
        return gclass

    def setFont(self, btn, name, style):
        self.dict[btn+"/name"] = name
        self.dict[btn+"/style"] = style

    def onFontChanged(self, fbtn):
        if self.loadingConfig:
            return
        font_info = self.get("bl_fontR")
        if font_info is None:
            return
        f = font_info.getTtfont()
        silns = "{urn://www.sil.org/ldml/0.1}"
        if not len(font_info.feats):
            d = self.ptsettings.find_ldml('.//special/{1}external-resources/{1}font[@name="{0}"]'.format(f.family, silns))
            if d is not None:
                featstring = d.get('features', '')
                font_info.updateFeats(featstring)
        for s in ('Bold', 'Italic', 'Bold Italic'):
            sid = "".join(x[0] for x in s.split())
            esid = s.lower().replace(" ", "")
            w = "bl_font"+sid
            nf = font_info.fromStyle(bold="Bold" in s, italic="Italic" in s)
            logging.debug(f"onFontChanged {w} {nf}")
            if nf is not None:
                self.set(w, nf)

    def getFont(self, style="regular"):
        ctl = FontModelMap.get("font"+style, None)
        if ctl is None:
            return None
        return self.get(ctl[0])

    def updateFont2BaselineRatio(self):
        self.font2baselineRatio = float(self.get("s_fontsize")) / float(self.get("s_linespacing"))
    
    def onNumTabsChanged(self, *a):
        if self.loadingConfig:
            return False
        (marginmms, topmarginmms, bottommarginmms, headerpos, footerpos, rulerpos, headerlabel, footerlabel, hfontsizemms) = self.getMargins()
        self.set("l_margin2header", "{}mm".format(f2s(headerlabel, 1)))
        self.set("l_footer2edge", "{}mm".format(f2s(footerlabel, 1)))
        return True

    def calcPageSize(self):
        unitConv = {'mm':1, 'cm':10, 'in':25.4, '"':25.4}
        m = re.match(r"^([\d.]+)\s*(\S+)\s*[,xX]\s*([\d.]+)\s*(\S+)\s*(?:.*|$)", self.get("ecb_pagesize") or "")
        if m:
            pagewidth  = float(m.group(1)) * unitConv.get(m.group(2), 1)
            pageheight = float(m.group(3)) * unitConv.get(m.group(4), 1)
        else:
            pagewidth  = 148
            pageheight = 210
        return pagewidth, pageheight

    def calcBodyHeight(self):
        linespacing = float(self.get("s_linespacing")) * 25.4 / 72.27
        pagewidth, pageheight = self.calcPageSize()
        bottommargin = float(self.get("s_bottommargin"))
        topmargin = float(self.get("s_topmargin"))
        font = self.get("bl_fontR")
        if font is not None:
            tt = font.getTtfont()
            if tt is not None:
                ttadj = tt.descent / tt.upem * float(self.get("s_fontsize")) * 25.4 / 72.27
                bottommargin -= ttadj
        return (pageheight - bottommargin - topmargin, linespacing)

    def getMargins(self):
        def asmm(v): return v * 25.4 / 72.27
        hfont = self.styleEditor.getval("h", "font", includebase=True)
        if hfont is None:
            # print("hfont is None")
            hfont = self.get("bl_fontR")
            if hfont is None:
                # print("hfont is STILL None")
                return (0, 0, 0, 0, 0, 0, 0, 0, 0)
        hfont = hfont.getTtfont()
        #fontheight = 1. + float(font.descent) / font.upem
        hfontheight = float(hfont.ascent) / hfont.upem
        fontsizemms = asmm(float(self.get("s_fontsize")))
        linespacemms = asmm(float(self.get("s_linespacing")))
        hfontsizemms = asfloat(self.styleEditor.getval("h", "FontSize", includebase=True), 1.) * fontsizemms
        # print(f"{hfontheight=} {fontsizemms=} {hfontsizemms=}")
        marginmms = float(self.get("s_margins"))
        # in the macros, topmargin is set to topmargin - baselineskip + 12*FontSizeUnit
        # Reverse that here, so that what appears on the page is what they ask for.
        topmarginmms = float(self.get("s_topmargin")) + linespacemms - fontsizemms
        bottommarginmms = float(self.get("s_bottommargin"))
        # specified topmargin subtract 0.7 * hfontsize which the macros add in
        headerposmms = float(self.get("s_topmargin")) - asmm(float(self.get("s_headerposition"))) - 0.7 * hfontsizemms
        footerposmms = asmm(float(self.get("s_footerposition")))
        # report top of TeX headerbox then add that box back on and remove the 'true' height of the font
        headerlabel = headerposmms - (hfontheight - 0.7) * hfontsizemms
        if self.get("c_noinkinmargin"):
            footerlabel = bottommarginmms
        else:
            footerlabel = (bottommarginmms - footerposmms - hfontheight * hfontsizemms) # * 72.27 / 25.4
        # print(f"{headerposmms=} {footerposmms=} {headerlabel=} {footerlabel=} ")
        # simply subtract ruler gap from header gap
        rulerposmms = asmm(float(self.get("s_headerposition")) - float(self.get("s_rhruleposition")))
        return (marginmms, topmarginmms, bottommarginmms, headerposmms, footerposmms, rulerposmms, headerlabel, footerlabel, hfontsizemms)

    def getDiffGeometry(self, parlocsfile=None):
        """ Where the text of a page is, for ignoring everything else when comparing PDFs (see createDiff).
            top and bottom are mm from the edges of the page: the margins. (A footer kept within the
            margins is inside the text area, so it is compared like any other text.) The sides come
            from where the text columns were actually put on each page, as recorded in the parlocs. """
        from ptxprint.pdf.pdfdiff import columnExtents
        return {"top": float(self.get("s_topmargin")),
                "bottom": float(self.get("s_bottommargin")),
                "sides": columnExtents(parlocsfile)}

    def updateSavedConfigList(self):
        pass

    # def updateDiglotConfigList(self):
        # pass

    def updateimpProjectConfigList(self):
        pass

    def updateBookList(self):
        pass

    def changeProjectTree(self, treedir):
        self.prjTree = ProjectList()
        self.prjTree.addTreedir(treedir)
        self.project = None
        self.cfgid = None

    def setPrjid(self, prjid, guid, saveCurrConfig=False, loadConfig=True, readConfig=True, startup=False):
        return self.updateProjectSettings(prjid, guid, configName="Default", saveCurrConfig=saveCurrConfig, readConfig=loadConfig, quickload=not startup)

    def setConfigId(self, configid, saveCurrConfig=False, force=True, loadConfig=True):
        return self.updateProjectSettings(self.project.prjid, self.project.guid, saveCurrConfig=saveCurrConfig, configName=configid, forceConfig=force, readConfig=loadConfig)

    langVarSections = ("vars", "strongsvars", "vars.publishable")

    def _isLangVarSection(self, sect):
        # a project's publications are its own too: their books, and their titles in its language
        return sect in self.langVarSections or sect.startswith("publication.")

    def _readLangVars(self, cfgpath):
        """ The language-specific variable values (titles, language name, etc.) of a ptxprint.cfg,
            and its publications """
        config = configparser.ConfigParser(interpolation=None)
        if os.path.exists(cfgpath):
            with open(cfgpath, encoding="utf-8-sig", errors="ignore") as inf:
                config.read_file(inf)
        return {s: dict(config.items(s)) for s in config.sections() if self._isLangVarSection(s)}

    def _writeLangVars(self, cfgpath, langvars):
        """ Make the language-specific variable values of a ptxprint.cfg exactly langvars """
        config = configparser.ConfigParser(interpolation=None)
        with open(cfgpath, encoding="utf-8-sig", errors="ignore") as inf:
            config.read_file(inf)
        for s in [s for s in config.sections() if self._isLangVarSection(s)]:
            config.remove_section(s)
        for s, vals in langvars.items():
            config.add_section(s)
            for k, v in vals.items():
                config.set(s, k, v)
        with open(cfgpath, "w", encoding="utf-8") as outf:
            config.write(outf)

    def _adaptCopiedConfig(self, cfgpath, oldcfg, newprj, newcfg):
        """ A ptxprint.cfg copied here from this project belongs to newprj now. Most settings go
            across as they are, but those that name this project have to name that one, and a file
            that only this project has is still to be found here. """
        if not os.path.exists(cfgpath):
            return
        config = configparser.ConfigParser(interpolation=None)
        with open(cfgpath, encoding="utf-8", errors="ignore") as inf:
            config.read_file(inf)
        for sect, opt, val in (("diglot_L", "projectid", newprj.prjid), ("diglot_L", "projectguid", newprj.guid),
                               ("diglot_L", "config", newcfg), ("project", "id", newprj.prjid),
                               ("config", "name", newcfg)):
            if config.has_section(sect) and val is not None:
                config.set(sect, opt, val)
        # ${prjdir}/shared/script.py is now a file in newprj. If it isn't there, point back at ours.
        bases = {"${prjdir}/": (self.project.path, newprj.path),
                 "${workingdir}/": (self.project.printPath(oldcfg), newprj.printPath(newcfg))}
        def adapt(val):
            for pre, (oldbase, newbase) in bases.items():
                if not val.startswith(pre):
                    continue
                rest = val[len(pre):].replace("\\", "/")
                oldf = os.path.normpath(os.path.join(oldbase, rest))
                if os.path.exists(os.path.join(newbase, rest)) or not os.path.exists(oldf):
                    continue
                try:
                    return pre + os.path.relpath(oldf, newbase).replace("\\", "/")
                except ValueError:      # on another drive
                    return oldf.replace("\\", "/")
            return val
        for sect in config.sections():
            for opt, val in config.items(sect):
                if "${" not in val:
                    continue
                newval = "\n".join(adapt(v) for v in val.split("\n"))
                if newval != val:
                    logger.debug(f"Copied config {sect}/{opt}: {val} -> {newval}")
                    config.set(sect, opt, newval)
        with open(cfgpath, "w", encoding="utf-8") as outf:
            config.write(outf)

    def createConfigFromTemplate(self, tid, cfgname=None, nointernet=False):
        """ Makes a new config in this project from a template, fits its font, size and spacing to
            the project's text, saves it and switches to it. Returns the fitting report as a list
            of (setting, value, source). Raises ValueError if the template is unknown or the
            config already exists. """
        from ptxprint.configtemplates import TemplateList
        if cfgname is None:
            cfgname = tid
        tpl = TemplateList().find(tid)
        if tpl is None:
            raise ValueError(_("Can't find a template called {}").format(tid))
        self.project.findConfigs(self.project.path)
        # the folder, not the project's list: a config just deleted (to replace it) is still listed
        if os.path.exists(os.path.join(self.project.srcPath(cfgname), "ptxprint.cfg")):
            raise ValueError(_("Layout {} already exists in project {}").format(cfgname, self.project.prjid))
        if self.readOnly:
            raise ValueError(_("Can't make layout {} from a template in read-only mode").format(cfgname))
        cfgfile = tpl.copyTo(self.project.createConfigDir(cfgname))
        self._adaptCopiedConfig(cfgfile, cfgname, self.project, cfgname)
        self.setConfigId(cfgname)
        from ptxprint.fontfit import fitSettings, applyFitted
        settings, report = fitSettings(self, tpl.meta, nointernet=nointernet)
        applyFitted(self, settings)
        self.saveConfig(force=True)
        for k, v, src in report:
            logger.info(f"Template {tid}: {k} = {v} ({src})")
        return report

    def applyConfig(self, oldcfg, newcfg, action=None, moving=False, newprj=None, nobase=False, skipvars=False):
        """ skipvars: when copying to another project, leave that project's own language-specific
            variable values alone (a new config there gets none, rather than ours) """
        oldp = self.project.srcPath(oldcfg) if oldcfg is not None else None
        if newprj is not None:
            (newp, created) = newprj.createConfigDir(newcfg, test=True)
        else:
            (newp, created) = self.project.createConfigDir(newcfg, test=True)
        logger.debug(f"Apply Config {oldcfg=} {newcfg=} {newp=}")
        if action is None:
            if not created:
                return False
            action = 0
        self.triggervcs = True
        os.makedirs(newp, exist_ok=True)
        if oldp is None:
            return False
        jobs = {'ptxprint.cfg': (self._copyfile, self._mergecfg),
                'ptxprint.sty': (self._copyfile, self._mergesty),
                'ptxprint-mods.sty': (self._copyfile, self._mergesty),
                'ptxprint-premods.tex': (self._copyfile, self._mergetxt),
                'ptxprint-mods.tex': (self._copyfile, self._mergetxt),
                'changes.txt': (self._copyfile, self._mergetxt),
                'FRTlocal.sfm': (self._copyfile, self._mergetxt),
                'PicLists': (self._copydir, self._mergenothing),
                'AdjLists': (self._copydir, self._mergenothing)}
        if newprj is not None:
            del jobs['AdjLists']
        else:
            for d in ("", "-diglot"):       # without the diglot one, a diglot copy makes its pictures again from the text
                jobs["{}-{}{}.piclist".format(self.project.prjid, oldcfg, d)] = (self._copyfile, self._mergenothing,
                                                    "{}-{}{}.piclist".format(self.project.prjid, newcfg, d))
            jobs['picChecks.txt'] = (self._copyfile, self._mergenothing)  # the config's picture approvals
        for f, a in jobs.items():
            srcp = os.path.join(oldp, f)
            destp = os.path.join(newp, a[2] if len(a) > 2 else f)
            mergep = os.path.join(newp, 'base', a[2] if len(a) > 2 else f)
            os.makedirs(os.path.dirname(mergep), exist_ok=True)
            if os.path.exists(srcp):
                keepvars = skipvars and newprj is not None and f == 'ptxprint.cfg'
                if keepvars:
                    langvars = self._readLangVars(destp)
                fn = a[action]
                if action == 1 and not os.path.exists(destp):
                    fn = a[0]           # nothing there to merge with: a plain copy
                elif action == 1 and not os.path.isdir(srcp) and not os.path.exists(mergep):
                    # not made by an earlier copy, so there is no base: merge as if from nothing
                    with open(mergep, "w", encoding="utf-8"):
                        pass
                fn(srcp, destp, mergep, moving=moving, oldcfg=oldcfg, newcfg=newcfg, newprj=newprj, nobase=nobase)
                if keepvars:
                    self._writeLangVars(destp, langvars)
                if f == 'ptxprint.cfg' and newprj is not None and newprj.guid != self.project.guid:
                    self._adaptCopiedConfig(destp, oldcfg, newprj, newcfg)
        return True

    def _copyfile(self, srcp, destp, mergep, moving=False, nobase=False, **kw):
        if moving:
            move(srcp, destp)
            if not nobase:
                copyfile(destp, mergep)     # (srcp has gone)
        else:
            copyfile(srcp, destp)
            if not nobase:
                copyfile(srcp, mergep)

    def _copydir(self, srcp, destp, mergep, moving=False, oldcfg="", newcfg="", **kw):
        if moving:
            move(srcp, destp)
        else:
            os.makedirs(destp, exist_ok=True)
            for p in os.listdir(srcp):
                # rename only where the config name is a part of the name: WSGlatin-lat.piclist, not WSG*lat*in
                op = re.sub(r"(?<=-)" + re.escape(oldcfg) + r"(?=[-._]|$)", newcfg.replace("\\", "\\\\"), p) if oldcfg else p
                copyfile(os.path.join(srcp, p), os.path.join(destp, op))

    def _mergenothing(self, srcp, destp, mergep, **kw):
        pass

    def _mergecfg(self, srcp, destp, mergep, **kw):
        configs = []
        for a in (destp, srcp, mergep):
            config = configparser.ConfigParser(interpolation=None)
            with open(a, encoding="utf-8-sig", errors="ignore") as inf:
                config.read_file(inf)
            configs.append(config)
        (this, new, base) = configs
        for sect in new.sections():     # sections only the source has, unless the target removed them
            if not this.has_section(sect) and not base.has_section(sect):
                this.add_section(sect)
        for sect in this.sections():
            allopts = set(this.options(sect))
            if base.has_section(sect):
                allopts.update(base.options(sect))
            if new.has_section(sect):
                allopts.update(new.options(sect))
            for opt in allopts:
                if this.has_option(sect, opt) and (not base.has_option(sect, opt)
                        or this.get(sect, opt) != base.get(sect, opt)):
                    continue
                if new.has_option(sect, opt):
                    this.set(sect, opt, new.get(sect, opt))
        copyfile(srcp, mergep)
        with open(destp, "w", encoding="utf-8") as outf:
            this.write(outf)

    def _mergesty(self, srcp, destp, mergep, oldcfg="", newcfg="", newprj=None, **kw):
        basepath = os.path.join(self.scriptsdir, "usfm_sb.sty")
        srcse = StyleEditor(self, basepath=basepath)
        srcse.load(self.getStyleSheets(oldcfg))
        destse = StyleEditor(self, basepath=basepath)
        destse.load(self.getStyleSheets(newcfg, prj=newprj))
        mergese = StyleEditor(self, basepath=basepath)
        mergese.load(self.getStyleSheets(newcfg, prj=newprj, subdir="base"))
        destse.merge(mergese, srcse)
        with open(destp, "w", encoding="utf-8") as outfh:
            destse.output_diffile(outfh, inArchive=True)
        copyfile(srcp, mergep)

    def _mergetxt(self, srcp, destp, mergep, **kw):
        lines = []
        for a in (srcp, destp, mergep):
            with open(a, encoding="utf-8") as inf:
                lines.append(list(inf.readlines()))
        this = [x for x in Differ().compare(lines[2], lines[0]) if x[0] != "?"]
        other = [x for x in Differ().compare(lines[2], lines[1]) if x[0] != "?"]
        # Both diffs walk the same base lines in order (' ' keeps one, '-' drops one, '+' adds
        # a line without using one up), so take the insertions from either side and keep a base
        # line only if neither side deleted it.
        ti = 0
        oi = 0
        res = []
        while ti < len(this) or oi < len(other):
            t = this[ti] if ti < len(this) else None
            o = other[oi] if oi < len(other) else None
            if t is not None and t[0] == "+":
                res.append(t[2:])
                ti += 1
                if o == t:              # both inserted the same line
                    oi += 1
            elif o is not None and o[0] == "+":
                res.append(o[2:])
                oi += 1
            elif t is None or o is None:    # can't happen: both use up all the base lines
                res.extend(x[2:] for x in (this[ti:] if o is None else other[oi:]) if x[0] != "-")
                break
            else:
                if t[0] == " " and o[0] == " ":
                    res.append(t[2:])
                ti += 1
                oi += 1
        with open(destp, "w", encoding="utf-8") as outf:
            outf.write("".join(res))
        copyfile(srcp, mergep)

    def updateProjectSettings(self, prjid, guid, saveCurrConfig=False, configName=None, forceConfig=False, readConfig=None, quickload=False):
        logger.debug(f"Changing project to {prjid or self.get('fcb_project')} from {getattr(self.project, 'prjid', 'NONE')}, {configName=} from {getcaller(1)}")
        currprjguid = getattr(self.project, 'guid', None)
        currprj = getattr(self.project, 'prjid', None)
        if currprjguid is None or currprjguid != guid:
            if getattr(self.project, 'prjid', None) is not None and saveCurrConfig:
                self.saveConfig()
                self.set("t_savedConfig", "", mod=False)
                self.set("t_configNotes", "", mod=False)
                fdir = os.path.join(self.project.path, "shared", "fonts")
                if os.path.exists(fdir):
                    cacheremovepath(fdir)
            self.ptsettings = None
            self.project = self.prjTree.getProject(guid)
            self.cfgid = "Default"
            logger.debug(f"Project set from {currprj} to {self.project.prjid}")
            if self.project.prjid:
                self.ptsettings = ParatextSettings(self.project.path)
                self.updateBookList()
            else:
                return False
            fdir = os.path.join(self.project.path, 'shared', 'fonts')
            if os.path.exists(fdir):
                cachepath(fdir)
            if readConfig is not False:
                readConfig = True
        if readConfig is None:
            readConfig = False
        if readConfig or self.cfgid != configName:
            newconfig = False   # if saving new config, we don't want to change the book list
            if currprjguid == self.project.guid:
                if configName == "Default":
                    newconfig = self.applyConfig(None, configName, moving=True)
                else:
                    newconfig = self.applyConfig(self.cfgid, configName)
            if not newconfig:
                self.resetToInitValues(updatebklist=False)
            logger.debug(f"Reading config {configName} in the config context of {self.cfgid}")
            oldVersion = self.readConfig(cfgname=configName, updatebklist=not newconfig)
            # Default must always be a valid place to land (e.g. after deleting the only config):
            # if its folder exists (applyConfig creates it) but has no ptxprint.cfg yet, start it
            # from the initial values and save it.
            freshDefault = float(oldVersion) < 0 and configName == "Default" \
                            and "Default" in self.project.configs
            if float(oldVersion) >= 0 or forceConfig or freshDefault:
                logger.debug(f"Switching config from {self.cfgid} to {configName}")
                self.cfgid = configName
            if freshDefault:
                logger.debug("No Default config found; creating one from initial values")
                self.setPrintBtnStatus(2)   # loadConfig normally clears any diglot problem; it doesn't run here
                self.writeConfig(cfgname="Default", force=True)
            elif float(oldVersion) < 0:
                return False
            self.styleEditor.reset(os.path.join(self.scriptsdir, "usfm_sb.sty"))
            self.styleEditor.load(self.getStyleSheets(configName))
            self.updateStyles(oldVersion)
            if newconfig:
                self.set("t_invisiblePassword", "", mod=False)
            if quickload:
                return
            if readConfig:  # project changed
                self.usfms = None
                self.get_usfms()
            self.strongs = None
            self.onNumTabsChanged()
            self.readCopyrights(forced=True)
            # The shared folder, as writeCfg uses (picInfo.txt there, picChecks.txt in <cfg>/). Since a
            # 2024 refactor this read from the config folder, so picture checks and notes never loaded.
            self.picChecksView.init(basepath=self.project.srcPath())
            self.picinfos: Optional[Piclist] = None
            self.loadPics(mustLoad=False, force=True)
            self.hyphenation = None
            self.adjlists = {}
            self.changed(False)
            pts = self._getPtSettings()
            if pts is not None:
                lngCode = "-".join((x for x in pts.get("LanguageIsoCode", ":").split(":") if x))
                if self.get("t_txlQuestionsLang") == "":
                    self.set("t_txlQuestionsLang", lngCode)
            if self.get("fcb_script", "Zyyy") == "Zyyy":
                scr = self.analyse_script()
                if scr is not None:
                    self.set("fcb_script", scr)
            return float(oldVersion) >= 0 or freshDefault
        else:
            return True

    def get_usfms(self):
        if self.usfms is None:
            cfile = os.path.join(self.project.srcPath(self.cfgid), "changes.txt")
            self.usfms = UsfmCollection(self.getBookSrcPath, self.project.path,
                            Sheets(self.getStyleSheets()), changes=cfile, texfiles=self.getModsTexFiles())
        return self.usfms

    def getModsTexFiles(self):
        """ The ptxprint-premods.tex and ptxprint-mods.tex files in use, whose macros may be used in the USFM """
        cpath = self.project.srcPath(self.cfgid)
        if cpath is None:
            return []
        res = []
        for w, f in (("c_usePreModsTex", "ptxprint-premods.tex"), ("c_useModsTex", "ptxprint-mods.tex")):
            fpath = os.path.join(cpath, f)
            if self.get(w) and os.path.exists(fpath):
                res.append(fpath)
        return res

    def get_usfm(self, bk, silent=False):
        self.get_usfms()
        try:
            res = self.usfms.get(bk)
        except SyntaxError as e:
            if not silent:
                self.doError(_("Syntax Error Warning"), secondary=str(e), show=not self.get("c_quickRun"))
            logger.debug(f"Syntax Error in the context of stylesheets: {self.usfms.sheets.files}")
            return None
        return res

    def wipe_usfms(self, refs):
        if refs is None:
            return
        self.get_usfms()
        for r in refs:
            if r is not None:
                bk = r if isinstance(r, str) else r.book
                self.usfms.clear(bk)

    def analyse_script(self):
        pts = self._getPtSettings()
        res = None
        bk = None
        while res is None:
            bk = pts.getABook(bk)
            if bk is None:
                break
            abook = self.get_usfm(bk)
            if abook is None:
                continue
            res = abook.findScript()
        return res

    def getDialogTitle(self):
        if self.project is None or self.project.prjid is None:
            return _("PTXprint {} - Bible Layout for Everyone!").format(VersionStr)
        else:
            prjid = self.project.prjid
            bks = self.getBooks(files=True)
            if len(bks) == 2:
                bks = bks[0] + "," + bks[1]
            elif len(bks) <= 4:
                bks = ",".join([b for b in bks if b])
            elif len(bks) > 4:
                bks = bks[0] + "," + bks[1] + "..." + bks[-2] + "," + bks[-1]
            else:
                try:
                    bks = bks[0]
                except IndexError:
                    bks = _("No book selected!")
            cfg = ":" + self.cfgid
            cfg = ":" + cfg if (not self.get("c_diglot") and self.get("c_doublecolumn", False)) else cfg
            prjcfg = "{}{}".format(prjid, cfg) 
            
            if self.get("c_diglot") and len(self.diglotViews):
                parts = []
                for v in self.diglotViews.values():
                    try:
                        prjid = v.project.prjid
                        cfgid = v.cfgid
                        parts.append(f"{prjid}:{cfgid}")
                    except Exception as e:
                        parts.append("???")  # fallback in case of missing data

                prjcfg2 = " | ".join(parts)
                if len(prjcfg2) > 100:
                    prjcfg2 = re.sub(r":[^\s\]]+", "", prjcfg2)
                prjcfg = f"[{prjcfg} | {prjcfg2}]"
            return "PTXprint {}  -  {}  ({})".format(VersionStr, prjcfg, bks)

    def readCopyrights(self, forced=False):
        if not forced and self.copyrightInfo is not None:
            return self.copyrightInfo
        with open(os.path.join(pycodedir(), "picCopyrights.json"), encoding="utf-8", errors="ignore") as inf:
            self.copyrightInfo = json.load(inf)
        fname = os.path.join(self.project.path, "shared", "ptxprint", "picCopyrights.json")
        if os.path.exists(fname):
            with open(fname, encoding="utf-8", errors="ignore") as inf:
                try:
                    cupdates = json.load(inf)
                    _deepupdate(self.copyrightInfo, cupdates)     # add to the built in artists, don't replace them
                except json.decoder.JSONDecodeError as e:
                    self.doError(_("Json parsing error in {}").format(fname),
                                 secondary = _("{} at line {} col {}").format(e.msg, e.lineno, e.colno))
        return self.copyrightInfo

    def picMedia(self, src, loc=None):
        if self.copyrightInfo is None:
            self.readCopyrights()
        if loc is not None and any(x not in 'paw' for x in loc):
            loc = None
        info = self.copyrightFor(picCode(src))
        if info is not None and 'media' in info:
            media = info['media']
            limit = media['limit']
            default = media['default']
        else:
            limit = "paw"
            default = "paw"
        if loc is not None and len(loc):
            default = "".join(x for x in loc if x in limit)
        return (default, limit)
    
    def configFRT(self):
        rpath = self.project.srcPath(self.cfgid)
        return os.path.join(rpath, "FRTlocal.sfm") if rpath is not None else None

    def configLocked(self):
        return self.readOnly or self.get("t_invisiblePassword") != ""

    def readConfig(self, cfgname=None, updatebklist=True):
        if cfgname is None:
            cfgname = self.cfgid or ""
        path = self.project.srcPath(cfgname)
        if path is None or not os.path.exists(os.path.join(path, 'ptxprint.cfg')):
            return -1
        config = configparser.ConfigParser(interpolation=None, strict=False)  # a hand edit may repeat a setting
        logger.debug(f"Opening {os.path.join(path, 'ptxprint.cfg')}")
        with open(os.path.join(path, "ptxprint.cfg"), encoding="utf-8-sig", errors="ignore") as inf:
            try:
                config.read_file(inf)
            except configparser.Error as e:
                self.doError(_("Can't read layout {}").format(os.path.join(path, "ptxprint.cfg")), secondary=str(e))
                config = configparser.ConfigParser(interpolation=None)
        cp = self.project.srcPath(cfgname)
        (oldversion, forcerewrite) = self.versionFwdConfig(config, cp)
        self.loadingConfig = True
        try:
            self.localiseConfig(config)
            self.diglotViews = {}
            self.polyglots = {}
            self.publications = {}
            self.pubvars_publishable = {}
            self.loadConfig(config, updatebklist=updatebklist)
            for opath, locked in  ((os.path.join(cp, "ptxprint_override.cfg"), True),
                                   (os.path.join(cp, '..', 'ptxprint_project.cfg'), True)):
                if not os.path.exists(opath):
                    continue
                oconfig = configparser.ConfigParser(interpolation=None)
                try:
                    oconfig.read(opath, encoding="utf-8-sig")     # a file saved by Notepad starts with a BOM
                except configparser.Error as e:
                    self.doError(f"Can't read {opath}", secondary=str(e))
                    continue
                self.versionFwdConfig(oconfig, cp)
                self.localiseConfig(oconfig)
                self.loadConfig(oconfig, lock=locked, updatebklist=False, clearvars=False)
            if self.get("ecb_book") == "":
                books = list(self.getAllBooks().keys())
                if len(books):
                    self.set("ecb_book", books[0])
            # Read the diglot's texts even when it is turned off, or the next save loses them
            isdiglot = self.get("c_diglot") and not self.isDiglot
            for s in config.sections():
                if s.startswith("diglot_"):
                    k = s[7:]
                    pg = PolyglotConfig()
                    pg.readConfig(config, s)
                    self.polyglots[k] = pg
                    if k == "L":
                        # The primary is always this project and config, whatever the file says
                        # (a config copied from another project named that project here)
                        pg.prj = self.project.prjid
                        pg.prjguid = self.project.guid
                        pg.cfg = cfgname or pg.cfg
                    elif isdiglot:
                        try:
                            dv = self.createDiglotView(k)
                        except ValueError:
                            dv = None
                        if dv is None:
                            logger.warning(f"Can't load the {k} side of this polyglot: project {pg.prj}"
                                           f" (config {pg.cfg}) isn't in {', '.join(self.prjTree.treedirs)}")
            if not isdiglot:
                self.setPrintBtnStatus(2)
        finally:
            # or every handler that waits for a load to finish stays silent until the next one
            self.loadingConfig = False
        if self.get("bl_fontR", skipmissing=True) is None:
            fname = self.ptsettings.get('DefaultFont', 'Arial')
            font = FontRef(fname, "")
            self.set("bl_fontR", font)
            self.onFontChanged(None)
        # clear generated pictures # Not sure why we need to do this. Commented out 16-1-2025
        # for f in ("tmpPics", "tmpPicLists"):
            # path2del = os.path.join(self.project.printPath(cfgname), f)
            # if os.path.exists(path2del):
                # try:
                    # rmtree(path2del)
                    # os.makedirs(path2del, exist_ok=True)
                # except (OSError, PermissionError):
                    # pass
        if forcerewrite:
            self.writeConfig(cfgname=cfgname, force=forcerewrite)
        return oldversion

    def writeConfig(self, cfgname=None, force=False, diff=None):
        if self.readOnly or (not force and self.configLocked()):
            return
        if cfgname is None:
            cfgname = self.cfgid or ""
        path = os.path.join(self.project.createConfigDir(cfgname), "ptxprint.cfg")
        config = self.createConfig(diff=diff)
        if self.get('c_diglot') and not self.isDiglot:
            for k, p in self.polyglots.items():
                p.writeConfig(config, f"diglot_{k}")
        self.globaliseConfig(config)
        logger.debug(f"Writing config to {path}")
        with open(path, "w", encoding="utf-8") as outf:
            config.write(outf)
        if self.triggervcs:
            with open(os.path.join(self.project.path, "unique.id"), "w") as outf:
                outf.write("ptxprint-{}".format(datetime.datetime.now().isoformat(" ")))
            self.triggervcs = False

    def _configset(self, config, key, value, update=True, diff=None):
        if "/" in key:
            (sect, k) = key.split("/", maxsplit=1)
        else:
            (sect, k) = (key, "")
        if not config.has_section(sect):
            config.add_section(sect)
            hasval = False
        else:
            hasval = config.has_option(sect, k)
        if isinstance(value, bool):
            value = "true" if value else "false"
        if diff is not None and diff.get(sect, k) == str(value):
            return
        if update or not hasval:
            config.set(sect, k, str(value))

    def createConfig(self, diff=None):
        def sortkeys(x):
            k, v = x
            if k in self._activekeys:
                return (0, k, v)
            else:
                return (1, k, v)
        if self.get("_version", skipmissing=True) is None:
            self.set("_version", ConfigVersion)
        self.set("_gitversion", GitVersionStr)
        for a in (("_prjid", self.project.prjid), ("_cfgid", self.cfgid)):
            self.set(a[0], a[1])
        config = configparser.ConfigParser(interpolation=None)
        for k, v in sorted(ModelMap.items(), key=sortkeys):
            if v.widget is None or k.endswith("_"):
                continue
            if k in self._attributes:
                v = self._attributes[k]
                val = getattr(self, v[0])
                if val is None:
                    continue
                if v[1]:
                    if isinstance(val, list):
                        val = "\n".join(x.withvars(self, relto=self.project.path) for x in val)
                    else:
                        val = re.sub(r"\s*,\s*", "\n", str(val))
                else:
                    val = val.withvars(self, relto=self.project.path)
            elif v.widget.startswith("bl_"):
                    vfont = self.get(v.widget, skipmissing=True)
                    if vfont is None:
                        continue
                    val = vfont.asConfig()
            else:
                if v.widget is None:
                    continue
                val = self.get(v.widget, asstr=True, skipmissing=True)
            if k in self._settingmappings:
                if val == "" or val == self.ptsettings.dict.get(self._settingmappings[k], ""):
                    continue
            if val is not None:
                self._configset(config, k, str(val) if val is not None else "", update=False, diff=diff)
        for k in self.allvars():
            self._configset(config, "vars/"+str(k), self.getvar(str(k)), update=False, diff=diff)
            if self.pubvars_publishable.get(k, False):
                self._configset(config, f"vars.publishable/{k}", True, update=False, diff=diff)
        for pubid, pubv in self.publications.items():
            for k, v in pubv.items():
                if k == "":
                    k = "__books"
                self._configset(config, f"publication.{pubid}/{k}", v, update=False, diff=diff)
        for k in self.allvars(dest="strongs"):
            self._configset(config, "strongsvars/"+str(k), self.getvar(str(k), dest="strongs"), update=False, diff=diff)
        # for attribute, value in vars(self.polyglots).items():
            # print(f"{attribute}: {value}")    
        # for k, v in self.polyglots.items():
            # v.writeConfig(config, f"diglot_{k}")
        if isinstance(self.polyglots, dict):  # Ensure it's a dictionary
            for k, v in self.polyglots.items():
                v.writeConfig(config, f"diglot_{k}", diff=diff)
        else:
            print("Error: self.polyglots is not a dictionary.")

        TeXpert.saveConfig(config, self, diff=diff)
        return config

    def _config_get(self, config, section, option, conv=None, fallback=_UNSET, **kw):
        try:
            v = config.get(section, option, **kw)
        except (NoSectionError, NoOptionError):
            if fallback is _UNSET:
                raise
            return fallback
        if conv is None:
            return v
        if v == "" and fallback is not _UNSET:
            return fallback
        try:
            return conv(v)
        except ValueError:
            if fallback is _UNSET:
                raise
            return fallback

    def _config_bool(self, section, option, config, fallback=_UNSET, **kw):
        try:
            v = config.getboolean(section, option, **kw)
        except (NoOptionError, NoSectionError, ValueError):
            if fallback is _UNSET:
                raise
            return fallback
        return v

    def versionFwdConfig(self, config, cfgpath):
        if self.readOnly:
            cfgpath = None      # bring the settings up to date, but touch none of the config's files
        version = self._config_get(config, "config", "version", conv=float, fallback=ConfigVersion)
        forcerewrite = False
        v = float(version)
        if v < 0.9:
            try:
                self._configset(config, "document/ifshowchapternums", not self._config_bool("document", "ifomitchapternum", config, fallback=False))
                self._configset(config, "document/ifshowversenums", not self._config_bool("document", "ifomitallverses", config, fallback=False))
                self._configset(config, "document/bookintro", not self._config_bool("document", "supressbookintro", config, fallback=False))
                self._configset(config, "document/introoutline", not self._config_bool("document", "supressintrooutline", config, fallback=False))
                self._configset(config, "document/firstparaindent", not self._config_bool("document", "supressindent", config, fallback=False))
                self._configset(config, "document/sectionheads", not self._config_bool("document", "supresssectheads", config, fallback=False))
                self._configset(config, "document/parallelrefs", not self._config_bool("document", "supressparallels", config, fallback=False))
            except:
                pass
        if v < 1.2:
            bl = self._config_get(config, "project", "booklist")
            self._configset(config, "project/bookscope", "multiple" if len(bl) else "single")
        if v < 1.201 and cfgpath is not None:
            for d in ('PicLists', 'AdjLists'):
                p = os.path.join(cfgpath, d)
                if not os.path.exists(p):
                    continue
                if cfgpath is not None:
                    for f in os.listdir(p):
                        if "-draft" in f:
                            newf = os.path.join(p, f.replace("-draft", "-"+os.path.basename(cfgpath)))
                            if not os.path.exists(newf):
                                move(os.path.join(p, f), newf)
        if v < 1.290 and cfgpath is not None:
            path = os.path.join(cfgpath, "ptxprint.sty")
            if not os.path.exists(path):
                modpath = os.path.join(cfgpath, "ptxprint-mods.sty")
                if os.path.exists(modpath):
                    move(modpath, path)
                    with open(modpath, "w") as outf:
                        pass
        if v < 1.400:
            indent = config.getfloat("document", "indentunit", fallback="2.000")
            if indent == 2.0 and self._config_bool("paper", "columns", config, fallback=True):
                    self._configset(config, "document/indentunit", "1.000")
        if v < 1.403 and cfgpath is not None:   # no need to bump version for this and merge this with a later version test
            f = os.path.join(cfgpath, "NestedStyles.sty")
            if os.path.exists(f):
                os.remove(f)
        if v < 1.404:
            self._configset(config, "fancy/versedecoratorshift", "-5")
        if v < 1.502:
            if not config.has_option("document", "includeimg"):
                self._configset(config, "document/includeimg", config.get("snippets", "imgcredits", fallback="false"))
        if v < 1.503:
            marginmms = config.getfloat("paper", "margins")
            self._configset(config, "paper/topmargin", f2s(config.getfloat("paper", "topmarginfactor", fallback=1.0) * marginmms))
            self._configset(config, "paper/headerpos", f2s(config.getfloat("paper", "topmarginfactor", fallback=1.0) * marginmms \
                        - config.getfloat("header", "headerposition", fallback=1.0) * marginmms\
                        - config.getfloat("paper", "fontfactor") * 25.4 / 72.27))
            self._configset(config, "paper/bottommargin", f2s(config.getfloat("paper", "bottommarginfactor", fallback=1.0) * marginmms))
            self._configset(config, "paper/footerpos", f2s(config.getfloat("header", "footerposition", fallback=1.0) * marginmms))
            self._configset(config, "paper/rulegap", f2s(config.getfloat("header", "ruleposition", fallback=0.)))
        if v < 1.504:
            try:
                self._configset(config, "notes/fneachnewline", not self._config_bool("notes", "fnparagraphednotes", config, fallback=False))
                self._configset(config, "notes/xreachnewline", not self._config_bool("notes", "xrparagraphednotes", config, fallback=False))
            except:
                pass
        if v < 1.601:
            # invert right and left in Justification in styles
            pass
        if v < 1.602:
            self._configset(config, "notes/belownoterulespace", "3.0")
            self._configset(config, "notes/abovenotespace", f2s(config.getfloat("notes", "abovenotespace", fallback=6.0) - 3.0))
        if v < 1.7:
            if self._config_bool("document", "pdfx1aoutput", config, fallback=False):
                self._configset(config, "snippets/pdfoutput", "CMYK")     # what PDF/X-1A became (read at 2.08)
        if v < 1.9:
            val = self._config_get(config, "scrmymr", "syllables", fallback="")
            self._configset(config, "scripts/mymr/syllables", self._config_bool("scrmymr", "syllables", config, fallback=False) if val else False)
        if v < 1.93:
            self._configset(config, "notes/xrcolside", "3")
        if v < 1.94:
            self._configset(config, "document/ifshow1chbooknum", not self._config_bool("document", "ifomitsinglechnum", config, fallback=False))
            self._configset(config, "header/ifshowchapter", not self._config_bool("header", "ifomitrhchapnum", config, fallback=False))
            self._configset(config, "header/ifshowverse", self._config_bool("header", "ifverses", config, fallback=False))
            self._configset(config, "header/ifshowbook", True)
        if v < 1.95:
            self._configset(config, "texpert/bottomrag", "0")
        if v < 1.96:
            self._configset(config, "notes/r_fnpos", "normal")
            self._configset(config, "project/uilevel", "4" if self._config_bool("project", "hideadvsettings", config, fallback=True) else "6")
            digmap = config.get("document", "digitmapping", fallback="Default")
            if digmap != "Default":
                for a in ('regular', 'bold', 'bolditalic', 'italic'):
                    f = config.get("document", "font{}".format(a), fallback="||||")
                    bits = f.split("|")
                    if len(bits) < 3:
                        bits += [""] * (3-len(bits))
                    bits.append("mapping=mappings/{}digits".format(digmap.lower()))
                    f = "|".join(bits)
                    self._configset(config, "document/font{}".format(a), f)
            for a in ('fn', 'xr'):
                self._configset(config, "notes/{}ruleposn".format(a), "1")
                self._configset(config, "notes/{}ruleindent".format(a), "0")
                self._configset(config, "notes/{}pos".format(a), "page")
                self._configset(config, "notes/{}rulelength".format(a), "100")
                self._configset(config, "notes/{}rulethick".format(a), "0.4")
        if v < 1.97:
            ls = ''
            gm = ''
            if self._config_bool("paragraph", "linespacebase", config, fallback=False):
                self._configset(config, "paragraph/linespacebase", False)
                ls = "   * Legacy 1/14 LineSpacing\n"
            if self._config_bool("paragraph", "useglyphmetrics", config, fallback=False):
                self._configset(config, "paragraph/useglyphmetrics", False)
                gm = "   * Use glyph metrics\n"
            if len(ls+gm) > 0:
                self.doError("Warning: Compatibility Settings Changed", 
                    secondary="We noticed the following setting(s) were turned ON:\n" + ls + gm + \
                              "We have turned these settings OFF on the Advanced page due to the confusion it caused people. " + \
                              "Note that compatibility settings will change your layout. If you need to keep the layout as it " + \
                              "is then turn the compatibility setting(s) back ON. We will not do this again." + \
                              "\n\n(Ignore this minor warning if you don't understand it)")
                forcerewrite = True

        if v < 2.06:
            self._configset(config, "document/diffcolayout", not self._config_bool("document", "clsinglecol", config, fallback=False))
            diffcolbooks = config.get("document", "clsinglecolbooks", fallback="FRT INT PSA PRO BAK GLO")
            self._configset(config, "document/diffcolayoutbooks", diffcolbooks)
        if v < 2.07:
            if cfgpath is not None and self._config_bool("project", "usechangesfile", config, fallback=False):
                cfile = os.path.join(cfgpath, "changes.txt")
                if not os.path.exists(cfile):
                    with open(cfile, "w", encoding="utf-8") as outf:
                        outf.write(chgsHeader)
        if v < 2.08:
            if config.get("snippets", "pdfoutput", fallback="None") == "None":
                self._configset(config, "snippets/pdfoutput", "Screen")

        if v < 2.09:
            if config.get("finishing", "pgsperspread", fallback="None") == "None":
                self._configset(config, "finishing/pgsperspread", "1")
            if config.get("paper", "cropmarks", fallback="None") == "None":
                self._configset(config, "paper/cropmarks", self._config_bool("paper", "ifcropmarks", config, fallback=False))
        if v < 2.10:
            fpos = config.getfloat("paper", "footerpos", fallback=10) * 72.27 / 25.4
            bmargin = config.getfloat("paper", "bottommargin", fallback=10) * 72.27 / 25.4
            lineskip = config.getfloat("paragraph", "linespacing", fallback=12)
            self._configset(config, "paper/footerpos", str(max(0, (bmargin - fpos))))
            self._configset(config, "document/marginalposn", "left")
            try:
                noinkinmargin = self._config_bool("footer", "noinkinmargin", config, fallback=False)
            except ValueError:
                noinkinmargin = False  # Default value if the value is not a valid boolean
            self._configset(config, "footer/noinkinmargin", not noinkinmargin)            
        if v < 2.12:
            if (x := config.get("document", "diffColor", fallback=None)) is not None:
                self._configset(config, "document/odiffcolor", x)
                y = coltoonemax(x)
                self._configset(config, "document/ndiffcolor", "rgb({},{},{})".format(*[int(255 * y[-i]) for i in range(1, 4)]))
        if v < 2.13 and cfgpath is not None and self._config_bool("project", "usechangesfile", config, fallback=False):
            path = os.path.join(cfgpath, "changes.txt")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as inf:
                    lines = list(inf.readlines())
                if any("_" in l for l in lines if not l.startswith("#")):
                    lines.append(r'"(\\[a-z0-9]+)_([0-9]+)" > "\1^\2"' + "\n")
                    with open(path, "w", encoding="utf-8") as outf:
                        for l in lines:
                            outf.write(l)
        if v < 2.15:
            pw = config.get("config", "pwd", fallback=None)
            if pw is not None and len(pw):
                m = hashlib.md5()
                m.update(pw.encode("utf-8"))
                self._configset(config, "config/pwd", b64encode(m.digest()).decode("UTF-8"))
                forcerewrite = True
            plg = config.get("project", "plugins", fallback="")
            if "ornaments" in plg:
                self._configset(config, "fancy/enableornaments", True)
                self._configset(config, "project/plugins", plg.replace("ornaments","").strip(" ,"))

        if v < 2.17: # tidying up ornaments and borders
            if self._config_bool("fancy", "pageborder", config, fallback=False):
                self._configset(config, "fancy/pageborders", True)
                self._configset(config, "fancy/pagebordertype", "pdf")
            if self._config_bool("fancy", "enableborders", config, fallback=False):
                self._configset(config, "fancy/enableornaments", True)
            if self._config_bool("fancy", "sectionheader", config, fallback=False):
                self._configset(config, "fancy/sectionborder", "legacy")

        if v < 2.18: # transfer this value from body tab to texpert tab
            if self._config_bool("project", "ifstarthalfpage", config, fallback=False):
                self._configset(config, "texpert/bookstartpage", "multi")

        if v < 2.19: # transfer some settings to texpert
            for a in ('pagefullfactor', 'afterchapterspace', 'afterversespace', 'cutouterpadding',
                        'underlinethickness', 'underlineposition', 'paragraph/linespacebase',
                        'paragraph/useglyphmetrics'):
                sect, name = a.split("/") if "/" in a else ("document", a)
                if config.has_option(sect, name):
                    self._configset(config, "texpert/" + name, config.get(sect, name))

        if v < 2.20: # transfer Max Unbalanced Lines (s_bottomRag) to texpert
            rag = config.get("paper", "bottomrag", fallback="3")
            self._configset(config, "texpert/bottomrag", rag)
            self._configset(config, "paper/allowunbalanced", True if rag != "0" else False)

        if v < 2.21: # get rid of any erroneously created .adj files in the shared/adjlist folder
            if cfgpath is not None:
                adjpath = os.path.join(cfgpath, "AdjLists")
                self.clean_adj_files(adjpath)

        if v < 2.22: # transfer Show/Hide settings to Advanced > texpert
            self._configset(config, 'texpert/showadjpoints', self._config_bool('snippets', 'adjlabelling', config, fallback=False))
            self._configset(config, 'texpert/showusfmcodes', self._config_bool('snippets', 'paralabelling', config, fallback=False))
            self._configset(config, 'texpert/showhboxerrorbars', self._config_bool('document', 'ifhidehboxerrors', config, fallback=False))

        if v < 2.23:
            if not self._config_bool('paper', 'ifgrid', config, fallback=False):
                self._configset(config, 'grid/gridgraph', False)
                self._configset(config, 'grid/gridlines', False)
                
        if v < 2.24: # change from simple pri/sec diglot to polyglot
            if self._config_bool("snippets", "diglot", config, fallback=False):
                for k, a in {"projectid": "secprj", "projectguid": "secprjguid",
                             "config": "secconfig", "color": "colour"}.items():
                    val = config.get("document", f"diglot{a}", fallback=None)
                    if val is not None:
                        self._configset(config, f"diglot_R/{k}", val)
                for k, a in {"page": "1", "weight": "50"}.items():
                    self._configset(config, f"diglot_L/{k}", a)
                    self._configset(config, f"diglot_R/{k}", a)
                val = f2s(asfloat(config.get("document", "diglotprifraction", fallback=50), 50))
                self._configset(config, f"poly/fraction", val)
                self._configset(config, f"diglot_L/fraction", val)
                self._configset(config, f"diglot_R/fraction", f2s(100 - float(val)))
                pics = config.get("document", "diglotpicsources", fallback="pri")
                self._configset(config, f"diglot_L/captions", True if pics in ("pri", "bth") else False)
                self._configset(config, f"diglot_R/captions", True if pics in ("sec", "bth") else False)
                prj = config.get("project", "id", fallback=None)
                self._configset(config, f"diglot_L/projectid", prj)
                cfg = config.get("config", "name", fallback=None)
                self._configset(config, f"diglot_L/config", cfg)
                revrs = config.get("document", "diglotswapside", fallback=False)
                logger.debug(f"{revrs=} ({type(revrs)}")
                self._configset(config, f"document/diglotlayout", "RL" if revrs == 'True' else "LR")
                fsz = config.get("paper", "fontfactor", fallback=12)
                self._configset(config, f"diglot_L/fontsize", fsz)
                lsp = config.get("paragraph", "linespacing", fallback=15)
                self._configset(config, f"diglot_L/baseline", lsp)

        if v < 2.25:
            if not self._config_bool("project", "iffrontmatter", config, fallback=False):
                self._configset(config, 'cover/makecoverpage', False)

        if v < 3.01:
            if self._config_bool("texpert", "vhyphen", config, fallback=False):
                val = "top" if self._config_bool("texpert", "vhyphenup", config, fallback=False) else "bottom"
                self._configset(config, "texpert/vhyphenmode", val)

        if v < 3.02: # "Document based" diglot merge mode removed; use "Scored" instead
            if config.get("document", "diglotmergemode", fallback=None) == "doc":
                self._configset(config, "document/diglotmergemode", "scores")

        if v < 3.03: # Section heading image shift: + now moves it up (as for the verse decorator), so flip old values
            old = config.get("fancy", "sectionheadershift", fallback=None)
            try:
                if old not in (None, ""):
                    self._configset(config, "fancy/sectionheadershift", str(0.0 - float(old)))  # 0.0 - avoids "-0.0"
            except ValueError:
                pass

        # The border list offered "c86out", which no stylesheet defines; the border is "v86out"
        if config.get("covergen", "borderstyle", fallback=None) == "c86out":
            self._configset(config, "covergen/borderstyle", "v86out")

        # Spine overlap now lives on the Advanced tab; carry over any old [cover] value the Advanced tab hasn't got
        for k in ("spineoverlapback", "spineoverlapfront"):
            old = config.get("cover", k, fallback="")
            if old not in ("", "0", "None") and not config.has_option("texpert", k):
                self._configset(config, f"texpert/{k}", old)

        # Fixup ALL old configs which had a True/False setting here instead of the colon/period radio button
        if config.get("header", "chvseparator", fallback="None") == "False":
            self._configset(config, "header/chvseparator", "period")
        if config.get("header", "chvseparator", fallback="None") == "True":
            self._configset(config, "header/chvseparator", "colon")

        # ensure that the colophon text uses lowercase \zcodes (regardless of which version it comes from)
        # (only if there is one: an override file that doesn't set it must not blank it)
        if config.has_option("project", "colophontext"):
            colophontext = config.get("project", "colophontext").replace("zCopyright", "zcopyright")\
                            .replace("zImageCopyrights", "zimagecopyrights").replace("zLicense", "zlicense")
            self._configset(config, "project/colophontext", colophontext)

        self._configset(config, "config/version", ConfigVersion)

        if cfgpath is not None:
            styf = os.path.join(cfgpath, "ptxprint.sty")
            if not os.path.exists(styf):
                with open(styf, "w", encoding="utf-8") as outf:
                    outf.write("# This file left intentionally blank\n")
        return (v, forcerewrite)

    def clean_adj_files(self, folder_path):
        """
        Examines all .adj files in the given folder and deletes those that meet the criteria:
        1. The file size is exactly 168 bytes.
        2. The first line starts with 'This file doesn't exist yet.'
        """
        if not os.path.isdir(folder_path):
            return
        
        for file_name in os.listdir(folder_path):
            if file_name.endswith(".adj"):  # Check if it's a .adj file
                file_path = os.path.join(folder_path, file_name)
                delMe = False
                try:
                    if os.path.getsize(file_path) < 200:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            first_line = f.readline().strip()
                            if first_line.startswith("This file doesn't exist yet."):
                                delMe = True
                        if delMe:
                            logger.info(f"Deleting bogus .adj file: {file_path}")
                            os.remove(file_path)
                except Exception as e:
                    logger.warning(f"Error testing/deleting adj file: {file_path}: {e}")

    def localiseConfig(self, config):
        for a in ("header/hdrleft", "header/hdrcenter", "header/hdrright", "footer/ftrcenter"):
            (sect, opt) = a.split("/")
            s = config.get(sect, opt, fallback=None)
            if s:
                s = global2localhdr(s)
                config.set(sect, opt, s)

    def globaliseConfig(self, config):
        for a in ("header/hdrleft", "header/hdrcenter", "header/hdrright", "footer/ftrcenter"):
            (sect, opt) = a.split("/")
            s = config.get(sect, opt, fallback=None)
            if s:
                s = local2globalhdr(s)
                config.set(sect, opt, s)

    def _healPath(self, val):
        """ While ${settingsdir} meant the project folder (3.0.x-3.1.6), ${settingsdir}/OtherPrj/x.py
            was read as a file inside this project and saved back as ${prjdir}/OtherPrj/x.py. If
            there is no such file here but there is in that other project, that is the one meant. """
        pre = "${prjdir}/"
        if not val or not val.startswith(pre) or self.project is None:
            return val
        rest = val[len(pre):].replace("\\", "/")
        if os.path.exists(os.path.join(self.project.path, rest)):
            return val
        other = os.path.join(os.path.dirname(os.path.normpath(self.project.path)), rest)
        if "/" in rest and os.path.isfile(other):
            logger.debug(f"Path {val} taken as {other}")
            return "${settingsdir}/" + rest
        return val

    def _resetMissing(self, config, setv):
        """ Settings this config doesn't have go back to the UI's defaults, rather than keeping what
            the config loaded before had (switching configs reuses the view) """
        present = set()
        for sect in config.sections():
            for opt in config.options(sect):
                v = ModelMap.get("{}/{}".format(sect, opt.strip("*")), None)
                if v is not None and v.widget:
                    present.add(v.widget)
        defaults = getattr(self, '_uidefaults', None)
        if defaults is None:
            # what the controls hold before the first config is loaded: their defaults
            defaults = {}
            for v in ModelMap.values():
                if v.widget and v.widget not in defaults and v.widget in gladeDefaults():
                    defaults[v.widget] = self.get(v.widget, skipmissing=True)
            self._uidefaults = defaults
            return
        done = set()
        for v in ModelMap.values():
            w = v.widget
            if not w or w in present or w in done or w not in defaults or defaults[w] is None:
                continue
            done.add(w)
            try:
                setv(w, defaults[w])
            except (ValueError, TypeError, AttributeError) as e:
                logger.debug(f"Can't reset {w} to {defaults[w]}: {e}")

    def loadConfig(self, config, setv=None, setvar=None, dummyload=False, updatebklist=True, lock=False, clearvars=True, categories=None):
        if setv is None:
            def setv(k, v):
                if updatebklist or k not in self._nonresetcontrols:
                    self.set(k, v, skipmissing=True)
            def setvar(opt, val, dest, editable, colour): self.setvar(opt, val, dest=dest, editable=editable, colour=colour)
            if clearvars:
                self.clearvars()
                if categories is None and not dummyload:
                    self._resetMissing(config, setv)
                    # files the last config chose (borders, watermarks, script, PDFs...): this one
                    # sets its own below, and must not print with, or save, the last one's
                    for attr, multiple, label in self._attributes.values():
                        setattr(self, attr, None)
                        if label is not None:
                            setv(label, "")
        varcolour = "#FFDAB9" if not clearvars else None
        # set publishable category first so when we read the var we can also set the publishable
        if categories is None or 'variables' in categories:
            sect = "vars.publishable"
            onlist = ("maintitle", "subtitle")
            if config.has_section(sect):
                for opt in config.options(sect):
                    default = opt in onlist
                    val = config.getboolean(sect, opt, fallback=default)
                    self.pubvars_publishable[opt] = val
            else:
                for k in onlist:
                    self.pubvars_publishable[k] = True
        for sect in config.sections():
            for opt in config.options(sect):
                editableOverride = len(opt) != len(opt.strip("*"))
                key = "{}/{}".format(sect, opt.strip("*"))
                val = config.get(sect, opt)
                if sect.startswith("publication."):
                    pubid = sect[12:]
                    self.publications.setdefault(pubid, {})[opt]=val
                    continue
                if key in ModelMap:
                    v = ModelMap[key]
                    if categories is not None and v.category not in categories:
                        continue
                    if val == "None":
                        val = None
                    if key in self._attributes:
                        w = self._attributes[key]
                        if w[1]:
                            val = val.split("\n") if val is not None else []
                            val = [Path(x, self) for x in val if x is not None]
                            if w[2] is not None:
                                setv(w[2], ", ".join(pdfre.sub(r"\1", x.as_posix()) for x in val))
                        else:
                            val = self._healPath(val)
                            val = Path(val, self) if val is not None else None
                            if w[2] is not None and val is not None:
                                setv(w[2], pdfre.sub(r"\1", val.as_posix()))
                        if not dummyload:
                            setattr(self, w[0], val)
                    else:
                        try: # Safeguarding from changed/missing keys in .cfg  or v[0].startswith("f_") 
                            if v.widget.startswith("s_"):
                                val = float(val) if val is not None and val != '' else 0
                            elif v.widget.startswith("c_"):
                                val = config.getboolean(sect, opt) if val else False
                            elif v.widget.startswith("bl_"):
                                val = FontRef.fromConfig(val)
                            if val is not None:
                                setv(v.widget, val)
                            if not clearvars:
                                self.paintLock(v.widget, lock, editableOverride)
                        except AttributeError:
                            pass # ignore missing keys
                        except ValueError as e:
                            self.doError(f"{v.widget}: {e}")
                elif sect in ("vars", "strongsvars", "strongsvar") and (categories is None or 'variables' in categories):
                    if opt is not None and editableOverride:
                        setvar(opt[1:], val, "strongs" if sect.startswith("strongsvar") else None, True, varcolour)
                    else:
                        setvar(opt or "", val, "strongs" if sect.startswith("strongsvar") else None, not lock, None)
                elif sect in FontModelMap and (categories is None or 'fontscript' in categories):
                    v = FontModelMap[sect]
                    if v[0].startswith("bl_") and opt == "name":    # legacy
                        vname = re.sub(r"\s*,?\s+\d+\s*$", "", val) # strip legacy style and size
                        vstyle = config.get(sect, "style", fallback="")
                        vfeats = {}
                        if config.get(sect, "fakeit", fallback="False").lower() == "true":
                            for a in ("embolden", "slant"):
                                v = config.getfloat(sect, a, fallback=0.)
                                if v != 0.:
                                    vfeats[a] = v
                        vf = FontRef(vname, vstyle, feats=vfeats)
                        vf.updateFeats(config.get("font", "features", fallback=""), keep=True)
                        vf.isGraphite = config.getboolean("font", "usegraphite", fallback=False)
                        # print(FontModelMap[sect][0], vf)
                        setv(FontModelMap[sect][0], vf)
                if key in self._activekeys:
                    getattr(self, self._activekeys[key])()
        if categories is None or 'texpert' in categories:
            TeXpert.loadConfig(config, self, defaults=clearvars)
        for k, v in self._settingmappings.items():
            if not clearvars:       # an override file says only what it changes
                break
            if categories is not None and ModelMap[k].category not in categories:
                continue
            (sect, name) = k.split("/")
            try:
                val = config.get(sect, name)
            except (configparser.NoOptionError, configparser.NoSectionError):
                setv(ModelMap[k].widget, self.ptsettings.dict.get(v, ""))
        if not dummyload and self.get("c_thumbtabs") and (categories is None or 'thumbtabs' in categories):
            self.updateThumbLines()
        self.updateFont2BaselineRatio()

    def updateStyles(self, version):
        if float(version) < 0:
            return
        if float(version) < 1.601:
           if self.get("fcb_textDirection", "") == "rtl":
                for k in self.styleEditor.allStyles():
                    j = self.styleEditor.getval(k, 'Justification')
                    if j == "Right":
                        self.styleEditor.setval(k, 'Justification', 'Left')
                    elif j == "Left":
                        self.styleEditor.setval(k, 'Justification', 'Right')
        elif float(version) < 1.602:
            for a in "fx":
                for b in "klmopqrtvw":
                    v = self.styleEditor.getval(a+b, 'FontSize', None)
                    if v is not None:
                        self.styleEditor.setval(a+b, 'FontSize', None)
                        self.styleEditor.setval(a+b, 'FontScale', v, mapin=False)
        elif float(version) < 2.11:
            xre = re.compile(r"^x-credit:box=(.*?)(\|fig)?$")
            for k in self.styleEditor.allStyles():
                if k is not None and k.startswith("x-credit:"):
                    t = xre.sub(r"\1", str(k))
                    if t is None:
                        newk = "x-credit"
                    else:
                        newk = "{}|x-credit".format(t)
                    for s in (self.styleEditor.basesheet, self.styleEditor.sheet):
                        if k in s:
                            s[newk] = s[k]
                            del s[k]
        elif float(version) < 2.16:
            for k in self.styleEditor.allStyles():
                j = self.styleEditor.getval(k, 'Justification')
                if j == "Left":
                    self.styleEditor.setval(k, 'Justification', 'LeftBal')

        if self.get('r_xrpos') == "blend":
            self.styleEditor.setval('x', 'NoteBlendInto', 'f')
        else:
            self.styleEditor.setval('x', 'NoteBlendInto', None)

    def loadHyphenation(self):
        if self.hyphenation:
            return
        if self.get("c_hyphenate"):
            self.hyphenation = Hyphenation.fromTeXFile(self.project.prjid, self.project.path)
        else:
            self.hyphenation = None

    def editFile_delayed(self, *a):
        pass

    def saveConfig(self, force=False):
        cfgpath = os.path.join(self.project.srcPath(self.cfgid), "ptxprint.cfg")
        logger.debug(f"Saving config {self.isChanged=} {cfgpath=} {self.project=} from {getcaller()}")
        changed = self.isChanged
        changed = self.saveAdjlists(force=force) or changed
        if not os.path.exists(cfgpath):
            changed = True
        else:
            cfgt = os.stat(cfgpath).st_mtime
        vcsnoted = self.triggervcs  # capture before writeConfig() resets it
        self.writeConfig(force=force)
        if not changed:
            os.utime(cfgpath, (cfgt, cfgt))
        self.savePics(force=force)
        self.saveStyles(force=force)
        for k,v in self.diglotViews.items():
            if v is not None and v.isChanged:
                v.saveConfig()
                v.changed(False)
            elif v is not None and vcsnoted:
                # Primary adjlists changed (e.g. via PDF viewer context menu) —
                # the diglot output has changed so signal the secondary project too.
                v.triggervcs = True
                v.writeConfig()
        self.isChanged = False

    def saveAdjlists(self, force=False):
        changed = False
        for bk in self.getAllBooks():
            adj = self.get_adjlist(bk, save=False)
            if adj is None:
                continue
            if self.readOnly:
                adj.createTriggerlist()     # what the print needs, in the working folder
            else:
                changed |= adj.save()
        if changed:
            self.triggervcs = True
        return changed

    def saveStyles(self, force=False):
        if self.readOnly:
            # The print reads the styles from a file. Give it one of its own, so that it has the
            # styles as they are here (brought up to date, or changed by -D) and the config's is left
            wdir = self.project.printPath(self.cfgid)
            os.makedirs(wdir, exist_ok=True)
            with open(os.path.join(wdir, "ptxprint.sty"), "w", encoding="utf-8") as outf:
                self.styleEditor.output_diffile(outf)
            self.styleSheetDir = wdir
            return
        if not force and self.configLocked():
            return
        fname = os.path.join(self.project.createConfigDir(self.cfgid), "ptxprint.sty")
        buf = StringIO()
        self.styleEditor.output_diffile(buf)
        newdat = buf.getvalue()
        # Other processes (e.g. parallel page filler workers) may be reading this file,
        # so never truncate it in place: skip if unchanged, else write a temp file and swap it in.
        if os.path.exists(fname):
            try:
                with open(fname, encoding="Utf-8") as inf:
                    if inf.read() == newdat:
                        return
            except OSError:
                pass
        logger.debug(f"Writing stylefile {fname}")
        tmpname = f"{fname}.{os.getpid()}.tmp"
        with open(tmpname, "w", encoding="Utf-8") as outf:
            outf.write(newdat)
        for attempt in range(10):
            try:
                os.replace(tmpname, fname)
                break
            except PermissionError:     # Windows: target held open by a reader
                if attempt == 9:
                    os.remove(tmpname)
                    raise
                time.sleep(0.2)

    def updatePicList(self, bks=None, priority="Both", output=False):
        return

    def mergeCaptions(self, bk):
        # Serial books (printed one after the other, not side by side) keep separate captions.
        # Parsed as runjob does; this used to read a non-existent widget, so was always "FRT BAK GLO".
        serial = {b for b in re.split(r"[\s,]+", (self.get("t_diglotSerialBooks") or "").strip()) if b}
        return bk not in serial

    def generatePicList(self, procbks=None):
        ab = self.getAllBooks()
        if procbks is None:
            procbks = ab.keys()
        rnd = self.get("c_randomPicPosn")
        cols = 2 if self.get("c_doublecolumn") else 1
        # mrgCptn = self.get("c_diglot2captions", False) # FixMe!
        mrgCptn = False # FixMe!
        sync = self.get("c_protectPicList", False)
        self.picinfos.read_books(procbks, ab, cols=cols, random=rnd, sync=sync)
        if len(self.diglotViews):
            for k, v in self.diglotViews.items():
                if v.picinfos is None:
                    v.picinfos = Piclist(v)
                v.picinfos.read_books(procbks, v.getAllBooks(), cols=cols, random=rnd, sync=sync)
                self.picinfos.merge(v.picinfos, k, mergeCaptions=self.mergeCaptions)
        self.updatePicList(procbks)

    def savePics(self, fromdata=True, force=False):
        if self.readOnly or (not force and self.configLocked()):
            return False
        changed = False
        # In a diglot the config's own piclist gets just the main side, for when it is printed on its own
        pinfo = self.picinfos.side("L") if len(self.diglotViews) and self.picinfos is not None else self.picinfos
        if pinfo is not None and pinfo.loaded:
            changed = changed or pinfo.out(os.path.join(self.project.srcPath(self.cfgid),
                                    "{}-{}.piclist".format(self.project.prjid, self.cfgid)))
        if len(self.diglotViews):
            changed = changed or self.picinfos.out(os.path.join(self.project.srcPath(self.cfgid),
                                    "{}-{}-diglot.piclist".format(self.project.prjid, self.cfgid)))
        changed = changed or self.picChecksView.writeCfg(self.project.srcPath(), self.cfgid)

    def loadPics(self, mustLoad=True, fromdata=True, force=False):
        if self.loadingConfig:
            return
        if self.picinfos is None or force:
            # A fresh list: turning diglot on or off changes which file it is read from
            # (and clear() would keep the pictures already read)
            self.picinfos = Piclist(self, diglot=len(self.diglotViews) != 0)
        if not self.get("c_includeillustrations"):
            return
        res = None
        if self.picinfos.load_files(self, base=None):
            return
        if len(self.diglotViews):
            for k, v in self.diglotViews.items():
                # self.digbasepics[k] = Piclist(self)
                # self.digbasepics[k].load_files(self)
                if v.picinfos is None:
                    v.picinfos = Piclist(v)
                v.picinfos.load_files(v)
                self.picinfos.merge(v.picinfos, k, mergeCaptions=self.mergeCaptions)
        elif mustLoad:
            self.onGeneratePicListClicked(None)
            
    def onGeneratePicListClicked(self, btn):
        pass

    def copyrightKey(self, code):
        ''' The copyrights table entry name for an illustration code or prefix, "" if unknown. '''
        if not self.copyrightInfo or not len(self.copyrightInfo):
            self.readCopyrights()
        return copyrightKey(self.copyrightInfo['copyrights'], code)

    def copyrightFor(self, code):
        ''' The copyright, artist and media information for an illustration code or prefix,
            or None if its publisher is not known. '''
        k = self.copyrightKey(code)
        return self.copyrightInfo['copyrights'][k] if k else None

    def _workFilename(self, bk):
        """ The name a book's working files are made from, or for a module given by its path,
            that of its flattened text (texmodel.flattenModule), which TeX reads as the book """
        fname = self.getBookFilename(bk, self.project.prjid)
        if fname is None and bk is not None and any(x in "./\\" for x in bk):
            fname = os.path.basename(bk)
            doti = fname.rfind(".")
            fname = fname[:doti] + "-flat" + fname[doti:] if doti > 0 else fname + "-flat"
        return fname

    def getDraftFilename(self, bk, ext=".piclist"):
        fname = self._workFilename(bk)
        if fname is None:
            return None
        cname = "-" + (self.cfgid or "Default")
        doti = fname.rfind(".")
        res = fname[:doti] + cname + fname[doti:] + ext if doti > 0 else fname + cname + ext
        return res

    def getAdjListFilename(self, bk, ext=".adj"):
        fname = self._workFilename(bk)
        if fname is None:
            return None
        cname = "-" + (self.cfgid or "Default")
        if self.get("c_diglot"):
            cname = cname + "-diglot"
        doti = fname.rfind(".")
        res = fname[:doti] + cname + fname[doti:] + ext if doti > 0 else fname + cname + ext
        return res

    def getLocalTriggerFilename(self, bk, ext="-1.triggers"):
        fname = self.getDraftFilename(bk, ext=ext)
        if len(self.diglotViews):
            fname = re.sub(r"^([^.]*).(.*?)$", r"\1-diglot.\2", fname)
        return fname

    def get_adjlist(self, bk, save=True, gtk=None):
        if bk in self.adjlists:
            adj = self.adjlists[bk]
            adj.reloadIfChanged()       # pick up hand edits to the file, in place (the viewer holds this object)
            return adj
        fname = self.getAdjListFilename(bk)
        if fname is None:
            return None
        fpath = os.path.join(self.project.srcPath(self.cfgid), "AdjLists", fname)
        tname = self.getLocalTriggerFilename(bk)
        tpath = os.path.join(self.project.printPath(self.cfgid), tname)
        # get expansion of regular font
        font_info = self.get("bl_fontR")
        try:
            expand = float(font_info.feats.get('extend', "1"))
        except (ValueError, AttributeError):
            expand = 1
        try:
            minexp = float(self.get("s_shrinktextlimit", "95")) / 100 * expand
        except ValueError:
            minexp = 0.95 * expand
        try:
            maxexp = float(self.get("s_maxtextlimit", "105")) / 100 * expand
        except ValueError:
            maxexp = 1.05 * expand
        centre = 100
        adj = AdjList(round(expand * 100), round(minexp * 100), round(maxexp * 100), gtk=gtk, fname=fpath, tname=tpath)
        if os.path.exists(fpath):
            adj.readAdjlist(fpath)
        self.adjlists[bk] = adj
        return adj

    def generateFrontMatter(self, frtype="basic", inclcover=False):
        destp = self.configFRT()
        if frtype == "basic":
            srcp = os.path.join(pycodedir(), "FRTtemplateBasic.txt")
        elif frtype == "advanced":
            srcp = os.path.join(pycodedir(), "FRTtemplateAdvanced.txt")
        elif frtype == "diglot":
            srcp = os.path.join(pycodedir(), "FRTtemplateDiglot.txt")
        elif frtype == "paratext":
            srcp = self.getBookSrcPath("FRT", self.project.prjid)
            if srcp is None:
                return False

        os.makedirs(os.path.dirname(destp), exist_ok=True)    # config may not be saved yet
        copyfile(srcp, destp)
        return True

    def updateFrontMatter(self, fpath=None, force=True, forcenames={}):
        if fpath is None:
            fpath = self.configFRT()
        fcontent = []
        usedperiphs = set()
        logging.debug(f"Process {fpath}, ensuring peripherals: {self.periphs.keys()}")
        # a periph that brings its own separator replaces the one already in the file, not duplicates it
        newsep = any(v.lstrip().startswith(coverSeparator) for v in self.periphs.values())
        if os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as inf:
                skipping = False
                for l in inf.readlines():
                    if newsep and l.strip() == coverSeparator:
                        continue
                    if l.strip().startswith(r"\periph"):
                        m = re.match(r'\\periph ([^|]+)\s*(?:\|.*?id\s*=\s*"([^"]+?)")?', l)
                        if m:
                            fullname = m.group(1).strip().lower()
                            periphid = m.group(2) or _periphids.get(fullname, fullname)
                            usedperiphs.add(periphid)
                            if (force or periphid in forcenames) and periphid in self.periphs:
                                fcontent.append(self.periphs[periphid].strip())
                                skipping = True
                            else:
                                skipping = False
                    if not skipping:
                        fcontent.append(l.strip())
        for k, v in self.periphs.items():
            if k not in usedperiphs:
                fcontent.append(v.strip())
        self.periphs = {}
        os.makedirs(os.path.dirname(fpath), exist_ok=True)    # config may not be saved yet
        with open(fpath, "w", encoding="utf-8") as outf:
            outf.write("\n".join(fcontent))

    @staticmethod
    def _coverPeriphId(line):
        ''' The id of a cover periph (including the old "cover" and "spine" names) if line starts one, else None '''
        line = line.strip()
        if not line.startswith(r"\periph"):
            return None
        m = re.match(r'\\periph ([^|]+)\s*(?:\|.*?id\s*=\s*"([^"]+?)")?', line)
        if not m:
            return None
        fullname = m.group(1).strip().lower()
        periphid = m.group(2) or _periphids.get(fullname, fullname)
        return periphid if periphid.startswith("cover") or periphid == "spine" else None

    def coverPeriphsInFrontMatter(self, fpath=None):
        ''' The ids of any cover periphs in the local front matter '''
        if fpath is None:
            fpath = self.configFRT()
        res = []
        if fpath is not None and os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as inf:
                for l in inf.readlines():
                    pid = self._coverPeriphId(l)
                    if pid is not None:
                        res.append(pid)
        return res

    def coverPeriphText(self, fpath=None):
        ''' The cover periphs from the local front matter, without blank lines or the wizard's separator '''
        if fpath is None:
            fpath = self.configFRT()
        res = []
        if fpath is not None and os.path.exists(fpath):
            collecting = False
            with open(fpath, encoding="utf-8") as inf:
                for l in inf.readlines():
                    s = l.strip()
                    if s == coverSeparator:
                        continue
                    if s.startswith(r"\periph"):
                        collecting = self._coverPeriphId(s) is not None
                    if collecting and len(s):
                        res.append(s)
        return "\n".join(res)

    def coverFingerprint(self):
        ''' A short summary of the cover styles and periphs, to spot changes made outside the Cover Wizard '''
        txt = self.styleEditor.coverStyleText() + "\n--\n" + self.coverPeriphText()
        return hashlib.sha256(txt.encode("utf-8")).hexdigest()[:16]

    def removeCoverPeriphs(self, fpath=None):
        ''' Take the cover periphs (and the Cover Wizard's separator) out of the local front matter '''
        if fpath is None:
            fpath = self.configFRT()
        if fpath is None or not os.path.exists(fpath):
            return []
        with open(fpath, encoding="utf-8") as inf:
            lines = inf.read().splitlines()
        res = []
        removed = []
        skipping = False
        for l in lines:
            if l.strip() == coverSeparator:
                removed.append("separator")
                continue
            if l.strip().startswith(r"\periph"):
                pid = self._coverPeriphId(l)
                skipping = pid is not None
                if skipping:
                    removed.append(pid)
            if not skipping:
                res.append(l)
        if len(removed):
            while len(res) and not res[-1].strip():
                res.pop()
            with open(fpath, "w", encoding="utf-8") as outf:
                outf.write("\n".join(res) + "\n")
        return removed

    def isPeriphInFrontMatter(self, fpath=None, periphnames=[]):
        if fpath is None:
            fpath = self.configFRT()
        usedperiphs = set()
        if os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as inf:
                for l in inf.readlines():
                    if l.strip().startswith(r"\periph"):
                        m = re.match(r'\\periph ([^|]+)\s*(?:\|.*?id\s*=\s*"([^"]+?)")?', l)
                        if m:
                            fullname = m.group(1).strip().lower()
                            periphid = m.group(2) or _periphids.get(fullname, fullname)
                            if periphid in periphnames:
                                return True
        return False

    def onFindMissingCharsClicked(self, btn_findMissingChars):
        count = collections.Counter()
        prjid = self.get("fcb_project")
        bks = self.getBooks()
        for bk in bks:
            fpath = self.getBookSrcPath(bk, prjid)
            if fpath is not None:
                with open(fpath, "r", encoding="utf-8") as inf:
                    # Strip out all markers themselves, and English content fields
                    sfmtxt = inf.read()
                    sfmtxt = re.sub(r'\\id .+?(?=\r?\n)', '', sfmtxt)
                    sfmtxt = re.sub(r'\\rem .+?\r?\n', '', sfmtxt)
                    # throw out illustration markup, BUT keep the caption text (USFM2 + USFM3)
                    sfmtxt = re.sub(r'\\fig (.*\|){5}([^\\]+)?\|[^\\]+\\fig\*', '\2', sfmtxt) 
                    sfmtxt = re.sub(r'\\fig ([^\\]+)?\|.*src=[^\\]+\\fig\*', '\1', sfmtxt) 
                    sfmtxt = re.sub(r'\\[+a-z]+\d?\*? ?', '', sfmtxt) # remove all \sfm codes
                    sfmtxt = re.sub(r'[0-9]', '', sfmtxt) # remove all digits
                    bkcntr = collections.Counter(sfmtxt)
                    count += bkcntr
        # slist = sorted(count.items(), key=lambda pair: pair[0])
        # f = TTFont(*self.get("bl_fontR"))
        f = self.get("bl_fontR").getTtfont()
        allchars = ''.join([i[0] for i in count.items()])
        if self.get("fcb_glossaryMarkupStyle") == "fb":
            allchars += "\u2e24\u2e25"
        if self.get("fcb_glossaryMarkupStyle") == "fc":
            allchars += "\u230a\u230b"
        if self.get("fcb_glossaryMarkupStyle") == "cc":
            allchars += "\u231e\u231f"
        missing = f.testcmap(allchars)
        self.set("t_missingChars", ' '.join(missing))
        return missing

    def onFontExtraRclicked(self, bl_fontExtraR):
        self.getFontNameFace("bl_fontExtraR")
        finfor = self.get('bl_fontR')
        finfoe = self.get('bl_fontExtraR')
        if finfor.name == finfoe.name:
            self.doError(_("The Fallback Font needs to be something other than the Regular Font."),
                         _("Please select a different Font."))
        else:
            f = finfoe.getTtfont()
            msngchars = self.get("t_missingChars") # .split(" ")
            msngchars = spclChars = re.sub(r"\\[uU]([0-9a-fA-F]{4,6})", lambda m:chr(int(m.group(1), 16)), msngchars)
            stillmissing = f.testcmap(msngchars)
            if len(stillmissing):
                self.doError(_("The Fallback Font just selected does NOT support all the missing characters listed."),
                             _("Please select a different Font."))

    def getExtOrder(self):
        # If the preferred image type(s) has(have) been specified, parse that string
        imgord = self.get("t_imageTypeOrder").lower()
        extOrder = re.sub("[ ,;/><]"," ",imgord).split()
        if not len(extOrder): # If the user hasn't defined a specific order then we can assign this
            if self.get("c_useLowResPics"): # based on whether they prefer small/compressed image formats
                extOrder = ["jpg", "jpeg", "png", "tif", "tiff", "bmp", "pdf"] 
            else:                              # or prefer larger high quality uncompressed image formats
                extOrder = ["pdf", "bmp", "tiff", "tif", "png", "jpeg", "jpg"] # reverse order
        return extOrder

    def finished(self, passed=True):
        pass

    def incrementProgress(self, inproc=False, stage="pr", run=0):
        pass

    def getStyleSheets(self, cfgname=None, generated=False, prj=None, subdir=""):
        if prj is None:
            prj = self.project
        if prj is None:
            return []
        res = []
        if cfgname is None:
            cfgname = self.cfgid
        cpath = prj.srcPath(cfgname)
        res.append(os.path.join(self.scriptsdir, "usfm_sb.sty"))
        res.append(os.path.join(self.scriptsdir, "ptx2pdf.sty"))
        if self.get('c_useCustomSty'):
            res.append(os.path.join(prj.path, "custom.sty"))
        if cpath is not None:
            if self.get('c_useModsSty'):
                fp = os.path.join(cpath, subdir, "ptxprint-mods.sty")
                if os.path.exists(fp):
                    res.append(fp)
            res.append(os.path.join(cpath, subdir, "ptxprint.sty"))
        logger.debug(f"getStyleSheets: {res=}")
        return res

    def getallfonts(self):
        allfonts = set()
        for k, v in TexModel._fonts.items():
            if v[1] is None or self.get(v[1]):
                font_info = self.get(v[0])
                if font_info is None: continue
                f = font_info.getTtfont()
                if f.filename is None: continue
                allfonts.add(f.filename)
        for k, v in self.styleEditor.sheet.items():
            font_info = v.get('font', self.styleEditor.basesheet.get(k, {}).get('font', None))
            if font_info is None and 'fontname' in v:
                font_info = FontRef.fromTeXStyle(v)
            if font_info is not None:
                f = font_info.getTtfont()
                if f.filename is None: continue
                allfonts.add(f.filename)
        return allfonts

    def getallmappings(self):
        """ Returns the TECkit mappings (as given in mapping=) that our fonts and styles ask for """
        fontrefs = [self.get(v[0]) for v in TexModel._fonts.values() if v[1] is None or self.get(v[1])]
        for k, v in self.styleEditor.sheet.items():
            font_info = v.get('font', self.styleEditor.basesheet.get(k, {}).get('font', None))
            if font_info is None and 'fontname' in v:
                font_info = FontRef.fromTeXStyle(v)
            fontrefs.append(font_info)
        return set(f.feats['mapping'] for f in fontrefs if f is not None and f.feats.get('mapping', None))

    def _getProject(self, prjwname):
        impgui = self.get(prjwname, sub=1)
        if impgui is None or not len(impgui):
            impname = self.get(prjwname)
            impprj = self.prjTree.findProject(impname)
        else:
            impprj = self.prjTree.getProject(impgui)
        return impprj

    def createView(self, prj, cfgid):
        res = ViewModel(self.prjTree, self.userconfig, self.scriptsdir)
        res.setPrjid(prj.prjid, prj.guid)
        res.setConfigId(cfgid)
        return res

    def createDiglotView(self, suffix="R", inserting=False):
        self.setPrintBtnStatus(2)
        if suffix not in self.polyglots:
            return None
        prjguid = self.polyglots[suffix].prjguid
        prj = self.prjTree.getProject(prjguid, name=self.polyglots[suffix].prj)
        cfg = self.polyglots[suffix].cfg
        if prj is None or cfg is None:
            raise ValueError(f"No Config found for Diglot [{suffix}]")
            self.setPrintBtnStatus(2, _("No layout found for Diglot [{suffix}]").format(suffix=suffix))
            digview = None
        else:
            digview = ViewModel(self.prjTree, self.userconfig, self.scriptsdir)
            digview.readOnly = self.readOnly        # (before it reads its config)
            digview.isDiglot = True
            digview.setPrjid(prj.prjid, prj.guid)
            if cfg is None or cfg == "" or not digview.setConfigId(cfg):
                digview = None
        if digview is None:
            self.setPrintBtnStatus(2, _("No layout found for diglot: {cfg}").format(cfg=cfg))
        else:
            digview.isDiglot = True
            digview.digSuffix = suffix
            self.digSuffix = suffix
            self.diglotViews[suffix] = digview
            if inserting and self.picinfos:
                if digview.picinfos is None:
                    digview.picinfos = Piclist(digview)
                    digview.picinfos.load_files(digview)
                self.picinfos.merge(digview.picinfos, suffix, mergeCaptions=self.mergeCaptions)
        return digview

    def removeDiglotView(self, suffix):
        if self.picinfos:
            self.picinfos.unmerge(suffix)
        self.diglotViews.pop(suffix, None)
        self.polyglots.pop(suffix, None)

    def moveDiglot(self, old, new):
        """ A polyglot row's code changed: what it had so far (a new row may have nothing) moves """
        if old in self.diglotViews:
            self.diglotViews[new] = self.diglotViews.pop(old)
        if old in self.polyglots:
            self.polyglots[new] = self.polyglots.pop(old)
            if self.polyglots[new] is not None:
                self.polyglots[new].code = new
        if self.diglotViews.get(new, None) is not None:
            self.reloadDiglotPics(self.diglotViews[new], old, new)
        logger.debug(f"Diglots={self.diglotViews.keys()}, polyglots={self.polyglots.keys()}")
        
    def reloadDiglotPics(self, digView, old, new):
        self.picinfos.unmerge(old)
        if digView.picinfos is None or not digView.picinfos.pics:
            digView.picinfos = Piclist(digView)
            digView.picinfos.load_files(digView)
        self.picinfos.merge(digView.picinfos, new, mergeCaptions=self.mergeCaptions)

    def setupPicinfos(self, picinfos=None, diglots=True):
        if picinfos is None:
            picinfos = self.picinfos
        vlist = [self]
        if diglots:
            vlist = vlist + list(self.diglotViews.values())
        for i, v in enumerate(vlist):
            exclusive = v.get("c_exclusiveFiguresFolder")
            fldr      = v.get("lb_selectFigureFolder", "") if v.get("c_useCustomFolder") else ""
            imgorder  = v.get("t_imageTypeOrder")
            lowres    = v.get("r_pictureRes") == "Low"
            picinfos.build_searchlist(figFolder=fldr, exclusive=exclusive, imgorder=imgorder, lowres=lowres, append=i!=0)

    def _getArchiveFiles(self, books, project=None, cfgid=None, xdv=None, fontprjid=None):
        sfiles = {'c_useCustomSty': "custom.sty",
                  # should really parse changes.txt and follow the include chain, sigh
                  'c_usePrintDraftChanges': "PrintDraftChanges.txt",
                  'c_strongsShowInText': ["TermRenderings.xml", "WordAnalyses.xml"],
                  None: "picChecks.txt"}
        res = {}
        cfgchanges = {}
        tmpfiles = []
        pictures = set()
        if project is None:
            project = self.project
        prjid = project.prjid
        if cfgid is None:
            cfgid = self.cfgid
        baseprj = self.project
        baseprjid = baseprj.prjid
        basecfpath = baseprjid + "/shared/ptxprint/" + self.cfgid
        interlang = self.get("t_interlinearLang") if self.get("c_interlinear") else None
        txldir = os.path.join("pluginData", "Transcelerator", "Transcelerator")

        def bname(s, prefix=''):
            res = os.path.basename(s)
            if res == ".":
                return prefix
            if prefix:
                res = prefix + "/" + res
            if os.path.sep == "/":
                return res.replace("\\", "/")
            else:
                return res.replace("/", "\\")

        # pictures and texts
        fpath = baseprj.path
        scope = self.get("r_book")
        if scope == "module":
            bk = books[0]
            bkname = bname(bk)
            res[os.path.join(fpath, bk)] = baseprjid + "/" + bkname
            cfgchanges['btn_chooseBibleModule'] = (Path("${prjdir}/"+bkname), "moduleFile")
            cfgchanges['lb_bibleModule'] = bkname
            if not bk.lower().endswith(".md"):     # a Markdown module refers to no scripture books
                usfms = self.get_usfms()
                mod = Module(os.path.join(fpath, bk), usfms, None)
                books.extend(mod.getBookRefs())
        for bk in books + ['INT']:
            fname = self.getBookSrcPath(bk, baseprjid, project=baseprj)
            if fname is not None:
                res[fname] = bname(fname, baseprjid)
            if interlang is not None:
                intpath = "Interlinear_{}".format(interlang)
                intfile = "{}_{}.xml".format(intpath, bk)
                res[os.path.join(fpath, intpath, intfile)] = os.path.join(baseprjid, intpath, intfile)
            if self.get("c_txlQuestionsInclude"):
                txlfile = os.path.join(txldir, "Translated Checking Questions for {}.xml".format(bk))
                res[os.path.join(fpath, txlfile)] = baseprjid + "/" + txlfile.replace("\\", "/")
        # glossary footnotes are taken from the GLO book, even if it isn't printed
        if self.get("c_glossaryFootnotes"):
            fname = self.getBookSrcPath("GLO", baseprjid, project=baseprj)
            if fname is not None:
                res[fname] = bname(fname, baseprjid)
        exclFigsFolder = self.get("c_exclusiveFiguresFolder")
        if self.picinfos is not None:
            self.setupPicinfos()
            self.picinfos.getFigureSources()
        if self.get("c_useCustomFolder"): # What is happening here? and why? (shouldn't it happen above before we getFigureSources?)
            cfgchanges["btn_selectFigureFolder"] = (Path("figures"), "customFigFolder")
            cfgchanges["c_useCustomFolder"] = (False, None)
        pathkey = 'srcpath'
        picbooks = set(books + ["FRT", "COV", "MOD"])  # as RunJob gathers pictures
        if self.picinfos is not None:
            for f in (p[pathkey] for p in self.picinfos.get_pics() if pathkey in p and p['anchor'][:3] in picbooks):
                    res[f] = bname(f, prjid+"/local/figures")
        xrfile = self.customXRfile
        if xrfile is not None and os.path.isfile(str(xrfile)):
            res[str(xrfile)] = bname(str(xrfile), baseprjid)
            cfgchanges["btn_selectXrFile"] = (Path(bname(str(xrfile), "${prjdir}")), "customXRfile")

        # piclists (PicLists/, the job piclist and picChecks.txt) are in the config tree, taken below

        if xdv is not None and os.path.exists(xdv):
            allfonts, extrapics = procxdv(xdv)
            for p in extrapics:
                if p not in res:
                    res[p] = bname(p, prjid+"/local/figures")
        else:
            allfonts = set()

        # borders
        for k, v in Borders.items():
            if self.get(k):
                islist = v[2].startswith("\\")
                fname = getattr(self, v[0], (None if islist else v[2]))
                if v[0] == "watermarks" and fname is None:
                    fname = "A5-CopyrightWatermark.pdf"
                if fname is None: continue
                multiple = isinstance(fname, (list, tuple))
                newnames = []
                for f in (fname if multiple else [fname]):
                    if isinstance(f, str):
                        f = Path(f)
                    if not saferelpath(f.as_posix(), os.path.join(pycodedir(), "PDFassets")).startswith(".."):
                        newnames.append(f)      # ${pdfassets} comes with PTXprint
                        continue
                    name = res.get(f.as_posix(), "").rsplit("/", 1)[-1] or f.name
                    if f.as_posix() not in res:
                        # files from different folders may have the same name: keep both
                        used = set(res.values())
                        i = 1
                        while baseprjid + "/shared/ptxprint/" + name in used:
                            i += 1
                            name = "{}_{}{}".format(f.stem, i, f.suffix)
                    res[f.as_posix()] = baseprjid + "/shared/ptxprint/" + name
                    newnames.append(Path("${prjdir}/shared/ptxprint/" + name))
                # FrontPDFs and BackPDFs are lists, and must stay so
                cfgchanges[v[3]] = (newnames if multiple else newnames[0], v[0])

        # fonts. They all go where the archive's fonts.conf looks: the main project's shared/fonts,
        # even those of a diglot's other project.
        fontprjid = fontprjid or prjid
        allfonts.update(self.getallfonts())
        mappings = self.getallmappings()
        # Stylesheets other than ours (custom.sty, ptxprint-mods.sty) can ask for fonts too.
        for sty in self.getStyleSheets()[:-1]:
            if saferelpath(sty, self.scriptsdir).startswith(".."):
                for k, v in self.styleEditor._read_styfile(sty).items():
                    if v.get('font', None) is None:
                        continue
                    if v['font'].feats.get('mapping', None):
                        mappings.add(v['font'].feats['mapping'])
                    f = v['font'].getTtfont()
                    if f is None or f.filename is None:
                        logger.warning(f"Can't find font {v.get('fontname')} for {k} in {sty} to archive")
                        continue
                    allfonts.add(f.filename)

        for v in allfonts:
            # res[v] = bname(v, prjid + "/local/ptxprint/" + cfgid + "/fonts")
            res[v] = bname(v, fontprjid + "/shared/fonts")

        if baseprjid:
            mdir = os.path.join(self.project.path, "shared", "fonts", "mappings")
            if os.path.exists(mdir):
                for f in os.listdir(mdir):
                    if f == ".uuid":
                        continue
                    res[os.path.join(mdir, f)] = fontprjid + "/shared/fonts/mappings/" + f

        # mappings the fonts ask for, as XeTeX finds them: relative to shared/fonts, or ours
        sfonts = os.path.join(self.project.path, "shared", "fonts")
        for m in mappings:
            m = m.replace("\\", "/")
            mfile = m if m.lower().endswith(".tec") else m + ".tec"
            if os.path.isfile(os.path.join(sfonts, mfile)):
                res[os.path.join(sfonts, mfile)] = fontprjid + "/shared/fonts/" + mfile
            elif os.path.isabs(m) or not os.path.isfile(os.path.join(self.scriptsdir, mfile)):
                logger.warning(f"Can't find font mapping {m} to archive")

        # Files that TeX and the changes reader find from references in other files. Those inside
        # the project keep their place. Those outside it are moved into the config's external/
        # and the reference to them is rewritten.
        prjpath = os.path.abspath(baseprj.path)
        workdir = os.path.abspath(baseprj.printPath(self.cfgid))
        extdir = "shared/ptxprint/" + self.cfgid + "/external"
        placed = {}
        stylechanges = []
        def placefile(fpath):
            """ Returns (path relative to the project, whether it moved) and adds it to the archive """
            fpath = os.path.abspath(fpath)
            if fpath in placed:
                return placed[fpath]
            rel = saferelpath(fpath, prjpath).replace("\\", "/")
            if not rel.startswith("..") and not os.path.isabs(rel):
                result = (rel, False)
            else:
                name = os.path.basename(fpath)
                used = set(r for r, m in placed.values() if m)
                rel = extdir + "/" + name
                i = 1
                while rel in used:
                    rel = "{}/{}_{}".format(extdir, i, name)
                    i += 1
                result = (rel, True)
            placed[fpath] = result
            res[fpath] = baseprjid + "/" + result[0]
            return result

        def replacefile(fpath, text):
            """ Archive this text in place of fpath's contents """
            dest = baseprjid + "/" + placefile(fpath)[0]
            for k in [k for k, v in res.items() if v == dest]:
                del res[k]
            tmpf = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False)
            tmpf.write(text)
            tmpf.close()
            res[tmpf.name] = dest
            tmpfiles.append(tmpf.name)

        # sidebar and cover images. TeX looks for them from the working directory.
        def archiveimage(val, where):
            """ Returns the new reference to the image, or None if it needn't change """
            if val is None or not len(val):
                return None
            ipath = os.path.abspath(os.path.join(workdir, val))
            if not os.path.isfile(ipath):
                logger.warning(f"Can't find {val} for {where} to archive")
                return None
            rel, moved = placefile(ipath)
            return "../../../" + rel if moved or os.path.isabs(val) else None

        # in our stylesheet (keys are held lower case)
        mystyles = self.styleEditor.copy()
        for k, v in mystyles.sheet.items():
            for a in ('bgimage', 'fgimage'):
                newval = archiveimage(v.get(a, None), k)
                if newval is not None:
                    mystyles.setval(k, a, newval)

        # in the other stylesheets we use that are archived: custom.sty, ptxprint-mods.sty
        imgre = re.compile(r'^(\s*\\(?:BgImage|FgImage)\s+)("?)(.*?)\2\s*$')
        for sty in self.getStyleSheets()[:-1]:
            if not saferelpath(sty, self.scriptsdir).startswith("..") or not os.path.isfile(sty):
                continue
            with open(sty, encoding="utf-8", errors="replace") as inf:
                lines = inf.readlines()
            changed = False
            for i, l in enumerate(lines):
                m = imgre.match(l)
                if m:
                    newval = archiveimage(m.group(3).replace("\\ ", " "), sty)
                    if newval is not None:
                        lines[i] = '{}"{}"\n'.format(m.group(1), newval)
                        changed = True
            if changed:
                stylechanges.append((sty, "".join(lines)))


        tmpfile = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline=None, delete=False)
        mystyles.output_diffile(tmpfile, inArchive=True)
        tmpfile.close()
        res[tmpfile.name] = basecfpath + "/ptxprint.sty"
        tmpfiles.append(tmpfile.name)

        # config files - take the whole tree even if not needed
        ppath = self.project.srcPath(self.cfgid)
        for dp, dn, fn in os.walk(ppath):
            op = os.path.join(basecfpath, saferelpath(dp, ppath))
            for f in fn:
                if f not in ('ptxprint.sty', 'ptxprint.cfg') or dp != ppath:
                    res[os.path.join(dp, f)] = os.path.join(op, f)
        sp = os.path.join(self.project.path, 'shared', 'ptxprint')
        for f in os.listdir(sp):
            fp = os.path.join(sp, f)
            if os.path.isfile(fp):
                res[fp] = os.path.join(baseprjid, 'shared', 'ptxprint', f)

        # special config files not in config tree
        for t, b in sfiles.items():
            if isinstance(t, str) and not self.get(t): continue
            c = [b] if isinstance(b, str) else b
            for a  in c:
                s = os.path.join(self.project.path, a)
                if os.path.exists(s):
                    res[s] = baseprjid + "/" + a

        if interlang is not None:
            res[os.path.join(fpath, 'Lexicon.xml')] = baseprjid + '/Lexicon.xml' 

        # cross references from the project's Strong's renderings
        if self.get("fcb_xRefExtListSource") == "strongs_proj":
            res[os.path.join(fpath, 'TermRenderings.xml')] = baseprjid + '/TermRenderings.xml'

        script = self.customScript
        if script and os.path.isfile(str(script)):     # only a real script, not a folder or a stale name
            res[script] = bname(script, baseprjid)
            cfgchanges["btn_selectScript"] = (Path(bname(script, "${prjdir}")), "customScript")
            # and the modules it imports from beside it
            try:
                with open(script, encoding="utf-8") as inf:
                    scripttext = inf.read()
            except (OSError, UnicodeDecodeError):   # e.g. an .exe
                scripttext = ""
            sdir = os.path.dirname(str(script))
            for m in re.finditer(r"^\s*(?:from\s+(\w+)|import\s+([\w \t,]+))", scripttext, flags=re.M):
                for mod in (m.group(1) or m.group(2)).split(","):
                    mpath = os.path.join(sdir, mod.strip() + ".py")
                    if mod.strip() and os.path.isfile(mpath):
                        res[mpath] = baseprjid + "/" + mod.strip() + ".py"

        pts = self._getPtSettings(prjid=baseprjid)
        ptres = pts.getArchiveFiles()
        for k, v in ptres.items():
            res[k] = baseprjid + "/" + v

        for sty, text in stylechanges:
            replacefile(sty, text)

        # changes.txt include chain. Includes are relative to the including file, and $PRJDIR works.
        cfgdir = self.project.srcPath(self.cfgid)
        incre = re.compile(r"^(\s*include\s+)(['\"])(.*?)\2")
        def archivechanges(fpath, seen):
            if fpath in seen or not os.path.isfile(fpath):
                return
            seen.add(fpath)
            frommoved = placefile(fpath)[1]
            with open(fpath, encoding="utf-8", errors="replace") as inf:
                lines = inf.readlines()
            changed = False
            for i, l in enumerate(lines):
                m = incre.match(l)
                if not m:
                    continue
                ref = m.group(3)
                incpath = os.path.abspath(os.path.join(os.path.dirname(fpath), ref.replace("$PRJDIR", prjpath)))
                if not os.path.isfile(incpath):     # e.g. the PrintDraftChanges.txt every changes.txt includes
                    logger.info(f"Can't find {ref} included from {fpath} to archive")
                    continue
                increl, moved = placefile(incpath)
                archivechanges(incpath, seen)
                if moved or frommoved or (os.path.isabs(ref) and "$PRJDIR" not in ref):
                    lines[i] = l[:m.start(3)] + "$PRJDIR/" + increl + l[m.end(3):]
                    changed = True
            if changed:
                replacefile(fpath, "".join(lines))
        if cfgdir is not None:
            archivechanges(os.path.join(cfgdir, "changes.txt"), set())

        # Files the TeX in ptxprint-mods.tex and ptxprint-premods.tex pulls in, from the working directory
        texre = re.compile(r'\\(input|includeifpresent|XeTeXpicfile|XeTeXpdffile|includepdf)(?![A-Za-z@])\s*'
                           r'(?:\{\s*"?([^}"]*?)"?\s*\}|"([^"]*)"|([^\s{}"\\%]+))')
        def archivetex(fpath, seen):
            if fpath in seen or not os.path.isfile(fpath):
                return
            seen.add(fpath)
            frommoved = placefile(fpath)[1]
            with open(fpath, encoding="utf-8", errors="replace") as inf:
                lines = inf.readlines()
            changed = False
            for i, l in enumerate(lines):
                c = re.search(r"(?<!\\)%", l)
                code = l[:c.start()] if c else l
                for m in reversed(list(texre.finditer(code))):
                    g = next(j for j in (2, 3, 4) if m.group(j) is not None)
                    ref = m.group(g)
                    tpath = os.path.abspath(os.path.join(workdir, ref))
                    if not os.path.isfile(tpath) and os.path.isfile(tpath + ".tex"):
                        tpath += ".tex"
                    if not os.path.isfile(tpath):
                        continue        # on TEXINPUTS, i.e. ours, or missing anyway
                    if not saferelpath(tpath, self.scriptsdir).startswith(".."):
                        continue
                    trel, moved = placefile(tpath)
                    if tpath.lower().endswith(".tex"):
                        archivetex(tpath, seen)
                    if moved or os.path.isabs(ref):
                        newref = "../../../" + trel
                        if g == 4 and " " in newref:
                            newref = '"' + newref + '"'
                        l = l[:m.start(g)] + newref + l[m.end(g):]
                        changed = True
                lines[i] = l
            if changed:
                replacefile(fpath, "".join(lines))
        if cfgdir is not None:
            for t in ("ptxprint-premods.tex", "ptxprint-mods.tex"):
                archivetex(os.path.join(cfgdir, t), set())
        return (res, cfgchanges, tmpfiles)

    def createArchive(self, filename=None, nobuild=False, for_test=False, in_memory=False):
        if in_memory:
            filename = BytesIO()
        else:
            if filename is None:
                filename = os.path.join(self.project.printPath(self.cfgid), "ptxprintArchive.zip")
            if not filename.lower().endswith(".zip"):
                filename += ".zip"
            try:
                os.makedirs(os.path.dirname(os.path.abspath(filename)), exist_ok=True)
            except OSError as e:
                self.doError(_("Error: Cannot create Archive!"),
                             secondary=_("Can't make the folder for it: {}").format(e))
                return
        self._archiveForTest = for_test
        try:
            self.zf = ZipFile(filename, mode="w", compression=ZIP_DEFLATED)  # need at least python 3.7 for: compresslevel=9
        except PermissionError:
            self.doError(_("Error: Cannot create Archive!"), secondary=_("The ZIP file seems to be open in another program."))
            return
        except OSError as e:
            self.doError(_("Error: Cannot create Archive!"), secondary=str(e))
            return
        temps = []
        if not nobuild:
            from ptxprint.runjob import RunJob
            runjob = RunJob(self, self.scriptsdir, self.scriptsdir, self.args, inArchive=True)
            runjob.doit(noview=True)
            res = runjob.wait()
        else:
            runjob = None
            res = 0
        found = False
        # TODO: include burst pdfs
        xdvfile = None
        for a in (".pdf", ".html"):
            for d in ('', '..'):
                for x in self.tempFiles:
                    if x and x.endswith(".xdv"):
                        xdvfile = x
                        f = os.path.join(os.path.dirname(x), d, os.path.basename(x).replace(".xdv", a))
                        if not found and os.path.exists(f):
                            temps.append(f)
                            break
        self._archiveAdd(self.zf, self.getBooks(files=True), xdv=xdvfile)
        working_dir = self.project.printPath(self.cfgid)
        if len(self.diglotViews):
            for k, v in self.diglotViews.items():
                if v is None:
                    v = self.createDiglotView(k)
                if v is not None:
                    v._archiveForTest = for_test
                    v._archiveAdd(self.zf, self.getBooks(files=True) + ['INT'], parent=v.project, parentcfg=self.cfgid,
                                  fontprjid=self.project.prjid)
                ipf = os.path.join(working_dir, f"diglot_{k}.sty")
                if os.path.exists(ipf):
                    self._writearchive(self.zf, ipf, os.path.join(self.project.prjid, saferelpath(ipf, self.project.path)), for_test=True)
        for f in set(self.tempFiles + ([] if runjob is None else runjob.picfiles) + temps):
            pf = os.path.join(working_dir, f)
            if os.path.exists(pf):
                outfname = saferelpath(pf, self.project.path)
                self._writearchive(self.zf, pf, os.path.join(self.project.prjid, outfname), for_test=True)
            else:
                print(pf)
        if not for_test:
            ptxmacrospath = self.scriptsdir
            for dp, d, fs in os.walk(ptxmacrospath):
                for f in fs:
                    if f[-4:].lower() in ('.tex', '.sty', '.tec') and f != "usfm.sty":
                        self._writearchive(self.zf, os.path.join(dp, f), self.project.prjid+"/src/"+os.path.join(saferelpath(dp, ptxmacrospath), f), for_test=True)
            # and the ornaments the job used, as TeX logged inputting them
            for t in self.tempFiles:
                logf = os.path.join(working_dir, t[:-4] + ".log") if t.endswith(".tex") else None
                if logf is None or not os.path.exists(logf):
                    continue
                with open(logf, encoding="utf-8", errors="replace") as inf:
                    for m in re.finditer(r'\(("?)([^()"\n]+?\.pgf)\1', inf.read()):
                        fpath = os.path.join(working_dir, m.group(2))
                        if os.path.isfile(fpath):
                            self._writearchive(self.zf, fpath, self.project.prjid+"/src/contrib/ornaments/"+os.path.basename(fpath), for_test=True)
        self._archiveSupportAdd(self.zf, [x for x in self.tempFiles if x.endswith(".tex")])

        test_userconfig = copy.deepcopy(self.userconfig)
        test_userconfig.remove_section('projectdirs')

        with StringIO() as ss:
            test_userconfig.write(ss)
            ss.seek(0)
            userconfig_str = ss.read()
        self.zf.writestr(f'{self.project.prjid}/ptxprint_user.cfg', userconfig_str)

        if not for_test:
            self.zf.close()
        if res:
            self.doError(_("Warning: The print job failed, and so the archive is incomplete"))
        self.finished()

        if in_memory:
            return filename

    def _writearchive(self, zf, ifile, fname, for_test=False):
        # for_test is unused: only an archive made for a GUI test leaves out local/
        if getattr(self, '_archiveForTest', False):
            p = pathlib.Path(fname).parts
            if len(p) > 1 and p[1] == 'local':
                return  # we can exclude the local subdirectory from the test archive
        # The zip stores names with / (zf.write converts os.sep), so look them up the same way;
        # on Windows a name with \ never matched, and the same file went in twice.
        fname = posixpath.normpath(fname.replace("\\", "/"))
        if fname not in zf.NameToInfo:
            zf.write(ifile, fname)

    def _archiveAdd(self, zf, books, parent=None, parentcfg=None, xdv=None, fontprjid=None):
        entries, cfgchanges, tmpfiles = self._getArchiveFiles(books, project=parent, cfgid=parentcfg, xdv=xdv,
                                                               fontprjid=fontprjid)
        logger.debug(f"{entries=}, {cfgchanges=}, {tmpfiles=}")
        for k, v in entries.items():
            if os.path.exists(k):
                self._writearchive(zf, k, v, for_test=True)
        tmpcfg = {}
        for k,v in cfgchanges.items():
            oldval = self.get(k)        # before it is changed, so that it can be put back
            if not isinstance(v, Path) and len(v) == 2 and v[1] is not None:
                tv = getattr(self, v[1])
                def expand(val):    # expand ${prjdir} etc. so it is written back correctly
                    if isinstance(val, Path) and val.as_posix().startswith("${"):
                        return Path(val.as_posix(), self)
                    return val
                val = [expand(x) for x in v[0]] if isinstance(v[0], list) else expand(v[0])
                setattr(self, v[1], val)
                self.set(k, str(v[0]))
            else:
                tv = None
                self.set(k, v[0] if isinstance(v, tuple) else str(v))   # (value, None) or a plain value
            tmpcfg[k] = (oldval, tv)
        config = self.createConfig()
        configstr = StringIO()
        config.write(configstr)
        zf.writestr(self.project.prjid + "/shared/ptxprint/" + (self.cfgid + "/" if self.cfgid else "") + "ptxprint.cfg",
                    configstr.getvalue())
        configstr.close()
        for k, v in tmpcfg.items():
            self.set(k, v[0])
            if v[1] is not None:
                setattr(self, cfgchanges[k][1], v[1])
        for f in tmpfiles:
            os.unlink(f)

    def _archiveSupportAdd(self, zf, texfiles):
        addfonts = ['SourceCodePro-Regular.ttf']
        for a in addfonts:
            fpath = getfontcache().get('Source Code Pro')
            if fpath is None:
                continue
            self._writearchive(zf, fpath, "{}/shared/fonts/{}".format(self.project.prjid, os.path.basename(fpath)), for_test=True)

        # create a fontconfig
        zf.writestr("{}/fonts.conf".format(self.project.prjid), writefontsconf(None, archivedir=True))
        scriptlines = ["#!/bin/sh", "cd local/ptxprint/{}".format(self.cfgid)]
        logger.debug(texfiles)
        logger.debug(self.tempFiles)
        for t in texfiles:
            if t.endswith("_FRT.SFM"):
                continue
            scriptlines.append("hyph_size=32749 stack_size=32768 FONTCONFIG_FILE=`pwd`/../../../fonts.conf TEXINPUTS=../../../src//:. "
                               "MISCFONTS=../../../shared/fonts:../../../src: xetex {}".format(os.path.basename(t)))
        zinfo = ZipInfo("{}/runtex.sh".format(self.project.prjid))
        zinfo.external_attr = 0o755 << 16
        zinfo.create_system = 3
        zf.writestr(zinfo, "\n".join(scriptlines))
        batfile = r"""@echo off
REM To run this batch script (in Windows) change the extension 
REM from .txt to .bat and then type: runtex.bat <Enter>
cd local\\ptxprint\\{0}
for %%i in (xetex.exe) do set truetex=%%~$PATH:i
if "%truetex%" == "" set truetex=C:\\Program Files\\PTXprint\\ptxprint\\xetex\\bin\\windows\\xetex.exe
set FONTCONFIG_FILE=%cd%\\..\\..\\..\\fonts.conf
set TEXINPUTS=.;%cd%\\..\\..\\..\\src\\;
set hyph_size=32749
set stack_size=32768""".format(self.cfgid)
        for t in texfiles:
            if t.endswith("_FRT.SFM"):
                continue
            batfile += '\nif exist "%truetex%" "%truetex%" {}\ncd ..\\..\\..'.format(os.path.basename(t))
        zf.writestr("{}/runtex.txt".format(self.project.prjid), batfile)

    _includeexts = (".cfg", ".txt", ".adj", ".sfm", ".tex", ".sty", ".piclist")

    def createSettingsZip(self, zfile, prefices=None):
        sdir = self.project.srcPath(self.cfgid)
        for d in (None, 'AdjLists', 'Triggers'):
            ind = sdir if d is None else os.path.join(sdir, d)
            if not os.path.exists(ind):
                continue
            for f in os.listdir(ind):
                if "_override" in f or f == "_runinfo.txt" or os.path.splitext(f)[1].lower() not in self._includeexts:
                    continue
                fpath = os.path.realpath(os.path.join(ind, f))
                if os.path.isfile(fpath):
                    opath = []
                    if prefices is not None:
                        opath.extend(prefices)
                    if d is not None:
                        opath.append(d)
                    opath.append(f)
                    zfile.write(fpath, os.path.join(*opath))
        if len(self.diglotViews):
            for k, v in self.diglotViews.items():
                v.createSettingsZip(zfile, prefices=["_diglot", k])
        return zfile

    def unpackSettingsZip(self, zipdata, prjid, config, configpath):
        inf = BytesIO(zipdata)
        zf = ZipFile(inf, compression=ZIP_DEFLATED)
        os.makedirs(configpath, exist_ok=True)
        zf.extractall(path=configpath)
        cfgf = os.path.join(configpath, "ptxprint.cfg")
        if os.path.exists(cfgf):
            c = configparser.ConfigParser(interpolation=None)
            with open(cfgf, encoding="utf-8", errors="ignore") as inf:
                c.read_file(inf)
            oldprjid = c.get("project", "id", fallback=prjid)
            oldconfig = c.get("config", "name", fallback=config)
            if oldprjid != prjid or oldconfig != config:
                c.set("project", "id", prjid)
                c.set("config", "name", config)
                with open(cfgf, "w", encoding="utf-8") as outf:
                    c.write(outf)
                oldplistfile = os.path.join(configpath, "{}-{}.piclist".format(oldprjid, oldconfig))
                newplistfile = os.path.join(configpath, "{}-{}.piclist".format(prjid, config))
                if os.path.exists(oldplistfile):
                    try:
                        os.remove(newplistfile)
                    except (OSError, FileNotFoundError, PermissionError) as E:
                        logger.debug(f"Unable to delete file: {newplistfile} due to {E}") 
                    os.rename(oldplistfile, newplistfile)
                adjpath = os.path.join(configpath, "AdjLists")
                if os.path.exists(adjpath):
                    for adjf in os.listdir(adjpath):
                        oldadjf = os.path.join(adjpath, adjf)
                        if os.path.exists(oldadjf):
                            newf = adjf.replace("{}-{}".format(oldprjid, oldconfig), "{}-{}".format(prjid, config))
                            newadjf = os.path.join(adjpath, newf)
                            if newadjf != oldadjf:
                                try:
                                    os.remove(newadjf)
                                except (OSError, FileNotFoundError, PermissionError) as E:
                                    logger.debug(f"Unable to delete file: {newadjf} due to {E}") 
                                os.rename(oldadjf, newadjf)

    def importConfig(self, fzip, prefix="", tgtPrj=None, tgtCfg=None):
        ''' Imports another config into this or another view, based on import settings '''
        if prefix is None:
            prefix = ""
        elif not prefix.endswith("/"):
            prefix += "/"
        if tgtPrj.guid != self.project.guid or tgtCfg != self.cfgid:
            view = self.createView(tgtPrj, tgtCfg)
            if tgtPrj.guid == self.project.guid:
                self.project = view.project
        else:
            view = self
        if view.cfgid:      # files below are written straight into the config folder
            view.project.createConfigDir(view.cfgid)
        # The import sets view.loadingConfig while it works. Always put it back: importing into the
        # current config is not followed by a reload, and a stuck flag silently disables every
        # handler that checks it (e.g. the Ornamental Decorations controls never appear).
        wasLoading = getattr(view, "loadingConfig", False)
        try:
            self._importConfigInto(view, fzip, prefix)
        finally:
            view.loadingConfig = wasLoading

    def _importScriptFiles(self, view, fzip, prefix, fname):
        ''' Copies the process script, and the modules it imports from beside it, out of an archive (or
            settings folder) into the target config folder. The archive's selectscript is a ${prjdir}/...
            path that means nothing here, so find it by name: first in the config folder, then at the
            project root (where an archive keeps it), then anywhere. Returns the new path or None. '''
        if not fname:
            return None
        base = os.path.basename(fname.replace("\\", "/"))
        names = {n.replace("\\", "/"): n for n in fzip.namelist()}
        projroot = posixpath.normpath(posixpath.join(prefix, "../../.."))
        projroot = "" if projroot == "." or not prefix else projroot + "/"
        def find(name, dirs):
            for d in dirs:
                if d + name in names:
                    return names[d + name]
            return None
        archname = find(base, [prefix, projroot])
        if archname is None:
            archname = next((n for k, n in names.items() if posixpath.basename(k) == base), None)
        if archname is None:
            logger.warning(f"Missing script {fname} in imported archive")
            return None
        archdir = posixpath.dirname(archname.replace("\\", "/"))
        if archdir:
            archdir += "/"
        cfgdir = view.project.srcPath(view.cfgid)
        copied = {}
        def copyin(aname, fname):
            with fzip.open(aname) as inf:
                dat = inf.read()
            with open(os.path.join(cfgdir, fname), "wb") as outf:
                outf.write(dat)
            copied[fname] = dat
        copyin(archname, base)
        if os.name != "nt":     # runConversion runs anything but a python script as a command
            os.chmod(os.path.join(cfgdir, base), os.stat(os.path.join(cfgdir, base)).st_mode | 0o111)
        # the modules a python script imports from beside it (the archive keeps them next to the script)
        firstline = copied[base].decode("utf-8", errors="replace").lstrip("﻿").split("\n", 1)[0]
        ispython = base.lower().endswith(".py") or re.match(r"^#!.*?(?<=[ /!])python3?", firstline)
        todo = [base] if ispython else []
        while todo:
            scripttext = copied[todo.pop()].decode("utf-8", errors="replace")
            for m in re.finditer(r"^\s*(?:from\s+(\w+)|import\s+([\w \t,]+))", scripttext, flags=re.M):
                for mod in (m.group(1) or m.group(2)).split(","):
                    mod = mod.strip() + ".py"
                    sibling = names.get(archdir + mod)
                    if mod != ".py" and mod not in copied and sibling is not None:
                        copyin(sibling, mod)
                        todo.append(mod)
        return os.path.join(cfgdir, base)

    def _importConfigInto(self, view, fzip, prefix):
        # assemble list of categories to import from ptxprint.cfg
        impAll = self.get("c_impEverything", False)
        hasOther = self.get("c_impOther")
        useCats = set()
        for k, v in ImportCategories.items():
            if not hasOther and k.startswith("c_oth_"):
                continue
            if self.get(k):
                useCats.add(v)
        if hasOther and self.get("c_oth_Variables", False):
            useCats.add("variables")
            useCats.add("pubinfo")     # copyright, licence, colophon, notes - not the whole "meta" category
        logger.debug(f"Importing Categories: {useCats}")
        # import settings with those categories
        config = configparser.ConfigParser(interpolation=None)
        try:
            with zipopentext(fzip, "ptxprint.cfg", prefix=prefix) as inf:
                config.read_file(inf)
        except (KeyError, FileNotFoundError):
            pass
        (oldversion, forcerewrite) = view.versionFwdConfig(config, None)
        view.loadingConfig = True
        view.localiseConfig(config)
        # loadConfig(self, config, setv=None, setvar=None, dummyload=False, updatebklist=True, 
        #            lock=False, clearvars=True, categories=None)
        view.loadConfig(config, updatebklist=False, categories=useCats if not impAll else None)
        cfgid = config.get("config", "name", fallback=None)
        prjid = config.get("project", "id", fallback=None)
        grabfront = False
        if config.get("fancy", "enableOrnaments", fallback=False):
            view.set("c_useOrnaments", True)
        # Fonts set within styles come with Fonts+Script (or Everything), whether or not Styles is ticked
        styfontfields = ('fontname', 'ztexfontfeatures', 'ztexfontgrspace') # 'fontsize'
        impFonts = impAll or self.get("c_impFontsScript")
        exclfields = None if impFonts else styfontfields

        # import pictures according to import settings
        if impAll or self.get("c_impPictures"):
            if view.picinfos is None:
                # Not loaded yet (e.g. a new or just-switched config; loadPics is a no-op while
                # loadingConfig is set): load the target's current pictures to merge into
                view.picinfos = Piclist(view, diglot=len(view.diglotViews) != 0)
                view.picinfos.load_files(view)
            otherpics = Piclist(view)
            picfile = "{}-{}.piclist".format(prjid, cfgid)
            try:
                with zipopentext(fzip, picfile, prefix=prefix) as inf:
                    otherpics.read_piclist(inf)
            except (KeyError, FileNotFoundError) as e:
                pass
            if impAll or self.get("r_impPics") == "entire":
                view.picinfos = otherpics
            else:
                fields = set()
                for n, v in [(x.widget[6:], self.get(x.widget)) for x in ModelMap.values() if x.widget is not None and x.widget.startswith("c_pic_")]:
                    if v:
                        for f in self._picFields.get(n, (n.lower(), )):
                            fields.add(f)
                addNewPics = impAll or self.get("c_impPicsAddNew")
                delOldPics = impAll or self.get("c_impPicsDelOld")
                view.picinfos.merge_fields(otherpics, fields, extend=addNewPics, removeOld=delOldPics)
            view.picinfos.out(os.path.join(view.project.srcPath(view.cfgid), "{}-{}.piclist".format(view.project.prjid, view.cfgid)))

        # merge ptxprint.sty adding missing
        if impAll or self.get("c_impStyles") or impFonts or self.get("c_oth_Cover"):
            newse = StyleEditor(view, os.path.join(self.scriptsdir, "usfm_sb.sty"))
            try:
                with zipopentext(fzip, "ptxprint.sty", prefix=prefix) as inf:
                    newse.loadfh(inf)
            except (KeyError, FileNotFoundError):
                pass
            if impAll or self.get("c_impStyles"):
                view.styleEditor.mergein(newse, force=self.get("c_sty_OverrideAllStyles"), exclfields=exclfields)
            elif impFonts:      # Fonts+Script without Styles: just the font fields of existing styles
                view.styleEditor.mergein(newse, force=self.get("c_sty_OverrideAllStyles"), onlyfields=styfontfields)

        if impAll or self.get("c_oth_Advanced"):
            # merge ptxprint-mods.sty
            if config.getboolean("project", "ifusemodssty", fallback=False):
                localmodsty = os.path.join(view.project.srcPath(view.cfgid), "ptxprint-mods.sty")
                try:
                    zipsty = zipopentext(fzip, "ptxprint-mods.sty", prefix=prefix)
                except (KeyError, FileNotFoundError):
                    zipsty = None
                if zipsty is not None and (impAll or self.get("c_useModsSty")) and os.path.exists(localmodsty):
                    with open(localmodsty, encoding="utf-8") as inf:
                        localmods = simple_parse(inf, categories=True)
                    othermods = simple_parse(zipsty, categories=True)
                    zipsty.close()
                    merge_sty(localmods, othermods, forced=(impAll or self.get("c_sty_OverrideAllStyles")), exclfields=exclfields)
                    with open(localmodsty, "w", encoding="utf-8") as outf:
                        out_sty(localmods, outf)
                elif zipsty is not None:
                    with open(localmodsty, "w", encoding="utf-8") as outf:
                        dat = zipsty.read()
                        outf.write(dat)
                    zipsty.close()

            # append various .tex and changes files
            for a in (("project/usechangesfile", "changes.txt", "#"),
                      ("project/ifusemodstex", "ptxprint-mods.tex", "%"),
                      ("project/ifusepremodstex", "ptxprint-premods.tex", "%")):
                configb = a[0].split("/")
                if not impAll and not config.getboolean(*configb, fallback=False):
                    continue
                try:
                    zipmod = zipopentext(fzip, a[1], prefix=prefix)
                except (KeyError, FileNotFoundError):
                    print(f"Maybe KeyError; more likely just ignoring missing file: {a[1]}")
                    continue
                localmod = os.path.join(view.project.srcPath(view.cfgid), a[1])
                mode = "a" if view.get(ModelMap[a[0]].widget[0]) and os.path.exists(a[1]) else "w"
                view.set(ModelMap[a[0]].widget, True)
                with open(localmod, mode, encoding="utf-8") as outf:
                    if fzip.filename is not None:
                        outf.write(f"\n{a[2]} Imported from {fzip.filename}\n")
                    dat = zipmod.read()
                    outf.write(dat)
                zipmod.close()

        # the custom script has its own checkbox (it is not stored in a settings PDF, so it is greyed out then)
        if impAll or (hasOther and self.get("c_oth_customScript")):
            if config.getboolean("project", "processscript", fallback=False):
                fname = config.get("project", "selectscript", fallback=None)
                localscript = self._importScriptFiles(view, fzip, prefix, fname)
                if localscript is not None:
                    view.set(ModelMap["project/processscript"].widget, True)
                    # loadConfig set customScript from the archive's ${prjdir}/..., which is not here
                    view.customScript = Path(localscript)
                    view.set(ModelMap["project/selectscript"].widget, localscript)
                    # when2processscript comes in with the 'customscript' category via loadConfig

        # merge cover and import has cover
        if (impAll or self.get("c_oth_Cover")) and config.getboolean("cover", "makecoverpage", fallback=False):
            # self.set("c_useSectIntros", True)
            view.set("c_useOrnaments", True)
            # override cover styles
            allstyles = view.styleEditor.allStyles()
            for k, v in newse.sheet.items():
                if k.startswith("cat:cover"):
                    if k not in allstyles:
                        view.styleEditor.addMarker(k, v['Name'])
                    for a in v.keys():
                        if exclfields is None or a not in exclfields:   # a = field, k = marker
                            view.styleEditor.setval(k, a, newse.getval(k, a), mapin=False)
            grabfront = True
            
        if impAll or self.get("c_oth_FrontMatter"):
            grabfront = True

        if grabfront:
            # add/override cover periphs in FRTlocal
            periphcapture = None
            forcenames = set()
            try:
                with zipopentext(fzip, 'FRTlocal.sfm', prefix=prefix) as inf:
                    if inf is not None:
                        for l in inf.readlines():
                            if l.strip().startswith(r"\periph"):
                                m = re.match(r'\\periph ([^|]+)\s*(?:\|.*?id\s*=\s*"([^"]+?)")?', l)
                                if m:
                                    if periphcapture is not None:
                                        view.periphs[periphid] = "".join(periphcapture)
                                    fullname = m.group(1).strip().lower()
                                    periphid = m.group(2) or _periphids.get(fullname, fullname)
                                    if periphid.startswith("cover") and self.get("c_oth_Cover"):
                                        forcenames.add(periphid)
                                        periphcapture = [l]
                                    elif not periphid.startswith("cover") and self.get("c_oth_FrontMatter"):
                                        periphcapture = [l]
                                    else:
                                        periphcapture = None
                            elif periphcapture is not None:
                                periphcapture.append(l)
                        if periphcapture is not None:
                            view.periphs[periphid] = "".join(periphcapture)
                view.updateFrontMatter(force=(impAll or self.get("c_oth_OverwriteFrtMatter")), forcenames=forcenames)
            except (KeyError, FileNotFoundError):
                pass

            # add missing periph variables
            try:
                allvars = config.options('vars')
            except configparser.NoSectionError:
                allvars = [] # nothing to import yet
            for v in allvars:
                if v not in getattr(view, 'pubvarlist', []):
                    view.setvar(v, config.get("vars", v, fallback=""))
        view.saveConfig()

    def updateThumbLines(self):
        munits = float(self.get("s_margins"))
        unitConv = {'mm':1, 'cm':10, 'in':25.4, '"':25.4}
        m = re.match(r"^.*?[,xX]\s*([\d.]+)(\S+)\s*(?:.*|$)", self.get("ecb_pagesize"))
        if m:
            pageheight = float(m.group(1)) * unitConv.get(m.group(2), 1)
        else:
            pageheight = 210
        tfactor = float(self.get("s_topmargin"))
        bfactor = float(self.get("s_bottommargin"))
        tabsheight = pageheight - tfactor - bfactor   # in mm
        tabsheight -= 20 * 25.4 / 72.27                          # from default \TabsStart + \TabsEnd (in pt)
        if self.get("c_thumbrotate"):
            tabheight = float(self.get("s_thumblength") or 10)
        else:
            tabheight = float(self.get("s_thumbheight") or 4)
        newnum = int(tabsheight / tabheight)
        self.set("s_thumbtabs", newnum)

    def generateStrongs(self, bkid="XXA", cols=2):
        self.strongs = None
        self.getStrongs()
        onlylocal = self.get("fcb_xRefExtListSource") == "strongs_proj"
        outfile = self.getBookSrcPath(bkid)
        if outfile is None:     # a new index book: make it in the layout's folder, as maps do
            outdir = self.project.srcPath(self.cfgid, makepath=True)
            os.makedirs(outdir, exist_ok=True)
            outfile = os.path.join(outdir, self.getBookFilename(bkid))
        self.strongs.generateStrongsIndex(bkid, cols, outfile, onlylocal, self)

    def getStrongs(self):
        if self.strongs is not None:
            return self.strongs
        localfile = os.path.join(self.project.path, "TermRenderings.xml")
        if not os.path.exists(localfile):
            localfile = None
        env = self.getRefEnv().copy()
        env.verseid = self.getvar('verseident') or "v"
        ptsettings = self._getPtSettings()
        wanal = None
        if ptsettings.get('MatchBaseOnStems', 'F') == 'T':
            wanal = os.path.join(self.project.path, 'WordAnalyses.xml')
            if not os.path.exists(wanal):
                wanal = None
        self.strongs = StrongsXrefs(os.path.join(pycodedir(), "xrefs", "strongs.xml"), 
                    None, localfile=localfile, ptsettings=ptsettings, env=env,
                    context=ptsettings, shownums=self.get("c_strongsShowNums"),
                    rtl=self.get("fcb_textDirection") == "rtl", shortrefs=self.get("c_xoVerseOnly"),
                    wanal=wanal)
        return self.strongs

    def isCoverTabOpen(self):
        return False

    def runReport(self):
        self.report.clear()         # run_view adds to it: don't repeat the last report's entries
        self.report.run_view(self)
        fpath = os.path.join(self.project.path, self.project.printdir, os.path.basename(self.getPDFname()).replace(".pdf", ".html"))
        tm = {"project/id": self.project.prjid, "config/name": self.cfgid}
        self.report.generate_html(fpath, tm)
        return fpath

    def createPrinterZip(self, fname):
        with ZipFile(fname, "w") as ozip:
            for k, v in self.pdfFiles.items():
                with open(v, "rb") as inf:
                    d = inf.read()
                ozip.write(f"{k}.pdf", d)
