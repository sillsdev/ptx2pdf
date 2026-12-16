#!/usr/bin/python3

import re
from ptxprint.utils import bookcodes, _allbkmap, refSort, _hebOrder
from ptxprint.unicode.ducet import get_sortkey, SHIFTTRIM, tailored
import logging

logger = logging.getLogger(__name__)

bkranges = {'ot':   ([b for b, i in _allbkmap.items() if 1  < i < 41], True),
            'nt':   ([b for b, i in _allbkmap.items() if 60 < i < 88], True),
            'dc':   ([b for b, i in _allbkmap.items() if 40 < i < 61], True),
            'pre':  ([b for b, i in _allbkmap.items() if 0 <= i < 2], False),
            'post': ([b for b, i in _allbkmap.items() if 87 < i], False),
            'heb':  (_hebOrder, True),
            'bible': ([b for b, i in _allbkmap.items() if 1 < i < 88], True)}

def sortToC(toc, bksorted):
    if bksorted:
        bksrt = lambda b: refSort(b[0])
    else:
        bksrt = lambda b: int(b[-1])
    # bknums = {k:i for i,k in enumerate(booklist)}
    return sorted(toc, key=bksrt)

def generateTex(alltocs):
    res = []
    for k, v in alltocs.items():
        res.append(r"\defTOC{{{}}}{{".format(k))
        for e in v:
            res.append(r"\doTOCline"+"".join("{"+s+"}" for s in e))
        res.append("}")
    return "\n".join(res)

_lotblockre = re.compile(r"\\defTOC\{([^}]*)\}\{(.*)$")
_lotlinere = re.compile(r"\\doTOCline\s*\{(.*)\}\{(.*)\}\{(.*)\}\{(.*)\}\{(.*)\}")
_listsofre = re.compile(r"\\ListsOf\{([^}]*)\}\{([^}]*)\}")
_lotsorts = ("ref", "alpha")
_bkcodes = {v: k for k, v in _allbkmap.items()}

class ListsOfThings:
    """ The lists of things (\\defTOC{TYPE} blocks other than main) of a .lot or .toc file.
        Each list is kept in page order, as TeX wrote it, and \\ListsOf{TYPE}{lists} (from
        \\znewlist) asks for lists sorted from it, each TYPE and its sort: TYPEref, by the
        scripture reference each title starts with, or TYPEalpha, by title. """

    def __init__(self, infname=None, lines=None):
        self.lists = {}         # type -> (header text, [entries]); each entry is the 5 fields
        self.sorted = {}        # type -> [names of the lists to sort from it]
        if lines is None:
            with open(infname, encoding="utf-8") as inf:
                lines = inf.readlines()
        curr = None
        for l in lines:
            if curr is None:
                m = _listsofre.match(l)
                if m:
                    self.sorted[m.group(1)] = m.group(2).split()
                    continue
                m = _lotblockre.match(l)
                if m and m.group(1) != "main":
                    curr = []
                    self.lists[m.group(1)] = (m.group(2).rstrip(), curr)
            elif l.startswith("}"):
                curr = None
            else:
                m = _lotlinere.match(l)
                if m:
                    curr.append(list(m.groups()))
        # what an earlier pass added, should TeX not have rewritten the file since
        for v in self.sorted.values():
            for k in v:
                self.lists.pop(k, None)

    def __len__(self):
        return len(self.lists)

    def variants(self, ptsettings=None, ducet=None):
        """ Each list, with its variants, as type -> (header, entries). An entry is its 5
            fields, or a line of TeX: TYPEref has \\s with the book's (short) name before
            each book's entries, which a sections(lot) changes.txt pass can change.
            ptsettings (the project's ParatextSettings) gives the book names. """
        refkey = makeRefKey(ptsettings)
        def alphakey(txt):
            # numbers in order of value; (0, n) and (1, key) so that the two never meet
            return [(0, int(c)) if c.isdigit() else (1, get_sortkey(c, variable=SHIFTTRIM, ducet=ducet))
                        for c in re.split(r'(\d+)', txt) if c]
        def byref(order):
            refs = []
            lastbk = None
            for i, e in sorted(order, key=lambda x: refkey(x[1][1]) + (x[0],)):
                bk = _bkcodes.get(refkey(e[1])[0], None)
                if bk is not None and bk != lastbk:
                    refs.append("\\s " + (ptsettings.getLocalBook(bk, 1) if ptsettings is not None else bk))
                lastbk = bk
                if bk is not None:      # the heading gives the book: the row needs only ch:v
                    e = list(e)
                    e[1] = refkey.rest(e[1])
                refs.append(e)
            return refs
        def byalpha(order):
            return [e for i, e in sorted(order, key=lambda x: (alphakey(x[1][1]), x[0]))]
        sorts = {"ref": byref, "alpha": byalpha}
        res = {}
        for k, (hdr, entries) in self.lists.items():
            entries = fillEmpties([e[:] for e in entries])
            res[k] = (hdr, entries)
            order = list(enumerate(entries))
            for n in self.sorted.get(k, []):
                s = n[len(k):] if n.startswith(k) else None
                if s not in sorts:
                    logger.warning(f"List {n} from {k}: not {k} followed by one of {', '.join(sorts)}")
                    continue
                res[n] = (hdr, sorts[s](order))
        return res

    def generateTex(self, ptsettings=None, ducet=None):
        res = []
        for k, (hdr, entries) in self.variants(ptsettings, ducet).items():
            if k in self.sorted:
                res.append(r"\ListsOf{{{}}}{{{}}}".format(k, " ".join(self.sorted[k])))
            res.append(r"\defTOC{{{}}}{{{}".format(k, hdr))
            for e in entries:
                if isinstance(e, str):
                    res.append(e)
                else:
                    res.append(r"\doTOCline"+"".join("{"+s+"}" for s in e))
            res.append("}")
        return "\n".join(res)

def makeRefKey(ptsettings=None):
    """ A function giving the sort key of a title that starts with a scripture reference:
        (canonical book order, chapter, verse), or one that sorts last when it doesn't.
        The book may be its code or any of its names in ptsettings (long, short or
        abbreviation), or the start of one (Psalm for Psalms). The project's reference
        parser is not used, as its names end at their first space (1 Samuel). """
    names = {}
    for bk in _allbkmap.keys():
        names[bk.lower()] = bk
        if ptsettings is not None:
            for level in range(3):
                s = ptsettings.getLocalBook(bk, level)
                if s:
                    names.setdefault(re.sub(r"\s+", " ", s.strip().lower()), bk)
    def findbook(s):
        s = re.sub(r"\s+", " ", s.strip().lower())
        if s in names:
            return names[s]
        # else the shortest name it starts: Psalm is Psalms, not Psalm 151 or Psalms of Solomon
        found = sorted((len(k), v) for k, v in names.items() if k.startswith(s))
        return found[0][1] if found else None
    refre = re.compile(r"^\s*(.+?)\s+(\d+)(?:\s*[:.]\s*(\d+))?")
    def refkey(txt):
        m = refre.match(txt)
        if m:
            bk = findbook(m.group(1))
            if bk is not None:
                return (_allbkmap.get(bk, 999), int(m.group(2)), int(m.group(3) or 0))
        return (1000, 0, 0)
    def rest(txt):
        """ The title without its book name: Psalm 23:1-3 is 23:1-3, with a zero width
            space (a possible break) after each , and ; to let a long one wrap in its column """
        m = refre.match(txt)
        if not m or findbook(m.group(1)) is None:
            return txt
        return re.sub(r"([,;])", "\\1\u200B", txt[m.start(2):])
    refkey.rest = rest
    return refkey

class TOC:
    def __init__(self, infname):
        mode = 0
        self.tocentries = []
        self.sides = set()
        with open(infname, encoding="utf-8") as inf:
            for l in inf.readlines():
                logger.debug("TOCline: {}".format(l.strip()))
                if mode == 0 and re.match(r"\\defTOC\{main\}", l):
                    mode = 1
                elif mode == 1:
                    m = re.match(r"\\doTOCline\{(.*)\}\{(.*)\}\{(.*)\}\{(.*)\}\{(.*)\}", l)
                    if m:
                        self.tocentries.append(list(m.groups()))
                        if m.group(1)[3:] != "":
                            self.sides.add(m.group(1)[3:])
                    elif l.startswith("}"):
                        mode = 0
                        break

    def createtocvariants(self, booklist, ducet=None):
        res = {}
        for s in list(self.sides) + [""]:
            tocentries = [t for t in self.tocentries if s == "" or t[0][3:] == s]
            res['main' + s] = sortToC(self.fillEmpties(tocentries[:]), False)  # sort in page order
            for k, r in bkranges.items():
                ttoc = []
                for e in tocentries:
                    try:
                        if e[0][:3] in r[0]:
                            ttoc.append(e[:])
                    except ValueError:
                        pass
                        
                res[k+s] = sortToC(self.fillEmpties(ttoc), r[1])
            for i in range(3):
                if i == 2:
                    ducet = tailored("&[first primary ignorable] << 0 << 1 << 2 << 3 << 4 << 5 << 6 << 7 << 8 << 9", ducet)
                def makekey(txt):
                    return int(txt) if txt.isdigit() else get_sortkey(txt, variable=SHIFTTRIM, ducet=ducet)
                def naturalkey(txt):
                    return [makekey(c) for c in reversed(re.split(r'(\d+)', txt))]
                for a in (("sort", tocentries), ("bib", res["bible"+s])):
                    ttoc = []
                    k = a[0]+chr(97+i)+s
                    res[k] = ttoc
                    for e in sorted(self.fillEmpties(a[1][:]), key=lambda x:naturalkey(x[i+1])):
                        ttoc.append(e)
        return res

    def fillEmpties(self, ttoc):
        return fillEmpties(ttoc)

def fillEmpties(ttoc):
    """ Puts a small negative kern in the empty cells of a column some entries use """
    if len(ttoc):
        tcols = [False] * len(ttoc[0])
        for t in ttoc:
            for i, e in enumerate(t):
                if len(e):
                    tcols[i] = True
        for t in ttoc:
            for i, e in enumerate(t):
                if not len(e) and tcols[i]:
                    t[i] = "\\kern-3pt"
    return ttoc
