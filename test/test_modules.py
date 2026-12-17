""" Telling ptxprint's module language from usfmtc's, and reading usfmtc modules """

import os, pytest
from ptxprint.usxutils import UsfmCollection, Sheets
from ptxprint.module import Module, ModuleFlattener
from usfmtc.module import ModuleError

srcdir = os.path.join(os.path.dirname(__file__), "..", "src")


@pytest.fixture(scope="module")
def usfms(tmp_path_factory):
    sheets = Sheets([os.path.join(srcdir, s) for s in ("usfm.sty", "ptx2pdf.sty")])
    prjdir = str(tmp_path_factory.mktemp("prj"))
    return UsfmCollection(lambda bk: None, prjdir, sheets, changes=os.path.join(prjdir, "changes.txt"))


def module(usfms, text):
    return Module(None, usfms, None, text="\\id MOD test\n" + text)


@pytest.mark.parametrize("text", [
    "\\ref JHN 3:16\n",
    "\\inc -\n\\ref JHN 3:16\n",
    "\\p $a(JHN 3:16)\n\\refnp JHN 3:16\n",
    "\\p No module markers at all\n",
    "\\rep Jesus => Yesu\n\\p \\mlet|var=\"x\" val=\"y\"\\*\n",       # the first decides
])
def test_old(usfms, text):
    assert not module(usfms, text).isnew


@pytest.mark.parametrize("text", [
    "\\mlet|var=\"x\" val=\"y\"\\*\n",
    "\\p A \\ref JHN 3:16\\ref* reference\n\\mref|ref=\"JHN 3:16\"\\*\n",
    "\\mdef-s|name=\"m\" args=\"a\"\\*\n\\p $a\n\\mdef-e\\*\n\\inc -\n",
    "\\mif-s|cond=\"$op(=, 1, 1)\"\\*\n\\p yes\n\\melse\\*\n\\p no\n\\mif-e\\*\n",
    "\\minclude|name=\"other.sfm\"\\*\n",
])
def test_new(usfms, text):
    assert module(usfms, text).isnew


def test_markers_from_stylesheet(usfms):
    """ ptx2pdf.sty gives the module markers their default attributes """
    mod = module(usfms, "\\p \\mlet|x\\*\n")
    ms = mod.doc.getroot().find(".//ms")
    assert ms.get("style") == "mlet" and ms.get("var") == "x"


def test_flatten(usfms):
    text = "\\mlet|var=\"who\" val=\"world\"\\*\n" \
           "\\mfor-s|var=\"n\" list=\"$list(1, 2)\"\\*\n" \
           "\\p Hello $who $n \\ref JHN 3:16\\ref*\n" \
           "\\mfor-e\\*\n"
    mod = module(usfms, text)
    mod.parse()
    usfm = mod.doc.asUsfm()
    assert "Hello world 1 \\ref JHN 3:16\\ref*" in usfm
    assert "Hello world 2" in usfm
    assert "\\mlet" not in usfm and "\\mfor" not in usfm
    assert mod.errorMessages() == []


def test_quoted_backslash(usfms):
    """ A backslash in a quoted argument is text, not a marker """
    mod = module(usfms, "\\p $sub(\"a1b\", \"\\d\", \"-\")\n")
    assert mod.isnew is False           # nothing says it is usfmtc's language
    mod = module(usfms, "\\mlet|var=\"x\" val=\"1\"\\*\n\\p $sub(\"a1b\", \"\\d\", \"-\")\n")
    mod.parse()
    assert "\\p a-b" in mod.doc.asUsfm()


def test_errors(usfms):
    """ An error in the module language comes through as usfmtc raised it """
    mod = module(usfms, "\\mlet|var=\"x\" val=\"1\"\\*\n\\p $op(?, 1, 2)\n")
    with pytest.raises(ModuleError, match="operator"):
        mod.parse()


def test_default_refconfig(usfms):
    """ Without the print's settings, \\mref includes what usfmtc does by default """
    mod = module(usfms, "\\mlet|var=\"x\" val=\"1\"\\*\n")
    flattener = ModuleFlattener(mod.doc.xml, mod)
    assert flattener.refconfigs["default"]["notes"] == set()
    assert flattener.refconfigs["default"]["headings"] is False


def test_figure_anchor(usfms):
    """ Figures in a usfmtc module become anchors, as they do in ptxprint's """
    mod = module(usfms, "\\mlet|var=\"x\" val=\"1\"\\*\n\\p Text \\fig Caption|src=\"pic.jpg\" size=\"col\"\\fig*\n")
    mod.parse()
    usfm = mod.doc.asUsfm()
    assert "\\zfiga|" in usfm and "\\fig " not in usfm


def test_bookrefs(usfms):
    mod = module(usfms, "\\mref|ref=\"JHN 3:16; ROM 5:8\"\\*\n\\mref|ref=\"$r\"\\*\n\\p \\ref MAT 1:1\\ref*\n")
    assert mod.getBookRefs() == {"JHN", "ROM"}
