
import pytest, os, time

@pytest.fixture(scope="session")
def updatedata(pytestconfig):
    return pytestconfig.option.update

@pytest.fixture(scope="session")
def logging(pytestconfig):
    return pytestconfig.option.logging

@pytest.fixture(scope="session")
def starttime(pytestconfig):
    return time.time()

# Command line options are in ../conftest.py, so they work from the repo root too.

def pytest_generate_tests(metafunc):
    jobs = []
    basedir = metafunc.config.getoption("dir")
    if basedir is None:
        basedir = os.path.join(os.path.dirname(__file__), 'projects')
    for b in os.listdir(basedir):
        bbase = os.path.join(basedir, b, "shared", "ptxprint")
        if b.startswith(".") or not os.path.exists(bbase):
            continue
        for c in os.listdir(bbase):
            if c.startswith(".") or c.startswith("_"):
                continue
            if c == "ptxprint.cfg":
                c = None
            elif not os.path.exists(os.path.join(bbase, c, "ptxprint.cfg")):
                continue
            sdir = os.path.join(basedir, '..', 'standards', b)
            # the largest matching standard, not a small _cover.pdf that may be listed first
            size = max((os.stat(os.path.join(sdir, sfile)).st_size for sfile in os.listdir(sdir)
                            if sfile.startswith(f"{b}_{c}_")), default=0)
            jobs.append((b, c, size))
    # print("generating tests", basedir, jobs)
    # A config with a standard PDF over 0.9MB is slow
    jobs = [pytest.param(*j[:2], marks=pytest.mark.slow) if j[2] > 900000 else j[:2]
                for j in sorted(jobs, key=lambda x:(-x[2], x[0], x[1]))]
    if "projectsdir" in metafunc.fixturenames:
        metafunc.parametrize("projectsdir", [basedir], scope="module")
    if len(jobs) and "project" in metafunc.fixturenames:
        metafunc.parametrize(("project", "config"), jobs, scope="module")

def pytest_configure(config):
    config.addinivalue_line("markers", "slow: slow test, only run with --slow")

DURATIONS_KEY = "ptxprint/durations"

# Test files to start first when there are no recorded times (e.g. a first run).
# Files not listed follow, in pytest's usual (alphabetical) order.
FILEORDER = ["test_projects.py"]

def _fileorder(item):
    name = item.path.name
    return FILEORDER.index(name) if name in FILEORDER else len(FILEORDER)

def _longest_first(config, items):
    """ Start the tests that took longest last time first, so that parallel (xdist) workers
        stay busy to the end instead of finishing on a long tail of one or two slow tests.
        Tests with no recorded time come after the timed ones, in FILEORDER. """
    items.sort(key=_fileorder)
    cache = getattr(config, "cache", None)
    if cache is None:
        return
    durations = cache.get(DURATIONS_KEY, {})
    if not durations:
        return
    items.sort(key=lambda item: -durations.get(item.nodeid, 0.))

QUICKTIME = 2.    # seconds: the limit for --quick

def _maxtime(config):
    """ How long (s) a test may have taken last time and still run; None for no limit. """
    maxtime = config.getoption("maxtime", default=None)
    if maxtime is None and config.getoption("quick", default=False):
        maxtime = QUICKTIME
    return maxtime

def pytest_collection_modifyitems(config, items):
    _longest_first(config, items)
    runslow = config.getoption("slow", default=False)
    maxtime = _maxtime(config)
    cache = getattr(config, "cache", None)
    durations = cache.get(DURATIONS_KEY, {}) if cache is not None else {}
    skipslow = pytest.mark.skip(reason="slow: use --slow to run")
    for item in items:
        if not runslow and "slow" in item.keywords:
            item.add_marker(skipslow)
        elif maxtime is not None and durations.get(item.nodeid, 0.) > maxtime:
            # A test with no recorded time runs, so that it gets one.
            item.add_marker(pytest.mark.skip(reason="took {:.0f}s last time, over {:g}s: "
                    "drop --quick or raise --maxtime to run".format(durations[item.nodeid], maxtime)))

# Test times are gathered in the main process only (xdist workers report to it),
# and saved when the session ends, so all workers sort from the same saved times.
_testtimes = {}
_skippedtests = set()

def pytest_runtest_logreport(report):
    if report.when == "setup" and report.skipped:
        _skippedtests.add(report.nodeid)
    _testtimes[report.nodeid] = _testtimes.get(report.nodeid, 0.) + report.duration

def pytest_sessionfinish(session):
    config = session.config
    cache = getattr(config, "cache", None)
    if cache is None or hasattr(config, "workerinput"):
        return
    durations = cache.get(DURATIONS_KEY, {})
    for nodeid, duration in _testtimes.items():
        # a skipped test didn't run, so its time says nothing about how long it takes
        if nodeid not in _skippedtests:
            durations[nodeid] = round(duration, 2)
    cache.set(DURATIONS_KEY, durations)
