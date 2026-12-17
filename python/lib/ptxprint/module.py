import re, traceback, os
from ptxprint.usxutils import Usfm
from ptxprint.utils import runChanges
from ptxprint.ptsettings import PTEnvironment
from usfmtc.reference import RefList, RefRange
from usfmtc.usxmodel import iterusx
from usfmtc.module import Module as Flattener, protect
from usfmtc.projects import Project, Projects
import logging

logger = logging.getLogger(__name__)

def read_module(inf, sheets):
    lines = inf.readlines()
    if not re.match(r"\uFEFF?\\id\s", lines[0]):
        lines.insert(0, "\\id MOD Module\n")
    return Usfm(lines, sheets)

#    e: ([mkrs], modelmap entry, invert_test, element tag)
#    If modelmap entry is not empty test the marker, using invert_test
exclusionmap = {
#    'v': (None, "document/ifshowversenums", False, 'verse'),    # opposite use of %
    'x': (('x',), "notes/includexrefs", True, 'note'),
    'f': (('f',), "notes/includefootnotes", True, 'note'), 
    's': (('s', 's1', 's2', 'r'), "document/sectionheads", True, 'para'),
#    'c': (None, 'document/ifshowchapternums', True, 'chapter'),
    'p': (None, None, False, 'figure'),
}

_abbrevmodes = {
    "Abbreviation": "a",
    "ShortName": "s",
    "LongName": "l",
}

def getreflist(r, **kw):
    try:
        return RefList(r, **kw)
    except SyntaxError as e:
        s = "".join(traceback.format_stack())
        logger.warning(s)
    return RefList([])

# Module files come in two languages, and a file does not say which: ptxprint's own
# (\\ref, \\inc, \\rep ...) and usfmtc's (\\mlet, \\mref ...). These markers belong
# to only one of them. \\ref is left out, since it is also a USFM character marker.
newmodulemkrs = {"mlet", "miset", "mdef", "mfor", "mif", "melse", "mref", "mrefconfig", "minclude"}
oldmodulemkrs = {"refnp", "inc", "rep", "mod", "vrs"}

class PrintProject(Project):
    """ The project being printed, as usfmtc's module flattener sees it. Its scripture
        is the books as ptxprint reads them, with changes.txt applied, and references
        are written the way the print writes them. """

    def __init__(self, printer, usfms):
        super().__init__(printer.project.prjid, printer.project.path, printer.project.guid)
        self.printer = printer
        self.usfms = usfms

    @property
    def books(self):
        return self.usfms

    @property
    def lang(self):
        ptsettings = self.printer._getPtSettings()
        return ptsettings.langid if ptsettings is not None else super().lang

    @property
    def refenv(self):
        res = self.printer.getRefEnv()
        # ptxprint numbers book name levels from the long name, usfmtc from the abbreviation
        return res.usfmtcLevels() if isinstance(res, PTEnvironment) else res


class ModuleFlattener(Flattener):
    """ usfmtc's module flattener, set up for the print. Scripture comes from the
        project being printed, or from the projects ptxprint knows for references
        to other products. Unless a module says otherwise with \\mrefconfig, what
        \\mref includes follows the print's settings for notes and section heads. """

    def __init__(self, doc, module):
        printer = module.model.printer if module.model is not None else None
        project = PrintProject(printer, module.usfms) if printer is not None else None
        treedirs = getattr(getattr(printer, "prjTree", None), "treedirs", None) or []
        super().__init__(doc, project=project, projects=Projects(*treedirs), path=module.fname)
        notes = set()
        if not module.testexclude(exclusionmap['f']):
            notes.update(("f", "fe", "ef"))
        if not module.testexclude(exclusionmap['x']):
            notes.update(("x", "ex"))
        self.refconfigs["default"].update(notes=notes, headings=not module.testexclude(exclusionmap['s']))


class Module:

    #localise_re = re.compile(r"\$([asl]?)\(\s*(\S+\s+\d+(?::[^)\s]+)?\s*(?:-\s*\d+(?::[^)*\s]+)*)*)\)")
    localise_re = re.compile(r"\$([asl]?)\((.*?)\)")
    localcodes = {'a': 2, 's': 1, 'l': 0}

    def __init__(self, fname, usfms, model, usfm=None, text=None, changes=[]):
        self.fname = fname
        self.usfms = usfms
        self.model = model
        if self.model is not None:
            ptsettings = self.model.printer._getPtSettings()
            if ptsettings is None:
                self.refmode = "a"
            else:
                self.refmode = _abbrevmodes.get(ptsettings.get("BookSourceForMarkerR", "Abbreviation"), "a")
        else:
            self.refmode = None
        self.usfms.makeBookNames()
        self.errors = []
        grammar = self.usfms.grammar.copy()
        for k in ('inc', 'vrs', 'ref', 'refnp', 'rep', 'mod'):
            grammar.marker_categories[k] = "otherpara"
        if usfm is not None:
            self.doc = usfm
            self.isnew = self._isnew()
            return
        if text is None and self.fname is not None:
            with open(self.fname, encoding="utf-8") as inf:
                text = inf.read()
        if len(changes):
            text = runChanges(changes, None, text, self.model._changeError)
        # protect keeps backslashes in the quoted arguments of usfmtc's $ calls as text
        self.doc = Usfm.readfile(text, grammar=grammar, informat="usfm", preprocess=protect)
        self.isnew = self._isnew()
        if self.isnew:      # read again so that \\ref is the USFM character marker
            self.doc = Usfm.readfile(text, grammar=self.usfms.grammar, informat="usfm", preprocess=protect)

    def _isnew(self):
        """ Whether the module is in usfmtc's module language rather than ptxprint's.
            The first marker that belongs to only one of them decides. A module
            with neither is taken to be ptxprint's. """
        for e, isin in iterusx(self.doc.getroot()):
            if not isin:
                continue
            s = e.get("style", "")
            if e.tag == "ms" and re.sub(r"-[se]$", "", s) in newmodulemkrs:
                return True
            if e.tag == "para" and s in oldmodulemkrs:
                return False
        return False

    def outUsfm(self, fname, **kw):
        self.doc.asUsfm(file=fname, **kw)

    def getBookRefs(self):
        """ The books of the project that the module includes scripture from """
        books = set()
        for e, isin in iterusx(self.doc.getroot()):
            if not isin:
                continue
            s = e.get("style", None)
            if self.isnew:
                ref = e.get("ref", "") if e.tag == "ms" and s == "mref" else ""
                if ref and "$" not in ref:     # a computed reference is only known when flattening
                    books.update(r.first.book for r in getreflist(ref, booknames=self.usfms.booknames)
                                    if not r.first.product)
            elif s in ("ref", "refnp"):       # \ref is not a <ref> it has been reassigned to <para>
                if e.text:
                    for r in getreflist(e.text, booknames=self.usfms.booknames):
                        books.add(r.first.book)
        return books

    def localref(self, m):
        loctype = m.group(1) or self.refmode
        text = m.group(2).strip()
        if (m := re.match(r"^[a-z]+[.:](.+)$", text)) is not None:
            ptsettings = self.model.printer._getPtSettings()
            return ptsettings.get_ldml(loctype, text) if ptsettings is not None else m.group(1).strip()
        else:
            rl = getreflist(text, booknames=self.usfms.booknames)
            tocindex = self.localcodes.get(loctype.lower(), 0)
            return rl.str(env=self.model.printer.getRefEnv(), level=tocindex)

    def testexclude(self, einfo):
        return einfo[1] is not None and (self.model is None or (self.model[einfo[1]] in (None, "")) ^ (not einfo[2]))

    def errorMessages(self):
        """ The problems found in reading and flattening the module, one message each """
        res = [f"{msg} in {ref} at line {pos.l} char {pos.c}" for msg, pos, ref in (self.doc.xml.errors or [])]
        res += [f"{msg} at line {line}" if line is not None else msg for msg, line in self.errors]
        return res

    def anchorfigure(self, eloc, piclist, count):
        """ Turns a figure into a \\zfiga anchor for its entry in the piclist, adding
            the entry if it is new. Returns count, increased if a numbered anchor
            had to be made up. """
        src = eloc.get("src", eloc.get("file", None))
        anchor = None

        # If we have a piclist and a src, try to find an existing anchor
        if piclist is not None and src is not None:
            anchor = piclist.getAnchor(src, "MOD")

            # Not in the list yet: create a new entry
            if anchor is None:
                anchor = piclist.emptyAnchor("MOD")
                p = piclist.add_from_fig("MOD", anchor, eloc)
                p["src"] = src
                p.set_position(
                    2 if self.model.printer.get("c_doublecolumn") else 1
                )

        # No piclist or no src: fall back to a simple running anchor
        if anchor is None:
            anchor = f"MOD{count:03d}"
            count += 1

        eloc.tag = "ms"
        eloc.attrib = {"style": "zfiga", "id": anchor[4:]}
        eloc.text = None
        return count

    def flatten(self, piclist=None):
        """ Expands a module in usfmtc's module language into plain USFM """
        parseerrors = list(self.doc.xml.errors or [])
        flattener = ModuleFlattener(self.doc.xml, self)
        res = flattener.flatten()
        res.errors = parseerrors
        self.errors = flattener.errors
        self.doc = Usfm(res, parser=self.doc.parser, grammar=self.doc.grammar)
        count = 0
        for e in list(res.getroot().iter("figure")):
            count = self.anchorfigure(e, piclist, count)

    def parse(self, piclist=None):
        logger.log(5, self.doc.xml.outUsx(None))
        if self.isnew:
            return self.flatten(piclist)
        # self.doc.xml.book = "MOD"
        count = 0
        self.removes = set((e for e in exclusionmap.values() if self.testexclude(e)))
        skipme = 0
        for eloc, isin in iterusx(self.doc.getroot()):
            if skipme > 0:
                skipme -= 1
                continue
            if not isin:
                if eloc.tail is not None:
                    eloc.tail = self.localise_re.sub(self.localref, eloc.tail)
                continue
            if eloc.text is not None:
                eloc.text = self.localise_re.sub(self.localref, eloc.text)
            if eloc.tag == "para":
                s = eloc.get("style", None)
            elif eloc.tag == "ref":
                s = "ref"
            elif eloc.tag == "figure":
                count = self.anchorfigure(eloc, piclist, count)
            else:
                continue
            if s == "ref" or s == "refnp":
                res = []
                reps = []
                nc = eloc.getnext_sibling()
                if nc is not None and nc.get("style", "") == "rep":
                    m = re.match(r"^\s*(.*?)\s*=>\s*(.*?)\s*$", nc.text, re.M)
                    if m:
                        reps.append((None,
                                re.compile(r"\b"+m.group(1).replace("...","[^\n\r]+")+"(\\b|(?=\\s)|$)"),
                                m.group(2)))
                    eloc.parent.remove(nc)
                    skipme += 1
                try:
                    refs = RefList(eloc.text.strip(), booknames=self.usfms.booknames)
                except SyntaxError as e:
                    raise SyntaxError(f"{e} at {s} at line {eloc.pos.l} char {eloc.pos.c}")
                currp = None
                for r in refs:
                    p = self.get_passage(r, removes=self.removes, strippara = s=="refnp", context=eloc)
                    if not len(p):
                        continue
                    (curri, currp) = eloc._getindex()
                    for pe in reversed(p):
                        pe.parent = currp
                        currp.insert(curri, pe)
                    skipme += 1
                    if len(reps):
                        self.doc.transform_text(*reps, parts=p)
                if currp is not None:
                    currp.remove(eloc)
            elif s == 'inc':
                values = [v for v in eloc.text.split() if v.strip()]
                for c in values:
                    einfo = exclusionmap.get(c, (tuple(), None, False, ""))
                    if c == "-":
                        self.removes = set(exclusionmap.values())
                    elif not self.testexclude(einfo):
                        self.removes.discard(einfo)
                logger.debug(f"{self.removes=}")
            elif s == 'mod':
                dirname = os.path.dirname(self.fname)
                infpath = os.path.join(dirname, eloc.text.strip())
                mod = Module(infpath, self.usfms, self.model)
                mod.parse()
                curri, currp = eloc._getindex()
                for p in mod.doc.getroot():
                    p.parent = currp
                    currp.insert(curri, p)
                    curri += 1

    def get_passage(self, ref, removes={}, strippara=False, context=None):
        if ref.first.book is None:
            return []
        try:
            book = self.usfms.get(ref.first.book.upper())
        except SyntaxError:
            book = None
        if book is None:
            raise ValueError(f"Missing book {ref.first.book.upper()} at line {context.pos.l + 1 if context is not None else ''}"
                             f" char {context.pos.c if context is not None else ''}")
        res = book.xml.getrefs(ref, titles=False, headers=not any(x[0] is not None and 's' in x[0] for x in removes),
                                    chapters= not any('chapter' in x[3] for x in removes))
        if len(res.getroot()):        # this should be a filter test
            firstp = res.getroot()[0]
            firstp.attrib.pop('vid', None)
        for e, isin in res.iterusx():
            if not isin:
                continue
            for r in removes:
                if e.tag == r[3] and (r[0] is None or e.get('style', '') in r[0]):
                    if e.tail:
                        i = e.parent.index(e)
                        if i == 0:
                            e.parent.text = (e.parent.text or "") + e.tail
                        else:
                            e.parent[i-1].tail = (e.parent[i-1].tail or "") + e.tail
                    e.parent.remove(e)
                    break
        logger.debug(f"Getting {ref} resulting\n{res.outUsx(None)}")
        return res.getroot()
