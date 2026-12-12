
from ptxprint.utils import _, strtobool, asfloat, f2s
from dataclasses import dataclass
from multiprocessing import cpu_count
from typing import Optional, Callable, Tuple, Union
import logging


logger = logging.getLogger(__name__)

@dataclass(frozen=True)     # frozen not required
class O:
    ident: str
    group: str
    val: Union[Tuple[int, int, int, int, int, int], bool, None]
    output: Union[str, Callable[[str, Union[int, bool, None]], None]]
    name: str
    descr: str
#    _: KW_ONLY      # Everything after this is keyword only
    fn: Optional[Callable[['ViewModel', Union[int, bool, None]], None]] = None
    valfn: Optional[Callable[[str], str]] = None
    method: Optional[str] = None

    # Key to val: (value, min, max, step increment, page increment, digits)
    # Tuple for spinners: (default, lower, upper, stepIncr, pageIncr, decPlaces)
    # "shortName": O("ident", "GRP", (default, lower, upper, stepIncr, pageIncr, decPlaces), "{0}={1}", _("Label"), _("Tooltip")),
texpertOptions = {
    "ptxversion":         O("ptxversion", "LAY", (0, 0, 10, 1, 1, 0), "\\def{0}{{{1}}}", _("Maximum layout version"),
                            _("Maximum layout version to use or 0 for any. Used to maintain backward compatibility when the TeX macros have been changed in newer versions of PTXprint.")),
    "AdvCompatLineSpacing":  O("linespacebase", "LAY", False, "", _("Legacy 1/14 LineSpacing"),
                               _("In the past, SpaceAbove and SpaceBelow were, in effect units of 1/14 of the base line spacing. This has changed so they are now in units of 1/12 of the base line spacing. Enabling this compatibility reverts the units."),
                               valfn=lambda v: str(14 if v else 12)),
    "PageAlign":          O("bookstartpage", "LAY", 
                            {"page": _("Next page"), "multi": _("Same page"), "odd": _("Odd page")}, r"\def{0}{{{1}}}", 
                            _("Where to start a new book"), _("Does a scripture book start on a new page, the same page as the previous book (if <65% of page has been used), or an odd page")),
    "PageFullFactor":     O("pagefullfactor", "LAY", (0.65,  0.30, 0.9, 0.05, 0.05, 2), r"\def{0}{{{1}}}", _("Page full factor"), 
                            _("This setting is related to how full a page needs to be to force the next book to start on a new page."),
                            valfn=lambda v: f2s(float(v or "0.65"))),
    "IntroPageAlign":     O("intropagealign", "LAY",
                            {"page": _("Next page"), "multi": _("No page breaks"), "odd": _("On an odd page"), "group": _("Grouped")}, r"\def{0}{{{1}}}",
                            _("Where to start a new intro page"), _("Does an intro page start on a new page, the same page as the previous book, an odd page, or group all adjacent intro pages into an odd paged group")),
    "bottomRag":          O("bottomrag", "LAY", (3, 0, 10, 1, 1, 0), "", _("Unbalanced Lines (Max)"),
                            _("Maximum number of unbalanced lines allowed in 2-column layout. Recommended range 1-5.")),
    "interlinestretch":   O("interlinestretch", "LAY", (2, 0, 10, .1, 1, 1), "", _("Variable line spacing maximum stretch"),
                            _("Maximum stretch to insert between lines in variable line spacing in pts")),
    "interlineshrink":    O("interlineshrink", "LAY", (0.3, 0, 3, .1, 1, 2), "", _("Variable line spacing maximum shrink"),
                            _("Maximum shrink to insert between lines in variable line spacing in pts")),
    "squashgridbox":      O("squashgrid", "LAY", True, None, _("No Top Space"), 
                            _("Don’t insert space above headings at the start of a column")),
    "lastbooknoeject":    O("lastnoeject", "LAY", False, None, _("Suppress pagebreak after bookend-final"), 
                            _("Revert to old behaviour of not ensuring that the whole of the last book is output before back-matter PDFs")),
    "NoteLineXoffset":    O("notelineoffset", "LAY", (3, 0.0, 100.0, 0.1, 2.0, 1), r"\def{0}{{{1}mm}}", _("Noteline offset (mm)"), 
                            _("Gap (mm) between noteline and text")),
    "NoteLineXmargin":    O("notelinemargin", "LAY", (10,0.0,100.0, 0.1, 2.0, 1), r"\def{0}{{{1}mm}}", _("Noteline margin (mm)"), 
                            _("Gap (mm) between noteline and edge of page")),
    "NoteLineRuleType":   O("notelinetype", "LAY", 
                            {"rule": _("Solid line"), "dots": _("Row of dots")}, r"\def{0}{{{1}}}", 
                            _("Noteline type"), _("Sometimes it is preferable to use a series of dots rather than a solid line.")),
    "NoteLineY":          O("noteliney", "LAY", (0, 0.00, 25.00, 0.10, 0.50, 2), r"\def{0}{{{1}mm}}",_("Noteline spacing (mm)"), 
                            _("Line spacing between notelines. When set to 0.00 the default line spacing of the document is used.")),
    "NoteLineLineMajor":  O("notelinemajor", "LAY", (0.5, 0.00, 10.00, 0.01, 0.01, 2), r"\def{0}{{{1}pt}}",_("Noteline width (major)"), 
                            _("Thickness (pt) of major notelines. Specify the colour on the Layout page.")),
                            # _("Thickness (pt) of major notelines. Specify the colour (R G B) with \\def\\NoteLineColMajor{0 0.5 0}")),
    # "NoteLineLineMinor":  O("notelineminor", "LAY", (0.3, 0.00, 10.00, 0.01, 0.01, 2) ,r"\def{0}{{{1}pt}}", _("Noteline width (minor)"), 
                            # _("Thickness (pt) of minor notelines. Specify the colour (R G B) with \\def\\NoteLineColMinor{0.5 0 0")),
    # "NoteLineMajorDiv":   O("notelinediv", "LAY", (0, 0, 100, 1, 5, 0), r"\def{0}{{{1}}}", _("Noteline subdivisions"), 
                            # _("Major noteline happens at the start then every this many lines after.")),
    "DoubleSided":          O("doublesided", "LAY", True, None, _("Double Sided Layout"), 
                            _("This setting can be disabled to turn off inner/outer margins, forcing the inner/outer gutter, and Notelines to always appear on the same side of the printed page.")),

    "MaxProcesses":         O("maxproc", "LAY", (int(cpu_count() * 0.9), 1, cpu_count(), 1, 1, 0), None, _("Maximum parallel processes"),
                            _("The maximum number of parallel processes to use for example when page filling")),
    "MaxFillTime":          O("maxfilltime", "LAY", (0, 0, 100, 0.1, 1, 1), None, _("Maximum Filling Time (mins)"),
                            _("Stop page filling a book after this many minutes")),

    #"versehyphen":        O("vhyphen", "CVS", True, None, _("Margin Verse Hyphens"), _("In marginal verses, do we insert a hyphen between verse ranges?")),
    #"versehyphenup":      O("vhyphenup", "CVS", False, None, _("Margin Verse Hyphen on first line"), _("Puts the margin verse range hyphen in bridged verses on the first line not the second")),
    "vhyphenmode":        O("vhyphenmode", "CVS", {"bottom": _("Always down"), "top": _("Always up"), "left": _("Up on left"), "right": _("Up on right"), "none": _("No hyphens")}, None, _("Position of marginal verse hyphen if any"), _("Insert or not a marginal verse hyphen in verse ranges, whether on the first or second line")),
    "marginalVerseIsMargin": O("mverseismargin", "CVS", False, None, _("Gutter space reduction for marginal verses"), _("If false, the space for marginal verses is taken from the column. If true, some space for marginal verses is taken from the margins or rule gutter")),
    "CalcChapSize":       O("calcchapsize", "CVS", True, None, _("Auto Calc Optimum Chapter Size"),
                            _("Attempt to automatically calculate drop chapter number size")),
    "NoHangVerseNumberOne": O("nohangvone", "CVS", True, None, _("Don't hang verse one beside a chapter (in poetry)"),
                              _("Hanging verses into a chapter number can result in clashes, depending on the after-chapter space. If so, then turn off hanging verse numbers for the first verse (in poetry only). ")),
    "HangVA":             O("hangva", "CVS", False, None, _("Alternate verse numbers also hang"),
                            _("If there is an alternative verse and the current verse is hanging, does the alternate hang?")),
    "AfterChapterSpaceFactor":  O("afterchapterspace", "CVS", (0.25, -0.20, 1.0, 0.01, 0.10, 2), r"\def{0}{{{1}}}", _("After chapter space factor"),
                            _("This sets the gap between the chapter number and the text following. The setting here is a multiple of the main body text size as specified in layout."),
                            valfn=lambda v: f2s(asfloat(v, 0.25) * 12)),
    "AfterVerseSpaceFactor": O("afterversespace", "CVS", (0.15, -0.20, 1.0, 0.01, 0.10, 2), r"\def{0}{{{1}}}", _("After verse space factor"),
                            _("This sets the gap between the verse number and the text following. The setting here is a multiple of the main body text size as specified in layout."),
                            valfn=lambda v:f2s(asfloat(v, 0.15) * 12)),

    "IndentAtChapter":    O("chapindent", "BDY", False, None, _("Allow Indent Para with Cutouts"),
                            _("Allow indented paragraphs at chapter start with cutouts")),
    "IndentAfterHeading": O("afterheadindent", "BDY", True, None, _("Allow Indent Para After Heading"),
                            _("Allow indented paragraphs following a heading")),
    "maxorphanlength":    O("maxorphanlength", "BDY", (8, 1, 20, 1, 1, 0), "", _("Maximum orphan word length"),
                            _("Maximum length of the word that will receive orphan protection at the end of a paragraph")),
    "badspacepenalty":    O("badsppen", "BDY", (100, -10000, 10000, 10, 100, 0), "{0}={1}", _("Bad space penalty"),
                            _("Penalty for a bad (but not impossible) place to break")),
    "OptionalBreakPenalty": O("optbkpen", "BDY", (300, 0, 10000, 10, 100, 0), r"\def{0}{{{1}}}", _("Optional break penalty"),
                              _("Penalty for the optional break")),
    "pretolerance":       O("pretolerance", "BDY", (100, -1, 10000, 10, 100, 0), "{0}={1}", _("Hyphenation threshold"),
                            _("Paragraph badness threshold before trying hyphenation. Set to -1 to always hyphenate")),
    "hyphenpenalty":      O("hyphenpenalty", "BDY", (50, -9999, 10000, 10, 100, 0), "{0}={1}", _("Penalty for inserting hyphen"),
                            _("Hyphenation penalty")),
    "doublehyphendemerits": O("doublehyphendemerits", "BDY", (10000, 0, 1000000, 1000, 10000, 0), "{0}={1}", _("Double hyphenation penalty"),
                              _("Penalty for consecutive hyphenation across two lines")),

    "RefLocLink":             O("userefloc", "BDY", True, None, _("Use loc attrib on ref to make a link"),
                            _('The ref character style can include an attribute like loc="GEN 1:2". Should this be used to make a clickable link?')),
    "hrefLink":             O("hreflink", "BDY", True, None, _("Use href-link attrib on jmp to make a link"),
                            _('The jmp character style can include an attribute like href-link="https://my.web.site/". Should this be used to make a clickable link?')),
    "URLLinkBorderstyle":      O("urllinkborderstyle","BDY",
                            {"underline":_("Underline only"),"none":_("No line"),"solid": _("Solid line"), "dots": _("Row of dots"), "dashed": _("Dashed line"), "unspecified":_("Viewer default")}, r"\def{0}{{{1}}}", 
                            _('Box style for URL links'), _('Active web links in PDFs are marked by either a box (solid, dashed or dotted line) or an underline. Your viewer probably has a default setting. Set the colour with \\def\\URLLinkBorderCol{0.9 0.5 0.5} or similar in ptxprint-mods.tex.')),
    "GOTOLinkBorderstyle":      O("gotolinkborderstyle","BDY",
                            {"underline":_("Underline only"),"none":_("No line"),"solid": _("Solid line"), "dots": _("Row of dots"), "dashed": _("Dashed line"), "unspecified":_("Viewer default")}, r"\def{0}{{{1}}}", 
                            _('Box style for GOTO links'), _('Active internal links in PDFs are marked by either a box (solid, dashed or dotted line) or an underline. Your viewer probably has a default setting. Set the colour with \\def\\GOTOLinkBorderCol{0.9 0.5 0.5} or similar in ptxprint-mods.tex.')),
    "AdvCompatGlyphMetrics": O("useglyphmetrics", "FNT", False, "", _("Use glyph metrics"),
                               _("PTXprint can use either the actual glyph metrics in a line or the font metrics to calculate line heights and depths. Font metrics gives more consistent results."),
                               valfn = lambda v:"%" if v else ""),
    "usesysfonts":        O("usesysfonts", "FNT", True, "", _("Use system fonts"),
                            _("Use fonts from your system as well as your project. Note that you need to restart PTXprint for this setting to take effect.")),
    "underlineThickness": O("underlinethickness", "FNT", (0.05,  0.01, 0.5, 0.01, 0.01, 2), r"\def{0}{{{1}}}", _("Underline thickness (em)"),
                            _("This sets the thickness of the text underline, (measured in ems)."),
                            valfn=lambda v: f2s(float(v or "0.05"))),
    "UnderlineLower":     O("underlineposition", "FNT", (0.10, -1.0 , 1.0, 0.01, 0.01, 2), r"\def{0}{{{1}em}}", _("Underline vertical position (em)"),
                            _("This sets how far (in ems) the underline is below the text and what it is relative to. If negative, it is the distance below the baseline. If positive (or zero), it is the distance below the bottom of any descenders."),
                            valfn=lambda v: f2s(float(v or "-0.1"))),
    "UnderlineSpaces":    O("underlnsp", "FNT", True, None, _("Underline Spaces"),
                            _("Underline spaces in underlined runs")),
    "LogFonts":           O("logfontusage", "FNT", False, None, _("Log font creation"),
                            _("Create <jobname>.fontusage in the local/ptxprint/<config>/ directory, which will list the page number and exact font definition when each new style is first used.")),

    "MidPageFootnotes":   O("midnotes", "NTS", False, None, _("Mid-Page Footnotes"),
                            _("Should footnotes go before a single-double column transition")),
    "FinalNotesDown":     O("fnotesdown", "NTS", False, None, _("Final Page Notes Down"),
                            _("Push notes on the final page to the bottom of the page")),
    "bookresetcallers":   O("bookresetcallers", "NTS", True, None, _("Reset Callers at Each Book"),
                            _("Re-start the footnote and cross-reference callers at the start of each book")),
    "notesEachBook":      O("neachbook", "NTS", True, None, _("Endnotes at Each Book"),
                            _("Output endnotes at the end of each book")),
    "newparnotes":        O("newparnotes", "NTS", False, None, _("Enhanced paragraphed footnotes"),
                            _("Paragraphed footnotes which allow \\fp to work and also the ifparnotes... controls below. Causes some spacing differences compared to old-style.")),
    "parnoteskillprevdepth": O("parntkillpd", "NTS", True, None, _("Remove depth above paragraphed notes"),
                               _("Kern away (kill) the glyph/font depth of note types before paragraphed notes, using the value of \\prevdepth")),
    "parnoteskilldepth":  O("parntkilldepth", "NTS", False, None, _("Remove depth after paragraphed notes"),
                            _("Kill the depth of (the last row of) paragraphed note styles. Paragraphed notes will use the margin as their baseline.")),
    "parnotesruletopskip": O("parntruletopskip", "NTS", False, None, _("Use grid not font/glyph height at rule"),
                             _("If true, the footnote rule is positioned relative to the hypothetical baseline above the topmost footnote, rather than relative to the glyph/font height.")),
    "parnotesmidtopskip": O("parntmidtopskip", "NTS", True, None, _("Use grid not font/glyph height between notes"),
                            _("If true, then the \\InterNoteSpace is relative to the hypothetical baseline above the topmost footnote, rather than the glyph/font height. \\InterNoteSpace is triggered between note styles.")),
    "FootNoteGlyphMetrics": O("fnxugm", "NTS", False, None, _("Use glyph height not font height in footnotes"),
                              _("Does the note use the font's descender design parameter, or the actual bottom of the glyph. If the former (and depth is not killed), then the bottom of notes have a common baseline across pages. If the latter, then the glyphs sit as close to the bottom margin as they can, which may permit an extra line of text.")),
    "lastnoteinterlinepenalty":  O("lastnoteinterlinep", "NTS", (10000, -9999, 10000, 10, 100, 0), "{0}={1}", _("Last Note: interlinepenalty"),
                                   _("Penalty for breaking between lines of the last footnote.")),
    "lastnotewidowpenalty": O("lastnotewidowp", "NTS", (10000, -9999, 10000, 10, 100, 0), "{0}={1}", _("Last Note: widowpenalty"),
                              _("Extra penalty for breaking at the last line of the last footnote.")),
    "lastnoteclubpenalty":  O("lastnoteclubp", "NTS", (10000, -9999, 10000, 10, 100, 0), "{0}={1}", _("Last Note: clubpenalty"),
                              _("Extra penalty for breaking at the first line of the last footnote.")),
    "lastnoteparpenalty":  O("lastnoteparp", "NTS", (100, -9999, 10000, 10, 100, 0), "{0}={1}", _("Last Note: penalty at par"),
                             _("Penalty for breaking at an explicit footnote-paragraph in the last footnote.")),
    "NoteShaveShortest":  O("nshaveshort", "NTS", (2, 0, 100, 1, 1, 0), r"\def{0}{{{1}}}", _("Split notes: Shortest note to shave"),
                            _("If footnotes might be shaved, how many lines must it be?")),
    "NoteShaveMin":       O("nshavemin", "NTS", (2, 0, 100, 1, 1, 0), r"\def{0}{{{1}}}", _("Split notes: min lines to move."),
                            _("If a footnote is being shaved (split onto next page), what is the minimum number of lines to move?")),
    "NoteShaveStay":      O("nshavestay", "NTS", (2, 0, 100, 1, 1, 0), r"\def{0}{{{1}}}", _("Split notes: note lines to stay"),
                            _("If a footnote is being shaved (split onto next page), how many lines of (all) notes must remain on the page?")),
    "FootnoteMulStS":       O("footnotemulsts", "NTS", (400, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Study note factor-Single column"),
                            _("To avoid needless cycles/underfull pages, what portion of a study note's height-estimate should TeX apply when gathering input in single-column mode? (100=10percent)")),
    "FootnoteMulStT":       O("footnotemulstt", "NTS", (800, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Study note factor-Two column"),
                            _("To avoid needless cycles/underfull pages, what portion of a study note's height-estimate should TeX apply when gathering input in two-column mode? (100=10percent)")),
    "FootnoteMulStD":       O("footnotemulstd", "NTS", (500, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Study note factor-Diglot"),
                            _("To avoid needless cycles/underfull pages, what portion of a study note's height-estimate should TeX apply when gathering diglot input? (100=10percent)")),
    "FootnoteMulS":       O("footnotemuls", "NTS", (400, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Footnote factor-Single column"),
                            _("To avoid needless cycles/underfull pages, what portion of a note's height-estimate should TeX apply when gathering input in single-column mode? (100=10percent)")),
    "FootnoteMulT":       O("footnotemult", "NTS", (800, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Footnote factor-Two column"),
                            _("To avoid needless cycles/underfull pages, what portion of a note's height-estimate should TeX apply when gathering input in two-column mode? (100=10percent)")),
    "FootnoteMulD":       O("footnotemuld", "NTS", (10, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Footnote factor-Diglot"),
                            _("To avoid needless cycles/underfull pages, what portion of a note's height-estimate should TeX apply when gathering diglot input? (100=10percent)")),
    "FootnoteMulC":       O("footnotemulc", "NTS", (1, 0, 2100, 1, 1, 0), r"\def{0}{{{1}}}", _("Footnote factor-Centre column"),
                            _("To avoid needless cycles/underfull pages, what portion of a note's height-estimate should TeX apply when gathering centre-column notes? (100=10percent)")),
    "marginnotesgap":     O("marginnotesgap", "NTS", (6, 0, 100, .1, 1, 1), None, _("Distance of margin notes from text"),
                            _("The size of the gap between the margin notes and the text")),

    "diglotBalNotes":         O("diglotbalnotes", "DIG", False, None, _("Balance diglot/polyglot notes"),
                            _("When there's a note on column R (for example), does that reduce the space from other columns?")),
    "diglotMergedNotesRTL":         O("mergednotesrtl", "DIG", False, None, _("Diglot/polyglot merged paragraphed notes are RTL"),
                            _("When merged notes are not shown as individual paragraphs, the result must be arranged as though RTL or LTR (however the individual notes are structured). This defines the paragraph alignment.")),
    "ReVersify":          O("reversify", "DIG", True, "", _("Adjust Versification of Projects"),
                            _("If versification differs between projects, adjust diglot/polyglot projects to match the primary (L) project.")),
    "ShowVPvrse":         O("showvpvrse", "DIG", True, "", _("Keep existing verse numbers (as \\vp)"),
                            _("When adjusting versification, show the original verse numbers in their new (adjusted) location.")),
    "ShowVPchap":         O("showvpchap", "DIG", True, "", _("Show old chapter numbers if changed (in \\vp)"),
                            _("When adjusting versification, show the adjusted chapter numbers (only) if they have changed.")),
    "VisTrace":           O("vistrace", "DIG", False, None, _("Show Diglot Trace Marks"),
                            _("Insert visible trace marks in diglot output")),
    "VisTraceExtra":      O("vistracex", "DIG", False, None, _("Extra Trace Mark Info"),
                            _("Add extra information to diglot trace marks. (debugging only - can alter layout)")),
    "DiglotColourPad":    O("diglotcolourpad", "DIG", (3, -20, 20, 1, 1, 0), r"\def{0}{{{1}pt}}", _("Diglot Shading Padding"),
                            _("The amount of side padding (pt) on the shaded background of a diglot")),
    "TextBorderMode":     O("textbordermode", "DIG",
                            {"1": _("Borders start at body text"), "0": _("Borders include book intros"), "2": _("Wide book intros for per-column textborders")}, r"{0}={1}",
                            _("How does text-border behave in diglots?"), _("Historically, diglot text-borders put the border around book introductions. This control allows that (substandard) behaviour to be chosen, and also allows  experimental code to make books with per-column textborders use full-width text for introductory text.")),
    "GrowUnprintableLimit":           O("growunprintable", "DIG", (2,-1,10,1,1,0), r"{0}={1}",  _("Unprintable page recovery."),
                            _("If notes / figures make a page unprintable: -1: immediately stop; 0: print failed contents and try to struggle on; >0 grow page height by up to N lines.")),
    "PageFullTest":       O("pagefulltest", "DIG", {"A":_("1xBiggest baseline"), "B":_("2xSmallest baseline"),"C":_("2xBiggest baseline"), "D":_("3xSmallest baseline")}, r"\let{0}={0}{1}",  _("Page-full test."),
                            _("When a (non-title) chunk has finished, the amount of unused space below which diglot will immediately output a page,  rather than trying to fit the next chunk. (irrespective of how short it is). Higher values encourage underfilled pages, but can prevent orphaning of the 1st line of poetry.")),
    "figlocleft":         O("figleft", "PIC", True, None, _("Default Figures Top Left"),
                            _("Default figure positions to top left")),
    "CaptionRefFirst":    O("captreffirst", "PIC", False, None, _("Ref Before Caption"),
                            _("Output reference before caption")),
    "CaptionFirst":       O("captfirst", "PIC", False, None, _("Show Caption Before Image"),
                            _("Output caption before image")),
    "cutouterpadding":    O("cutouterpadding", "PIC", (10,  0, 50, 1,  5,  0), r"\def{0}{{{1}}}", _("Space (pt) beside cutout/sidebar"),
                            _("This sets the default gap (pt) between the body text and the side of a figure/sidebar in a cutout.")),
    "FigCaptionAdjust":   O("captionadj", "PIC", (0, -10, 20, 1, 5, 0), r"\def{0}{{{1}pt}}", _("Space between picture & caption"),
                            _("Increase/Reduce the gap between figures and their captions")),
    "DefaultSpaceBeside": O("spbeside", "PIC", (10, 0, 100, 1, 5, 0), r"\def{0}{{{1}pt}}", _("Default space beside picture"),
                            _("Picture horizontal margin*2")),
    "AllPicCredits":      O("allpicredits", "PIC", False, "", _("Show comprehensive illustration credits"),
                            _("Instead of using the catch-all phrasing 'All other illustrations by...' show a comprehensive list of every artist and all pages that contain their illustrations.")),

    "DropActions":        O("noactions", "PDF", False, None, _("No PDF Bookmarks"),
                            _("Don’t output PDF bookmarks")),
    "Actions":            O("actions", "PDF", True, None, _("Allow Active Links in PDF"),
                            _("Make links active inside PDF")),
    "refbookmarks":       O("refbkmks", "PDF", False, None, _("Use Book Codes in PDF Bookmarks"),
                            _("Use book codes instead of book names in bookmarks")),
    "NoTransparency":     O("notransparent", "PDF", False, None, _("Disable Transparency in PDF"),
                            _("Disable transparency output in PDF")),
    "MarkAdjustPoints":   O("showadjpoints", "PDF", False, None, _("Show adjust points"),
                            _("Show adjust points in the margin of the text.")),
    "MarkTriggerPoints":  O("mktrigpts", "PDF", False, "", _("Mark Trigger Points"),
                            _("Display trigger points in output")),
    "ParaLabelling":      O("showusfmcodes", "PDF", False, "", _("Show USFM codes"),
                            _("Show the USFM markers in the margin beside paragraphs.")),
    "ShowHboxErrorBars":  O("showhboxerrorbars", "PDF", False, "", _("Show Error Bars For Overfull Lines"),
                            _("Enable this option to have TeX make overfull lines stand out."),
                            valfn = lambda v:"%" if v else ""),
 # s_spineOverlapBack
    "spineOverlapBack":   O("spineoverlapback", "PDF", (0, 0.00, 50.00, 0.50, 1.00, 1), "", _("Spine Overlap onto Back Cover (mm)"),
                            _("If you want the spine graphic or colour to spill over onto the back cover page, then set the amount of overlap here.")),
 # s_spineOverlapFront
    "spineOverlapFront":  O("spineoverlapfront", "PDF", (0, 0.00, 50.00, 0.50, 1.00, 1), "", _("Spine Overlap onto Front Cover (mm)"),
                            _("If you want the spine graphic or colour to spill over onto the front cover page, then set the amount of overlap here.")),
 # s_coverBleed
    "Bleed":              O("bleed", "PDF", (5, 0.00, 25.00, 0.50, 1.00, 1), "", _("Cover Bleed (mm)"),
                            _("Bleed is the section of artwork that goes beyond where the paper is cut. This ensures that the image goes right to the edge of the cover after it has been trimmed.")),
 # s_coverArtBleed
    "ArtBleed":           O("artbleed", "PDF", (0, 0.00, 25.00, 0.50, 1.00, 1), "", _("Hard Cover Art Bleed (mm)"),
                            _("Art Bleed is specifically for hard cover binding and is the setting which enables images to go beyond the size of the cover in order to wrap around the hard cover and stuck down under the inner backing sheet.")),

    # "ProperCase":         O("lowercase", "PDF", False, "", _("Title"),
                            # _("Description in Tooltip")),

    "autoUpdateDelay":    O("autoupdatedelay", "PRV", (3, 0.0, 120.0, 0.1, 1.0, 1), "", _("Auto-update Delay (seconds)"),
                            _("Right-clicking again on the PDF within this time (3 second default) will prevent the Auto-update from running.")),
    "ShrinkTextStep":     O("shrinktextstep", "PRV", (1, 1, 5, 1, 1, 0), "", _("Shrink Text Step Value (%)"),
                            _("Step Value to shrink text using right-click context menu adjustment.")),
    "ShrinkTextLimit":    O("shrinktextlimit", "PRV", (95, 85, 100, 1, 5, 0), "", _("Minimum Text Shrink (%)"),
                            _("Limit how much text can shrink to using right-click context menu adjustment.")),
    "ExpandTextStep":     O("expandtextstep", "PRV", (1, 1, 5, 1, 1, 0), "", _("Expand Text Step Value (%)"),
                            _("Step Value to expand text using right-click context menu adjustment.")),
    "ExpandTextLimit":    O("expandtextlimit", "PRV", (105, 100, 115, 1, 5, 0), "", _("Maximum Text Expand (%)"),
                            _("Limit how much text can expand to using right-click context menu adjustment.")),
    "BadSpaces":          O("spaceEms", "PRV", (1.3, 0, 10, 0.1, 0.1, 1), "", _("Bad Space minimum width (em)"),
                            _("Minimum width for a bad space. 0 says to calculate for the 20 worst spaces in the doc")),
    "BadCharSpaces":      O("charSpaceEms", "PRV", (0.3, 0, 1, 0.01, 0.1, 2), "", _("Bad intercharacter space minimum width (em)"),
                            _("Minimum width for a bad inter character space.")),
    "CollisionPrecise":   O("collisionPrecise", "PRV", False, "", _("Precise collisions"),
                            _("Only show precise collisions between glyphs rather than overlapping bounding boxes - slow")),
    "PaddingWidth":       O("paddingwidth", "PRV", (0.5, -1.0, 5.0, 0.1, 0.1, 1), "", _("Collision Detection Padding (pt)"),
                            _("Minimum space between bounding boxes of glyphs before a collision is flagged.")),
    "RiverThreshold":     O("riverthreshold", "PRV", (3.0, 1.0, 1000, 0.1, 1, 1), "", _("River Detection Threshold (em)"),
                            _("The sum of all the widths in the river must be above this for the river to be detected")),
    "RiverMinMaxWidth":   O("riverminmaxwidth", "PRV", (1, 0.1, 5, 0.1, 1, 1), "", _("River Detection minimum required maximum width (em)"),
                            _("Minimum width required for the widest part of the river")),
    "RiverWidth":         O("riverminwidth", "PRV", (0.5, 0.1, 5, 0.1, 1.0, 1), "", _("River Detection minimum width (em)"),
                            _("Minimum width of any space in a river for it to be included")),
    "RiverGap":           O("rivergap", "PRV", (0.4, 0, 5, 0.1, 1.0, 1), "", _("River Detection maximum line leading (em)"),
                            _("Any lines separated by a gap greater than this will be considered not to be in the same river")),
    "RiverOverlap":       O("riveroverlap", "PRV", (0.4, -5, 5, 0.1, 0.1, 1), "", _("River Detection minimum overlap (em)"),
                            _("Minimum overlap in ems required for two spaces above each other to be considered part of the same river")),

    # Translators: "page filler" = the Automatic Page Filler feature. Please translate these terms the
    # same way in every string below: page filler, paragraph, stretch, shrink, word space, failed page.
    # Page filler settings: the ones most likely to need changing first, the most obscure last;
    # then the diglot and polyglot ones, in the same way
    "pbtimeout":          O("pbtimeout", "APF", (180, 0, 1000, 1, 10, 0), "", _("Time limit for the whole job (minutes)"),
                            _("The page filler works on all the books together. When this time is reached, the page filler stops. "
                              "A book that is not finished keeps the pages that are already filled. "
                              "Usually this affects only the longest book.\n"
                              "Higher: more time to find a good layout for every page.")),
    "pbSpacingTol":       O("pbspacingtol", "APF", (1.0, 0, 10, 0.01, 1, 2), "", _("Widest word space allowed (× text size)"),
                            _("When the page filler stretches a paragraph, the average space between words must not be wider than this. "
                              "1.0 = as wide as the text size. A normal word space is about 0.3 to 0.5.\n"
                              "Right-click a paragraph in the preview to see its average word space (␣); set this to 1.5 to 2 times that.\n"
                              "Higher: easier to fill pages, but the text can look too spread out.\n"
                              "Lower: tighter, better-looking text, but pages are harder to fill and take longer.\n"
                              "Affects: Quality and Speed.")),
    "pbBackTrack":        O("pbbacktrack", "APF", (4, 0, 10, 1, 1, 0), "", _("Earlier pages to retry"),
                            _("If the page filler cannot fill a page, it backtracks to the page before and tries a different layout there. "
                              "This is the largest number of pages it can backtrack.\n"
                              "Higher: fewer failed pages, but much slower.\n"
                              "Lower: faster, but more pages may fail. 0 = never backtrack (fastest).\n"
                              "Affects: Speed.")),
    "pbMaxr":             O("pbmaxr", "APF", (6, 1, 10, 1, 1, 0), "", _("Paragraphs to adjust on each page"),
                            _("The largest number of paragraphs on one page that the page filler may stretch or shrink. "
                              "Each poetry line (\\q1, \\q2 …) counts as one paragraph. "
                              "Each extra paragraph doubles the number of layouts the page filler tries.\n"
                              "Higher: more ways to fill each page, so fewer failed pages, but each page takes longer.\n"
                              "Lower: faster, but more pages may fail.\n"
                              "Affects: Speed.")),
    "pbExpansion":        O("pbexpcost", "APF", (1.0, -5, 5, 0.1, 1, 1), "", _("Penalise shrink or stretch"),
                            _("Tells the page filler whether to make the letters of a paragraph narrower or wider when both are possible.\n"
                              "Positive numbers: penalise wider letters (so the text prefers narrower letters).\n"
                              "Negative numbers: penalise narrower letters (so the text prefers wider letters).\n"
                              "0: no preference.\n"
                              "A bigger number (+ or −) means a higher penalty.\n"
                              "This setting only changes the width of the letters. It does not change how often "
                              "the page filler asks a paragraph to take one line more or one line fewer.\n"
                              "Affects: Quality.")),
    "pbExpandBadness":    O("pbexpbad", "APF", (1.0, 0, 10, 0.1, 1, 1), "", _("Keep paragraphs close to normal width"),
                            _("The page filler prefers small changes to a paragraph over big changes. "
                              "This setting controls how strong that preference is. "
                              "Higher: the page filler tries small changes first, so the text looks more even.\n"
                              "Lower: the page filler accepts big changes more easily.\n"
                              "Affects: Quality.")),
    "pbContrast":         O("pbcontrast", "APF", (3, 0, 20, 0.1, 1, 1), "", _("Keep neighbouring paragraphs alike"),
                           _("The page filler compares each paragraph it changes with the paragraphs before and after it. "
                             "It tries to avoid a very stretched paragraph next to a very shrunk one.\n"
                             "Higher: neighbouring paragraphs look more alike, so the page looks more even.\n"
                             "Lower: neighbouring paragraphs can look more different.\n"
                             "Affects: Quality.")),
    "pbpolyimbalance":    O("pbpolyimbalance", "APF", (1.0, 0, 10, 0.1, 1, 1), "", _("The cost of imbalance in a polyglot slice"),
                            _("How important it is for the columns of a slice (the same verses in each language) to end level.\n"
                              "Each extra line of gap counts half as much again as the first.\n"
                              "Higher: work hard to balance every slice, even if some paragraphs look less good.\n"
                              "Lower: how good the paragraphs look matters more, so a slice may be left with a gap.\n"
                              "Only relevant to diglot and polyglot projects")),
    "pbpolyfillslices":   O("pbpolyfillslices", "APF", False, "", _("Fill polyglot slices regardless of 1 line gaps"),
                            _("Normally a glot is only stretched or shrunk to end level with its slice, and never\n"
                              "so as to leave a gap of 1 line, which looks like a mistake.\n"
                              "On: fill slices as much as possible: a gap may be narrowed, even to 1 line.\n"
                              "Headings are never made to wrap differently just to narrow a gap.\n"
                              "Only relevant to diglot and polyglot projects")),
    "pbpolybudget":       O("pbpolybudget", "APF", (20, 0, 500, 1, 10, 0), "", _("Most tries to fill a polyglot page"),
                            _("The most layout runs spent trying to fill one page; earlier pages, when going back\n"
                              "to fill it from a different start, get half as many each. A page that can be\n"
                              "filled usually is within a few tries, so this mostly limits the time spent on\n"
                              "pages that cannot be. A page where one glot reaches the foot is kept as the best\n"
                              "layout found, not counted as failed.\n"
                              "Higher: a few more pages may be filled, at a cost in time.\n"
                              "Lower: faster, but more pages may be left short.\n"
                              "0: no limit.\n"
                              "Only relevant to diglot and polyglot projects")),
#    "pbStrict":           O("pbstrict", "APF", False, "", _("Add strict layout constraints"), _("Ensure things like \\q2 don't start a column")),

    "TOCthreetab":        O("tocthreetab", "OTH", True, None, _("Use \\toc3 for Tab Text"),
                            _("Use \\toc3 for tab text if no \\zthumbtab")),
    # "AttrMilestoneMatchesUnattr": O("attrmsmatchunattr", "OTH", False, "", _("Apply Underlying Attributes to Milestones"), _("Should styling specified for a milestone without an attribute be applied to a milestones with an attribute? If true, then styling specified for an e.g. \qt-s\* is also applied to \qt-s|Pilate\*.")),
    "tildenbsp":          O("tildenbsp", "OTH", True, None, _("Tilde is No Break Space"),
                            _("Treat ~ as non breaking space")),
    "removextreflinks":   O("removextreflinks", "OTH", True, "", _("Remove \\ref ... \\ref* links"),
                            _("USFM 3.2 allows additional reference links to be inserted as part of \\xt ... \\xt* markup. This frequently appear in DBL text bundles, but are unhandled by PTXprint. Allow these to be removed from the USFM prior to typesetting.")),
    "BookEndDecorationSkip":   O("bedskip", "OTH", (16, -100, 100, 1, 1, 0), r"\def{0}{{{1}pt}}", _("End decoration skip"),
                                 _("The gap between the end of the book and the book-end decoration")),
    "vertThumbtabVadj":   O("thumbvvadj", "OTH", (-2, -10, 50, 1, 5, 0), r"\def{0}{{{1}pt}}", _("Thumbtab rotated adjustment"),
                            _("Shift thumbtab text")),

}                          # (default, lower, upper, stepIncr, pageIncr, decPlaces)

def widgetName(opt):
    t = opt.val
    if isinstance(t, bool):
        pref = "c_"
    elif isinstance(t, tuple):
        pref = "s_"
    elif isinstance(t, dict):
        pref = "fcb_"
    return pref + opt.ident

class TeXpert:
    section = "texpert"

    @classmethod
    def defaults(self):
        """ The value each TeXpert control starts with, keyed by control name.
            Headless there are no controls, so the view starts from these;
            otherwise unset settings would be None and get saved as such. """
        res = {}
        for opt in texpertOptions.values():
            n = widgetName(opt)
            if n.startswith("c_"):
                res[n] = opt.val
            elif n.startswith("s_"):
                res[n] = f2s(float(opt.val[0]))
            elif n.startswith("fcb_"):
                res[n] = list(opt.val.keys())[0]
        return res

    @classmethod
    def saveConfig(self, config, view, diff=None):
        for opt in texpertOptions.values():
            n = widgetName(opt)
            v = view.get(n)
            if n.startswith("c_") and v is None:
                v = opt.val
            if n.startswith("c_"):
                incl = v != opt.val
            elif n.startswith("s_"):
                incl = asfloat(v, None) != float(opt.val[0])
            elif n.startswith("fcb_"):
                incl = v != list(opt.val.keys())[0]
            else:
                incl = False
            if incl:
                view._configset(config, "{}/{}".format(self.section, opt.ident), v, diff=diff)

    @classmethod
    def loadConfig(self, config, view, defaults=True):
        for opt in texpertOptions.values():
            if not defaults and not config.has_option(self.section, opt.ident):
                continue    # overlay configs only override what they mention
            n = widgetName(opt)
            default = opt.val
            if isinstance(default, (tuple, list)):
                default = default[0]
            if n.startswith("c_"):
                v = strtobool(config.get(self.section, opt.ident, fallback=default))
            elif n.startswith("s_"):
                v = asfloat(config.get(self.section, opt.ident, fallback=default), default)
            elif n.startswith("fcb_"):
                default = list(opt.val.keys())[0]
                v = config.get(self.section, opt.ident, fallback=default)
            else:
                v = None
            if v is not None:
                view.set(n, v, skipmissing=True)

    @classmethod
    def generateOutput(self, opt, k, v, default=None):
        out = opt.output
        if out is None:
            out=default
        if callable(out):
            return out(k, v)
        elif isinstance(out, str):
            return out.format("\\"+k, v)
        return ("")

    @classmethod
    def generateTeX(self, view):
        res = []
        for k, opt in texpertOptions.items():
            n = widgetName(opt)
            v = view.get(n)
            if opt.valfn:
                v = opt.valfn(v)
            logger.debug(f"TeXpert({n})={v} was {opt.val}")
            if n.startswith("c_"):
                if v is not None and opt.val != v:
                    res.append(self.generateOutput(opt, k, v,
                                default=lambda k,v: "\\{}{}".format(k, "true" if v else "false")))
            elif n.startswith("s_"):
                if v is not None and float(v) != opt.val[0]:
                    res.append(self.generateOutput(opt, k, v))
            elif n.startswith("fcb_"):
                if v is not None and v != list(opt.val.keys())[0]:
                    res.append(self.generateOutput(opt, k, v, default=r"\def{0}{{{1}}}"))
        return "\n".join(line for line in res if line)

    @classmethod
    def opts(self):
        for k, opt in texpertOptions.items():
            yield (k, opt, widgetName(opt))

    @classmethod
    def hasopt(self, n):
        """ Whether n names a TeXpert option, as its control's name does after the prefix (s_, c_, fcb_) """
        return any(opt.ident == n for opt in texpertOptions.values())
