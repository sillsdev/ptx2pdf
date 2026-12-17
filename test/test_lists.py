#!/usr/bin/python3

# Lists of things (.lot) and the sorted lists \znewlist asks for

import logging
from ptxprint.toc import ListsOfThings, makeRefKey

class MockSettings:
    """ Book names, as ParatextSettings.getLocalBook gives them (long, short, abbr) """
    names = {"GEN": ("The Book of Genesis", "Genesis", "Gen"),
             "EXO": ("The Book of Exodus", "Exodus", "Exo"),
             "PSA": ("The Book of Psalms", "Psalms", "Psa")}
    def getLocalBook(self, bk, level):
        return self.names.get(bk, ("", "", ""))[level]

lot = [r"\ListsOf{Refs}{Refsref}",
       r"\defTOC{Refs}{%",
       r"\doTOCline{MAT}{Psalm 23:1–3}{Lent 4}{}{18}",
       r"\doTOCline{MAT}{Genesis 12:1–4}{Lent 2}{}{13}",
       r"\doTOCline{MAT}{Exodus 17:3–7}{Lent 3}{}{14}",
       r"\doTOCline{MAT}{Genesis 2:7–9,16–18; 3:1–7}{Lent 1}{}{11}",
       "}",
       r"\defTOC{FIG}{%",
       r"\doTOCline{MAT}{A picture}{}{}{2}",
       "}"]

def test_ref_list():
    """ Refsref is in canonical order, under the short book names, without the book in each row,
        with a zero width space after each , and ; """
    res = ListsOfThings(lines=lot).variants(MockSettings())
    assert list(res.keys()) == ["Refs", "Refsref", "FIG"]
    rows = [e if isinstance(e, str) else e[1] for e in res["Refsref"][1]]
    assert rows == ["\\s Genesis", "2:7–9,​16–18;​ 3:1–7", "12:1–4",
                    "\\s Exodus", "17:3–7", "\\s Psalms", "23:1–3"]
    assert [e[1] for e in res["Refs"][1]][0] == "Psalm 23:1–3"     # page order, untouched

def test_regenerate():
    """ The generated file reads back to the same lists: the \\ListsOf is kept, and the
        sorted lists are made again, not kept """
    tex = ListsOfThings(lines=lot).generateTex(MockSettings())
    assert tex.startswith(r"\ListsOf{Refs}{Refsref}")
    assert ListsOfThings(lines=tex.split("\n")).generateTex(MockSettings()) == tex

def test_no_lists():
    """ Without a \\ListsOf, no sorted lists are made """
    res = ListsOfThings(lines=lot[1:]).variants(MockSettings())
    assert list(res.keys()) == ["Refs", "FIG"]

def test_unknown_sort(caplog):
    """ A list that is not TYPE followed by a known sort is warned about and not made """
    lines = [r"\ListsOf{Refs}{Refsalpha Refsfoo}"] + lot[1:]
    with caplog.at_level(logging.WARNING):
        res = ListsOfThings(lines=lines).variants(MockSettings())
    assert list(res.keys()) == ["Refs", "Refsalpha", "FIG"]
    assert "Refsfoo" in caplog.text

def test_refkey():
    """ A book is its code or any of its names, or the shortest name it starts """
    key = makeRefKey(MockSettings())
    assert key("Psalm 23:1") == key("PSA 23:1") == key("The Book of Psalms 23:1")
    assert key("Genesis 2:7") < key("Exodus 1:1") < key("Psalm 1:1")
    assert key("Not a reference")[0] == 1000
