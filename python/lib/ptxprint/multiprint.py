import os, re, argparse
import logging
import time
import traceback
from configparser import ConfigParser
from dataclasses import dataclass
from typing import Union, Any, Optional
from concurrent.futures import ProcessPoolExecutor, Future, as_completed
from concurrent.futures import wait as wait_futures
import multiprocessing as mp
import threading, queue, psutil
from ptxprint.page_filler import PTXFiller, make_filler_view
from ptxprint.poly_filler import PolyFiller
from ptxprint.project import ProjectList
from ptxprint.utils import BuildParams, ProgressEvent, f_, appdirs, Path
from ptxprint.view import ViewModel
from ptxprint.runjob import RunJob, unlockme
from ptxprint.font import cachepath
from usfmtc.reference import chaps, RefList

logger = logging.getLogger(__name__)


def printSetup(view, args):
    """ Sets a publication's variables (from its row in the publications list) on the view that prints it.
        It is the setupfn for MultiPrint, so it must stay a module global for worker processes to find. """
    for k, v in args.items():
        if k.startswith("__"):
            continue
        view.setvar(k, v)


class ViewPrinter:
    """Printer wrapper for view-based rendering jobs, mirroring PTXFiller's interface."""
    def __init__(self, build_params, nid: str, progress_q=None, cpu_q=None, cancel_event=None):
        self.build_params = build_params
        self.nid = nid
        self.progress_q = progress_q
        self.cpu_q = cpu_q
        self.cancel_event = cancel_event    # shared mp.Value set by MultiPrint.cancel()
        self.timedout = False

        self.view = ViewModel(
            build_params.prjtree,
            build_params.config,
            build_params.scriptsdir,
            build_params.args
        )
        self.view.setup_ini()
        self.view.setPrjid(build_params.pid, build_params.guid, loadConfig=False, startup=True)
        self.view.setConfigId(build_params.cfgid)
        self.rtl = self.view.get("fcb_textDirection", "") == "rtl"
        self.macrosdir = build_params.scriptsdir
        self.view.project.ext = None
        if nid is not None:
            self.view.project.ext = f"pbuild{nid}"
            d = self.view.project.printPath(self.view.cfgid)
            if os.path.exists(d):
                import time as _time
                for f in os.listdir(d):
                    fp = os.path.join(d, f)
                    if not os.path.isfile(fp):
                        continue
                    for attempt in range(4):
                        try:
                            os.unlink(fp)
                            break
                        except PermissionError:
                            if attempt < 3:
                                _time.sleep(0.5)
                            else:
                                logger.warning(f"Cannot delete {fp} — file still locked; skipping")

    @property
    def cancelled(self):
        return self.cancel_event is not None and bool(self.cancel_event.value)

    def solve(self, books: RefList|str, cfgid_override: Optional[str] = None):
        if isinstance(books, str):
            self.view.moduleFile = Path(books, self.view)     # the view prints it, not this
            self.view.set("r_book", "module")
        else:
            self.view.set("ecb_booklist", str(books))
            self.view.set("r_book", "multiple")
        for bk in self.view.getBooks():
            adj = self.view.get_adjlist(bk, save=False)
            if adj is not None:
                adj.createTriggerlist()

        runjob = RunJob(
            self.view,
            self.build_params.scriptsdir,
            self.build_params.macrosdir,
            self.build_params.args
        )
        runjob.nothreads = True
        runjob.silent = True
        runjob.stopcheck = lambda: self.timedout or self.cancelled
        if self.build_params.pubid:
            bks = self.build_params.pubid
        elif isinstance(books, str):
            bks = re.sub(r"^(.*/)?(.*?)(\.[^.]*)?$", r"\2", books.replace(" ", "_"))     # the module's name
        else:
            bks = books.first.book + (("-"+books.last.book) if books.first.book != books.last.book else "")
        runjob.outfname = f"{self.build_params.pid}_{self.build_params.cfgid}_{bks}_ptxp.tex"
        runjob.pdffile = os.path.join(self.view.project.printPath(self.build_params.cfgid),
                               '..', '..', runjob.outfname[:-4]) + ".pdf"
        res = runjob.doit(noview=True, noaction=False)
        if self.build_params.resultfn is not None:
            res = self.build_params.resultfn(self.view)
        return res


@dataclass
class Job:
    action: str                       # 'fill' or 'print'
    books: list[str]                  # List of book IDs
    build_params: BuildParams         # BuildParams object
    log_config: Optional[dict] = None
    stop: bool = False
    cfgid: Optional[str] = None
    chapters: Optional[tuple] = None  # fill: (first, last) chapter, else the whole book


class GLibCompatQueue:
    """A progress queue safe to share with worker processes on Windows.

    Workers (child processes) call put() which writes to the inner mp.Queue.
    mp.Queue is picklable, so Worker instances can be spawned on Windows.

    The main process polls for events using get_nowait(), called periodically
    by a GLib.timeout_add callback — no socket pair or relay thread needed.

    The GLibCompatQueue itself is NOT pickled into workers — only the inner
    mp.Queue is passed (see __getstate__ / __setstate__).
    """

    def __init__(self, ctx=None):
        if ctx is None:
            ctx = mp
        self._mp_queue = ctx.Queue()

    def put(self, item):
        """Called by worker processes (or main process for single-book jobs)."""
        self._mp_queue.put(item)

    def get_nowait(self):
        """Return the next item without blocking, or raise queue.Empty."""
        return self._mp_queue.get_nowait()

    def close(self):
        try:
            self._mp_queue.close()
            self._mp_queue.join_thread()
        except Exception:
            pass

    def join_thread(self):
        pass

    def clear(self):
        try:
            while True:
                self._mp_queue.get_nowait()
        except (queue.Empty, ValueError):
            pass

    # --- Pickling support ---
    # When Worker (mp.Process) is pickled for spawning on Windows, only the
    # inner mp.Queue crosses the process boundary.
    def __getstate__(self):
        return {'_mp_queue': self._mp_queue}

    def __setstate__(self, state):
        # In the child process: only restore put() capability via _mp_queue.
        self._mp_queue = state['_mp_queue']


class WorkerContext:
    """Manages worker lifecycle, cached printer instance, and job watchdog execution."""
    def __init__(self, nid: str, progress_q, cpu_q, cancel_event):
        self.nid = nid
        self.progress_q = progress_q
        self.cpu_q = cpu_q
        self.cancel_event = cancel_event

        self.last_job: Optional[Job] = None
        self.current_printer: Optional[Union[PTXFiller, ViewPrinter]] = None

    def matches_last_job(self, new_job: Job) -> bool:
        """Determines if the cached printer instance can be reused for the incoming job."""
        if self.last_job is None or self.current_printer is None:
            return False
        return (
            self.last_job.action == new_job.action and
            self.last_job.build_params == new_job.build_params and
            self.last_job.cfgid == new_job.cfgid
        )

    def get_printer(self, job: Job):
        """Returns the active printer, creating a new instance if job configuration changed."""
        if not self.matches_last_job(job):
            # A spawned worker has its own font cache, without main's -f font directories
            args = job.build_params.args
            for p in (getattr(args, 'fontpath', None) or []):
                if os.path.exists(p):
                    cachepath(p, nofclist=getattr(args, 'nofontcache', False))
            if job.action == 'fill':
                view = make_filler_view(job.build_params, self.nid)
                fillerClass = PolyFiller if view.get("c_diglot") else PTXFiller
                self.current_printer = fillerClass(job.build_params, self.nid, progress_q=self.progress_q,
                                                 cpu_q=self.cpu_q, cancel_event=self.cancel_event, view=view)
                logging.debug(f"{self.current_printer=}")
            elif job.action == 'print':
                self.current_printer = ViewPrinter(job.build_params, self.nid, progress_q=self.progress_q,
                                                   cpu_q=self.cpu_q, cancel_event=self.cancel_event)
            else:
                raise ValueError(f"Unknown job action: {job.action}")
            self.last_job = job
        else:
            logging.debug("new job matches old job, using that")
        # always set up the view even if same as before
        if job.action == 'print' and job.build_params.setupfn is not None:
            job.build_params.setupfn(self.current_printer.view, job.build_params.setupargs)

        return self.current_printer

    def setup_logger(self, build_params, log_config, target_id: str):
        if not log_config or build_params.loglevel is None:
            return
        ext = f"pbuild{self.nid}" if self.nid is not None else None
        project = build_params.prjtree.findProject(build_params.pid)
        log_dir = project.printPath(build_params.cfgid, ext=ext)
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"ptxprint_{target_id}.log")

        logging.basicConfig(
            filename=log_file, filemode="w", encoding="utf-8",
            force=True, **log_config
        )
        logging.info(f"Opened log file {time.asctime()}")

    def execute_job(self, job: Job):
        """Unified execution handler with shared watchdog timer and logger setup."""
        if job.action == 'fill':
            target_id = job.books[0]
        elif isinstance(job.books, str):        # a module
            target_id = job.books
        else:
            target_id = "_".join([job.books.first.book, job.books.last.book])

        logging.debug(f"Executing for {target_id}")
        if self.cancel_event and self.cancel_event.value:
            if self.progress_q:
                self.progress_q.put(ProgressEvent(target_id, 0, "failed", msg="Stopped"))
            return (target_id, self.nid, False, "Cancelled")

        if job.log_config:
            self.setup_logger(job.build_params, job.log_config, target_id)

        printer = self.get_printer(job)
        printer.timedout = False

        # Shared Watchdog Timer for both Fill and Print jobs
        watchdog = None
        # 0 (what BuildParams has unless told) is no limit, not a limit of no time at all: that
        # stopped XeTeX after its first second, so only the shortest publications ever printed
        if job.build_params.timeout:
            def trigger_timeout():
                logging.debug("Timeout triggered")
                printer.timedout = True
            watchdog = threading.Timer(job.build_params.timeout, trigger_timeout)
            watchdog.start()
        logging.debug(f"{printer=}, {watchdog=}")

        try:
            if job.action == 'fill':
                logging.debug(f"Actioning fill for {target_id}")
                res = printer.solve(
                    target_id,
                    stop=job.stop,
                    restart=job.build_params.args.restart,
                    chapters=job.chapters,
                    analyse=getattr(job.build_params.args, 'analyse', False)
                )
            else:
                res = printer.solve(job.books)
        except Exception as e:
            # a job that failed half way leaves the job lock taken: in a reused worker every
            # later job would then return at once, doing nothing and saying nothing
            unlockme()
            print(f"Exception {target_id}: {e}")
            logging.warning(f"Unhandled error during {job.action} for {target_id}: {e}\n"
                         f"{f_('Traceback: ')}{traceback.format_exc()}")
            if watchdog:
                watchdog.cancel()
            if self.progress_q:
                self.progress_q.put(ProgressEvent(target_id, 0, "failed", msg=f"Internal error: {e}"))
            raise
            return (target_id, self.nid, False, str(e))

        if watchdog:
            watchdog.cancel()

        if res is None and job.action == 'fill':
            return (target_id, self.nid, f"{target_id} does not exist")

        logging.info(f"Finished {job.action} for {target_id} at {time.asctime()}")
        return (target_id, self.nid, *res) if isinstance(res, tuple) else (target_id, self.nid, res)


_worker_ctx: Optional[WorkerContext] = None

_slotfile = None

def _claimSlot():
    """ The lowest worker number no other worker (in any PTXprint) is using, so that a worker's
        pbuild folder is reused rather than a new one made, and is never shared. The lock lasts as
        long as this process does and is freed by the OS however the process ends. """
    global _slotfile
    if _slotfile is not None:
        return _slotfile[1]
    d = os.path.join(appdirs.user_cache_dir("ptxprint", "SIL"), "workers")
    os.makedirs(d, exist_ok=True)
    n = 1
    while True:
        f = open(os.path.join(d, f"slot{n}.lock"), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            n += 1
            continue
        _slotfile = (f, f"Worker{n}")
        return _slotfile[1]

def _init_worker(progress_q, cpu_q, cancel_event):
    global _worker_ctx
    nid = _claimSlot()
    _worker_ctx = WorkerContext(nid, progress_q, cpu_q, cancel_event)

def _worker_dispatch(job: Job):
    global _worker_ctx
    logging.debug(f"{_worker_ctx=}, {job=}")
    return _worker_ctx.execute_job(job)


class MultiPrint:
    """Multiprocessing scheduler managing job dispatching across worker processes."""

    def __init__(self, numproc: Optional[int] = None, progress: bool = False):
        self.ctx = mp.get_context('spawn')
        self.numproc = numproc or max(1, mp.cpu_count() - 2)
        # one job at a time in this process only from the command line: the GUI (progress) needs
        # its own thread free, and Stop and the progress dialog only work with a worker process
        self.inprocess = self.numproc == 1 and not progress
        self.progress_q = GLibCompatQueue(self.ctx) if progress else None
        self.cpu_q = GLibCompatQueue(self.ctx)
        self.cancel_event = self.ctx.Value('b', False)

        self.executor: Optional[ProcessPoolExecutor] = None
        self.pending_futures: dict[Future, Job] = {}
        self.prev_cpu_times = {}

    def start(self):
        """Start the worker pool."""
        if self.inprocess:
            _init_worker(self.progress_q, self.cpu_q, self.cancel_event)
            return
        self.cancel_event.value = False
        self.executor = ProcessPoolExecutor(
            mp_context=self.ctx,
            max_workers=self.numproc,
            initializer=_init_worker,
            initargs=(self.progress_q, self.cpu_q, self.cancel_event)
        )

    def _dispatch_job(self, job: Job):
        if self.inprocess:
            fut = Future()
            cwd = os.getcwd()
            try:
                fut.set_result(_worker_dispatch(job))
            except Exception as e:      # as a worker process would: don't stop the other books
                fut.set_exception(e)
            finally:
                os.chdir(cwd)           # the job works in its own folder
            self.pending_futures[fut] = job
        else:
            if not self.executor:
                self.start()
            fut = self.executor.submit(_worker_dispatch, job)
            self.pending_futures[fut] = job
        return fut

    def submit_fill_jobs(self, books: list[str], build_params: BuildParams, log_config: Optional[dict] = None, stop: bool = False,
                         chapters: Optional[dict] = None):
        """Enqueues fill jobs (sorted longest-first) in non-blocking fashion.
           chapters: {book: (first, last)} to fill only those chapters of a book."""
        if not self.executor:
            self.start()
        if self.cancel_event is not None:
            self.cancel_event.value = False

        sorted_books = sorted(books, key=lambda bk: chaps.get(bk, 0), reverse=True)

        logging.debug(f"adding fill for {books}, {build_params=}")
        for bk in sorted_books:
            job = Job(action='fill', books=[bk], build_params=build_params, log_config=log_config, stop=stop,
                      chapters=(chapters or {}).get(bk))
            self._dispatch_job(job)

    def submit_print_job(self, books: RefList|str, build_params: BuildParams, log_config: Optional[dict] = None) -> Future:
        """Enqueues a print job and returns the Future handle immediately."""
        if not self.executor:
            self.start()

        job = Job(action='print', books=books, build_params=build_params, log_config=log_config)
        return self._dispatch_job(job)

    def is_finished(self) -> bool:
        """Non-blocking check to determine if all submitted futures are complete."""
        if not self.pending_futures:
            return True
        return all(fut.done() for fut in self.pending_futures)

    def get_results(self) -> list:
        """Collects results from completed futures and clears pending tasks."""
        if not self.is_finished():
            return []

        results = []
        for future, job in list(self.pending_futures.items()):
            try:
                results.append(future.result())
            except Exception as exc:
                logging.warning(f"Job failed for {job.books}: {exc}\n{traceback.format_exc()}")
                bks = str(job.books)
                results.append((bks, None, False, str(exc)))

        self.pending_futures.clear()
        return results

    def start_clock(self):
        self.time = time.time()
        self.prev_cpu_times = {}
        self.total_gops = 0.
        self.totalCpuSecs = 0.      # processor time used by all the workers added together

    def sample_usage(self):
        freq = psutil.cpu_freq()
        current_ghz = (freq.current / 1000.0) if (freq and freq.current) else 3.0
        processes = getattr(self.executor, '_processes', {})
        tick_cpu_seconds = 0.0
        for pid, proc in list(processes.items()):
            if proc.is_alive():
                try:
                    p = psutil.Process(pid)
                    t = p.cpu_times()
                    total_proc_cpu = t.user + t.system

                    if pid in self.prev_cpu_times:
                        cpu_delta = max(0.0, total_proc_cpu - self.prev_cpu_times[pid])
                        tick_cpu_seconds += cpu_delta

                    self.prev_cpu_times[pid] = total_proc_cpu
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        while True:
            try:
                pid, child_cpu = self.cpu_q.get_nowait()
            except queue.Empty:
                break
            tick_cpu_seconds += child_cpu
        self.total_gops += tick_cpu_seconds * current_ghz
        self.totalCpuSecs += tick_cpu_seconds
        return self.total_gops

    def wait(self, timeout:Optional[float] = None) -> list:
        """ Blocks until all jobs finish (or timeout occurs) and returns results. """
        if self.pending_futures:
            wait_futures(self.pending_futures.keys(), timeout=timeout)
        return self.get_results()

    def cancel(self):
        if self.cancel_event is not None:
            self.cancel_event.value = True

    def teardown(self):
        if self.pending_futures:
            for fut in self.pending_futures.keys():
                fut.cancel()
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None
        if self.progress_q:
            self.progress_q.close()
            self.progress_q = None

    def terminate(self):
        """
        Hard stop: Forcefully terminates all worker processes immediately,
        cancels remaining futures, and cleans up queues.
        """
        if self.cancel_event is not None:
            self.cancel_event.value = True

        if self.executor is not None:
            processes = getattr(self.executor, '_processes', {})
            for pid, process in list(processes.items()):
                if process.is_alive():
                    try:        # its xetex and other children first, or they run on
                        for child in psutil.Process(pid).children(recursive=True):
                            child.kill()
                    except psutil.Error:
                        pass
                    process.terminate()  # Sends SIGTERM to kill worker immediately
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None

        self.pending_futures.clear()
        if self.progress_q:
            try:
                self.progress_q.close()
            except Exception:
                pass
            self.progress_q = None
