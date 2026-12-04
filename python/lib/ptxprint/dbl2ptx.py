#!/usr/bin/env python3
""" dbl2ptx: create a PTXprint archive from scripture text (typically a DBL bundle)
    and a base PTXprint configuration. All project specific settings (script,
    direction, font, size, linespacing, digits, title, copyright, books) are
    inferred from the source text and its metadata. No assumptions are made
    about script or direction. """

import argparse, os, sys, re, io, shutil, tempfile, logging, configparser
import unicodedata
from zipfile import ZipFile, BadZipFile
from dataclasses import dataclass
import xml.etree.ElementTree as et
import regex

from ptxprint.dbl import readDBLMetadata, UnpackDBL, UnpackBundle, UnpackBooksDir, BundleZip
from ptxprint.utils import bookcodes
from ptxprint.unicode.ucd import get_ucd
from ptxprint.fontfit import (ProjectInfo, TextStats, _innertext, fillLanguage, fillFromLdml,
    bookFiles, analyseText, digitMapping, DIGIT_MAPPINGS, NUMERALS_MAP,
    LFF_LANG_URL, FAMILIES_URL, _fetchjson, _download, _normfam, FontFinder, fontFamilyInfo,
    fontCoverage, _familyFiles, _cachedRegular, _regular, findFont,
    REF_BASE_TOP, BASE_PERCENTILE, TOP_PERCENTILE, SPACING_LEVELS, SPACING_GAPS,
    _weighted_percentile, Measurement, measureText, isNastaliq, spacingGap, sizeFromMeasurement,
    scriptDirection, fitFont, applyFitted)

logger = logging.getLogger("dbl2ptx")

# Words that never form part of a title page; stripped from candidate titles
GENERIC_WORDS = set("""nt nt+ ot bible new testament protestant catholic common unicode dbl
    portions selections scripture scriptures edition version revised revision old""".split())


@dataclass
class TitleCandidate:
    text: str
    source: str
    forced: bool = False        # came from a title page or earlier config
    score: float = 0.
    script: float = 0.
    vocab: float = 0.


# ---------------------------------------------------------------------------
# Source import

def _statementText(el):
    """ Convert DBL copyright statementContent (html) into text with paragraph breaks """
    if el is None:
        return ""
    paras = []
    for p in el.iter('p'):
        bits = []
        def walk(e, top=False):
            if not top:
                if e.tag in ('em', 'i'):
                    bits.append("\\it ")
                elif e.tag in ('strong', 'b'):
                    bits.append("\\bf ")
                elif e.tag == 'br':
                    bits.append("\\\\ ")
            if e.text:
                bits.append(e.text)
            for c in e:
                walk(c)
                if c.tag in ('em', 'i'):
                    bits.append("\\it*")
                elif c.tag in ('strong', 'b'):
                    bits.append("\\bf*")
                if c.tail:
                    bits.append(c.tail)
        walk(p, top=True)
        t = re.sub(r"\s+", " ", "".join(bits)).strip()
        if t:
            paras.append(t)
    if not len(paras):
        paras = [re.sub(r"\s+", " ", _innertext(el))]
    return "\n".join(p for p in paras if p)

_titlemarkers = re.compile(r"^\\(mt\d?|mte\d?|periph|imt\d?)\b\s*(.*)$")

def titlesFromUsfm(text, source):
    """ Returns (maintitle, subtitle) candidates from the first title block in USFM text """
    lines = text.splitlines()
    block = []
    for l in lines:
        m = _titlemarkers.match(l.strip())
        if m is None:
            if len(block) and l.strip().startswith("\\") and not l.strip().startswith(("\\rem", "\\b ", "\\b\n")):
                break
            continue
        mk, txt = m.groups()
        if mk == "periph":
            if len(block):
                break
            continue
        txt = re.sub(r"\\\+?[a-z0-9]+\*?\s?", "", txt)
        txt = re.sub(r"\|[^\\]*", "", txt).strip()
        if txt:
            block.append((mk, txt))
    res = []
    main = None
    for i, (mk, txt) in enumerate(block):
        if mk in ("mt1", "mt"):
            main = i
            break
    if main is None:
        return res
    res.append(TitleCandidate(block[main][1], source, forced=True))
    subs = [t for mk, t in block[main+1:] if mk.startswith("mt")] + [t for mk, t in block[:main] if mk.startswith("mt")]
    if len(subs):
        res.append(TitleCandidate(subs[0], source + " (subtitle)", forced=True))
    return res

def _readCfgTitles(cfgtext, source):
    """ Reads [vars] maintitle and subtitle from a ptxprint.cfg text """
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(cfgtext)
    except configparser.Error:
        return (None, None)
    mt = cp.get("vars", "maintitle", fallback="").strip()
    st = cp.get("vars", "subtitle", fallback="").strip()
    return (TitleCandidate(mt, source, forced=True) if mt else None,
            TitleCandidate(st, source, forced=True) if st else None)

class _ZipTree:
    """ Uniform access to a zip file or a directory tree """
    def __init__(self, zf=None, path=None):
        self.zf = zf
        self.path = path

    def names(self):
        if self.zf is not None:
            return self.zf.namelist()
        res = []
        for dp, dn, fn in os.walk(self.path):
            dn[:] = [d for d in dn if d not in ("local", ".git", ".hg")]
            for f in fn:
                res.append(os.path.relpath(os.path.join(dp, f), self.path).replace(os.sep, "/"))
        return res

    def read(self, name):
        if self.zf is not None:
            data = self.zf.read(name)
        else:
            with open(os.path.join(self.path, name), "rb") as inf:
                data = inf.read()
        # UTF-16 decodes almost any bytes, so only when it says so (a BOM); else a legacy file is cp1252
        encs = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ()
        for enc in ("utf-8-sig",) + encs + ("cp1252",):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                pass
        return data.decode("utf-8", errors="replace")

def harvestProjectTree(tree, info, prefix=""):
    """ Gets title page and earlier ptxprint configuration information from a
        Paratext project (zipped or not) """
    names = tree.names()
    cfgs = []
    for n in names:
        if re.search(r"(^|/)shared/ptxprint/(?:[^/]+/)?ptxprint\.cfg$", n, re.I):
            cfgs.append(n)
    for n in cfgs:
        mt, st = _readCfgTitles(tree.read(n), prefix + n)
        if mt is not None:
            info.titles.append(mt)
        if st is not None:
            info.subtitles.append(st)
    for n in names:
        b = os.path.basename(n)
        if re.search(r"FRT", b, re.I) and b.lower().endswith((".sfm", ".usfm")) \
                or b.lower() == "frtlocal.sfm":
            for t in titlesFromUsfm(tree.read(n), prefix + n):
                (info.subtitles if t.source.endswith("(subtitle)") else info.titles).append(t)
    for n in names:
        if n.lower().endswith("settings.xml") and n.count("/") <= 1:
            try:
                doc = et.fromstring(tree.read(n).encode("utf-8"))
            except et.ParseError:
                continue
            fn = doc.findtext("FullName")
            if fn:
                info.titles.append(TitleCandidate(fn.strip(), prefix + "Settings/FullName"))
            df = doc.findtext("DefaultFont")
            if df:
                info.fonthints.append((df.strip(), prefix + "Settings/DefaultFont"))
            if not info.copyright and doc.findtext("Copyright"):
                info.copyright = doc.findtext("Copyright").strip()
            if not info.langtag and doc.findtext("LanguageIsoCode"):
                info.langtag = re.sub('-(?=-|$)', '', doc.findtext("LanguageIsoCode").replace(":", "-"))
            break

def infoFromDBL(dinfo, inzip, info):
    g = dinfo.get
    info.langtag = dinfo.langtag
    info.iso = dinfo.iso
    info.script = dinfo.scriptcode
    info.direction = dinfo.direction
    info.numerals = dinfo.numerals
    info.langname = dinfo.langname
    info.autonym = dinfo.langnameLocal
    info.books = [b for b, _ in dinfo.books if b in bookcodes]
    info.booknames = dict(dinfo.booknames)
    info.copyright = _statementText(dinfo.meta.find("copyright/fullStatement/statementContent"))
    info.rightsholder = g("agencies/rightsHolder/nameLocal") or g("agencies/rightsHolder/name")
    for k, v in (("language", info.langtag), ("script", info.script), ("direction", info.direction)):
        info.note(k, v, "metadata")
    pub = dinfo.meta.find('publications/publication[@default="true"]')
    if pub is None:
        pub = dinfo.meta.find('publications/publication')
    fields = []
    if pub is not None:
        fields.append(("pub/nameLocal", pub.findtext("nameLocal")))
    fields += [("id/nameLocal", g("identification/nameLocal")),
               ("id/descriptionLocal", g("identification/descriptionLocal"))]
    if pub is not None:
        fields += [("pub/descriptionLocal", pub.findtext("descriptionLocal")),
                   ("pub/name", pub.findtext("name"))]
    fields += [("id/description", g("identification/description")),
               ("id/name", g("identification/name")),
               ("id/abbreviationLocal", g("identification/abbreviationLocal"))]
    if pub is not None:
        fields.append(("pub/description", pub.findtext("description")))
    fields.append(("paratext/fullName", g('identification/systemId[@type="paratext"]/fullName')))
    for src, txt in fields:
        if txt and txt.strip():
            info.titles.append(TitleCandidate(txt.strip(), src))
    if dinfo.stylesfile is not None:
        try:
            st = et.fromstring(inzip.read(dinfo.stylesfile))
            ff = st.findtext('.//property[@name="font-family"]')
            if ff:
                info.fonthints.append((ff.strip(), "styles.xml"))
        except et.ParseError:
            pass
    if dinfo.sourcezip is not None:
        try:
            szf = ZipFile(io.BytesIO(inzip.read(dinfo.sourcezip)))
            harvestProjectTree(_ZipTree(zf=szf), info, prefix="source.zip:")
        except (BadZipFile, KeyError) as e:
            logger.warning(f"Can't read {dinfo.sourcezip}: {e}")

def importSource(src, projdir, prjid=None):
    """ Brings a DBL bundle, zipped project, project directory or directory of
        scripture files into projdir. Returns ProjectInfo. """
    info = None
    if os.path.isfile(src):
        with BundleZip(src) as inzip:
            dinfo = readDBLMetadata(inzip)
            if dinfo is not None:
                if prjid is None:
                    ltag = (dinfo.get("language/ldml") or dinfo.iso or "unk").split("-")[0]
                    prjid = ltag + (dinfo.get("identification/abbreviation") or "")
                    prjid = re.sub(r"[^A-Za-z0-9_]", "", prjid) or "DBL"
                info = ProjectInfo(prjid, os.path.join(projdir, prjid))
                infoFromDBL(dinfo, inzip, info)
                if not UnpackDBL(inzip, prjid, projdir, info=dinfo):
                    raise ValueError(f"Failed to unpack {src}")
            else:
                if prjid is None:
                    prjid = re.sub(r"[^A-Za-z0-9_]", "", os.path.splitext(os.path.basename(src))[0])
                info = ProjectInfo(prjid, os.path.join(projdir, prjid))
                harvestProjectTree(_ZipTree(zf=inzip), info)
        if dinfo is None and not UnpackBundle(src, prjid, projdir):
            raise ValueError(f"Failed to unpack {src}")
    elif os.path.isdir(src):
        if prjid is None:
            prjid = re.sub(r"[^A-Za-z0-9_]", "", os.path.basename(os.path.abspath(src)))
        info = ProjectInfo(prjid, os.path.join(projdir, prjid))
        harvestProjectTree(_ZipTree(path=src), info)
        if any(os.path.exists(os.path.join(src, f)) for f in ("Settings.xml", "ptxSettings.xml")):
            shutil.copytree(src, info.prjpath, ignore=shutil.ignore_patterns("local", ".git", ".hg", "*.bak"))
            # earlier configs are used for titles but must not leak into the output
            shutil.rmtree(os.path.join(info.prjpath, "shared", "ptxprint"), ignore_errors=True)
        elif not UnpackBooksDir(src, prjid, projdir):
            raise ValueError(f"No scripture files found in {src}")
    else:
        raise FileNotFoundError(src)
    _fillFromSettings(info)
    return info

def _fillFromSettings(info):
    """ Fill in gaps from the project's Settings and LDML """
    from ptxprint.ptsettings import ParatextSettings
    pts = ParatextSettings(info.prjpath)
    fillLanguage(info, pts)
    if not info.copyright:
        info.copyright = pts.get("Copyright", "")
    if not info.booknames and getattr(pts, 'bookStrs', None):
        info.booknames = {k: tuple(v) for k, v in pts.bookStrs.items()}
    fillFromLdml(info, pts.ldml)


# ---------------------------------------------------------------------------
# Title selection

def _words(s):
    return [w.casefold() for w in regex.findall(r"\w+", s)]

def cleanTitle(txt, info):
    """ Returns a list of cleaned up candidate strings from a metadata field value """
    langnames = [x for x in (info.langname, info.autonym) if x]
    res = []
    parts = [txt]
    m = re.match(r"^([^:]{1,80}):\s*(.+)$", txt)
    if m:
        pre = m.group(1).casefold()
        if any(l.casefold() in pre or pre in l.casefold() for l in langnames):
            parts = [m.group(2)]        # "Language: title"
        else:                           # let scoring decide
            parts = [m.group(2), m.group(1), txt]
    for p in parts:
        p = re.sub(r"\s-[A-Z][^-]*$", "", p)               # -Papua New Guinea 2009 (DBL 2014)
        p = re.sub(r"\[[^\]]*\]", "", p)                    # [iso]
        p = re.sub(r"\((?:DBL|[^)]*\d{4})[^)]*\)", "", p)  # (DBL 2016)
        p = re.sub(r"_DBL\b|\bDBL\b|\bUnicode\b", "", p, flags=re.I)
        p = re.sub(r"\((?:New|Old) Testament\+?\)", "", p, flags=re.I)
        # strip trailing generic English tokens (NT, Bible, New Testament...)
        while True:
            q = re.sub(r"[\s,;:–—-]*(?:\bNT\+?|\bOT\b|\bBible\b|\bNew Testament\+?|\bPortions\b|\b\d{4}\b)\s*$", "", p, flags=re.I)
            if q == p:
                break
            p = q
        p = re.sub(r"\s+", " ", p).strip(" ,;:-–—")
        if p:
            res.append(p)
    return res

def scoreTitle(cand, stats, info):
    ws = _words(cand.text)
    if not len(ws):
        return 0.
    letters = [c for c in cand.text if unicodedata.category(c).startswith("L")]
    main = stats.mainscript
    if len(letters) and main:
        cand.script = sum(1 for c in letters if get_ucd(ord(c), "sc") == main) / len(letters)
    else:
        cand.script = 1. if not letters else 0.
    ws = [w for w in ws if not w.isdigit()]
    if not len(ws):
        cand.vocab = 0.
    else:
        cand.vocab = sum(1 for w in ws if w in stats.words) / len(ws)
    cand.score = cand.script * cand.vocab
    return cand.score

def _isLangName(txt, info):
    t = txt.casefold()
    for l in (info.langname, info.autonym):
        if l and t == l.casefold():
            return True
    ws = [w for w in _words(txt) if w not in GENERIC_WORDS]
    lw = set(w for l in (info.langname, info.autonym) if l for w in _words(l))
    return len(ws) > 0 and all(w in lw for w in ws)

def _similar(a, b):
    fa, fb = a.casefold(), b.casefold()
    if fa in fb or fb in fa:
        return True
    wa, wb = set(_words(a)), set(_words(b))
    if not len(wa) or not len(wb):
        return False
    return len(wa & wb) / min(len(wa), len(wb)) > 0.5

def chooseTitles(info, stats, threshold=0.6):
    """ Returns (maintitle, subtitle, candidates). Never returns English """
    cands = []
    seen = {}
    for c in info.titles:
        texts = [c.text] if c.forced else cleanTitle(c.text, info)
        for t in texts:
            if not c.forced and (_isLangName(t, info) or all(w in GENERIC_WORDS for w in _words(t))):
                continue
            k = t.casefold()
            if k in seen:
                # prefer mixed case variant
                old = seen[k]
                if old.text.isupper() and not t.isupper():
                    old.text = t
                continue
            n = TitleCandidate(t, c.source, forced=c.forced)
            scoreTitle(n, stats, info)
            seen[k] = n
            cands.append(n)
    forced = [c for c in cands if c.forced]
    vern = [c for c in cands if not c.forced and c.score >= threshold]
    maintitle = None
    if len(forced):
        maintitle = forced[0]
    elif len(vern):
        best = max(c.score for c in vern)
        tops = [c for c in vern if c.score >= best - 0.05]
        maintitle = tops[0]
        # prefer a longer candidate that contains this one
        for c in tops[1:]:
            if maintitle.text.casefold() in c.text.casefold():
                maintitle = c
                break
    subtitle = None
    if len(info.subtitles):
        subtitle = info.subtitles[0]
    elif maintitle is not None:
        for c in vern:
            if c is not maintitle and not _similar(c.text, maintitle.text):
                subtitle = c
                break
    if maintitle is None:
        aut = info.autonym
        maintitle = TitleCandidate(aut, "language autonym") if aut else None
    if subtitle is None:
        rng = bookRange(info, stats)
        if rng:
            subtitle = TitleCandidate(rng, "book range")
    return maintitle, subtitle, cands

def _shortname(bk, info, stats):
    bn = info.booknames.get(bk)
    if bn:
        for i in (1, 0, 2):
            if bn[i]:
                return bn[i]
    toc = stats.tocs.get(bk)
    if toc:
        for i in (1, 0, 2):
            if toc[i]:
                return toc[i]
    return None

def bookRange(info, stats):
    """ "first book – last book" using vernacular short names, ignoring peripherals """
    order = [b for b in (stats.bookorder or info.books) if b in bookcodes]
    canon = [b for b in order if b not in _peripherals]
    order = canon or order
    if not order:
        return None
    first = _shortname(order[0], info, stats)
    last = _shortname(order[-1], info, stats)
    if first is None:
        return None
    if len(order) == 1 or last is None or last == first:
        return first
    return "{} – {}".format(first, last)

_peripherals = set("FRT INT BAK OTH CNC GLO TDX NDX XXA XXB XXC XXD XXE XXF XXG".split())


# ---------------------------------------------------------------------------
# Base configuration

_skipcfgfiles = re.compile(r"(?i)(\.piclist|^AdjLists$|\.adj$|^changes\.txt$|^picChecks\.txt$|^ptxprint_override\.cfg$)")

def importBaseConfig(base, prjpath, cfgname=None, info=None):
    """ Copies the base configuration into the new project. Returns the config name.
        Records the base body font (and any fonts from a base archive) in info. """
    cfgname = _importBaseConfig(base, prjpath, cfgname, info)
    if info is not None:
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(os.path.join(prjpath, "shared", "ptxprint", cfgname, "ptxprint.cfg"), encoding="utf-8")
            fr = cp.get("document", "fontregular", fallback="")
        except configparser.Error:
            fr = ""
        if fr.split("|")[0].strip():
            info.basefont = fr.split("|")[0].strip()
    return cfgname

def _importBaseConfig(base, prjpath, cfgname, info):
    sharedir = os.path.join(prjpath, "shared", "ptxprint")
    os.makedirs(sharedir, exist_ok=True)
    if base.lower().endswith(".zip"):
        with ZipFile(base) as zf:
            cfgs = {}
            for n in zf.namelist():
                m = re.match(r"^(?:[^/]+/)?shared/ptxprint/(?:([^/]+)/)?ptxprint\.cfg$", n)
                if m:
                    cfgs[m.group(1) or "Default"] = os.path.dirname(n)
            if not cfgs:
                raise ValueError(f"No configuration found in {base}")
            if cfgname is None:
                cfgname = "Default" if "Default" in cfgs else sorted(cfgs)[0]
            if cfgname not in cfgs:
                raise ValueError(f"No configuration {cfgname} in {base}")
            src = cfgs[cfgname] + "/"
            dest = os.path.join(sharedir, cfgname)
            for n in zf.namelist():
                if n.startswith(src) and not n.endswith("/"):
                    rel = n[len(src):]
                    if "/" in rel or _skipcfgfiles.search(rel):
                        continue
                    os.makedirs(dest, exist_ok=True)
                    with zf.open(n) as inf, open(os.path.join(dest, rel), "wb") as outf:
                        shutil.copyfileobj(inf, outf)
            if info is not None:
                fdir = os.path.join(os.path.dirname(prjpath), "_basefonts")
                for n in zf.namelist():
                    if re.search(r"(^|/)shared/fonts/[^/]+\.(ttf|otf)$", n, re.I):
                        os.makedirs(fdir, exist_ok=True)
                        with zf.open(n) as inf, open(os.path.join(fdir, os.path.basename(n)), "wb") as outf:
                            shutil.copyfileobj(inf, outf)
                if os.path.isdir(fdir):
                    info.basefontdir = fdir
        return cfgname
    if os.path.isdir(base):
        base = os.path.join(base, "ptxprint.cfg")
    if not os.path.exists(base):
        raise FileNotFoundError(base)
    srcdir = os.path.dirname(os.path.abspath(base))
    if cfgname is None:
        cfgname = os.path.basename(srcdir)
        if cfgname.lower() == "ptxprint":
            cfgname = "Default"
    _copycfgdir(srcdir, os.path.join(sharedir, cfgname))
    return cfgname

def _copycfgdir(srcdir, destdir):
    shutil.copytree(srcdir, destdir, dirs_exist_ok=True,
                    ignore=lambda d, fs: [f for f in fs if _skipcfgfiles.search(f)])


# ---------------------------------------------------------------------------
# Settings

def inferSettings(info, stats, args, finder):
    """ Returns (widget settings dict, vars dict, font family or None) """
    settings = scriptDirection(info, stats)
    pvars = {}
    # books
    books = [b for b in (info.books or stats.bookorder) if b in stats.bookorder] or stats.bookorder
    if len(books):
        settings["r_book"] = "multiple"
        settings["ecb_booklist"] = " ".join(books)
    # copyright
    if info.copyright:
        settings["txbf_copyright"] = info.copyright
    elif info.rightsholder:
        settings["txbf_copyright"] = "© " + info.rightsholder
    # titles
    mt, st, cands = chooseTitles(info, stats)
    for c in cands:
        info.note("title candidate", f"{c.text!r} score={c.score:.2f} (script {c.script:.2f} vocab {c.vocab:.2f})", c.source)
    # always set these so that nothing from the base config's project leaks through
    pvars["maintitle"] = mt.text if mt is not None else ""
    pvars["subtitle"] = st.text if st is not None else ""
    info.note("maintitle", pvars["maintitle"], mt.source if mt is not None else "none found")
    info.note("subtitle", pvars["subtitle"], st.source if st is not None else "none found")
    if info.autonym or info.langname:
        pvars["languagename"] = info.autonym or info.langname
    if info.iso:
        pvars["langiso"] = info.iso
    # fonts
    fontdir = os.path.join(info.prjpath, "shared", "fonts")
    fsettings, family = fitFont(info, stats, fontdir, finder, args.textsize, args.spacing,
                                gap=args.gap, mingap=args.mingap, forcefont=args.font,
                                script=settings["fcb_script"], direction=settings["fcb_textDirection"])
    settings.update(fsettings)
    return settings, pvars, family


# ---------------------------------------------------------------------------
# PTXprint model

def _macrosdir():
    scriptsdir = os.path.abspath(os.path.dirname(__file__))
    macrosdir = os.path.join(scriptsdir, 'ptx2pdf')
    if not os.path.exists(macrosdir):
        if os.path.exists("/usr/share/ptx2pdf/texmacros"):
            macrosdir = "/usr/share/ptx2pdf/texmacros"
        else:
            macrosdir = os.path.join(scriptsdir, "..", "..", "..", "src")
    return os.path.abspath(macrosdir)

def applyToConfig(projdir, prjid, cfgname, settings, pvars, defines, output):
    from ptxprint.view import ViewModel
    from ptxprint.project import ProjectList
    from ptxprint.font import initFontCache
    args = argparse.Namespace(debug=False, extras=0, nofontcache=True, paratext=None, print=False,
                    runs=0, pdfversion=14, diffdpi=0, diffoutfile=None, nointernet=False,
                    enablescripts=False, testing=False, timeout=1200)
    userconfig = configparser.ConfigParser(interpolation=None)
    userconfig.add_section("projectdirs")
    prjTree = ProjectList()
    prjTree.addTreedir(projdir)
    project = prjTree.findProject(prjid)
    if project is None:
        raise ValueError(f"Can't find project {prjid} in {projdir}")
    initFontCache().wait()
    view = ViewModel(prjTree, userconfig, _macrosdir(), args)
    view.setup_ini()
    view.setPrjid(prjid, project.guid, loadConfig=False, startup=True)
    view.setConfigId(cfgname)
    applyFitted(view, settings)
    for k in view.allvars():
        if k not in pvars and view.getvar(k):
            logger.warning(f"Base configuration variable kept: {k} = {view.getvar(k)}")
    for k, v in pvars.items():
        view.setvar(k, v)
    for k, v in (defines or {}).items():
        view.set(k, v)
    view.saveConfig(force=True)
    view.createArchive(output, nobuild=True)
    return view


# ---------------------------------------------------------------------------
# Main

class DictAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        d = getattr(namespace, self.dest) or {}
        k, _, v = values.partition("=")
        d[k] = v
        setattr(namespace, self.dest, d)

def parseArgs(argv=None):
    parser = argparse.ArgumentParser(description="Create a PTXprint archive from a DBL bundle (or other scripture source) and a base configuration")
    parser.add_argument("source", help="DBL bundle zip, zipped project, Paratext project directory or directory of USFM/USX files")
    parser.add_argument("-c", "--config", required=True, help="Base configuration: path to a ptxprint.cfg or a PTXprint archive zip")
    parser.add_argument("-o", "--output", help="Output archive (default <prjid>-<cfg>PTXprintArchive.zip)")
    parser.add_argument("--prjid", help="Project id to create")
    parser.add_argument("--cfgname", help="Configuration name to use (and to pick from an archive)")
    parser.add_argument("--textsize", type=float, default=8., help="Point size for Charis SIL. Other fonts are scaled so their tallest common base letters (95th percentile) are 0.737 x this size, as Charis SIL's are [8]")
    parser.add_argument("--spacing", choices=SPACING_LEVELS, default="normal", help="How generously to space lines, relative to the conventions for the script [normal]")
    parser.add_argument("--gap", type=float, help="Perceived gap between lines in em, overriding --spacing")
    parser.add_argument("--mingap", type=float, default=0.5, help="Minimum gap between lines in pt [0.5]")
    parser.add_argument("--font", help="Font family to try before any inferred ones")
    parser.add_argument("-D", "--define", action=DictAction, default={}, help="Set UI component=value after inference (repeatable)")
    parser.add_argument("-l", "--logging", default="WARNING", help="Logging level")
    parser.add_argument("--keep", help="Keep the working project tree in this directory")
    return parser.parse_args(argv)

def printReport(info):
    print(f"Project {info.prjid}:")
    for k, v, src in info.report:
        print(f"  {k:16} {v}   [{src}]")

def main(argv=None, finder=None):
    args = parseArgs(argv)
    logging.basicConfig(level=getattr(logging, args.logging.upper(), logging.WARNING),
                        format="%(levelname)s:%(module)s %(message)s")
    if args.keep:
        os.makedirs(args.keep, exist_ok=True)
        projdir = args.keep
        tmpdir = None
    else:
        tmpdir = tempfile.mkdtemp(prefix="dbl2ptx")
        projdir = tmpdir
    try:
        info = importSource(args.source, projdir, args.prjid)
        cfgname = importBaseConfig(args.config, info.prjpath, args.cfgname, info=info)
        stats = analyseText(info)
        if not len(stats.clusters):
            raise ValueError("No scripture text found")
        settings, pvars, family = inferSettings(info, stats, args, finder or FontFinder())
        output = args.output or "{}-{}PTXprintArchive.zip".format(info.prjid, cfgname)
        output = os.path.abspath(output)
        applyToConfig(projdir, info.prjid, cfgname, settings, pvars, args.define, output)
        printReport(info)
        print(f"Archive written to {output}")
        return 0 if family is not None else 1
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
