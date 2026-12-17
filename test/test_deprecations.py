#!/usr/bin/python3
# Tests that ptxprint's own code uses nothing deprecated, so that it is fixed before a Python or
# library upgrade removes it. Three passes, each finding what the others can't:
#   compile: warnings Python gives on compiling every file (e.g. invalid escape sequences)
#   imports: deprecation warnings raised while importing every module, GTK's included
#   static:  calls to anything the type stubs mark deprecated, wherever they are, run or not,
#            using pyright or else mypy
# A pass whose tooling is absent is skipped, not failed: the static pass without a working
# pyright or mypy, and the import pass for modules needing a package not installed (gi, usfmtc...).
# Uses unittest classes so that conftest's project parametrisation doesn't apply.
# Vendored code (pdfrw) is included: it ships with ptxprint, so it breaks with it.

import unittest, os, sys, warnings, subprocess, json, shutil, tempfile, re, textwrap

testdir = os.path.dirname(os.path.abspath(__file__))
repodir = os.path.dirname(testdir)
libdir = os.path.join(repodir, "python", "lib")
pkgdir = os.path.join(libdir, "ptxprint")
DEPRECATIONS = (DeprecationWarning, PendingDeprecationWarning, FutureWarning)

def pyfiles():
    for dp, dn, fn in os.walk(pkgdir):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in sorted(fn):
            if f.endswith(".py"):
                yield os.path.join(dp, f)

def report(found):
    return "\n" + "\n".join(sorted(set(found)))


class CompileWarnings(unittest.TestCase):

    def test_compile(self):
        """ Compile in memory (no .pyc written) and collect whatever warnings Python gives """
        found = []
        for p in pyfiles():
            with open(p, "rb") as inf:
                src = inf.read()
            with warnings.catch_warnings(record=True) as ws:
                warnings.simplefilter("always")
                try:
                    compile(src, p, "exec")
                except SyntaxError as e:
                    found.append(f"{os.path.relpath(p, libdir)}:{e.lineno}: SyntaxError: {e.msg}")
            found.extend(f"{os.path.relpath(w.filename, libdir)}:{w.lineno}: "
                         f"{w.category.__name__}: {w.message}" for w in ws)
        self.assertEqual(found, [], report(found))


# Runs in its own process, so that importing everything leaves this one alone
_importer = textwrap.dedent("""
    import sys, os, warnings, pkgutil, importlib, json
    lib = sys.argv[1]
    sys.path.insert(0, lib)
    sys.dont_write_bytecode = True
    warnings.simplefilter("always")
    found, failed, missing = [], [], []
    def show(message, category, filename, lineno, file=None, line=None):
        if issubclass(category, (DeprecationWarning, PendingDeprecationWarning, FutureWarning)) \\
                and os.path.abspath(filename).startswith(os.path.join(lib, "ptxprint")):
            found.append(f"{os.path.relpath(filename, lib)}:{lineno}: {category.__name__}: {message}")
    warnings.showwarning = show
    import ptxprint
    for m in pkgutil.walk_packages(ptxprint.__path__, "ptxprint."):
        if m.name.endswith("__main__"):
            continue
        try:
            importlib.import_module(m.name)
        except ModuleNotFoundError as e:
            if (e.name or "").split(".")[0] == "ptxprint":
                failed.append(f"{m.name}: {type(e).__name__}: {e}")
            else:
                missing.append(f"{m.name}: needs {e.name}")
        except BaseException as e:
            failed.append(f"{m.name}: {type(e).__name__}: {e}")
    print(json.dumps({"found": found, "failed": failed, "missing": missing}))
""")

class ImportWarnings(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        res = subprocess.run([sys.executable, "-c", _importer, libdir], capture_output=True,
                             text=True, timeout=600)
        lines = [l for l in res.stdout.splitlines() if l.startswith("{")]
        if not lines:
            cls.result = None
            cls.why = f"import scan gave no result (exit {res.returncode}): {res.stderr[-500:]}"
        else:
            cls.result = json.loads(lines[-1])

    def setUp(self):
        if self.result is None:
            self.skipTest(self.why)

    def test_imports(self):
        """ Every module imports: one that can't is one the scan can't check """
        self.assertEqual(self.result["failed"], [], report(self.result["failed"]))
        if self.result["missing"]:
            self.skipTest("not scanned, packages not installed: " + "; ".join(self.result["missing"]))

    def test_import_deprecations(self):
        found = self.result["found"]
        self.assertEqual(found, [], report(found))


def _pyright():
    """ The pyright command, if one works here """
    for cmd in (["pyright"], [sys.executable, "-m", "pyright"]):
        if cmd[0] == "pyright" and shutil.which("pyright") is None:
            continue
        try:
            if subprocess.run(cmd + ["--version"], capture_output=True, timeout=300).returncode == 0:
                return cmd
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None

def _mypy():
    try:
        if subprocess.run([sys.executable, "-m", "mypy", "--version"], capture_output=True,
                          timeout=60).returncode == 0:
            return [sys.executable, "-m", "mypy"]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None

def _extrapaths():
    """ Where the imports ptxprint needs (usfmtc etc.) come from, so their stubs are found """
    return [p for p in sys.path if p and os.path.isdir(p) and p != libdir]

class StaticDeprecations(unittest.TestCase):

    def test_static(self):
        cmd = _pyright()
        if cmd is not None:
            found = self._run_pyright(cmd)
        else:
            cmd = _mypy()
            if cmd is None:
                self.skipTest("neither pyright nor mypy is installed (pip install pyright)")
            found = self._run_mypy(cmd)
        self.assertEqual(found, [], report(found))

    def _run_pyright(self, cmd):
        with tempfile.TemporaryDirectory() as td:
            cfg = {"include": [pkgdir], "extraPaths": [libdir] + _extrapaths(),
                   "pythonVersion": "{}.{}".format(*sys.version_info[:2]),
                   "typeCheckingMode": "off", "reportDeprecated": "error",
                   "deprecateTypingAliases": False}
            cfgfile = os.path.join(td, "pyrightconfig.json")
            with open(cfgfile, "w") as outf:
                json.dump(cfg, outf)
            res = subprocess.run(cmd + ["--outputjson", "-p", cfgfile], capture_output=True,
                                 text=True, timeout=1200)
        try:
            diags = json.loads(res.stdout)["generalDiagnostics"]
        except (ValueError, KeyError):
            self.skipTest(f"pyright gave no result (exit {res.returncode}): {res.stderr[-500:]}")
        return [f"{os.path.relpath(d['file'], libdir)}:{d['range']['start']['line']+1}: {d['message']}"
                for d in diags if d.get("rule") == "reportDeprecated"]

    def _run_mypy(self, cmd):
        with tempfile.TemporaryDirectory() as td:
            res = subprocess.run(cmd + ["--enable-error-code", "deprecated", "--check-untyped-defs",
                        "--ignore-missing-imports", "--follow-imports", "silent",
                        "--no-error-summary", "--cache-dir", td, "-p", "ptxprint"],
                        capture_output=True, text=True, timeout=1200, cwd=libdir)
        # 1 is type errors, which are ignored here; 2 is a blocking error (e.g. a comment
        # starting "# type:" that isn't a valid annotation): mypy checked nothing, so say so
        if res.returncode not in (0, 1):
            self.fail(f"mypy could not check the code (exit {res.returncode}):\n"
                      + (res.stdout + res.stderr)[-3000:])
        return [l for l in res.stdout.splitlines() if re.search(r"\[deprecated\]\s*$", l)]


if __name__ == "__main__":
    unittest.main()
