import os, re, ctypes, math, heapq
import logging
from bisect import bisect
from dataclasses import dataclass, InitVar, field
from ptxprint.utils import refSort, _
from ptxprint.xdv.spacing_oddities import Line, Rivers
from typing import Tuple, Optional
from usfmtc.reference import Ref

logger = logging.getLogger(__name__)

def readpts(s):
    s = re.sub(r"(?:\s*(?:plus|minus)\s+[-\d.]+\s*(?:pt|in|sp|em))+$", "", s)
    if s.endswith("pt"):
        return float(s[:-2])
    elif s.endswith("in"):
        return float(s[:-2]) * 72
    elif s.endswith("sp"):
        return float(s[:-2]) / 65536.
    else:
        try:
            return float(s) / 65536.
        except ValueError:
            return 0

refre = re.compile(r"^(\S{3})?\D?(\d+)[.:](\d+)(.*)$")      # C.V or C:V
def makeref(s):
    m = refre.match(s)
    if m is not None:
        return Ref(book=m.group(1), chapter=int(m.group(2)), verse=int(m.group(3)), subverse=m.group(4))
    return None

@dataclass
class ParRect:
    pagenum:    int
    col:        int
    xstart:     float
    ystart:     float       # top of paragraph, 0 is bottom of page. Usually > yend
    xend:       float = 0.
    yend:       float = 0.  # bottom of paragraph
    dests:      InitVar[None] = None
    lastdest:   InitVar[None] = None
    firstdest:  InitVar[None] = None
    xdvlines:   InitVar[None] = None
    tspace:     float = 0.
    nspace:     int = 0
    lines:      int = 0         # number of lines
    black:      float = 0.      # total width of ink
    white:      float = 0.      # total width of spaces
    parwhite:   float = 0.      # total width of right rag space
    nspaces:    int = 0         # number of spaces
    
    def __str__(self):
        return f"{self.pagenum}+{self.col} ({self.xstart},{self.ystart}-{self.xend},{self.yend})"

    def __repr__(self):
        return self.__str__()

    def __contains__(self, p):
        # positions from the xdv and from the parlocs file reach points by different sums, so a
        # paragraph's last line on a page, whose baseline is the bottom, can come out a hair below it
        if self.ystart >= p[1] >= self.yend - 0.001:
            return self.xstart <= p[0] <= self.xend
        return False

    def get_dest(self, x, y, baseline):
        if self.dests is None or baseline is None:
            return None
        ydiff = None
        xdiff = None
        curra = None
        debug = logger.isEnabledFor(5)
        for a in self.dests:
            if debug:
                logger.log(5, f"Testing ({x}, {y}) against {a}")
            if a[1][1] > y and (ydiff is None or a[1][1] - y < ydiff):
                ydiff = a[1][1] - y
                curra = a
            if ydiff is not None and ydiff < baseline and a[1][1] > y and a[1][0] <= x and (xdiff is None or x - a[1][0] < xdiff):
                xdiff = x - a[1][0]
                curra = a
        res = None if curra is None else curra[0]
        logger.log(5, f"Found {curra}")
        return res


@dataclass
class ParDest:
    name:       str
    pagenum:    int
    x:          float
    y:          float

    def __gt__(self, other):
        return self.y < other.y or self.y == other.y and self.x > other.x

    def __lt__(self, other):
        return self.y > other.y or self.y == other.y and self.x < other.x


@dataclass
class ParInfo:
    ref:        str
    partype:    str
    mrk:        str
    baseline:   float
    glot:       Optional[str]
    rects:      InitVar[None] = None
    lines:      int = 0
    lastwidth:  float = 0.
    badness:    int = 0
    slice:      int = 0         # polyglot slice (sync group) id, 0 if not polyglot

    def __str__(self):
        return f"{self.ref}[{getattr(self, 'parnum', '')}] {self.lines} @ {self.baseline} {self.rects}"

    def __repr__(self):
        return self.__str__()

    def pid(self):
        return f"{self.ref}[{getattr(self, 'parnum', '')}]"

    def ident(self):
        """ How tests name the paragraph: its reference, with its number if it isn't the first
            paragraph of the verse (e.g. RUT1.3, RUT1.3[2]) """
        parnum = getattr(self, 'parnum', 0) or 0
        return self.ref + (f"[{parnum}]" if parnum > 1 else "")

    def sortKey(self):
        return (self.rects[-1].pagenum if self.rects is not None and len(self.rects) else 10000,
                refSort(self.ref), getattr(self, 'parnum', 0))

    def book(self):
        """ The book code and any diglot letter: JOL1.2 -> JOL, JOLR1.2 -> JOLR, and for the
            introduction JOL0.1 and JOLk.word: -> JOL (a keyword has no digit to stop at) """
        if (m := re.match(r"^(\d\D\D|\D{3})([A-Z]?)(?=\s*(?:\d|k\.))", self.ref)):
            return m.group(1) + m.group(2)
        return re.sub(r"^(.*?\D)\s*\d.*$", r"\1", self.ref)

    def avgspace(self):
        """ How loose the paragraph is set: the mean width of its interword spaces in ems, the
            measure the page filler compares with its spacing tolerance. None if it has no
            spaces or they have not been measured (see Paragraphs.measure_spaces). """
        n = sum(r.nspaces for r in self.rects or [])
        return sum(r.white for r in self.rects) / n if n else None


@dataclass
class FigInfo:
    ref:        str
    pagenum:    int
    src:        str
    size:       (int, int)
    limit:      bool
    wide:       bool
    rects:      InitVar[None] = None
    anchor_pid: Optional[str] = None
    slice:      int = 0         # polyglot slice (sync group) id, 0 if not polyglot or outside a slice

    def __str__(self):
        return f"Pic({self.ref})[{self.src}]({self.size[0]}x{self.size[1]}) {self.rects}"

    def pid(self):
        """ For logging alongside ParInfo.pid() """
        return f"Pic({self.ref})[{self.src}]"

    def ident(self):
        """ How tests name the picture: fig and its anchor (e.g. fig RUT1.5) """
        return "fig " + re.sub(r"-preverse$", "", self.ref)

    def __repr__(self):
        return self.__str__()

    def sortKey(self):
        return (self.rects[-1].pagenum, refSort(self.ref), 0)       # must sort with ParInfo


@dataclass
class ColInfo:
    height: float
    depth:  float
    width:  float
    topx:   float
    topy:   float
    slice:  int = 0         # polyglot slice (sync group) id, 0 if unknown
    baseline: float = 0.    # polyglot column baselineskip
    align:  str = ""        # polyglot: where the alignment space goes, t(op) or b(ottom)


@dataclass
class BadSpace:
    pnum:   int
    line:   Line
    pos:    Tuple[float, float]
    width:  float
    widthem:    float

    def __lt__(self, other):
        return self.width < other.width


class ParlocLinesIterator:
    def __init__(self, fname):
        self.fname = fname
        self.collection = []
        self.replay = False

    def __iter__(self):
        if self.fname is not None and os.path.exists(self.fname):
            with open(self.fname, encoding="utf-8") as inf:
                self.lines = inf.readlines()
        else:
            self.lines = []
        return self

    def __next__(self):
        if self.replay:
            if len(self.collection):
                return self.collection.pop(0)
            else:
                self.replay = False
        if not len(self.lines):
            raise StopIteration
        return self.lines.pop(0)

    def collectuntil(self, limit, lines):
        self.collection = lines
        while len(self.lines):
            l = self.lines.pop(0)
            self.collection.append(l)
            if l.startswith(limit):
                break

    def startreplay(self):
        if len(self.collection):
            self.replay = True
            logger.log(7, "Starting replay of {len(self.collection)} lines")


@dataclass
class Rect:
    pnum: int
    xmin: float
    ymin: float
    xmax: float
    ymax: float


class PopplerDest(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("page_num", ctypes.c_int),
        ("left", ctypes.c_double),
        ("bottom", ctypes.c_double),
        ("right", ctypes.c_double),
        ("top", ctypes.c_double),
        ("zoom", ctypes.c_double),
        ("named_dest", ctypes.c_char_p),
        ("change_left", ctypes.c_uint, 1),
        ("change_top", ctypes.c_uint, 1),
        ("change_zoom", ctypes.c_uint, 1),
    ]


class Paragraphs(list):
    parlinere = re.compile(r"^\\@([a-zA-Z@]+)\s*\{(.*?)\}\s*$")
    chapre = re.compile(r"^\S{3}.*?(\d+)[.:].*$")

    def readParlocs(self, fname, rtl=False, gui=False, parent=None):
        self.pindex = []        # first paragraph on a page
        self.pnums = {}         # from pagenumber to first page index
        self.pnumorder = []     # from pageindex to pagenumber
        self.pheights = []
        self.dests = {}
        self.chapters = [0]
        self.rect_cache = (None, None)
        self._pagerects = None  # page index: [(paragraph index, paragraph, rect)], built when first needed
        self.colcount = {}
        self.polycols = []      # (pnum, glot, ColInfo) for each polyglot column start (page slice)
        self.lostdata = []      # (ref, glot, where, pnum) for each place TeX lost text
        self.xdvname = None if fname is None else fname.replace(".parlocs", ".xdv")
        if fname is None:
            return
        currp = None
        currpic = None
        currr = None
        endpar = True
        inpage = False
        pnum = 0
        lastyend = 0
        polycol = "L"
        currps = {polycol: None}
        colcount = {polycol: -1}
        colinfos = {}
        ignored = []
        nested = {}
        innote = False
        pwidth = 0.
        keepgoing = True
        self._parloc_dlg = None
        self_append = self.append       # fast access to method
        par_ref_map = {}                # (polycol, ref) -> ParInfo (saves searching)
        endcounts = {}                  # (polycol, ref) -> parnum of the last paragraph ending there
        if gui:
            from gi.repository import Gtk       # here, so that printing without the GUI does not need GTK
            from ptxprint.gtkutils import background_msg, pump_gtk
            def dlgresponse(rid):
                nonlocal keepgoing
                keepgoing = rid != Gtk.ResponseType.CANCEL
            self._parloc_dlg = background_msg(_("Reading paragraph info. Press Cancel to stop"), dlgresponse, parent=parent)
            dlg = self._parloc_dlg
        lines = ParlocLinesIterator(fname)
        for l in lines:
            if not l.startswith(r"\@"):
                continue
            b_open = l.find("{")
            b_close = l.rfind("}")
            if b_open == -1 or b_close == -1:
                continue
            c = l[2:b_open].strip()
            p = l[b_open+1:b_close].split("}{")

            logger.log(5, l[:-1])
            if gui:
                pump_gtk()
                if not keepgoing:
                    return False
            if c == "pgstart":          # pageno, available height, pagewidth, pageheight
                pnum += 1
                npnum = int(p[0])
                if npnum not in self.pnums:
                    self.pnums[npnum] = pnum
                self.pnumorder.append(npnum)
                if len(p) > 3:
                    pwidth = readpts(p[2])
                    pheight = readpts(p[3])
                else:
                    pwidth = 0.
                    pheight = 0.
                self.pindex.append(len(self))
                self.pheights.append(pheight)
                inpage = True
                ignored = []
                #cinfo = [readpts(x) for x in p[1:4]]
                #if len(cinfo) > 2:
                #    colinfos[polycol] = [cinfo.height, 0, cinfo.depth, 0, cinfo.width]
                lastyend = 0
                for k, v in colcount.items():
                    if v > self.colcount.get(k, 0):
                        self.colcount[k] = v
                    colcount[k] = -1
            elif c == "parpageend":     # bottomx, bottomy, type=bottomins, notes, verybottomins, pageend
                pginfo = [readpts(x) for x in p[:2]] + [p[2]]
                inpage = False
            elif c == "colstart":       # col height, col depth, col width, topx, topy
                cinfo = ColInfo(*[readpts(x) for x in p])
                logger.log(5, f"Test replay: {lines.replay} {pwidth=} width={cinfo.width} left={cinfo.topx}")
                if rtl and not lines.replay and ((pwidth == 0. and cinfo.topx > cinfo.width) or (cinfo.topx + cinfo.width) * 2 < pwidth):
                    # right column. So swap it
                    logger.debug(f"Start column swap at {cinfo}")
                    lines.collectuntil("\\@colstop", [l])
                    continue
                colinfos[polycol] = cinfo
                colcount[polycol] = colcount.get(polycol, -1) + 1
                if currps.get(polycol, None) is not None:       # are we restarting an existing paragraph
                    if currr is not None and currr.yend == 0 and currps[polycol].rects:
                        currps[polycol].rects.pop()             # remove empty rectangle from previous page
                    currr = ParRect(pnum, colcount[polycol], cinfo.topx, cinfo.topy)
                    currps[polycol].rects.append(currr)
                lastyend = 0
            elif c == "colstop" or c == "Poly@colstop":     # bottomx, bottomy [, polycode]
                if currr is not None:
                    cinfo = colinfos.get(polycol, None)
                    currr.xend = cinfo.topx + cinfo.width if cinfo is not None else readpts(p[0])
                    currr.yend = readpts(p[1])
                    ps = currps.get(polycol, None)
                    if ps is not None:
                        currr.lines = int((currr.ystart - currr.yend) / ps.baseline + 0.1)
                    currr = None
                colinfos[polycol] = None
                if c == "Poly@colstop":
                    polycol = "L"       # anything outside a slice belongs to the primary
                lines.startreplay()
                lastyend = 0
            elif c == "parstart":       # ref, type, mrk, baselineskip, x, y
                if len(p) == 5:
                    p.insert(0, "")
                try:
                    chap = int(self.chapre.sub(r"\1", p[0]))
                except ValueError:
                    chap = 0
                if len(self.chapters) <= chap:
                    self.chapters.extend([self.chapters[-1]]*(chap - len(self.chapters)))
                    self.chapters.append(pnum)
                cinfo = colinfos.get(polycol, None)
                if cinfo is not None:
                    nested.setdefault(polycol, []).append((currps[polycol], currr, 
                        (currr.xend, currr.yend) if currr is not None else None, lastyend, endpar,
                        readpts(p[4]), (pnum, colcount[polycol])))
                if currr is not None and cinfo is not None:
                    currr.xend = cinfo.topx + cinfo.width
                    currr.yend = readpts(p[5])
                currp = ParInfo(p[0], p[1], p[2], readpts(p[3]), polycol)
                currp.rects = []
                logger.log(5, f"Starting para {p[0]}={currp}")
                if cinfo is not None:
                    currp.slice = cinfo.slice
                    ystart = min(readpts(p[5]) + currp.baseline, lastyend or 1000000)
                    currr = ParRect(pnum, colcount[polycol], cinfo.topx, ystart)
                    currp.rects.append(currr)
                currps[polycol] = currp
                self.append(currp)
                par_ref_map[(polycol, currp.ref)] = currp
            elif c == "parend":         # badness, bottomx, bottomy, lastdepth
                cinfo = colinfos.get(polycol, None)
                ps = currps.get(polycol, None)
                if ps is None or not len(ps.rects):
                    continue
                if currr is None:
                    currr = ps.rects[-1]
                if cinfo is None or currr is None:
                    continue
                currr.xend = cinfo.topx + cinfo.width    # p[1] is xpos of last char in par
                if len(p) > 2:
                    currr.yend = readpts(p[2])
                    endx = readpts(p[1])
                    ps.badness = int(p[0])
                else:
                    currr.yend = readpts(p[1])
                    endx = readpts(p[0])
                ps.lastwidth = (endx - cinfo.topx) / cinfo.width if cinfo.width else 0
                if len(p) > 3:
                    currr.yend -= readpts(p[3])
                outer = nested.get(polycol, None)
                if outer and outer[-1][0] is not ps:
                    (oldp, oldr, oldrend, oldlastyend, oldendpar, startx, startcol) = outer.pop()
                    if startcol == (pnum, colcount[polycol]) and \
                            (startx > cinfo.topx + cinfo.width or endx < cinfo.topx):
                        for i in range(len(self)-1, -1, -1):
                            if self[i] is ps:
                                del self[i]
                                break
                        if par_ref_map.get((polycol, ps.ref), None) is ps:
                            del par_ref_map[(polycol, ps.ref)]
                        ignored.append((ps.ref, ps.mrk))
                        currps[polycol] = oldp
                        currr = oldr
                        if oldr is not None:
                            (oldr.xend, oldr.yend) = oldrend
                        lastyend = oldlastyend
                        endpar = oldendpar
                        continue
                lastyend = currr.yend
                currr.lines = int((currr.ystart - currr.yend) / ps.baseline + 0.1)
                endpar = True
            elif c == "parlen":         # ref, parnum, numlines, marker, startref, adjustment
                if len(ignored) and p[3] == ignored[-1][1] and (len(p) < 5 or p[4] == ignored[-1][0]):
                    ignored.pop()
                    continue
                if not endpar or not inpage:
                    continue
                endpar = False
                currp = currps.get(polycol, None)
                if currp is None:
                    continue
                currp.lastref = p[0]
                if "k." in p[0]:
                    currp.ref = p[0]
                if currp.lastref == currp.ref:
                    currp.parnum = int(p[1])
                else:
                    # TeX numbered it by the paragraphs that ended in its first verse before it
                    n = endcounts.get((polycol, currp.ref), 0) + 1
                    if n > 1:
                        currp.parnum = n
                endcounts[(polycol, currp.lastref)] = int(p[1])
                currp.lines += int(p[2]) # this seems to be the current number of lines in para
                # currp.badness = p[4]  # current p[4] = p[1] = parnum (badness not in @parlen yet)
                logger.log(5, f"Stopping para {p[0]}={currp}")
                currps[polycol] = None
                currr = None
            elif c == "Poly@colstart": # height, depth, width, topx, topy, polycode [, slice, baselineskip, align]
                polycol = p[5]
                colinfos[polycol] = ColInfo(*[readpts(x) for x in p[:5]])
                if len(p) > 8:
                    colinfos[polycol].slice = int(p[6])
                    colinfos[polycol].baseline = readpts(p[7])
                    colinfos[polycol].align = p[8]
                cinfo = colinfos[polycol]
                self.polycols.append((pnum, polycol, cinfo))
                colcount[polycol] = colcount.get(polycol, -1) + 1
                if polycol not in currps:
                    currps[polycol] = None
                if currps[polycol] is not None:
                    if currps[polycol].slice != cinfo.slice:
                        logger.debug(f"Paragraph {currps[polycol].ref} ({polycol}) starts in slice {currps[polycol].slice} but continues in slice {cinfo.slice}")
                    currr = ParRect(pnum, colcount[polycol], cinfo.topx, cinfo.topy)
                    currps[polycol].rects.append(currr)
            elif c == "parpicstart":     # ref, src (filename or type), x, y
                cinfo = colinfos.get(polycol, None)
                xstart = readpts(p[2]) if cinfo is None else cinfo.topx
                if currr is not None:
                    currr.yend = readpts(p[3])
                    currr.xend = xstart
                currpic = FigInfo(p[0], pnum, p[1], (0, 0), False, False)
                currpic.rects = []
                if cinfo is not None:
                    currpic.slice = cinfo.slice
                currr = ParRect(pnum, colcount[polycol], xstart, readpts(p[3]))
                currpic.rects.append(currr)
                self.append(currpic)
                lastyend = 0
            elif c == "parpicstop":     # ref, src (filename or type), width, height, x, y
                currpic = None
                cinfo = colinfos.get(polycol, None)
                if currr is None:
                    continue
                currr.xend = currr.xstart + readpts(p[2])
                currr.yend = currr.ystart - readpts(p[3])
                openp = currps.get(polycol, None)      # the paragraph the picture interrupts, if one is still open
                if openp is not None:
                    currpr = currr
                    if not len(openp.rects) or openp.rects[-1].xend > 0:
                        currr = ParRect(pnum, colcount[polycol], currpr.xstart, currpr.yend)
                        openp.rects.append(currr)
                    else:
                        currr = openp.rects[-1]
                        currr.xstart = currpr.xstart
                        currr.ystart = currpr.yend
                else:
                    currr = None
                lastyend = 0
            elif c == "parpicsize":     # "width"/"height", "heightlimit", width, height
                if len(p) < 4:
                    (w, h) = readpts(p[0]), readpts(p[1])
                else:
                    (w, h) = readpts(p[2]), readpts(p[3])
                    # if p[0] == "height":
                    #     (w, h) = (h, w)
                    if currpic is not None:
                        currpic.size = (w, h)
                        if p[0] == "width":
                            currpic.wide = True
                        if p[1] == "heightlimit":
                            currpic.limit = True
                
            elif c == "lostdata":       # ref, polycode (may be empty), where
                logger.warning(f"TeX lost text near {p[0]} ({p[2]}) on page {pnum}")
                self.lostdata.append((p[0], p[1], p[2], pnum))
            # "parnote":        # type, caller, ref, index, callerx, callery
            # "notebox":        # type, width, height
            # "noteid":         # noteid, type, c=caller n=note, pageno, startx, starty
            # "parlines":       # numlines in previous paragraph (occurs after @parlen)
            # "nontextstart":   # x, y
            # "nontextstop":    # x, y
            # "parpicanchor":   # ref, picid, x, y
        for k, v in colcount.items():   # include the last page
            if v > self.colcount.get(k, 0):
                self.colcount[k] = v
        if len(self.lostdata):
            self.drop_lost()
        #self.sort(key=lambda x:x.sortKey())    # keep in document order given some odd paragraphs that change index halfway
        if gui and keepgoing:
            dlg.response(Gtk.ResponseType.OK)
        self._parloc_dlg = None
        logger.log(7, f"{self.pindex=}  parlocs=" + "\n".join([str(p) for p in self]))
        logger.debug(f"{self.pnums=}, {self.pnumorder=}")
        return True

    def drop_lost(self):
        """ Remove each paragraph whose ref is that of some lost text: its layout can't be
            trusted. A polyglot ref (MATR1.0) matches only its glot; a bare one (MAT1.1) matches
            every glot. """
        lost = set()
        for (ref, glot, where, pnum) in self.lostdata:
            m = re.match(r"^(\w{3})([A-Z]?)(\d.*)$", ref)
            if m is None:
                lost.add((ref, None))
            else:
                lost.add((m.group(1)+m.group(3), m.group(2) or glot or None))
        def islost(p):
            if not isinstance(p, ParInfo):
                return False
            m = re.match(r"^(\w{3})([A-Z]?)(\d.*)$", p.ref)
            base = p.ref if m is None else m.group(1)+m.group(3)
            return (base, None) in lost or (m is not None and (base, m.group(2)) in lost)
        drop = [islost(p) for p in self]
        kept = [0]      # kept[i] = how many paragraphs before index i are kept
        for d in drop:
            kept.append(kept[-1] + (not d))
        self.pindex = [kept[i] for i in self.pindex]
        self[:] = [p for p, d in zip(self, drop) if not d]
        self.rect_cache = (None, None)
        self._pagerects = None

    def numPages(self):
        return len(self.pindex)
        
    def _pageRects(self, pnum):
        """ [(paragraph index, paragraph, rect)] for each rect on page pnum, in paragraph order.
            A paragraph continuing onto a page may start well before the page's first paragraph
            (in a diglot the other glot's can be several paragraphs back), so look them all up. """
        if self._pagerects is None:
            self._pagerects = {}
            for i, p in enumerate(self):
                for r in getattr(p, "rects", []):
                    self._pagerects.setdefault(r.pagenum, []).append((i, p, r))
        return self._pagerects.get(pnum, [])

    def _getRectsPage(self, pnum):
        if self.rect_cache[0] == pnum:
            return self.rect_cache[1]
        if pnum > len(self.pindex): # need some other test here 
            return None
        self._last_state = None
        res = [(p, r) for i, p, r in self._pageRects(pnum)]
        self.rect_cache = (pnum, res)
        return res

    def findIdent(self, ident):
        """ The paragraph or picture a test names (see ParInfo.ident), or None """
        return next((p for p in self if getattr(p, 'rects', None) and p.ident() == ident), None)

    def identsOnPage(self, pnum):
        """ What a test can name on a page (page index), to help someone whose name isn't there """
        return [p.ident() for p, r in self._getRectsPage(pnum) or []]

    def findPos(self, pnum, x, y, endx = None, xdv=False, rtl=False):
        """ Given page index (not folio) returns (ParDest, ParRect) covering the given x, y """
        if xdv:
            if not len(self.pheights):
                return (None, None, None)
            y = (self.pheights[pnum-1] if pnum > 0 and pnum <= len(self.pheights) else self.pheights[-1]) - y
        rects = self._getRectsPage(pnum)
        if not rects:
            return (None, None, None)
        if self._last_state is not None:
            last_p, last_i = self._last_state
            if last_p == pnum:
                p, r = rects[last_i]
                if (x, y) in r or (endx is not None and (endx, y) in r):
                    return (p, r, r.get_dest(x, y, getattr(p, 'baseline', None)))
                next_i = last_i + 1
                if next_i < len(rects):
                    p, r = rects[next_i]
                    if (x, y) in r or (endx is not None and (endx, y) in r):
                        self._last_state = (pnum, next_i)
                        return (p, r, r.get_dest(x, y, getattr(p, 'baseline', None)))
        for i, (p, r) in enumerate(rects):
            if (x, y) in r or (endx is not None and (endx, y) in r):
                self._last_state = (pnum, i)
                return (p, r, r.get_dest(x, y, getattr(p, 'baseline', None)))
        return (None, None, None)

    def getyrects(self, pnum, y):
        res = []
        if not len(self.pheights):
            return []
        y = (self.pheights[pnum-1] if pnum > 0 and pnum <= len(self.pheights) else self.pheights[-1]) - y
        return [r for p, r in self._getRectsPage(pnum) if r.ystart >= y and r.yend <= y]

    def getParas(self, pnum, inclast=False, inclafter=False):
        ''' Iterates all ParDest, ParRect on page with given index '''
        if pnum > len(self.pindex) or pnum < 1:
            return
        start = max(self.pindex[pnum-1], 0)
        #logger.info(f"{pnum=}, {start=}, {e=}, max={len(self)}, {self.pindex=}")
        if inclast and pnum > 1:        # pnum is 1 based
            done = False
            for p in reversed(self[:start]):     # back from the paragraphs before this page
                if not isinstance(p, ParInfo):
                    continue
                for r in reversed(p.rects):
                    if (not inclafter and r.pagenum == pnum - 1) \
                            or (inclafter and r.pagenum >= pnum - 1):
                        yield (p, r)
                        done = True
                        break
                if done:
                    break
        if not inclafter:
            for i, p, r in self._pageRects(pnum):
                if isinstance(p, ParInfo):
                    yield (p, r)
            return
        start = min([i for i, p, r in self._pageRects(pnum)] + [start])
        for p in self[start:]:
            if not isinstance(p, ParInfo):
                continue
            for r in p.rects:
                if r.pagenum >= pnum:
                    yield (p, r)

    def getRects(self):
        for p in self:
            if not isinstance(p, ParInfo): continue
            for r in p.rects:
                yield (p, r)

    def getParasByColumnOrParref(self, pnum=None, parref=None, column=None):
        """Returns paragraphs from a specific column on a page OR all paragraphs 
        in the same column as a given paragraph reference. This is a generator."""
        if parref:
            if not hasattr(parref, "rects") or not parref.rects:
                return
            pnum = parref.rects[0].pagenum

        if not pnum or pnum > len(self.pindex):     # pages are 1 to len(pindex)
            return
        x_values = [r.xstart for p, r in self.getParas(pnum)]
        
        if not x_values:
            return  # No paragraphs found, exit early
        threshold = (min(x_values) + max(x_values)) / 2
        if parref and column is None:
            column = 1 if parref.rects[0].xstart < threshold else 2
        for p, r in self.getParas(pnum):
            if (column == 1 and r.xstart < threshold) or (column == 2 and r.xstart >= threshold):
                yield (p, r)

    def get_folio(self, pindex):
        ''' Given a page index, return the folio for it '''
        if self.pnumorder is None or not len(self.pnumorder):
            return pindex
        if pindex is None or pindex > len(self.pnumorder):
            return None
        else:
            return self.pnumorder[pindex - 1]

    def setFigPids(self):
        pnum = 1        # pages are 1 based: page n starts at self[self.pindex[n-1]]
        for i, p in enumerate(self):
            while pnum < len(self.pindex) and i >= self.pindex[pnum]:
                pnum += 1
            if isinstance(p, FigInfo):
                lastpa = None
                for pa, r in self.getParas(pnum, inclast=True):
                    if refSort(pa.ref)[:3] > refSort(p.ref)[:3]:     # not as strings: MRK10.1 < MRK9.38
                        if lastpa is not None:
                            p.anchor_pid = lastpa.pid()
                        break
                    lastpa = pa

    def load_dests(self, doc):
        dests_tree = doc.create_dests_tree()
        n = dests_tree.node_first()
        self.dests = {}
        while n is not None:
            adest = ctypes.cast(n.value(), ctypes.POINTER(PopplerDest)).contents
            akey = ctypes.cast(n.key(), ctypes.c_char_p).value
            self.dests.setdefault(adest.page_num, []).append(ParDest(str(akey.decode("utf-8").replace(".", " ").replace(":", ".") if akey else ""), adest.page_num, adest.left, adest.top))
            n = n.next()
        dests_tree.destroy()
        logger.debug(f"{len(self.dests)=}")
        return True

    def load_page(self, doc, page, pindex):
        """ Work out the dests for each rect on page pindex. A page needs the dests of the
            paragraph carried over from the page before it, which needs the page before that...
            Walk back to the first page that's already loaded, then load forwards. (This used
            to recurse a page at a time, and blew the recursion limit when jumping straight to
            page ~1000 of a long book.) """
        todo = [pindex]
        k = pindex
        while k > 1:
            carried = next((r for p, r in self.getParas(k, inclast=True) if r.pagenum < k), None)
            if carried is None or carried.dests is not None or doc.get_page(carried.pagenum) is None:
                break
            k = carried.pagenum
            todo.append(k)
        for k in reversed(todo):
            self._loadOnePage(doc, k)

    def _loadOnePage(self, doc, pindex):
        """ load_page for one page, assuming any earlier page it depends on is already loaded """
        currlast = None
        for p, r in self.getParas(pindex, inclast=True):
            logger.log(5, f"load_page processing {p=} {r=}")
            if r.pagenum < pindex:
                # r.dests holds (name, (x, y)) tuples; the last in reading order is the one carried onto this page
                if r.dests:
                    currlast = max(ParDest(n, r.pagenum, x, y) for n, (x, y) in r.dests)
                continue
            if r.dests is None:
                r.dests = [(currlast.name, (r.xstart, r.ystart))] if currlast is not None else []
            else:
                continue
            for a in self.dests.get(pindex, []):
                if a.x >= r.xstart and a.x <= r.xend and a.y >= r.yend and a.y <= r.ystart:
                    r.dests.append((a.name, (a.x, a.y)))
                    currlast = max(currlast, a) if currlast is not None else a

    def addxdvline(self, line, pindex, inrect=None):
        if inrect is None:
            x = line.glyph_clusters[0].glyphs[0][0]
            end = line.glyph_clusters[-1].glyphs[-1][2]
            y = line.vstart
            pheight = self.pheights[pindex - 1] if pindex <= len(self.pheights) else self.pheights[-1]
            inpar, inrect, _ = self.findPos(pindex, x, pheight - y, endx = end)
            if inrect is None:
                #print(f"{pindex}@({x},{pheight-y})")
                return
            ypos = pheight - 0.1 * y - 0.9 * line.vmax
            if inrect.ystart < ypos or inrect.yend > ypos:
                return
        if inrect.xdvlines is None:
            inrect.xdvlines = []
        inrect.xdvlines.append(line)

    def allxdvlines(self):
        for p in self:
            for r in p.rects:
                if r.xdvlines is not None:
                    for l in r.xdvlines:
                        yield (l, p, r)

    def getnbadspaces(self, n=0):
        if n == 0:
            n = int(math.sqrt(len(self))) * 4
        curr = 1        # don't go below 1em
        res = []
        for l, p, r in self.allxdvlines():
            # [[pnum, pos(x,y), width]]
            spaces = []
            bads, nspaces, tspaces = l.has_badspace(curr)
            for b in bads:
                spaces.append(BadSpace(r.pagenum, l, *b))
            r.tspace += tspaces
            r.nspace += nspaces
            for s in spaces:        # keep the n widest
                if len(res) < n:
                    heapq.heappush(res, s)
                elif res[0] < s:
                    heapq.heapreplace(res, s)
        return res

    def measure_spaces(self):
        """ Measure the interword spaces of every paragraph from the typeset output, so that
            its avgspace() can say how loose it is. """
        if self.xdvname is None or not os.path.exists(self.xdvname):
            return
        from ptxprint.xdv.xdvspaces import XdvSpaceMeasure
        reader = XdvSpaceMeasure(self.xdvname, self, testfn=lambda p, r: isinstance(p, ParInfo))
        try:
            for _ in reader.parse():
                pass
        except Exception as e:      # e.g. output left from an older run: the measure is only advice
            logger.warning(f"Could not measure the spaces in {self.xdvname}: {e}")

    def _getlines(self, pnum):
        for p, r in self.getParas(pnum):
            if r.xdvlines is None:
                continue
            yield from r.xdvlines

    def getbadspaces(self, pnum, threshold, char_threshold):
        for l in self._getlines(pnum):
            spaces, nspaces, tspaces = l.has_badspace(threshold, char_threshold)
            for s in spaces:
                yield BadSpace(pnum, l, *s)

    def getbadglyphs(self, pnum):
        for l in self._getlines(pnum):
            glyphs = l.bad_glyphs(minheight=4.)
            for g in glyphs:
                yield Rect(pnum, *g)
            
    def getcollisions(self, pnum):
        for l in self._getlines(pnum):
            collisions = l.has_collisions()
            for c in collisions:
                #print(c)
                yield c
                
    def getrivers(self, pnum, **kw):
        rivers = Rivers(**kw)
        for l in self._getlines(pnum):
            rivers.add_line(l)
        page_rivers = rivers.all_rivers()
        return page_rivers

    # wanted bits 0 = spaces, 1 = collisions, 2 = rivers
    def getstats(self, wanted, threshold, char_threshold):
        collisions = set()
        spaces = set()
        rivers = set()
        badglyphs = set()
        for pnum in range(1, len(self.pindex) + 1):     # pages are 1 based
            for l in self._getlines(pnum):
                if (wanted & 1) == 1 and pnum not in spaces:
                    s, t, n = l.has_badspace(threshold, char_threshold)
                    if len(s):
                        spaces.add(pnum)
                if (wanted & 2) == 2 and pnum not in collisions:
                    c = l.has_collisions()
                    if len(c):
                        collisions.add(pnum)
                if (wanted & 2) == 2 and pnum not in badglyphs:
                    g = l.bad_glyphs()
                    if len(g):
                        badglyphs.add(pnum)
                if ((wanted & 2) == 0 or pnum in collisions) \
                        and ((wanted & 1) == 0 or pnum in spaces):
                    break
            if (wanted & 4) == 4:
                r = self.getrivers(pnum)
                if len(r):
                    rivers.add(pnum)
        return (sorted(spaces), sorted(collisions), sorted(rivers), sorted(badglyphs))

    def chap_from_page(self, pnum):
        if not hasattr(self, 'chapters'):
            return 0
        i = bisect(self.chapters, pnum)
        logging.log(15, f"page={pnum}, chapter={i}")
        return i
