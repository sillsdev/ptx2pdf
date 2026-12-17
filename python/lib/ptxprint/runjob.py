import os, sys, re, subprocess, time, traceback
import zipfile, io
from PIL import Image
from io import BytesIO as cStringIO
from shutil import copyfile, rmtree, copy2, copystat
from threading import Thread
from ptxprint.runner import call, checkoutput, child_cpu_time
from ptxprint.texmodel import TexModel
from ptxprint.ptsettings import ParatextSettings
from ptxprint.version import VersionStr
from ptxprint.view import ViewModel
from ptxprint.font import TTFont, getfontcache, fontconfig_template_nofc, fontsconf_dirs, fontsconf_text
from ptxprint.usfmerge import usfmerge2
from ptxprint.texlog import summarizeTexLog, readUnderfills, findMissingChars, scriptOfChar
from ptxprint.utils import _, universalopen, print_traceback, coltoonemax, nonScriptureBooks, \
        saferelpath, runChanges, convert2mm, pycodedir, _outputPDFtypes, startfile, pt_bindir, \
        runChanges, swapext, refKey
from ptxprint.pdf.fixcol import fixpdffile, compress, outpdf
from ptxprint.pdf.pdfsanitise import split_pages
from ptxprint.pdf.procpdf import procpdf
from ptxprint.pdfrw import PdfReader, PdfWriter
from ptxprint.pdfrw.errors import PdfError, log
from ptxprint.pdfrw.objects import PdfDict, PdfString, PdfArray, PdfName, IndirectPdfDict, PdfObject
from ptxprint.toc import TOC, ListsOfThings, generateTex
from ptxprint.marginnotes import tidymarginnotes
from ptxprint.unicode.ducet import tailored
from usfmtc.reference import RefList
from ptxprint.transcel import transcel, outtriggers
from ptxprint.xdv.colouring import procxdv
from ptxprint.report import Report
from usfmtc.versification import Versification
import psutil
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

_errmsghelp = {
"! Argument":                            _("Probably a TeX macro problem - contact support, or post a bug report"),
"! TeX capacity exceeded, sorry":        _("Uh oh! You've pushed TeX too far! Try turning Hyphenation off, or contact support."),
"! Dimension too large":                 _("Uh oh! You may have too many paragraphed footnotes on the page.\n" +\
                                           "Try starting each footnote on a new line (Notes+Refs tab)."),
"! Paratext stylesheet":                 _("Check if the stylesheet specified on the Advanced tab exists.") + "\n" +\
                                         _("Try turning off the ptxprint-mods stylesheet"),
"! Unable to load picture":              _("Check if picture file is located in 'Figures', 'local\\figures' or a\n" +\
                                           "specified folder. Also try the option 'Omit Missing Pictures'"),
"! Unable to load picture or PDF file":  _("Check if image/PDF file is available on the system.\n" +
                                           "If you have specified one or more Front/Back matter PDFs or a Watermark PDF\n" +
                                           "then ensure that the PDF(s) exist(s); OR uncheck those options (Advanced tab)."),
"! Missing control sequence inserted.":  _("Fallback font probably being applied to text in a footnote (not permitted!)"),
"\\colorhex #1->\\count 1=#1":           _("Expecting a number for \\Color definition, not a color name. (e.g. \\Color xff7f7f)"),
"! Missing number, treated as zero.":    _("Possibly a missing +/- value in the Adjust List (see View+Edit tab).\n" +
                                           "  OR\nMaybe related to USFM3 illustration markup"),
"! Undefined control sequence.":         _("This might be related to a USFM marker error (using an unsupported marker).\n" +\
                                           "Try running 'Basic Checks' in Paratext to validate markers.\n" +\
                                           "It could also be related to an unrecognized setting in ptxprint_mods.tex"),
"! Illegal unit of measure (pt inserted).":    _("One of the settings in the Stylesheet may be missing the units.\n" +\
                                           "To confirm that this is a stylesheet issue, temporarily turn off Stylesheets.\n" +\
                                           "Then, check any recent changes to the Stylesheets (on Advanced tab) and try again."),
"! File ended while scanning use of \\parse@djline.":  _("Check for errors in the Adjust List (see View+Edit tab)."),
"! File ended while scanning use of \\ptx@fig.":  _("A picture (\\fig ... \\fig*) isn't complete, or there is a \\fig* " +\
                                          "with no \\fig. Check the front matter and the book named below."),
"! File ended while scanning use of":    _("Something in the text was started but not finished, such as a footnote or " +\
                                          "picture without its end marker (\\f*, \\fig*). Look near the reference below."),
"! Output loop---25 consecutive dead cycles.":  _("Sorry! XeTeX was unable to complete the typesetting.\n" +\
                                           "* If creating a Diglot, ensure both texts can print successfully\n" +\
                                           "  before merging them as a Diglot print. And ensure that there\n" +\
                                           "  aren't any large chunks of missing text in either of the projects.\n" +\
                                           "* Also check that you haven't inadvertently left certain settings on\n" +\
                                           "  from a previous session (Pictures, Diglot, Borders - which will show\n" +\
                                           "  in blue if these features are currently enabled)."),
"! File ended while scanning use of \\iotableleader.": _("Problem with Formatting Intro Outline\n" +\
                                           "Try disabling option 'Right-Align \\ior with tabbed leaders' on the Body tab"),
"! Emergency stop.":                     _("Probably a TeX macro problem - contact support, or post a bug report"),
"! Not a letter.":                       _("Possible fault in the hyphenation file\n" +\
                                           "Try turning off Hyphenate option located on the Fonts+Scripts tab"),
"! Font \\extrafont":                     _("Fallback Font issue - set a font on the Fonts+Scripts tab.\n" +\
                                           "(Turn off the option 'Use Fallback Font' or specify a valid font)"),
"! Font":                                _("Cannot find the Font specified. Install it, restart PTXprint and try again\n" +\
                                          "or change the font to one that is already installed. More details below."),
"! Improper `at' size":                  _("Font size setting issue. Check to see if the font size in a style\n" +\
                                          "in or near the reference below is incorrect (maybe it is set to 0.00)."),
"! Too many }'s":                        _("Possibly a TeX macro issue - contact support, or post a bug report"),
"! This can't happen (page)":            _("Possibly a TeX macro issue - contact support, or post a bug report"),
"! I can't find file `paratext2.tex'.":  _("Possibly a faulty installation."),
"! I can't find file `ptx-tracing.tex'.": _("Possibly a faulty installation."),
"has no caller. Is it a nested or unclosed note?":  _("A footnote or cross reference starts inside another one, or an earlier one has no\n" +\
                                           "end marker (such as \\f* or \\x*). Look near the reference in the message above."),
"Reached end of book without finding \\esbe.":  _("A sidebar (\\esb) has no end marker. Add \\esbe where the sidebar should finish."),
"which is much too small":               _("A diglot column is too narrow for any text. Check the '% Width' values\n" +\
                                           "for the diglot texts, which should add up to 100%."),
"is thinner than the supplied limit":    _("A border line is thinner than can be printed reliably. Make it thicker\n" +\
                                           "in the border settings of the style named in the message above."),
"Runaway argument?":                     _("Unknown issue. Possibly related to Right-aligned tabbed leaders. " +\
                                           "Try turning off various settings on the Advanced Tab."),
"Unknown":                               _("Oops! Something unexpected happened causing this unhandled error.\n" +\
                                           "Try using the 'Tidy Up' button on the Help tab and then try again.\n" +\
                                           "If you are still unable to proceed, use the 'Create Archive...' button\n" +\
                                           "on the Help tab to create a .zip file. Send it to your PTXprint support person\n" +\
                                           "for further assistance. Please include a description of the problem, and if\n" +\
                                           "known, state which setting was changed since it last worked.")
}

_pdfmodes = {
    'rgb': ("Screen", "Digital"),
    'cmyk': ("CMYK", "Transparent")
}

_joblock = None
def lockme(job):
    global _joblock
    if _joblock is not None:
        return False
    _joblock = job
    return True

def unlockme():
    global _joblock
    _joblock = None

def isLocked():
    global _joblock
    return _joblock is not None

class RunJob:

    def __init__(self, printer, scriptsdir, macrosdir, args, inArchive=False):
        self.stopcheck = None       # a function that says to stop (timed out or Stop pressed)
        self.scriptsdir = scriptsdir
        self.printer = printer
        self.macrosdir = macrosdir
        self.tempFiles = []
        self.picfiles = []
        self.tmpdir = "."
        self.maxRuns = 1
        self.changes = None
        self.args = args
        self.res = 0
        self.thread = None
        self.busy = False
        self.ispdfxa = "Screen"
        self.inArchive = inArchive
        self.noview = False
        self.noaction = False
        self.norun = False
        self.nothreads = False
        self.nopdf = False
        self.notracing = False
        self.silent = False
        self.forcedlooseness = None
        # self.oldversions = 1
        self.docreatediff = False
        self.diffresult = None
        # self.onlydiffs = True
        # self.diffPdf = None
        self.rerunReasons = []
        self.coverfile = None
        self.extrafiles = {}
        self.piclist = None
        self.outfname = None
        self.pdffile = None
        self.env = None

    def fail(self, txt, res=1):
        if not self.res:
            self.res = res      # nothing was printed: the exit code (docs/documentation/exitcodes.md)
        self.printer.doStatus(txt, warning=True)
        self.printer.finished(False)
        self.busy = False
        unlockme()

    def doit(self, noview=False, noaction=False):
        if not lockme(self):
            return False
        self.noview = noview
        self.noaction = noaction
        self.texfiles = []
        if self.printer.ptsettings is None:
            self.fail(_("Illegal Project"))
            return
        self.printer.loadHyphenation()
        self.printer.incrementProgress(True, stage="pr")
        self.info = TexModel(self.printer, self.printer.ptsettings, self.printer.prjid,
                    inArchive=self.inArchive, notracing=self.notracing)
        self.info.debug = self.args.debug
        self.tempFiles = []
        self.prjid = self.info.dict["project/id"]
        configid = self.info.dict["config/name"]
        self.prjdir = self.printer.project.path
        if self.prjid is None or not len(self.prjid):     # can't print no project
            self.fail(_("No project"))      # also unlocks, or every later print says busy
            return
        self.tmpdir = self.printer.project.printPath(configid)
        os.makedirs(self.tmpdir, exist_ok=True)
        bks = self.printer.getBooks(files=True, errors=True)
        jobs = []       # [(bkid/module_path, False) or (RefList, True)] 
        logger.debug(f"{self.printer.bookrefs=}")
        lastbook = None
        self.printer.wipe_usfms(self.printer.bookrefs)
        if self.printer.bookrefs is not None:
            for r in self.printer.bookrefs:
                if r.first.book != lastbook:
                    jobs.append((RefList((r, )), True))
                    lastbook = r.first.book
                elif len(jobs):
                    jobs[-1][0].append(r)
        if not len(jobs):
            jobs = [(b, False) for b in bks]

        logger.debug(f"{jobs=}")
        reasons = self.info.prePrintChecks()
        if len(reasons):
            self.fail(", ".join(reasons), res=7 if self.info.missingFont() else 1)
            return
        if not len(jobs):
            self.fail(_("No books to print"))
            return

        self.books = []
        self.maxRuns = 1 if self.printer.get("c_quickRun") else (self.args.runs or 5)
        self.changes = None
        # set values based on UI components
        self.ispdfxa = self.printer.get("fcb_outputFormat") or "Screen"
        self.docreatediff = self.printer.docreatediff
        if not self.inArchive:
            self.checkForMissingDecorations()
        
        if True: # self.info.asBool("project/combinebooks"):
            joblist = [jobs]
        else:
            joblist = [[j] for j in jobs]

        captions = []
        diginfos = {}
        self.info["diglotcaptions_"] = ""
        if self.printer.get("c_diglot") and not self.printer.isDiglot:
            # Every other text of the diglot has to be there. Printing without one gave a TeX
            # error about the column, or a single text with no word of why
            missing = []
            for k, pg in self.printer.polyglots.items():
                if k == "L":
                    continue
                dv = self.printer.diglotViews.get(k)
                if dv is None:
                    try:
                        dv = self.printer.createDiglotView(k)
                    except ValueError:
                        dv = None
                if dv is None:
                    missing.append(_("{} is project {} (layout {})").format(k, pg.prj, pg.cfg))
            if len(missing):
                self.printer.doError(_("This diglot can't be printed: a project or layout it uses was not found"),
                        secondary="\n".join(missing) + "\n\n" + _("Choose the right project and layout on the Diglot tab."),
                        show=not self.printer.get("c_quickRun"))
                self.fail(_("Diglot project or layout not found: ") + "; ".join(missing))
                return
        if len(self.printer.diglotViews):
            for k, dv in self.printer.diglotViews.items():
                if dv is None:
                    dv = self.printer.createDiglotView(k)
                if dv is None:
                    continue
                dv.loadHyphenation()
                # digfraction = self.info.dict["document/diglotprifraction"]
                # digprjid = self.info.dict["document/diglotsecprj"]
                # digcfg = self.info.dict["document/diglotsecconfig"]
                digcfg = self.printer.polyglots.get(k, None)
                if digcfg is not None and digcfg.captions:
                    captions.append(k)
                digprjdir = dv.project.path
                digptsettings = ParatextSettings(digprjdir)
                diginfos[k] = TexModel(dv, digptsettings, dv.prjid, inArchive=self.inArchive,
                            diglotbinfo=self.info, digcfg=digcfg, notracing=self.notracing)
                reasons = diginfos[k].prePrintChecks()
                if len(reasons):
                    self.fail(", ".join(reasons) + " in diglot secondary",
                              res=7 if diginfos[k].missingFont() else 1)
                    return
                digbooks = dv.getAllBooks()
                serialbooks = {b for b in re.split(r"[\s,]+", (self.info["document/diglotserialbooks"] or "").strip()) if b}
                badbooks = set()
                for j in joblist:
                    allj = set(r[0][0].first.book for r in j if r[1])
                    temp = [b for b in j if b[1] and b[0][0].first.book in digbooks]
                    keptbooks = set(r[0][0].first.book for r in temp if r[1])
                    badbooks.update((allj - keptbooks) - serialbooks)
                if len(badbooks):
                    self.printer.doError("These books are not available in the secondary diglot project", " ".join(sorted(badbooks)),
                                         show=not self.printer.get("c_quickRun"))
                    self.res = 1
                    self.printer.finished(False)
                    self.busy = False
                    unlockme()
                    return
            self.info["diglotcaptions_"] = "".join(captions)
            self.texfiles += sum((self.digdojob(j, diginfos) for j in joblist), [])
        else: # Normal (non-diglot)
            self.texfiles += sum((self.dojob(j) for j in joblist), [])
        self.printer.tempFiles = self.texfiles  # Always do this now - regardless!
        return self.res

    def dojob(self, jobs):
        donebooks = []
        # import pdb; pdb.set_trace()
        for i, j in enumerate(jobs):
            if len(jobs) >= 5 and i % (len(jobs) // 5) == 0:
                self.info.printer.incrementProgress(True, stage="pr")
            b = j[0][0].first.book if j[1] else j[0]
            logger.debug(f"Converting {b} in {self.tmpdir} from {self.prjdir}")
            try:
                out = self.info.convertBook(b, j[0], self.tmpdir, self.prjdir, j[1], bkindex=i, noaction=self.noaction)
            except FileNotFoundError as e:
                # Some FileNotFoundErrors carry no message (str(e) == ""), which gave a blank dialog
                msg = str(e) or _("Can't find a file needed to process {} ({})").format(b, type(e).__name__)
                logger.debug(f"FileNotFoundError converting {b}: {e!r}\n" + "".join(traceback.format_exception(e)))
                self.printer.doError(msg)
                out = None
            donebooks.append(out)
            if out is None:
                continue
            outpath = os.path.join(self.tmpdir, out)
            if not self.noaction:
                triggers = {}
                if self.info["notes/ifxrexternalist"]:
                    triggers = self.info.createXrefTriggers(b, self.prjdir, triggers)
                if self.info.dict.get("studynotes/txlinclquestions", False):
                    triggers = transcel(triggers, b, self.prjdir, self.info.dict.get("studynotes/txllangtag", "en-US"), 
                                        rtl=self.info.dict.get("document/ifrtl", False),
                                        overview=self.info.dict.get("studynotes/txloverview", False),
                                        boldover=self.info.dict.get("studynotes/txlboldover", True),
                                        numberedQs=self.info.dict.get("studynotes/txlnumbered", True),
                                        showRefs=self.info.dict.get("studynotes/txlshowrefs", False),
                                        usfm=self.printer.get_usfms().get(b))
                if len(triggers):
                    outtriggers(triggers, b, outpath+".triggers")
                else:
                    try:
                        os.remove(outpath+".triggers")
                    except FileNotFoundError:
                        pass
        if not len(donebooks):
            unlockme()
            return []
        if all(out is None for out in donebooks):
            # every book failed (and said why): running TeX on nothing only adds a misleading TeX error
            self.fail(_("Nothing to print: none of the books or modules could be read"))
            return []
        self.books += donebooks
        self.info["project/bookids"] = [r[0][0].first.book if r[1] else "MOD" for r in jobs]
        self.info["project/books"] = donebooks
        res = self.sharedjob(jobs)
        if self.info['notes/ifxrexternalist']:
            res += [os.path.join(self.tmpdir, out+".triggers") for out in donebooks if out is not None]
        return [os.path.join(self.tmpdir, out) for out in donebooks if out is not None] + res

    def digdojob(self, jobs, diginfos):
        _digSecSettings = ["paper/pagesize", "paper/height", "paper/width", "paper/margins",
                           "paper/topmarginfactor", "paper/bottommarginfactor",
                           "paper/headerposition", "paper/footerposition", "paper/ruleposition",
                           "document/ch1pagebreak", "document/bookintro", "document/introoutline", 
                           "notes/iffootnoterule", "notes/xrlocation", "notes/fneachnewline", 
                           "notes/xreachnewline", "document/filterglossary", "document/chapfrom", 
                           "document/chapto", "document/ifcolorfonts", "document/ifshow1chbooknum"]
        sheets = {}
        keyarr = ["L"]
        if self.outfname is None:
            self.outfname = self.info.printer.baseTeXPDFnames([r[0][0].first.book if r[1] else r[0] for r in jobs])[0] + ".tex"
        self.info.dict.setdefault("diglots_", {})
        texfiles = []
        syntaxErrors = []
        bookids = [r[0][0].first.book if r[1] else "MOD" for r in jobs]     # as dojob: one per job, like books
        for k, diginfo in diginfos.items():
            digdonebooks = [None] * len(jobs)
            diginfo["project/bookids"] = bookids
            diginfo["project/books"] = digdonebooks
            diginfo["document/ifdiglot"] = "%"
            diginfo["footer/ftrcenter"] = "-empty-"
            diginfo["footer/ifftrtitlepagenum"] = "%"
            diginfo["fancy/pageborder"] = "%"
            diginfo["document/diffcolayout"] = False
            diginfo["snippets/diglot"] = False
            docdir = self.info["/ptxdocpath"]
            for s in _digSecSettings:
                diginfo[s]=self.info[s]

            # create differential ptxprint.sty
            cfgname = self.info['config/name']
            outstyname = os.path.join(self.tmpdir, f"diglot_{k}.sty")
            with open(outstyname, "w", encoding="utf-8") as outf:
                diginfo.printer.styleEditor.output_diffile(outf, basesheet=self.info.printer.styleEditor.asStyle(None),
                                                           sheet=diginfo.printer.styleEditor.asStyle(None))
            diginfo["project/ptxprintstyfile_"] = outstyname.replace("\\", "/")

            logger.debug('Diglot processing jobs: {}'.format(jobs))
            if k == "R":
                sheets['L'] = self.info.printer.getStyleSheets()
            sheets[k] = diginfo.printer.getStyleSheets()
            keyarr.append(k)
            if diginfo['project/iffrontmatter'] != '%' or diginfo["project/sectintros"]:
                intf = diginfo.addInt(os.path.join(self.tmpdir, swapext(self.outfname, ext="tex", withext="_INTR.SFM")))
                if intf is not None:
                    texfiles.append(intf)
            diginfo["cfgrpath_"] = saferelpath(diginfo.printer.project.srcPath(diginfo.printer.cfgid), docdir).replace("\\","/")
            self.info.dict["diglots_"][k] = diginfo

        # Build the merge score/weight array from the "Weight" column on the Diglot(/Polyglot) page
        # (self.printer.polyglots[k].weight), falling back to an even split for any project that
        # doesn't have a weight set.
        defweight = int(1 + 100 / len(keyarr))
        scorearr = {}
        for k in keyarr:
            pg = self.printer.polyglots.get(k)
            w = getattr(pg, "weight", None) if pg is not None else None
            scorearr[k] = int(round(w)) if w is not None else defweight
        logger.debug(f"Diglot merge {scorearr=} from {keyarr=}")

        donebooks = [None] * len(jobs)     # one per job, as bookids
        versification = None
        reversifyinfo = None
        if self.info.dict['texpert/reversify']:
            vf = self.info.printer.ptsettings.versification
            if vf is not None:
                versification = Versification(os.path.join(self.info.printer.project.path, vf))
            reversifyinfo = (versification, self.info.dict['texpert/showvpvrse'], self.info.dict['texpert/showvpchap'])
        for i, j in enumerate(jobs):
            b = j[0][0].first.book if j[1] else j[0]
            # logger.debug(f"Diglot[{k}]({b}): f{self.tmpdir} from f{self.prjdir}") # broken (missing k)
            inputfiles = []
            left = None
            try:
                out = self.info.convertBook(b, j[0], self.tmpdir, self.prjdir, j[1], noaction=self.noaction)
            except FileNotFoundError as e:
                self.printer.doError(str(e))
                out = None
            if out is None:
                continue
            left = os.path.join(self.tmpdir, out)
            inputfiles.append(left)
            donebooks[i] = out
            texfiles.append(left)
            for k, diginfo in diginfos.items():
                digprjdir = diginfo.printer.project.path
                try:
                    digout = diginfo.convertBook(b, j[0], self.tmpdir, digprjdir, j[1], reversify=reversifyinfo, noaction=self.noaction)
                except FileNotFoundError as e:
                    self.printer.doError(str(e))
                    digout = None
                else:
                    if digout is not None:
                        right = os.path.join(self.tmpdir, digout)
                        inputfiles.append(right)
                        texfiles.append(right)
                        diginfo["project/books"][i] = digout
                        self.books.append(digout)
            serialbooks = {b for b in re.split(r"[\s,]+", (self.info["document/diglotserialbooks"] or "").strip()) if b}
            if left and b not in serialbooks: # nonScriptureBooks:
                # Now merge the secondary text (right) into the primary text (left) 
                outFile = re.sub(r"^(.*)\.(.*?)$", r"\1-diglot.\2", left)
                donebooks[i] = os.path.basename(outFile)
                logFile = os.path.join(self.tmpdir, "ptxprint-merge.log")

                mode = self.info["document/diglotmergemode"]
                if mode in ('True', 'False', 'doc') or not mode:
                    mode = "scores"     # 'Document Based' (doc) merge mode has been removed
                sync = "normal"
                if "-" in mode:
                    (mode, sync) = mode.split("-")
                logger.debug(f"usfmerge2({inputfiles}) -> {outFile} with {logFile=} {mode=} {sync=}")
                # Do we ask the merge process to write verification files? (use diff -Bws to confirm they are they same as the input)
                debugmerge = logger.getEffectiveLevel() <= 5 
                if not self.noaction:
                    # A text that can't be parsed stops the merge of that book. Collect them all so
                    # the user sees every book that needs fixing in one message, not a traceback.
                    try:
                        usfmerge2(inputfiles, keyarr, outFile, stylesheets=sheets, mode=mode, synchronise=sync, debug=debugmerge, scorearr=scorearr, changes=self.info.changes.get("merged", []), book=b)
                    except SyntaxError as e:
                        syntaxErrors.append("{}: {}".format(b, e))
                        continue
                texfiles += [outFile, logFile]

        if len(syntaxErrors):
            prtDrft = _("And check if a faulty rule in PrintDraftChanges.txt has caused the error(s).") if self.info["project/usechangesfile"] else ""
            self.printer.doError(_("Failed to merge texts due to a Syntax Error:"),
                secondary="\n".join(syntaxErrors)+"\n\n"+_("Run the Basic Checks in Paratext to ensure there are no Marker errors "+ \
                "in either of the diglot projects. If this error persists, try running the Schema Check in Paratext as well.") + " " + prtDrft,
                title=_("PTXprint [{}] - Diglot Merge Error!").format(VersionStr), copy2clip=True,
                show=not self.printer.get("c_quickRun"))
            self.fail(_("The diglot texts could not be merged"))
            return []

        if not any(donebooks): # or not len(digdonebooks):
            unlockme()
            return []

        self.info["project/bookids"] = bookids
        self.info["project/books"] = donebooks
        logger.debug(f"{donebooks=}")

        self.info["_isDiglot"] = True
        res = self.sharedjob(jobs, diglots=True)
        texfiles += res
        return texfiles

    def sharedjob(self, jobs, prjid=None, prjdir=None, extra="", diglots=False):
        logger.debug(f"in runjob sharedjob usesysfonts: {self.info['texpert/usesysfonts']}")
        nosysfonts = not self.info['texpert/usesysfonts'] or self.args.nofontcache
        genfiles = []
        if prjid is None:
            prjid = self.prjid
        if prjdir is None:
            prjdir = self.prjdir
        cfgname = self.info['config/name']
        if cfgname is None or cfgname == "":
            cfgname = ""
        else:
            cfgname = "-" + cfgname
        if self.outfname is None:
            self.outfname = self.info.printer.baseTeXPDFnames([r[0][0].first.book if r[1] else r[0] for r in jobs])[0] + ".tex"
        self.info.update(None)
        if self.info['project/iffrontmatter'] != '%':
            frtfname = os.path.join(self.tmpdir, swapext(self.outfname, ext=".tex", withext="_FRT.SFM"))
            self.info.createFrontMatter(frtfname)
            genfiles.append(frtfname)
        if self.info["project/sectintros"]:
            intf = self.info.addInt(os.path.join(self.tmpdir, swapext(self.outfname, ext=".tex", withext="_INT.SFM")))
            if intf is not None:
                genfiles.append(intf)
            if diglots:
                addintlist = [r"\diglottrue\zglot|L\*"+self.info["project/intfile"]]
                for k in self.printer.diglotViews.keys():
                    diginfo = self.info.dict["diglots_"][k]
                    intf = diginfo.addInt(os.path.join(self.tmpdir, swapext(self.outfname, ext=".tex", withext=f"_INT{k}.SFM")))
                    if intf is not None:
                        genfiles.append(intf)
                    addintlist.append(f"\\zglot|{k}\\*"+diginfo["project/intfile"])
                addintlist.append(r"\zglot|\*")
                self.info["project/intfile"] = "".join(addintlist)
        self.info["document/piclistfile"] = ""
        if self.info.asBool("document/ifinclfigs"):
            self.printer.incrementProgress(stage="gp")
            self.picfiles = self.gatherIllustrations(jobs, prjdir, diglots=diglots)
            # self.texfiles += self.gatherIllustrations(info, jobs, self.args.paratext)
        # filedir = self.printer.project.printPath(self.info.dict["config/name"], noext=True)
        filedir = self.printer.project.printPath(self.info.dict["config/name"])
        texfiledat = self.info.asTex(filedir=filedir, jobname=swapext(self.outfname, ext=".tex"), extra=extra, diglots=diglots)
        with open(os.path.join(self.tmpdir, self.outfname), "w", encoding="utf-8") as texf:
            texf.write(texfiledat)
        genfiles += [os.path.join(self.tmpdir, swapext(self.outfname, ext=".tex", withext=x)) for x in (".tex", ".xdv")]
        if self.inArchive:
            return genfiles
        self.env = dict(os.environ)
        self.env["hyph_size"] = "65521"     # always run with maximum prime hyphenated words size (xetex is still tiny ~200MB resident)
        # os.putenv("extra_mem_bot", "5000000")    # extra main memory on top of 5M
        self.env["stack_size"] = "32768"    # extra input stack space (up from 5000)
        # os.putenv("save_size", "1000000")    # extra increase save stack from 80000
        self.env["pool_size"] = "12500000"  # Double conventional pool size for big jobs (Full Bible with xrefs)
        self.env["max_print_line"] = "32767"    # Allow long error messages
        ptxmacrospath = os.path.abspath(self.macrosdir)
        ptxmacrobase = os.path.join(pycodedir(), 'ptx2pdf')
        if not os.path.exists(ptxmacrobase):
            for i in range(3, 6):
                ptxmacrobase = os.path.join(pycodedir(), *([".."] * i), "src")
                if os.path.exists(ptxmacrobase):
                    break
        if not os.path.exists(ptxmacrospath) or not os.path.exists(os.path.join(ptxmacrospath, "paratext2.tex")):
            ptxmacrospath = os.path.abspath(ptxmacrobase)
        if not os.path.exists(ptxmacrospath):
            for b in (getattr(sys, 'USER_BASE', '.'), sys.prefix):
                if b is None:
                    continue
                ptxmacrospath = os.path.abspath(ptxmacrobase)
                if os.path.exists(ptxmacrospath):
                    break

        pathjoiner = (";" if sys.platform.startswith("win") else ":")
        envtexinputs = self.env.get("TEXINPUTS")
        texinputs = envtexinputs.split(pathjoiner) if envtexinputs is not None and len(envtexinputs) else []
        for a in (os.path.abspath(self.tmpdir), ptxmacrospath):
            if a+"//" not in texinputs:
                texinputs.append(a+"//")
        miscfonts = getfontcache().fontpaths[:]
        if sys.platform.startswith("darwin") and not nosysfonts:
            miscfonts.extend(["/System/Library/Fonts", "/Library/Fonts"])
        elif sys.platform.startswith("win") and not nosysfonts:
            a = "/usr/share/ptx2pdf/texmacros"
            if a not in texinputs:
                texinputs.append(a)
            miscfonts.append("/usr/share/ptx2pdf/texmacros")
        self.ownfontsdir = os.path.abspath(os.path.join(ptxmacrospath, '..', 'fonts'))
        miscfonts.append(self.ownfontsdir)
        miscfonts.append(os.path.join(self.tmpdir, "fonts"))
        sfonts = os.path.join(self.prjdir, "shared", "fonts")
        miscfonts.append(sfonts)
        miscfonts.append(ptxmacrospath)     # for mappings/ which must be in the fonts path
        if len(miscfonts):
            if nosysfonts:
                fcs = "\n    ".join(['<dir>{}</dir>'.format(os.path.abspath(d)) for d in miscfonts])
                with open(os.path.join(self.tmpdir, 'fonts.conf'), "w") as outf:
                    outf.write(fontconfig_template_nofc.format(fontsdirs=fcs))
                self.env["FONTCONFIG_FILE"] = os.path.join(self.tmpdir, "fonts.conf")
                logger.debug(f"FONTCONFIG_FILE={os.path.join(self.tmpdir, 'fonts.conf')}")
                self.env["MISCFONTS"] = pathjoiner.join((ptxmacrospath, sfonts))
            else:
                # This job's own fonts.conf, with absolute directories: the shared one can be
                # rewritten by another ptxprint at any time, and its relative project fonts
                # directory only works three levels below the project.
                testsuite = getattr(self.args, 'testsuite', False)
                dirs, _ = fontsconf_dirs(getattr(self.args, 'fontpath', None), testsuite=testsuite)
                dirs = [d for d in dirs if os.path.isabs(d)]
                for d in miscfonts:
                    d = os.path.abspath(d)
                    if d not in dirs:
                        dirs.append(d)
                with open(os.path.join(self.tmpdir, 'fonts.conf'), "w", encoding="utf-8") as outf:
                    outf.write(fontsconf_text(dirs, testsuite=testsuite))
                self.env["FONTCONFIG_FILE"] = os.path.join(self.tmpdir, "fonts.conf")
                logger.debug(f"FONTCONFIG_FILE={self.env['FONTCONFIG_FILE']}")
                self.env["MISCFONTS"] = pathjoiner.join(miscfonts)
        logger.debug(f"MISCFONTS={pathjoiner.join(miscfonts)}")
        logger.debug("TEXINPUTS={} becomes {}".format(os.getenv('TEXINPUTS'), pathjoiner.join(texinputs)))
        logger.debug(f"{pathjoiner.join(miscfonts)=}")
        self.env['TEXINPUTS'] = pathjoiner.join(texinputs)
        # if os.system == "win32":
        #     os.putenv('TEXMFCNF', os.path.join(pt_bindir(), "xetex", "texmf_dist", "web2c"))
        prevcwd = os.getcwd()
        os.chdir(self.tmpdir)
        outpath = os.path.join(self.tmpdir, '..', self.outfname[:-4])
        pdfext = _outputPDFtypes.get(self.printer.get("fcb_outputFormat", "")) or ""
        pdfext = "_" + pdfext if len(pdfext) else ""
        if self.pdffile is None:
            self.pdffile = outpath + f"{pdfext}.pdf"
        logger.debug(f"{self.pdffile} exists({os.path.exists(self.pdffile)})")
        oldversions = int(self.printer.get('s_keepVersions', '0'))
        if self.printer.docreatediff and oldversions < 1:
            oldversions = 1     # comparing with the previous PDF needs that PDF to be kept
        if oldversions > 0:
            for c in range(oldversions, 0, -1):
                opdffile = self.pdffile[:-4] + "_{}.pdf".format(c)
                ipdffile = self.pdffile[:-4] + "_{}.pdf".format(c-1) if c > 1 else self.pdffile
                if os.path.exists(opdffile):
                    os.remove(opdffile)
                if os.path.exists(ipdffile):
                    logger.debug(f"Rename {ipdffile} to {opdffile}")
                    try:
                        copy2(ipdffile, opdffile)
                        copystat(ipdffile, opdffile)
                    except OSError as e:
                        log.error(f"Failed to copy: {ipdffile} to {opdffile}")
        if self.norun:      # the page filler runs xetex itself later, relying on cwd being tmpdir
            return genfiles
        try:
            if self.nothreads:
                self.run_xetex(self.outfname, self.pdffile)
            else:
                self.thread = Thread(target=self.run_xetex, args=(self.outfname, self.pdffile))
                self.busy = True
                logger.debug("sharedjob: Starting thread to run xetex")
                self.thread.start()
                self.info.printer.waitThread(self.thread)
            self.done_job(self.outfname, self.pdffile)
        finally:
            # Don't stay in the config's output folder: Windows then won't let it be deleted
            try:
                os.chdir(prevcwd)
            except OSError:
                pass
        return genfiles

    def wait(self):
        logger.debug("Waiting for thread: {}, {}".format(self.busy, isLocked()))
        if self.busy:
            self.thread.join()
        unlockme()
        return self.res

    def getxdvname(self, texfname):
        if self.info["finishing/extraxdvproc"]:
            res = swapext(texfname, ext=".tex", withext="_proc.xdv")
        else:
            res = swapext(texfname, ext=".tex", withext=".xdv")
        return res

    def processxdv(self, inxdv, outxdv):
        procxdv(inxdv, outxdv)

    def _runTocChanges(self, passname, bk, dat):
        """ Runs the changes.txt rules after sections(toc) or sections(lot) over the
            generated (sorted) contents or lists of things, dat, for bk (TOC or LOT) """
        changes = getattr(self.info, 'changes', None) or {}
        if not len(changes.get(passname, [])):
            return dat
        return runChanges(changes[passname], bk, dat)

    def run_xetex(self, outfname, pdffile):
        numruns = 0
        cachedata = {}
        texspfields = { "marginnote":  (11, 12),
                        "noteid":      (4, 5),
                        "parnote":     (4, 5),
                        "parpageend":  (0, 1),
                        "colstart":    (3, 4),
                        "parend":      (1, 2),
                        "parstart":    (4, 5) }
        retexspfns = re.compile(r"^\\@("+"|".join(texspfields.keys())+r")\s*\{")
        def cmptexfiles(data, datb):
            linesa = data.splitlines()
            linesb = datb.splitlines()
            if len(linesa) != len(linesb):
                return False
            for la, lb in zip(linesa, linesb):
                if not (m := retexspfns.match(la)):
                    if la != lb:
                        return False
                    continue
                if not lb.startswith("\\@"+m.group(1)):
                    return False
                va = la[m.end():-1].split("}{")
                vb = lb[m.end():-1].split("}{")
                for i in texspfields[m.group(1)]:
                    if (int(va[i]) - int(vb[i])) ** 2 > 10:
                        return False
            return True

        def cmpdat(data, datb):
            return data == datb

        def cmpnocomments(data, datb):      # e.g. the .lot, which starts with when it was made
            def strip(d):
                return [l for l in (d or "").splitlines() if not l.startswith("%")]
            return strip(data) == strip(datb)

        cacheexts = {"toc":          (_("table of contents"), True, cmpdat), 
                     "picpages":     (_("image copyrights"), False, cmpdat), 
                     "parlocs":      (_("chapter positions"), True, cmptexfiles),
                     "marginnotes":  (_("margin note positions"), True, cmptexfiles),
                     "lot":          (_("lists of things"), True, cmpnocomments)}

        marginnotesfname = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext=".marginnotes"))
        if os.path.exists(marginnotesfname):
            for _attempt in range(4):
                try:
                    os.unlink(marginnotesfname)
                    break
                except PermissionError:
                    if _attempt < 3:
                        time.sleep(0.5)
                    else:
                        logger.warning(f"Cannot delete marginnotes file — still locked, skipping: {marginnotesfname}")
        for a in cacheexts.keys():
            fpath = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext="."+a))
            if a in ("toc", "lot"):
                # after each run the .toc (and .lot) is rewritten (sorted, with variants): what XeTeX wrote is
                # kept as _org, and that is what the next run's .toc must be compared with
                orgpath = swapext(fpath, withpref="_org")
                if os.path.exists(orgpath):
                    fpath = orgpath
            cachedata[a] = self.readfile(fpath)
        if self.maxRuns == 0:
            numruns = -1
        while numruns < self.maxRuns:
            self.printer.incrementProgress(stage="lo", run=numruns)
            commentstr = " ".join([
                    "date="+datetime.today().isoformat(),
                    "ptxprint_version="+VersionStr,
                    "run="+str(numruns)])
            cmd = ["xetex", "-halt-on-error", "-interaction=nonstopmode",
                   '-output-comment="'+commentstr+'"', "-no-pdf"]
            actions = []
            if self.forcedlooseness is not None:
                actions.append(r"\def\ForcedLooseness{{{}}}".format(self.forcedlooseness))
            sat = int(self.printer.get("s_stopat", 0))
            if sat > 0:
                actions.append(r"\def\fastendchapter{{{}}}".format(sat))
            if len(actions):
                actions.append(r"\input {}".format(outfname))
            else:
                actions.append(outfname)
            action = "".join(actions)
            logger.debug(f"Running: {cmd} {action}")
            callkw = {}
            if self.silent:
                callkw['stdout'] = subprocess.DEVNULL
            self.cpu_seconds = child_cpu_time(None)
            self.runner = call(cmd + [action], cwd=self.tmpdir, env=self.env, **callkw)
            if isinstance(self.runner, subprocess.Popen) and self.runner is not None:
                # must use communicate() not wait(): if stdout is a pipe, the child
                # blocks once the pipe buffer fills and we deadlock waiting for it
                (procout, procerr) = self._communicate()
                self.cpu_seconds = child_cpu_time(self.runner) - self.cpu_seconds
                self.res = self.runner.returncode
                if procout:
                    logger.debug(procout.decode("UTF-8", errors="ignore") if isinstance(procout, bytes) else procout)
            elif isinstance(self.runner, subprocess.CompletedProcess):
                self.res = self.runner.returncode
                if self.runner.stdout not in (None, subprocess.DEVNULL):
                    logger.debug(self.runner.stdout.decode('UTF-8'))
            else:
                self.res = self.runner
            if not self.silent:
                print("cd {}; xetex {} -> {}".format(self.tmpdir, outfname, self.res))
            logfname = swapext(outfname, ext=".tex", withext=".log")
            (self.loglines, rerun) = self.parselog(os.path.join(self.tmpdir, logfname), rerunp=True, lines=300)
            self.info.printer.editFile_delayed(logfname, "wrk", "tb_XeTeXlog", False)
            numruns += 1
            self.rerunReasons = []
            tocfname = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext=".toc"))
            if self.res != 0:       # < 0: killed by a signal
                rerun = False
                if os.path.exists(tocfname):
                    os.remove(tocfname)
                break
            rererun = rerun
            if rerun:
                self.rerunReasons.append(_("Tex log"))
            if os.path.exists(marginnotesfname):
                (tsize, ttop, tbot) = self.info.getTextBlockSize()
                mncols = 2 if self.info.dict.get("paper/columns", "1") == "2" or self.info.asBool("document/diffcolayout") else 1
                if tidymarginnotes(marginnotesfname, psize=tsize, top=ttop, bot=tbot, quiet=self.silent,
                                   rtl=self.info.dict.get("document/ifrtl", "false") == "true", ncols=mncols):
                    rererun = True
                    self.rerunReasons.append("margin notes")
                    if self.maxRuns == 1:
                        self.maxRuns = 2
            for a, v in cacheexts.items():
                testdata = cachedata[a]
                fpath = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext="."+a))
                cachedata[a] = self.readfile(fpath)
                # logging.log(11, f"{a} =\n{cachedata[a]}")
                if not v[2](testdata, cachedata[a]):
                    if numruns >= self.maxRuns or not cacheexts[a][1]:
                        self.rerunReasons.append(cacheexts[a][0])
                    else:
                        print("Rerunning because the {} changed".format(v[0]))
                        rererun = True
            delayed = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext=".delayed"))
            if not rerun and os.path.exists(delayed):
                with open(delayed, encoding="utf-8") as inf:
                    for l in inf.readlines():
                        if l.startswith(r"\Rerun{"):
                            rerun = rererun = True      # rererun decides whether to go round again
                            self.rerunReasons.append("Delayed file")
                            print("Rerunning because the delayed file asked us to")
                            break
            if os.path.exists(tocfname):
                tailoring = self.printer.ptsettings.getCollation()
                ducet = tailored(tailoring.text) if tailoring else None
                bklist = self.printer.getBooks()
                copyfile(tocfname, swapext(tocfname, withpref="_org"))
                toc = TOC(tocfname)
                newtoc = generateTex(toc.createtocvariants(bklist, ducet=ducet))
                lots = ListsOfThings(tocfname)     # TeX writes the lists of things here when there is a TOC
                if len(lots):
                    newtoc += "\n" + self._runTocChanges("lot", "LOT",
                                    lots.generateTex(self.printer.ptsettings, ducet=ducet))
                newtoc = self._runTocChanges("toc", "TOC", newtoc)     # over all of it, lists included
                with open(tocfname, "w", encoding="utf-8") as outf:
                    outf.write(newtoc)
            lotfname = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext=".lot"))
            if os.path.exists(lotfname):           # and here when there isn't
                lots = ListsOfThings(lotfname)
                if len(lots):
                    copyfile(lotfname, swapext(lotfname, withpref="_org"))    # for the rerun test
                    tailoring = self.printer.ptsettings.getCollation()
                    ducet = tailored(tailoring.text) if tailoring else None
                    with open(lotfname, encoding="utf-8") as inf:
                        firstline = inf.readline()
                    with open(lotfname, "w", encoding="utf-8") as outf:
                        outf.write(firstline if firstline.startswith("%") else "")
                        outf.write(self._runTocChanges("lot", "LOT",
                                    lots.generateTex(self.printer.ptsettings, ducet=ducet)) + "\n")
            if not rererun:
                break
        else:
            print(_("Maximum runs exceeded"))
        logging.info(f"It took {numruns} runs to get here")

        rerunnable = set([v[0] for v in cacheexts.values() if v[1]])
        if self.maxRuns > 1 and numruns >= self.maxRuns and not self.res \
                and (rererun or rerunnable.intersection(self.rerunReasons)):
            logger.warning(f"Typesetting did not converge after {numruns} passes: {', '.join(self.rerunReasons)}")
            # lack of convergence is not an error
        if not self.res and not self.nopdf:
            self.printer.incrementProgress(stage="xp")
            self.xdvtopdf(outfname, pdffile)
        if not self.silent:
            print("Done")

    def xdvtopdf(self, outfname, pdffile):
        tmppdf = self.procpdfFile(outfname, pdffile)
        if self.info["finishing/extraxdvproc"]:
            self.processxdv(swapext(outfname, ext=".tex", withext=".xdv"), self.getxdvname(outfname))
        pdfv = 2.0 if self.info["document/printarchive"] else self.args.pdfversion / 10
        cmd = ["xdvipdfmx", "-E", "-V", str(pdfv), "-C", "16", "-v", "-o", pdffile]       # was tmppdf
        #if self.ispdfxa == "PDF/A-1":
        #    cmd += ["-z", "0"]
        if self.args.extras & 7:
            cmd.insert(-2, "-" + ("v" * (self.args.extras & 7)))
        self.cpu_seconds = child_cpu_time(None)
        with open(swapext(outfname, ext=".tex", withext=".xdvi_log"), "w") as outf:
            self.runner = call(cmd + [self.getxdvname(outfname)], cwd=self.tmpdir,
                                env=self.env, stdout=outf, stderr=outf)
        logger.debug(f"Running: {cmd} for {outfname}")
        if self.args.extras & 1:
            print(f"Subprocess return value: {self.runner}")
        if isinstance(self.runner, subprocess.Popen) and self.runner is not None:
            # communicate() rather than wait(), so a piped stdout can't deadlock us
            (procout, procerr) = self._communicate()
            self.cpu_seconds = child_cpu_time(self.runner) - self.cpu_seconds
            self.res = 4 if self.runner.returncode else 0
            if procout:
                logger.debug(procout.decode("UTF-8", errors="ignore") if isinstance(procout, bytes) else procout)
        elif isinstance(self.runner, subprocess.CompletedProcess):
            self.res = 4 if self.runner.returncode else 0
            logger.debug(f"{self.runner.stdout}")
        else:
            self.res = 4 if self.runner else 0
        self.printer.incrementProgress(stage="fn") #Suspect that this was causing it to SegFault (but no idea why)
        if self.res == 0:
            if not self.noview and not self.args.print: # We don't want pop-up messages if running in command-line mode
                self.printer.onIdle(self.printer.pdf_viewer.clear)
            if not self.procpdf(outfname, pdffile, burst=self.info['finishing/extractinserts'],
                                cover=self.info['cover/makecoverpage'] != '%'):
                self.res = 3
            # What this print produced, for sending to a printer: ' Finished' is the PDF to
            # print (the one shown), ' Original' xetex's output before any post-processing
            pdfFiles = self.extrafiles.copy()
            if ' Finished' not in pdfFiles:
                pdfFiles[' Finished'] = pdffile
            elif ' Original' not in pdfFiles:
                pdfFiles[' Original'] = pdffile
            self.printer.pdfFiles = pdfFiles

    def done_job(self, outfname, pdfname):
        # Work out what the resulting PDF was called
        startname = None
        logger.debug(f"done_job: {outfname}, {pdfname}, {self.res=}")
        cfgname = self.info['config/name']
        if cfgname is not None and cfgname != "":
            cfgname = "-"+cfgname
        else:
            cfgname = ""
        if pdfname is not None:
            print(pdfname)
        self.printer.onIdle(self.printer.set, "l_statusLine", "")
        print(f"{self.res=}")
        if self.res == 0:
            logger.debug(f"{self.noview=} {self.printer.isDisplay=} {pdfname=} doCreateDiff={self.printer.docreatediff}")
            comparing = bool(self.printer.docreatediff)     # the status line is then reporting on the comparison
            if self.printer.docreatediff:
                basename = self.printer.get("btn_selectDiffPDF")
                if basename == _("Previous PDF (_1)"):
                    basename = None
                ndiffcolor = self.printer.get("col_ndiffColor")
                odiffcolor = self.printer.get("col_odiffColor")
                onlydiffs = self.printer.get("c_onlyDiffs")
                diffpages = int(self.printer.get("s_diffpages") or 0)
                diffoffset = int(self.printer.get("s_diffOffset") or 0)
                smart = bool(self.printer.get("c_diffSmart"))
                ignore = []
                if self.printer.get("c_diffIgnoreHeadFoot"):
                    ignore.append("topbottom")
                if self.printer.get("c_diffIgnoreSides"):
                    ignore.append("sides")
                geometry = None
                if len(ignore):
                    if int(self.info.dict.get("finishing/pgsperspread", 1) or 1) > 1 or self.info.dict.get("finishing/scaletofit", False):
                        # the pages have been moved around, so where the margins are is no longer known
                        logger.warning("Not ignoring parts of the page when comparing: the pages have been imposed or scaled")
                        ignore = []
                    else:
                        parlocs = os.path.join(self.tmpdir, swapext(os.path.basename(outfname), ext=".tex", withext=".parlocs"))
                        geometry = self.printer.getDiffGeometry(parlocs)
                logger.debug(f"diffing from: {basename=} {pdfname=} {ignore=} {diffoffset=}")
                if basename is None or len(basename):
                    othername = pdfname[:-4] + "_1.pdf" if basename is None else basename
                    diffname = self.createDiff(pdfname, basename, outname=self.args.diffoutfile, dpi=self.args.diffdpi,
                                color=odiffcolor, onlydiffs=onlydiffs, oldcolor=ndiffcolor, limit=diffpages,
                                offset=diffoffset, ignore=ignore, geometry=geometry, smart=smart)
                    if diffname is not None and not self.noview and self.printer.isDisplay and os.path.exists(diffname):
                        self.printer.onIdle(self.printer.onShowPDF, path=diffname)
                        if diffname == pdfname:
                            # Say what really happened. Only a result of 0 means the PDFs are the same.
                            if not os.path.exists(othername):
                                msg = _("Nothing to compare with yet: make a change and print again") if basename is None \
                                      else _("Cannot find the PDF to compare with: {}").format(os.path.basename(othername))
                            else:
                                msg = {0: _("No differences found"),
                                       1: _("Cannot compare PDFs: Poppler or the image libraries are not available"),
                                       3: _("Cannot compare PDFs: the pages are different sizes"),
                                       4: _("No differences found, but the old Diff PDF is open and cannot be removed"),
                                       5: _("No pages could be compared. Check the Start Page Offset")}.get(self.diffresult,
                                            _("The PDFs could not be compared"))
                            self.printer.onIdle(self.printer.set, "l_statusLine", msg)
                self.printer.docreatediff = False
                startname = pdfname
            elif not self.noview and self.printer.isDisplay and os.path.exists(pdfname):
                startname = pdfname

            fname = os.path.join(self.tmpdir, swapext(os.path.basename(outfname), ext=".tex", withext=".log"))
            logger.debug(f"Testing log file {fname}")
            if os.path.exists(fname) and not self.notracing:
                with open(fname, "r", encoding="utf-8", errors="ignore") as logfile:
                    fulllog = logfile.read()
                log = fulllog[-60000:]
                statusfname = os.path.join(self.tmpdir, swapext(os.path.basename(outfname), ext=".tex", withext=".status"))
                smry, msgList, ufPages = summarizeTexLog(log, readUnderfills(statusfname))
                # Missing characters never stop the run, so they are looked for on every run; the PDF
                # just has gaps or boxes where they should be. They can be anywhere in the log.
                missingMsg, missingDetails = self.describeMissingChars(findMissingChars(fulllog))
                if missingMsg is not None:
                    smry["W"] += 1
                    msgList = missingDetails + msgList
                if not self.noview and not self.args.print:
                    self.printer.ufCurrIndex = 0
                    self.printer.ufPages = ufPages
                    sl = self.printer.builder.get_object("l_statusLine")
                if smry["E"] + smry["W"] > 0:
                    summaryLine = f"XeTeX Log Summary: Info: {smry['I']}   Warn: {smry['W']}   Error: {smry['E']}"
                    msgs = "\n".join(msgList)
                    try:
                        print("{}\n{}".format(summaryLine, msgs))
                    except UnicodeEncodeError:      # e.g. a cp1252 console and Syriac missing characters
                        print("{}\n{}".format(summaryLine, msgs).encode("ascii", "backslashreplace").decode("ascii"))
                    if comparing and smry["E"] == 0:
                        # Don't replace what the comparison said ("No differences found", ...) with advice
                        # about underfilled pages or warnings. Real errors are still shown.
                        logger.debug("Not showing the XeTeX log summary in the status line while comparing")
                    elif not self.noview and not self.args.print:
                        severity = "error" if smry["E"] > 0 else "warn"
                        if missingMsg is not None and smry["E"] == 0:
                            # Say plainly what is wrong; the other warnings are in the tooltip
                            self.printer.onIdle(self.printer.doStatus, missingMsg, warning=True)
                            self.printer.onIdle(sl.set_tooltip_text, msgs)
                            self.printer.onIdle(self.printer._setPrvReportStatus, missingMsg, msgs, severity)
                        elif len(msgList) == 1 and "underfilled" in msgs:
                            if "," not in msgs and "-" not in msgs:
                                msgs = re.sub(_("pages"), _("page"), msgs)
                            chkmsg = (_("Check pages:") + msgs.split(':')[1][:50].rstrip("0123456789- ")+" ...") if len(msgs) > 50 else msgs
                            if "," not in chkmsg and "-" not in chkmsg:
                                chkmsg = re.sub(_("pages"), _("page"), chkmsg)
                            self.printer.onIdle(self.printer.doStatus, chkmsg, warning=smry["E"] > 0)   # underfilled pages are advice, not a warning
                            self.printer.onIdle(sl.set_tooltip_text, "" if msgs == chkmsg else msgs)
                            self.printer.onIdle(self.printer._setPrvReportStatus, chkmsg, msgs, "error" if smry["E"] > 0 else None)
                        else:
                            self.printer.onIdle(self.printer.doStatus, summaryLine, warning=True)
                            self.printer.onIdle(sl.set_tooltip_text, "" if msgs == summaryLine else msgs)
                            self.printer.onIdle(self.printer._setPrvReportStatus, summaryLine, msgs, severity)
                    with open(fname, "a", encoding="utf-8", errors="ignore") as logfile:
                        logfile.write(f"\n{summaryLine}\n{msgs}")
            logger.debug(f"display {startname}")
            if not self.noview and startname is not None:
                if self.printer.get("c_layoutAnalysis"):
                    self.printer.incrementProgress(inproc=True, stage="al")
                self.printer.onIdle(self.printer.onShowPDF, path=startname, extras=self.extrafiles)
                self.printer.incrementProgress(inproc=True, stage=None)

        elif self.res == 3:
            self.printer.doError(_("Failed to create: ")+re.sub(r"\.tex",r".pdf",outfname),
                    secondary=_("Faulty PDF, could not parse"),
                    title="PTXprint [{}] - Error!".format(VersionStr), threaded=True)
        elif self.res == 4:
            logpath = os.path.join(self.tmpdir, swapext(outfname, ext=".tex", withext=".xdvi_log"))
            explain = None
            if os.path.exists(logpath):
                with open(logpath, encoding="utf-8", errors="replace") as inf:
                    loglines = inf.readlines()
                explain = self.pdfFontFailure("".join(loglines))
            else:
                loglines = [_("Bad xdvi file, probably failed to load a picture or font")]
            secondary = "".join(loglines[-12:])
            if explain is not None:
                secondary = explain + "\n\n" + _("Details:") + "\n" + secondary
            self.printer.doError(_("Failed to create: ")+re.sub(r"\.tex",r".pdf",outfname),
                    secondary=secondary,
                    title="PTXprint [{}] - Error!".format(VersionStr), threaded=True)
        else:
            finalLogLines = self.parseLogLines()
            self.printer.doError(_("Failed to create: ")+re.sub(r"\.tex",r".pdf",outfname),
                    secondary="".join(finalLogLines[:30]), title="PTXprint [{}] - Error!".format(VersionStr),
                    threaded=True, copy2clip=True)
            if not self.noview and not self.args.print: # We don't want pop-up messages if running in command-line mode
                self.printer.onIdle(self.printer.showLogFile)

        if len(self.rerunReasons) and self.printer.get("l_statusLine") == "":
            self.printer.doStatus(_("Rerun to fix: ") + ", ".join(self.rerunReasons), warning=True)
        self.printer.finished(self.res == 0)
        self.busy = False
        if not self.noview and not self.args.print and self.printer.isDisplay:
            spnr = self.printer.builder.get_object("spin_preview")
            if spnr.props.active:  # Check if the spinner is running
                self.printer.onIdle(spnr.stop)
            if self.printer.showPDFmode == "preview":
                self.printer.builder.get_object("dlg_preview").present()
        r = Report()
        reportf = os.path.join(self.tmpdir, swapext(os.path.basename(outfname), ext=".tex", withext=".html"))
        try:
            r.run_view(self.printer)
            r.generate_html(reportf, self.info.dict)
        except Exception as e:         # I don't like this catch all here, but anything could happen
            if os.path.exists(reportf):
                os.remove(reportf)
            s = traceback.format_exc()
            s += "\n{}: {}".format(type(e), str(e))
            logger.warning(f"During report generation this error occurred:\n{s}")
        finally:
            r.close()       # or every later print's log lines go to this report too
        logger.debug("done_job: Finishing thread")
        unlockme()
        if not self.noview and not self.args.print:
            self.printer.builder.get_object("t_find").set_placeholder_text("Search for settings")

    def parselog(self, fname, rerunp=False, lines=20):
        loglines = []
        rerunres = False
        if not os.path.exists(fname):
            return (loglines, rerunres)
        try:
            with open(fname, "r", encoding="utf-8", errors="ignore") as logfile:
                for i, l in enumerate(logfile.readlines()):
                    # "PARLOC: Rerun." and "PARLOC: Rerun with ..." (e.g. a RaiseItem changed)
                    if rerunp and l.startswith("PARLOC: Rerun"):
                        rerunres = True
                    loglines.append(l)
                    if len(loglines) > lines:
                        loglines.pop(0)
        except Exception:
            loglines.append("Logfile missing: "+fname)
        return (loglines, rerunres)

    def readfile(self, fname):
        try:
            with open(fname, "r", encoding="utf-8", errors="ignore") as inf:
                res = "".join(inf.readlines())
            return res
        except FileNotFoundError:
            return ""

    def pdfFontFailure(self, log):
        """ If making the PDF (xdvipdfmx) failed over a font, says which font and what to do about
            it, in words a user can act on. Otherwise returns None. """
        m = re.search(r"^xdvipdfmx:fatal: (.*)$", log, flags=re.M)
        if m is None:
            return None
        before = log[:m.start()]
        if not re.search(r"font|truetype|type ?1|cff", m.group(1), flags=re.I):
            return None
        # The message may name the file. If not, it is the last font xdvipdfmx loaded ("<file@size").
        f = re.search(r"([^\s\"<>]+\.(?:otf|ttf|ttc|otc|pfb))", m.group(1), flags=re.I)
        if f is not None:
            fpath = f.group(1)
        else:
            loaded = re.findall(r"<([^<>@]+\.(?:otf|ttf|ttc|otc|pfb))(?:\[\d+\])?@", before, flags=re.I)
            fpath = loaded[-1] if len(loaded) else None
        if fpath is None:
            res = _("The PDF could not be made because a font could not be put into it.")
        else:
            name = os.path.basename(fpath)
            if os.path.exists(fpath):
                f = TTFont(None, filename=fpath)
                if f.family:
                    name = (f.family + " " + (f.style or "")).strip()
            res = _("The PDF could not be made: the font {} ({}) could not be put into it.").format(name, fpath)
        if 'PS OpenType but no "CFF " table' in before:
            res += " " + _("Its outlines are CFF2 (a variable font with PostScript outlines), which can't be embedded in a PDF.")
        res += "\n" + _("Choose a different font for the text or styles that use it.")
        return res

    def texFontFailure(self, line):
        """ Explains a TeX "! Font ... not loadable" error by what asked for the font: a style
            (named in the TeX font identifier), PTXprint itself, or a plain TeX command in the text. """
        m = re.match(r'! Font \\(\S+?)=\s*(?:"([^"]*)"|(\S+))', line)
        if m is None:
            return _errmsghelp["! Font"]
        cs = m.group(1)
        name = m.group(2) or m.group(3)
        name = name[1:name.find("]")] if name.startswith("[") else name.split(":")[0]
        if name == "Source Code Pro" or cs in ("idf@nt", "VisTracefont"):
            res = _("PTXprint could not load its own font {}. This is a problem with the PTXprint installation, "
                    "not with your settings. Reinstall PTXprint.").format(name)
            fontsdir = getattr(self, "ownfontsdir", None)
            if fontsdir is not None:
                fpath = os.path.join(fontsdir, "SourceCodePro-Regular.ttf")
                if os.path.exists(fpath):
                    res += "\n" + _("The font file {} is there but could not be used.").format(fpath)
                else:
                    res += "\n" + _("The font file {} is missing.").format(fpath)
            return res
        if re.match(r"(?:ten|seven|five)(?:rm|i|bf|sl|it|tt|sy|ex|mi)$", cs) or re.match(r"cm[a-z]+\d+$", name):
            return _("Something in the text is a plain TeX command (such as \\t, or $ for mathematics) that needs "
                     "the TeX font {}, which isn't available. Look for a stray backslash command or $ near the "
                     "reference below.").format(name)
        # Style fonts are called font<[id:X|][cat:C|][ms:M|]marker[side]-size[+stack][@extend]>
        ms = re.match(r"font<(?:[a-z]+:[^|<>]*\|)*(.+?)-[\d.]+(?:[+@][^<>]*)?>$", cs)
        if ms is None:
            return _("The font {} could not be found.").format(name) + "\n" + _errmsghelp["! Font"]
        mkr = ms.group(1)
        cat = re.search(r"cat:([^|]*)\|", cs)
        where = "\\" + mkr
        if cat is not None:
            where += " " + _("(category {})").format(cat.group(1))
        stylefont = self.printer.styleEditor.getval(mkr, 'fontname', None, includebase=True)
        if stylefont is None and re.search(r"[a-z0-9][A-Z]$", mkr):     # diglot side letter
            stylefont = self.printer.styleEditor.getval(mkr[:-1], 'fontname', None, includebase=True)
        if stylefont == name:
            return _("The font {} set in the style for {} could not be found. Install it, or choose another "
                     "font for that style.").format(name, where)
        return _("The font {} set on the Fonts+Scripts tab (here used by the style for {}) could not be found. "
                 "Install it, or choose another font.").format(name, where)

    def describeMissingChars(self, missing):
        """ Turns findMissingChars() output into a one-line status message, and detail lines saying
            which font lacks which characters, which styles use that font, and in which books.
            Returns (None, []) when nothing is missing. """
        if not len(missing):
            return (None, [])
        def family(n):
            return re.sub(r"(?i)(?:\s+(?:bold|italic|oblique|regular|normal))+$", "", n or "").strip().lower()
        styleFonts = {}
        se = getattr(self.printer, "styleEditor", None)
        if se is not None:
            for m in se.allStyles():
                f = se.getval(m, 'fontname', None, includebase=True)
                if f:
                    styleFonts.setdefault(family(f), []).append(m)
        bodyfont = self.printer.get("bl_fontR") if self.printer is not None else None
        bodyfamily = family(getattr(bodyfont, "name", None))

        # "Code2000" and "Code2000 Bold" are the same problem, so report them together
        merged = {}
        for font, chars in missing.items():
            fname, fchars = merged.setdefault(family(font), [font, {}])
            if len(font) < len(fname):
                merged[family(font)][0] = font
            for c, (n, bks) in chars.items():
                e = fchars.setdefault(c, [0, []])
                e[0] += n
                e[1].extend(b for b in bks if b not in e[1])
        missing = dict(merged.values())

        details = []
        summaries = []
        for font, chars in sorted(missing.items(), key=lambda x: -sum(v[0] for v in x[1].values())):
            users = []
            if family(font) == bodyfamily:
                users.append(_("Body Text"))
            mkrs = sorted(styleFonts.get(family(font), []))
            if len(mkrs):
                users.append(", ".join("\\" + m for m in mkrs[:6]) + (" ..." if len(mkrs) > 6 else ""))
            scripts = {}
            for c, (n, _bks) in chars.items():
                s = scriptOfChar(c)
                if s is not None:
                    scripts[s] = scripts.get(s, 0) + n
            scriptnames = sorted(scripts, key=lambda s: -scripts[s])
            books = []
            for n, bks in chars.values():
                books.extend(b for b in bks if b not in books)
            commonest = sorted(chars, key=lambda c: -chars[c][0])
            charlist = ", ".join("{} (U+{:04X})".format(c, ord(c)) for c in commonest[:12]) + \
                       (" ..." if len(commonest) > 12 else "")

            what = _("{} characters").format("/".join(scriptnames[:3])) if len(scriptnames) else _("characters")
            details.append(_("Warning: The font {} doesn't have these {}, so they are missing from the PDF: {}").format(font, what, charlist))
            if len(users):
                details.append("  " + _("Font used for: {}").format("; ".join(users)))
            if len(books):
                details.append("  " + _("Found in: {}").format(" ".join(books)))
            details.append("  " + _("Try 1. Choose a font that has these characters (on the Fonts+Script tab, or for the style in the Styles tab)."))
            if len(scriptnames):
                details.append("  " + _("Try 2. For a few words in another script, mark them with a character style (e.g. \\wg, \\wh, \\wa) and give that style a suitable font."))
            summaries.append((font, what, users))

        if len(summaries) == 1:
            font, what, users = summaries[0]
            msg = _("Some {} are missing from the PDF: the font {} doesn't have them").format(what, font)
            if len(users):
                msg += " (" + _("used for {}").format(users[0]) + ")"
        else:
            msg = _("Some characters are missing from the PDF: the fonts {} don't have them").format(", ".join(s[0] for s in summaries[:3]))
        msg += ". " + _("Hover for details.")
        return (msg, details)

    def parseLogLines(self):
        # it did NOT finish successfully, so help them troubleshoot what might have gone wrong:
        l = len(self.loglines)
        s = 40 if l > 40 else l
        e = 1
        for i in range(1, s):
            if self.loglines[-i].startswith("Here is how much of TeX's memory you used:"):
                e = i
            if self.loglines[-i].startswith("!"):
                s = i
        finalLogLines = []
        for l in self.loglines[-s:-e]:
            if len(l.strip()):
                finalLogLines.append(l.replace("   ", " "))
        foundmsg = False
        finalLogLines.append("-"*90+"\n")
        for l in reversed(finalLogLines):
            # if l[:1] == "!" and not foundmsg:
            if not foundmsg:
                for m in sorted(_errmsghelp.keys(),key=len, reverse=True):
                    if m in l or l.startswith(m):
                        finalLogLines.append(_errmsghelp[m]+"\n")
                        if m == "! Font":
                            finalLogLines[-1] = self.texFontFailure(l) + "\n"
                        foundmsg = True
                        break
        if not foundmsg:
            # Try summarizing Log file:
            smry, msgList, ufPages = summarizeTexLog('\n'.join(finalLogLines))
            if smry["E"] > 0:
                msgs = "\n".join(msgList)
                finalLogLines.append(msgs)
            else: # Catch all else kind of message.
                finalLogLines.append(_errmsghelp["Unknown"])
        books = re.findall(r"\d\d(...){}.+?\....".format(self.prjid), "".join(finalLogLines))
        if len(books):
            book = " in {}".format(books[-1])
        else:
            book = ""
        refs = re.findall(r"([1-9]\d{0,2}[.:][1-9]\d{0,2}[^0-9])", "".join(finalLogLines))
        if len(refs):
            finalLogLines.append("References to check{}: {}".format(book, " ".join(refs)))

        texmrkrs = [r"\fi", r"\if", r"\ifx", r"\box", r"\hbox", r"\vbox", r"\else", r"\book", r"\par",
                     r"\edef", r"\gdef", r"\dimen", r"\hsize", r"\relax"]
        allmrkrs = re.findall(r"(\\[a-z0-9]{0,5})[ *\r\n.]", "".join(finalLogLines[-8:]))
        mrkrs = [x for x in allmrkrs if x not in texmrkrs]
        if 0 < len(mrkrs) < 7:
            if len(set(mrkrs) & set([r"\ef", r"\ex", r"\cat", r"\esb"])):
                finalLogLines.append(_("There might be a marker issue in the Extended Study Notes"))

        files = re.findall(r'(?i)([^\\/\n."= ]*?\.(?=jpg|jpeg|tif|tiff|bmp|png|pdf)....?)', "".join(finalLogLines))
        if len(files):
            finalLogLines.append("File(s) to check: {}".format(", ".join(files)))
        return finalLogLines

    def _communicate(self):
        """ Waits for self.runner, but kills it if stopcheck says to stop or it runs longer than
            --timeout seconds """
        limit = getattr(self.args, 'timeout', None)
        start = time.time()
        while True:
            try:
                return self.runner.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                if (self.stopcheck is not None and self.stopcheck()) \
                        or (limit and time.time() - start > limit):
                    logger.warning(f"Stopping {self.runner.args[0] if self.runner.args else 'job'}")
                    self.runner.kill()
                    return self.runner.communicate()

    def procpdfFile(self, outfname, pdffile):
        opath = swapext(outfname, ext=".tex", withext=".prepress.pdf")
        if self.ispdfxa != "Screen":
            return opath
        elif self.info['finishing/pgsperspread'] is not None and int(self.info['finishing/pgsperspread']) > 1:
            return opath
        elif self.info['finishing/inclsettings']:
            return opath
        elif self.info['cover/makecoverpage'] != '%':
            return opath
        return pdffile

    def procpdf(self, outfname, pdffile, cover=False, **kw):
        for a in ('spotcolor', 'spottolerance', 'pgsperspread', 'sheetsize', 'sheetsinsigntr', 'foldcutmargin', 'foldfirst', 'inclsettings', 'scaletofit', 'paper/cropmarks', 'document/ifrtl'):
            if '/' in a:
                kw[a[a.find("/")+1:]] = self.info[a]
            else:
                kw[a] = self.info['finishing/'+a]
        kw['date'] = self.info["pdfdate_"]
        kw['stripinfo'] = bool(self.info["document/printarchive"])
        kw['pdf2'] = bool(self.info["document/printarchive"])     # (as the PDF version given to xdvipdfmx)

        def doSettingsZip(zio):
            z = zipfile.ZipFile(zio, "w", compression=zipfile.ZIP_DEFLATED)
            self.info.printer.createSettingsZip(z)
            report = checkoutput(["xetex", "--version"], path='xetex')
            z.writestr("_runinfo.txt", report)
            z.close()

        self.extrafiles = procpdf(outfname, pdffile, self.ispdfxa, self.printer.doError, doSettingsZip, cover=cover, **kw)
        if self.extrafiles is None:     # the finished PDF couldn't be made
            self.extrafiles = {}
            return False
        if cover:       # no separate cover isn't a failure
            self.coverfile = self.extrafiles.get('cover', None)
        if 'cover' not in self.extrafiles:
            # A cover left by an earlier print of these books isn't this print's cover, but the
            # preview shows any that it finds: so it showed titles that are no longer set
            oldcover = pdffile.replace(".pdf", "_cover.pdf")
            if os.path.exists(oldcover):
                try:
                    os.remove(oldcover)
                except OSError as e:
                    logger.debug(f"Can't remove the old cover {oldcover}: {e}")
        return True

    def createDiff(self, pdfname, basename, outname=None, **kw):
        from ptxprint.pdf.pdfdiff import createDiff
        outname = pdfname[:-4] + "_diff.pdf" if outname is None else outname
        othername = pdfname[:-4] + "_1.pdf" if basename is None else basename
        logger.debug(f"diffing {othername} exists({os.path.exists(othername)}) and {pdfname} exists({os.path.exists(pdfname)}) to {outname}")
        res = createDiff(pdfname, othername, outname, self.printer.doError, **kw)
        self.diffresult = res
        if self.noview or self.args.print:
            # for regression tests (ptxprint-manager): the diff PDF, 0 (no differences) or why there could be no comparison
            print(f"diffresult={res}")
        if res == 2 and (self.noview or self.args.print):
            # Nothing to compare with: tell the command line (exit code 5, see docs/documentation/exitcodes.md)
            # and the tests. In the GUI this is not a failed print, and treating it as one makes
            # finished() clear the preview.
            self.res = 5
        if not str(res).endswith('_diff.pdf'):
            outname = pdfname
        return outname

    def checkForMissingDecorations(self):
        deco = {"pageborder" :     "Page Border",
                "sectionheader" :  "Section Heading",
                "endofbook" :      "End of Book",
                "versedecorator" : "Verse Number"}
        warnings = []
        if self.info.asBool("fancy/enableornaments"):
            for k,v in deco.items():
                if self.info.asBool("fancy/"+k):
                    ftype = "fancy/{}type".format(k)
                    if ftype not in self.info.dict or self.info[ftype] == "file":
                        f = self.info.dict["fancy/{}pdf".format(k)] or ""
                        if not os.path.exists(f):
                            warnings += ["{} Decorator\n{}\n\n".format(v, f)]
        if self.info.asBool("paper/ifwatermark"):
            f = self.info["paper/watermarkpdf"]
            if not os.path.exists(f):
                warnings += ["Watermark\n{}\n\n".format(f)]
        if len(warnings):
            self.printer.doError(_("Warning: Could not locate decorative PDF(s):"),
                    secondary="\n".join(warnings))

    def gatherIllustrations(self, jobs, ptfolder, diglots=False):
        self.printer.incrementProgress(stage="gp")
        logger.debug(f"Gathering illustrations: {self.printer.picinfos}")
        picinfos = self.piclist or self.printer.picinfos
        pageRatios = self.usablePageRatios()
        tmpPicpath = os.path.join(self.printer.project.printPath(self.printer.cfgid), "tmpPics")
        if not os.path.exists(tmpPicpath):
            picinfos.clear_destinations()
            os.makedirs(tmpPicpath)
        folderList = ["tmpPics", "tmpPicLists"] 
        cropme = self.info['document/iffigcrop']
        def carefulCopy(p, src, tgt):
            ratio = pageRatios[0 if p['size'].startswith("span") else 1] if (p.get('pgpos', '') or 'N')[0] in 'tbhp' else None
            logger.debug(f"carefulcopy {src} -> {tgt} @ {ratio}")
            return self.carefulCopy(ratio, src, tgt, cropme)
        missingPics = []
        if self.info['document/ifinclfigs'] == 'false':
            # print("NoFigs")
            return []
        self.printer.setupPicinfos(picinfos, diglots)
        books = [r[0][0].first.book if r[1] else "MOD" for r in jobs] + ["FRT","COV"]
        modfile = self.printer.moduleFile
        if any(not r[1] for r in jobs) and modfile is not None and str(modfile).lower().endswith(".md") \
                and os.path.exists(modfile):     # a Markdown module's pictures are in its own book
            from ptxprint.markdown import documentBook
            with open(modfile, encoding="utf-8") as inf:
                books.append(documentBook(inf.read(1000)))
        for j in books:
            logger.debug(f"getsrc&dest for {j}")
            picinfos.getFigureSources(keys=j, mode=self.ispdfxa)
            picinfos.set_destinations(fn=carefulCopy, keys=j, cropme=cropme)
        logger.debug(f"{books=}, {[x.fields for x in picinfos.pics.values()]}")
        missingPics = [v['src'] for v in picinfos.get_pics() if v['anchor'][:3] in books and 'destfile' not in v and 'src' in v]
        res = [os.path.join("tmpPics", v['destfile']) for v in picinfos.get_pics() if 'destfile' in v]
        outfname = self.info.printer.baseTeXPDFnames([r[0][0].first.book if r[1] else r[0] for r in jobs])[0] + ".piclist"
        localPicInfos = picinfos.copy()
        logger.debug(f"{outfname=}, localPicInfos= {[x.fields for x in localPicInfos.pics.values()]}")
        for k, v in list(localPicInfos.items()):
            m = v.get('media', '')
            key = v.get('anchor', '')[:3]
            if m and 'p' not in m:
                del localPicInfos[k]
                continue
        piclines = localPicInfos.out(None, bks=books, skipkey="disabled", usedest=True, media='p', checks=self.printer.picChecksView)
        picdat = "\n".join(piclines)+"\n"
        changes = self.info.changes.get("piclist", [])
        if len(changes):
            picdat = runChanges(changes, "PIC", picdat)
        with open(os.path.join(self.tmpdir, outfname), "w", encoding="utf-8") as outf:
            outf.write(picdat)
        res.append(outfname)
        self.info["document/piclistfile"] = outfname

        if len(missingPics):
            missingPicList = ["{}".format(", ".join(list(set(missingPics))))]
            self.printer.set("l_missingPictureCount", _("({} Missing)").format(len(set(missingPics))))
            self.printer.set("l_missingPictureString", _("Missing Pictures: {}").format("\n".join(missingPicList)))
            logger.debug("Missing Pictures: {}".format("\n".join(missingPicList)))
        else:
            self.printer.set("l_missingPictureCount", _("(0 Missing)"))
            self.printer.set("l_missingPictureString", "")
        self.printer.incrementProgress(stage="lo")
        logger.debug("Illustrations gathered")
        return res

    def getBorder(self, box, start, end, fn):
        if start > end:
            it = range(box[start]-1, box[end]-1, -1)
        else:
            it = range(box[start], box[end])
        otheri = 0 if (start & 1) else 1
        others = box[otheri]
        othere = box[otheri+2]
        for t in it:
            score = sum(fn(t, i) for i in range(others, othere))
            # 8 = 256 * 5% (approx)
            if score > 8 * (othere - others):
                break
        return t

    def cropBorder(self, im):
        try:
            bwim = im.convert("L").load()
        except OSError:
            return im
        box = im.getbbox()
        if box is None:     # a blank image
            return im
        cbox = []
        cbox.append(self.getBorder(box, 0, 2, lambda x, y: bwim[x, y]))
        cbox.append(self.getBorder(box, 1, 3, lambda y, x: bwim[x, y]))     # top is 0
        cbox.append(self.getBorder(box, 2, 0, lambda x, y: bwim[x, y]))
        cbox.append(self.getBorder(box, 3, 1, lambda y, x: bwim[x, y]))
        cbox = tuple(cbox)
        if cbox != box:
            return im.crop(cbox)
        return im

    def convertToJPGandResize(self, ratio, infile, outfile, cropme):
        if self.ispdfxa in _pdfmodes['cmyk'] and not self.printer.get("c_figplaceholders"):
            fmt = "CMYK"
        else:
            fmt = "RGB"
        with open(infile,"rb") as inf:
            rawdata = inf.read()
        newinf = cStringIO(rawdata)
        im = Image.open(newinf)
        if cropme:
            im = self.cropBorder(im)
        p = im.load()
        iw = im.size[0]
        ih = im.size[1]
        if ratio is not None and iw/ih < ratio or im.mode == "RGBA":
            onlyRGBAimage = im.convert("RGBA") if im.mode != "RGBA" else im
            newWidth = int(ih * ratio) if ratio is not None and iw/ih < ratio else iw
            compimg = Image.new("RGBA", (newWidth, ih), color=(255, 255, 255, 255))
            compimg.alpha_composite(onlyRGBAimage, (int((newWidth-iw)/2),0))
            iw = compimg.size[0]
            ih = compimg.size[1]
            newimage = compimg.convert(fmt)
        elif im.mode != fmt:
            newimage = im.convert(fmt)
        else:
            newimage = im
        if fmt == "CMYK":
            newimage = self.cmytocmyk(newimage)
        newimage.save(outfile)
        return True

    def cmytocmyk(self, im):
        #for y in range(im.height):
        #    for x in range(im.width):
        #        im.putpixel((x, y), self._cmytocmyk(*im.getpixel((x, y))))
        #return im
        # as _cmytocmyk for each pixel: move the grey common to c, m, y into k, in int16 so nothing wraps
        import numpy as np        # only needed for CMYK, so builds without numpy can do the rest
        img = np.asarray(im).astype(np.int16)
        if img.shape[-1] == 3:
            img = np.concatenate((img, np.zeros(img.shape[:2] + (1,), dtype=np.int16)), axis=2)
        dk = img[:,:,:3].min(axis=2)
        k = img[:,:,3]
        over = dk + k > 255
        dk = np.where(over, 255 - k, dk)
        img[:,:,3] = np.where(over, 255, k + dk)
        for i in range(3):
            img[:,:,i] -= dk
        res = Image.fromarray(img.astype(np.uint8), 'CMYK')
        return res

    @staticmethod
    def _cmytocmyk(c, m, y, k):
        dk = min(c, m, y)
        if dk + k > 255:
            dk = 255 - k
            k = 255
        else:
            k += dk
        return (c - dk, m - dk, y - dk, k)

    def carefulCopy(self, ratio, srcpath, tgtfile, cropme):
        tmpPicPath = os.path.join(self.printer.project.printPath(self.printer.cfgid), "tmpPics")
        tgtpath = os.path.join(tmpPicPath, tgtfile)
        if os.path.splitext(srcpath)[1].lower().startswith(".pdf"):
            log.setLevel(logging.CRITICAL)
            try:
                trailer = PdfReader(srcpath)
                writer = PdfWriter(tgtpath)
                writer.trailer = trailer
                writer.write()
            except (PdfError, OSError, ValueError) as e:
                print(_("Error: Unable to read PDF image {}: {}").format(srcpath, e))
                return None         # a picture we can't use is missing
            return os.path.basename(tgtpath)
        try:
            im = Image.open(srcpath)
            iw = im.size[0]
            ih = im.size[1]
        except OSError:     # not an image we can read, so treat it as missing
            print(("Failed to get size of (image) file:"), srcpath)
            return None
        # If either the source image is a TIF (or) the proportions aren't right for page dimensions 
        # then we first need to convert to a JPG and/or pad with which space on either side
        if cropme or (ratio is not None and ih and iw/ih < ratio) \
                  or os.path.splitext(srcpath)[1].lower() in (".tif", ".tiff", ".png"):
            tgtpath = os.path.splitext(tgtpath)[0]+".jpg"
            try:
                self.convertToJPGandResize(ratio, srcpath, tgtpath, cropme)
            except (OSError, ValueError, SyntaxError) as e:     # e.g. a truncated image; treat it as missing
                print(_("Error: Unable to convert/resize image {}: {}").format(srcpath, e))
                if os.path.exists(tgtpath):
                    os.remove(tgtpath)
                return None
            return os.path.basename(tgtpath)
        try:
            copyfile(srcpath, tgtpath)
        except OSError:
            print(_("Error: Unable to copy {}\n       image to {} in tmpPics folder").format(srcpath, tgtpath))
            return None
        return os.path.basename(tgtpath)

    def usablePageRatios(self):
        pageHeight = convert2mm(self.info.dict["paper/height"])
        pageWidth = convert2mm(self.info.dict["paper/width"])
        # print("pageHeight =", pageHeight, "  pageWidth =", pageWidth)
        margin = convert2mm(self.info.dict["paper/margins"])
        # print("margin =", margin)
        sideMarginFactor = 1.0
        middleGutter = float(self.info.dict["document/colgutterfactor"])/3
        bindingGutter = float(self.info.dict["paper/gutter"]) if self.info.asBool("paper/ifaddgutter") else 0
        topMarginFactor = self.info.dict["paper/topmarginfactor"]
        bottomMarginFactor = self.info.dict["paper/bottommarginfactor"]
        lineSpacingFactor = float(self.info.dict["paragraph/linespacingfactor"])
        # print("lineSpacingFactor=", lineSpacingFactor)
        # ph = pageheight, pw = pagewidth
        # print("margin={} topMarginFactor={} bottomMarginFactor={}".format(margin, topMarginFactor, bottomMarginFactor))
        ph = pageHeight - (margin * float(topMarginFactor)) - (margin * float(bottomMarginFactor)) - 22
        pw1 = pageWidth - bindingGutter - (2*(margin*sideMarginFactor))                       # single-col layout
        if self.info.dict["paper/columns"] == "2":
            pw2 = int(pageWidth - middleGutter - bindingGutter - (2*(margin*sideMarginFactor)))/2 # double-col layout & span images
        else:
            pw2 = pw1
        # print("Usable ph: {}mm".format(ph), "     Usable 1-col pw1: {}mm   Usable 2-col pw2: {}mm".format(pw2, pw1))
        pageRatios = (pw1/ph, pw2/ph)
        # print("Page Ratios = ", pageRatios)
        return pageRatios

