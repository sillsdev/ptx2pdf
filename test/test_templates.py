#!/usr/bin/python3
# Tests for config templates: finding them, installing add-ons, fitting the font, size and
# spacing to a project, and making a config from a template.
# Uses unittest classes so that conftest's project parametrisation doesn't apply.
# Every test works on temporary copies: the repo's test projects are never changed.

import unittest, os, re, sys, json, shutil, tempfile, configparser, argparse, subprocess, glob
from zipfile import ZipFile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python", "lib"))

def _stub_gi():
    """ ptxprint.view imports Gtk indirectly (report -> parlocs -> gtkutils). Tests
        don't need a display, so provide a stub if gi isn't usable here. """
    import sys, types
    from unittest import mock
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        return
    except (ImportError, ValueError):
        pass
    for k in [k for k in sys.modules if k == "gi" or k.startswith("gi.")]:
        del sys.modules[k]
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a, **kw: None
    repo = types.ModuleType("gi.repository")
    for n in ("Gtk", "Gdk", "GLib", "GObject", "Pango", "GdkPixbuf", "Poppler"):
        setattr(repo, n, mock.MagicMock(name=n))
    gi.repository = repo
    sys.modules["gi"] = gi
    sys.modules["gi.repository"] = repo

from ptxprint import configtemplates
from ptxprint.configtemplates import TemplateList, installAddon

testdir = os.path.dirname(os.path.abspath(__file__))
repodir = os.path.dirname(testdir)
fontsdir = os.path.join(testdir, "fonts")
projectsdir = os.path.join(testdir, "projects")

# Projects to fit to: a Latin one and a non-Latin one (Devanagari, whose font is in test/fonts)
LATINPRJ = "WSGlatin"
NONLATINPRJ = "WSGdev"


def copyproject(destdir, prj):
    """ Copy a test project, without its outputs, into destdir and return the copy's path """
    dest = os.path.join(destdir, prj)
    shutil.copytree(os.path.join(projectsdir, prj), dest,
                    ignore=lambda d, fs: ["local"] if os.path.basename(d) == prj else [])
    return dest

def setDefaultFontSize(prjdir, size):
    """ Set DefaultFontSize in a project's Settings.xml """
    fname = os.path.join(prjdir, "Settings.xml")
    with open(fname, encoding="utf-8") as inf:
        dat = inf.read()
    dat, n = re.subn(r"<DefaultFontSize>[^<]*</DefaultFontSize>", f"<DefaultFontSize>{size}</DefaultFontSize>", dat)
    if not n:
        dat = dat.replace("</ScriptureText>", f"  <DefaultFontSize>{size}</DefaultFontSize>\n</ScriptureText>")
    with open(fname, "w", encoding="utf-8") as outf:
        outf.write(dat)

def setDefaultFont(prjdir, font):
    """ Set DefaultFont in a project's Settings.xml """
    fname = os.path.join(prjdir, "Settings.xml")
    with open(fname, encoding="utf-8") as inf:
        dat = inf.read()
    dat = re.sub(r"<DefaultFont>[^<]*</DefaultFont>", f"<DefaultFont>{font}</DefaultFont>", dat)
    with open(fname, "w", encoding="utf-8") as outf:
        outf.write(dat)

def copylatin(destdir):
    """ Copy the Latin test project for fitting. WSGlatin asks for Tahoma, which only some machines
        have, and the font cache (shared by all the tests in a process) may already be limited to
        test/fonts, so the copy asks for a font from there. Returns the copy's path. """
    prjdir = copyproject(destdir, LATINPRJ)
    setDefaultFont(prjdir, "Charis SIL")
    return prjdir

def makeview(prjsdir, prjid):
    """ A headless ViewModel with the project prjid (in prjsdir) selected and no config loaded """
    _stub_gi()
    from ptxprint.view import ViewModel
    from ptxprint.project import ProjectList
    from ptxprint.font import initFontCache, cachepath
    cachepath(fontsdir)
    cache = initFontCache()
    if hasattr(cache, "wait"):
        cache.wait()
    args = argparse.Namespace(debug=False, extras=0, nofontcache=True, paratext=None, print=False,
                    runs=0, pdfversion=14, diffdpi=0, diffoutfile=None, nointernet=True,
                    enablescripts=False, testing=False, timeout=1200, define=None)
    userconfig = configparser.ConfigParser(interpolation=None)
    userconfig.add_section("projectdirs")
    prjTree = ProjectList()
    prjTree.addTreedir(prjsdir)
    project = prjTree.findProject(prjid)
    if project is None:
        raise ValueError(f"Can't find project {prjid} in {prjsdir}")
    view = ViewModel(prjTree, userconfig, os.path.join(repodir, "src"), args)
    view.setup_ini()
    view.setPrjid(prjid, project.guid, loadConfig=False, startup=True)
    view.doError = lambda *a, **kw: None
    return view

def maketemplate(parent, tid, meta=None, cfg="[paper]\ncolumns = True\n", rawmeta=None):
    """ Write a template folder parent/tid and return its path. meta is written as
        template.json; rawmeta, if given, is written instead, as is. cfg=None leaves out ptxprint.cfg """
    d = os.path.join(parent, tid)
    os.makedirs(d, exist_ok=True)
    if rawmeta is not None:
        with open(os.path.join(d, "template.json"), "w", encoding="utf-8") as outf:
            outf.write(rawmeta)
    elif meta is not None:
        with open(os.path.join(d, "template.json"), "w", encoding="utf-8") as outf:
            json.dump(meta, outf)
    if cfg is not None:
        with open(os.path.join(d, "ptxprint.cfg"), "w", encoding="utf-8") as outf:
            outf.write(cfg)
    return d

def makezip(path, entries):
    """ Write a zip at path holding entries, a dict of archive name -> text """
    with ZipFile(path, "w") as zf:
        for k, v in entries.items():
            zf.writestr(k, v)
    return path

def readcfg(path):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    return cp

def allfiles(root):
    """ Every file under root, relative to it """
    res = []
    for dp, dn, fs in os.walk(root):
        res.extend(os.path.relpath(os.path.join(dp, f), root) for f in fs)
    return sorted(res)

def pewmeta():
    """ The shipped pewA5 template's metadata """
    with open(os.path.join(configtemplates.shippedTemplatesDir(), "pewA5", "template.json"), encoding="utf-8") as inf:
        return json.load(inf)


class TestTemplateList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.shipped = os.path.join(self.tmp, "shipped")
        self.user = os.path.join(self.tmp, "user")
        maketemplate(self.shipped, "house", {"name": "House style (shipped)", "description": "shipped one"})
        maketemplate(self.shipped, "plain", {"name": "Alpha plain"})
        maketemplate(self.shipped, "nocfg", {"name": "No config"}, cfg=None)
        maketemplate(self.user, "house", {"name": "House style (ours)", "description": "user one"})
        maketemplate(self.user, "broken", rawmeta="{ this is not json")
        self.tl = TemplateList(dirs=[(self.shipped, "shipped"), (self.user, "user")])

    def test_user_overrides_shipped(self):
        t = self.tl.find("house")
        self.assertIsNotNone(t)
        self.assertEqual(t.source, "user")
        self.assertEqual(t.name, "House style (ours)")
        self.assertEqual(os.path.normpath(t.path), os.path.normpath(os.path.join(self.user, "house")))

    def test_order_of_dirs_decides(self):
        tl = TemplateList(dirs=[(self.user, "user"), (self.shipped, "shipped")])
        self.assertEqual(tl.find("house").source, "shipped")

    def test_shipped_only(self):
        t = self.tl.find("plain")
        self.assertEqual(t.source, "shipped")
        self.assertEqual(t.meta.get("name"), "Alpha plain")

    def test_folder_without_cfg_ignored(self):
        self.assertIsNone(self.tl.find("nocfg"))
        self.assertNotIn("nocfg", [t.id for t in self.tl.list()])

    def test_unknown(self):
        self.assertIsNone(self.tl.find("nosuchtemplate"))

    def test_bad_json(self):
        t = self.tl.find("broken")
        self.assertIsNotNone(t)
        self.assertEqual(t.meta, {})

    def test_list_sorted_and_unique(self):
        res = self.tl.list()
        ids = [t.id for t in res]
        self.assertEqual(sorted(ids), sorted(["house", "plain", "broken"]))
        self.assertEqual(len(ids), len(set(ids)))
        names = [t.name for t in res]
        self.assertEqual(names, sorted(names, key=str.casefold))

    def test_missing_dir(self):
        tl = TemplateList(dirs=[(os.path.join(self.tmp, "nothere"), "shipped"), (self.user, "user")])
        self.assertIsNotNone(tl.find("house"))


class TestInstallAddon(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.dest = os.path.join(self.tmp, "userdata")
        os.makedirs(self.dest)

    def _zip(self, name, entries):
        return makezip(os.path.join(self.tmp, name), entries)

    def test_install(self):
        z = self._zip("good.zip", {
            "templates/orgA5/template.json": json.dumps({"name": "Org A5"}),
            "templates/orgA5/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "templates/orgA5/ptxprint-mods.sty": "\\Marker p\n",
            "templates/orgLarge/template.json": json.dumps({"name": "Org large"}),
            "templates/orgLarge/ptxprint.cfg": "[paper]\ncolumns = False\n"})
        ids = installAddon(z, destroot=self.dest)
        self.assertEqual(sorted(ids), ["orgA5", "orgLarge"])
        tdir = os.path.join(self.dest, "templates")
        for f in ("orgA5/template.json", "orgA5/ptxprint.cfg", "orgA5/ptxprint-mods.sty",
                  "orgLarge/ptxprint.cfg"):
            self.assertTrue(os.path.exists(os.path.join(tdir, f)), f)
        t = TemplateList(dirs=[(tdir, "user")]).find("orgA5")
        self.assertIsNotNone(t)
        self.assertEqual(t.name, "Org A5")

    def test_replaces_same_id(self):
        first = self._zip("v1.zip", {
            "templates/org/template.json": json.dumps({"name": "Version 1"}),
            "templates/org/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "templates/org/oldfile.txt": "only in version 1\n"})
        second = self._zip("v2.zip", {
            "templates/org/template.json": json.dumps({"name": "Version 2"}),
            "templates/org/ptxprint.cfg": "[paper]\ncolumns = False\n"})
        installAddon(first, destroot=self.dest)
        self.assertEqual(installAddon(second, destroot=self.dest), ["org"])
        tdir = os.path.join(self.dest, "templates", "org")
        self.assertFalse(os.path.exists(os.path.join(tdir, "oldfile.txt")))
        self.assertEqual(readcfg(os.path.join(tdir, "ptxprint.cfg")).get("paper", "columns"), "False")
        with open(os.path.join(tdir, "template.json"), encoding="utf-8") as inf:
            self.assertEqual(json.load(inf)["name"], "Version 2")

    def _refused(self, z):
        with self.assertRaises(ValueError):
            installAddon(z, destroot=self.dest)
        self.assertEqual(allfiles(self.dest), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x")))

    def test_refuses_dotdot(self):
        self._refused(self._zip("dotdot.zip", {
            "templates/ok/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "../x": "escaped\n"}))

    def test_refuses_dotdot_inside(self):
        self._refused(self._zip("dotdot2.zip", {
            "templates/ok/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "templates/ok/../../../x": "escaped\n"}))

    def test_refuses_absolute(self):
        self._refused(self._zip("abs.zip", {
            "templates/ok/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "/tmp/ptxprint_addon_test_x": "escaped\n"}))
        self.assertFalse(os.path.exists("/tmp/ptxprint_addon_test_x"))

    def test_refuses_drive_letter(self):
        self._refused(self._zip("drive.zip", {
            "templates/ok/ptxprint.cfg": "[paper]\ncolumns = True\n",
            "C:/x": "escaped\n"}))

    def test_refuses_no_templates(self):
        self._refused(self._zip("empty.zip", {"readme.txt": "nothing here\n"}))

    def test_refuses_non_zip(self):
        p = os.path.join(self.tmp, "notazip.zip")
        with open(p, "w", encoding="utf-8") as outf:
            outf.write("This is not a zip file\n")
        self._refused(p)


# Sections and keys a template must not carry: they belong to a project, not a layout
FORBIDDEN_SECTIONS = ("project", "vars", "strongsvars", "import")
FORBIDDEN_KEYS = (("config", "name"), ("project", "id"), ("project", "book"), ("project", "booklist"))

class TestShippedTemplate(unittest.TestCase):
    def test_found(self):
        t = TemplateList().find("pewA5")
        self.assertIsNotNone(t)
        self.assertEqual(t.name, "Pew Bible, A5, two columns")
        self.assertTrue(t.description)
        shipped = TemplateList(dirs=[(configtemplates.shippedTemplatesDir(), "shipped")]).find("pewA5")
        self.assertIsNotNone(shipped)
        self.assertEqual(shipped.source, "shipped")

    def test_meta(self):
        meta = pewmeta()
        self.assertEqual(meta["category"], "Full Bible")
        self.assertIn(meta["spacing"], ("tight", "normal", "loose"))
        self.assertTrue(6 <= float(meta["textsize"]) <= 12)

    def shipped(self):
        """ Every shipped template """
        return TemplateList(dirs=[(configtemplates.shippedTemplatesDir(), "shipped")]).list()

    def test_cfg_is_layout_only(self):
        from ptxprint.version import ConfigVersion
        from ptxprint.modelmap import ModelMap
        for t in self.shipped():
            with self.subTest(template=t.id):
                cp = readcfg(os.path.join(t.path, "ptxprint.cfg"))
                self.assertEqual(cp.get("config", "version"), ConfigVersion)
                for sect in FORBIDDEN_SECTIONS:
                    self.assertFalse(cp.has_section(sect), f"[{sect}] in template")
                for sect, k in FORBIDDEN_KEYS:
                    self.assertFalse(cp.has_option(sect, k), f"{sect}/{k} in template")
                for sect in cp.sections():
                    for k, v in cp.items(sect):
                        self.assertFalse(sect == "document" and k.startswith("font"), f"{sect}/{k} sets a font")
                        self.assertNotIn("${", v, f"{sect}/{k} has a path")
                        self.assertNotIn("piclist", k, f"{sect}/{k} is a piclist setting")
                        self.assertIn(f"{sect}/{k}", ModelMap, f"{sect}/{k} is not a known setting")

    def test_meta_all(self):
        for t in self.shipped():
            with self.subTest(template=t.id):
                self.assertTrue(t.meta.get("name"))
                self.assertTrue(t.meta.get("description"))
                self.assertTrue(6 <= float(t.meta["textsize"]) <= 12)
                self.assertTrue("gap" in t.meta or t.meta.get("spacing") in ("tight", "normal", "loose"))

    def test_no_project_files(self):
        for t in self.shipped():
            for f in os.listdir(t.path):
                with self.subTest(template=t.id, file=f):
                    self.assertFalse(f.endswith(".piclist") or f in ("AdjLists", "changes.txt", "picChecks.txt",
                                                                     "ptxprint_override.cfg"), f)

    def test_no_style_fonts(self):
        """ A template's styles don't name fonts, which may not cover a project's script """
        for t in self.shipped():
            for f in os.listdir(t.path):
                if not f.endswith(".sty"):
                    continue
                with self.subTest(template=t.id, file=f):
                    with open(os.path.join(t.path, f), encoding="utf-8") as inf:
                        self.assertNotIn("\\FontName", inf.read())

    def test_pew(self):
        cp = readcfg(os.path.join(configtemplates.shippedTemplatesDir(), "pewA5", "ptxprint.cfg"))
        self.assertEqual(cp.get("paper", "columns"), "True")
        self.assertIn("A5", cp.get("paper", "pagesize"))

    def test_pewBooklet(self):
        """ The booklet is the pew Bible's page, printed 2-up on A4 """
        path = configtemplates.shippedTemplatesDir()
        pew = readcfg(os.path.join(path, "pewA5", "ptxprint.cfg"))
        cp = readcfg(os.path.join(path, "pewA5Booklet", "ptxprint.cfg"))
        for sect in pew.sections():
            self.assertEqual(dict(cp.items(sect)), dict(pew.items(sect)), sect)
        self.assertEqual(cp.get("finishing", "pgsperspread"), "2")
        self.assertIn("A4", cp.get("finishing", "sheetsize"))

    def test_mobile(self):
        t = TemplateList().find("mobile")
        self.assertIsNotNone(t)
        cp = readcfg(os.path.join(t.path, "ptxprint.cfg"))
        self.assertEqual(cp.get("paper", "columns"), "False")
        self.assertIn("Mobile", cp.get("paper", "pagesize"))
        with open(os.path.join(t.path, "ptxprint.sty"), encoding="utf-8") as inf:
            sty = inf.read()
        add = sty[sty.index("\\Marker add"):].split("\n\n")[0]
        self.assertIn("\\Italic -", add)          # not a true italic face
        self.assertIn("slant=", add)               # but a slanted body font

class TestFitSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _stub_gi()
        from ptxprint import fontfit
        cls.fontfit = fontfit
        cls.tmp = tempfile.mkdtemp()
        cls.latinprjs = os.path.join(cls.tmp, "latin")
        copylatin(cls.latinprjs)
        cls.latin = cls.fit(cls.latinprjs, LATINPRJ, pewmeta())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    @classmethod
    def fit(cls, prjsdir, prjid, tmeta):
        view = makeview(prjsdir, prjid)
        settings, report = cls.fontfit.fitSettings(view, tmeta, nointernet=True)
        return settings

    def test_latin(self):
        s = self.latin
        self.assertEqual(s["fcb_script"], "Latn")
        self.assertEqual(s["fcb_textDirection"], "ltr")
        self.assertIn("_font", s)
        family = s["_font"][0]
        self.assertTrue(family, "no font found")
        self.assertEqual(s["c_lockFontSize2Baseline"], False)
        size, spacing = float(s["s_fontsize"]), float(s["s_linespacing"])
        self.assertTrue(6 <= size <= 16, size)
        self.assertTrue(size < spacing < 2 * size, (size, spacing))

    def test_keep(self):
        meta = dict(pewmeta(), keep=["s_fontsize"])
        s = self.fit(self.latinprjs, LATINPRJ, meta)
        self.assertNotIn("s_fontsize", s)
        self.assertIn("s_linespacing", s)
        self.assertEqual(s["fcb_script"], "Latn")

    def test_defaultfontsize_ratio(self):
        prjs = os.path.join(self.tmp, "ratio")
        for size, sub in ((12, "a"), (24, "b")):
            setDefaultFontSize(copylatin(os.path.join(prjs, sub)), size)
        s12 = self.fit(os.path.join(prjs, "a"), LATINPRJ, pewmeta())
        s24 = self.fit(os.path.join(prjs, "b"), LATINPRJ, pewmeta())
        self.assertAlmostEqual(float(s24["s_fontsize"]) / float(s12["s_fontsize"]), 2.0, delta=0.02)
        self.assertAlmostEqual(float(s24["s_linespacing"]) / float(s12["s_linespacing"]), 2.0, delta=0.05)

    def test_settings_font_before_shared_fonts(self):
        """ The project's Settings.xml font is chosen over a font in its shared/fonts """
        prjs = os.path.join(self.tmp, "fontorder")
        prjdir = copyproject(prjs, LATINPRJ)
        setDefaultFont(prjdir, "Charis SIL")
        shareddir = os.path.join(prjdir, "shared", "fonts")
        os.makedirs(shareddir, exist_ok=True)
        shutil.copy(os.path.join(fontsdir, "Andika-Regular.ttf"), shareddir)
        s = self.fit(prjs, LATINPRJ, pewmeta())
        self.assertEqual(s["_font"][0], "Charis SIL")

    def test_settings_font_used_without_coverage(self):
        """ The project's Settings.xml font is used even if it lacks some of the text's characters """
        if not os.path.exists(os.path.join(projectsdir, NONLATINPRJ)):
            self.skipTest(f"No non-Latin test project ({NONLATINPRJ})")
        prjs = os.path.join(self.tmp, "nocover")
        setDefaultFont(copyproject(prjs, NONLATINPRJ), "Charis SIL")     # no Devanagari
        s = self.fit(prjs, NONLATINPRJ, pewmeta())
        self.assertEqual(s["_font"][0], "Charis SIL")
        self.assertIn("s_fontsize", s)

    def test_settings_font_missing(self):
        """ A Settings.xml font that isn't installed is still the font; the template size is kept """
        prjs = os.path.join(self.tmp, "missing")
        setDefaultFont(copyproject(prjs, LATINPRJ), "No Such Font Here")
        s = self.fit(prjs, LATINPRJ, pewmeta())
        self.assertEqual(s["_font"][0], "No Such Font Here")
        self.assertNotIn("s_fontsize", s)
        self.assertNotIn("s_linespacing", s)

    def test_no_text_set_solid(self):
        """ With no text, the size is the template's and the lines are set solid """
        prjs = os.path.join(self.tmp, "notext")
        prjdir = copyproject(prjs, LATINPRJ)
        setDefaultFont(prjdir, "Charis SIL")
        setDefaultFontSize(prjdir, 12)
        for f in os.listdir(prjdir):
            if f.lower().endswith((".sfm", ".usfm")):
                os.remove(os.path.join(prjdir, f))
        meta = pewmeta()
        s = self.fit(prjs, LATINPRJ, meta)
        extent = self.fontfit.fontExtent(os.path.join(fontsdir, "CharisSIL-Regular.ttf"))
        self.assertAlmostEqual(float(s["s_fontsize"]), float(meta["textsize"]), places=2)
        self.assertAlmostEqual(float(s["s_linespacing"]), extent * float(meta["textsize"]), delta=0.06)

    def test_nonlatin(self):
        if not os.path.exists(os.path.join(projectsdir, NONLATINPRJ)):
            self.skipTest(f"No non-Latin test project ({NONLATINPRJ})")
        prjs = os.path.join(self.tmp, "nonlatin")
        copyproject(prjs, NONLATINPRJ)
        s = self.fit(prjs, NONLATINPRJ, pewmeta())
        self.assertEqual(s["fcb_script"], "Deva")
        self.assertEqual(s["fcb_textDirection"], "ltr")
        # Settings.xml DefaultFont comes first, and Annapurna SIL is in test/fonts
        self.assertIn("Annapurna", s["_font"][0])
        size, spacing = float(s["s_fontsize"]), float(s["s_linespacing"])
        self.assertTrue(6 <= size <= 16, size)
        self.assertGreater(spacing, size)
        # Devanagari needs more room between lines, for the same size, than Latin
        latinratio = float(self.latin["s_linespacing"]) / float(self.latin["s_fontsize"])
        self.assertGreater(spacing / size, latinratio)


class TestCreateFromTemplate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _stub_gi()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.prjdir = copyproject(self.tmp, LATINPRJ)

    def test_create(self):
        view = makeview(self.tmp, LATINPRJ)
        report = view.createConfigFromTemplate("pewA5", nointernet=True)
        self.assertIsNotNone(report)
        cfgpath = os.path.join(self.prjdir, "shared", "ptxprint", "pewA5", "ptxprint.cfg")
        self.assertTrue(os.path.exists(cfgpath))
        cp = readcfg(cfgpath)
        self.assertEqual(cp.get("config", "name"), "pewA5")
        self.assertEqual(cp.get("project", "id"), LATINPRJ)
        fontsize = float(cp.get("paper", "fontfactor"))
        spacing = float(cp.get("paragraph", "linespacing"))
        self.assertTrue(6 <= fontsize <= 16, fontsize)
        self.assertGreater(spacing, fontsize)
        self.assertEqual(cp.get("paper", "columns"), "True")       # from the template
        self.assertTrue(cp.get("document", "fontregular", fallback=""))
        self.assertEqual(cp.get("document", "script"), "Latn")
        # no project files come with a template
        cfgdir = os.path.dirname(cfgpath)
        self.assertFalse(any(f.endswith(".piclist") for f in os.listdir(cfgdir)))

        with self.assertRaises(ValueError):
            view.createConfigFromTemplate("pewA5", nointernet=True)
        with self.assertRaises(ValueError):
            makeview(self.tmp, LATINPRJ).createConfigFromTemplate("pewA5", nointernet=True)

    def test_other_name(self):
        view = makeview(self.tmp, LATINPRJ)
        view.createConfigFromTemplate("pewA5", cfgname="MyPew", nointernet=True)
        cp = readcfg(os.path.join(self.prjdir, "shared", "ptxprint", "MyPew", "ptxprint.cfg"))
        self.assertEqual(cp.get("config", "name"), "MyPew")
        self.assertFalse(os.path.exists(os.path.join(self.prjdir, "shared", "ptxprint", "pewA5")))

    def test_existing_config(self):
        view = makeview(self.tmp, LATINPRJ)
        cfgpath = os.path.join(self.prjdir, "shared", "ptxprint", "Default", "ptxprint.cfg")
        with open(cfgpath, "rb") as inf:
            before = inf.read()
        with self.assertRaises(ValueError):
            view.createConfigFromTemplate("pewA5", cfgname="Default", nointernet=True)
        with open(cfgpath, "rb") as inf:
            self.assertEqual(inf.read(), before)

    def test_unknown_template(self):
        view = makeview(self.tmp, LATINPRJ)
        with self.assertRaises(ValueError):
            view.createConfigFromTemplate("noSuchTemplate", nointernet=True)
        self.assertFalse(os.path.exists(os.path.join(self.prjdir, "shared", "ptxprint", "noSuchTemplate")))


@unittest.skipUnless(os.getenv("PTXPRINT_SLOWTESTS"), "slow: set PTXPRINT_SLOWTESTS to run")
class TestTemplateCLI(unittest.TestCase):
    """ ptxprint -c <template> on a project without that config makes the config and prints it """
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.prjsdir = os.path.join(self.tmp, "projects")
        self.prjdir = copyproject(self.prjsdir, LATINPRJ)
        # the template uses the Settings.xml font as it is, so it must be one the test suite has
        setDefaultFont(self.prjdir, "Charis SIL")
        self.env = dict(os.environ)
        # keep the user's own templates and settings out of it
        self.env["XDG_DATA_HOME"] = os.path.join(self.tmp, "data")
        self.env["XDG_CONFIG_HOME"] = os.path.join(self.tmp, "config")
        self.env.pop("DISPLAY", None)
        self.env.pop("WAYLAND_DISPLAY", None)

    def run_ptxprint(self):
        cmd = [sys.executable, os.path.join(repodir, "python", "scripts", "ptxprint"),
               "-p", self.prjsdir, "--testsuite", "--nofontcache", "-f", fontsdir,
               "-l", "warning", "--logfile=" + os.path.join(self.tmp, "ptxprint.log"),
               "-c", "pewA5", "-b", "JON", "-P", "-N", LATINPRJ]
        return subprocess.run(cmd, env=self.env, cwd=self.tmp, capture_output=True, text=True, timeout=1200)

    def pdfs(self):
        return glob.glob(os.path.join(self.prjdir, "local", "ptxprint", "**", "*pewA5*JON*.pdf"), recursive=True)

    def test_cli(self):
        res = self.run_ptxprint()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        cfgpath = os.path.join(self.prjdir, "shared", "ptxprint", "pewA5", "ptxprint.cfg")
        self.assertTrue(os.path.exists(cfgpath))
        cp = readcfg(cfgpath)
        self.assertEqual(cp.get("config", "name"), "pewA5")
        self.assertEqual(cp.get("project", "id"), LATINPRJ)
        self.assertTrue(cp.get("paper", "fontfactor"))
        self.assertTrue(cp.get("paragraph", "linespacing"))
        self.assertTrue(self.pdfs(), "no PDF made")

        # A second run uses the config as it is: mark it and check fitting doesn't undo the mark
        cp.set("paper", "fontfactor", "7.25")
        with open(cfgpath, "w", encoding="utf-8") as outf:
            cp.write(outf)
        for p in self.pdfs():
            os.remove(p)
        res = self.run_ptxprint()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(float(readcfg(cfgpath).get("paper", "fontfactor")), 7.25)
        self.assertTrue(self.pdfs(), "no PDF made on the second run")


if __name__ == "__main__":
    unittest.main()
