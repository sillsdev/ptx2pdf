import re, regex, logging, os, time
import usfmtc
from usfmtc import _filetypes
from usfmtc.reference import Ref, RefList, RefRange
from usfmtc.usfmparser import Grammar, Tag
from usfmtc.usfmgenerate import Emitter
from ptxprint.utils import universalopen, runChanges, allbooks
from usfmtc.xmlutils import ParentElement, hastext, isempty
from usfmtc.usxmodel import iterusx, addesids, iterusxref
from ptxprint.changes import readChanges
from ptxprint.ptsettings import PTEnvironment
from ptxprint.unicode.ucd import get_ucd
from copy import deepcopy
from collections import Counter

logger = logging.getLogger(__name__)

# current categories: attrib, cell, char, crossreference, crossreferencechar,
#   footnote, footnotechar, header, ident, internal, chapter, introchar,
#   introduction, list, listchar, milestone, otherpara, sectionpara, title,
#   versepara

_occurstypes = {
    'footnotechar': 'fe f efe ef',
    'crossreferencechar': 'ex x',
    'char': 'p',
    'introchar': 'ip',
    'listchar': 'li',
    'versepara': 'c',
    'header': 'id',
}

_typetypes = {      # type -> (type, StyleType, TextType, startswith)
    'footnote': (None, 'note', 'NoteText', None),     # any note (\StyleType Note), wherever it occurs
    'introduction': ('header', 'paragraph', 'other', "i"),
    'list': ('versepara', 'paragraph', 'VerseText', "l"),
    'milestone': (None, 'milestone', None, None),
    'otherpara': ('versepara', 'paragraph', 'other', None),
    'sectionpara': ('versepara', 'paragraph', 'section', None),
    'title': ('header', 'paragraph', 'other', "m"),
    'standalone': (None, 'Standalone', None, None),
}
    
# .sty keys as spelt when read, by lowercase key, so that they are written back as found
stykeycase = {}
# Keys new since the last release whose TeX skips unknown keys. They are written as #?\Key,
# which older versions (and Paratext) read as a comment. Empty it once those versions are unsupported.
guardedstykeys = {"outlinelevel"}

def stykey(key, spelling=None):
    """ The text that starts a .sty line for key, as \\Key or #?\\Key. spelling, if given, wins
        over the spelling read, which wins over key as given. """
    k = key.lower()
    return ("#?\\" if k in guardedstykeys else "\\") + (spelling or stykeycase.get(k, key))

def simple_parse(source, categories=False, keyfield="Marker"):
    res = {}
    mkr = ""
    category = ""
    for l in source.readlines():
        m = re.match(r"(?:#\?)?\\(\S+)\s*(.*)\s*$", l)
        if m is not None:
            key = m.group(1)
            stykeycase.setdefault(key.lower(), key)
            v = m.group(2)
        else:
            continue
        val = v.strip()
        if categories and key.lower() == "category":
            category = val
            key = "Marker"
            val = "esb"
        elif key.lower() == "endcategory":
            category = ""
            continue
        if key.lower() == keyfield.lower():
            mkr = f"cat:{category}|{val}" if category else val
        res.setdefault(mkr,{})[key.lower()] = val
    return res

def merge_sty(base, other, forced=False, exclfields=None):
    for m, ov in other.items():
        if m not in base or forced:
            base[m] = ov.copy()
        else:
            for k, v in ov.items():
                if exclfields is not None and k in exclfields:
                    continue
                base[m][k] = v

def out_sty(base, outf, keyfield="Marker"):
    for m, rec in base.items():
        outf.write(f"\n\\{keyfield} {m}\n")
        for k, v in rec.items():
            if isinstance(v, (set, list, tuple)):
                v = " ".join(v)
            outf.write(f"{stykey(k)} {v}\n")

class PTXTag(Tag):
    def __new__(cls, s, **kw):
        if (m := re.match(r"^(\S+?)\^(\d+)$", s)):
            t = m.group(1)
            stretch = int(m.group(2))
        else:
            t = s
            stretch = None
        res = super().__new__(cls, t, **kw)
        if stretch is not None:
            res.attribs = {"stretch": "{:.2f}".format(stretch / 100.)}
        return res

class PTXEmitter(Emitter):
    def tag(self, e, sep=" ", prefix=""):
        s = e.get('style', '')
        if s is not None and len(s):
            if 'stretch' in e.attrib:
                s = "{}^{}".format(s, int(float(e.get("stretch")) * 100))
            if "colspan" in e.attrib:
                s = "{}-{}".format(s, e.get('colspan'))
            self("\\{0}{1}".format(prefix+s, sep))


class Sheets(dict):
    ''' Extracts mrkr info relevant for parsing from the stylesheet '''

    def __init__(self, init=None, base=None):
        if base is not None and base != "":
            self.update(deepcopy(base))
        self.files = []
        if init is None or not len(init):
            return
        for s in init:
            if os.path.exists(s):
                self.append(s)
        self.cleanup()      # make extra markers etc.

    def copy(self):
        res = self.__class__(base=self)
        return res

    def append(self, sf):
        if os.path.exists(sf):
            with open(sf, encoding="utf-8", errors="ignore") as s:
                self.appendfh(s)
            self.files.append(sf)

    def appendfh(self, inf):
        news = simple_parse(inf)
        for k, v in news.items():
            if k in self:
                self[k].update(v)
            else:
                self[k] = v

    def cleanup(self):
        for k, v in list(self.items()):
            mt = self.mrktype(k)
            if mt == "milestone" and 'endmarker' in v:
                newk = v['endmarker']
                if newk not in self:
                    newv = v.copy()
                    self[newk] = newv

    def mrktype(self, mrk):
        sheet = self.get(mrk, None)
        if sheet is None:
            return None
        return mrktype(sheet, mrk)

def mrktype(sheet, mrk):
    mtype = sheet.get('mrktype', None)
    if mtype is not None:
        return mtype
    occurs = sheet.get('occursunder', None) or set()
    if isinstance(occurs, str):         # "c p q1": markers, not characters
        occurs = occurs.split()
    occurs = set(occurs)
    stype = sheet.get('styletype', "").lower()
    ttype = sheet.get('texttype', "").lower()
    for k, v in _occurstypes.items():
        if k in ("footnotechar", "crossreferencechar"):
            m = all(x in occurs for x in v.split(" "))
        else:
            m = any(x in occurs for x in v.split(" "))
        if m:
            mtype = k
            break
    for k, v in _typetypes.items():
        matched = True
        for i, a in enumerate((mtype, stype, ttype)):
            if v[i] is not None and (v[i].lower() if i else v[i]) != a:      # (stype, ttype are lower case)
                matched = False
                break
        if v[3] is not None and not mrk.startswith(v[3]):
            matched = False
        if matched:
            mtype = k
            break
    if mtype is not None:
        sheet['mrktype'] = mtype
    return mtype

def typesFromMrk(mtype):
    ''' returns StyleType and TextType '''
    tinfo = _typetypes.get(mtype.lower(), None)
    if tinfo is not None:   # covers: footnote, introduction, list, milestone, otherpara, sectionpara, title
        return tinfo[1], tinfo[2]
    elif mtype in ('footnotechar', 'crossreferencechar'):
        return ('Character', 'NoteText')
    elif mtype in ('header', ):
        return ('Paragraph', 'Other')
    elif mtype in ('introchar',):
        return ('Character', 'Other')
    elif mtype in ('char', 'listchar', 'cell'):
        return ('Character', 'VerseText')
    elif mtype in ('versepara', ):
        return ('Paragraph', 'VerseText')
    elif mtype in ('crossreference', ):
        return ('Note', 'NoteText')
    return (None, None)

# TeX macros (not stylesheet markers) that may legitimately appear in USFM text
texcmds = """doublecolumns NoXrefNotes onebody singlecolumn threebody twobody polyglotcolumn
    zap zapres zautoBookEndDecoration zBookEndDecoration zBottomRag zccimg zcolophon zcopyright
    zEmptyPage zendheadings zendnoterule zendperiph zendtable zexp zfalsetext zglot zimagecopyrights
    zlicence zlicense zMarkVerseAgain zNeedEvenPage zNeedOddPage zNeedQuadPage zpdf zplaceallnotes
    zpostendnoterule zSEQ zt ztablecategory zthumbtab ztmoff ztmon ztocafter ztocbefore ztruetext
    ztvaloff ztvalon zv"""

# Language or polyglot column suffixed forms of the above, e.g. \zimagecopyrightsfr, \zcopyrightR
texcmdsuffixed = re.compile(r"^(?:zimagecopyrights[a-z]{2,3}|zcopyright[A-Z]|zlicen[cs]e[A-Z])$")

def texDefinedCmds(fpaths):
    r""" Names \def'd or \let in the given TeX files (e.g. ptxprint-mods.tex) that
        contain no @, so may be used as instructions in the USFM """
    res = set()
    for fpath in fpaths:
        try:
            with open(fpath, encoding="utf-8", errors="ignore") as inf:
                dat = inf.read()
        except OSError:
            continue
        for l in dat.splitlines():
            l = re.sub(r"(?<!\\)%.*$", "", l)
            res.update(re.findall(r"\\(?:[gex]?def|let)\s*\\([A-Za-z]+)(?![A-Za-z@])", l))
    return res

def createGrammar(sheets, extracmds=None):
    grammar = Grammar()
    for k in sheets:
        if k not in grammar.marker_categories:
            v = sheets.mrktype(k)
            if v == "barems":           # ptx2pdf.sty's bare milestones, e.g. \nopagenums
                v = "standalone"
            if v is not None:
                grammar.marker_categories[k] = v
        a = sheets[k].get("attributes", None)
        if a is not None and k not in grammar.attribmap:
            attrib = a.split()[0].replace("?", "")
            grammar.attribmap[k] = attrib
    for k in texcmds.split():
        grammar.marker_categories[k] = "standalone"
    for k in (extracmds or []):
        if k not in grammar.marker_categories:
            grammar.marker_categories[k] = "standalone"
    return grammar


class UsfmCollection:
    def __init__(self, bkmapper, basedir, sheets, changes=None, texfiles=None):
        self.bkmapper = bkmapper
        self.basedir = basedir
        self.sheets = sheets
        self.texfiles = texfiles or []
        self.books = {}
        self.times = {}
        self.tocs = []
        self.booknames = None
        self.setgrammar()
        self.reload(changes)

    def reload(self, cfile):
        if os.path.exists(cfile):
            allchanges = readChanges(cfile, None, grammar=self.grammar, prjdir=self.basedir)
            self.changes = allchanges.get('initial', None)
        else:
            self.changes = None
        if self.changes is not None:
            self.books = {}
            self.times = {}

    def setgrammar(self):
        self.grammar = createGrammar(self.sheets, extracmds=texDefinedCmds(self.texfiles))

    def get(self, bk):
        bkfile = self.bkmapper(bk)
        if bkfile is None:
            return None
        mtime = os.stat(bkfile).st_mtime
        if mtime > self.times.get(bk, 0):
            if self.changes is not None:
                with universalopen(bkfile) as inf:
                    bkdat = inf.read()
                bkdat = runChanges(self.changes, bk, bkdat)
                self.books[bk] = Usfm.readfile(bkdat, grammar=self.grammar, elfactory=ParentElement, informat="usfm")
            else:
                self.books[bk] = Usfm.readfile(bkfile, self.grammar, elfactory=ParentElement, informat="usfm")
            self.times[bk] = time.time()
        return self.books[bk]

    def getusx(self, bk):
        """ The book as a usfmtc USX document, or None if there is no such book.
            This is what usfmtc's module flattener reads scripture with. """
        res = self.get(bk)
        return res.xml if res is not None else None

    def clear(self, bk):
        self.times.pop(bk, None)

    def makeBookNames(self):
        if self.booknames is not None:
            return
        self.booknames = PTEnvironment()
        bknamesp = os.path.join(self.basedir, "BookNames.xml")
        if os.path.exists(bknamesp):
           self.booknames.readBookNames(bknamesp)
        else:
            tocre = re.compile(r"^\\toc(\d)\s+(.*)\s*$")
            for bk in allbooks:     # (booknames has none yet) those the project has
                tocs = [""] * 3
                bkfile = self.bkmapper(bk)
                if bkfile is None or not len(bkfile) or not os.path.exists(bkfile):
                    continue
                nochap = True
                with universalopen(bkfile) as inf:     # in the project's encoding, as get()
                    while nochap:
                        l = inf.readline()
                        if not l:       # a book with no \c
                            break
                        m = tocre.match(l)
                        if m:
                            r = int(m.group(1))
                            if r <= len(tocs):
                                tocs[r-1] = m.group(2)
                        elif '\\c ' in l:
                            nochap = False
                for i in range(len(tocs)-2,-1, -1):
                    if tocs[i] == "":
                        tocs[i] = tocs[i+1]
                self.booknames.addBookName(bk, *tocs)

    def get_markers(self, bks):
        ''' returns a list of all markers used in the corpus '''
        res = set()
        for bk in bks:
            usfm = self.get(bk)
            if usfm is not None:
                mkrs = usfm.getmarkers()
                res.update(mkrs)
            else:
                logger.warning(f"{bk} usfm not found to extract markers")
        return res

    def resolve_bridge(self, r):
        usfm = self.get(r.book)
        if usfm is None:
            return r
        usfm.addorncv()
        return usfm.bridges.get(r, r)

class RefPos:
    def __init__(self, pos, ref):
        if pos is not None:
            self.l = pos.l
            self.c = pos.c
            self.kw = pos.kw
        else:
            self.l = 0
            self.c = 0
            self.kw = {}
        self.ref = ref

_recat = re.compile(r"[_^].*?")

def category(s):
    s = _recat.sub("", s)
    return Grammar.marker_categories.get(s, "")

def istype(s, t):
    if isinstance(t, str):
        t = [t]
    return category(s) in t

def textiter(root, invertblocks=False, **kw):
    ''' Iterates the element hiearchy returning all non empty text. Optionally
        it ignores any elements whose style is in the blocked categories passed. '''
    for this, isin in iterusx(root, unblocks=invertblocks, filt=[hastext], **kw):
        yield this.text if isin else this.tail

def modifytext(root, fn, invertblocks=False, **kw):
    for this, isin in iterusx(root, unblocks=invertblocks, filt=[hastext], **kw):
        if isin:
            this.text = fn(this.text, this)
        else:
            this.tail = fn(this.tail, this)
    
def _addorncv_hierarchy(e, curr):
    e.pos = RefPos(e.pos, curr)
    for c in e:
        _addorncv_hierarchy(c, curr)

def allparas(root):
    for e in root:
        if e.tag in ("para", "book", "chapter"):
            yield e
        if e.tag in ("sidebar", ):
            yield from allparas(e)


class Usfm:

    def __init__(self, xml, parser=None, grammar=None, book=None):
        self.xml = xml
        self.parser = parser
        self.grammar = grammar
        self.cvaddorned = False
        self.book = book
        self.chapters = []          # the starting paragraph index for each chapter and the final paragraph index at the end

    @classmethod
    def readfile(cls, fname, grammar=None, sheet=None, elfactory=None, informat=None, **kw):       # can also take the data straight
        if grammar is None:
            grammar = createGrammar(sheet if sheet is not None else [])
        if informat is None and os.path.exists(fname):
            (_, ext) = os.path.splitext(fname)
            if ext not in _filetypes:
                informat = "usfm"
        if informat == "usfm":
            kw.setdefault("parseas", "3.2")     # e.g. \rem is plain text, \u00e9 is a character; output stays as declared
        usxdoc = usfmtc.readFile(fname, keepparser=True, grammar=grammar, elfactory=elfactory, informat=informat, tagger=PTXTag, **kw)
        if usxdoc is None:
            return None
        book = None
        bkel = usxdoc.getroot().find(".//book")
        if bkel is not None:
            book = bkel.get("code", None)
        return cls(usxdoc, usxdoc.parser, grammar=grammar, book=book)

    def getroot(self):
        return self.xml.getroot()

    def asUsfm(self, grammar=None, file=None, **kw):
        if grammar is None:
            grammar = self.grammar
        return self.xml.outUsfm(file=file, grammar=grammar, emitter=PTXEmitter, notilde=True, **kw)

    def outUsx(self, fname):
        return self.xml.outUsx(fname)

    def addorncv(self, curr=None, factory=ParentElement):
        if self.cvaddorned:
            return

        def get_ref(bk, currc, currv):
            try:
                curr = Ref(f"{bk} {currc}:{currv}")
            except (SyntaxError, ValueError):
                currv = re.sub(r"[^0-9-]", "", currv)
                if not len(currv):
                    currv = "0"
                try:
                    curr = Ref(f"{bk} {currc}:{currv}")
                except (SyntaxError, ValueError):       # e.g. a backwards bridge (3-2) or an odd chapter
                    try:
                        curr = Ref(f"{bk} {currc}:{re.sub(r'-.*$', '', currv) or '0'}")
                    except (SyntaxError, ValueError):
                        curr = Ref(f"{bk} 0:0")
            return curr

        root = self.getroot()
        self.bridges = {}
        if not len(root):
            logger.warning(f"root is empty!")
            return
        bk = root[0].get('code') or "UNK"
        self.factory = factory
        self.chapters = [0]
        self.kpars = {}
        sections = []
        i = -1
        currpi = None
        for x, isin in iterusx(root):
            if not isin:
                continue
            if x.tag == 'para':
                currp = x
            p = x
            if x.parent == root:
                i += 1
            if p.tag == "chapter":
                try:
                    currc = int(p.get("number", 0))
                except ValueError:
                    currc = re.sub(r"\D", "", p.get("number", "0"))
                    currc = int(currc) if len(currc) else 0
                if currc >= len(self.chapters):
                    self.chapters.extend([self.chapters[-1]] * (currc - len(self.chapters) + 1))
                self.chapters[currc] = i
                curr = Ref(book=bk, chapter=currc, verse=0)
            elif p.tag == "para":
                if istype(p.get("style", ""), ('sectionpara', 'title')):
                    sections.append(p)
                else:
                    if isempty(p.text) and len(p) and p[0].tag == "verse":
                        currv = p[0].get("number", curr.last.verse if curr is not None else None)
                        currc = curr.first.chapter if curr is not None else 0
                        curr = get_ref(bk, currc, currv)
                        if curr.first != curr.last and curr.last.verse is not None and curr.last.verse < 200 and curr.first not in self.bridges:
                            for r in curr:
                                self.bridges[r] = curr
                        # add to bridges if a RefRange
                    _addorncv_hierarchy(p, curr)
                    for s in sections:
                        _addorncv_hierarchy(s, curr)
                    sections = []
            elif p.tag == "verse":
                if curr is not None:
                    currv = p.get("number", curr.last.verse)
                    currc = curr.first.chapter if curr is not None else 0
                    curr = get_ref(bk, currc, currv)
                    if curr.first != curr.last and curr.last.verse is not None and curr.last.verse < 200 and curr.first not in self.bridges:
                        for r in curr:
                            self.bridges[r] = curr
                # add to bridges if a RefRange
            elif p.tag == "char":
                s = p.get("style")
                if s == "k":
                    v = p.get("key", p.text.strip().replace(" ", ""))    # there is more to this
                    self.kpars[v] = currp
            if curr is not None:
                p.pos = RefPos(p.pos, curr)
        self.chapters.append(i)
        for s in sections:
            _addorncv_hierarchy(s, curr)
        self.cvaddorned = True

    def readnames(self):
        root = self.getroot()
        res = [""] * 3
        for i in range(3):
            e = root.find('.//para[@style="toc{}"]'.format(i+1))
            if e is not None:
                res[i] = e.text.strip()
        self.tocs = res

    nonvernacular = ('otherpara', 'header', 'attribute')
    def getwords(self, init=None, constrain=None, lowercase=False):
        root = self.getroot()
        wre = regex.compile(r"([\p{L}\p{M}\p{Cf}]+)")
        if init is None:
            init = {}
        a = init
        for s in textiter(root, blocks=self.nonvernacular):
            for w in wre.split(str(s))[1::2]:
                if lowercase:
                    w = w.lower()
                if constrain is None or w in constrain:
                    a[w] = a.get(w, 0) + 1
        return a

    def hyphenate(self, hyph, nbhyphens):
        hyphenchar = "\u2011" if nbhyphens else hyph.get_hyphen_char()
        def dohyphenate(txt, parent):
            return hyph.hyphenate(txt, hyphenchar)
        modifytext(self.getroot(), dohyphenate, blocks=self.nonvernacular)

    tagmapping = {"chapter": "c", "verse": "v", "ref": "ref"}

    def getmarkers(self, root=None, acc=None):
        if root is None:
            root = self.getroot()
        if acc is None:
            acc = set()
        if root.tag in ("char", "para", "note", "ms", "figure", "link", "book", "row", "sidebar", "cell"):
            acc.add(root.get("style", ""))
        elif root.tag in self.tagmapping:
            acc.add(self.tagmapping[root.tag])
        for c in root:
            self.getmarkers(c, acc)
        return acc

    def visitall(self, fn, root, state=None):
        state = fn(root, state)
        for c in root:
            state = self.visitall(fn, c, state=state)
        return state

    def getsubbook(self, refrange, removes={}, addintro=True, **kw):
        if isinstance(refrange, (Ref, RefRange)):
            refrange = [refrange]
        subdoc = self.xml.getrefs(*refrange, addintro=addintro, **kw)
        return Usfm(subdoc, parser=self.parser, grammar=self.grammar)

    def versesToEnd(self):
        root = self.getroot()
        addesids(root)
        for el in root.findall('.//verse'):
            if 'eid' in el.attrib:
                ref = RefList(el.get('eid'))[0]
                newel = el.parent.makeelement('char', attrib={'style': 'vp'})
                newel.text = str(ref.verse) + (ref.subverse or "")
                if ref.first != ref.last:
                    newel.text += "-"+str(ref.last.verse) + (ref.last.subverse or "")
                pindex = el.parent.index(el)
                if pindex == 0 and el.parent.text:
                    t = el.parent.text
                    el.parent.text = el.parent.text.strip()
                    w = t[len(el.parent.text):]
                elif pindex == 0 or el.parent[pindex-1].tail is None:
                    w = None
                else:
                    pel = el.parent[pindex-1]
                    t = pel.tail
                    pel.tail = pel.tail.rstrip()
                    w = t[len(pel.tail):]
                newel.tail = w
                el.parent.insert(el.parent.index(el)+1, newel)

    def iterel(self, e, atend=None):
        yield e
        for c in e:
            yield from self.iterel(c, atend=atend)
        if atend is not None:
            atend(e)

    def iterVerse(self, chap, verse):
        if chap >= len(self.chapters):
            return
        start = list(self.getroot())[self.chapters[chap]]
        it = self.iterel(start)
        for e in it:
            if e.tag == "chapter" and int(e.get('number')) != chap:
                return
            elif verse == "0" or (e.tag == "verse" and e.get('number') == verse):
                yield e
                break
        else:
            return
        for e in it:
            if e.tag in ("chapter", "verse"):
                break
            yield e

    def normalise(self):
        ''' Normalise USFM in place '''
        from usfmtc.usxmodel import canonicalise
        canonicalise(self.getroot())

    def transform_text(self, *regs, parts=[]):
        """ Given tuples of (lambda, match, replace) tests the lambda against the
            parent of a text node and if matches (or is None) does match and replace. """
        def fn(s, parent=None):
            if s is None or not len(s):
                return s
            for r in regs:
                if r[0] is not None and parent is not None and not r[0](parent):
                    continue
                s = r[1].sub(r[2], s)
            return s
        if not len(parts):
            parts = [self.getroot()]
        for p in parts:
            modifytext(p, fn)

    def stripIntro(self, noIntro=True, noOutline=True):
        if noIntro and noOutline:
            def filter(e):
                return self.grammar.marker_categories.get(e.get('style', ''), "") == "introduction"
        elif noOutline:
            def filter(e):
                return e.get("style", "").startswith("io")
        elif noIntro:
            def filter(e):
                return not e.get("style", "").startswith("io") and self.grammar.marker_categories.get(e.get('style', ''), "") == "introduction"
        else:
            return
        root = self.getroot()
        inels = list(root)
        count = 0
        for i, c in enumerate(allparas(inels)):
            if c.tag == "chapter" or self.grammar.marker_categories.get(c.get('style', ''), "") == "versepara":
                break
            if filter(c):
                count += 1
                root.remove(c)
        logger.debug(f"stripIntro removed {count} paragraphs")

    def stripEmptyChVs(self, ellipsis=False):
        def hastext(c):
            if c.tail is not None: # and c.tail.strip() != "":
                return True
            if c.text is not None: # and c.text.strip() != "":
                return True
            return False
        def removeslice(e, s, f):
            els = list(e)
            f = min(f, len(els))
            for i in range(s, f):
                try:
                    e.remove(els[i])
                except IndexError:
                    raise IndexError(f"slice bug {i=}, {s=}, {f=}, {len(els)=}")
            return (s - f) if f > s else 0
        def addellipsis(r, s):
            e = r.__class__("para", attrib = {"style": "p"}, parent = r)
            e.text = "..."
            r.insert(s + 1, e)
        root = self.getroot()
        inels = list(root)
        # scan for first chapter
        for i, e in enumerate(inels):
            if e.tag == "chapter":
                break
        else:
            return
        startc = i
        i += 1
        for e in allparas(inels[i:]):
            # process paragraphs and perhaps remove them if empty
            if e.tag == "para":
                isempty = False
                offset = 0
                for j, c in enumerate(list(e)):
                    if c.tag == "verse":
                        if not hastext(c):
                            if not isempty:
                                startv = j + offset
                                startve = c
                            isempty = True
                    elif hastext(c): 
                        if isempty and j + offset > startv + 1:
                            if startve is not None:
                                startve.tail = "..." if ellipsis else ""
                            offset += removeslice(e, startv + 1, j + offset - 1)
                        isempty = False
                if isempty:
                    if startv == 0:
                        root.remove(e)
                    else:
                        removeslice(e, startv + 1, len(e))
                        if startve is not None:
                            startve.tail = "..." if ellipsis else ""
                            startve = None
                            startv = 0
            elif e.tag != "chapter":
                if hastext(e):
                    isempty = False
        # deal with empty chapter ranges
        inels = list(root)      # updated root due to removes above
        offset = 0
        for j, e in enumerate(inels[i:], i):
            if e.tag != "chapter":
                if j > 0 and i >= 0:
                    end = j + offset - 1
                    offset += removeslice(root, i, end)
                    if ellipsis and i < end:
                        addellipsis(root, i - 1)
                        offset += 1
                    i = -1
            elif i < 0:
                i = j + offset
        if j > 0 and i >= 0:
            removeslice(root, i, j + offset + 1)
            if ellipsis and i < j + offset - 1:
                addellipsis(root, i - 1)
        return

    # marker categories (usfmtc Grammar.marker_categories) whose text is not main vernacular text
    _hiddencats = {"attribute", "crossreference", "crossreferencechar", "footnote",
                   "footnotechar", "header", "internal", "milestone"}

    def visibleText(self, root=None, hidden=None):
        """ Yields the strings of main text a reader would see. Elements whose
            marker category is in hidden (default _hiddencats) are skipped,
            e.g. notes, figures, remarks and headers. Tails of skipped elements
            are kept. """
        if root is None:
            root = self.getroot()
        if hidden is None:
            hidden = self._hiddencats
        grammar = self.grammar if self.grammar is not None else Grammar()
        cats = grammar.marker_categories
        def category(e):
            s = e.get("style", None)
            if s is None:
                return ""
            return cats.get(grammar.parsetag(s), "")
        def walk(e):
            if category(e) not in hidden:
                if e.text:
                    yield e.text
                for c in e:
                    yield from walk(c)
                    if c.tail:
                        yield c.tail
        for c in root:
            yield from walk(c)
            if c.tail:
                yield c.tail

    _cluster = regex.compile(r"\X")
    _wordchars = regex.compile(r"\w+")
    _wordtrim = regex.compile(r"^[\p{P}\p{S}]+|[\p{P}\p{S}]+$")

    def collectClusters(self, counter=None, words=None):
        """ Counts the grapheme clusters in the visible text (see visibleText).
            Whitespace is skipped. If words is a set, the casefolded words are
            added to it. """
        if counter is None:
            counter = Counter()
        for t in self.visibleText():
            for g in self._cluster.findall(t):
                if not g.isspace():
                    counter[g] += 1
            if words is not None:
                words.update(w.casefold() for w in self._wordchars.findall(t))
        return counter

    # word separators: whitespace, ZWSP and the / used as a visible word break in some SE Asian texts
    _wordsep = re.compile(r"[\s​/]+")

    def collectWords(self, counter=None):
        """ Counts the words in the visible text (see visibleText), splitting
            on whitespace, ZWSP and / and stripping surrounding punctuation. """
        if counter is None:
            counter = Counter()
        for t in self.visibleText():
            for w in self._wordsep.split(t):
                w = self._wordtrim.sub("", w)
                if w:
                    counter[w] += 1
        return counter

    def collectTokens(self, counter=None):
        """ Counts the runs of visible text between word separators, and each separator
            that isn't a space. A text repeats its words, so tokenStats can then work
            out the clusters and words once for each different token. """
        if counter is None:
            counter = Counter()
        for t in self.visibleText():
            for tok in self._wordsep.split(t):
                if tok:
                    counter[tok] += 1
            for sep in self._wordsep.findall(t):
                for c in sep:
                    if not c.isspace():
                        counter[c] += 1
        return counter

    def findScript(self):
        stats = {}
        root = self.getroot()
        for i, e in enumerate(root):
            if e.tag == "chapter":
                break
        for x, isin in iterusx(root, parindex=i+1):
            s = x.get('style', "")
            if x.tag == "para" and self.grammar.marker_categories.get(s, "") != "versepara":
                continue
            t = x.text if isin else x.tail
            if isempty(t):
                continue
            for c in t:
                cs = get_ucd(ord(c), 'sc')
                if cs not in ("Zyyy", "Zinh"):
                    stats[cs] = stats.get(cs, 0) + 1
                    if stats[cs] > 100:
                        return cs
        if not len(stats):
            return None
        cs, val = max(stats.items(), key=lambda x:x[1])
        return cs

    def addStrongs(self, strongs, showall, script=None):
        self.addorncv()
        currstate = [None, set()]
        root = self.getroot()
        enters = "cell char versepara".split()
        found = {}
        for x, isin in iterusx(root, blocks=enters, unblocks=True, filt=[hastext]):
            if x.tag == "ms" and x.get('style', '') == "xts":
                continue
            t = x.text if isin else x.tail
            if isempty(t):
                continue
            r = x.pos.ref if hasattr(x.pos, 'ref') else None
            if r is not None and r != currstate[0]:
                currstate = [r, set(strongs.getstrongs(r))]
                found = {}
            for st in sorted(currstate[1]):     # a set of strings iterates in a different order every run
                regs = strongs.regexes[st] if st in strongs.regexes else strongs.addregexes(st, script=script)
                if not len(regs):
                    currstate[1].remove(st)
                    continue
                matched = False
                try:
                    regre = regex.compile(regs, regex.I | regex.F)
                except regex._regex_core.error as e:
                    raise SyntaxError(f"Faulty regex in {regs}: {e}")
                b = regre.split(t)
                if len(b) > 1:
                    if isin:
                        x.text = b[0] + "\u200B"
                        i = 0
                    else:
                        x.tail = b[0] + "\u200B"
                        i = list(x.parent).index(x) + 1
                    lastw = x
                    for a in range(1, len(b), 2):
                        if showall or st not in found.get(b[a], []):
                            e = self.factory("ms", parent=x, attrib={"style": "xts", "strongs": st.lstrip("GH"), "align": "r"})
                            e.tail = "\u200A" + b[a]
                            found.setdefault(b[a], []).append(st)
                            if a < len(b) - 1:
                                e.tail += b[a+1]
                            if isin:
                                x.insert(i, e)
                            else:
                                x.parent.insert(i, e)
                            i += 1
                            lastw = e
                        elif isin and i == 0:
                            x.text += b[a] + (b[a+1] if a < len(b) - 1 else "")
                        else:
                            lastw.tail += b[a] + (b[a+1] if a < len(b) - 1 else "")
                    matched = True
                t = x.text if isin else x.tail
                logger.log(6, f"{r}{'*' if matched else ''} {regs=} {st=}")

    def getcvpara(self, c, v):
        if all(x in "0123456789" for x in c):
            c = int(c)
            if c >= len(self.chapters) - 1:
                logger.error(f"Failed to find chapter {c} of {len(self.chapters)}")
                return None
            pstart = self.chapters[c]
            pend = self.chapters[c+1]
            for i, p in enumerate(list(self.getroot()[pstart:pend]), pstart):
                for c in p:
                    if c.tag == "verse" and c.get("number") == v:
                        return p
        elif c == "k" and v in self.kpars:
            return self.kpars[v]
        return None

    def removeGlosses(self, glosses):
        killme = False
        root = self.getroot()
        for e in list(root):
            if e.tag == "para":
                for ke in e:
                    if ke.tag == "char" and ke.get("style", "") == "k":
                        kval = ke.get("key", re.sub("[ ]", "", ke.text))
                        killme = kval.lower() not in glosses
                if killme:
                    root.remove(e)
            elif e.tag == "chapter":
                killme = False

    def apply_adjlist(self, bk, adjlist):
        if adjlist is None:
            return
        self.addorncv()
        for a in adjlist.liststore:
            # book, c:v, para:int, stretch, mkr, expand:int, comment%
            if a[0] != bk or a[5] == 100:
                continue
            c, v = a[1].replace(":", ".").split(".")
            p = self.getcvpara(c, v)
            if p is None:
                continue
            for i in range(a[2] - 1):
                p = p.getnext()
                if p.get("style" "") == "b":
                    p = p.getnext()
            s = p.get("style", "")
            if "^" not in s and p.tag == "para":    # Just in case it isn't a para
                p.set("style", f"{s}^{a[5]}")

    def reversify(self, srcvrs, tgtvrs, vpvrse, vpchap):
        if tgtvrs is not None or srcvrs is not None:
            self.xml.reversify(srcvrs, tgtvrs, keep=vpvrse, chnums=vpchap)

    def unknownMarkers(self, bk=None):
        """ Markers the parser marked as unknown (not in a stylesheet, texcmds or
            ptxprint-mods.tex), with how each is used: "char" (\\zfoo text\\zfoo*), "ms"
            (\\zfoo|attribs\\*) or "bare" (\\zfoo on its own); a fuller use wins.
            Returns {marker: (kind, [refs])} """
        res = {}
        for eloc, isin, cref in iterusxref(self.getroot(), book=bk):
            if not isin or not getattr(eloc, "unknown", False):
                continue
            style = eloc.get("style", "")
            if texcmdsuffixed.match(style):
                continue
            kind = "char" if eloc.tag == "char" else ("bare" if eloc.get("x-bare", "false") == "true" else "ms")
            oldkind, refs = res.get(style, ("bare", []))
            r = getattr(cref, "first", cref)
            refs.append(f"{r.book} {r.chapter}:{r.verse}" if r is not None else "?")
            res[style] = (kind if oldkind == "bare" else oldkind, refs)
        return res

    def runchecks(self):
        root = self.getroot()
        errors = []
        hascontent = False
        for eloc, isin, cref in iterusxref(root):
            if isin:
                if eloc.tag == "note":
                    if not eloc.get('caller', ''):
                        errors.append((cref, "Missing note caller"))
                if eloc.tag not in ("book", "para") and not isempty(eloc.text):
                    hascontent = True
                if not hascontent and eloc.tag == "para" and self.grammar.marker_categories.get(eloc.get("style"), "").lower() in ("versepara", "introduction", "section") and not isempty(eloc.text):
                    hascontent = True
            elif not hascontent and not isempty(eloc.tail):
                hascontent = True
        if not hascontent:
            errors.append((Ref(), "Empty file"))
        return errors


def tokenStats(tokens, clusters=None, wordcounts=None, words=None):
    """ Adds what collectClusters and collectWords would count for the text that
        gave these token counts (from collectTokens): the grapheme clusters, the
        words without surrounding punctuation and, if words is a set, the casefolded
        words. Returns (clusters, wordcounts). """
    if clusters is None:
        clusters = Counter()
    if wordcounts is None:
        wordcounts = Counter()
    for tok, n in tokens.items():
        for g in Usfm._cluster.findall(tok):
            if not g.isspace():
                clusters[g] += n
        if Usfm._wordsep.fullmatch(tok):
            continue            # a separator: a cluster but not a word
        w = Usfm._wordtrim.sub("", tok)
        if w:
            wordcounts[w] += n
        if words is not None:
            words.update(x.casefold() for x in Usfm._wordchars.findall(tok))
    return clusters, wordcounts
