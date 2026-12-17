
# Command line options must be registered from a conftest pytest loads at startup,
# i.e. this root one, so that they work whether pytest is run from here or test/.

import os, pytest

@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """ With -n and no --dist, distribute by worksteal rather than xdist's default of load.
        load hands out the first quarter of the (longest first) tests in fixed blocks, so one
        or two workers get several long tests each and run on alone long after the rest
        finish. worksteal lets idle workers take queued tests from busy ones. """
    opt = config.option
    if getattr(opt, "numprocesses", None) and getattr(opt, "dist", None) == "no" \
            and not getattr(opt, "distload", False):
        opt.dist = "worksteal"

NICENESS = 10

def pytest_configure(config):
    """ Run at low priority, so that the machine stays usable with a worker per cpu (-n auto).
        xdist workers and the xetex runs they start inherit it, so only the main process
        needs to do it. """
    if hasattr(config, "workerinput"):
        return
    try:
        os.nice(NICENESS)
    except (AttributeError, OSError):    # no os.nice on Windows
        pass

def pytest_addoption(parser):
    parser.addoption("--dir", help="Project root directory to test")
    parser.addoption("-U","--update", action="store_true", default=False)
    parser.addoption("--logging")
    parser.addoption("-S", "--slow", action="store_true", default=False,
                     help="Also run slow tests: polyglot fills and configs with a standard PDF over 0.9MB")
    parser.addoption("-Q", "--quick", action="store_true", default=False,
                     help="Only run tests that took under 2s last time (--maxtime 2)")
    parser.addoption("--maxtime", type=float, default=None,
                     help="Skip tests whose last recorded run took longer than this many seconds "
                          "(2 with --quick; no limit by default)")
