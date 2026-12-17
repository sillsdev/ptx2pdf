#!/usr/bin/env python3

from dataclasses import dataclass
from typing import Dict, Tuple, Any, Iterator, List, Set, Deque, Optional, Union, Generator, Iterable, Literal
from collections import deque, defaultdict
from configparser import ConfigParser
import heapq, re, os, logging, random, itertools, argparse, threading, queue as _queue
import statistics, math, sys
from bisect import bisect
import multiprocessing as mp
from math import sqrt, log10
from time import time, asctime, sleep
from ptxprint.parlocs import Paragraphs, ParInfo
from ptxprint.adjlist import AdjList
from ptxprint.runjob import RunJob, unlockme
from ptxprint.texlog import readUnderfills
from ptxprint.utils import refSort, bookcodes, booknumbers, f_, ProgressEvent, _, Path
from ptxprint.view import ViewModel
from ptxprint.project import ProjectList
from ptxprint.utils import BuildParams
from ptxprint.xdv.xdvspaces import XdvSpaceMeasure
from usfmtc.usfmparser import Grammar
from usfmtc.reference import chaps, RefList

logger = logging.getLogger(__name__)

# -----------------------------
# BASIC TYPES
# -----------------------------

ParagraphRef = Any
VerseRef = Any
PageIndex = int
ColMask = int
Expansion = float
Stretch = int
ParamSig = Tuple[Expansion, Stretch]
LineKey = Tuple[ParagraphRef, Expansion, Stretch]
BadKey  = Tuple[ParagraphRef, Expansion, Stretch]

def cmp(x, y):
    if x is None:
        return -1
    elif y is None:
        return 1
    return -1 if x < y else 0 if x == y else 1

bkltrs = "".join([chr(x) for (a, b) in [(65, 91), (97, 123), (33, 65)] for x in range(a, b)])

def bookletter(bk):
    """Single character console tag for a book. Peripheral books (GLO, FRT, NDX ...) have
       non-numeric codes (A9, A0, B1 ...) and numbers beyond the end of bkltrs, so fall back."""
    if bk is None:
        return ""
    i = booknumbers.get(bk, 0) - 1
    return bkltrs[i] if 0 <= i < len(bkltrs) else "?"

def consoleprint(s):
    """ Print a console progress tag. A Windows console (cp1252 etc.) can't encode some of
        them (e.g. the ✓ for an already filled book), which would otherwise crash the worker """
    try:
        print(s, flush=True, end="")
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(s.encode(enc, errors="replace").decode(enc), flush=True, end="")
    except (OSError, ValueError, AttributeError):
        pass        # no usable console (e.g. a GUI worker): the tags are only for watching

all_probes = [(1.0, -1), (1.0, 1), (0.98, -1), (0.97, -1), (0.96, -1), (1.0, 0)]

# -----------------------------
# LAYOUT RESULTS
# -----------------------------

@dataclass
class PageState:
    page_index: int
    column_free_lines: Tuple[int, ...]  # e.g. (0,) or (-1, 0)


@dataclass
class FigurePlacement:
    fid:    str
    pid:    str
    col:    int
    lines:  int

@dataclass
class LayoutRunResult:
    pages: List[PageState]
    first_failing_page: Optional[PageIndex]
    paragraph_total_lines: Dict[ParagraphRef, int]  # p -> total lines in this run
    paragraph_pages: Dict[ParagraphRef, List[Dict[PageIndex, ColMask]]]     # pidmap
    page_figures: Dict[PageIndex, List[FigurePlacement]]
    col2_first: List[Optional[ParagraphRef]]
    result: int
    complete: bool = False  # was the whole book covered

    def _cmp(self, other):
        res = cmp(self.first_failing_page, other.first_failing_page)
        if res == 0:
            res = cmp(sorted(self.paragraph_total_lines.items()), sorted(other.paragraph_total_lines.items()))
        if res == 0:
            res = cmp(self.pages, other.pages)
        return res

    def __lt__(self, other):
        return self._cmp(other) < 0

    def __eq__(self, other):
        return self._cmp(other) == 0

    def get_pars(self, page, n=None):
        if n is None:
            return [k for k, v in self.paragraph_pages.items() if page in v]
        else:
            return [k for k, v in self.paragraph_pages.items() if (v.get(page, 0) & (n + 1)) != 0]

    def par_col(self, pid):
        return self.pages[self.paragraph_pages[pid]][1]

    def next_bad(self, page=None):
        if page is None:
            page = (-1 if self.first_failing_page is None else self.first_failing_page) + 1
        for i in range(page, len(self.pages) if self.complete else (len(self.pages) - 1)):
            u = self.pages[i].column_free_lines
            if u is not None and u not in ([0], [0,0]):
                res = i
                break
        else:
            res = None
        self.first_failing_page = res
        return res

# -----------------------------
# ENGINE STATE
# -----------------------------

@dataclass
class EngineState:
    paragraph_params: Dict[ParagraphRef, ParamSig]
    float_anchors: Dict[Any, VerseRef]
    layout: LayoutRunResult
    parlocs: Paragraphs
    page: int
    passed: bool = False
    failures: Optional[list] = None

    def _cmp(self, other):
        res = cmp(self.layout, other.layout)
        if res == 0:
            res = cmp(sorted(self.paragraph_params.items()), sorted(other.paragraph_params.items()))
        return res

    def __lt__(self, other):
        return self._cmp(other) < 0

    def __eq__(self, other):
        return self._cmp(other) == 0

    def numPages(self):
        return self.parlocs.numPages()


# -----------------------------
# SOLVE RESULT
# -----------------------------

@dataclass
class HumanFixRequest:
    state: EngineState
    page: PageIndex
    message: str

@dataclass
class SolveResult:
    state: Optional[EngineState] = None
    human_fix: Optional[HumanFixRequest] = None

# -----------------------------
# HOOKS YOU IMPLEMENT
# -----------------------------

class Hooks:

    badness_balance_maxbad = 1.0    # polyglot: scales the worst paragraph shape used to change a slice

    def __init__(self, printer, state):
        self.printer = printer
        self.basestate = state
        for a in (("spacing_tolerance", "pbspacingtol"),
                  ("expansion_factor", "pbexpbad"),
                  ("expansion_cost", "pbexpcost"),
                  ("contrast_factor", "pbcontrast"),
                  ("backtrack", "pbbacktrack"),
                  ("maxr", "pbmaxr"),
                  ("imbalance_weight", "pbpolyimbalance")):
            val = float(printer.view.get("s_"+a[1], default="1.0"))
            logger.debug(f"{a}, {val}")
            setattr(self, "badness_"+a[0], val)
        self.fill_budget = max(0, int(float(printer.view.get("s_pbpolybudget", default="20"))))    # 0: no limit
        self.fill_slices = bool(printer.view.get("c_pbpolyfillslices", False))
        # setattr(self, "strictness", printer.view.get("c_pbstrict", False))
        vals = {k: getattr(self, k) for k in dir(self) if k.startswith("badness")}
        self.tracing = logger.isEnabledFor(14)
        if self.tracing:
            logger.log(15, f"Badness parameters = {vals}")

    def run_layout(self,
                   solver: Optional["Typesetter"],
                   paragraph_params: Dict[ParagraphRef, ParamSig],
                   float_anchors: Dict[Any, VerseRef],
                   base_page: int,
                   last_page: int,
                   prompt: str = ".",
                   genfiles: bool = False) -> LayoutRunResult:
        try:
            runres = self.printer.run_layout(solver, paragraph_params, float_anchors,
                        last_page, prompt=prompt, genfiles=genfiles)
        except FileNotFoundError as e:
            logger.warning(f"run_layout failed {e}")
            return None
        pages = []
        firstbad = None
        complete = self.covers_book(last_page)
        npages = self.printer.parlocs.numPages()
        trusted = npages if complete else npages - 1
        for i in range(npages):
            u = self.printer.underfills[i]
            if firstbad is None and i < trusted and u is not None and len(u) and u not in ([0], [0,0]) and i > base_page:
                firstbad = i
            pages.append(PageState(i, u))
        plines = self.printer.get_plines()
        pmap, col2_first = self.printer.get_pidmap()
        if self.tracing:
            logger.log(15, f"{firstbad=}")
        res = LayoutRunResult(pages, firstbad, plines, pmap, [], col2_first, runres, complete=complete)
        return res

    def get_paragraphs_for_pages(self,
                                        first: PageIndex,
                                        last: PageIndex,
                                        state = None) -> List[ParagraphRef]:
        if state is None:
            state = self.basestate
        res = [p for p, v in state.layout.paragraph_pages.items()
                    if any(k in range(first, last+1) for k in v.keys())]
        return res

    def get_lines_for_para_page(self, para: ParagraphRef, page: PageIndex, state=None):
        return self.printer.get_lines_para_page(para, page, state=state)

    def get_paras_for_col(self, page, col, state=None):
        if state is None:
            state = self.basestate
        return state.layout.get_pars(page, col)

    def get_first_page_for_para(self, para):
        return self.printer.get_paragraph_start_page(para)

    def get_page_para_key(self, page, col=None, state=None):
        p = self.printer.get_page_first_pid(page, col=col, state=state)
        r = self.printer.get_lines_para_page(p, page, state=state)
        return (p, r)

    def chap_from_page(self, pnum):
        i = bisect(self.chapters, pnum)
        if self.tracing:
            logging.log(15, f"page={pnum}, chapter={i}")
        return i

    def get_previous(self, pid):
        return self.printer.get_previous(pid)

    def get_next(self, pid):
        return self.printer.get_next(pid)

    def covers_book(self, last_page):
        """ Is this last_page from a layout covering the whole book? """
        return last_page <= 0 or self.chap_from_page(last_page) + 1 >= len(self.chapters)

    @property
    def cancelled(self):
        return self.printer.cancelled

    def is_header_at_column_start(self,
                                  paragraph: ParagraphRef,
                                  layout: LayoutRunResult) -> bool:
        """True if paragraph is first content in column and in a header block."""
        return self.printer.isheader_column_start(paragraph)

    def is_header(self, paragraph: ParagraphRef):
        return self.printer.pid_isheader(paragraph)

    def is_justified(self, paragraph: ParagraphRef):
        return self.printer.pid_isjustified(paragraph)

    def analyse_bw(self, testfn, page, trackp=False):
        self.printer.analyse_bw(testfn, page, trackp=trackp or self.tracing)

    def get_para(self, pid):
        return self.printer.get_para(pid)

    def getcols(self, polycol="L"):
        return self.printer.parlocs.colcount.get(polycol, 1)

    def append_stats(self, w):
        self.printer.stats.append(w)

    def progress(self, pevent):
        self.printer.progress(pevent)

# -----------------------------
# SOLVER
# -----------------------------

UNKNOWN = object()
IMPOSSIBLE = object()

ParagraphRef = Any
Combo = Tuple[Tuple[ParagraphRef, int], ...]

DELTA_ORDER = [-1, -2, 1, 2]
BEAM_LIMIT = 1000
EXPANSION_ORDER = [1.0, 0.98, 0.97, 1.03, 0.96, 0.94, 1.05]


class DeltaCache:

    def __init__(self) -> None:
        self.data: Dict[Tuple[ParagraphRef, int], Any] = {}

    def get(self, p: ParagraphRef, d: int) -> Any:
        return self.data.get((p, d), UNKNOWN)

    def set(self, p: ParagraphRef, d: int, val: Any) -> None:
        self.data[(p, d)] = val


class ShapeCache:

    def __init__(self) -> None:
        self.data: Dict[Tuple[ParagraphRef, float, int], int] = {}

    def tested(self, p: ParagraphRef, e: float, s: int) -> bool:
        return (p, e, s) in self.data

    def set(self, p: ParagraphRef, e: float, s: int, d: int) -> None:
        self.data[(p, e, s)] = d

    def get(self, p: ParagraphRef, e: float, s: int) -> Optional[int]:
        return self.data.get((p, e, s))


class TypesetterSolver:

    lookahead = 10

    def __init__(self, hooks, pids, expand=1., minexp=0.95, maxexp=1.05, backtrack=None):
        self.hooks = hooks
        self.paragraph_order = pids
        self.expand = expand
        self.minexp = minexp
        self.maxexp = maxexp
        self.backtrack_depth = hooks.badness_backtrack if backtrack is None else backtrack
        self.regression_depth = self.backtrack_depth
        self.probe_cache: Dict[[Any], Dict[Tuple[float, int], int]] = {}
        self.shape_cache: Dict[Tuple[Any, int], Tuple(float, int, float)] = {}
        self.probe_params = {}
        self.full_probe = True
        self.baseline_lines: Dict[Any, int] = {}
        self.base_params = {p: self.neutral(p) for p in self.paragraph_order}
        self.tried = set()
        self.forced_delta = set()
        self.itercount = 0
        self.frozen_paragraphs = set()
        self.noprobe = False
        self.bk = None
        self.all_probes = [(expand, -1), (minexp, -1), ((minexp + expand) / 2, -1),
                (maxexp, 1), (maxexp, 0), (expand, 0)]

    def limits(self, pid):
        """ (expand, minexp, maxexp) for a paragraph """
        return (self.expand, self.minexp, self.maxexp)

    def neutral(self, pid):
        """ The parameters of an unadjusted paragraph """
        return (self.limits(pid)[0], 0)

    def printbk(self, bk, page, extra="", progress=True, total=None):
        bkc = bookletter(bk)
        consoleprint(bkc+str(page)+extra)
        if progress:
            pe = ProgressEvent(bk, page, "page", "")
            pe.total = total or self.numpages
            self.hooks.progress(pe)

    def _match_adjlist_ids(self, state):
        """ The adjlist writes a paragraph without a parnum as [1], but its id here is [] """
        known = set(self.paragraph_order)
        def fix(pid):
            if pid not in known and pid.endswith("[1]") and pid[:-3] + "[]" in known:
                return pid[:-3] + "[]"
            return pid
        state.paragraph_params = {fix(k): v for k, v in state.paragraph_params.items()}
        self.shape_cache = {(fix(k), d): v for (k, d), v in self.shape_cache.items()}
        self.probe_cache = {fix(k): v for k, v in self.probe_cache.items()}

    def solve(self, state, start_page: int = -1, stop: bool = True, restart: bool = False, book=None):
        """Top-level entry point: set up base params from a possible
        restart, run the initial lookahead probe, then drive the
        page-by-page solve forward.
            state: current EngineState.
            start_page: page already known-good to start after.
            stop: give up with HumanFixRequest on first unfixable page
                otherwise keep going
            restart: Continue from an existing paragraph configuration
            book: book being typeset, for progress reporting.
        Returns final EngineState, or a HumanFixRequest.
        """
        self.bk = book
        if restart:
            self._match_adjlist_ids(state)
        self.init_state = state
        if self.hooks.tracing:
            logger.log(15, f"{state=} {state.layout.paragraph_pages=}")
        if not state.layout.pages or state.layout.result != 0:
            logger.log(15, f"Bad initial layout pages={state.layout.pages}, result={state.layout.result}")
            return HumanFixRequest(state, max(start_page, 0), "Bad initial layout")
        resumed = restart and bool(self.shape_cache)
        if resumed:
            self.noprobe = True
            for (p, d) in self.shape_cache:
                if d != 0 and (p, 0) not in self.shape_cache:
                    self.forced_delta.add(p)
        if not self.baseline_lines:
            self.baseline_lines = dict(state.layout.paragraph_total_lines)
        if self.hooks.tracing:
            logger.log(15, f"{start_page=}, failing={state.layout.first_failing_page}")
        if start_page > 0 and (state.layout.first_failing_page is None or state.layout.first_failing_page >= start_page):
            for i in range(state.numPages() if state.layout.first_failing_page is None else state.layout.first_failing_page):
                if not self.layout_checks(state, i-1):
                    start_page = i - 2
                    logging.log(17, f"Layout check failed at {i}")
                    break
            else:
                if state.layout.first_failing_page is None:
                    return state
                else:
                    start_page = state.layout.first_failing_page - 1
        if restart:
            logger.debug(state.layout.first_failing_page)
            self.base_params = {}
            for p, v in state.paragraph_params.items():
                if self.hooks.get_first_page_for_para(p) <= state.layout.first_failing_page:
                    self.base_params[p] = v
            state.paragraph_params = dict(self.base_params)
        else:
            self.base_params = dict(state.paragraph_params)

        if not resumed:
            self.collect_probes(state.layout, self.paragraph_order, self.base_params, isbase=True, page=start_page)
        page = start_page
        self.low_water = max(0, page - self.backtrack_depth)
        self.numpages = state.numPages()
        npages = (self.numpages - page + 1) if self.full_probe or self.numpages <= 2 * self.lookahead else self.lookahead
        try:
            if resumed:
                layout = self.hooks.run_layout(self, self.base_params, state.float_anchors, -1, -1)
                if layout is None:
                    return HumanFixRequest(state, max(page, 0), "Bad resume layout")
            else:
                layout = self.initial_probes(state, page, npages, restart=restart)
        except TimeoutError:
            return HumanFixRequest(state, page, "Stopped" if self.hooks.cancelled else "Timed out")

        state = EngineState(self.init_state.paragraph_params, state.float_anchors, layout,
                             self.hooks.printer.parlocs, 0)
        layout.complete = True
        self.searched_start_keys = {}
        self.tried_combos = {}
        self.page_base_params = {}
        self.failed_starts = {}
        self.failed_pages = []
        self.init_state = state
        return self.run_forward(state, page, start_page, stop)

    def _last_content_page(self, layout):
        last = self.paragraph_order[-1]
        pp = layout.paragraph_pages.get(last)
        res = max(pp) if pp else None
        if self.hooks.tracing:
            logger.log(15, f"last_content_page={res} {self.numpages=}")
        return res

    def run_forward(self, state, page, start_page, stop):
        """Drive the page-by-page solve from `page` onward, repairing
        earlier pages on failure and falling back to stop/skip-forward
        handling when repair can't fix things.
            state: current EngineState.
            page: page to start from.
            start_page: starting page for run_layout probes.
            stop: give up with HumanFixRequest on first unfixable page
                if True; skip it and keep going if False.
            Returns final EngineState, or a HumanFixRequest.
        """
        while True:
            # Find the next page that actually needs typesetting, or
            # detect completion / extend the lookahead probe.
            layout = state.layout
            nextpage = layout.first_failing_page
            logger.log(15, f"{page=}, {nextpage=}, is completed {layout.complete}")
            if nextpage is None:
                if not self.noprobe:
                    nextpage = page + 1
                elif not layout.complete:
                    nextpage = max(page+1, len(layout.pages) - 1)
            elif nextpage > page + 1 and not self.noprobe:
                nextpage = page + 1

            while nextpage is not None and nextpage in self.failed_pages:
                nextpage += 1

            lc = self._last_content_page(layout)
            if lc is None and layout.complete:
                lc = len(layout.pages) - 1
                logger.warning(f"{self.bk}: last paragraph {self.paragraph_order[-1]} not in full layout, "
                               f"treating page {lc} as the end")
            if nextpage is None or (lc is not None and nextpage > lc):
                bad = [i for i, lp in enumerate(layout.pages)
                       if i < lc                                    # exclude the legit-short last page
                       and lp.column_free_lines is not None
                       and any(x != 0 for x in lp.column_free_lines)
                       and i not in self.failed_pages]
                if bad:
                    self.failed_pages.extend(bad)
                logger.log(15, f"Completion sweep found underfilled pages: {bad}")
                state.failures = self.failed_pages
                self.hooks.progress(ProgressEvent(self.bk, (page or 0) + 1, "complete",
                        f"Failed from {self.failed_pages[0]+1}" if self.failed_pages else None, self.numpages))
                return state

            # probe starting at the new page
            if not self.full_probe and state.numPages() - nextpage >= self.lookahead \
                                   and state.numPages() >= 2 * self.lookahead:
                layout = self.initial_probes(state, nextpage, 10, progress=False)
                state = EngineState(self.init_state.paragraph_params, state.float_anchors,
                                     layout, self.hooks.printer.parlocs, nextpage)
                layout.complete = self.hooks.covers_book(nextpage+10)
            page = nextpage
            if self.low_water < page - self.backtrack_depth:
                self.low_water = page - self.backtrack_depth

            if page in self.failed_pages:
                # already given up on this page -- don't re-attempt it, and if there's nowhere 
                # left to go, we're as done as we're going to get.
                state = self.init_state
                self.base_params = dict(state.paragraph_params)
                if lc is not None and page >= lc:
                    return state
                state.layout.first_failing_page = page
                while state.layout.first_failing_page is not None and state.layout.first_failing_page == page:
                    state.layout.next_bad()
                continue

            try:
                new_state, ok = self.attempt_page(state, page, start_page)
            except TimeoutError:
                return HumanFixRequest(state, page + 1, "Stopped" if self.hooks.cancelled else "Timed out")

            pparams = {k: v for k, v in new_state.paragraph_params.items() if v != self.neutral(k)}
            if self.hooks.tracing:
                logger.log(15, f"Completed {page=} {ok=} {pparams}")
            if ok:
                # we're good for this page
                state = new_state
                self.hooks.progress(ProgressEvent(self.bk, page+1, "goodpage", "", self.numpages))
                self.init_state = state
                continue

            # did we mess up something earlier?
            if new_state.layout.first_failing_page is not None and new_state.layout.first_failing_page < page:
                target, avoid_key, max_depth = new_state.layout.first_failing_page, None, self.regression_depth
            else:
                # backtrack and try a previous page to help us do better
                target = page - 1
                avoid_key = self.hooks.get_page_para_key(page, state=state)
                max_depth = self.backtrack_depth

            if not len(self.failed_pages) or self.failed_pages[0] > self.low_water:
                try:
                    state, fixed = self.repair(state, target, start_page,
                                                avoid_key=avoid_key, floor=self.low_water)
                except TimeoutError:
                    msg = "Stopped" if self.hooks.cancelled else "Timed out"
                    self.hooks.progress(ProgressEvent(self.bk, page+1, "failed", msg, self.numpages))
                    return HumanFixRequest(state, page, msg)
                if fixed:
                    continue

            # Couldn't fix `page` -- ordinary failed-page handling.
            state = self.init_state
            self.base_params = dict(state.paragraph_params)
            state.layout.first_failing_page = page
            while state.layout.first_failing_page is not None and state.layout.first_failing_page == page:
                state.layout.next_bad()
            self.failed_pages.append(page)
            self.low_water = max(self.low_water, page + 1)
            if state.layout.first_failing_page is None and state.layout.complete:
                msg = f"Failed from {self.failed_pages[0]+1}"
                self.hooks.progress(ProgressEvent(self.bk, page+1, "complete", msg))
                return HumanFixRequest(state, page + 1, msg)
            if state.layout.first_failing_page is None or state.layout.first_failing_page > page:
                self.hooks.progress(ProgressEvent(self.bk, page + 1, "badpage", "", self.numpages))
            # start_page = state.layout.first_failing_page or state.numPages() + 1
            start_page = max(start_page, page + 1)
            continue

    def _combo_key(self, combo):
        return frozenset(combo.items())

    def attempt_page(self, state, page, start, avoid_key=None):
        """Search `page` for a sufficient combo.
            state: current EngineState.
            page: page to solve.
            start: starting page for run_layout probes.
            avoid_key: if given, reject candidates whose resulting
                start key for page + 1 equals this, or is already
                known-dead in self.failed_starts.
            Returns (new_state, success)
        """
        if page >= state.numPages():
            state = self.run_layout(self.base_params, state, {}, page, start)

        # One base for the whole visit, made now: next_combination's generator only runs once the
        # loop below starts, so a base it made would be the one used by the next visit
        page_base_params = dict(self.base_params)
        self.page_base_params[page] = page_base_params
        self.printbk(self.bk, page)
        maxcombos = 200
        tried = set()
        reprobed = False
        almostcombo = None

        while True:
            startcount = self.itercount
            logger.log(17, f"Attempt page {page} from {start}, count={self.itercount}, {reprobed=}")
            for combo in self.next_combination(state, page):
                if self.hooks.cancelled:
                    raise TimeoutError("Stopped")
                if not combo and self.itercount > 0 and self.noprobe \
                        and state.layout.first_failing_page == page:
                    continue
                if self.itercount - startcount > maxcombos:
                    break
                key = self._combo_key(combo)
                if key in tried:
                    continue
                tried.add(key)

                new_state = self.run_layout(page_base_params, state, combo, page, start)

                if page < len(new_state.layout.pages):
                    free = new_state.layout.pages[page].column_free_lines
                else:
                    free = None

                if self.hooks.tracing:
                    logger.log(17, f" try p{page} #{self.itercount} {combo=} -> {free=} ffp={new_state.layout.first_failing_page}")
                if (new_state.layout.first_failing_page is not None
                        and new_state.layout.first_failing_page < page
                        and new_state.layout.first_failing_page not in self.failed_pages):
                    logger.log(15, f"Rejecting combo p{page}: invalidates earlier page "
                                    f"{new_state.layout.first_failing_page} < {page}")
                    continue

                if avoid_key is not None:
                    next_key = self.hooks.get_page_para_key(page + 1, state=new_state)
                    if next_key == avoid_key or next_key in self.failed_starts.get(page + 1, set()):
                        logger.log(15, f" reject p{page}: {avoid_key=}, {next_key=}")
                        continue

                if not self.noprobe and (free is None or all(x == 0 for x in free)):
                    lpars = new_state.layout.get_pars(page)
                    straddler = lpars[-1] if len(lpars) else None     # none on a full page picture
                    if straddler is not None and self.hooks.get_first_page_for_para(straddler) <= page \
                            and straddler in self.probe_params \
                            and self.probe_params[straddler] != page_base_params.get(straddler, self.neutral(straddler)):
                        page_base_params[straddler] = self.probe_params[straddler]
                        # this run laid it out with its probe shape: what is committed must say so
                        new_state.paragraph_params[straddler] = self.probe_params[straddler]

                page_full = free is None or not len(free) or all(x == 0 for x in free)
                if page == 0 and almostcombo is None and free is not None and len(free) and all(x == 1 for x in free):
                    almostcombo = combo
                    logger.log(15, f"This might work {almostcombo=}")
                if page_full and (new_state.layout.first_failing_page is None
                        or new_state.layout.first_failing_page > page):
                    if self.layout_checks(state, page):
                        if self.hooks.tracing:
                            logger.log(15, "page_solved page=%s iterations=%s", page, self.itercount)
                            logger.log(15, f"Winning params {','.join(str(v) for v in new_state.paragraph_params.items() if v[1] != (1.0, 0))}")
                        self.base_params = dict(new_state.paragraph_params)
                        new_state.passed = True
                        return new_state, True
                state = new_state
            if not reprobed and not self.noprobe:
                reprobed = True
                self.run_layout({}, state, {}, page-1, start, allpages=True)
                continue
            elif almostcombo is not None:
                new_state = self.run_layout(page_base_params, state, almostcombo, page, start)
                logger.log(15, f"Ran {almostcombo=}. We'll say we're done")
                return new_state, True
            break

        logger.log(15, "page_failed page=%s", page)
        self.failed_starts.setdefault(page, set()).add(self.hooks.get_page_para_key(page, state=state))
        state = self.run_layout(page_base_params, state, {}, page, start)
        state.passed = False
        return state, False

    def layout_checks(self, state, page):
        if True or not self.hooks.strictness:
            return True
        # find first para in each column
        numcols = self.hooks.getcols()
        for i in range(numcols):
            (pid, lines) = self.hooks.get_page_para_key(page-1, col=i, state=state)
            # get marker of pid
            p = self.hooks.get_para(pid)
            if p is None:
                continue
            m = p.mrk
            logger.log(17, f"{pid}: \\{m} on {page}, col={i}")
            if m in ('q2', 'q3', 'q4'):
                return False
        return True

    def repair(self, state, page, start, avoid_key, floor=0):
        """Try to give `page` a different combo, cascading backward
        (floor: page 0) if it has none left.
            state: current EngineState.
            page: page to repair.
            start: starting page for run_layout probes.
            avoid_key: carry-over key page's new combo must not
                reproduce for page + 1 (None = no filter).
            max_depth: counts down depth to 0 (None = unbounded).
            Returns (state, success)
        """
        if page < floor or page in self.failed_pages:
            return state, False

        state, ok = self.attempt_page(state, page, start, avoid_key=avoid_key)
        if ok:
            return state, True   # attempt_page already committed base_params correctly

        earlier_avoid_key = self.hooks.get_page_para_key(page, state=state)
        return self.repair(state, page - 1, start,
                            avoid_key=earlier_avoid_key,
                            floor=floor)

    def evaluate_paragraph_probe(self, pid):
        """
        Evaluates candidate expansion probes for a paragraph.
        p_probes values represent relative line deltas (e.g., -2, -1, 0, +1, +2).
        """
        expand, minexp, maxexp = self.limits(pid)
        p_probes = self.probe_cache.get(pid, {})
        max_pos_delta = p_probes.get((maxexp, 1)) or 0
        max_neg_delta = p_probes.get((minexp, -1)) or 0
        pos_low, pos_high = expand, maxexp
        pos_delta_achieved = 0
        for (exp, strch), delta in p_probes.items():
            if exp <= expand or delta is None:
                continue
            if delta > 0:
                pos_high = min(pos_high, exp)
                pos_delta_achieved = max(pos_delta_achieved, delta)
            elif strch >= 1 or (p_probes.get((exp, 1)) is not None and p_probes[exp, 1] <= 0):
                # no gain here only rules out exp once looseness +1 has been tried there too
                pos_low = max(pos_low, exp)

        pos_span = pos_high - pos_low
        pos_done = (pos_span <= 0.01)
        neg_low, neg_high = minexp, expand
        neg_delta_achieved = 0
        for (exp, strch), delta in p_probes.items():
            if exp >= expand or delta is None:
                continue
            if delta < 0:
                neg_low = max(neg_low, exp)
                neg_delta_achieved = min(neg_delta_achieved, delta)
            elif strch <= -1 or (p_probes.get((exp, -1)) is not None and p_probes[exp, -1] >= 0):
                neg_high = min(neg_high, exp)

        neg_span = neg_high - neg_low
        neg_done = (neg_span <= 0.01)

        if not pos_done and (neg_done or pos_span >= neg_span):
            low, high = pos_low, pos_high
            dir_sign = 1
            achieved_delta = pos_delta_achieved
            get_target_delta = max
            max_bound_delta = max_pos_delta
        elif not neg_done:
            low, high = neg_low, neg_high
            dir_sign = -1
            achieved_delta = neg_delta_achieved
            get_target_delta = min
            max_bound_delta = max_neg_delta
        else:
            return (expand, 0, 0)

        stretch_sequence = [0, dir_sign]
        delta_in_shape_cache = (pid, achieved_delta) in self.shape_cache if achieved_delta != 0 else False
        if dir_sign == -1:
            if achieved_delta < 0 or delta_in_shape_cache:
                stretch_sequence.append(-2)
        elif dir_sign == 1:
            if delta_in_shape_cache and abs(max_bound_delta) >= 2:
                stretch_sequence.append(2)

        while True:
            if high - low <= 0.01:
                return (expand, 0, 0)
            mid = (low + high) / 2.0
            for strch in stretch_sequence:
                if (mid, strch) not in p_probes:
                    g_low = p_probes.get((low, 0), p_probes.get((low, dir_sign)))
                    g_high = p_probes.get((high, 0), p_probes.get((high, dir_sign)))

                    target_delta = None
                    if g_low is not None and g_high is not None:
                        target_delta = get_target_delta(g_low, g_high)

                    is_target_in_cache = (pid, target_delta) in self.shape_cache if target_delta is not None else False
                    # Finding +2 is not good enough while there is no +1 (nor -2 without -1): the
                    # smaller step is the one usually wanted, so keep hunting for it
                    missing_step = any((pid, d) not in self.shape_cache
                                       for d in range(dir_sign, achieved_delta, dir_sign))
                    pri = 2 if missing_step else 1 if (is_target_in_cache or (high - low) < 0.02) else 2
                    return (mid, strch, pri)

            cached_vals = [p_probes[mid, s] for s in stretch_sequence if p_probes.get((mid, s)) is not None]
            if not cached_vals:
                best_delta = 0
            else:
                best_delta = max(cached_vals) if dir_sign == 1 else min(cached_vals)
            if (dir_sign == 1 and best_delta > 0) or (dir_sign == -1 and best_delta < 0):
                low = mid
            else:
                high = mid

    def fine_sweeps(self):
        """ Analyse Only: the adaptive sweeps expected after the fixed ones. Each direction's
            search halves its expansion range down to 1%, trying two looseness values at each
            step (e.g. 100-105%: 3 steps x 2 = 6 sweeps each way) """
        steps = lambda span: math.ceil(math.log2(span / 0.01)) if span > 0.01 else 0
        ranges = {self.limits(p) for p in self.paragraph_order} or {(self.expand, self.minexp, self.maxexp)}
        return max(2 * (steps(maxexp - expand) + steps(expand - minexp)) for expand, minexp, maxexp in ranges)

    def initial_probes(self, state, page, npages, restart=False, progress=True, fine=False):
        """
        Executes vectorized full-document layout sweeps.
        Calls evaluate_paragraph_probe(pid) as a completely stateless helper.
        fine (Analyse Only): also try looseness alone at the normal width, and keep refining
            every paragraph's search down to 1% expansion (the AdjList's resolution) rather
            than stopping once a fill has enough to work with. Ends without the final
            neutral layout, returning None.
        """
        expected = self.fine_sweeps() if fine else 0
        total = 5 + expected if fine else 10
        fineLimit = max(2 * expected, 8)      # in case a paragraph never settles
        def do_progress(sweep):
            if progress:
                p = ProgressEvent(self.bk, sweep, "probe", "analysing" if fine else "", self.numpages)
                p.total = total
                self.hooks.progress(p)
        sweep_count = 0
        all_pids = self.hooks.get_paragraphs_for_pages(page, page + npages)
        last_page = -1 if page + npages >= self.numpages else page + npages
        fixed = ((1, -1), (2, 1), (2, 2))       # (minexp, -1), (maxexp, 1), (maxexp, 2)
        if fine:
            fixed += ((0, -1), (0, 1))          # (expand, -1), (expand, +1): looseness alone
        for (lim, strch) in fixed:
            sweep_params = {pid: (self.limits(pid)[lim], strch) for pid in all_pids}
            layout = self.hooks.run_layout(self, sweep_params, state.float_anchors, -1, last_page, prompt=",")
            self.collect_probes(layout, all_pids, sweep_params, page=page)
            sweep_count += 1
            do_progress(sweep_count)

        if self.hooks.tracing:
            logging.log(15, f"{self.probe_cache=}, {self.shape_cache=}")
        while True:
            sweep_count += 1
            sweep_params = {pid: self.neutral(pid) for pid in all_pids}
            requests = {}
            global_max_pri = 0
            pri_counts = {0: 0, 1: 0, 2: 0}
            pri2_pids = []
            for pid in all_pids:
                exp, strch, pri = self.evaluate_paragraph_probe(pid)
                pri_counts[pri] += 1
                if pri > 0:
                    requests[pid] = (exp, strch, pri)
                    if pri > global_max_pri:
                        global_max_pri = pri
                if pri == 2:
                    pri2_pids.append(pid)
            if self.hooks.tracing:
                logging.log(15, 
                    f"[Sweep #{sweep_count}] Priorities -> Pri2: {pri_counts[2]}, Pri1: {pri_counts[1]}, Pri0: {pri_counts[0]}, {requests=}"
                )
            if fine:
                if global_max_pri == 0 or sweep_count > len(fixed) + fineLimit:
                    logging.log(15, f"[Sweep #{sweep_count}] Analysis finished, {pri_counts=}")
                    break
            elif global_max_pri != 2:
                if self.hooks.tracing:
                    logging.log(15, f"[Sweep #{sweep_count}] No Priority 2 probes remaining. Exiting sweep loop.")
                break
            if len(pri2_pids) <= 5:
                logging.log(15, f"[Sweep #{sweep_count}] Active Pri2 Stragglers: {pri2_pids}")
            for pid, (exp, strch, pri) in requests.items():
                sweep_params[pid] = (exp, strch)
            layout = self.hooks.run_layout(self, sweep_params, state.float_anchors, -1, last_page, prompt=",")
            if self.hooks.tracing:
                logging.log(15, f"run_layout result = {layout.result}")
            self.collect_probes(layout, all_pids, sweep_params, page=page)
            do_progress(sweep_count)

        if fine:
            return None
        sweep_params = {pid: self.neutral(pid) for pid in all_pids}
        layout = self.hooks.run_layout(self, sweep_params, state.float_anchors, -1, last_page, prompt=",")
        do_progress(sweep_count)
        return layout

    def run_layout(self, page_base_params, state, combo, page, start, allpages=False):
        #params = dict(self.base_params)
        mpri = 3
        while mpri == 3:
            params = dict(page_base_params)
            for p, d in combo.items():
                (e, s, bad) = self.shape_cache[(p, d)]
                params[p] = (e, s)
            self.probe_params = dict(params)
            if allpages or self.full_probe or self.numpages <= 2 * self.lookahead \
                        or self.numpages - page < 1.5 * self.lookahead:
                npages = self.numpages - page + 1
            else:
                npages = self.lookahead
            probe_pids = self.hooks.get_paragraphs_for_pages(page+1, page + npages)
            mpri = 0
            logmodpids = []
            if not self.noprobe:
                for pid in probe_pids:
                    if pid in combo:
                        continue
                    exp, strch, pri = self.evaluate_paragraph_probe(pid)
                    if (exp, strch) != self.neutral(pid):
                        self.probe_params[pid] = (exp, strch)
                        logmodpids.append(pid)
                    if pri == 2 and self.hooks.get_first_page_for_para(pid) == page+1:
                        pri = 3
                    if pri > mpri:
                        mpri = pri
            if mpri == 0:
                if self.full_probe or self.numpages <= 2 * self.lookahead \
                                   or page + npages >= self.numpages:
                    self.noprobe = True
                npages = 2      # need to look ahead ready for the next page to process
            logger.log(15, f"{page}+{npages}, probing={not self.noprobe}, {mpri=}")
            # logger.log(15, "BASE %s", {p:v for p,v in self.base_params.items() if v!=(1.0,0)})
            layout = self.hooks.run_layout(self, self.probe_params, state.float_anchors,
                        start, page+npages, prompt=("," if mpri > 0 else "."))
            if not self.noprobe and mpri > 0:
                self.collect_probes(layout, probe_pids, self.probe_params, page=page)
            if layout is None:
                return None
        self.itercount += 1
        if self.hooks.tracing:
            logger.log(15, "layout_run [%s] iter=%s  probe=%s underfill=%s combo=%s",
                    page, self.itercount, not self.noprobe,
                    str({i: lp.column_free_lines for i, lp in enumerate(layout.pages) if lp.column_free_lines is not None and (page is None or i <= page+2)}),
                    combo)
        res = EngineState(params, state.float_anchors, layout, self.hooks.printer.parlocs, page)
        return res

    def collect_probes(self, layout, paragraphs, params, isbase=False, page=0, force=()):
        """ Record what each paragraph's line count and spacing came to with these params.
            force: paragraphs whose setting becomes the shape for the line change it gives,
                however bad (Analyse Only keeps the user's own settings this way, so the
                preview's smart adjustments know which delta each one is) """
        def test_para(p, r):
            if not isinstance(p, ParInfo):      # e.g. a picture
                return False
            pid = p.pid()
            if pid in force:
                return True
            e, s = params.get(pid, (None, None))
            d = self.probe_cache.get(pid, {}).get((e, s), None)
            if d is None:
                return True     # not in the cache get data
            # we've probed this before
            (eo, so, b) = self.shape_cache.get((pid, d), (None, None, None))
            if eo == e and so == s and b is None:
                return True     # but if we have no badness then we want this
            return False
        if not len(params):
            return
        e, s = params.get(list(params.keys())[len(params.keys()) // 2])
        self.hooks.analyse_bw(test_para, page)
        changes = []
        threshold = self.hooks.badness_spacing_tolerance
        for p in paragraphs:
            e, s = params.get(p, self.neutral(p))
            par = self.hooks.get_para(p)
            if par is None:
                if p not in self.probe_cache or (e, s) not in self.probe_cache[p]:
                    self.probe_cache.setdefault(p, {})[(e, s)] = None
                continue
            if par.rects is not None:
                blacks = sum(r.black for r in par.rects)
                whites = sum(r.white for r in par.rects)
                # A justified paragraph's only rag is its last line, which is fine at any length
                parwhites = 0. if self.hooks.is_justified(p) else sum(r.parwhite for r in par.rects)
                nwhites = sum(r.nspaces for r in par.rects)
            else:
                (blacks, whites, parwhites, nwhites) = (0, 0, 0, 0)
            # whiteness = whites / (blacks + whites + .01)
            whiteness = whites / (nwhites + 0.01)
            badness = self.badness_modify(p, e, s, whiteness, parwhites, isbase=isbase)
            if isbase and whiteness > threshold and (p, 0) not in self.shape_cache:
                self.shape_cache[(p,0)] = (e, s, whiteness)
                self.probe_cache.setdefault(p, {})[(e, s)] = 0
                self.forced_delta.add(p)
                continue
            base = self.baseline_lines.get(p)
            if base is None:
                logger.log(15, f"{p} missing from base_lines")
                continue
            new = layout.paragraph_total_lines.get(p, None)
            if new is None or p not in params:
                continue
            delta = new - base
            self.probe_cache.setdefault(p, {})[(e, s)] = delta
            if delta == 0 and whiteness <= threshold and p in self.forced_delta:
                self.shape_cache[(p,0)] = (e, s, badness)
                self.forced_delta.discard(p)
            key = (p, delta)
            if p in force:
                self.shape_cache[key] = (e, s, badness)
                self.forced_delta.discard(p)
                changes.append((key, e, s, badness))
                continue
            sc = self.shape_cache.get(key, None)
            if not isbase:
                if parwhites < 0.01:
                    if whiteness > threshold:
                        if self.hooks.tracing:
                            logging.log(15, f"{p} ({e}, {s}) {whiteness=} {threshold=}")
                        continue
            d = self.badness_cmp((e, s, badness), sc, p)
            if d < 0:
                self.shape_cache[key] = (e, s, badness)
                changes.append((key, e, s, badness))
        if self.hooks.tracing:
            logging.log(15, f"{changes=}") 

    def next_combination(self, state, page):
        """Candidate combos for `page`, cheapest first. Resumes past
        combos already tried under this page's current start key;
        starts fresh if the key has changed since last searched.
            state: current EngineState.
            page: page to generate combos for.
        Returns combo dicts.
        """
        key = self.hooks.get_page_para_key(page, state=state)
        seen = self.searched_start_keys.setdefault(page, set())
        if key not in seen:
            seen.add(key)
            self.tried_combos[page] = set()
        tried = self.tried_combos[page]
        paragraphs = self.get_candidate_paragraphs(state, page)
        for combo in self.generate_combos(paragraphs, state, page):
            ckey = tuple(sorted(combo.items()))
            if ckey in tried:
                continue
            tried.add(ckey)
            yield combo

    def generate_combos(self, paragraphs, state, page) -> Generator[Dict[Any, int], None, None]:
        forced = {}
        for p in paragraphs:
            if p in self.forced_delta:
                cands = [(self.shape_cache[(pp, d)][2], d)
                            for pp, d in self.shape_cache if pp == p and d != 0]
                if cands:
                    forced[p] = min(cands)[1]
            else:
                entry = self.shape_cache.get((p, 0))
                if entry is not None and (entry[0], entry[1]) != self.neutral(p):
                    forced[p] = 0
        yield dict(forced)
        maxcombos = 2000
        moves = []
        pset = set(paragraphs)
        lpars = state.layout.get_pars(page)
        first_para = lpars[0] if len(lpars) else None
        first_para_adj = 0
        if first_para is not None and page - 1 not in state.layout.paragraph_pages[first_para]:
            first_para = None
        if first_para is not None:
            l = self.hooks.get_lines_for_para_page(first_para, page, state=state)
            if state.paragraph_params.get(first_para, self.neutral(first_para)) != self.neutral(first_para):
                first_para_adj = 1
            elif l == 0:
                pass
            elif l < 4:
                first_para_adj = (1 - l)
        last_para = lpars[-1] if len(lpars) else None
        for (p, d), (e, s, score) in self.shape_cache.items():
            if p not in pset or d is None or p is None or score is None:
                continue
            if d == 0 and p not in forced:
                continue
            moves.append((score, p, d))
        max_r = int(self.hooks.badness_maxr)
        colfree = state.layout.pages[page].column_free_lines if page < len(state.layout.pages) else None
        keep_moves = []
        shrinks, stretches = [], []
        for m in moves:
            score, p, d = m
            if p == first_para or p == last_para or p in forced:
                keep_moves.append(m)
            elif d < 0:
                shrinks.append(m)
            elif d > 0:
                stretches.append(m)
            else:
                keep_moves.append(m)
        shrinks.sort()
        stretches.sort()
        keep_moves.extend(shrinks[:max_r])
        keep_moves.extend(stretches[:max_r])

        # Rebuild by_para / plist from surviving moves.
        by_para = {}
        for score, p, d in keep_moves:
            by_para.setdefault(p, []).append((score, d))
        plist = list(by_para.keys())
        if self.hooks.tracing:
            logger.log(15, f"{first_para=} {last_para=}, {max_r=}, {colfree=}, {moves=}")
        if colfree is None:
            collengths = [0, 0]
        elif len(colfree) == 2:
            collengths = [colfree[0], colfree[0]+colfree[1]]
        elif len(colfree) == 1:
            collengths = [colfree[0], colfree[0]]
        col2_first = state.layout.col2_first[page] if page < len(state.layout.col2_first) else None
        col2_first_lines = state.layout.paragraph_total_lines.get(col2_first, 0) if col2_first else 0
        seen_col_sigs = {}
        count = 0
        for r in range(1, max_r + 1):
            goagain = True
            for pars in itertools.combinations(plist, r):
                if count > 100000:
                    goagain = False
                    break
                count += 1
                delta_lists = [by_para[p] for p in pars]
                for choice in itertools.product(*delta_lists):
                    score = sum(s for s, d in choice) + 0.1 * len(choice)
                    combo = {p: d for p, (s, d) in zip(pars, choice)}
                    # have we done the same net col line change before?
                    col_deltas = [0, 0, 0, 0, 0, 0]
                    # skip if another page has modified this para
                    if any(self.base_params.get(p, self.neutral(p)) != self.neutral(p) for p in combo.keys()):
                        continue
                    for p, d in combo.items():
                        if (p, d) not in self.shape_cache:
                            break
                        # mask = 1 = col1, 2 = col2, 3 = both
                        # col_deltas: 0 = first, 1 = both, 2 = last, 3 = col1 only, 4 = col2 only
                        rawmask = state.layout.paragraph_pages[p].get(page, 0)
                        mask, is_col_first = (rawmask & 3, bool(rawmask & 4))
                        if mask == 3:
                            col_deltas[1] += d
                        elif p == first_para:
                            if first_para_adj == 1 or first_para_adj < 0 and first_para_adj >= d:
                                break
                            col_deltas[0] += d
                        elif p == last_para and (d > 1 or page+1 in state.layout.paragraph_pages[p]):
                            col_deltas[2] += d
                        elif mask != 0:
                            col_deltas[mask + 2] += d
                        else:
                            logger.log(12, "Can't find mask for {p}")
                            col_deltas[5] += d
                        score += self.hooks.badness_contrast_factor * self.contrast(p, combo)
                    else:
                        col1_net = col_deltas[0] + col_deltas[1] + col_deltas[3]
                        migration = 0
                        if col2_first is not None and col2_first not in combo and col1_net > 0 and col2_first_lines >= 4:
                            migration = min(col1_net, col2_first_lines - 2)
                        if collengths[0] > 0 and 0 <= col1_net < collengths[0]:
                            if self.hooks.tracing:
                                logger.log(5, f"Rejecting against {collengths[0]}, col 1 {col_deltas} {combo}")
                            continue
                        if collengths[1] > 0 and 0 <= sum(col_deltas) < collengths[1] - migration:
                            if self.hooks.tracing:
                                logger.log(5, f"Rejecting against {collengths[1]}, col 2 {col_deltas}, {combo}")
                            continue
                        if self.hooks.tracing:
                            logger.log(5, f"Accepting {col_deltas}, {combo}")
                        sig = tuple(col_deltas)
                        (oldscore, oldcombo) = seen_col_sigs.get(sig, (10000, None))
                        if score < oldscore:
                            seen_col_sigs[sig] = (score, combo)
                        else:
                            continue
            if not goagain:
                break
        all_combos = sorted(list(seen_col_sigs.values()), key=lambda x: (x[0], len(x[1])))
        if self.hooks.tracing:
            logger.log(15, f"gen p{page}: {len(all_combos)} combos, {len(seen_col_sigs)} distinct from {len(plist)} paras, {max_r=}")
            logger.log(15, f"{all_combos=}")
        for _, combo in all_combos[:maxcombos]:       # 200 tests for a page better be enough!
            merged = dict(forced)
            merged.update(combo)
            yield merged

    def _para_order(self, pid):
        try:
            i = self.paragraph_order.index(pid)
        except ValueError:
            i = len(self.paragraph_order)
        return i

    def width(self, pid, combo):
        """ The width (expansion) paragraph pid is set at with combo applied: its shape in combo,
            else its committed setting (an earlier page's or the user's), else normal """
        if pid in combo:
            return self.shape_cache[(pid, combo[pid])][0]
        return self.base_params.get(pid, self.neutral(pid))[0]

    def contrast(self, pid, combo):
        """ How much paragraph pid, changed by combo, differs in width from the paragraphs either
            side of it. A neighbour also in combo is left to count the pair itself. """
        e = self.width(pid, combo)
        res = 0.
        prev = self.hooks.get_previous(pid)
        if prev is not None:
            res += abs(e - self.width(prev, combo))
        nxt = self.hooks.get_next(pid)
        if nxt is not None and nxt not in combo:
            res += abs(e - self.width(nxt, combo))
        return res

    def get_candidate_paragraphs(self, state, page):
        logger.debug(f"{state.layout.paragraph_pages=}")
        start = max(0, page - 4)
        pars = self.hooks.get_paragraphs_for_pages(page, page, state=state)
        pars.sort(key=self._para_order)
        return pars

    def get_probe_paragraphs(self, page):
        return self.hooks.get_paragraphs_for_pages(page, page + 1)

    def combo_badness(self, combo):
        score = 0
        boundary = False
        for p, d in combo.items():
            (e, s, bad) = self.shape_cache.get((p, d), (None, None, None))
            if e is None:
                score += 1000
            else:
                score += bad
        return score

    def badness_modify(self, p, e, s, badness, parbadness, isbase=False):
        if parbadness > 0.1:
            badness += parbadness
        else:
            expand = self.limits(p)[0]
            exp = math.sqrt(abs(expand - e))
            badness += self.hooks.badness_expansion_factor * exp * badness
            expxtra = 10 * (e - expand) * self.hooks.badness_expansion_cost
            if expxtra > 0.:
                badness += expxtra
            # badness += math.sqrt(parbadness)
            badness += parbadness
        is_header = self.hooks.is_header(p)
        if not isbase and is_header:
            badness += 10
        return badness

    def badness_cmp(self, a, b, pid):
        ''' returns -1 if a is better than b, returns 1 if b better than a.
            a, b = (e, s, badness) for paragraph pid '''
        if b is None:
            return -1
        if a is None:
            return 1
        expand = self.limits(pid)[0]
        ea = abs(a[0] - expand)
        eb = abs(b[0] - expand)
        r = cmp(ea, eb)
        if r != 0:
            return r
        r = cmp(a[2], b[2])
        if r != 0:
            return r
        r = cmp(a[1], b[1])
        return r


# -------------


class GrowList(list):
    """ A list that grows to take any index set, and gives None for one past its end """
    def __setitem__(self, index, value):
        if not isinstance(index, slice):
            self._ensure(index)
        super().__setitem__(index, value)
    def __getitem__(self, index):
        if isinstance(index, slice):
            return [x or None for x in super().__getitem__(index)]
        if index >= len(self):
            return None
        return super().__getitem__(index) or None
    def _ensure(self, index):
        if index >= len(self):
            self.extend([None] * (index - len(self) + 1))


def expansion_limits(view):
    """ Returns (expand, minexp, maxexp) for the body text of a view """
    font_info = view.get("bl_fontR")
    try:
        expand = float(font_info.feats.get('extend', "1"))
    except ValueError:
        expand = 1
    try:
        minexp = float(view.get("s_shrinktextlimit", "95")) / 100 * expand
    except ValueError:
        minexp = 0.95 * expand
    try:
        maxexp = float(view.get("s_maxtextlimit", "105")) / 100 * expand
    except ValueError:
        maxexp = 1.05 * expand
    return (expand, minexp, maxexp)

def make_filler_view(build_params, nid):
    """ The view a filler works with. Made separately so the caller can choose the filler class from it. """
    view = ViewModel(*[getattr(build_params, x) for x in ('prjtree config macrosdir args'.split())])
    view.setup_ini()
    view.setPrjid(build_params.pid, build_params.guid, loadConfig=False, startup=True)
    view.setConfigId(build_params.cfgid)
    view.project.ext = None
    if nid is not None:
        view.project.ext = f"pbuild{nid}"
    return view

class PTXFiller:

    solver_class = TypesetterSolver     # subclasses may use their own solver and hooks
    hooks_class = Hooks

    def __init__(self, build_params, nid, progress_q=None, cpu_q=None, cancel_event=None, view=None):
        super().__init__()
        self.nid = nid
        self.timedout = False
        self.cancel_event = cancel_event    # shared mp.Value set by MultiPrint.cancel()
        self.progress_queue = progress_q
        self.cpu_q = cpu_q
        self.view = view if view is not None else make_filler_view(build_params, nid)
        self.rtl = self.view.get("fcb_textDirection", "") == "rtl"
        self.macrosdir = build_params.scriptsdir
        self.stats = []
        self.justified = {}     # marker -> is it justified

    def clear_book_files(self, bk):
        """ Delete the working files left from a previous run of this book only,
            keeping other books' outputs in the shared worker directory. Without a worker
            (e.g. run from a script), that is the config's own print folder: a print's leftover
            rerun files (.delayed, .picpages, ...) would otherwise change where filling starts. """
        d = self.view.project.printPath(self.view.cfgid)
        if not os.path.exists(d):
            return
        prefixes = [self.view.baseTeXPDFnames([bk])[0]]
        srcname = self.view._workFilename(bk)
        if srcname:
            prefixes.append(os.path.splitext(srcname)[0])
        for f in os.listdir(d):
            fp = os.path.join(d, f)
            if not os.path.isfile(fp) or not any(f.startswith(p) for p in prefixes):
                continue
            for attempt in range(4):
                try:
                    os.unlink(fp)
                    break
                except PermissionError:
                    if attempt < 3:
                        sleep(0.5)
                    else:
                        logger.warning(f"Cannot delete {fp} — file still locked; skipping")
 
    @property
    def cancelled(self):
        return self.cancel_event is not None and bool(self.cancel_event.value)

    def printbk(self, bk, page, progress=True):
        bkc = bookletter(bk)
        consoleprint(bkc+str(page))
        if progress:
            self.hooks.progress(ProgressEvent(bk, None, "page", ""))

    def solve(self, bk, stop=False, restart=False, chapters=None, analyse=False):
        """ Fill the pages of a book, or of a module given by its path. analyse (Analyse Only):
            measure how each paragraph can shrink or grow, keeping the user's own adjustments,
            without filling anything. """
        self.bk = bk        # needed by run()
        # a module's paragraphs are from the books it quotes: their ids say which (adjKey)
        self.module = bk if bk not in bookcodes and os.path.isfile(bk) else None
        if self.module is None and bk not in self.view.getAllBooks().keys():
            return None
        userAdjs = None
        if analyse:
            restart = False
            # Every layout run rewrites the book's AdjList (TeX reads it from the config), so keep
            # the user's own, to be written back with the results however the analysis ends
            adj = self.view.get_adjlist(bk, save=False)
            userAdjs = adj.copy() if adj is not None else None
        self.clear_book_files(bk)
        # suppress peripherals
        oldvals = {}
        for a in """c_inclFrontMatter c_autoToC c_frontmatter c_inclMaps c_useSectIntros c_makeCoverPage
                    c_colophon c_inclBackMatter c_extradvproc c_inclSettingsInPDF c_applyWatermark
                    c_cropmarks c_extractInserts c_printArchive c_quickRun""".split():
            oldvals[a] = self.view.get(a)
            self.view.set(a, False)
        # the whole book unless chapters (first, last) are given: a chapter range for a single
        # book in the view must not apply to every book filled
        first, last = chapters or (1, chaps.get(bk, 200))
        if self.module is not None:
            self.view.moduleFile = Path(self.module, self.view)     # as MultiPrint.solve does for a print
            scope = (("r_book", "module"),)
        else:
            scope = (("r_book", "single"), ("ecb_book", bk), ("t_chapfrom", str(first)), ("t_chapto", str(last)))
        for k,v in (("fcb_pagesPerSpread", 1), ("fcb_outputFormat", "Screen"), ("c_allowUnbalanced", True)) + scope:
            oldvals[k] = self.view.get(k)
            self.view.set(k, v)
        # Don't save pics/styles here: parallel workers share those files and rewriting
        # them races with other workers' XeTeX runs. The GUI saves them before dispatching.
        self.hooks = self.hooks_class(self, None)
        self.job = None
        self.hascash = False
        self.init_adjs = None       # the previous book's, which would be saved under its name
        self.restarting = restart
        #print(f"Filling {bk}")
        if restart:
            adjlist = self.view.get_adjlist(bk, save=False)
            parms = adjlist.get_params()
        else:
            parms = {}
        unlockme()
        self.expand, self.minexp, self.maxexp = expansion_limits(self.view)
        logger.log(15, f"{self.expand=}, {self.minexp=}, {self.maxexp=}")
        try:
            init_layout = self.hooks.run_layout(None, parms, {}, -1, -1, genfiles=True)
        except TimeoutError:
            msg = "Stopped" if self.cancelled else "Timed out"
            self._restoreUserAdjs(userAdjs)
            self.progress(ProgressEvent(bk, 0, "failed", msg=msg))
            self.printbk(bk, "T", progress=False)
            return (False, f"{msg}: {bk} before initial layout")
        self.init_adjs = self.adjs
        # (ok, message): ok is True if filled, False if typeset but not filled, None if it couldn't be typeset
        if init_layout is None:
            self._restoreUserAdjs(userAdjs)
            self.printbk(bk, "!")
            return (None, f"Failed: {bk}")
        #print(f"Init laid out {bk}")
        np = self.parlocs.numPages()
        if np == 0:
            msg = "TeX error - see log" if self.job.res else "No page data"
            logger.warning(f"{bk}: initial layout produced no pages (xetex result {self.job.res}); "
                           f"see {self.job.outfname.replace('.tex', '.log')}")
            self._restoreUserAdjs(userAdjs)
            self.progress(ProgressEvent(bk, 0, "failed", msg=msg))
            self.printbk(bk, "x", progress=False)
            return (None, f"Failed: {bk} {msg}")
        if restart and init_layout.first_failing_page is None:
            self.progress(ProgressEvent(bk, np, "already_filled", total=np))
            self.printbk(bk, "\u2713", progress=False)
            return (True, f"Complete {bk} Already good")
        pids = list(init_layout.paragraph_pages.keys())
        logger.log(15, f"lastwidths={', '.join(f'{p}={self.get_para(p).lastwidth:.2f}' for p in pids if isinstance(p, ParInfo))}")
        solver = self.solver_class(self.hooks, pids, expand=self.expand, minexp=self.minexp, maxexp=self.maxexp)
        state = EngineState(parms if restart else {p: solver.neutral(p) for p in pids}, [], init_layout, self.parlocs, 0)
        self.hooks.basestate = state
        self.hooks.chapters = self.parlocs.chapters
        starttime = time()
        if analyse:
            return self.analyseOnly(bk, solver, state, userAdjs)
        #print(f"Solving {bk}")
        if restart:
            solver.shape_cache, solver.probe_cache = adjlist.get_cache()
        res = solver.solve(state, start_page=-1, stop=stop, restart=restart, book=bk)
        if isinstance(res, HumanFixRequest):
            state = res.state
            page = res.page
        else:
            state = res
            page = state.page
        # The PDF is made from the last XeTeX run, which may have been a probe that was turned
        # down, or that stopped at a chapter: lay out the whole book with what was chosen
        try:
            if not getattr(state, 'wholebook', False):
                self.hooks.run_layout(solver, state.paragraph_params, state.float_anchors, -1, -1)
        except TimeoutError:
            logger.warning(f"{bk}: timed out laying out the whole book at the end")
        #if self.filter_params(state.paragraph_params, solver, page):
        self.createAdjs(state.paragraph_params, solver)
        endtime = time()
        unlockme()
        self.job.pdffile = os.path.join(re.sub(r"\.\./?", "", os.path.dirname(self.job.pdffile)),
                os.path.basename(self.job.pdffile))
        jobadjfile = self.job.pdffile.replace(".pdf", ".adjlist")
        self.createAdjs(state.paragraph_params, solver, file=jobadjfile)
        self.job.xdvtopdf(self.job.outfname, self.job.pdffile)
        if self.cpu_q is not None:
            self.cpu_q.put((os.getpid(), self.job.cpu_seconds))
        logger.log(15, f"shape_cache={solver.shape_cache}")
        if isinstance(res, HumanFixRequest):
            retval = (False, f"{res.message} at {bk} page {res.page} after {endtime-starttime}s")
            self.progress(ProgressEvent(bk, res.page, 'failed', res.message, -1))      # timed out or stopped
            self.printbk(bk, "T", progress=False)
        else:
            retval = (res.failures is None or not len(res.failures),
                    f"Complete {bk}, failures={res.failures}, after {solver.itercount} runs after {endtime-starttime}s")
            msg = f"Failed from {res.failures[0]+1}" if res.failures else _("All done")
            pages = -1 if res.failures else res.numPages()
            self.progress(ProgressEvent(bk, 0, "complete", msg, pages))
            self.printbk(bk, "Y", progress=False)
        if len(self.stats):
            print(f"\n{bk}: mean={statistics.mean(self.stats)}, median={statistics.median(self.stats)}, sd={statistics.stdev(self.stats)}, quantiles={statistics.quantiles(self.stats)}")
        return retval
        
    def _restoreUserAdjs(self, userAdjs):
        """ Analyse Only stopped early: put back the user's AdjList, which the layout runs overwrote """
        if userAdjs is None:
            return
        userAdjs.copy().createAdjlist()     # a copy has no read time, so it is written, not reread

    def analyseOnly(self, bk, solver, state, userAdjs):
        """ Analyse Only: probe sweeps over the whole book, from its unadjusted layout, to find
            for each paragraph the least distorting setting for each line change from -2 to +2
            (written to the AdjList as orig= and m2..p2, for the preview's smart adjustments).
            Nothing is filled: the user's own adjustments are kept, and each becomes the shape
            for the line change it gives, so the preview knows where each paragraph stands. """
        starttime = time()
        self.restarting = False         # deltas are measured from the unadjusted layout: write orig=
        solver.bk = bk
        solver.init_state = state
        solver.numpages = state.numPages()
        solver.baseline_lines = dict(state.layout.paragraph_total_lines)
        pids = solver.paragraph_order
        known = set(pids)
        def fix(pid):       # a polyglot paragraph without a parnum is [1] in the AdjList but [] here
            if pid not in known and pid.endswith("[1]") and pid[:-3] + "[]" in known:
                return pid[:-3] + "[]"
            return pid
        own = {} if userAdjs is None else {fix(k): v for k, v in userAdjs.get_params().items()}
        own = {k: v for k, v in own.items() if k in known and v != solver.neutral(k)}
        params = {p: solver.neutral(p) for p in pids}
        params.update(own)
        # Only paragraphs without a row of their own get one written: rewriting a row (setval)
        # would lose its marker, comment and other values
        inFile = set() if userAdjs is None else {p for p in pids if userAdjs.find(*self.adjKey(p))[1]}
        newRows = {p: v for p, v in params.items() if p not in inFile}
        msg = None
        try:
            solver.collect_probes(state.layout, pids, dict(state.paragraph_params), isbase=True, page=-1)
            solver.initial_probes(state, -1, solver.numpages + 2, fine=True)
            # lay out with the user's own settings (the AdjList TeX reads is now theirs again)
            if userAdjs is not None:
                self.init_adjs = userAdjs.copy()
            layout = self.hooks.run_layout(solver, newRows, state.float_anchors, -1, -1)
            if layout is None:
                msg = "Failed"
            elif own:
                solver.collect_probes(layout, list(own), params, force=set(own))
        except TimeoutError:
            msg = "Stopped" if self.cancelled else "Timed out"
        if userAdjs is not None:
            self.init_adjs = userAdjs.copy()
        self.createAdjs(newRows, solver)    # the user's AdjList, plus orig= and the shapes found
        unlockme()
        if self.cpu_q is not None and self.job is not None:
            self.cpu_q.put((os.getpid(), self.job.cpu_seconds))
        if msg is not None:
            self.progress(ProgressEvent(bk, 0, "failed", msg, -1))
            self.printbk(bk, "T", progress=False)
            return (False, f"{msg}: analysing {bk} after {time()-starttime:.0f}s")
        self.job.pdffile = os.path.join(re.sub(r"\.\./?", "", os.path.dirname(self.job.pdffile)),
                os.path.basename(self.job.pdffile))
        self.createAdjs(newRows, solver, file=self.job.pdffile.replace(".pdf", ".adjlist"))
        self.job.xdvtopdf(self.job.outfname, self.job.pdffile)
        changeable = sum(1 for p in pids if any((p, d) in solver.shape_cache for d in (-2, -1, 1, 2)))
        self.progress(ProgressEvent(bk, changeable, "analysed", str(len(pids)), state.numPages()))
        self.printbk(bk, "A", progress=False)
        return (True, f"Analysed {bk}: {changeable} of {len(pids)} paragraphs can change, "
                      f"in {time()-starttime:.0f}s")

    def adjKey(self, s):
        """ (book, c.v, para) of a paragraph id as its AdjList row has it """
        (r, para) = self.pidkey(s)
        if r[1] == 0 and r[5]:
            key = f"{r[5]}"
        else:
            key = f"{r[1]}.{r[2]}{r[5]}"
        para = para or 1        # a paragraph TeX didn't number is the first, k.word ones too
        # In a module, each paragraph is from the book its id names (MOD for the module's own)
        m = re.match(r"^(\d\D\D|\D{3})(?=[A-Z]?\d)", s) if getattr(self, 'module', None) else None
        bk = m.group(1) if m else ("MOD" if getattr(self, 'module', None) else self.bk)
        return bk + r[3], key, para       # r[3] is the polyglot column letter, if any

    def createAdjs(self, parparms, solver, lastchap=0, file=None):
        mkkey = self.adjKey
        def getchap(key):
            c, _d = key.split('.', 1) if '.' in key else (key, None)
            try:
                c = int(c)
            except ValueError:
                c = 0
            return c
        tname = self.view.getLocalTriggerFilename(self.bk)
        fname = self.view.getAdjListFilename(self.bk)
        adjfname = os.path.join(self.view.project.srcPath(self.view.cfgid), "AdjLists", fname)
        if getattr(self, 'init_adjs', None) is None:
            self.adjs = AdjList(round(self.expand*100), round(self.minexp*100), round(self.maxexp*100), fname=adjfname, gtk=None)
            doappend = True
        else:
            self.adjs = self.init_adjs.copy()
            doappend = False
        if doappend is False and getattr(self, 'restarting', False):
            # On a restart the copy has every row the run started with. A paragraph the solver
            # has let go of (from the first failing page on) is neutral as far as it knows: so
            # it must be laid out that way, not with the stretch it had before.
            self.adjs.resetAllBut([mkkey(s) for s in parparms], round(self.expand*100))
        logger.log(12, f"{self.bk}: {parparms=}")
        for s, p in parparms.items():
            bk, key, para = mkkey(s)
            c = getchap(key)
            if lastchap == 0 or lastchap > int(c):
                self.adjs.setval(bk, key, para, p[1], None, expand=round(p[0]*100), append=doappend)
        self.adjs.sort()
        if solver is not None:
            for s in solver.paragraph_order:
                bk, key, para = mkkey(s)
                c = getchap(key)
                if lastchap != 0 and lastchap <= int(c):
                    break
                hasshapes = any((s, a) in solver.shape_cache for a in range(-2, 3))
                # The unadjusted line count, against which the deltas are measured. On a restart
                # the first layout already has adjustments in it, so keep what the full fill found.
                orig = solver.baseline_lines.get(s)
                if not getattr(self, 'restarting', False):
                    self.adjs.setdb(f"{bk} {key}[{para}]", "base", None, insert=False)     # the earlier name
                    self.adjs.setdb(f"{bk} {key}[{para}]", "orig", None if orig is None else str(orig), insert=False)
                for a in range(-2, 3):
                    keyv = f"{'p' if a >= 0 else 'm'}{abs(a)}"
                    if a == 0 and s in solver.forced_delta:
                        v = None
                        self.adjs.setdb(f"{bk} {key}[{para}]", keyv, None, insert=False)
                    elif (s, a) in solver.shape_cache:
                        e, t, badness = solver.shape_cache[(s, a)]
                        if badness is None or ((e, t) == solver.neutral(s) and not hasshapes):
                            v = None
                        else:
                            v = f"{round(e*100)}{t:+d}@" + f"{badness:.3f}".rstrip("0").rstrip(".")
                    else:
                        v = None
                    if v is not None:
                        self.adjs.setdb(f"{bk} {key}[{para}]", keyv, v)
                    elif not getattr(self, 'restarting', False):
                        # orig= was just rewritten: a shape left from an earlier run doesn't belong with it
                        self.adjs.setdb(f"{bk} {key}[{para}]", keyv, None, insert=False)
        self.adjs.createAdjlist(fname=file)
        if file is None:
            tname = self.view.getLocalTriggerFilename(self.bk)
            tpath = os.path.join(self.view.project.printPath(self.view.cfgid), tname)
            self.adjs.createTriggerlist(fname=tpath)

    def run_layout(self, solver, parparms, floats, lastpage, genfiles=False, prompt="."):
        if self.timedout or self.cancelled:
            raise TimeoutError()
        # a module has no chapters of its own to stop at: it is always laid out whole
        if getattr(self, 'parlocs', None) is None or getattr(self, 'module', None) or self.hooks.covers_book(lastpage):
            stopchap = 0
        else:
            stopchap = self.hooks.chap_from_page(lastpage) + 1
        self.view.set("s_stopat", stopchap)
        logging.log(15, f"{stopchap=}")
        self.createAdjs(parparms, solver, lastchap=stopchap)
        if self.job is None:
            self.job = RunJob(self.view, self.view.scriptsdir, self.macrosdir, self.view.args)
            self.job.norun = True
            self.job.nopdf = True
            self.job.notracing = True
            self.job.silent = True
            self.job.stopcheck = lambda: self.timedout or self.cancelled
            self.job.doit(noview=True, noaction=not genfiles)
            self.job.maxRuns = 0

        if floats is not None and len(floats):
            piclist = self.view.picinfos.copy()
            for k, v in floats.items():
                key = re.sub(r"-preverse$", "", k)
                if v.ref is not None:
                    p = piclist.pop(key)
                    piclist[v.ref] = p
                if v.col is not None:
                    p = piclist.get(key, None)
                    if p is None:
                        continue
                    pos = p['pgpos']
                    if v.col == 2:
                        pos = pos[0] + "r" if pos in ("tl", "bl") else pos
                    elif v.col == 1:
                        pos = pos[0] + "l" if pos in ("tr", "br") else pos
                    p['pgpos'] = pos
            self.job.piclist = piclist
        else:
            self.job.piclist = None

        if getattr(self.job, 'outfname', None) is None:
            # e.g. a polyglot book that one of its projects doesn't have (the job said which)
            raise FileNotFoundError(f"Nothing to typeset for {' '.join(self.view.getBooks())}:"
                                    " is a book missing from one of the projects?")
        self.job.run_xetex(self.job.outfname, self.job.pdffile)
        if self.cpu_q is not None:
            self.cpu_q.put((os.getpid(), self.job.cpu_seconds))
        parlocsfile = self.job.outfname.replace(".tex", ".parlocs")
        self.parlocs = Paragraphs()
        self.parlocs.readParlocs(parlocsfile, self.rtl)
        # keep the page->chapter map current: exact up to the cut, old entries shifted past it
        new = self.parlocs.chapters
        old = getattr(self.hooks, 'chapters', None)
        if stopchap == 0 or not old:
            self.hooks.chapters = list(new)
        else:
            n = min(len(new), stopchap)
            shift = new[n-1] - old[n-1] if n - 1 < len(old) else 0
            self.hooks.chapters = list(new[:n]) + [max(new[n-1], c + shift) for c in old[n:]]
        self.pidmap = {p.pid(): i for i, p in enumerate(self.parlocs) if isinstance(p, ParInfo)}
        self.badnesses = {p.pid(): p.badness for p in self.parlocs if isinstance(p, ParInfo)}
        statusfile = self.job.outfname.replace(".tex", ".status")
        self.parsestatus(statusfile)
        consoleprint(prompt)
        return self.job.res

    def progress(self, pEvent):
        if self.progress_queue is None:
            return
        if not pEvent.total and getattr(self, 'parlocs', None) is not None:
            pEvent.total = self.parlocs.numPages()
        self.progress_queue.put(pEvent)

    def get_pidmap(self):
        res = {}
        seen = {}   # (page, col) -> True once a paragraph has started that column
        col2_first = GrowList()
        for p in self.parlocs:
            if not isinstance(p, ParInfo):
                continue
            pid = p.pid()
            cols_on_page = {}
            for r in p.rects:
                cols_on_page.setdefault(r.pagenum - 1, set()).add(r.col)
            for r in p.rects:
                page = r.pagenum - 1
                c = res.setdefault(pid, {}).get(page, 0)
                bit = 0
                key = (page, r.col)
                if key not in seen:
                    seen[key] = True
                    is_straddle_continuation = (r.col > 0 and (r.col - 1) in cols_on_page[page])
                    if not is_straddle_continuation:
                        bit = 4
                        if r.col == 1:
                            col2_first[page] = pid
                res[pid][page] = c | (r.col + 1) | bit
        return res, col2_first

    def get_page_first_pid(self, page, col=None, state=None):
        plocs = self.parlocs if state is None else state.parlocs
        res = 0
        for p, r in plocs.getParas(page+1):
            if col is None or r.col == col:
                return p.pid()
        return None

    def pidkey(self, pid):
        m = re.match(r"^(.*?)(?:\[(.*?)\])?$", pid)
        s = m.group(1)
        if s.startswith("k."):
            s = "k." + re.sub(r"[^a-zA-Z0-9]", "", s[2:])
        try:
            c = int(m.group(2) or 0)
        except ValueError:
            c = 0
        return (refSort(s), c)

    def get_plines(self):
        plines = {p.pid(): p.lines for p in self.parlocs if isinstance(p, ParInfo)}
        return plines

    def get_para_ind(self, pid, state=None):
        if state is not None:
            parlocs = state.parlocs
            pidmap = {p.pid(): i for i, p in enumerate(parlocs) if isinstance(p, ParInfo)}
        else:
            parlocs = self.parlocs
            pidmap = self.pidmap
        pindex = pidmap.get(pid, None)
        return pindex

    def get_para(self, pid, state=None):
        pindex = self.get_para_ind(pid, state=state)
        parlocs = self.parlocs if state is None else state.parlocs
        if pindex is not None and pindex < len(parlocs):
            return parlocs[pindex]
        return None

    def get_previous(self, pid):
        """ The paragraph before pid, or None """
        return self._neighbour(pid, -1)

    def get_next(self, pid):
        """ The paragraph after pid, or None """
        return self._neighbour(pid, 1)

    def _neighbour(self, pid, step):
        pindex = self.pidmap.get(pid)
        if pindex is None:
            return None
        pindex += step
        while 0 <= pindex < len(self.parlocs):
            p = self.parlocs[pindex]
            if isinstance(p, ParInfo):
                return p.pid()
            pindex += step
        return None

    def get_paragraph_start_page(self, pid):
        p = self.get_para(pid)
        if p is None:
            return 1000000
        return min([r.pagenum for r in p.rects]) - 1

    def get_paragraph_end_page(self, pid):
        p = self.get_para(pid)
        if p is None:
            return 1000000
        return max([r.pagenum for r in p.rects]) - 1

    def get_lines_para_page(self, pid, page, state=None):
        p = self.get_para(pid, state=state)
        if p is None:
            return 0
        res = 0
        for r in p.rects:
            if r.pagenum == page + 1:
                res += r.lines
        return res

    def isheader_column_start(self, pid):
        pi = self.get_para_ind(pid)
        if pi < len(self.parlocs):
            p = self.parlocs[pi]
            pnum = p.rects[0].pagenum
            first= self.parlocs[self.parlocs.pindex[pnum]]
            if isinstance(first, ParInfo) and first.pid() == pid:
                return self.isheader(p.mrk)
        return False

    def pid_isheader(self, pid):
        pind = self.get_para_ind(pid)
        if pind is not None and pind < len(self.parlocs):
            p = self.parlocs[pind]
            return self.isheader(p.mrk)
        return False

    def pid_isjustified(self, pid):
        if not self.view.get("c_justify"):
            return False        # \JustifyParsfalse: TeX rags every paragraph, whatever its style says
        pind = self.get_para_ind(pid)
        if pind is None or pind >= len(self.parlocs):
            return True
        mrk = self.parlocs[pind].mrk
        res = self.justified.get(mrk)
        if res is None:
            just = self.view.styleEditor.getval(mrk, 'justification', None, includebase=True)
            res = just is None or just.lower() == 'justified'
            self.justified[mrk] = res
        return res

    def isheader(self, mrk):
        return Grammar.marker_categories.get(mrk, '') in ("sectionpara", "title")

    def parsestatus(self, fname):
        self.underfills = GrowList()
        for (pnum, col, avail, used, baseline) in readUnderfills(fname):
            if pnum <= 0:       # roman numbered (negative) pages are not filled
                continue
            pnum = self.parlocs.pnums.get(pnum, pnum) - 1
            side = 0 if col == "A" else 1
            lines = int((avail - used) / baseline + 0.4)
            if lines > 5:
                logger.log(15, f"{pnum=}, {col=}, {avail=}, {used=}, {baseline=}, {lines=}")
            v = self.underfills[pnum]
            if side:
                if isinstance(v, list) and len(v) == 1:
                    v = v + [lines]
                elif isinstance(v, int):
                    v = [v] + [lines]
                else:
                    v = [0, lines]
            elif isinstance(v, list):
                    v[0] = lines
            else:
                    v = [lines]
            self.underfills[pnum] = v
            logger.log(15, f"{pnum=} {self.underfills[pnum]}")

    def read_badnesses(self):
        from ptxprint.xdv.spacing_oddities import SpacingOddities
        xdvname = self.job.outfname.replace(".tex", ".xdv")
        xdvreader = SpacingOddities(xdvname, parent=self.parlocs,
                                    fontsize=float(self.view.get("s_fontsize", 1)))
        for (opcode, data) in xdvreader.parse():
            pass
        self.parlocs.getnbadspaces()

    def filter_params(self, params, solver, page):
        if page is None:
            page = -1
        res = False
        lastp = 0
        for pid, (e, s) in list(params.items()):
            p = self.get_paragraph_end_page(pid) or lastp
            lastp = p
            if p <= page:
                continue
            params[pid] = (self.expand, 0)
            res = True
        return res

    def analyse_bw(self, testfn, page, trackp=False):
        xdvname = self.job.outfname.replace(".tex", ".xdv")
        # from the page before: a paragraph carried over onto the page is measured whole
        xdv = XdvSpaceMeasure(xdvname, self.parlocs, testfn=testfn, page=max(page - 1, 0), trackp=trackp)
        for (opcode, data) in xdv.parse():
            pass
        

