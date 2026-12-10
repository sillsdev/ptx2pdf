""" TeX "! Font" errors are explained by what asked for the font, so the user isn't told to fix a
    style or setting that had nothing to do with it (forum 15633). """
import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python", "lib"))
from ptxprint.runjob import RunJob

class Styles:
    fonts = {"zpmkr": "Source Code Pro", "s1": "Andika", "p": None}
    def getval(self, mkr, key, default=None, includebase=False):
        return self.fonts.get(mkr, default)

class Printer:
    styleEditor = Styles()

def explain(line, fontsdir=None):
    job = RunJob.__new__(RunJob)
    job.printer = Printer()
    if fontsdir is not None:
        job.ownfontsdir = fontsdir
    return job.texFontFailure(line)

NOTFOUND = " not loadable: Metric (TFM) file or installed font not found."

@pytest.mark.parametrize("line", [
    '! Font \\idf@nt="Source Code Pro" at 8pt' + NOTFOUND,
    '! Font \\VisTracefont="Source Code Pro":color=3f7f3f at 6pt' + NOTFOUND,
    '! Font \\font<TP>="Source Code Pro:extend=0.8,color=007f7f" at 7pt' + NOTFOUND,
    '! Font \\font<zpmkr-8+p>="Source Code Pro" at 8pt' + NOTFOUND])
def test_own_font(line, tmp_path):
    res = explain(line, str(tmp_path))
    assert "installation" in res and "zpmkr" not in res
    assert "is missing" in res

def test_plain_tex_font():
    res = explain('! Font \\tenmi=cmmi10' + NOTFOUND)
    assert "plain TeX command" in res and "cmmi10" in res and "not loadable" not in res

def test_style_font():
    res = explain('! Font \\font<id:GEN|cat:intro|s1R-12+p>="Andika" at 12pt' + NOTFOUND)
    assert "set in the style for \\s1" in res and "intro" in res

def test_main_font_via_style():
    res = explain('! Font \\font<p-10>="Gentium Bookx" at 10pt' + NOTFOUND)
    assert "Fonts+Scripts" in res and "\\p" in res and "Gentium Bookx" in res

def test_unknown_identifier():
    res = explain('! Font \\myfont="Gentium Bookx" at 10pt' + NOTFOUND)
    assert res.startswith("The font Gentium Bookx could not be found.")
