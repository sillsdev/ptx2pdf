#!/usr/bin/python3

import sys, os, re, regex, subprocess, traceback, ssl, queue, stat
try:
    import gi
except ModuleNotFoundError:
    print("PTXprint is in an environment where it can only run headless. Make sure -P is in the command line options")
    sys.exit(1)
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('Poppler', '0.18')
gi.require_version('GtkSource', '3.0')
from shutil import rmtree, copy2
import datetime, time, locale, urllib.request, json, hashlib, argparse
from ptxprint.utils import universalopen, refKey, refSort, chgsHeader, saferelpath, startfile, uiLangCode, hdrColumn
from gi.repository import Gdk, Gtk, Pango, GObject, GLib, GdkPixbuf

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    # sys.stdout = open(os.devnull, "w")
    # sys.stdout = open("D:\Temp\ptxprint-sysout.tmp", "w")
    # sys.stderr = sys.stdout
    pass
else:
    gi.require_version('GtkSource', '3.0')
from gi.repository import GtkSource, Poppler, Gio
import cairo

import xml.etree.ElementTree as et
from ptxprint.font import TTFont, initFontCache, fccache, FontRef
from ptxprint.view import ViewModel, Path
from ptxprint.version import VersionStr, GitVersionStr
from ptxprint.gtkutils import getWidgetVal, setWidgetVal, setFontButton, doError
from ptxprint.utils import APP, setup_i18n, xdvigetpages, allbooks, books, \
            bookcodes, chaps, print_traceback, pt_bindir, pycodedir, getcaller, runChanges, \
            _, f_, textocol, _allbkmap, coltotex, UnzipDir, convert2mm, extraDataDir, getPDFconfig, \
            _categoryColors, _bookToCategory, getResourcesDir, find_pt_candidates, f2s, BuildParams
from ptxprint.ptsettings import ParatextSettings
from ptxprint.gtkpiclist import PicList, dispLocPreview, getLocnKey
from ptxprint.piclist import Piclist, newBase
from ptxprint.gtkstyleditor import StyleEditorView
from ptxprint.styleditor import aliases
from ptxprint.runjob import isLocked, unlockme
from ptxprint.texmodel import TexModel
from ptxprint.modelmap import ModelMap
from ptxprint.minidialog import MiniDialog
from ptxprint.dbl import UnpackBundle, GetDBLName
from ptxprint.texpert import TeXpert
from ptxprint.picselect import ThumbnailDialog, unpackImageset, getImageSets, setupCatalog
from ptxprint.publications import PublicationsView
from ptxprint.hyphen import Hyphenation
from ptxprint.accelerate import onTextEditKeypress
from ptxprint.gtkadjlist import AdjListView
from ptxprint.pdf_viewer import PDFViewer, Paragraphs
from ptxprint.manualhelp import ManualHelp
from ptxprint.tatweel import TatweelDialog
from ptxprint.gtkpolyglot import PolyglotSetup
from ptxprint.gtkfont import setupGtkFonts
from ptxprint.report import Report
from ptxprint.gtktesting import GtkTester
from ptxprint.printers import init_printers, comparePrinterPrices
from ptxprint.multiprint import MultiPrint
from ptxprint.bookProgressDlg import BookProgressDialog
from ptxprint.wizards.cover.coverwizard import CoverWizardApp
from ptxprint.wizards.configuration import launchWizard
from ptxprint.configtemplates import TemplateList, installAddon

import ptxprint.scriptsnippets as scriptsnippets
import configparser, logging, threading, time
import webbrowser
import unicodedata
from threading import Thread
from base64 import b64encode, b64decode
from io import BytesIO
from dataclasses import dataclass, asdict
# import zipfile
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED
from usfmtc.reference import Ref, Environment
from collections import defaultdict
from functools import partial


logger = logging.getLogger(__name__)

ssl._create_default_https_context = ssl._create_unverified_context
pdfre = re.compile(r".+[\\/](.+\.pdf)")


# xmlstarlet sel -t -m '//iso_15924_entry' -o '"' -v '@alpha_4_code' -o '" : "' -v '@name' -o '",' -n /usr/share/xml/iso-codes/iso_15924.xml
# but remove everything not in the range 100-499
_allscripts = { "Zyyy" : "Default", "Adlm" : "Adlam", "Aghb" : "Caucasian Albanian", "Ahom" : "Ahom, Tai Ahom", 
    "Arab" : "Arabic", "Armi" : "Imperial Aramaic", "Armn" : "Armenian", "Avst" : "Avestan",
    "Bali" : "Balinese",
    "Bamu" : "Bamum", "Bass" : "Bassa Vah", "Batk" : "Batak", "Beng" : "Bengali", "Bhks" : "Bhaiksuki", "Bopo" : "Bopomofo",
    "Brah" : "Brahmi", "Brai" : "Braille", "Bugi" : "Buginese", "Buhd" : "Buhid",
    "Cakm" : "Chakma", "Cans" : "Canadian Aboriginal Syllabics",
    "Cari" : "Carian", "Cham" : "Cham", "Cher" : "Cherokee", "Chrs" : "Chorasmian", "Copt" : "Coptic", 
    "Cpmn" : "Cypro-Minoan", "Cprt" : "Cypriot", "Cyrl" : "Cyrillic",
    "Deva" : "Devanagari", "Diak" : "Dives Akuru",  "Dogr" : "Dogra", "Dsrt" : "Deseret (Mormon)",
    "Elba" : "Elbasan", "Elym" : "Elymiac", "Ethi" : "Ethiopic (Geʻez)",
    "Geor" : "Georgian (Mkhedruli)", "Glag" : "Glagolitic", "Gong" : "Gunjala-Gondi", "Gonm" : "Masaram-Gondi",
    "Goth" : "Gothic", "Gran" : "Grantha", "Grek" : "Greek", "Gujr" : "Gujarati", "Guru" : "Gurmukhi",
    "Hang" : "Hangul (Hangŭl, Hangeul)", "Hano" : "Hanunoo (Hanunóo)", 
    "Hans" : "Han (Simplified)", "Hant" : "Han (Traditional)", "Hatr" : "Hatran", "Hebr" : "Hebrew",
    "Hira" : "Hiragana", "Hmng" : "Pahawh-Hmong",
    "Hung" : "Old Hungarian (Runic)",
    "Ital" : "Old Italic (Etruscan, Oscan)",
    "Java" : "Javanese",
    "Kali" : "Kayah-Li", "Kana" : "Katakana", "Kawi" : "Kawi", "Khar" : "Kharoshthi",
    "Khmr" : "Khmer", "Khoj" : "Khojki", "Kits" : "Khitan (small)", "Knda" : "Kannada",
    "Kthi" : "Kaithi",
    "Lana" : "Tai Tham (Lanna)", "Laoo" : "Lao",
    "Latn" : "Latin", "Leke" : "Leke", "Lepc" : "Lepcha (Róng)", "Limb" : "Limbu", "Lina" : "Linear A",
    "Linb" : "Linear B", "Lisu" : "Lisu (Fraser)", "Lyci" : "Lycian", "Lydi" : "Lydian",
    "Mahj" : "Mahajani", "Maka" : "Makasar", 
    "Mand" : "Mandaic, Mandaean", "Mani" : "Manichaean", "Marc" : "Marchen", "Medf" : "Medefaidrin",
    "Mend" : "Mende Kikakui", "Merc" : "Meroitic Cursive", "Mero" : "Meroitic Hieroglyphs", 
    "Mlym" : "Malayalam", "Mong" : "Mongolian", "Mroo" : "Mro, Mru", "Mtei" : "Meitei-Mayek", "Mult" : "Multani", 
    "Mymr" : "Myanmar (Burmese)",
    "Nagm" : "Nag Mundari", "Nand" : "Nandinagari", "Narb" : "North Arabian (Ancient)", "Nbat" : "Nabataean", "Newa" : "New (Newar, Newari)",
    "Nkoo" : "N’Ko", "Nshu" : "Nüshu",
    "Ogam" : "Ogham", "Olck" : "Ol Chiki (Ol Cemet’, Santali)", 
    "Orkh" : "Old Turkic, Orkhon Runic", "Orya" : "Oriya", "Osge" : "Osage", "Osma" : "Osmanya", "Ougr" : "Old Uyghur", 
    "Palm" : "Palmyrene",
    "Pauc" : "Pau Cin Hau", "Perm" : "Old Permic", "Phag" : "Phags-pa", "Phli" : "Inscriptional Pahlavi", "Phlp" : "Psalter Pahlavi",
    "Phnx" : "Phoenician", "Plrd" : "Miao (Pollard)", "Prti" : "Inscriptional Parthian",
    "Rjng" : "Rejang (Redjang, Kaganga)", "Rohg" : "Hanifi Rohingya",
    "Runr" : "Runic",
    "Samr" : "Samaritan", "Sarb" : "Old South Arabian", "Saur" : "Saurashtra", "Shaw" : "Shavian (Shaw)", 
    "Shrd" : "Sharada", "Sidd" : "Siddham, Siddhamātṛkā", "Sind" : "Sindhi, Khudawadi", "Sinh" : "Sinhala",
    "Sogd" : "Sogdian", "Sogo" : "Old Sogdian", "Sora" : "Sora-Sompeng",
    "Sund" : "Sundanese", "Sylo" : "Syloti Nagri", "Syrc" : "Syriac",
    "Tagb" : "Tagbanwa", "Takr" : "Takri, Ṭāṅkrī", "Tale" : "Tai Le", "Talu" : "New-Tai-Lue", 
    "Taml" : "Tamil", "Tavt" : "Tai Viet", "Telu" : "Telugu", "Tfng" : "Tifinagh (Berber)",
    "Tglg" : "Tagalog (Baybayin, Alibata)", "Thaa" : "Thaana", "Thai" : "Thai", "Tibt" : "Tibetan", "Tirh" : "Tirhuta", "Tnsa" : "Tangsa",
    "Vaii" : "Vai", "Vith" : "Vithkuqi",
    "Wara" : "Warang-Citi", "Wcho" : "Wancho", "Xpeo" : "Old Persian",
    "Yezi" : "Yezidi", "Yiii" : "Yi",
    "Zanb" : "Zanabazar Square", "Zzzz" : "Uncoded script"
}

_cjkLangs = {
    "Hang" : "zh",  # "Hangul (Hangŭl, Hangeul)",
    "Hani" : "zh",  # "Han (Hanzi, Kanji, Hanja)",
    "Hano" : "zh",  # "Hanunoo (Hanunóo)",
    "Hans" : "zh",  # "Han (Simplified)",
    "Hant" : "zh",  # "Han (Traditional)"
    "Hrkt" : "ja",  # "Japanese (Hiragana+Katakana)",
    "Jamo" : "ja",  # "Jamo (subset of Hangul)",
    "Jpan" : "ja",  # "Japanese (Han+Hiragana+Katakana)"
    "Kore" : "ko"   # "Korean (Hangul+Han)",

  # "Hanb" : "zh",  # "Han with Bopomofo",
  # "Khmr" : "km",  # "Khmer",
  # "Mymr" : "my",  # "Myanmar (Burmese)",    
  # "Thai" : "th"   # "Thai"
}
# Note that ls_digits (in the glade file) is used to map these "friendly names" to the "mapping table names" (especially the non-standard ones)
_alldigits = [ "Default", "Adlam", "Ahom", "Arabic-Indic", "Balinese", "Bengali", "Bhaiksuki", "Brahmi", "Chakma", "Cham", "Devanagari", 
    "Ethiopic", "Extended-Arabic", "Fullwidth", "FixHyphens-Non", "Gujarati", "Gunjala-Gondi", "Gurmukhi", "Hanifi-Rohingya", "Hebrew", "Javanese", "Kannada", 
    "Kayah-Li", "Khmer", "Khudawadi", "Lao", "Lepcha", "Limbu", "Malayalam", "Masaram-Gondi", "Meetei-Mayek", "Modi", "Mongolian", 
    "Mro", "Myanmar", "Myanmar-Shan", "Myanmar-Tai-Laing", "New-Tai-Lue", "Newa", "Nko", "Nyiakeng-Puachue-Hmong", "Ol-Chiki", "Oriya", 
    "Osmanya", "Pahawh-Hmong", "Rumi", "Saurashtra", "Sharada", "Sinhala-Lith", "Sora-Sompeng", "Sundanese", "Tai-Tham-Hora", 
    "Tai-Tham-Tham", "Takri", "Tamil", "Telugu", "Thai", "Tibetan", "Tirhuta", "Vai", "Wancho", "Warang-Citi", "Western-Cham"]

_progress = {
    'gp' : _("Gathering pics..."),
    'pr' : _("Processing..."),
    'lo' : _("Laying out..."),
    'xp' : _("Making PDF..."),
    'fn' : _("Finishing..."),
    'al' : _("Analyzing Layout...")
}

_ui_minimal = """
btn_menu bx_statusBar t_find
btn_menu_showPDF l_menu_showPDF
btn_menu_level btn_menu_lang btn_menu_feedback  btn_menu_donate l_menu_level l_menu_uilang
fcb_filterXrefs c_quickRun
tb_Basic lb_Basic
fr_projCopyLcns
fr_scope l_project fcb_project l_projectFullName r_book_single ecb_book 
l_chapfrom l_chapto t_chapfrom t_chapto 
r_book_multiple btn_chooseBooks ecb_booklist 
fr_savedLayout l_cfgName ecb_savedConfig t_savedConfig btn_saveConfig btn_lockunlock t_password
t_configName l_configNameMsg c_overwriteConfig btn_cfg_ok btn_cfg_cancel tv_cfgTemplates btn_addTemplates
l_cfgTemplateDesc img_cfgTemplatePreview scr_configNameMsg
tb_Layout lb_Layout
fr_pageSetup l_pageSize ecb_pagesize l_fontsize s_fontsize
fr_2colLayout c_doublecolumn gr_doubleColumn c_verticalrule 
tb_Font lb_Font
fr_FontConfig l_fontR bl_fontR tv_fontFamily fcb_fontFaces t_fontSearch 
tb_Help lb_Help
fr_Help
r_generate_selected l_generate_booklist r_generate_all c_randomPicPosn
l_statusLine btn_dismissStatusLine
l_artStatusLine
s_pdfZoomLevel btn_page_first btn_page_previous t_pgNum btn_page_next btn_page_last
bx_history btn_history_back btn_history_backlist btn_history_forwardlist btn_history_forward
b_reprint l_pdfContents l_pdfPgCount l_pdfPgsSprds tv_pdfContents l_manualContents tv_manualContents
l_techFAQ lb_userManual
c_pdfadjoverlay c_pdfparabounds c_bkView scr_previewPDF scr_previewPDF bx_previewPDF
btn_prvOpenFolder btn_prvSaveAs btn_prvOpen btn_prvPrint
btn_showSettings
""".split() # btn_reloadConfig   btn_imgClearSelection

_ui_enable4diglot2ndary = """
ex_copyright ecb_licenseText
l_fontB bl_fontB l_fontI bl_fontI l_fontBI bl_fontBI 
tb_NotesRefs lb_NotesRefs tb_general
tb_footnotes c_includeFootnotes l_fnPos  c_fneachnewline
tb_xrefs     c_includeXrefs     l_xrPos  c_xreachnewline
c_fontFake fr_fontFake l_fontBold s_fontBold l_fontItalic s_fontItalic
fr_writingSystem l_textDirection fcb_textDirection fcb_script l_script
tb_Body lb_Body
fr_BeginEnding c_bookIntro c_introOutline c_filterGlossary c_ch1pagebreak
fr_IncludeScripture c_mainBodyText gr_mainBodyText c_chapterNumber c_justify c_sectionHeads
c_verseNumbers c_preventorphans c_hideEmptyVerses c_elipsizeMissingVerses
""".split()

# bx_fnOptions bx_xrOptions 
_ui_basic = """
btn_runTutorial
l_projectNameMsg
r_book_module btn_chooseBibleModule lb_bibleModule
btn_locateDBLbundle t_DBLprojName 
lb_DBLbundleFilename lb_DBLbundleNameDesc lb_DBLdownloads lb_openBible
btn_deleteConfig l_notes t_configNotes t_invisiblePassword
c_mirrorpages c_pagegutter s_pagegutter
l_linespacing s_linespacing
bx_onOffGridSettings l_gridAligned l_gridVariable
l_colgutterfactor s_colgutterfactor
c_noGrid c_variableLineSpacing c_allowUnbalanced
fr_margins l_margins s_margins l_topmargin s_topmargin l_bottommargin s_bottommargin
c_rhrule l_rhruleposition s_rhruleposition
l_fontB bl_fontB l_fontI bl_fontI l_fontBI bl_fontBI 
c_fontFake fr_fontFake l_fontBold s_fontBold l_fontItalic s_fontItalic
fr_writingSystem l_textDirection fcb_textDirection fcb_script l_script
tb_Body lb_Body
fr_BeginEnding c_bookIntro c_introOutline c_filterGlossary c_ch1pagebreak c_pagebreakAllChs
fr_IncludeScripture c_mainBodyText gr_mainBodyText c_chapterNumber c_justify c_sectionHeads
c_verseNumbers c_preventorphans c_hideEmptyVerses c_elipsizeMissingVerses
tb_NotesRefs lb_NotesRefs tb_general
tb_footnotes c_includeFootnotes l_fnPos  c_fneachnewline
tb_xrefs     c_includeXrefs     l_xrPos  c_xreachnewline
tb_HeadFoot lb_HeadFoot
fr_Header l_hdrleft ecb_hdrleft l_hdrcenter ecb_hdrcenter l_hdrright ecb_hdrright
fr_Footer l_ftrcenter ecb_ftrcenter
tb_Pictures lb_Pictures
c_includeillustrations tb_settings lb_settings fr_inclPictures gr_IllustrationOptions c_cropborders
c_useCustomFolder btn_selectFigureFolder lb_selectFigureFolder
l_homePage lb_homePage btn_createZipArchiveXtra btn_deleteTempFiles btn_about
l_complexScript btn_scrsettings 
rule_marginalVerses c_marginalverses l_marginVrsPosn fcb_marginVrsPosn l_columnShift s_columnShift
fr_layoutSpecialBooks l_showChaptersIn c_show1chBookNum c_showNonScriptureChapters l_glossaryMarkupStyle fcb_glossaryMarkupStyle
tb_studynotes fr_txlQuestions c_txlQuestionsInclude gr_txlQuestions l_txlQuestionsLang t_txlQuestionsLang
c_txlQuestionsOverview c_txlQuestionsNumbered c_txlQuestionsRefs rule_txl l_txlExampleHead l_txlExample
tb_Peripherals bx_ToC c_autoToC t_tocTitle c_frontmatter
gr_frontmatter scr_zvarlist tv_zvarEdit col_zvar_name cr_zvar_name col_zvar_value cr_zvar_value
tb_Finishing fr_pagination l_pagesPerSpread fcb_pagesPerSpread l_sheetSize ecb_sheetSize
fr_compare l_selectDiffPDF btn_selectDiffPDF c_onlyDiffs lb_diffPDF c_createDiff
btn_importSettings btn_importSettingsOK btn_importCancel r_impSource_pdf btn_impSource_pdf lb_impSource_pdf
r_impTarget_folder btn_tgtFolder
r_impTarget_prjcfg l_tgtProject ecb_targetProject l_tgtConfig ecb_targetConfig t_targetConfig
nbk_Import r_impSource_config l_impProject fcb_impProject l_impConfig ecb_impConfig
btn_resetConfig tb_impPictures tb_impLayout tb_impFontsScript tb_impStyles tb_impOther
bx_impPics_basic c_impPicsAddNew c_impPicsDelOld c_sty_OverrideAllStyles 
gr_impOther c_oth_Body c_oth_NotesRefs c_oth_HeaderFooter c_oth_ThumbTabs 
c_oth_Advanced c_oth_FrontMatter c_oth_OverwriteFrtMatter c_oth_Cover 
c_impPictures c_impLayout c_impFontsScript c_impStyles c_impOther c_oth_customScript
btn_adjust_diglot btn_seekPage2fill_previous btn_seekPage2fill_next
""".split()
# tb_Diglot fr_diglot gr_diglot c_diglot l_diglotSecProject fcb_diglotSecProject l_diglotSecConfig ecb_diglotSecConfig 
# lpolyfraction_ spolyfraction_ tb_diglotSwitch btn_diglotSwitch

_ui_regular = """
ex_copyright ecb_licenseText textv_copyright btn_resetCopyright btn_copyToTargetProj
btn_resetDefaults btn_editModule s_indentUnit l_linesOnPage l_linesOnPageLabel btn_adjust_spacing
c_useMarginNotes s_marginNotesWidth c_marginNotesInner
c_outerGutter c_lockFontSize2Baseline l_indentUnit c_noteLines col_noteLines s_colgutteroffset
l_colgutteroffset s_ruleThickness l_ruleThickness s_headerposition s_footerposition btn_adjust_top
btn_adjust_bottom img_toporange img_toppurple img_topred img_topblue img_topgreen img_tophrule
img_topvrule img_topgrid img_top1col img_top2col img_botblue img_botpurple img_botred img_botvrule
img_botgrid img_nibotblue img_nibotpurple img_nibotred img_nibotvrule img_nibotgrid img_bot1col
img_bot2col img_nibot1col img_nibot2col c_noinkinmargin l_footer2edge l_margin2header
l_headerposition l_footerposition btn_refreshFonts c_colorfonts lb_NumberScript
fr_fallbackFont btn_findMissingChars l_fallbackFont bl_fontExtraR t_missingChars c_useFallbackFont
fr_hyphenation c_hyphenate btn_generateHyphenationList c_omitHyphen c_nonBreakingHyphens
fr_spacingAdj gr_spacingAdj c_spacing c_letterSpacing s_minSpace s_maxSpace s_letterShrink
s_letterStretch l_minSpace l_maxSpace c_linebreakon t_linebreaklocale
c_RTLbookBinding c_prettyIntroOutline c_omitverseone c_glueredupwords c_firstParaIndent
c_hangpoetry c_preventwidows lb_style_s c_headingInMargin c_parallelRefs lb_style_r lb_style_c lb_style__v
lb_style_w lb_style_zglm c_fnomitcaller c_fnpageresetcallers bx_fnCallers
c_fnautocallers t_fncallers btn_resetFNcallers c_fnOverride lb_style_f r_fnpos_endnote
r_fnpos_column r_fnpos_normal ex_footnotes gr_fnRuleSettings l_fnBelowSpace l_fnAboveSpace
l_text2NotesSpace1 s_fnAboveSpace s_fnBelowSpace rule_footnote c_footnoterule
lb_fnRuleSettings l_spacer1
c_frVerseOnly r_fnpos_margin
lb_footnotes
r_xrpos_endnote r_xrpos_column r_xrpos_normal c_xrOverride bx_xrCallers c_xrautocallers t_xrcallers
btn_resetXRcallers c_xromitcaller c_xrpageresetcallers lb_style_x r_xrpos_below r_xrpos_blend
r_xrpos_centre c_xoVerseOnly l_spacer2 r_xrpos_margin
ex_xrefs gr_xrRuleSettings
l_xrBelowSpace l_xrAboveSpace c_xrefrule l_text2NotesSpace3 s_xrAboveSpace s_xrBelowSpace rule_xref
lb_xrRuleSettings lb_xrefs c_sidebars
lb_studynotes
fcb_hdrLeftSide fcb_hdrCenterSide fcb_hdrRightSide
gr_HeaderAdvOptions c_rangeShowChapter c_rangeShowVerse r_CVsep_colon r_CVsep_period
c_rangeShowBook l_chvsSep lb_style_h
fr_layoutOther l_startPageNum s_startPageNum c_pageNumTitlePage c_printConfigName fcb_ftrCenterSide
tb_plTopPane scr_picListEdit tv_picListEdit col_anchor col_caption col_file col_frame col_scale
col_posn col_ref col_mirror col_desc col_copy col_media col_caption2 gr_picButtons btn_plDel
btn_plGenerate btn_plAdd btn_refreshCaptions btn_addMaps2 btn_editMaps2 btn_getPictures
fr_plChecklistFilter fcb_chklstFilter c_picCheckInvFilter c_filterPicList bx_showImage
r_image_preview r_image_location rule_pictures r_pictureRes_High r_pictureRes_Low c_figplaceholders
c_figexclwebapp lb_omitPics c_fighidecaptions c_fighiderefs c_skipmissingimages
l_missingPictureCount btn_requestIllustrations btn_requestPermission c_exclusiveFiguresFolder
l_imageTypeOrder t_imageTypeOrder l_missingPictureString
tb_details scr_detailsBottom gr_details l_plAnchor t_plAnchor l_plCaption l_plRef t_plRef
l_plAltText t_plAltText t_plFilename l_plFilename l_plCopyright t_plCopyright s_plScale fcb_plPgPos
fcb_plSize l_plHoriz fcb_plHoriz fcb_plMirror l_plOffsetNum s_plLines l_plMedia c_plMediaP
c_plMediaA c_plMediaW l_autoCopyAttrib btn_overlayCredit t_piccreditbox t_plCaption lb_style_fig
t_picXetex l_piccredit l_plScale lb_details
tb_checklist scr_checklistBottom gr_checklist l_pic_clear r_picclear_yes r_picclear_no
r_picclear_unknown fcb_picaccept r_picreverse_OK r_picreverse_never r_picreverse_always
fcb_pubusage r_pubclear_yes r_pubclear_no r_pubclear_unchecked r_pubnoise_yes r_pubnoise_no
fcb_pubaccept r_pubnoise_unchecked t_pubApprDate t_pubInits gr_pubApproved r_pubapprove_scopeAny
r_pubapprove_scopeThis c_pubApproved textv_picNotes lb_checklist
tb_picPreview
fr_picPreview img_picPreview
tb_Diglot
fr_diglot gr_diglot c_diglotHeaders c_diglotAdjCenter
fr_diglotSeparateNotes c_diglotNotesRule c_diglotJoinVrule c_diglotSeparateNotes rule_diglotSep
bx_polyglot bx_layoutPreview t_layout l_diglotMergeMode fcb_diglotMerge l_diglotSerialBooks
t_diglotSerialBooks c_diglot lb_Diglot
tb_TabsBorders
fr_tabs gr_thumbs s_thumbheight col_thumbback c_thumbrotate s_thumbtabs s_thumblength
l_thumbVerticalL l_thumbHorizontalR t_thumbgroups fcb_rotateTabs l_thumbVerticalR
l_thumbHorizontalL c_thumbrestart l_thumbbackValue btn_resetTabGroups r_thumbText_toc3
r_thumbText_zthumbtab lb_style_toc3 c_tabsOddOnly c_thumbtabs
fr_borders gr_borders gr_sectionHeader btn_selectSectionHeaderPDF lb_inclSectionHeader
l_inclSectionShift s_inclSectionShift l_inclSectionScale s_inclSectionScale r_sectHead_legacy
r_sectHead_dynamic lb_style_cat:headingsbox|esb c_inclSectionHeader gr_pageBorder
btn_selectPageBorderPDF c_borderPageWide lb_inclPageBorder lb_style_textborder r_border_pdf
r_border_text r_border_page lb_style_pageborder c_inclPageBorder gr_endOfBook
btn_selectEndOfBookPDF lb_inclEndOfBook c_inclEndOfBook gr_verseDecorator r_decorator_ayah
r_decorator_file lb_style_vp btn_selectVerseDecorator lb_inclVerseDecorator l_verseDecoratorShift
s_verseDecoratorShift l_verseDecoratorScale s_verseDecoratorScale c_decorator_endayah lb_style_v
c_inclVerseDecorator gr_bookTitleBorder lb_style_cat:titlebox|esb c_inclTitleBorders c_useOrnaments
lb_TabsBorders
tb_StyleEditor t_styleSearch btn_styleFilter tv_Styles l_styDescription l_url_usfm l_styleTag
btn_styAdd btn_styDel btn_styReset btn_styEdit scr_styleSettings ex_styChar bl_font_styFontName
s_styFontSize c_styFontScale c_styFaceBold c_styFaceItalic c_styFaceSuperscript c_stySmallCap
s_styRaise col_styColor l_styFontName l_styColor l_styFontSize l_styRaise c_styFaceUnderline
l_styActualFontSize l_styFontFeats ex_styPara fcb_styJustification s_styFirstLineIndent
s_styLeftMargin s_styRightMargin s_styLineSpacing c_styAbsoluteLineSpacing s_stySpaceBefore
s_stySpaceAfter l_styJustification l_styFirstLineIndent l_styLeftMargin l_styRightMargin
l_styLineSpacing l_stySpaceBefore l_stySpaceAfter s_styNonJustifiedFill l_styNonJustifiedFill
ex_styOther ex_styNote s_styCallerRaise s_styNoteCallerRaise l_styCallerStyle l_styCallerRaise
l_styNoteCallerStyle l_styNoteCallerRaise l_NoteBlendInto t_styCallerStyle t_styNoteCallerStyle
t_NoteBlendInto ex_styTable l_tcVpos fcb_stytcVpos ex_stySB col_sb_backColor s_sbAlpha s_sbWidth
btn_sbBorders btn_sbFGIDia btn_sbBGIDia l_sbWidth l_sb_backColor l_sbAlpha t_sbPgPos
btn_sbSizePosition c_styTextProperties lb_StyleEditor
tb_Advanced
tb_AdvMain bx_AdvancedMain c_useModsTex
c_usePrintDraftChanges btn_editChangesFile
btn_editModsTeX
fr_AdvOther c_sensitive c_canonicalise
c_useEngLinks c_noInternet c_autoTagHebGrk
l_advMain
tb_advOther bx_AdvancedOther gr_texoptions l_advOther btn_texpertFilter lb_Advanced
tb_Viewer gr_editableButtons btn_refreshViewerText l_examineBook ecb_examineBook btn_Generate
btn_viewEdit btn_editZvars btn_infoViewEdit c_autoSave s_viewEditFontSize
tb_FrontMatter l_FrontMatter
tb_AdjList l_AdjList
tb_FinalSFM l_FinalSFM
tb_TeXfile l_TeXfile
tb_XeTeXlog l_XeTeXlog
tb_Settings1 l_Settings1
tb_Settings2 l_Settings2
tb_Settings3 l_Settings3 l_codeSnippets lb_snippets lb_Viewer
bx_coverRow c_makeCoverPage btn_coverGenerate lb_style_cat:coverback|esb
lb_style_cat:coverspine|esb lb_style_cat:coverfront|esb lb_style_cat:coverwhole|esb
gr_importFrontPDF c_inclFrontMatter btn_selectFrontPDFs lb_inclFrontMatter gr_toc c_usetoc1
c_usetoc2 c_usetoc3 l_toc l_leaderStyle fcb_leaderStyle c_useSectIntros btn_editFrontMatter
c_periphPageBreak c_periphSuppressPage c_inclMaps btn_addMaps1 btn_editMaps1 bx_colophon
gr_colophon textv_colophon btn_resetColophon c_standAloneColophon c_colophon gr_importBackPDF
c_inclBackMatter btn_selectBackPDFs lb_inclBackMatter btn_rescanFRTvars btn_delzvar btn_addzvar
lb_Peripherals
tb_Cover lb_Cover
c_scaleToFit
s_diffpages l_diffpages
fr_pdfDetails fcb_outputFormat c_cropmarks s_keepVersions c_inclSettingsInPDF
c_applyWatermark btn_selectWatermarkPDF lb_applyWatermark lb_Finishing
l_prjdir l_settings_dir l_working_dir l_trainingVideos lb_trainingOnPTsite l_reportBugs
lb_reportBugs rule_help lb_techFAQ l_ptxprintdir lb_community l_community lb_working_dir
lb_prjdir lb_settings_dir lb_ptxprintdir l_giveFeedback lb_giveFeeback l_generateReport
lb_trainingOnVimeo lb_ornaments_cat lb_tech_ref lb_learnHowTo l_techSupport1 btn_generateReport
lb_chatBot l_projects_dir lb_projects_dir btn_changeProjectsDir lb_masterSlides
tb_Logging tv_logging lb_Logging
btn_download_update bx_statusMsgBar btn_openFolder c_noupdate
btn_gnr8pl_ok1 btn_gnr8pl_cancel1 l_createHyphenList_booklist c_addSyllableBasedHyphens
c_hyphenLimitBooks c_hyphenApprovedWords s_hyphMinprefix s_hyphMinWord s_hyphMinBlock
btn_tatweel_insertRule btn_tatweel_close t_tatweelRef t_tatweelText s_tatweelLength
t_tatweelPreview
btn_dbl_ok btn_dbl_cancel
btn_gnr8frt_ok btn_gnr8frt_cancel r_generateFRT_basic r_generateFRT_advanced c_includeCoverSections
r_generateFRT_diglot r_generateFRT_paratext
btn_gnr8pl_ok btn_gnr8pl_cancel c_protectPicList l_picListWarn1 l_picListWarn2
btn_mbs_ok btn_mbs_cancel
btn_mps_ok btn_mps_cancel l_copy2otherProjects ecb_mpsTargets r_copyConfig_noReplace
r_copyConfig_merge r_copyConfig_overwrite c_copyConfig_skipVars
btn_pw_cancel btn_pw_ok
btn_disableDiglot_ok btn_disableDiglot_cancel l_warningDiglot2Mono t_newMonoglotConfigName
l_diableDiglotNewCfgMsg
btn_getImageSet btn_requestIllustrations2 btn_imagePicker_ok btn_imagePicker_cancel t_artRefRange
t_artSearch ecb_artPictureSet r_imgSort_ref r_imgSort_pop tv_artists col_artShow col_artCode
col_artName l_imgLoadCount btn_imgRefresh c_imgMediaP c_imgMediaA c_imgMediaW l_plMedia1
lb_imgKeywords lb_imgRefs lb_imgDesc l_imgKeywords l_imgRefs l_imgDesc l_imgIDArtist bx_imageMsgBar
btn_imgClearSelection
btn_border_ok btn_border_cancel gr_sbBorders gr_bdrSides c_sbBorder_lhs c_sbBorder_rhs
c_sbBorder_top c_sbBorder_bot c_sbBorder_out c_sbBorder_inn s_sbBorderWidth lb_sbBorderWidth
col_sbBorderColor lb_sbBorderColor fcb_sbBorderStyle fcb_sbBorderOrnament lb_sbBorderFillColor
col_sbBorderFillColor lb_openOrnamentsCatalog lb_sbBorderLineWidth s_sbBorderLineWidth
fr_padding s_sbBoxPadB s_sbBoxPadR s_sbBoxPadT s_sbBoxPadL c_boxPadSymmetrical s_sbBdrPadB
s_sbBdrPadR s_sbBdrPadT s_sbBdrPadL c_bdrPadSymmetrical
fr_previewBorder l_box l_box1
lb_tgtFolder bx_impPics_adv r_impPics_entire r_impPics_elements gr_picElements c_pic_Captions
c_pic_SizePosn c_pic_Copyright c_oth_Decorate c_oth_Variables c_oth_Texpert c_oth_Finish
tb_impEverything c_impEverything
btn_font_ok btn_font_cancel l_fontExtend s_fontExtend t_fontFeatures c_fontCtxtSpaces
c_fontGraphite btn_fontFeatures fcb_fontdigits l_fontdigits
btn_feats_ok btn_feats_cancel fcb_featsLangs
btn_guides_ok btn_guides_cancel gr_graphPaper col_gridMajor col_gridMinor s_gridMajorThick
s_gridMinorThick s_gridMinorDivisions btn_resetGrid fcb_gridUnits fcb_gridOffset
btn_imgSet_ok btn_imgSet_cancel c_imgSet_selectAll tv_imagesets btn_installFromZip
btn_ovrly_ok btn_ovrly_cancel fcb_plCreditVpos fcb_plCreditHpos ecb_plCreditBoxStyle
fcb_plCreditRotate t_plCreditText c_plCreditApply2all lb_style_x-credit c_plCreditOverwrite
btn_mapAddAnother btn_addMap btn_gnr8cover_cancel1
fr_coverSettings1 s_mapScale l_mapScale fcb_coordBorder btn_selectMap lb_mapFilename l_mapCaption
t_mapCaption
fr_mapPreview img_mapPreview fcb_mapRotate l_mapBorder btn_mapSizePosition t_mapPgPos c_mapSpread
fcb_ptxMapBook
l_sbHoriz l_sbOffsetNum fcb_sbSize fcb_sbPgPos fcb_sbHoriz s_sbLines l_sbPosition
tb_sbPreview
fr_sbPreview img_sbPreview
btn_removeSBimage btn_image_ok btn_image_cancel btn_sbSelectFile lb_sbFilename s_sbi_scaleWidth
s_sbi_scaleHeight
fr_sbForeground fcb_sbi_posn_beside r_sbiPosn_above r_sbiPosn_beside r_sbiPosn_cutout
fcb_sbi_posn_above fcb_sbi_posn_cutout s_sbiCutoutLines l_sbiCutoutLines
fr_sbBackground s_sbiAlpha col_sbiBgColor fcb_sbiLayerOrder fcb_sbiOversize t_sbiBgCropOfs
fcb_sbiScaleTo c_sbi_lockRatio l_sbFGorBG
btn_strong_ok btn_strong_cancel c_strongsHeb c_strongsGrk lb_style_li+strong-s c_strongsNdx
c_strongsSrcLg c_strongsTranslit c_strongsRenderings fcb_strongsMajorLg fcb_strongsFallbackProj
c_strongsKeyVref c_strongsDefn lb_style_wl+strong-s lb_style_xt+strong-s lb_style_wh+strong-s
lb_style_wg+strong-s c_strongsNoComments fcb_strongswildcards scr_strvarList tv_strvarEdit
col_strvar_name col_strvar_value fcb_strongsNdxBookId c_strongs2cols c_strongsOpenIndex l_strongRag
s_strongRag c_strongsNotes
c_findBadGlyphs c_findCollisions c_findWhitespace c_findRivers c_findUnbalanced
btn_zoom_fit btn_findButton bx_seekPage btn_prvAutoFill bx_prvAutoFill l_prvAutoFill c_updatePDF l_updateDelay c_gridLines
c_gridGraph lb_adjustGrid c_layoutAnalysis l_analysisSettings scr_previewCover bx_previewCover
scr_previewDiff bx_previewDiff scr_previewManual bx_previewManual btn_prvReport
btn_anc_ok btn_anc_cancel t_newAnchor l_newAnchorMsg
btn_slice_ok btn_slice_cancel t_sliceRef l_newAnchorMsg1 t_sliceWord t_sliceMkr s_sliceLength
btn_sty_ok btn_sty_cancel t_styMarker textv_styDesc t_styName t_styEndMarker l_styType fcb_styType
""".split()

_ui_full = """
l_diffIgnore c_diffIgnoreHeadFoot c_diffIgnoreSides l_diffOffset s_diffOffset c_diffSmart
c_useChapterLabel t_clBookList l_clHeading t_clHeading c_optimizePoetryLayout c_differentColLayout
t_differentColBookList
gr_fnRulePosParms s_fnIndent s_fnLength s_fnThick fcb_fnHorizPosn l_fnRulePosParms ex_miscFootnotes
c_addColon c_keepBookWithRefs c_glossaryFootnotes l_spaceBetweenNotes s_notespacingmin
s_notespacingmax l_min l_max s_internote l_internote
c_useXrefList c_extendedXrefs ex_xrListSettings tb_extXrefs gr_extXrefs l_colXRside1
fcb_xRefExtListSource btn_selectXrFile r_xrSource_standard r_xrSource_strongs r_xrSource_tsk
r_xrSource_works r_xrSource_ubs r_xrSource_custom fr_strongs c_strongsShowInText c_strongsShowNums
btn_strongsGenerate c_strongsShowAll lb_style_xts btn_infoXrefSource fr_colXrefs s_centreColWidth
l_xrColWid l_xrColSpace s_xrGutterWidth l_colXRside fcb_colXRside c_xrColumnRule c_xrColumnBottom
c_xrSideAlign l_colXrefs lb_extXRsource gr_xrRulePosParms s_xrIndent s_xrLength s_xrThick
fcb_xrHorizPosn
fr_ef_Layout tb_efs gr_ef_layout s_ef_colgutterfactor l_ef_gutterWidth s_ef_bottomRag
l_ef_bottomRag s_ef_internote l_ef_internoteSpace c_ef_verticalrule l_ef_colgutteroffset
s_ef_colgutteroffset c_ef_showCallers ex_studynotes gr_snRuleSettings rule_studynote
gr_fnRulePosParms2 s_snIndent s_snLength s_snThick fcb_snHorizPosn l_snRulePosParms c_studynoterule
l_snBelowSpace l_snAboveSpace l_text2StudyNotesSpace s_snAboveSpace s_snBelowSpace
lb_fnRuleSettings2 c_extendedFnotes lb_style_ef ex_filterCats fr_filterCats
gr_filterCats scr_sbCatList tv_sbCatEdit col_sbCatList_name col_sbCatListEF_value
col_sbCatListEF_value1 btn_sb_rescanCats c_filterCats l_filterCats
c_processScript r_when2processScript_before r_when2processScript_after btn_selectScript
btn_editScript c_usePreModsTex btn_editModsPreTex c_useCustomSty btn_editCustomSty c_useModsSty
btn_editModsSty c_lockXeTeXLayout c_lockUI4Layout c_interlinear t_interlinearLang c_ruby
lb_style_rb lb_style_gloss|rb l_plugins t_plugins c_usePunctuation fr_testrecording c_testrecording
l_sheetsPerSignature s_sheetsPerSignature c_coverSeparatePDF l_foldCutMargin s_foldCutMargin
c_foldFirst l_odiffColor col_odiffColor l_ndiffColor col_ndiffColor c_extractInserts c_extraxdvproc
l_spotColor col_spotColor l_spotColorTolerance s_spotColorTolerance c_printArchive
tb_Printers bx_printersMain fr_prnJobSpec l_prn_thickness s_prn_pages l_prn_trimSize s_prn_copies
fcb_prn_interior fcb_prn_binding fcb_prn_currency bx_printerSplit scr_printerList bx_prn_compareRow
btn_prn_compare bx_prn_priceInfo lb_Printers
""".split()

_ui_experimental = """
""".split()

_processing_needed = """ecb_savedConfig c_addColon c_autoTagHebGrk c_bookIntro c_ch1pagebreak c_chapterNumber c_decorator_endayah c_elipsizeMissingVerses c_extendedFnotes c_extendedXrefs c_filterGlossary c_fnOverride c_fnomitcaller c_frVerseOnly c_glossaryFootnotes c_glueredupwords c_hideEmptyVerses c_hyphenate c_inclEndOfBook c_inclVerseDecorator c_includeFootnotes c_includeXrefs c_includeillustrations c_interlinear c_introOutline c_keepBookWithRefs c_letterSpacing c_mainBodyText c_nonBreakingHyphens c_omitHyphen c_pagebreakAllChs c_parallelRefs c_prettyIntroOutline c_preventorphans c_preventwidows c_processScript c_sectionHeads c_show1chBookNum c_showNonScriptureChapters c_sidebars c_strongsShowAll c_strongsShowInText c_strongsShowNums c_txlQuestionsInclude c_txlQuestionsNumbered c_txlQuestionsOverview c_txlQuestionsRefs c_useChapterLabel c_useModsTex c_useOrnaments c_usePreModsTex c_usePrintDraftChanges c_useXrefList c_xoVerseOnly c_xrOverride c_xrautocallers c_xromitcaller fcb_filterXrefs fcb_glossaryMarkupStyle fcb_script fcb_xRefExtListSource r_book_module r_book_multiple r_book_single r_decorator_ayah r_decorator_file r_when2processScript_after t_chapfrom t_chapto r_when2processScript_before s_letterShrink s_letterStretch s_maxSpace s_minSpace t_clBookList t_differentColBookList t_interlinearLang btn_chooseBibleModule""".split()

# every control that doesn't cause a config change
_ui_unchanged = """r_book t_chapto t_chapfrom ecb_booklist ecb_savedConfig l_statusLine
c_bkView s_pdfZoomLevel t_pgNum b_reprint fcb_project ecb_savedConfig
l_menu_level btn_prvOpenFolder btn_prvSaveAs btn_prvOpen btn_prvPrint 
""".split()

# removed from list above: 
# r_pictureRes_High r_pictureRes_Low
# gr_importFrontPDF gr_importBackPDF 
# c_inclFrontMatter btn_selectFrontPDFs lb_inclFrontMatter
# c_inclBackMatter btn_selectBackPDFs lb_inclBackMatter
# btn_editFrontMatter

_fullpage = {"F": "full", "P": "page"}

_clr = {"margins" : "toporange",        "topmargin" : "topred", "headerposition" : "toppurple", "rhruleposition" : "topgreen",
        "margin2header" : "topblue", "bottommargin" : "botred", "footerposition" : "botpurple", "footer2edge" : "botblue"}

_ui_noToggleVisible = ("btn_resetDefaults", "btn_deleteConfig", "lb_details", "tb_details", "lb_checklist", "tb_checklist",
                       "ex_styNote", "l_diglotSerialBooks", "t_diglotSerialBooks") # toggling these causes a crash
                       # "lb_footnotes", "tb_footnotes", "lb_xrefs", "tb_xrefs")  # for some strange reason, these are fine!

_ui_keepHidden = "btn_download_update l_extXrefsComingSoon tb_Logging lb_Logging tb_Cover lb_Cover lb_Expert bx_statusMsgBar fr_plChecklistFilter l_picListWarn1 l_picListWarn2 col_noteLines l_thumbVerticalL l_thumbVerticalR l_thumbHorizontalL l_thumbHorizontalR l_url_usfm l_homePage l_community l_trainingVideos l_reportBugs lb_trainingOnVimeo lb_masterSlides lb_chatBot lb_homePage lb_community lb_trainingOnPTsite lb_reportBugs lb_techFAQ lb_learnHowTo l_giveFeedback lb_giveFeeback btn_about".split()

_uiLevels = {
    2 : _ui_minimal,
    4 : _ui_basic,
    5 : _ui_regular,
    6 : _ui_full,
}

_showActiveTabs = {
    "c_includeillustrations" : ["tb_Pictures"],
    "c_diglot" :               ["tb_Diglot", "fr_diglot"], #, "btn_diglotSwitch"],
    "c_thumbtabs" :            ["tb_TabsBorders", "fr_tabs"],
    "c_useOrnaments" :         ["tb_TabsBorders", "fr_borders"],
    "c_inclFrontMatter" :      ["tb_Peripherals", "gr_importFrontPDF"],
    "c_inclBackMatter" :       ["tb_Peripherals", "gr_importBackPDF"],
    "c_autoToC" :              ["tb_Peripherals", "bx_ToC"],
    "c_frontmatter" :          ["tb_Peripherals", "gr_frontmatter"],
    "c_colophon" :             ["tb_Peripherals", "bx_colophon"],
}

# Frames whose settings are hidden (replaced by a short description) until their checkbox is ticked
# (frame, contents, checkbox, description)
_collapsibleSections = [
    ("fr_tabs", "gr_thumbs", "c_thumbtabs",
     _("Decorative tabs at the page edge to help navigate between book groups.")),
    ("fr_borders", "gr_borders", "c_useOrnaments",
     _("Enables decorative borders, rules, and verse markers for section headings, page borders, and more.")),
    ("bx_colophon", "gr_colophon", "c_colophon", None),
    ("fr_ef_Layout", "tb_efs", "c_extendedFnotes",
     _("Lays out extended (study) notes in their own area, with separate column and rule settings.")),
    ("fr_txlQuestions", "gr_txlQuestions", "c_txlQuestionsInclude",
     _("Adds Transcelerator comprehension-check questions to the text.")),
]

# The 3 dicts below are used by method: sensiVisible() to toggle object states

# Checkboxes and the different objects they make (in)sensitive when toggled
# Order is important, as the 1st object can be told to "grab_focus"
_sensitivities = {
    "r_decorator": {
        "r_decorator_file":    ["btn_selectVerseDecorator", "lb_inclVerseDecorator",
                                "l_verseDecoratorShift", "l_verseDecoratorScale",
                                "s_verseDecoratorShift", "s_verseDecoratorScale"],
        "r_decorator_ayah":    ["c_decorator_endayah"]},
    "c_decorator_endayah" :    ["lb_style_vp"],
    "r_border": {
        "r_border_text":       ["lb_style_textborder"],
        "r_border_page":       ["lb_style_pageborder"],
        "r_border_pdf":        ["btn_selectPageBorderPDF", "lb_inclPageBorder", "c_borderPageWide"]},
    "r_xrpos": {
        "r_xrpos_centre" :     ["l_internote", "s_internote", "fr_colXrefs", "l_xrColWid", "s_centreColWidth"]}, 
    "r_pictureRes": {
        "r_pictureRes_High" :  ["btn_requestIllustrations"]}, 
        
    "noGrid" :                 ["c_variableLineSpacing"],
    "c_mainBodyText" :         ["gr_mainBodyText"],
    # Not the whole gr_doubleColumn grid: Rule Thickness (s/l_ruleThickness) also sets the header and
    # study-notes rules, so it stays available in one-column layouts. "Adjust Top" (s/l_colgutteroffset)
    # depends on the vertical rule too, so it is handled by updateGutterOffset().
    "c_doublecolumn" :         ["s_colgutterfactor", "l_colgutterfactor", "c_verticalrule", "c_allowUnbalanced",
                                "r_fnpos_column"],
    "c_useFallbackFont" :      ["btn_findMissingChars", "t_missingChars", "l_fallbackFont", "bl_fontExtraR"],
    "c_includeFootnotes" :     ["c_fneachnewline", "c_fnOverride", "c_fnautocallers", "t_fncallers", 
                                "btn_resetFNcallers", "c_fnomitcaller", "c_fnpageresetcallers",
                                "lb_style_f", "l_fnPos", "r_fnpos_normal", "r_fnpos_column", "r_fnpos_endnote"],
    "c_useXrefList" :          ["gr_extXrefs"],
    "c_strongsShowInText" :    ["c_strongsShowAll"],
    
    "c_includeillustrations" : ["gr_IllustrationOptions", "lb_details", "tb_details", "tb_checklist"],
    "c_diglot" :               ["gr_diglot"],  # the Header/Footer column drop-downs are hidden by updateHdrColumns() 
    "c_diglotSeparateNotes" :  ["c_diglotNotesRule", "c_diglotJoinVrule"],
    "c_diglotNotesRule" :      ["c_diglotJoinVrule"],
    "c_useOrnaments" :         ["gr_borders"],

    "c_pagegutter" :           ["s_pagegutter", "c_outerGutter"],
    # (c_verticalrule's "Adjust Top" controls: see updateGutterOffset)
    "c_rhrule" :               ["s_rhruleposition"],
    "c_introOutline" :         ["c_prettyIntroOutline"],
    # "c_ch1pagebreak" :         ["c_pagebreakAllChs"],
    "c_sectionHeads" :         ["c_parallelRefs", "lb_style_s", "lb_style_r"],
    "c_parallelRefs" :         ["lb_style_r"],
    "c_useChapterLabel" :      ["t_clBookList", "l_clHeading", "t_clHeading", "c_optimizePoetryLayout"],
    "c_differentColLayout" :   ["t_differentColBookList"],
    "c_autoToC" :              ["t_tocTitle", "gr_toc", "l_toc", "l_leaderStyle", "fcb_leaderStyle"],
    "c_hideEmptyVerses" :      ["c_elipsizeMissingVerses"],
    "c_marginalverses" :       ["l_marginVrsPosn", "fcb_marginVrsPosn", "l_columnShift", "s_columnShift"],
    "c_useMarginNotes" :       ["s_marginNotesWidth", "c_marginNotesInner",
                                "r_fnpos_margin", "r_xrpos_margin"],
    "c_rangeShowVerse" :       ["l_chvsSep", "r_CVsep_period", "r_CVsep_colon"],
    "c_fnautocallers" :        ["t_fncallers", "btn_resetFNcallers", "c_fnomitcaller", "c_fnpageresetcallers"],
    "c_xrautocallers" :        ["t_xrcallers", "btn_resetXRcallers", "c_xromitcaller", "c_xrpageresetcallers"],
    "c_footnoterule" :         ["rule_footnote", "l_fnAboveSpace", "l_fnBelowSpace", "s_fnBelowSpace", "gr_fnRulePosParms"],
    "c_xrefrule" :             ["rule_xref",     "l_xrAboveSpace", "l_xrBelowSpace", "s_xrBelowSpace", "gr_xrRulePosParms"],
    "c_useCustomFolder" :      ["btn_selectFigureFolder", "c_exclusiveFiguresFolder", "lb_selectFigureFolder"],
    "c_processScript" :        ["r_when2processScript_before", "r_when2processScript_after", "btn_selectScript", "btn_editScript"],
    "c_usePrintDraftChanges" : ["btn_editChangesFile"],
    "c_useModsTex" :           ["btn_editModsTeX"],
    "c_usePreModsTex" :        ["btn_editModsPreTex"],
    "c_useCustomSty" :         ["btn_editCustomSty"],
    "c_useModsSty" :           ["btn_editModsSty"],
    "c_inclFrontMatter" :      ["btn_selectFrontPDFs"],
    "c_inclBackMatter" :       ["btn_selectBackPDFs"],
    "c_applyWatermark" :       ["btn_selectWatermarkPDF"],
    "c_linebreakon" :          ["t_linebreaklocale"],
    "c_letterSpacing" :        ["s_letterShrink", "s_letterStretch"],
    "c_spacing" :              ["s_minSpace", "s_maxSpace"],
    "c_inclPageBorder" :       ["gr_pageBorder"],
    "c_inclSectionHeader" :    ["gr_sectionHeader"],
    "r_sectHead" : {
        "r_sectHead_dynamic":  ["lb_style_cat:headingsbox|esb"],
        "r_sectHead_legacy":   ["btn_selectSectionHeaderPDF", "lb_inclSectionHeader", 
                                "l_inclSectionShift", "l_inclSectionScale", 
                                "s_inclSectionShift", "s_inclSectionScale"]},
    "c_inclTitleBorders" :     ["lb_style_cat:titlebox|esb"],
    "c_inclEndOfBook" :        ["btn_selectEndOfBookPDF", "lb_inclEndOfBook"],
    "c_inclVerseDecorator" :   ["gr_verseDecorator", "r_decorator_ayah", "r_decorator_file"],
    "c_fontFake":              ["s_fontBold", "s_fontItalic", "l_fontBold", "l_fontItalic"],
    "c_thumbtabs":             ["gr_thumbs"],
    "c_thumbrotate":           ["fcb_rotateTabs"],
    "c_frontmatter":           ["c_periphPageBreak", "btn_editFrontMatter"],
    "c_inclMaps":              ["btn_addMaps1", "btn_editMaps1"],
    "c_colophon":              ["gr_colophon"],
    "c_plCreditApply2all":     ["c_plCreditOverwrite"],
    "c_rangeShowChapter":      ["c_rangeShowVerse", "l_chvsSep", "r_CVsep_period", "r_CVsep_colon"],
    "c_strongs2cols":          ["l_strongRag", "s_strongRag"],
    "c_extendedFnotes":        ["gr_ef_layout"],
    "c_ef_verticalrule" :      ["l_ef_colgutteroffset", "s_ef_colgutteroffset", "line_efGutter"],
    "c_txlQuestionsInclude":   ["gr_txlQuestions"],
    # "c_txlQuestionsOverview":  ["c_txlBoldOverview"],
    "c_filterCats":            ["gr_filterCats"],
    "c_makeCoverPage":         ["btn_coverGenerate"],
    "r_impSource": {
        "r_impSource_pdf":     ["btn_impSource_pdf", "lb_impSource_pdf"],
        "r_impSource_config":  ["fcb_impProject", "ecb_impConfig", "l_impProject", "l_impConfig", ]},
    "r_impTarget": {
        "r_impTarget_folder":  ["btn_tgtFolder", "lb_tgtFolder"],
        "r_impTarget_prjcfg":  ["ecb_targetProject", "ecb_targetConfig", "l_tgtProject", "l_tgtConfig", ]},
    "c_impPictures":           ["tb_impPictures"],
    "r_impPics": {
        "r_impPics_elements":  ["gr_picElements"]},
    "c_impOther":              ["gr_impOther"],
    "c_oth_FrontMatter":       ["c_oth_OverwriteFrtMatter"],
    "c_oth_Cover":             ["c_oth_OverwriteFrtMatter"],
    # (no "c_impEverything" entry: it was inverted, and setImportButtonOKsensitivity decides these)
    "r_sbiPosn": {
        "r_sbiPosn_above":     ["fcb_sbi_posn_above"],
        "r_sbiPosn_beside":    ["fcb_sbi_posn_beside"],
        "r_sbiPosn_cutout":    ["fcb_sbi_posn_cutout", "s_sbiCutoutLines", "l_sbiCutoutLines"]},
    "c_layoutAnalysis":        ["btn_findButton"],
    "c_styTextProperties":     ["scr_styleSettings"]
}
# Checkboxes and the different objects they make (in)sensitive when toggled
# These function OPPOSITE to the ones above (they turn OFF/insensitive when the c_box is active)
_nonsensitivities = {
    "c_marginalverses" :       ["c_hangpoetry"],
    "c_noInternet" :           ["c_useEngLinks"],
    "c_styFaceSuperscript" :   ["l_styRaise", "s_styRaise"],
    "c_interlinear" :          ["c_letterSpacing", "s_letterShrink", "s_letterStretch"],
    "c_fighidecaptions" :      ["c_fighiderefs"],
    "c_doublecolumn" :         ["l_colXRside", "fcb_colXRside"],
    # "c_lockFontSize2Baseline": ["l_linespacing", "s_linespacing", "btn_adjust_spacing"],
    "c_sbi_lockRatio" :        ["s_sbi_scaleHeight"],
    # "c_decorator_endayah" :    ["lb_style_v"],
    "c_lockUI4Layout":         ["ecb_pagesize", "c_mirrorpages", "s_indentUnit", "s_fontsize", "btn_adjust_spacing",
                                "c_lockFontSize2Baseline", "c_pagegutter", "s_pagegutter", "s_linespacing", 
                                "btn_adjust_spacing", "c_outerGutter", "c_doublecolumn", "s_colgutterfactor", 
                                "fr_margins", "tb_Font", "tb_StyleEditor"],
    "r_xrpos": {
        "r_xrpos_below" :     [],
        "r_xrpos_blend" :     ["l_internote", "s_internote"],
        "r_xrpos_centre" :    []},
    "c_boxPadSymmetrical":     ["s_sbBoxPadL", "s_sbBoxPadR", "s_sbBoxPadB"],
    "c_bdrPadSymmetrical":     ["s_sbBdrPadL", "s_sbBdrPadR", "s_sbBdrPadB"],
}
_object_classes = {
    "printbutton": ("b_print", "b_saveAsNewConfig", "btn_refreshFonts", "btn_createZipArchiveXtra", "btn_Generate",
                    "b_reprint", "btn_refreshCaptions", "btn_adjust_diglot", "btn_pubPrint"), 
    "sbimgbutton": ("btn_sbFGIDia", "btn_sbBGIDia"),
    "smallbutton": ("btn_dismissStatusLine", "btn_imgClearSelection", "btn_requestPermission",
                    "btn_requestIllustrations", "c_noupdate", "c_quickRun", 
                    "btn_addMaps2", "btn_editMaps2"),
    "tinybutton":  ("col_noteLines",),
    "fontbutton":  ("bl_fontR", "bl_fontB", "bl_fontI", "bl_fontBI"),
    "mainnb":      ("nbk_Main", ),
    "viewernb":    ("nbk_Viewer", "nbk_PicList"),
    "scale-slider":("s_viewEditFontSize", ),
    "thumbtabs":   ("l_thumbVerticalL", "l_thumbVerticalR", "l_thumbHorizontalL", "l_thumbHorizontalR"),
    "stylinks":    ("lb_style_c", "lb_style__v", "lb_style_s", "lb_style_r", "lb_style_v", "lb_style_f", "lb_style_x", "lb_style_fig",
                    "lb_style_rb", "lb_style_gloss|rb", "lb_style_toc3", "lb_style_x-credit", "lb_omitPics",
                    "lb_style_cat:coverfront|esb", "lb_style_cat:coverback|esb",
                    "lb_style_cat:coverspine|esb", "lb_style_cat:coverwhole|esb", ), 
    "stybutton":   ("btn_resetCopyright", "btn_rescanFRTvars", "btn_resetColophon", 
                    "btn_resetFNcallers", "btn_resetXRcallers", "btn_styAdd", "btn_styEdit", "btn_styDel", 
                    "btn_styReset", "btn_refreshFonts", "btn_plAdd", "btn_plDel", 
                    "btn_plGenerate", "btn_resetTabGroups", "btn_adjust_spacing", 
                    "btn_adjust_top", "btn_adjust_bottom",  
                    "btn_resetGrid", "btn_refreshCaptions", "btn_sb_rescanCats")
}

_pgpos = {
    "Top": "t", 
    "Bottom": "b", 
    "Below Notes": "B", 
    "Before Verse": "h",
    "After Paragraph": "p",
    "Cutout": "c"
}

_horiz = {
    "Left":     "l", 
    "Center":   "c", 
    "Right":    "r",
    "Inner":    "i",
    "Outer":    "o",
    "-":        "-"
}
_allpgids = ["tb_FrontMatter", "tb_AdjList", "tb_FinalSFM", 
             "tb_TeXfile", "tb_XeTeXlog", "tb_Settings1", "tb_Settings2", "tb_Settings3"]

_allcols = ["anchor", "caption", "file", "frame", "scale", "posn", "ref", "mirror", "caption2", "desc", "copy", "media", ]

_selcols = {
    "settings":  ["anchor", "caption",         "desc"],
    "details":   ["anchor", "caption", "file", "frame", "scale", "posn", "ref", "mirror", "caption2", "desc", "copy", "media"],
    "checklist": ["anchor", "caption", "file", "desc"]
} 


_availableColophons = ("fr", "es") # update when .json file gets expanded
_defaultColophon = r"""\pc \zcopyright
\pc \zlicense
\b 
\pc \zimagecopyrights
"""
_defaultDigColophon = r"""\usediglot\empty\pc \zcopyright
\pc \zlicense
\usediglot R \pc \zcopyrightR\usediglot\empty
\b 
\pc \zimagecopyrights
"""

_notebooks = ("Main", "Viewer", "PicList", "fnxr", "Import", "Advanced")

# Vertical Thumb Tab Orientation options L+R
_vertical_thumb = {
    "1" : (270,  90),
    "2" : (90,  270),
    "3" : (90,   90),
    "4" : (270, 270),
}

_olst = ["fr_savedLayout", "tb_Layout", "tb_Font", "tb_Body", "tb_NotesRefs", "tb_HeadFoot", "tb_Pictures",
         "tb_Advanced", "tb_Logging", "tb_TabsBorders", "tb_Diglot", "tb_StyleEditor", "tb_Viewer", 
         "tb_Peripherals", "tb_Cover", "tb_Finishing", "tb_Printers"]  # "tb_Help"

_dlgtriggers = {
    "dlg_multiBookSelector": "onChooseBooksClicked",
    "dlg_about":            "onAboutClicked",
    "dlg_password":         "onLockUnlockSavedConfig",
    "dlg_generatePL":       "onGeneratePicListClicked",
    "dlg_generateFRT":      "onGenerateClicked",
    "dlg_fontChooser":      "getFontNameFace",
    "dlg_features":         "onFontFeaturesClicked",
    "dlg_multiProjSelector": "onChooseTargetProjectsClicked",
    "dlg_gridSettings":     "adjustGridSettings",
    "dlg_overlayCredit":    "onOverlayCreditClicked",
    "dlg_sbPosition":       "onSBpositionClicked",
    "dlg_strongsGenerate":  "onGenerateStrongsClicked",
    "dlg_borders":          "onSBborderClicked",
    # "dlg_DBLbundle":        "onDBLbundleClicked",
    # "dlg_preview":          "????",
}

mac_menu = {
    "PTXprint": {
        "Quit": 'onDestroy',
    },
    # "Help": {
    #     "About": 'do_help',     # switch to the help tab or create a dialog
    # }
}

def _browsePTDir(parent=None):
    """Open a folder-chooser and return the selected Path, or None if cancelled."""
    fdialog = Gtk.FileChooserDialog(_("Base Projects Directory"), parent,
        Gtk.FileChooserAction.SELECT_FOLDER,
        (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
         _("Select"), Gtk.ResponseType.OK))
    fdialog.set_default_size(400, 300)
    fdialog.set_select_multiple(False)
    fresponse = fdialog.run()
    result = None
    if fresponse == Gtk.ResponseType.OK:
        result = Path(fdialog.get_filename() + "/")
    fdialog.destroy()
    return result


def chooseProjectsDir(candidates):
    """Show a dialog letting the user pick from multiple detected Paratext project
    directories, or browse for one if none were found.
    *candidates* is a list of dicts with keys 'path', 'label', and 'has_projects'
    (as returned by utils.find_pt_candidates).
    Returns the chosen path string, or None if the user cancels."""
    no_candidates = not candidates
    dlg = Gtk.Dialog(title=_("Choose Paratext Projects Folder"), modal=True)
    dlg.set_default_size(520, -1)
    dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
    if not no_candidates:
        btn_ok = dlg.add_button(_("Use Selected"), Gtk.ResponseType.OK)
        btn_ok.get_style_context().add_class("suggested-action")
        dlg.set_default_response(Gtk.ResponseType.OK)

    box = dlg.get_content_area()
    box.set_spacing(8)
    box.set_margin_start(16)
    box.set_margin_end(16)
    box.set_margin_top(12)
    box.set_margin_bottom(12)

    heading = Gtk.Label()
    if no_candidates:
        heading.set_markup(_("<b>No Paratext projects folder was located.</b>\n"
                             "Select a Base Projects folder to continue.\n"
                             "The Base Projects folder should contain one or more subfolders with USFM files."))
    else:
        heading.set_markup(_("<b>Multiple Paratext project folders were found.</b>\n"
                             "Choose the one you want PTXprint to use."))
    heading.set_xalign(0)
    heading.set_line_wrap(True)
    box.pack_start(heading, False, False, 0)

    group = None
    radio_buttons = []
    for c in candidates:
        note = _("(contains projects)") if c['has_projects'] else _("(empty — no projects yet)")
        rb = Gtk.RadioButton.new_with_label_from_widget(group, "")
        group = rb
        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        lbl_path = Gtk.Label(label=c['path'])
        lbl_path.set_xalign(0)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_weight_new(Pango.Weight.SEMIBOLD))
        lbl_path.set_attributes(attrs)
        lbl_note = Gtk.Label(label=note)
        lbl_note.set_xalign(0)
        lbl_note.get_style_context().add_class("dim-label")
        vb.pack_start(lbl_path, False, False, 0)
        vb.pack_start(lbl_note, False, False, 0)
        rb.get_child().destroy()
        rb.add(vb)
        box.pack_start(rb, False, False, 2)
        radio_buttons.append((rb, c['path']))

    # Pre-select first candidate that has projects, else first overall
    preferred = next((rb for rb, p in radio_buttons
                      if candidates[radio_buttons.index((rb, p))]['has_projects']), None)
    if preferred is None and radio_buttons:
        preferred = radio_buttons[0][0]
    if preferred is not None:
        preferred.set_active(True)

    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    box.pack_start(sep, False, False, 4)

    browse_label = _("Browse for a folder…") if no_candidates else _("Browse for a different folder…")
    browse_btn = Gtk.Button(label=browse_label)
    browse_btn._chosen_path = None

    def _on_browse(_btn):
        path = _browsePTDir(dlg)
        if path is not None:
            _btn._chosen_path = str(path)
            dlg.response(Gtk.ResponseType.OK)
    browse_btn.connect("clicked", _on_browse)
    box.pack_start(browse_btn, False, False, 0)

    box.show_all()
    response = dlg.run()
    chosen = None
    if response == Gtk.ResponseType.OK:
        if browse_btn._chosen_path is not None:
            chosen = browse_btn._chosen_path
        else:
            for rb, path in radio_buttons:
                if rb.get_active():
                    chosen = path
                    break
    dlg.destroy()
    return chosen


def getPTDir():
    txt = _("""Please locate the base directory in which one or more
Scripture project directories are located (or will be stored).

This message indicates that a Paratext projects folder was not
found automatically. PTXprint can still run without one — click
OK to choose a folder, or Cancel to quit.""")
    dialog = Gtk.MessageDialog(parent=None, message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK_CANCEL, text=txt)
    response = dialog.run()
    dialog.destroy()
    if response == Gtk.ResponseType.OK:
        return _browsePTDir()
    return None

def reset_gtk_direction():
    direction = Gtk.get_locale_direction()
    Gtk.Widget.set_default_direction(direction)

def getsign(b, v, a, m=""):
    r = ""
    if b > 0 and b < v:
        r = "-"
    if v < a:
        r = "+" + r
    return r

def dummy(*a):
    pass


# --- Data Structure for Window Geometry ---
@dataclass
class WindowGeometry:
    """A structured container for all window geometry and state."""
    # Client area
    x: int = -1
    y: int = -1
    width: int = 800
    height: int = 600
    maximized: bool = False
    
    # Monitor info
    monitor: int = 0
    mon_x: int = 0
    mon_y: int = 0
    mon_w: int = 0
    mon_h: int = 0

    # Frame/Decoration info
    outer_w: int = 0
    outer_h: int = 0
    dx: int = 0
    dy: int = 0

    @classmethod
    def fromDialog(cls, dialog):
        """Factory method to create a WindowGeometry instance from a GTK dialog."""
        if not dialog or not dialog.get_realized():
            return None
        
        gdk_win = dialog.get_window()
        if gdk_win is None:
            return None

        x, y = dialog.get_position()
        width, height = dialog.get_size()
        logger.debug(f"Size {width=} {height=}")

        screen = dialog.get_screen()
        monitor_num = screen.get_monitor_at_window(gdk_win)
        mon_rect = screen.get_monitor_geometry(monitor_num)

        try:
            frame = gdk_win.get_frame_extents()
            outer_w, outer_h = frame.width, frame.height
            dx, dy = frame.x - x, frame.y - y
        except Exception:
            outer_w, outer_h = width, height
            dx, dy = 0, 0
        
        try:
            maximized = bool(dialog.is_maximized()) if hasattr(dialog, "is_maximized") \
                        else bool(gdk_win.get_state() & Gdk.WindowState.MAXIMIZED)
        except Exception:
            maximized = False

        return cls(
            x=x, y=y, width=width, height=height, maximized=maximized,
            monitor=monitor_num,
            mon_x=mon_rect.x, mon_y=mon_rect.y, mon_w=mon_rect.width, mon_h=mon_rect.height,
            outer_w=outer_w, outer_h=outer_h, dx=dx, dy=dy
        )

    @classmethod
    def fromConfig(cls, userconfig, name):
        """Factory method to load geometry from a config object."""
        # Use getboolean for proper True/False parsing
        def gb(key, fb): return userconfig.getboolean("geometry", f"{name}_{key}", fallback=fb)
        def gi(key, fb): return userconfig.getint("geometry", f"{name}_{key}", fallback=fb)
        
        return cls(
            x=gi("x", -1), y=gi("y", -1), width=gi("width", 800), height=gi("height", 600),
            maximized=gb("maximized", False),
            monitor=gi("monitor", 0),
            mon_x=gi("mon_x", 0), mon_y=gi("mon_y", 0), mon_w=gi("mon_w", 0), mon_h=gi("mon_h", 0),
            outer_w=gi("outer_w", 0), outer_h=gi("outer_h", 0),
            dx=gi("dx", 0), dy=gi("dy", 0)
        )

    def toConfig(self, userconfig, name):
        """Saves the geometry instance to a config object."""
        if not userconfig.has_section("geometry"):
            userconfig.add_section("geometry")
        for key, value in asdict(self).items():
            userconfig.set("geometry", f"{name}_{key}", str(value))


# --- Helper Class to Manage Asynchronous Window Restoration ---
class WindowRestorer:
    """Manages the state and asynchronous process of restoring one window."""
    def __init__(self, screen, dialog, name, savedGeom, onDoneCallback):
        self.screen = screen
        self.dialog = dialog
        self.name = name
        self.geom = savedGeom
        self.onDone = onDoneCallback
        
        self.targetRect, self.targetIdx = self._pickSavedMonitor()
        self.handlerId = None
        self.timeoutId = None

    def run(self):
        """Starts the restoration process for the window."""
        if not self.dialog:
            self._finish()
            return

        if self.dialog.get_realized():
            GObject.idle_add(self._startPlacement)
        else:
            self.dialog.connect("map-event", lambda *a: self._startPlacement())

    def _pickSavedMonitor(self):
        """Choose a monitor deterministically: geometry -> index -> primary."""
        nmons = self.screen.get_n_monitors()
        # 1. Geometry match
        if self.geom.mon_w > 0 and self.geom.mon_h > 0:
            for i in range(nmons):
                r = self.screen.get_monitor_geometry(i)
                if (r.x, r.y, r.width, r.height) == (self.geom.mon_x, self.geom.mon_y, self.geom.mon_w, self.geom.mon_h):
                    return r, i
        # 2. Saved index
        if 0 <= self.geom.monitor < nmons:
            return self.screen.get_monitor_geometry(self.geom.monitor), self.geom.monitor
        # 3. Primary
        return self.screen.get_monitor_geometry(0), 0

    def _startPlacement(self):
        if self.geom.maximized:
            self._placeThenMaximize()
        else:
            self._applyNormalGeometry()

    def _applyNormalGeometry(self):
        try: self.dialog.unmaximize()
        except Exception as e: logging.debug(f"Failed to unmaximize: {e}")
        
        self.dialog.set_size_request(-1, -1)
        self.dialog.resize(self.geom.width, self.geom.height)
        #self.dialog.set_default_size(self.geom.width, self.geom.height)
        self.geom.width, self.geom.height = self.dialog.get_size()
        posx = max(self.geom.x, self.targetRect.x)
        posx = min(posx, self.targetRect.x + self.targetRect.width - self.geom.width)
        posy = max(self.geom.y, self.targetRect.y)
        posy = min(posy, self.targetRect.y + self.targetRect.height - self.geom.height)
        logger.debug(f"Moving dialog to {posx}, {posy} within {self.targetRect.x}+{self.targetRect.width}, {self.targetRect.y}+{self.targetRect.height}")
        display = Gdk.Display.get_default()
        self.dialog.set_role(f"ptxprint-{self.name}")
        try: self.dialog.move(posx, posy)
        except Exception as e: logging.debug(f"Failed to move/resize: {e}")
        
        self._finish()

    def _placeThenMaximize(self):
        try: self.dialog.unmaximize()
        except Exception as e: logging.debug(f"Failed to unmaximize for maximize: {e}")
        
        try:
            # Move window into the target monitor to ensure it maximizes there
            self.dialog.move(self.targetRect.x + 80, self.targetRect.y + 80)
        except Exception as e: logging.debug(f"Failed to move seed position: {e}")
        
        self.handlerId = self.dialog.connect("configure-event", self._onConfigure)
        self.timeoutId = GObject.timeout_add(250, self._onTimeout) # Safety net

    def _onConfigure(self, _widget, _event):
        gdk_win = self.dialog.get_window()
        if gdk_win and self.screen.get_monitor_at_window(gdk_win) == self.targetIdx:
            # It's on the right monitor, we can now maximize and finish.
            try: self.dialog.maximize()
            except Exception as e: logging.debug(f"Failed to maximize after configure: {e}")
            self._finish()
        return False

    def _onTimeout(self):
        # Fallback: if configure event fails, just maximize anyway
        try: self.dialog.maximize()
        except Exception as e: logging.debug(f"Failed to maximize on timeout: {e}")
        self._finish()
        return False # Don't re-arm timer

    def _finish(self):
        # Cleanup connections and invoke the completion callback
        if self.handlerId:
            try: self.dialog.disconnect(self.handlerId)
            except TypeError: pass # Fails if handler is already disconnected
            self.handlerId = None
        if self.timeoutId:
            GObject.source_remove(self.timeoutId)
            self.timeoutId = None
        
        if self.onDone:
            GObject.idle_add(self.onDone)


# View level numbers for the -u/--ui command line names, as in ls_uiLevel
_uilevels = {"mini": 2, "basic": 4, "regular": 5, "full": 6}

class GtkViewModel(ViewModel):

    def __init__(self, prjtree, userconfig, scriptsdir, args=None):
        # logger.debug("Starting init in gtkview")
        self._routes = {}
        super(GtkViewModel, self).__init__(prjtree, userconfig, scriptsdir, args)
        self.lang = args.lang if args.lang is not None else 'en'
        self.args = args
        self.initialised = False

    def __getattr__(self, name):
        ctrl = self._routes.get(name)
        if ctrl is None:
            raise AttributeError(name)
        return getattr(ctrl, name)

    def register(self, ctrl, names):
        for n in names:
            if n in self._routes or hasattr(type(self), n):
                raise RuntimeError(f"{n}: Already routed to {self._routes.get(n)} or defined in view")
            self._routes[n] = ctrl

    def _add_mac_menu(self, app, menudesc=mac_menu, parent=None):
        if parent is None:
            parent = Gio.Menu()
        for k, v in menudesc.items():
            if isinstance(v, str):
                action = Gio.SimpleAction.new(v, None)
                action.connect("activate", getattr(self, v, None))
                app.add_action(action)
                parent.append(k, f"app.{v}")
                # print(f"Appending action {k} to {v}")
            else:
                submenu = Gio.Menu()
                self._add_mac_menu(app, menudesc=v, parent=submenu)
                parent.append_submenu(k, submenu)
        return parent

    def setup_ini(self):
        # logger.debug("Starting setup_ini in gtkview")
        if sys.platform.startswith("win"):
            # import ctypes
            from ctypes import windll
            # Set DPI awareness
            try:
                windll.shcore.SetProcessDpiAwareness(2)  # DPI_AWARENESS_PER_MONITOR_AWARE
            except Exception:
                windll.user32.SetProcessDPIAware()  # Fallback for older Windows versions

        if not self.args.quiet:
            if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
                if sys.platform == "darwin":
                    runsplash_path = os.path.join(sys._MEIPASS, '..', 'MacOS', 'runsplash')
                    runsplash_path = os.path.abspath(runsplash_path)
                else:
                    runsplash_path = os.path.join(sys._MEIPASS, 'runsplash')
                cmds = [runsplash_path, os.path.join(pycodedir(), 'splash.glade')]
            else:
                cmds = [sys.executable, os.path.join(pycodedir(), "runsplash.py"), os.path.join(pycodedir(), "splash.glade")]
            try:
                self.splash = subprocess.Popen(cmds)
            except OSError as e:
                self.splash = None
                doError(_("PTXprint could not launch a required component (runsplash)."),
                        secondary=_("This may indicate a corrupted or incomplete installation.\n\n"
                                    "Please re-install PTXprint from:\n"
                                    "https://software.sil.org/ptxprint/download/\n\n"
                                    "Error: {}").format(e),
                        autocloseSeconds=0)
        else:
            self.splash = None

        self._setup_css()
        self.radios = {}
        self.hdrColWanted = {}  # Header/Footer column (L, R, A-G) asked for, even before that column is loaded
        GLib.set_prgname("ptxprint")
        gladefile = os.path.join(pycodedir(), "ptxprint.glade")
        GObject.type_register(GtkSource.View)
        GObject.type_register(GtkSource.Buffer)
        GObject.threads_init()
        tree = et.parse(gladefile)
        self.allControls = []
        modelbtns = set([v.widget for v in ModelMap.values() if v.widget is not None and v.widget.startswith("btn_")])
        self.btnControls = set()
        self.finddata = {}
        self.widgetnames = {}
        self.setup_book_button_styles()
        self.printers = init_printers(self)
        nid = None
        for node in tree.iter():
            if 'translatable' in node.attrib:
                node.text = _(node.text)
                del node.attrib['translatable']
            elif node.get('name', '') == 'name':
                node.text = _(node.text)
            if node.tag == "property" and nid is not None and not nid.startswith("lb_") and not nid.startswith("l_"):
                n = node.get('name')
                if n in ("name", "tooltip-text", "label") and node.text:
                    self.finddata[node.text.lower()] = (nid, 1 if  n == "tooltip-text" else 4)
                if n == 'name':
                    self.widgetnames[nid] = node.text
            if node.tag == "property" and node.get('name') in ('pixbuf', 'icon', 'logo'):
                node.text = os.path.join(pycodedir(), node.text)
            if node.tag == "object":
                nid = node.get('id')
                if nid is None:
                    pass
                elif nid == 'txbf_copyright':
                    node.set('class', 'GtkSourceBuffer')
                elif nid == 'textv_copyright':
                    node.set('class', 'GtkSourceView')
                elif nid == 'txbf_colophon':
                    node.set('class', 'GtkSourceBuffer')
                elif nid == 'textv_colophon':
                    node.set('class', 'GtkSourceView')
                elif nid.startswith("r_"):
                    m = re.match(r"^r_(.+)?_(.+)$", nid)
                    if m:
                        self.radios.setdefault(m.group(1), set()).add(m.group(2))
                if nid is not None:
                    pre, name = nid.split("_", 1) if "_" in nid else ("", nid)
                    if pre in ("bl", "btn", "bx", "c", "col", "ecb", "ex", "fcb", "fr", "gr", 
                               "l", "lb", "r", "s", "scr", "t", "tb", "textv", "tv", "rule", "img"):
                        self.allControls.append(nid)
                        if pre == "btn" and nid not in modelbtns:
                            self.btnControls.add(nid)
        logger.debug("Loading glade")
        xml_text = et.tostring(tree.getroot(), encoding='unicode', method='xml')
        self.builder = Gtk.Builder()
        self.builder.add_from_string(xml_text) # this is where the error/warning/critial msgs come from
        # Create controllers here since must register methods before connecting signals
        self.picListView = PicList(self.builder.get_object('tv_picListEdit'), self.builder, self)
        self.styleEditor = StyleEditorView(self)
        self.pdf_viewer = PDFViewer(self, self.builder.get_object("nbk_PDFviewer"), self.builder.get_object("tv_pdfContents"))
        self.adjView = AdjListView(self)
        self.tv_polyglot = Gtk.TreeView()
        self.gtkpolyglot = PolyglotSetup(self.builder, self, self.tv_polyglot)
        self.pubView = PublicationsView(self)
        setupCatalog(self)
        setupGtkFonts(self)

        self.builder.connect_signals_full(self.connect_signal, self)
        self._hideDialogsOnDelete()
        self.manualHelp = ManualHelp(self)     # F1, and Ctrl+click on a tab, open the User Manual there
        self.mw = self.builder.get_object("ptxprint")
        logger.debug("Glade loaded in gtkview")

        class MacApp(Gtk.Application):
            def __init__(self, view, *a, **kw):
                super().__init__(*a, flags=Gio.ApplicationFlags.NON_UNIQUE, **kw)
                GLib.set_application_name("PTXprint")
                self.view = view
                self.win = None
                self.hold()

            def do_startup(self):
                Gtk.Application.do_startup(self)
                GLib.set_prgname("org.sil.ptxprint")
                self.win = self.view.builder.get_object("mainapp_win")
                if not sys.platform.startswith("win"):
                    mb = self.view._add_mac_menu(self)
                    self.set_app_menu(mb)
                self.win.show_all()
                self.view.firstMethod()

            def do_activate(self):
                #Gtk.Application.do_activate(self)
                pass

            def on_window_destroy(self, widget):
                self.win.destroy()
                self.release()

        self.mainapp = MacApp(self)

        self.startedtime = time.time()
        self.lastUpdatetime = time.time() - 3600
        self.isDisplay = True
        self.searchWidget = []
        uiarg = getattr(self.args, 'ui', None)
        if uiarg is not None:
            self.uilevel = _uilevels[uiarg]
        else:
            self.uilevel = int(self.userconfig.get('init', 'userinterface', fallback='5'))
        self.set("c_quickRun", self.userconfig.getboolean('init', 'quickrun', fallback=False))
        self.set("c_updatePDF", self.userconfig.getboolean('init', 'updatepdf', fallback=True))
        self.set("c_bkView", self.userconfig.getboolean('init', 'bkview', fallback=True))
        logger.debug(f"Loaded UI level from user config: {self.uilevel}")
        self.painted = set()
        self.locked = set()
        self.config_dir = None
        self.booklistKeypressed = False
        self._mpsUpdating = False
        self.configKeypressed = False
        self.configNoUpdate = False
        self.noUpdate = False
        self.pendingPid = None
        self.pendingConfig = None
        self.otherDiglot = None
        self.notebooks = {}
        self.pendingerror = None
        self.testing = None
        self.highlight = False
        self.rtl = False
        self.isDiglotMeasuring = False
        # self.warnedSIL = False
        self.thickActive = False
        self.printReason = 0
        self.warnedMissingZvars = False
        self.blInitValue = None
        self.currCodeletVbox = None
        self.codeletVboxes = {}
        self.currentPDFpath = None
        self.ufPages = []
        self.picrect = None
        self.picframe = self.builder.get_object("fr_picPreview")
        self._picframe_connected = False
        self.fallbackPrj = None
        self.bkProgressDlg = None
        self.coverwiz = None
        self._coverwiz_cfg_stash = None

        self.initialize_uiLevel_menu()
        self.updateShowPDFmenu()
        self.mruBookList = self.userconfig.get('init', 'mruBooks', fallback='').split('\n')
        self.mruCopyTargets = [x for x in self.userconfig.get('init', 'mruCopyTargets', fallback='').split('\n') if x]

        llang = self.builder.get_object("ls_interfaceLang")
        btn_language = self.builder.get_object("btn_menu_lang")
        menu = Gtk.Menu()
        for row in llang:
            lang_name, lang_code = row[:2]
            label = Gtk.Label()
            if self.lang.startswith(lang_code):
                label.set_markup(f'<span foreground="medium blue"><b>{lang_name}</b></span>')
                # self.set("l_menu_uilang", _("Language ({})").format(lang_name))
                self.set("l_menu_uilang", _("Language"))
            else:
                label.set_text(lang_name)
            label.set_use_markup(True)
            label.set_xalign(0)
            item = Gtk.MenuItem()
            item.add(label)
            item.connect("activate", self.changeInterfaceLang, lang_code)
            menu.append(item)
        menu.show_all()
        btn_language.set_popup(menu)
        logger.debug(f"UI Language list: {[row[:] for row in llang]}")
        for n in _notebooks:
            nbk = self.builder.get_object("nbk_"+n)
            self.notebooks[n] = [Gtk.Buildable.get_name(nbk.get_nth_page(i)) for i in range(nbk.get_n_pages())]
        self.noInt = self.userconfig.getboolean('init', 'nointernet', fallback=None)
        if self.noInt is not None:
            self.set("c_noInternet", self.noInt)
        for fcb in ("project", "fontdigits", "script",
                    "textDirection", "glossaryMarkupStyle", "fontFaces", "featsLangs", "leaderStyle",
                    "picaccept", "pubusage", "pubaccept", "chklstFilter|0.75", "gridUnits", "gridOffset",
                    "fnHorizPosn", "xrHorizPosn", "snHorizPosn", "filterXrefs", "colXRside", "outputFormat", 
                    "stytcVpos", "strongsMajorLg", "strongswildcards", "strongsNdxBookId", "xRefExtListSource",
                    "sbBorderStyle", "ptxMapBook"):
            self.addCR("fcb_"+fcb, 0)
        self.cb_savedConfig = self.builder.get_object("ecb_savedConfig")
        # self.ecb_diglotSecConfig = self.builder.get_object("ecb_diglotSecConfig")
        self.ecb_impConfig = self.builder.get_object("ecb_impConfig")
        self.ecb_targetConfig = self.builder.get_object("ecb_targetConfig")
        for k, v in _object_classes.items():
            for a in v:
                w = self.builder.get_object(a)
                if w is None:
                    print("Can't find {}".format(a))
                else:
                    w.get_style_context().add_class(k)

        scripts = self.builder.get_object("ls_scripts")
        scripts.clear()
        for k, v in _allscripts.items():
            scripts.append([v, k])
        self.set('fcb_script', 'Zyyy') # i.e. Set it to "Default"

        self._setup_digits()
        self.fcb_fontdigits.set_active_id(_alldigits[0])

        mrubl = self.builder.get_object("ecb_booklist")
        mrubl.remove_all()
        for m in self.mruBookList:
            mrubl.append(None, m)

        mrucopy = self.builder.get_object("ecb_mpsTargets")
        if mrucopy is not None:
            mrucopy.remove_all()
            for m in self.mruCopyTargets:
                mrucopy.append(None, m)

        self.setupCustomPageSizes()

        imsets = self.builder.get_object("ecb_artPictureSet")
        imsets.remove_all()
        ims = getImageSets()
        if ims is not None:
            for imgid, name in ims:
                logger.debug(f"Found imageset: {imgid}")
                imsets.append(imgid, name)
            imsets.set_active(0)

        self.fileViews = []
        self.buf = []
        self.uneditedText = [""] * 8
        self.cursors = []
            
        if self.get("c_colophon") and self.get("txbf_colophon") == "":
            self.set("txbf_colophon", _defaultColophon)

        # Keep this tooltip safe for later
        self.frtMatterTooltip = self.builder.get_object("btn_infoViewEdit").get_tooltip_text()
        self.adjListTooltip = self.builder.get_object("l_AdjList").get_tooltip_text()

        polyset = self.builder.get_object('bx_polyglot')
        polyset.pack_start(self.gtkpolyglot, True, True, 0)
        # polyset.show_all()

        logger.debug("Create PicList")
        self.pubvarlist = self.builder.get_object("ls_zvarList")
        self.sbcatlist = self.builder.get_object("ls_sbCatList")
        self.strongsvarlist = self.builder.get_object("ls_strvarList")

        for w in self.allControls:
            if w.startswith(("c_", "s_", "t_", "r_")):  # These ("bl_", "btn_", "ecb_", "fcb_") don't work. But why not?
                self.builder.get_object(w).connect("button-release-event", self.button_release_callback)
        self.connectSimpleClicked()
        tv = self.builder.get_object("tv_zvarEdit")
        tv.connect("key-press-event", self.on_variables_keypress)

        value_col = tv.get_columns()[2]          # or find by title
        renderer = value_col.get_cells()[0]      # usually the CellRendererText

        self.var_value_renderer = renderer
        self.var_value_renderer.connect("editing-started", self._on_var_editing_started)
        self.var_value_renderer.connect("editing-canceled", self._on_var_editing_canceled)

        self._var_editable = None
        self._var_edit_path = None

        logger.debug("Static controls initialized")

        self.resetProjectsList()
        # 5. Connect the styling function to the ComboBox renderer
        combo = self.builder.get_object("fcb_project")
        renderer = combo.get_cells()[0] 
        combo.set_cell_data_func(renderer, self.set_project_style)

        # self.builder.get_object("fcb_diglotSecProject").set_wrap_width(wide)
        self.builder.get_object("scr_previewPDF").set_visible(False)
        self.getInitValues(addtooltips=self.args.identify)
        self.builder.get_object("l_updateDelay").set_label(_("({}s delay)").format(self.get("s_autoupdatedelay", 3.0)))
        self.updateFont2BaselineRatio()
        self.tabsHorizVert()
        self._section_desc_labels = {}
        self._setupCollapsibleSections()

        self.builder.get_object("tb_Printers").set_visible(True)
        logger.debug("Project list loaded")

        return True

    @staticmethod
    def connect_signal(builder, obj, name, handler, connect_obj, flags, self):
        p = None
        if "/" in handler:
            b = handler.split("/")
            if b[0] == "printers":
                p = self.printers[b[1]]
                hname = b[2]
        else:
            p = self
            hname = handler
        fn = getattr(p, hname, None)
        if fn is None:
            raise NotImplementedError(f"No method {handler} found for signal {name}")
        obj.connect(name, fn)

    def _on_var_editing_started(self, renderer, editable, path_str):
        self._var_editable = editable
        self._var_edit_path = Gtk.TreePath.new_from_string(path_str)
        editable.connect("key-press-event", self.on_variables_keypress)

    def _on_var_editing_canceled(self, renderer):
        self._var_editable = None
        self._var_edit_path = None

    def on_variables_keypress(self, widget, event):
        if event.keyval not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            return False

        is_shift = (event.keyval == Gdk.KEY_ISO_Left_Tab) or bool(event.state & Gdk.ModifierType.SHIFT_MASK)

        # If we're called from the cell editor, widget is a Gtk.Entry, not the TreeView
        if isinstance(widget, Gtk.Entry):
            tv = self.builder.get_object("tv_zvarEdit")
        else:
            tv = widget

        model = tv.get_model()
        if model is None:
            return False

        num_rows = len(model)
        if num_rows == 0:
            return True

        # Prefer the path we are editing (more accurate), else fall back to cursor
        path = getattr(self, "_var_edit_path", None)
        col = None
        if path is None:
            path, col = tv.get_cursor()
            if path is None:
                return True
        else:
            cur_path, col = tv.get_cursor()

        # 1) FORCE COMMIT before moving
        if isinstance(widget, Gtk.Entry):
            try:
                widget.editing_done()
                widget.remove_widget()
            except Exception:
                pass
        else:
            try:
                self.var_value_renderer.stop_editing(False)
            except Exception:
                pass

        idx = path.get_indices()[0]
        new_idx = (idx - 1) % num_rows if is_shift else (idx + 1) % num_rows
        new_path = Gtk.TreePath.new_from_indices([new_idx])

        # 2) Move AFTER GTK processes the edit (idle is better than an arbitrary timeout)
        def _move():
            tv.set_cursor(new_path, col, True)
            return False

        GLib.idle_add(_move)
        return True

    def connectSimpleClicked(self):
        def _connect(obj, signal_name, handler, wtype, wname):
            # Store handler id per-signal so we don't double-connect
            key = f"_simple_hid_{signal_name}"
            hid = getattr(obj, key, None)

            if hid is not None and obj.handler_is_connected(hid):
                # print(f"Signal '{signal_name}' is already connected to: {wtype} {widget_name} {wname}")
                return

            hid = obj.connect(signal_name, handler)
            setattr(obj, key, hid)
            # print(f"Connected '{signal_name}' signal to: {wtype} {widget_name} {wname}")

        for widget_name in _processing_needed:
            widget = self.builder.get_object(widget_name)

            if widget is None:
                print(f"Failed to connect: <None> {widget_name} (builder.get_object returned None)")
                continue

            wtype = type(widget).__name__
            wname = widget.get_name() if hasattr(widget, "get_name") else str(widget_name)

            try:
                if wtype in ("CheckButton", "GtkCheckButton", "ToggleButton", "GtkToggleButton",
                             "RadioButton", "GtkRadioButton"):
                    _connect(widget, "toggled", self.onSimpleClicked, wtype, wname)
                elif wtype in ("ComboBox", "GtkComboBox", "ComboBoxText", "GtkComboBoxText"):
                    _connect(widget, "changed", self.onSimpleClicked, wtype, wname)
                elif wtype in ("Entry", "GtkEntry", "SearchEntry", "GtkSearchEntry"):
                    _connect(widget, "changed", self.onSimpleClicked, wtype, wname)
                elif wtype in ("SpinButton", "GtkSpinButton"):
                    _connect(widget, "value-changed", self.onSimpleClicked, wtype, wname)
                elif wtype in ("Button", "GtkButton"):
                    _connect(widget, "clicked", self.onSimpleClicked, wtype, wname)
                else:
                    print(f">>> Skipping (unsupported type): {wtype} {widget_name} {wname}")

            except Exception as e:
                print(f"Failed to connect: {wtype} {widget_name} {wname} ({e.__class__.__name__})")

    def resetProjectsList(self):
        # 1. Get all projects and their last-modified times
        all_projects = self.prjTree.projectList()
        resource_projects = []
        projects_with_time = []
        for p in all_projects:
            if "_PTXprint" in p.path:
                resource_projects.append(p.guid) 
            config_file_path = os.path.join(p.path, "unique.id")
            try:
                mtime = os.path.getmtime(config_file_path)
            except FileNotFoundError:
                mtime = 0 # Projects without a unique.id file will be considered "oldest"
            projects_with_time.append({'p': p, 'mtime': mtime})

        # 2. If more than 10 projects, identify the most recent 10% (max of 10) of project IDs to be highlighted
        recent_project_ids = {}
        projects_with_time.sort(key=lambda x: x['mtime'], reverse=True)
        if len(all_projects) > 10:
            topTenPcnt = min(int(len(all_projects)/10), 10)
            # print(f"{topTenPcnt=}")
            recent_project_ids = {d['p'].prjid for d in projects_with_time[:topTenPcnt] if d['mtime'] > 0}
        if len(projects_with_time):
            self.fallbackPrj = projects_with_time[0]['p']

        # 3. Get models and clear them
        projects = self.builder.get_object("ls_projects")
        digprojects = self.builder.get_object("ls_digprojects")
        strngsfbprojects = self.builder.get_object("ls_strongsfallbackprojects")
        projects.clear()
        digprojects.clear()
        strngsfbprojects.clear()

        # 4. Populate models with styling information
        # Sort projects alphabetically (case-insensitive) for the final display order
        all_projects.sort(key=lambda p: p.prjid.lower()) 
        for p in all_projects:
            prjid = p.prjid
            guid = p.guid
            
            # Determine style based on whether the project is in our "recent" set
            is_recent = prjid in recent_project_ids
            weight = Pango.Weight.BOLD if is_recent else Pango.Weight.NORMAL
            if guid in resource_projects:
                color = "#800080" # purple if resource text
            elif is_recent:
                color = "#00008B" # blue if recent project
            else: 
                color = "#000000" # otherwise black

            # Append to all relevant models, adding style info to the main one
            projects.append([prjid, guid, weight, color]) 
            digprojects.append([prjid, guid]) # Other models don't need styling
            if os.path.exists(os.path.join(p.path, 'TermRenderings.xml')):
                strngsfbprojects.append([prjid, guid])

        # Add the special "Import..." option to the end of the main projects model.
        # We use a special GUID to identify this action item later.
        # We also give it a distinct blue (clickable) color.
        projects.append(["Import...", "__IMPORT_PROJECT__", Pango.Weight.NORMAL, "#0000CD"])
        combo = self.builder.get_object("fcb_project")
        wide = int(len(projects)/16)+1 if len(projects) > 14 else 1
        combo.set_wrap_width(wide)
        if not getattr(combo, '_scrollFix', False):
            combo.connect("notify::popup-shown", self._fixComboPopupScroll)
            combo._scrollFix = True
        self.builder.get_object("fcb_impProject").set_wrap_width(wide)
        self.builder.get_object("fcb_strongsFallbackProj").set_wrap_width(wide)

    def setFallbackProject(self):
        if self.fallbackPrj is not None:
            self.setPrjid(self.fallbackPrj.prjid, self.fallbackPrj.guid)
        else:
            self.onInstallBSBclicked(None)

    def set_project_style(self, cell_layout, cell, model, tree_iter, data=None):
        """
        Applies font weight and color to the ComboBox renderer based on the model.
        This is a cell data function.
        """
        # Column index 2 holds the font weight (an integer)
        # Column index 3 holds the foreground color (a string)
        font_weight = model.get_value(tree_iter, 2)
        fg_color = model.get_value(tree_iter, 3)
        
        # Apply the properties to the cell renderer
        cell.set_property('weight', font_weight)
        cell.set_property('foreground', fg_color)

    def _fixComboPopupScroll(self, combo, pspec):
        if not combo.props.popup_shown:
            return
        for win in Gtk.Window.list_toplevels():
            if win.get_type_hint() == Gdk.WindowTypeHint.COMBO:
                self._applyScrollToComboPopup(win)
                break

    def _applyScrollToComboPopup(self, popup_win, max_height=480):
        def fixSW(widget):
            if isinstance(widget, Gtk.ScrolledWindow):
                widget.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
                widget.set_max_content_height(max_height)
                widget.queue_resize()
                return True
            try:
                for child in widget.get_children():
                    if fixSW(child):
                        return True
            except AttributeError:
                pass
            return False
        fixSW(popup_win)

    def initialize_uiLevel_menu(self):
        levels = self.builder.get_object("ls_uiLevel")
        btn = self.builder.get_object("btn_menu_level")
        menu = Gtk.Menu()
        for row in levels:
            label_text = row[0]  # e.g., "Beginner (1)"
            level_value = int(row[1])  # e.g., 1

            label = Gtk.Label()
            if level_value == self.uilevel:
                label.set_markup(f'<span foreground="#0000CD"><b>{label_text}</b></span>')
            else:
                label.set_text(label_text)
            label.set_use_markup(True)
            label.set_xalign(0)

            item = Gtk.MenuItem()
            item.add(label)
            item.connect("activate", self.setUIlevel, level_value)
            menu.append(item)

        menu.show_all()
        btn.set_popup(menu)

    def updateShowPDFmenu(self):
        self.showPDFmode = self.userconfig.get('init', 'showPDFmode', fallback='preview')
        lst = self.builder.get_object("ls_showPDF")
        btn = self.builder.get_object("btn_menu_showPDF")
        menu = Gtk.Menu()
        for row in lst:
            label_text = row[0]
            option_value = row[1]
            label = Gtk.Label()
            if option_value == self.showPDFmode:
                label.set_markup(f'<span foreground="medium blue"><b>{label_text}</b></span>')
            else:
                label.set_text(label_text)
            label.set_use_markup(True)
            label.set_xalign(0)
            item = Gtk.MenuItem()
            item.add(label)
            item.connect("activate", self.set_showPDFmode, option_value)
            menu.append(item)
        menu.show_all()
        btn.set_popup(menu)

    def _setup_digits(self):
        digits = self.builder.get_object("ls_digits")
        currdigits = {r[0]: r[1] for r in digits}
        digits.clear()
        for d in _alldigits: # .items():
            v = currdigits.get(d, d.lower())
            digits.append([d, v])
        if self.project is None or self.project.prjid is None:
            return
        cfgpath = os.path.join(self.project.path, 'shared', 'fonts', 'mappings')
        if os.path.exists(cfgpath):
            added = set()
            for f in os.listdir(cfgpath):
                fname = f[:f.rindex(".")]
                if fname not in added:
                    digits.append([fname, fname])
                    added.add(fname)

    def _setup_css(self):
            # .dblbutton {font-size: 10px; min-height: 0; min-width:0;  padding:2px;}
        css = """
            .printbutton:active { background-color: chartreuse; background-image: None }
            .sbimgbutton:active { background-color: lightskyblue; font-weight: bold}
            .smallbutton {font-size: 10px; min-height: 0pt; min-width:10px;  padding:1px;}
            .tinybutton {font-size: 3pt; border:none; min-height: 0pt; min-width:10px;  padding:0pt;}
            .fontbutton {font-size: 12px}
            .scale-slider trough {min-height: 5px}
            tooltip {color: rgb(255,255,255); background-color: rgb(64,64,64)} 
            .stylinks {font-weight: bold; text-decoration: None; padding: 1px 1px}
            .stybutton {font-size: 12px; padding: 4px 6px}
            progressbar progress, progressbar trough {min-height: 24px}
            .mainnb tab {min-height: 0pt; margin: 0pt; padding-bottom: 6pt}
            .mainnb tab:checked {background-color: lightsteelblue}
            .mainnb tab:checked label {font-weight: bold}
            .viewernb {background-color: #d3d3d3}
            .graybox {background-color: #ecebea}
            .viewernb tab {min-height: 0pt; margin: 0pt; padding-bottom: 3pt}
            .smradio {font-size: 11px; padding: 1px 1px}
            .changed {font-weight: bold}
            .blue-label {color: blue; font-weight: bold}
            .red-label {color: red}
            .backsettingsfrt text {background-color: #fffff0;}
            .backsettingsadj text {background-color: #fff0ff;}
            .backsettings1 text {background-color: #f0f0ff;}
            .backsettings2 text {background-color: #fff0f0;}
            .backsettings3 text {background-color: #f0fff0;}
            
            .update-blue   {color: #3498db; /* A nice, friendly blue = update available*/}
            .update-orange {color: #f39c12; /* A noticeable orange = warning! out of date*/}
            .update-red    {color: #e74c3c; /* A strong, urgent red =majorly out of date */}
            button {transition: color 0.3s ease-in-out; /* Transition for a smooth color change */}
            
            .highlighted {background-color: peachpuff; background: peachpuff}
            label.highlighted {background-color: peachpuff;}
            .yellowlighted {background-color: rgb(255,255,102); background: rgb(255,255,102)}
            .attention {background-color: lightblue; background: lightblue}
            .warning {background: lightpink;font-weight: bold; color: darkred}
            entry.progress, entry.trough {min-height: 24px}
            combobox.highlighted {border: 3px solid peachpuff; border-radius: 4px}
            button.report-warn { background-color: peachpuff; background: peachpuff; background-image: none; }
            button.report-error { background-color: #ffb3b3; background: #ffb3b3; background-image: none; }
            """
        provider = Gtk.CssProvider()
        provider.load_from_data(css.encode("utf-8"))
        Gtk.StyleContext().add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def run(self, callback):
        super().setup_ini()
        logger.debug("Starting to run gtkview")
        self.callback = callback
        fc = initFontCache()
        logger.debug("Fonts initialised, well perhaps started")
        self.initialised = True
        for o in _olst:
            self.builder.get_object(o).set_sensitive(False)
        self.setPrintBtnStatus(1, _("No project set"))
        self.updateDialogTitle()

        logger.debug("Creating source views")
        lm = GtkSource.LanguageManager()
        langpath = os.path.join(pycodedir(), "syntax")
        sm = GtkSource.StyleSchemeManager()
        logger.debug(f"Setting syntax files path to {langpath}")
        lm.set_search_path([langpath])
        sm.set_search_path([langpath])
        for i,k in enumerate(["FrontMatter", "AdjList", "FinalSFM", "TeXfile", "XeTeXlog", \
                              "Settings1", "Settings2", "Settings3"]):
            self.cursors.append((0,0))
            if k == "AdjList":
                self.buf.append(None)
                self.fileViews.append((None, None))
                continue
            self.buf.append(GtkSource.Buffer())
            view = GtkSource.View.new_with_buffer(self.buf[i])
            scroll = self.builder.get_object("tb_" + k)
            scroll.add(view)
            self.fileViews.append((self.buf[i], view))
            view.set_left_margin(8)
            view.set_top_margin(6)
            view.set_bottom_margin(24)  
            view.set_show_line_numbers(True if i > 1 else False)
            view.set_editable(False if i in [2,3,4] else True)
            view.set_wrap_mode(Gtk.WrapMode.CHAR)
            view.pageid = "tb_"+k

            view.connect("focus-out-event", self.onViewerLostFocus)
            view.connect("focus-in-event", self.onViewerFocus)
            if not i in [2,3,4]: # Ignore the uneditable views
                # Set up signals to pick up any edits in the TextView window
                for evnt in ["key-release-event", "delete-from-cursor", 
                             "backspace", "cut-clipboard", "paste-clipboard"]:
                    view.connect(evnt, self.onViewEdited)
            view.connect("key-press-event", onTextEditKeypress, tuple([i]+list(self.fileViews[i])+[self]))
            if k == "FrontMatter":
                view.get_style_context().add_class(f"backsettingsfrt")
            if k.startswith("Settings"):
                view.get_style_context().add_class(f"backsettings{k[-1]}")

        scroll = self.builder.get_object("tb_AdjList")
        scroll.add(self.adjView.view)
        logger.debug("Setting project")
        if self.pendingPid is not None:
            self.setPrjid(*self.pendingPid, startup=True)
            self.pendingPid = None
        logger.debug("Setting config")
        if self.pendingConfig is not None:
            self.set("ecb_savedConfig", self.pendingConfig)
            self.pendingConfig = None

        tv = self.builder.get_object("tv_fontFamily")
        cr = Gtk.CellRendererText()
        col = Gtk.TreeViewColumn("Family", cr, text=0, weight=1)
        tv.append_column(col)
        ts = self.builder.get_object("t_fontSearch")
        tv.set_search_entry(ts)

        self.mw.show_all()
        self.set_uiChangeLevel(self.uilevel)
        self.setupTeXOptions()
        GObject.timeout_add(1000, self.monitor)
        if self.args is not None and self.args.capture is not None:
            self.testing = GtkTester(self.args.capture, self, full_archive=True, lean=self.args.lean)
            self.testing.startRecording()
        el = self.userconfig.getboolean('init', 'englinks', fallback=False)
        self.set("c_useEngLinks", el)
        # expert = self.userconfig.getboolean('init', 'expert', fallback=False)
        # self.set("c_showAdvancedOptions", not expert)
        # self.onShowAdvancedOptionsClicked(None)\
        if sys.platform == "darwin":
            try:
                settings = Gtk.Settings.get_default()
                packages = settings.get_property("gtk-mac-treat-file-as-package")
                new_packages = [p for p in packages if p.lower() != 'zip']
                settings.set_property("gtk-mac-treat-file-as-package", new_packages)
            except Exception as e:
                logger.debug(f"Could not modify GTK macOS setting: {e}")
        
        sys.excepthook = self.doSysError
        lsfonts = self.builder.get_object("ls_font")
        tvfonts = self.builder.get_object("tv_fontFamily")
        tvfonts.set_model(None)
        lsfonts.clear()
        tvfonts.set_model(lsfonts)
        self.builder.get_object('c_variableLineSpacing').set_sensitive(self.get("c_noGrid"))

        w = self.builder.get_object("col_noteLines")
        (rect, bline) = w.get_allocated_size()
        rect.width *= 0.75
        w.size_allocate_with_baseline(rect, bline)

        if self.splash is not None:
            self.splash.terminate()
            self.splash = None

        self.changed(False)
        logger.debug("Starting UI")
        try:
            if self.mainapp is not None:
                self.mainapp.run()
            else:
                Gtk.main()
        except Exception as e:
            s = traceback.format_exc()
            s += "\n{}: {}".format(type(e), str(e))
            self.doError(s, copy2clip=True)

    def firstMethod(self):
        """
        This is called first thing after the UI is set up and all is active.
        It hooks the save-on-exit mechanism and restores the previous session's
        window geometry.
        """
        # win.show_all() in do_startup has just re-shown everything the UI level hides, so apply it again
        self.set_uiChangeLevel(self.uilevel)
        self.doConfigNameChange(None)
        logger.debug(f"Main width={self.mainapp.win.get_size().width}")
        # Hook the save-on-exit event BEFORE restoring. This ensures that
        # if the app is opened and closed quickly, the save is still hooked.
        # The flag prevents connecting the signal more than once.
        if not getattr(self, "_geom_delete_hooked", False):
            self.mainapp.win.connect("delete-event", lambda *a: (self.saveWindowGeometry(), False))
            self._geom_delete_hooked = True

        # if sys.platform.startswith("win"): # Now restore window positions for all platforms?
        # The logic for sizing, positioning, and bringing the main window 
        # to the front is now fully contained within this one method.
        self.restoreWindowGeometry()

        if self.pdf_viewer is not None:
            self.pdf_viewer.hide_unused()
        logger.debug(f"Main width={self.mainapp.win.get_size().width}")

    def pause_logging(self):
        self.logactive = False

    def unpause_logging(self):
        self.logactive = True

    def monitor(self):
        if self.pendingerror is not None:
            doError(*self.pendingerror[:-1], **self.pendingerror[-1])
            self.pendingerror = None
        return True

    def onFindActivate(self, entry):
        self.onFindClicked(entry, Gtk.EntryIconPosition.PRIMARY, None)

    def onFindKey(self, entry, ev):
        if ev.keyval == Gdk.KEY_Escape:     # Esc clears the search (now connected in glade)
            self.onFindClicked(entry, Gtk.EntryIconPosition.SECONDARY, ev)
            return True
        return False                        # let all other keys through for normal typing

    def onFindClicked(self, entry, which, event):
        txt = self.get("t_find").lower()
        if which == Gtk.EntryIconPosition.PRIMARY:
            self.doFind(txt)
        else:
            self.doFind(None)

    def doFind(self, txt):
        for wid in self.searchWidget:
            self.highlightwidget(wid, highlight=False)
        self.searchWidget = []
        self.set("t_find", txt or "")
        if txt is None:
            return
        if self.builder.get_object(txt) is not None:
            self.highlightwidget(txt)
            return
        scores = {}
        for k, v in self.finddata.items():
            p = -1
            count = 0
            while True:
                p = k.find(txt, p+1)
                if p > -1:
                    count += 1
                else:
                    break
            if count > 0:
                s = scores.setdefault(v[0], 0)
                scores[v[0]] = s + count * v[1]
        choices = []
        entry = self.builder.get_object("t_find")
        for k in sorted(scores.keys(), key=lambda x:-scores[x]):
            n = self.widgetnames.get(k, None)
            if n is not None:
                choices.append((k, n))
        self._makeFindPopup(entry, choices)

    def _makeFindPopup(self, entry, choices):
        self.popover = Gtk.Popover()
        self.popover.set_position(Gtk.PositionType.TOP)
        self.popover.set_relative_to(entry)
        # Set the size of the pop-up help list
        popupHeight = min(300, min(7,len(choices))*30)
        self.popover.set_size_request(400, popupHeight)
        scr = Gtk.ScrolledWindow()
        scr.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)        
        ls = Gtk.ListStore(str, str)
        if len(choices):
            for w, v in choices:
                ls.append([w, v])
        else:
            ls.append(["t_find", _("No matches found - try another search term")])
        tv = Gtk.TreeView(model=ls)
        tv.set_headers_visible(False)
        tv.set_activate_on_single_click(True)
        tv.connect('row-activated', self._onFindRowActivated)
        cr = Gtk.CellRendererText()
        col = Gtk.TreeViewColumn(cell_renderer=cr, text=1)
        tv.append_column(col)
        scr.add(tv)
        self.popover.add(scr)
        self.popover.show_all()

    def _onFindRowActivated(self, tv, tp, tc):
        selection = tv.get_selection()
        model, i = selection.get_selected()
        self.highlightwidget(model[i][0], highlight=True)
        self.popover.destroy()

    def highlightwidget(self, wid, highlight=True):
        w = self.builder.get_object(wid)
        if w is None:
            return
        if highlight:
            self.searchWidget.append(wid)
            ui = self.uilevel
            setLevel = 0
            for i in sorted(_uiLevels):
                if wid in _uiLevels[i]:
                    if i > ui:
                        setLevel = i
                    break
            else:
                setLevel = 6
            if setLevel > 0:
                self.set_uiChangeLevel(setLevel)
        parent = w.get_parent()
        atfinish = None
        curry = 0 # w.get_allocation().y
        while parent is not None:
            curry += parent.get_allocation().y
            name = Gtk.Buildable.get_name(parent)
            # print(f"{name=}")
            if name.startswith("tb_"):
                if highlight:
                    w.get_style_context().add_class("highlighted")
                    keepgoing = True
                    for k, v in self.notebooks.items():
                        if name in v:
                            pgnum = v.index(name)
                            t = self.builder.get_object('nbk_{}'.format(k)).set_current_page(pgnum)
                            keepgoing = k != 'Main'
                            pw = w.get_parent()
                            if isinstance(parent, Gtk.ScrolledWindow):
                                def make_sw():
                                    sw = parent
                                    cv = curry
                                    tw = w
                                    def swidg():
                                        wy = tw.get_allocation().y
                                        vadj = sw.get_vadjustment()
                                        vadj.set_value(cv + wy)
                                        vadj.value_changed()
                                    return swidg
                                Gdk.threads_add_idle(0, make_sw())
                            break
                    if not keepgoing:
                        break
                else:
                    w.get_style_context().remove_class("highlighted")
                    break
            elif name.startswith("ex_"):
                parent.set_expanded(True)
            elif name in _dlgtriggers:
                if highlight:
                    w.get_style_context().add_class("highlighted")
                    getattr(self, _dlgtriggers[name])(None)
                else:
                    w.get_style_context().remove_class("highlighted")
                break
            parent = parent.get_parent()
        if atfinish is not None:
            Gdk.threads_add_idle(0, atfinish)

    def onMainConfigure(self, w, ev, *a):
        if self.picListView is not None:
            self.picListView.onResized()

    def getInitValues(self, addtooltips=False):
        self.initValues = {}
        allentries = [(x.texname, x.widget) for x in ModelMap.values()] + [("", b) for b in self.btnControls]
        for k, v in allentries:
            if v is None:
                continue
            if addtooltips and not k.endswith("_"):
                w = self.builder.get_object(v)
                if w is not None:
                    try:
                        t = w.get_tooltip_text()
                    except AttributeError:
                        continue
                    if t is not None:
                        t += "\n{}({})".format(k, v)
                    else:
                        t = "{}({})".format(k, v)
                    w.set_tooltip_text(t)
            if k and not v.startswith("r_"):
                self.initValues[v] = self.get(v, skipmissing=True)
        for r, a in self.radios.items():
            for v in a:
                w = self.builder.get_object("r_{}_{}".format(r, v))
                if w.get_active():
                    self.initValues["r_{}".format(r)] = v
        self.resetToInitValues()

    def resetToInitValues(self, updatebklist=True):
        self.loadingConfig = True
        self.rtl = False
        super().resetToInitValues(updatebklist=updatebklist)
        if self.picinfos is not None:
            self.picinfos.clear(self)
        self.diglotviews = {}
        self.polyglots = {}
        if self.gtkpolyglot is not None:
            self.gtkpolyglot.clear_polyglot_treeview()
        self.gtkpolyglot = None
        # Also reset the Peripheral tab Variables
        tv = self.builder.get_object("ls_zvarList")
        tv.clear()
        self.publications = {}
        if getattr(self, "pubView", None) is not None:
            self.pubView.load(self.publications)
        for k, v in self.initValues.items():
            if not updatebklist and k in self._nonresetcontrols:
                continue
            if k.startswith("bl_") or v is not None:
                self.set(k, v)
        self.colorTabs()
        self.loadingConfig = False

    def onResetPage(self, widget):
        pass

    def setUIlevel(self, menuitem, ui):
        self.set_uiChangeLevel(ui)
        
    def popdownMainMenu(self):
        menu_main = self.builder.get_object("menu_main")
        if isinstance(menu_main, Gtk.Popover):
            menu_main.popdown()        

    def set_uiChangeLevel(self, ui):
        if self.loadingConfig:
            return
        self.popdownMainMenu()
        if isinstance(ui, str):
            try:
                ui = int(ui)
            except ValueError:
                logger.warning(f"Unexpected ui value of {ui}")
                ui = 4

        if ui <= 0 or ui > 6:
            ui = 4

        pgId = self.builder.get_object("nbk_Main").get_current_page()
        self.uilevel = ui
        if not self.userconfig.has_section("init"):
            self.userconfig.add_section("init")
        self.userconfig.set('init', 'userinterface', str(ui))
        levels = self.builder.get_object("ls_uiLevel")
        levelname = None
        for r in levels:
            if int(r[1]) == ui:
                levelname = " ".join(r[0].split(" ")[:-1])  # remove (n)
                break
        # self.set("l_menu_level", _("View Level ({})").format(levelname) if levelname else _("View Level"))
        self.set("l_menu_level", _("View Level"))
        self.initialize_uiLevel_menu()

        # Apply UI filtering logic
        if ui < 6:
            for w in reversed(sorted(self.allControls)):
                self.toggleUIdetails(w, False)
            widgets = sum((v for k, v in _uiLevels.items() if ui >= k), [])
            if self.args.experimental & 1 != 0:
                widgets += _ui_experimental
        else:
            # Selectively turn things back on if their settings are enabled
            for k, v in _showActiveTabs.items():
                if self.get(k):
                    for w in v:
                        self.toggleUIdetails(w, True)
                
            widgets = set(self.allControls)
            if self.args.experimental & 1 == 0:
                for k in _ui_experimental:
                    widgets.discard(k)

        for w in sorted(widgets):
            if w not in _ui_keepHidden:
                self.toggleUIdetails(w, True)
                
        for nbp in ["nbk_fnxr", "nbk_PicList"]:
            self.builder.get_object(nbp).set_current_page(0)

        for b in "dbl gnr8frt gnr8pl mbs mps pw feats font guides ovrly strong sty".split():
            self.toggleUIdetails("btn_"+b+"_cancel", True)
            self.toggleUIdetails("btn_"+b+"_ok", True)
            
        self.noInternetClicked(None)
        self.updateMarginGraphics()
        self.colorTabs()
        self.onRotateTabsChanged()
        self.checkUpdates()
        # self.mw.resize(200, 200)
        self.builder.get_object("nbk_Main").set_current_page(pgId)
        for f, g, key, d in _collapsibleSections:
            self._updateSectionVisibility(key)
        self.updateHdrColumns()     # the UI level showed them all; hide them again for a monoglot
        return True

    def toggleUIdetails(self, w, state):
        # print(f"{w}={state}")
        if w in _ui_noToggleVisible:
            self.builder.get_object(w).set_sensitive(state)
        else:
            self.builder.get_object(w).set_visible(state)

    def noInternetClicked(self, btn):
        ui = self.uilevel
        if btn is not None:
            val = self.get("c_noInternet") or (ui < 6)
        else:
            val = self.noInt if self.noInt is not None else True
        adv = (ui >= 6)
        for w in "l_url_usfm l_homePage l_community l_trainingVideos l_reportBugs lb_trainingOnVimeo lb_masterSlides lb_chatBot lb_homePage lb_community lb_trainingOnPTsite lb_reportBugs lb_techFAQ lb_learnHowTo l_giveFeedback lb_giveFeeback btn_about".split():
            self.builder.get_object(w).set_visible(not val)
        newval = self.get("c_noInternet")
        self.noInt = newval
        self.userconfig.set("init", "nointernet", "true" if newval else "false")
        # Show Hide specific Help items
        for pre in ("l_", "lb_"):
            for h in ("ptxprintdir", "prjdir", "settings_dir"): 
                self.builder.get_object("{}{}".format(pre, h)).set_visible(adv)
        for w in ["lb_omitPics", "lb_techFAQ", "l_reportBugs", "lb_reportBugs"]:
            self.builder.get_object(w).set_visible(not newval and adv)
        for w in ["lb_ornaments_cat", "lb_tech_ref"]:
            self.builder.get_object(w).set_visible(adv)
        for w in ["l_techFAQ", "lb_userManual"]:     # the User Manual is for everyone
            self.builder.get_object(w).set_visible(True)
        self.builder.get_object("lb_openBible").set_sensitive(not newval)
        self.builder.get_object("lb_DBLdownloads").set_sensitive(not newval)
        self.i18nizeURIs()

    def i18nizeURIs(self):
        self.builder.get_object("l_url_usfm").set_label(_('More Info...'))
        tl = "" if self.get("c_useEngLinks") else \
             (uiLangCode(self.lang, ['ar_SA', 'my', 'zh', 'fr', 'hi', 'hu', 'id', 'ko', 'pt', 'ro', 'ru', 'es', 'th']) or "")
        for u in "homePage community techFAQ reportBugs".split(): # lb_DBLdownloads lb_openBible ?as well?
            w = self.builder.get_object("lb_" + u)
            if "translate.goog" in w.get_uri():
                continue
            site = w.get_uri()
            partA, partB = self.splitURL(site)
            partA = re.sub(r"\.", r"-", partA)
            
            if len(tl) and "/tree/" not in site:
                site = "{}.translate.goog/{}?_x_tr_sl=en&_x_tr_tl={}&_x_tr_hl=en&_x_tr_pto=wapp&_x_tr_hist=true".format(partA, partB, tl)
            w.set_uri(f'{site}')
            
    def splitURL(self, url):
        # Find the index of the first '/' after the initial '//'
        index = url.find('/', url.find('//') + 2)

        if index != -1:
            partA = url[:index]
            partB = url[index + 1:].rstrip('/')
        else:
            partA = url
            partB = ''

        return partA, partB

    def addCR(self, name, index):
        if "|" in name:
            name, size = name.split("|")
        else:
            size = None
        v = self.builder.get_object(name)
        setattr(self, name, v)
        c = Gtk.CellRendererText()
        if size is not None:
            width, height = c.get_fixed_size()
            width = float(size) * width
            c.set_fixed_size(width, height)
        v.pack_start(c, True)
        v.add_attribute(c, "text", index)

    def parse_fontname(self, font):
        m = re.match(r"^(.*?)(\d+(?:\.\d+)?)$", font)
        return [m.group(1), int(m.group(2))] if m else [font, 0]

    def get(self, wid, default=None, sub=-1, asstr=False, skipmissing=False):
        if "[" in wid:
            subi = wid.index("[")
            sub = int(wid[subi+1:-1])
            wid = wid[:subi]
        w = self.builder.get_object(wid)
        if w is None:
            if wid.startswith("+"):
                if hasattr(self, "get_"+wid[1:]):
                    res = getattr(self, "get_"+wid[1:])()
                    return res
            res = super().get(wid, default=default)
            if not skipmissing and not any(wid.startswith(x) for x in ("_", "r_")):
                logger.debug("Can't get {} in the model. Returning {}".format(wid, res))
            return res
        if wid.startswith("r_"):
            bits = wid.split("_")[1:]
            if len(bits) > 1:
                return w.get_active()
            return super().get(wid, default=default)
        if wid in PolyglotSetup.hdrColumnWidgets:
            return w.get_active_id() or self.hdrColWanted.get(wid, "L")
        return getWidgetVal(wid, w, default=default, asstr=asstr, sub=sub)

    def set(self, wid, value, skipmissing=False, useMarkup=False, sub=-1, mod=True):
        # if wid == 'fcb_diglotMerge':
            # print(f"{wid=} {value=}, {getcaller()}")
        if "[" in wid:
            subi = wid.index("[")
            sub = int(wid[subi+1:-1])
            wid = wid[:subi]
        if wid == "l_statusLine":
            self.builder.get_object("bx_statusMsgBar").set_visible(len(value))
            sl = self.builder.get_object("l_statusLine")
            self._setStatusColour(sl, warning=False)    # doStatus(warning=True) turns it orange afterwards
            if sl is not None and not value:
                sl.set_tooltip_text("")
            if not value:
                self._setPrvReportStatus("", "", None)
        w = self.builder.get_object(wid)
        if w is None:
            if wid.startswith("+"):
                m = getattr(self, "set_"+wid[1:], None)
                if m is not None and not isinstance(m, str):
                    if not getattr(self, "set_"+wid[1:])(value):
                        return
                wid = wid[1:]
            elif wid.startswith("r_"):
                bits = wid.split("_")[1:]
                if len(bits) > 1:
                    if value:
                        value = bits[1]
                super().set("r_"+bits[0], value)
                wid = "r_" + "_".join([bits[0], value])
                w = self.builder.get_object(wid)
                if w is not None:
                    w.set_active(True)
                return
            elif wid.startswith("c_") or wid.startswith("s_") and TeXpert.hasopt(wid[2:]):
                pass
            elif not skipmissing:
                if not wid.startswith('_'):
                    print(_("Can't set {} in the model").format(wid))
            super(GtkViewModel, self).set(wid, value)
            return
        if wid in PolyglotSetup.hdrColumnWidgets:
            # Pri/Sec (old configs) become L/R; a column not loaded yet is remembered for updateHdrColumns
            value = hdrColumn(value)
            self.hdrColWanted[wid] = value
            if not w.set_active_id(value):
                w.set_active_id("L")
            return
        setWidgetVal(wid, w, value, useMarkup=useMarkup, sub=sub)
        if wid in ("bl_fontR", "bl_fontB", "bl_fontI", "bl_fontBI") and not getattr(self, "loadingConfig", False):
            self.checkFontsMissing()    # keep the Print button in step however the fonts get set
        if mod and wid not in _ui_unchanged and not any(wid.startswith(x) for x in ("lb_", "nbk_")):
            self.changed()

    def getvar(self, k, default="", dest=None):
        if dest is None:
            varlist = self.pubvarlist
        elif dest == "strongs":
            varlist = self.strongsvarlist
        else:
            varlist = []
        # elif dest == "sbcats":
            # varlist = self.sbcatlist
        for r in varlist:
            if r[0] == k:
                return r[1]
        return default

    def setvar(self, k, v, dest=None, editable=True, colour=None):
        if dest is None:
            varlist = self.pubvarlist
        elif dest == "strongs":
            varlist = self.strongsvarlist
        # elif dest == "sbcats":
            # varlist = self.sbcatlist
        pub = self.pubvars_publishable.get(k, False)
        for r in varlist:
            if r[0] == k:
                r[1] = v
                r[2] = editable
                if colour is not None:
                    r[3] = colour
                if dest is None:            # only the publication variables have a publishable column
                    r[4] = pub
                break
        else:
            varlist.append([k, v, editable, colour] + ([pub] if dest is None else []))

    def on_zvarPubToggled(self, cr, path):
        self.pubvarlist[path][4] = not self.pubvarlist[path][4]
        self.pubvars_publishable[self.pubvarlist[path][0]] = self.pubvarlist[path][4]
        self.publications = self.pubView.save()
        self.pubView.load(self.publications)

    def allvars(self, dest=None):
        if dest is None:
            varlist = self.pubvarlist
        elif dest == "strongs":
            varlist = self.strongsvarlist
        # elif dest == "sbcats":
            # varlist = self.sbcatlist
        return [r[0] for r in varlist]

    def clearvars(self, dest=None):
        if dest is None:
            self.pubvarlist.clear()
        elif dest == "strongs":
            self.strongsvarlist.clear()
        # elif dest == "sbcats":
            # self.sbcatlist.clear()

    def getWidgetId(self, widget):
        return Gtk.Buildable.get_name(widget)       # because I can never remember this incantation

    def onDestroy(self, btn, *a):
        if self.testing is not None:
            self.testing.finalise()
        replayer = getattr(self, 'replayer', None)
        if replayer is not None:
            replayer.closing()
        for a in ('mprint', 'pubprint'):
            mprint = getattr(self, a, None)
            if mprint is not None:
                mprint.terminate()
        logger.debug(f"Main width={self.mainapp.win.get_size().width}")
        self.builder.get_object("mainapp_win").destroy()
        self.mainapp.quit()

    def onKeyPress(self, dlg, event):
        if event.keyval == Gdk.KEY_Escape:
            # print("Esc pressed, ignoring")
            return True

    def doSysError(self, tp, value, tb):
        s = "".join(traceback.format_exception(tp, value, tb))
        self.doError(s, copy2clip=True)

    def doError(self, txt, threaded=False, **kw):
        if threaded:
            self.pendingerror=(txt, kw)
        else:
            doError(txt, **kw)
        self.pauseNoUpdate()

    def _setStatusColour(self, sl, warning=False):
        # Same attributes as in the glade file; only the background changes (peachpuff for
        # warnings, matching the .highlighted CSS class)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_foreground_new(0x1212, 0x1212, 0x1212))
        attrs.insert(Pango.attr_background_new(*((0xffff, 0xdada, 0xb9b9) if warning else (0xdd1f, 0xf2ba, 0xff24))))
        sl.set_attributes(attrs)

    def doStatus(self, txt="", warning=False):
        btn = self.builder.get_object("btn_dismissStatusLine")
        if txt.startswith(r"\u"): # i.e. the results of an Alt-X (show unicode chars)
            btn.set_label(_(" Copy to Clipboard "))
            btn.set_tooltip_text(_("Copy these codes to the clipboard and hide the message."))
        else:
            btn.set_label(_("Dismiss"))
            btn.set_tooltip_text(_("Hide this message."))
        sl = self.builder.get_object("l_statusLine")
        self.set("l_statusLine", txt)
        if warning:
            self._setStatusColour(sl, warning=True)
        status = len(self.get("l_statusLine"))
        sl = self.builder.get_object("bx_statusMsgBar").set_visible(status)
        
    def onHideStatusMsgClicked(self, btn):
        t = self.builder.get_object("l_statusLine").get_label() 
        if t.startswith(r"\u"): # If the status message contains the results of an Alt-X (show unicode chars)
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(t, -1)
            clipboard.store()
        sl = self.builder.get_object("bx_statusMsgBar").set_visible(False)

    def waitThread(self, thread):
        while thread.is_alive():
            Gtk.main_iteration_do(False)
        
    def setPrintBtnStatus(self, idnty, txt=""):
        logger.debug(f"{idnty=} {len(txt) if txt is not None else 'None'} {getcaller(1)}")
        if txt is None or not len(txt):
            self.printReason &= ~idnty
        else:
            self.printReason |= idnty
        if txt or not self.printReason:
            self.doStatus(txt, warning=bool(txt))   # any text here is a reason printing is blocked
        for b in ["b_print", "btn_saveConfig"]:
            self.builder.get_object(b).set_sensitive(not self.printReason)
        if self.gtkpolyglot is not None:    
            self.builder.get_object("btn_adjust_diglot").set_sensitive(not self.printReason and len(self.gtkpolyglot.ls_treeview) == 2)

    def showDiglotTab(self):
        """ Select the Diglot tab once the project switch (which shows tab 0) has settled. """
        def _show():
            self.builder.get_object("nbk_Main").set_current_page(self.notebooks['Main'].index("tb_Diglot"))
            return False
        GLib.idle_add(_show)

    def print2ndDiglotTextClicked(self, btn):
        self.onOK(btn)
        
    def onOK(self, btn):
        if btn == self.builder.get_object("b_print2ndDiglotText"):
            pass
        elif self.otherDiglot is not None:
            # self.updateProjectSettings(self.otherDiglot[0].prjid, self.otherDiglot[0].guid, configName=self.otherDiglot[1], saveCurrConfig=True)
            self.changeBtnLabel("b_print", _("Print (Make PDF)"))
            self.builder.get_object("b_print2ndDiglotText").set_visible(False)
            self.builder.get_object("b_reprint").set_sensitive(True)
            self.set("fcb_project", self.otherDiglot[0].prjid)
            self.set("ecb_savedConfig", self.otherDiglot[1])
            self.otherDiglot = None
            self.showDiglotTab()    # we came from there
            return
        if isLocked():
            self.doStatus(_("Printing busy"), warning=True)
            return

        self.builder.get_object("l_updateDelay").set_label(_("({}s delay)").format(self.get("s_autoupdatedelay", 3.0)))
        print_count_str = self.get("_printcount", "")
        if print_count_str:
            print_count = int(print_count_str)
        else:
            print_count = 0
        print_count += 1
        self.set("_printcount", print_count, skipmissing=True)

        pgid = Gtk.Buildable.get_name(self.builder.get_object("nbk_Main").get_nth_page(int(self.get("nbk_Main"))))
        if pgid == "tb_Publications" and len(self.publications) and getattr(self, 'pubView', None) is not None:
            self.pubView.applyToView(view=self)

        jobs = self.getBooks(files=True, errors=True)
        if not len(jobs) or jobs[0] == '':
            self.doStatus(_("No books to print"), warning=True)
            return
        if self.checkFontsMissing():
            self.doStatus(_("One or more fonts have not been set yet"), warning=True)
            return
        # If the viewer/editor is open on an Editable tab, then "autosave" contents
        if Gtk.Buildable.get_name(self.builder.get_object("nbk_Main").get_nth_page(self.get("nbk_Main"))) == "tb_Viewer":
            pgnum = self.get("nbk_Viewer")
            if self.notebooks["Viewer"][pgnum] in ("tb_FrontMatter", "tb_AdjList", "tb_Settings1", "tb_Settings2", "tb_Settings3"):
                self.onSaveEdits(None)
        cfgname = self.cfgid
        if cfgname is None:
            cfgname = ""
        else:
            cfgname = "-" + cfgname
        if not os.path.exists(self.project.printPath(self.cfgid)):
            os.makedirs(self.project.printPath(self.cfgid))
        self.docreatediff = self.get("c_createDiff")
        if self.docreatediff:
            self.checkDiffPDF(announce=True)
        pdfnames = self.baseTeXPDFnames(diff=self.docreatediff)
        for basename in pdfnames:
            pdfname = os.path.join(self.project.printPath(self.cfgid), "..", basename) + ".pdf"
            exists = os.path.exists(pdfname)
            if exists:
                fileLocked = True
                while fileLocked:
                    try:
                        with open(pdfname, "ab+") as outf:
                            outf.close()
                    except PermissionError:
                        question = _("Please close the file in your PDF viewer.\
                         \n\n{}\n\n Note: It is better to use the Preview Pane.\
                                 \n See 'Show PDF' options on the PTXprint menu. \
                               \n\n       Do you want to try again?").format(basename + ".pdf")
                        if self.msgQuestion(_("Cannot update PDF file while it is locked!"), question):
                            continue
                        else:
                            self.doStatus(_("Close the old PDF file before you try again."), warning=True)
                            self.finished()
                            return
                    fileLocked = False
        if len(self.getNewBooks()):
            self.pauseNoUpdate()
        if self.get("c_processScript"):
            pdffile = self.project.printPath(self.baseTeXPDFnames(diff=False)[0]+".pdf")
            xdvname = os.path.join(self.project.printPath(self.cfgid), self.baseTeXPDFnames()[0] + ".xdv")
            pauseme = not os.path.exists(xdvname) or os.lstat(xdvname).st_size == 0
            script = self.get("btn_selectScript")
            if os.path.exists(pdffile) and script and os.path.exists(script):    # none chosen, or moved
                pdftime = os.lstat(pdffile).st_mtime
                scripttime = os.lstat(script).st_mtime
                pauseme = scripttime > pdftime
            if pauseme:
                self.pauseNoUpdate()
        self.onSaveConfig(None)
        self.checkUpdates()

        self.builder.get_object("spin_preview").start()     # after the checks that can give up
        self._incrementProgress(val=0.)
        self.builder.get_object("t_find").set_placeholder_text(_("Processing..."))
        self.builder.get_object("t_find").set_text("")
        try:
            job = self.callback(self, noaction=self.get("c_noupdate"))
        except Exception as e:
            if "SyntaxError" in str(type(e)):
            # if "SyntaxError" in type(e):
                s = _("Failed due to an error in the generated USFM file.") + "\n" + \
                    _("Run the Basic Checks in Paratext and try again.") + "\n"
            else:
                s = traceback.format_exc()
            s += "\n{}: {}".format(type(e), str(e))
            self.doError(s, copy2clip=True)
            unlockme()
            self.builder.get_object("spin_preview").stop()
            self.builder.get_object("t_find").set_placeholder_text("Search for settings")
            self.builder.get_object("t_find").set_text("")
            self.pauseNoUpdate()
        else:
            if job is None or getattr(job, "res", 0) == 0:
                self.unpauseNoUpdate()
            else:
                self.pauseNoUpdate()
                
    def onMainAppWinDeleted(self, widget, event): # Main App dialog (X button)
        self.saveWindowGeometry()
        self.onDestroy(widget)

    def onCancel(self, btn):
        self.saveWindowGeometry()
        self.onDestroy(btn)

    def warnStrongsInText(self, btn):
        if self.get("c_useXrefList") and self.get("c_strongsShowInText"):
            self.doStatus(_("Note: It may take a while for the PDF to be produced due to including Strong's numbers in the text."))
        else:
            self.doStatus("")

    def warnSlowRun(self, btn):
        ofmt = self.get("fcb_outputFormat")
        if self.get("c_includeillustrations") and ofmt != "Screen":
            self.doStatus(_("Note: It may take a while for pictures to convert for selected PDF Output Format ({}).".format(ofmt)))
        else:
            self.doStatus("")

    def outputFormatChanged(self, btn):
        if self.loadingConfig:
            return
        ofmt = self.get("fcb_outputFormat")
        self.enableDisableSpotColor(ofmt)
        if self.get("c_thumbtabs") and not self.get("c_tabsOddOnly"):
            if ofmt in ["CMYK", "Gray", "Spot"]:
                self.set("c_tabsOddOnly", True)
                self.doStatus(_("Thumb tabs set to 'Only Show on Odd Pages' for PDF Output Format ({}).".format(ofmt)))
        else:
            self.warnSlowRun(None)

    def enableDisableSpotColor(self, ofmt):
        for w in ["l_spotColor", "col_spotColor", "l_spotColorTolerance", "s_spotColorTolerance"]:
            self.builder.get_object(w).set_sensitive(ofmt == "Spot")

    def onAboutClicked(self, btn_about):
        dialog = self.builder.get_object("dlg_about")
        response = dialog.run()
        dialog.hide()

    def onBookScopeClicked(self, btn):
        self.bookrefs = None

    def onBookListChanged(self, ecb_booklist): # called on "focus-out-event"
        if not self.initialised:
            return
        # if self.loadingConfig:
            # return
        if self.booklistKeypressed:
            self.booklistKeypressed = False
            return
        self.doBookListChange()
        
    def onBkLstKeyPressed(self, btn, *a):
        # if self.loadingConfig:
            # return
        self.booklistKeypressed = True
        if self.blInitValue != self.get('ecb_booklist'):
            self.set("r_book", "multiple")

    def onBkLstFocusOutEvent(self, btn, *a):
        self.booklistKeypressed = False
        self.doBookListChange()

    def doBookListChange(self):
        self.bookrefs = None
        return

    def _bookListValidate(self):
        raw_bls = self.get('ecb_booklist', '').strip()
        normalized = unicodedata.normalize('NFD', raw_bls)
        no_accents = ''.join(ch for ch in normalized if unicodedata.category(ch) != 'Mn')
        cleaned = re.sub(r'[^A-Za-z0-9\-:;, ]+', '', no_accents)
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()
        bls = re.sub(r'-END', '-end', cleaned.upper())
        # Validate every letter-only token as a known USFM book code
        _valid = set(allbooks)
        bad_codes = [c for c in re.findall(r'\b([A-Z]+)\b', bls) if c not in _valid]
        if bad_codes:
            self.doError(
                _("Unknown book code: {}").format(', '.join(bad_codes)),
                secondary=_("'{}' is not a recognised book code.\n"
                             "Book codes must be 3-letter USFM codes (e.g. GEN, MAT, JHN, REV).").format(bad_codes[0])
            )
            return
        self.set('ecb_booklist', bls)
        self.bookrefs = None
        bl = self.getAllBooks()
        if not self.booklistKeypressed and not len(bl):
            self.set("ecb_book", list(bl.keys())[0])
        self.updateExamineBook()
        self.updateDialogTitle()
        self.disableLayoutAnalysis()
        # Save to user's MRU
        if bls in self.mruBookList or bls == "":
            return
        self.mruBookList.insert(0, bls)
        w = self.builder.get_object("ecb_booklist")
        w.prepend_text(bls)
        while len(self.mruBookList) > 10:
            self.mruBookList.pop(10)
            w.remove(10)
        self.userconfig.set('init', 'mruBooks', "\n".join(self.mruBookList))
        self.showmybook()

    pageSizeRe = re.compile(r'^[\d.]+\s*(?:mm|cm|in|")\s*[,xX]\s*[\d.]+\s*(?:mm|cm|in|")(?:\s*\(.*\))?$')

    def setupCustomPageSizes(self):
        """ Add the user's saved custom page sizes to the page size list, and let one be removed """
        self.customPageSizes = [x for x in self.userconfig.get('init', 'customPageSizes', fallback='').split('\n') if x]
        self.declinedPageSizes = set()
        for s in self.customPageSizes:
            self.addCustomPageSize(s, persist=False)
        combo = self.builder.get_object("ecb_pagesize")
        entry = combo.get_child() if combo is not None else None
        if entry is not None:
            entry.connect("populate-popup", self.onPageSizePopup)

    def addCustomPageSize(self, text, persist=True):
        """ Make a size that is not already in the list available to all projects. Matches the whole string. """
        text = (text or "").strip()
        combo = self.builder.get_object("ecb_pagesize")
        if combo is None or not self.pageSizeRe.match(text) or text in self.declinedPageSizes:
            return
        if any(row[0] == text for row in combo.get_model()):
            return
        combo.append_text(text)
        if persist and text not in self.customPageSizes:
            self.customPageSizes.append(text)
            self.userconfig.set('init', 'customPageSizes', "\n".join(self.customPageSizes))

    def onPageSizePopup(self, entry, menu):
        text = entry.get_text().strip()
        if text not in self.customPageSizes:
            return
        sep = Gtk.SeparatorMenuItem()
        item = Gtk.MenuItem(label=_("Remove '{}' from saved sizes").format(text))
        item.connect("activate", self.onRemoveCustomPageSize, text)
        for w in (sep, item):
            menu.append(w)
            w.show()

    def onRemoveCustomPageSize(self, item, text):
        self.customPageSizes.remove(text)
        self.userconfig.set('init', 'customPageSizes', "\n".join(self.customPageSizes))
        self.declinedPageSizes.add(text)     # the entry still holds it: don't save it again this session
        combo = self.builder.get_object("ecb_pagesize")
        for i, row in enumerate(combo.get_model()):
            if row[0] == text:
                combo.remove(i)
                break

    def onSaveConfig(self, btn, force=False):
        """ Save the view """
        if self.project.prjid is None or (not force and self.configLocked()):
            return
        newconfigId = self.getConfigName()
        if newconfigId != self.cfgid: # only for new configs
            # self.applyConfig(self.cfgid, newconfigId, nobase=True)
            self.updateProjectSettings(self.project.prjid, self.project.guid, configName=newconfigId, readConfig=True)
            self.updateSavedConfigList()
            stngdir = self.project.srcPath(self.cfgid)
            self.set("lb_settings_dir", '<a href="{}">{}</a>'.format(stngdir, stngdir))
            self.updateDialogTitle()
            self.disableLayoutAnalysis()
        self.userconfig.set("init", "project", self.project.prjid)
        self.userconfig.set("init", "nointernet", "true" if self.get("c_noInternet") else "false")
        self.userconfig.set("init", "quickrun",   "true" if self.get("c_quickRun")   else "false")
        self.userconfig.set("init", "updatepdf",  "true" if self.get("c_updatePDF")  else "false")
        self.userconfig.set("init", "bkview",     "true" if self.get("c_bkView")     else "false")
        self.noInt = self.get("c_noInternet")
        self.addCustomPageSize(self.get("ecb_pagesize"))
        self.userconfig.set("init", "englinks",  "true" if self.get("c_useEngLinks") else "false")
        if sys.platform.startswith("win"):
            self.saveWindowGeometry()
        if self.cfgid is not None:
            self.userconfig.set("init", "config", self.cfgid)
        self.saveConfig(force=force)
        self.onSaveEdits(None)

    def writeConfig(self, cfgname=None, force=False):
        super().writeConfig(cfgname=cfgname, force=force)
        if self.project.prjid is not None:
            self.picChecksView.writeCfg(self.project.srcPath(), self.cfgid)

    def createConfig(self, diff=None):
        self.publications = self.pubView.save()
        config = super().createConfig(diff=diff)
        if self.coverwiz is not None:
            self.coverwiz.saveConfig(config)
        elif self._coverwiz_cfg_stash is not None and \
                self._coverwiz_cfg_stash.has_section("coverwiz"):
            if not config.has_section("coverwiz"):
                config.add_section("coverwiz")
            for opt in self._coverwiz_cfg_stash.options("coverwiz"):
                config.set("coverwiz", opt,
                           self._coverwiz_cfg_stash.get("coverwiz", opt))
        return config

    def onDeleteConfig(self, btn):
        cfg = self.get("t_savedConfig")
        delCfgPath = self.project.srcPath(cfg)
        sec = ""
        if cfg == 'Default':
            ui = self.uilevel
            self.resetToInitValues()
            self.set_uiChangeLevel(ui)
            self._releaseAdjLists((delCfgPath,), repoint=False)   # repointing would reload what we delete
            if not self._removeTree(delCfgPath):   # (a project may not have a Default folder yet)
                sec = _("But the 'Default' folder could not be erased completely:") + "\n" + delCfgPath

            self.writeConfig(cfgname="Default", force=True)
            self.triggervcs = True
            self.updateFonts()
            self.readConfig("Default")
            self.fillCopyrightDetails()
            self.doStatus(_("The 'Default' layout settings have been reset.") + sec, warning=bool(sec))
            return
        else:
            dialog = self.builder.get_object("dlg_confirmDelete")
            dialog.set_property("text", _("You are about to REMOVE the '{}' layout").format(cfg))
            dialog.format_secondary_text(_("Its settings and working files will be deleted.\n"
                    "Any PDFs already created from it will NOT be deleted.\n\n"
                    "Are you sure you want to DELETE it?"))
            response = dialog.run()
            dialog.hide()
            if response != Gtk.ResponseType.YES:
                return # Don't delete anything!
            msg = _("Deleted layout: {}").format(cfg)
            
            if not cfg or not delCfgPath or not os.path.exists(os.path.join(delCfgPath, "ptxprint.cfg")):
                self.doStatus(_("Internal error occurred, trying to delete a directory tree") + _("Folder: ") + str(delCfgPath), warning=True)
                return
            # Switch to Default first: reloading settings fires handlers that write into the
            # current config's folder (e.g. changes.txt), so the deleted config must not be current
            self.set("t_savedConfig", "Default")
            self.updateProjectSettings(self.project.prjid, self.project.guid, saveCurrConfig=False,
                                       configName="Default", readConfig=True)
            if self.cfgid != "Default":     # never delete the config we are still standing in
                self.doStatus(_("Could not switch to the Default layout, so nothing was deleted."), warning=True)
                return
            # Release the previewed PDF so Windows doesn't block deleting this config's output
            self.pdf_viewer.clear(widget=self.builder.get_object("dlg_preview"))
            # Only this config's working folder; its PDFs in local/ptxprint are deliberately kept
            outPath = self.project.printPath(cfg, noext=True)
            # Drop every adjust list still aimed at the deleted config. The Adjust List view saves
            # the list it holds when it next changes book, and that save recreated <cfg>/AdjLists,
            # leaving a ghost folder that blocked reusing the name.
            self._releaseAdjLists((delCfgPath, outPath))
            # A print run chdirs into outPath, and Windows won't remove a process's current folder
            cwd = os.path.normcase(os.path.abspath(os.getcwd()))
            for p in (delCfgPath, outPath):
                pAbs = os.path.normcase(os.path.abspath(p))
                if cwd == pAbs or cwd.startswith(pAbs + os.sep):
                    os.chdir(self.project.printPath(None))
                    break
            leftovers = [p for p in (delCfgPath, outPath) if not self._removeTree(p)]
            if len(leftovers):
                msg += "\n" + _("Some files could not be deleted (they may be open in another program):") \
                        + "\n" + "\n".join(leftovers)
            self.project.configs.pop(cfg, None)
            self.updateDialogTitle()
            self.triggervcs = True
            self.doStatus(msg, warning=bool(leftovers))
            self.updateSavedConfigList()
        self.colorTabs()

    def _releaseAdjLists(self, paths, repoint=True):
        """ Forget (without saving) any adjust list whose files live under one of paths,
            and (if repoint) point the Adjust List view at the current config's list instead """
        roots = tuple(os.path.normcase(os.path.abspath(p)) + os.sep for p in paths if p)
        def inside(adj):
            for f in (getattr(adj, 'adjfile', None), getattr(adj, 'trigfile', None)):
                if f and os.path.normcase(os.path.abspath(f)).startswith(roots):
                    return True
            return False
        self.adjlists = {k: v for k, v in self.adjlists.items() if not inside(v)}
        if inside(getattr(self.pdf_viewer, 'adjlist', None)):
            self.pdf_viewer.adjlist = None
        if inside(self.adjView.adjlist):
            bk = self.get("ecb_examineBook") if repoint else None
            self.adjView.set_model(self.get_adjlist(bk) if bk else None, save=False)

    def _removeTree(self, path, attempts=5):
        """ Delete a folder tree as thoroughly as Windows allows: clear read-only flags and retry
            briefly, since a virus scanner, indexer or sync tool may hold a file for a moment.
            Returns True when the folder is gone """
        def onerror(func, p, exc_info):
            try:
                os.chmod(p, stat.S_IWRITE)
                func(p)
            except OSError:
                pass        # the existence check below decides whether to try again
        for i in range(attempts):
            if not os.path.exists(path):
                return True
            rmtree(path, onerror=onerror)
            if not os.path.exists(path):
                return True
            logger.debug(f"Could not yet remove {path} (attempt {i+1})")
            time.sleep(0.2 * (i + 1))
        return not os.path.exists(path)
        self.disableLayoutAnalysis()

    def updateBookList(self):
        self.noUpdate = True
        cbbook = self.builder.get_object("ecb_book")
        cbbook.set_model(None)
        lsbooks = self.builder.get_object("ls_books")
        lsbooks.clear()
        # if self.ptsettings is not None:
        bks = self.getAllBooks()
        for b in bks:
            # if b not in ("FRT", "INT"):
            if b != "FRT": # We no longer list the FRT book in the book chooser(s)
                # ind = books.get(b, 0)-1
                # if 0 <= ind <= len(bp) and bp[ind - 1 if ind > 39 else ind] == "1":
                lsbooks.append([b])
        cbbook.set_model(lsbooks)
        # cbbook.set_wrap_width(13)
        self.noUpdate = False

    def updateSavedConfigList(self):
        self.configNoUpdate = True
        currConf = self.userconfig.get("projects", self.project.prjid, fallback=self.get("ecb_savedConfig"))
        self.cb_savedConfig.remove_all()
        savedConfigs = sorted(self.project.configs.keys(), key=str.lower)
        if len(savedConfigs):
            for cfgName in savedConfigs:
                self.cb_savedConfig.append_text(cfgName)
            if currConf in savedConfigs:
                self.set("ecb_savedConfig", currConf)
            else:
                self.set("ecb_savedConfig", "Default")
        else:
            self.configNoUpdate = False
            self.builder.get_object("t_savedConfig").set_text("")
            self.builder.get_object("t_configNotes").set_text("")
        self.configNoUpdate = False
        self._updateConfigButtons(self.cfgid)

    def _fillConfigList(self, prjwname, configlist):
        impprj = self._getProject(prjwname)
        if impprj is None:
            return 0
        impConfigs = sorted(impprj.configs.keys())
        configlist.remove_all()
        if len(impConfigs):
            for cfgName in impConfigs:
                configlist.append_text(cfgName)
        return len(impConfigs)

    def updateimpProjectConfigList(self):
        if self._fillConfigList("fcb_impProject", self.ecb_impConfig) > 0:
            self.set("ecb_impConfig", "Default")

    def updatetgtProjectConfigList(self):
        if self._fillConfigList("ecb_targetProject", self.ecb_targetConfig) > 0:
            self.set("ecb_targetConfig", "Default")
            
    def updateAllConfigLists(self):
        self.updateSavedConfigList()
        self.updateimpProjectConfigList()
        self.updatetgtProjectConfigList()
        # self.updateDiglotConfigList()
    
    def loadConfig(self, config, clearvars=True, **kw):
        self.updateBookList()
        if clearvars:
            self.unpaintUnlock()
        super(GtkViewModel, self).loadConfig(config, clearvars=clearvars, **kw)
        self.addCustomPageSize(self.get("ecb_pagesize"), persist=False)
        if clearvars:
            for k, v in _sensitivities.items():
                if k.startswith("r_"):
                    continue
                state = self.get(k)
                for w in v:
                    obj = self.builder.get_object(w)
                    if obj is not None:
                        obj.set_sensitive(state)
            for k, v in _nonsensitivities.items():
                if k.startswith("r_"):
                    continue
                state = not self.get(k)
                for w in v:
                    obj = self.builder.get_object(w)
                    if obj is not None:
                        obj.set_sensitive(state)
            self.updateGutterOffset()
        self.updateMarginNotesInner(mod=False)
        self.updateHeadingInMargin()
        self.pubView.load(self.publications)
        self.colorTabs()
        self.updateMarginGraphics()
        self.sensiVisible('c_lockUI4Layout') # Why does this do nothing? Is it in the wrong place?
        self.onExtListSourceChanges(None)
        # self.onExpertModeClicked(None)
        self.checkDiffPDF()
        for f, g, key, d in _collapsibleSections:
            self._updateSectionVisibility(key)
        if config.has_section("coverwiz"):
            if self.coverwiz is not None:
                self.coverwiz.loadConfig(config)
            else:
                self._coverwiz_cfg_stash = config
        else:
            # This config has no cover wizard settings: forget the previous config's, or they would
            # be saved into this one and the wizard would not know it is being used for the first time
            if self.coverwiz is not None:
                self.coverwiz.window.hide()
            self.coverwiz = None
            self._coverwiz_cfg_stash = None
        self.unpauseNoUpdate()

    def colorTabs(self):
        col = "#0000CD"
        def stylize(text, is_active):
            return f"<span color='{col}'>{text}</span>" if is_active else str(text)
        # Structure: (label_id, text_to_style, active_condition_lambda)
        simple_labels = [
            ("lb_Peripherals", _("Peripherals"), lambda s: any(s.get(k) for k in 
                ["c_inclFrontMatter", "c_autoToC", "c_frontmatter", "c_inclBackMatter"])),
            ("lb_Pictures", _("Pictures"),       lambda s: s.get("c_includeillustrations")),
            ("lb_Diglot",   _("Diglot"),         lambda s: s.get("c_diglot")),
            ("lb_Finishing", _("Finishing"),     lambda s: s.get("fcb_pagesPerSpread") != "1"),
            ("lb_xrefs",  _("Cross-References"), lambda s: s.get("c_useXrefList")),
            ("lb_Cover",    _("Cover"),          lambda s: s.get("c_makeCoverPage")),
            ("lb_Advanced", _("Advanced"),       lambda s: any(s.get(f"c_{w}") for w in 
                ["processScript", "usePrintDraftChanges", "usePreModsTex", "useModsTex", 
                 "useCustomSty", "useModsSty", "interlinear"])),]

        # --- Process simple labels ---
        for label_id, text, is_active_fn in simple_labels:
            if lb := self.builder.get_object(label_id):
                lb.set_markup(stylize(text, is_active_fn(self)))

        # --- Handle labels with more complex markup structure ---
        # The _() calls are outside the f-strings so that xgettext can find these strings
        font_active = self.get("c_colorfonts")
        fontsText = _('Fonts')
        scriptsText = _('Scripts')
        self.builder.get_object("lb_Font").set_markup(f"{stylize(fontsText, font_active)}+{scriptsText}")
        xref_active = self.get("c_useXrefList")
        notesText = _('Notes+')
        refsText = _('Refs')
        self.builder.get_object("lb_NotesRefs").set_markup(f"{notesText}{stylize(refsText, xref_active)}")

        # --- Special Case: Tabs + Borders (logic is unique) ---
        fr_tabs = self.builder.get_object("fr_tabs")
        fr_borders = self.builder.get_object("fr_borders")
        vis_tabs = fr_tabs.get_visible() if fr_tabs else False
        vis_borders = fr_borders.get_visible() if fr_borders else False
        show_fallback = not (vis_tabs or vis_borders)
        part_data = [
            {'text': _("Tabs"),    'show': vis_tabs or show_fallback,    'active': self.get("c_thumbtabs")},
            {'text': _("Borders"), 'show': vis_borders or show_fallback, 'active': self.get("c_useOrnaments")},]
        visible_parts = [stylize(p['text'], p['active']) for p in part_data if p['show']]
        self.builder.get_object("lb_TabsBorders").set_markup("+".join(visible_parts))

    def paintLock(self, wid, lock, editableOverride):
        wids = []
        if wid.startswith("r_"):
            wids = ["{}_{}".format(wid, v) for v in self.radios.get(wid[2:], [])]
        if not len(wids):
            wids = [wid]
        for wid in wids:
            w = self.builder.get_object(wid)
            if w is None:
                continue
            if lock and not editableOverride:
                if w.get_sensitive():
                    self.locked.add(wid)
                    w.set_sensitive(False)
            elif editableOverride:
                self.painted.add(wid)
                w.get_style_context().add_class("highlighted")

    def unpaintUnlock(self):
        for wid in self.painted:
            if wid.startswith("txbf_"):
                pass
            else:
                w = self.builder.get_object(wid)
                w.get_style_context().remove_class("highlighted")
        self.painted.clear()
        for wid in self.locked:
            w = self.builder.get_object(wid)
            w.set_sensitive(True)
        self.locked.clear()

    def sensiVisible(self, k, focus=False, state=None):
        if state is None:
            state = self.get(k)
        for d, l in [(_sensitivities, lambda x: x), (_nonsensitivities, lambda x: not x)]:
            if k not in d:
                continue
            if k.startswith("r_"):
                anyset = False
                for a, v in d[k].items():
                    s = self.get(a)
                    if s:
                        anyset = s
                    for w in v:
                        wid = self.builder.get_object(w)
                        if wid is not None and wid not in self.locked:
                            wid.set_sensitive(l(s))
                if not anyset:
                    v = list(d[k].values())[0]
                    for w in v:
                        wid = self.builder.get_object(w)
                        if wid is not None and wid not in self.locked:
                            wid.set_sensitive(l(s))
            else:
                for w in d[k]:
                    wid = self.builder.get_object(w)
                    if wid is not None and wid not in self.locked:
                        wid.set_sensitive(l(state))
        if focus and k in _sensitivities:
            self.builder.get_object(_sensitivities[k][0]).grab_focus()
        if k == "c_diglot":
            self.updateHdrColumns()     # show/hide + refill the Header/Footer column drop-downs
        return state

    def onSimpleClicked(self, btn):
        wid = Gtk.Buildable.get_name(btn)
        self.sensiVisible(wid)
        self.colorTabs()
        if wid not in _ui_unchanged:
            self.changed()
        if wid in _processing_needed:
            self.pauseNoUpdate()

    def onLocalFRTclicked(self, w):
        # Only a click by the user may switch the Colophon: a user may want both, and has chosen so earlier.
        # Setting the check box from code (e.g. the Cover Wizard turning Local Front Matter on) fires this
        # signal too, and passes the button as w, so w being set does not mean the user clicked it.
        # A real click or key press leaves the check box with the keyboard focus; a set() never does.
        if self.loadingConfig:
            return
        byUser = w is not None and w.has_focus()
        coverOffMsg = _("The Cover is disabled because Local Front Matter is turned off.")
        if self.get('c_frontmatter'):
            if self.get("l_statusLine") == coverOffMsg:
                self.doStatus("")       # Local Front Matter is on again, so that is no longer true
            if byUser:
                self.set('c_colophon', False)
            frtpath = self.configFRT()
            # when FRT doesn't even exist yet, or is empty:
            if not os.path.exists(frtpath) or \
                  (os.path.exists(frtpath) and os.path.getsize(frtpath) == 0):
                self.generateFrontMatter()
                self.rescanFRTvarsClicked(None, autosave=False)
                self.onViewerChangePage(None, None, 0, forced=True)
        else:
            if byUser:
                self.set('c_colophon', True)
            if self.get('c_makeCoverPage'):
                self.doStatus(coverOffMsg)
                self.set('c_makeCoverPage', False)
    
    def onFnPosChanged(self, btn):
        if self.get("r_fnpos") == "column" and self.get("r_xrpos") == "normal":
            self.set("r_xrpos", "column")

        if self.get("r_fnpos") == "normal" and self.get("r_xrpos") == "column":
            self.set("r_xrpos", "normal")
    
    def onXrefLocnClicked(self, btn):
        # if self.get("r_xrpos") == "blend" and self.get("r_fnpos") == "column":
            # self.set("r_fnpos", "normal")

        if self.get("r_xrpos") == "column" and self.get("r_fnpos") == "normal":
            self.set("r_fnpos", "column")

        if self.get("r_xrpos") == "normal" and self.get("r_fnpos") == "column":
            self.set("r_fnpos", "normal")

        if self.get("r_xrpos") in ("centre", "column"):
            self.set("r_fnpos", "column")

        if self.get("r_xrpos") == "centre":
            self.builder.get_object("ex_xrListSettings").set_expanded(True)
        
        self.onSimpleClicked(btn)
        try:
            self.styleEditor.setval("x", "NoteBlendInto", "f" if self.get("r_xrpos") == "blend" else None)
        except KeyError:
            return
    
    def onVertRuleClicked(self, btn):
        self.onSimpleClicked(btn)
        self.updateGutterOffset()
        self.updateMarginGraphics()

    def updateGutterOffset(self):
        # "Adjust Top" of the gutter rule needs two columns AND the vertical rule
        state = bool(self.get("c_doublecolumn") and self.get("c_verticalrule"))
        for w in ("l_colgutteroffset", "s_colgutteroffset"):
            self.builder.get_object(w).set_sensitive(state)

    def on2colClicked(self, btn):
        self.onSimpleClicked(btn)
        self.updateGutterOffset()
        self.updateMarginGraphics()
        self.updateMarginNotesInner(mod=not self.loadingConfig)
        self.updateDialogTitle()
        self.disableLayoutAnalysis()
        if self.loadingConfig:
            return
        self.picListView.onRadioChanged()
        val = self.get("s_indentUnit")
        if btn.get_active():
            val = float(val) / 2.0
        else:
            val = float(val) * 2.0
        self.set("s_indentUnit", val)
        # for fx in ("fn", "xr"): 
            # if not btn.get_active() and self.get("r_{}pos".format(fx)) == "column":
               # self.set("r_{}pos".format(fx), "normal")
        # for w in ("l_colXRside", "fcb_colXRside"):
            # self.builder.get_object(w).set_visible(not btn.get_active())

    def setOneTwoColumnLabel(self):
        if self.get("c_doublecolumn"):
            self.builder.get_object("c_differentColLayout").set_label(_("Use One Column\nLayout for These Books:"))
        else:
            self.builder.get_object("c_differentColLayout").set_label(_("Use Two Column\nLayout for These Books:"))

    def onSimpleFocusClicked(self, btn):
        self.sensiVisible(Gtk.Buildable.get_name(btn), focus=True)

    def onCallersClicked(self, btn):
        w1 = Gtk.Buildable.get_name(btn)
        status = self.sensiVisible(w1, focus=True)
        for s in ['omitcaller', 'pageresetcallers']:
            w2 = w1[:4]+s
            self.builder.get_object(w2).set_active(status)
        self.changed()

    def onLockUnlockSavedConfig(self, btn):
        if self.cfgid == "Default":
            self.builder.get_object("btn_lockunlock").set_sensitive(False)
            return
        lockBtn = self.builder.get_object("btn_lockunlock")
        dialog = self.builder.get_object("dlg_password")
        response = dialog.run()
        pw = self.get("t_password")
        # Tidy up on every exit path (Cancel, window X, Esc) - only OK may lock or unlock
        self.builder.get_object("t_password").set_text("")
        dialog.hide()
        if response != Gtk.ResponseType.OK:
            return
        invPW = b64decode(self.get("t_invisiblePassword") or "")
        if not len(invPW) and not pw:
            self.doStatus(_("Please enter a password to lock this layout."), warning=True)
            return
        m = hashlib.md5()
        m.update(pw.encode("utf-8"))
        pw = m.digest()
        logger.debug(f"{pw=} {invPW=}")
        if not len(invPW): # No existing PW, so set a new one
            self.builder.get_object("t_invisiblePassword").set_text(b64encode(pw).decode("UTF-8"))
            self.onSaveConfig(None, force=True)     # Always save the config when locking
            self.doStatus(_("The layout is now locked."))
        else: # try to unlock the settings by removing the settings
            if pw == invPW:
                self.builder.get_object("t_invisiblePassword").set_text("")
                self.doStatus(_("Password correct - the layout is now unlocked."))
            else: # Mismatching password - Don't do anything
                self.doStatus(_("Incorrect password - the layout is still locked."), warning=True)

    def onPasswordChanged(self, t_invisiblePassword):
        lockBtn = self.builder.get_object("btn_lockunlock")
    
        if self.get("t_invisiblePassword") == "":
            status = True
            img = Gtk.Image.new_from_icon_name("changes-allow-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
            lockBtn.set_image(img)
        else:
            status = False
            img = Gtk.Image.new_from_icon_name("changes-prevent-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
            lockBtn.set_image(img)
        for c in ["btn_saveConfig", "btn_deleteConfig", "t_configNotes",
                  "btn_Generate", "btn_plAdd", "btn_plDel"]:
            self.builder.get_object(c).set_sensitive(status)

    def get_adjlist(self, bk, save=True, gtk=None):
        return super().get_adjlist(bk, save=save, gtk=Gtk)

    def onExamineBookChanged(self, cb_examineBook):
        if self.noUpdate == True:
            return
        pg = self.builder.get_object("nbk_Viewer").get_current_page()
        self.onViewerChangePage(None, None, pg, forced=True)
        adjl = self.get_adjlist(self.get("ecb_examineBook"), gtk=Gtk)
        if adjl is not None:
            self.adjView.set_model(adjl, save=True)

    def onBookSelectorChange(self, btn):
        if self.project is None:        # no project selected
            return
        if self.get("ecb_booklist") == "" and self.project.prjid is not None:
            self.updateDialogTitle()
        else:
            self.updateDialogTitle()
            bks = self.getBooks()
            if len(bks) > 1:
                self.builder.get_object("ecb_examineBook").set_active_id(bks[0])
        self.updatePicList()

    def updatePicList(self, bks=None, priority="Both", output=False):
        super().updatePicList(bks=bks, priority=priority, output=output)
        if self.picinfos is None:
            return
        filtered = self.get("c_filterPicList")
        if bks is None and filtered:
            bks = self.getBooks()
        if bks is None:
            bks = []
        elif not len(bks):
            bks = ["MOD"]
        else:
            bks = list(bks)
        if self.get('c_frontmatter'):
            bks.append("FRT")
        if self.get('c_useSectIntros'):
            bks.append("INT")
        self.picinfos.updateView(self.picListView, bks, filtered=filtered)

    def updatePicChecks(self, src):
        self.picChecksView.loadpic(src)

    def savePicChecks(self):
        self.picChecksView.savepic()

    def picChecksFilter(self, src, filt):
        return self.picChecksView.filter(src, filt)

    def onPicCheckFilterChanged(self, *a):
        w = self.builder.get_object('fcb_chklstFilter')
        f = w.get_active()
        self.picListView.setCheckFilter(self.get('c_picCheckInvFilter'), f)

    def onUpdatePicCaptionsClicked(self, btn):
        """ Refresh List: take the captions and verse refs from the text for the pictures in the
            list. Their size, position and other settings stay, and no picture is added or removed. """
        if self.picinfos is None:
            return
        self.picListView.updateinfo(self.picinfos)      # keep what has been changed in the list
        sides = [("L" if len(self.diglotViews) else "", self)] + [(k, v) for k, v in self.diglotViews.items() if v is not None]
        updated = missing = 0
        for suffix, view in sides:
            textpics = Piclist(view)
            textpics.threadUsfms(view, nosave=True)
            u, m = self.picinfos.updateCaptions(textpics, suffix,
                                                mergeCaptions=self.mergeCaptions if len(self.diglotViews) else None)
            updated += u
            missing += m
        self.updatePicList()
        msg = _("Done! The captions of {} pictures have been updated.").format(updated)
        if missing:
            msg += " " + _("{} pictures in the text are not in the list: use Generate to add them.").format(missing)
        self.doStatus(msg)
        self.changed()

    def onGeneratePicListClicked(self, btn):
        bks2gen = self.getBooks(errors=True)
        if not len(bks2gen):
            return
        ab = self.getAllBooks()
        bks = bks2gen
        dialog = self.builder.get_object("dlg_generatePL")
        self.set("l_generate_booklist", " ".join(bks))
        # If there is no PicList file for this config, then don't even ask - just generate it
        plpath = os.path.join(self.project.srcPath(self.cfgid),"{}-{}{}.piclist".format(
                        self.project.prjid, self.cfgid, "-diglot" if len(self.diglotViews) else ""))
        if not os.path.exists(plpath):
            response = Gtk.ResponseType.OK
            self.set("r_generate", "all")
        else:
            response = dialog.run()
        try:
            if response == Gtk.ResponseType.OK:
                self.savePics()
                # Unless protected, the books' entries are replaced (read_books clears them first)
                procbks = ab.keys() if self.get("r_generate") == "all" else bks
                self.generatePicList(procbks=procbks)
                self.savePics()
                if self.get('r_generate') == 'all':
                    self.set("c_filterPicList", False)
                self.changed()
        finally:
            dialog.hide()       # even if what OK does failed

    def onFilterPicListClicked(self, btn):
        self.updatePicList()

    def onGenerateClicked(self, btn):
        # priority=self.get("fcb_diglotPicListSources")
        pg = self.get("nbk_Viewer")
        pgid = self.notebooks['Viewer'][pg]
        bks2gen = self.getBooks(errors=True)
        if not len(bks2gen):
            return
        bk = self.get("ecb_examineBook")
        if pgid == "tb_FrontMatter":
            ptFRT = self.getBookSrcPath("FRT", self.project.prjid)
            self.builder.get_object("r_generateFRT_paratext").set_sensitive(ptFRT is not None)
            self.builder.get_object("r_generateFRT_diglot").set_sensitive(bool(self.get("c_diglot")))
            dialog = self.builder.get_object("dlg_generateFRT")
            response = dialog.run()
            if response == Gtk.ResponseType.OK:
                self.generateFrontMatter(self.get("r_generateFRT"), self.get("c_includeCoverSections"))
                self.rescanFRTvarsClicked(None, autosave=False)
                self.changed()
            dialog.hide()

        if pgid == "tb_AdjList":
            if bk not in bks2gen:
                self.doError(_("The Book in focus is not within scope"), 
                    secondary=_("To generate an AdjList, the book must be\n"+
                                "in the list of books to be printed."))
                return
            self.generateAdjList()
            self.changed()

        elif pgid == "tb_FinalSFM" and bk is not None:
            if bk not in bks2gen:
                self.doError(_("The Book in focus is not within scope"),
                    secondary=_("To generate the final SFM, the book must be\n"+
                                "in the list of books to be printed."))
                return
            self.wipe_usfms([bk])
            tmodel = TexModel(self, self._getPtSettings(self.project.prjid), self.project.prjid)
            out = tmodel.convertBook(bk, None, self.project.printPath(self.cfgid), self.project.path)
            self.editFile(out, loc="wrk", pgid=pgid)
            self.changed()
        self.onViewerChangePage(None, None, pg, forced=True)

    def generateAdjList(self, books=None, dynamic=True):
        existingFilelist = []
        booklist = self.getBooks() if books is None else books
        diglot = self.get("c_diglot")
        prjid = self.project.prjid
        prjdir = self.project.path
        usfms = self.get_usfms()
        if diglot:
            for v in self.diglotViews.values():
                dusfms = v.get_usfms()
        skipbooks = []
        for bk in booklist:
            fname = self.getAdjListFilename(bk, ext=".adj")
            outfname = os.path.join(self.project.srcPath(self.cfgid), "AdjLists", fname)
            if os.path.exists(outfname):
                if os.path.getsize(outfname) > 0:
                    existingFilelist.append(re.split(r"\\|/",outfname)[-1])
        forceAdjs = False
        if len(existingFilelist):
            if len(existingFilelist) > 13:
                existingFilelist = existingFilelist[:6] + ["..."] + existingFilelist[-6:]
            q1 = _("One or more Adjust List(s) already exist!")
            q2a = _("Do you want to OVERWRITE the existing list(s)?")
            q2b = _("Yes - Wipe out existing list(s) and start again")
            q2c = _("No - Keep existing list(s) and merge new [safe option]")
            q2d = _("Cancel - leave Adjust List(s) as they are [do nothing]")
            q2 = "\n".join(existingFilelist) + f"\n\n{q2a}\n   {q2b}\n   {q2c}\n   {q2d}"
            par = self.builder.get_object('ptxprint')
            dialog = Gtk.MessageDialog(parent=par, flags=Gtk.DialogFlags.MODAL, type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.NONE, message_format=q1)
            dialog.add_buttons("Yes", Gtk.ResponseType.YES, "No", Gtk.ResponseType.NO, "Cancel", Gtk.ResponseType.CANCEL)
            dialog.format_secondary_text(q2)
            response = dialog.run()
            dialog.destroy()            
            if response == Gtk.ResponseType.YES:
                forceAdjs = True
            elif response == Gtk.ResponseType.NO:
                forceAdjs = False
            else:       # Cancel, or Esc / closing the question
                return
        if not len(booklist):
            return
        parlocs = os.path.join(self.project.printPath(self.cfgid), self.baseTeXPDFnames()[0] + ".parlocs")
        adjs = {}
        for i, loose in enumerate(("-1", "0", "+1")):
            runjob = self.callback(self, maxruns=1, forcedlooseness=loose, noview=True)
            while runjob.thread.is_alive():
                Gtk.main_iteration_do(False)
            runres = runjob.res
            if runres:
                continue
            with universalopen(parlocs) as inf:
                for l in inf.readlines():
                    if not l.startswith(r"\@parlen"):
                        continue
                    m = re.findall(r"\{(.*?)\}", l)
                    if not m:
                        continue
                    k = (m[0], int(m[1]))
                    adjs.setdefault(k, [0]*3+[""])[i] = int(m[2])
                    adjs[k][3] = m[3]
        adjpath = os.path.join(self.project.srcPath(self.cfgid), "AdjLists")
        os.makedirs(adjpath, exist_ok=True)
        for bk in booklist:
            adj = self.get_adjlist(bk, save=False, gtk=Gtk)
            if forceAdjs:
                adj.clear()
            for k, v in sorted(adjs.items(), key=lambda x:refSort(x[0][0])):
                r = refKey(k[0])
                logger.debug(f"{k=} {r=}, {v=}")
                s = getsign(*v) + "0"
                if k[0][:3] != bk:
                    continue
                elif r[0] >= 100 or (r[1] == 0 and r[2] == 0): # May need to take these lines out!
                    adj.setval(bk + r[3], ("{}.".format(r[4]) if len(r[4]) else "") + r[5], int(k[1]), s, v[3], force=forceAdjs)
                    continue                   # May need to take these lines out!
                adj.setval(bk + r[3], "{}.{}{}".format(r[1], r[2], r[4]) + r[5], int(k[1]), s, v[3], force=forceAdjs)
            if not adj.adjfile:
                adj.adjfile = os.path.join(self.project.srcPath(self.cfgid), "AdjLists", self.getAdjListFilename(bk))
            adj.sort()
            adj.changed = True

    def ensurePrinterTab(self):
        if getattr(self, 'printerTab', None) is None:
            from ptxprint.printers.tab import PrinterTab
            self.printerTab = PrinterTab(self)
        return self.printerTab

    def onComparePrinterPrices(self, btn):
        self.ensurePrinterTab()
        comparePrinterPrices(self)

    def onChangedMainTab(self, nbk_Main, scrollObject, pgnum=-1):
        pgid = Gtk.Buildable.get_name(nbk_Main.get_nth_page(pgnum))
        if pgid == "tb_Viewer": # Viewer tab
            self.onRefreshViewerTextClicked(None)
        elif pgid == "tb_TabsBorders":
            self.onThumbColorChange()
        elif pgid == "tb_Pictures":
            self.onPLpageChanged(None, None, pgnum=-1)
            # Re-trigger row_select so the preview renders correctly now that
            # the tab is visible (first visit the widget had no allocated size)
            sel = self.picListView.selection
            if sel.count_selected_rows() > 0:
                self.picListView.row_select(sel)
        elif pgid == "tb_Printers":
            self.ensurePrinterTab().refresh()

    def onRefreshViewerTextClicked(self, btn, pgnum=None):
        pg = self.get("nbk_Viewer") if pgnum is None else pgnum
        self.onViewerChangePage(None, None, pg, forced=True)
        
    def clearEditableBuffers(self):
        self.fileViews[0][0].set_text("")

    def onViewerChangePage(self, nbk_Viewer, scrollObject, pgnum, forced=False):
        if nbk_Viewer is None:
            nbk_Viewer = self.builder.get_object("nbk_Viewer")
        page = nbk_Viewer.get_nth_page(pgnum)
        if page == None:
            return
        for w in ["gr_editableButtons", "l_examineBook", "ecb_examineBook", "c_autoSave",
                  "btn_refreshViewerText", "btn_viewEdit"]:
            self.builder.get_object(w).set_sensitive(True)
        self.builder.get_object("btn_viewEdit").set_label("View/Edit...")
        ibtn = self.builder.get_object("btn_infoViewEdit")
        ibtn.set_sensitive(False)
        ibtn.set_tooltip_text("")
        genBtn = self.builder.get_object("btn_Generate")
        genBtn.set_sensitive(False)
        self.builder.get_object("btn_editZvars").set_visible(False)
        # self.builder.get_object("btn_removeZeros").set_visible(False)
        prjid = self.get("fcb_project")
        if prjid is None:
            return          # at least we don't crash if there is no project
        self.noUpdate = True
        prjdir = self.project.path
        bks = self.getBooks()
        bk = self.get("ecb_examineBook")
        if (bk is None or bk == "") and len(bks):
            bk = bks[0]
            self.builder.get_object("ecb_examineBook").set_active_id(bk)
        pgid = Gtk.Buildable.get_name(page)
        for o in ("l_examineBook", "ecb_examineBook"):
            if self.get("r_book") == "module":
                self.builder.get_object(o).set_sensitive(False)
            else:
                self.builder.get_object(o).set_sensitive(pgid in _allpgids[1:3])

        fndict = {"tb_FrontMatter" : ("", "", False), "tb_AdjList" : ("AdjLists", ".adj", False),
                  "tb_FinalSFM" : ("", "", False), "tb_TeXfile" : ("", ".tex", False),
                  "tb_XeTeXlog" : ("", ".log", True), "tb_Settings1": ("", "", False),
                  "tb_Settings2": ("", "", False), "tb_Settings3": ("", "", False)}

        if pgid == "tb_FrontMatter":
            ibtn.set_sensitive(True)
            ibtn.set_tooltip_text(self.frtMatterTooltip)
            fpath = self.configFRT()
            if fpath is None:
                self.noUpdate = False   # or the book change and font/baseline lock handlers stay off
                return
            buf = self.fileViews[pgnum][0]
            if forced or buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True) == "":
                if not os.path.exists(fpath):
                    logger.debug(f"Front matter from {fpath} does not exist")
                    self.uneditedText[pgnum] = _("\\rem Click the Generate button (above) to start the process of creating Front Matter...")
                    buf.set_text(self.uneditedText[pgnum])
                else:
                    with open(fpath, "r", encoding="utf-8") as inf:
                        txt = inf.read()
                        buf.set_text(txt)
            self.enableCodelets(pgnum, fpath)
            self.noUpdate = False
            self.builder.get_object("l_{1}".format(*pgid.split("_"))).set_tooltip_text(fpath)
            fpath = None
            if self.get("t_invisiblePassword") == "":
                genBtn.set_sensitive(True)
                self.builder.get_object("btn_editZvars").set_visible(True)
            else:
                logger.debug(f"Front matter from {fpath} exists")
                self.builder.get_object("c_autoSave").set_sensitive(False)
                self.set("c_autoSave", False)
            return
        elif pgid == "tb_FinalSFM":
            fname = self.getBookFilename(bk, prjid) if bk else None
            if fname is None:           # no books, or not in the project
                self.noUpdate = False
                return
            fpath = os.path.join(self.project.printPath(self.cfgid), fname)
            genBtn.set_sensitive(True)
            doti = fpath.rfind(".")
            if doti > 0:
                if self.get("c_diglot"):
                    fpath = fpath[:doti] + "-" + (self.cfgid or "Default") + "-diglot" + fpath[doti:] + fndict[pgid][1]
                else:
                    if self.get("r_book") == "module":
                        modname = os.path.basename(self.moduleFile)
                        doti = modname.rfind(".")
                        fpath = os.path.join(self.project.printPath(self.cfgid), modname[:doti] + "-flat" + modname[doti:])
                    else:
                        fpath = fpath[:doti] + "-" + (self.cfgid or "Default") + fpath[doti:] + fndict[pgid][1]
            self.builder.get_object("c_autoSave").set_sensitive(False)
            self.builder.get_object("btn_refreshViewerText").set_sensitive(False)
            self.builder.get_object("btn_viewEdit").set_label(_("View Only..."))

        elif pgid == "tb_AdjList":
            genBtn.set_sensitive(True)
            fpath = None
            for w in ["l_codeSnippets", "box_codelets", "lb_snippets"]:
                self.builder.get_object(w).set_visible(False)

        elif pgid in ("tb_TeXfile", "tb_XeTeXlog"): # (TeX,Log)
            fpath = os.path.join(self.project.printPath(self.cfgid), self.baseTeXPDFnames()[0])+fndict[pgid][1]
            self.builder.get_object("c_autoSave").set_sensitive(False)
            self.builder.get_object("btn_refreshViewerText").set_sensitive(False)
            self.builder.get_object("btn_viewEdit").set_label(_("View Only..."))

        elif pgid in ("tb_Settings1", "tb_Settings2", "tb_Settings3"): # mulit-purpose View/Edit tabs
            lname = "l_{1}".format(*pgid.split('_'))
            fpath = self.builder.get_object(lname).get_tooltip_text()
            if fpath == None:
                self.uneditedText[pgnum] = _("Use the 'Advanced' tab to select which settings you want to view or edit.")
                self.fileViews[pgnum][0].set_text(self.uneditedText[pgnum])
                self.builder.get_object(lname).set_text("Settings")
                self.noUpdate = False
                return
            else:
                self.enableCodelets(pgnum, fpath)
        else:
            self.noUpdate = False
            return

        if fpath is None:
            self.noUpdate = False
            return
        set_tooltip = self.builder.get_object("l_{1}".format(*pgid.split("_"))).set_tooltip_text
        buf = self.fileViews[pgnum][0]
        logger.debug(f"Viewing({pgid[7:]} {bk} -> {fpath}")

        if os.path.exists(fpath):
            set_tooltip(fpath)
            with open(fpath, "r", encoding="utf-8", errors="ignore") as inf:
                if fndict[pgid][2]:
                    txt = inf.read(60000)
                    if len(txt) == 60000:
                        txt = txt[:60000]+_("\n\n------------------------------------- \
                                               \n[File has been truncated for display] \
                                               \nClick on View/Edit... button to see more.")
                else:
                    txt = inf.read()
            self.fileViews[pgnum][0].set_text(txt)
            self.uneditedText[pgnum] = txt
            self.onViewerFocus(self.fileViews[pgnum][1], None)
        else:
            set_tooltip(None)
            txt = _("This file doesn't exist yet.\n\nTry clicking... \
                     \n   * the 'Generate' button \
                     \n   * the 'Print' button to create the PDF first")
            self.fileViews[pgnum][0].set_text(txt)
            self.uneditedText[pgnum] = txt
        self.enableCodelets(pgnum, fpath)
        self.noUpdate = False
        self.onViewEdited()

    def enableCodelets(self, pgnum, fpath):
        if self.loadingConfig:
            return
        pgcats = ['Front', None, None, None, None, 'File', 'File', 'File']
        cat = pgcats[pgnum]
        if self.currCodeletVbox is not None:
            self.currCodeletVbox.hide()
            self.currCodeletVbox.set_no_show_all(True)
            self.currCodeletVbox.set_visible(False)
            self.currCodeletVbox = None
        if cat is None:
            return
        else:
            for w in ["l_codeSnippets", "box_codelets", "lb_snippets"]:
                self.builder.get_object(w).set_visible(True)
        if cat == 'File':
            cat = os.path.splitext(fpath)[1].lower()  # could be .txt, .tex, or .sty
        if not len(self.codeletVboxes):
            self.loadCodelets()
        self.currCodeletVbox = self.codeletVboxes.get(cat, None)
        if self.currCodeletVbox is not None:
            self.currCodeletVbox.set_no_show_all(False)
            self.currCodeletVbox.set_visible(True)
            self.currCodeletVbox.show_all()
        
    def loadCodelets(self):
        # Read codelets from JSON file
        with universalopen(os.path.join(pycodedir(), 'codelets.json')) as file:
            codelets = json.load(file)

        daddybox = self.builder.get_object("box_codelets")
        for cat, info in codelets.items():
            vb = Gtk.VBox(daddybox)
            self.codeletVboxes[cat] = vb
            self.builder.expose_object(f"vb_{cat}", vb)
            daddybox.pack_start(vb, True, False, 6)
            
            # Add categories and buttons
            for category, codeitems in info.items():
                # if category == "Arabic" and self.get('fcb_script') != 'Arab': # FixMe!MP (this needs to updated when we
                    # print(f"Skipping Arabic")                                 # change projects/configs but it doesn't
                    # continue                                                  # because the menu is already populated.
                    #                              Need to run loadCodelets whenever project, or config, or script are changed.
                bname = f"btn_{cat}_{category}"
                button = Gtk.Button.new_with_label(category)
                self.widgetnames[bname] = f"Insert Codelet {cat} {category}"
                self.builder.expose_object(bname, button)
                self.allControls.append(bname)
                button.set_focus_on_click(False)
                button.set_halign(Gtk.Align.START)
                button.set_size_request(100, -1)
                vb.pack_start(button, True, False, 6)

                submenu = Gtk.Menu()
                for i, codelet in enumerate(codeitems):
                    mname = f"codelets_{cat}_{category}_{i}"
                    menu_item = Gtk.MenuItem(label=codelet["Label"])
                    menu_item.set_tooltip_text(codelet["Description"])
                    menu_item.connect("activate", self.insert_codelet, codelet)
                    submenu.append(menu_item)
                    self.finddata[codelet["Label"].lower()] = (bname, 1)
            
                button.connect("clicked", self.showCodeletMenu, submenu)

            vb.set_no_show_all(True)

    def showMakeTatweelRuleDialog(self):
        # Instantiate TatweelDialog and display it
        if not hasattr(self, 'tatweel_dialog'):     # made once: each one connects handlers and a timer
            font = str(self.get('bl_fontR', None)).split("|")[0]
            self.tatweel_dialog = TatweelDialog(self.builder, font)
        else:
            self.tatweel_dialog.show()

    def showCodeletMenu(self, button, menu):
        menu.show_all()
        menu.popup(None, None, None, None, 0, Gdk.CURRENT_TIME)

    def insert_codelet(self, menu_item, codelet):
        code_codelet = codelet.get("CodeSnippet", codelet["Label"])
        nbk_Viewer = self.builder.get_object("nbk_Viewer")
        pgnum = nbk_Viewer.get_current_page()
        buf = self.fileViews[pgnum][0]

        # Get the iterator at the current cursor position
        cursor_iter = buf.get_iter_at_mark(buf.get_insert())
        ty = codelet['Type']

        if not self.get("t_invisiblePassword") == "":
            # Don't let any changes be made to a locked config!
            # Ideally we should disable all the codelet buttons if it is locked.
            return
        
        if ty.startswith('global') or ty.startswith('line'):
            find = code_codelet.split(' > ')[0]
            repl = code_codelet.split(' > ')[1]
            if ty.startswith('global'):
                oldtext = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
                self.fileViews[pgnum][0].set_text(re.sub(find, repl, oldtext))
            elif ty.startswith('line'):
                start_iter = buf.get_iter_at_line(cursor_iter.get_line())
                end_iter = buf.get_iter_at_line(cursor_iter.get_line() + 1)
                newtext = buf.get_text(start_iter, end_iter, include_hidden_chars=False)
                oldtext = ''
                while oldtext != newtext:
                    oldtext = newtext
                    newtext = re.sub(find, repl, oldtext)
                    if ty == 'line':
                        break
                buf.begin_user_action()
                buf.delete(start_iter, end_iter)
                buf.insert(start_iter, newtext)
                buf.end_user_action()
            self.changed()
            return

        if ty.startswith('comment'):
            txt = f"{ty[7:]} {codelet['Label']}\n{code_codelet}\n"
            buf.insert(cursor_iter, txt)
        elif ty.startswith('method'):
            m = getattr(self, code_codelet, None)
            if m is not None:
                m()
        else:
            txt = f"{code_codelet}\n"
            buf.insert(cursor_iter, txt)
            self.changed()

    def on_insert_tatweel_rule(self, button):
        w = self.builder.get_object("t_tatweelPreview")
        rule_text = w.get_text()
        nbk_Viewer = self.builder.get_object("nbk_Viewer")
        pgnum = nbk_Viewer.get_current_page()
        buf = self.fileViews[pgnum][0]
        cursor_iter = buf.get_iter_at_mark(buf.get_insert())
        buf.insert(cursor_iter, rule_text+'\n')
        self.changed()        
        
    def savePics(self, fromdata=False, force=False):
        if not force and self.configLocked():
            return
        if not fromdata and self.picinfos is not None and self.picinfos.loaded:
            self.picListView.updateinfo(self.picinfos)
        super().savePics(fromdata=fromdata, force=force)

    def loadPics(self, mustLoad=True, fromdata=True, force=False):
        super().loadPics(mustLoad=mustLoad, fromdata=fromdata, force=force)
        self.updatePicList()

    def onSaveEdits(self, btn, pgid=None):
        if pgid is not None:
            try:
                pg = self.notebooks["Viewer"].index(pgid)
            except ValueError:
                logger.warning(f"No viewer page {pgid}")
                pg = 0
        else:
            pg = self.builder.get_object("nbk_Viewer").get_current_page()
            pgid = self.notebooks["Viewer"][pg]
        buf = self.fileViews[pg][0]
        if pgid == "tb_AdjList":
            if getattr(self.adjView, 'adjlist', None) is not None:
                self.adjView.adjlist.save()
            fpath = None
        elif pgid == "tb_FrontMatter":
            fpath = self.configFRT()
        else:
            fpath = self.builder.get_object("l_{1}".format(*pgid.split("_"))).get_tooltip_text()
        if fpath is None: return
        titer = buf.get_iter_at_mark(buf.get_insert())
        self.cursors[pg] = (titer.get_line(), titer.get_line_offset())
        text2save = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        if text2save is None or (text2save == "" and not self.uneditedText[pg]):
            return      # nothing there and nothing was: but a buffer the user emptied is saved empty
        if os.path.dirname(fpath):
            os.makedirs(os.path.dirname(fpath), exist_ok=True)    # config may not be saved yet
        openfile = open(fpath,"w", encoding="utf-8")
        openfile.write(text2save)
        openfile.close()
        self.uneditedText[pg] = text2save
        self.onViewEdited()

    def onOpenInSystemEditor(self, btn):
        pg = self.builder.get_object("nbk_Viewer").get_current_page()
        pgid = self.notebooks["Viewer"][pg]
        fpath = self.builder.get_object("l_{1}".format(*pgid.split("_"))).get_tooltip_text() or ""
        startfile(fpath)

    def onScriptChanged(self, btn):
        # If there is a matching digit style for the script that has just been set, 
        # then also turn that on (but it can be overridden by the user if needed).
        # if self.loadingConfig:
            # return
        self.fcb_fontdigits.set_active_id(self.get('fcb_script'))
        script = self.get("fcb_script")
        if script is not None:
            gclass = getattr(scriptsnippets, script.lower(), None)
        else:
            gclass = None
        if gclass is None or gclass.dialogstruct is None:
            state = False
        else:
            state = True
        for w in ["l_complexScript", "btn_scrsettings"]:
            wid = self.builder.get_object(w)
            if wid is not None:
                wid.set_sensitive(state)

        if not self.loadingConfig:
            if script not in _cjkLangs.keys():
                self.set("t_linebreaklocale", "")
                self.set("c_linebreakon", False)
            else:
                self.set("t_linebreaklocale", _cjkLangs[script])
                self.set("c_linebreakon", True)

    def onFontChanged(self, fbtn):
        # traceback.print_stack(limit=3)
        super(GtkViewModel, self).onFontChanged(fbtn)
        self.setEntryBoxFont()
        self.changed()

    def onChangeViewEditFontSize(self, btn, foo):
        self.setEntryBoxFont()

    def setEntryBoxFont(self):
        # Set the font of any GtkEntry boxes to the primary body text font for this project
        fsize = self.get("s_viewEditFontSize")
        if fsize is None:
            fsize = "12"
        fontr = self.get("bl_fontR", skipmissing=True)
        if fontr is None:
            return
        fallbacks = ['Source Code Pro']
        if len(self.diglotViews):
            for v in self.diglotViews.values():
                if v is None:
                    continue
                digfontr = v.get("bl_fontR")
                fallbacks.append(digfontr.name)
        pangostr = fontr.asPango(fallbacks, fsize)
        p = Pango.FontDescription(pangostr)
        logger.debug(f"{pangostr=}, {p}")
        for w in ("t_clHeading", "t_tocTitle", "t_configNotes", \
                  "tb_FinalSFM", "tb_AdjList", "tb_FrontMatter", \
                  "tb_Settings1", "tb_Settings2", "tb_Settings3", \
                  "ecb_ftrcenter", "ecb_hdrleft", "ecb_hdrcenter", "ecb_hdrright", "t_fncallers", "t_xrcallers", \
                  "l_projectFullName", "t_plCaption", "t_plRef", "t_plAltText", "t_plCopyright", "textv_colophon"):
            self.builder.get_object(w).modify_font(p)
        sview = self.builder.get_object("tb_FinalSFM").get_child()
        if isinstance(sview, Gtk.Viewport):
            sview = sview.get_child()
        sview.override_font(p)
        self.picListView.modify_font(p)

        for wname in ("cr_zvar_value", "cr_strvar_value"):
            self.builder.get_object(wname).set_property("font-desc", p)

    def onRadioChanged(self, btn):
        n = Gtk.Buildable.get_name(btn)
        bits = n.split("_")[1:]
        if btn.get_active():
            self.set("r_"+bits[0], bits[1])
        self.sensiVisible("r_"+bits[0])
        if n.startswith("r_book_") and self.get("r_book") != "module":
            self.onBookSelectorChange(btn)
            self.updateExamineBook()
            self.updateDialogTitle()
        if n not in _ui_unchanged:
            self.changed()

    def onPicRadioChanged(self, btn):
        self.onRadioChanged(btn)
        self.picListView.onRadioChanged()
        self.changed()
    
    def onReverseRadioChanged(self, btn):
        self.onPicRadioChanged(btn)
        self.picChecksView.onReverseRadioChanged()
        self.changed()
    
    def onSectionHeadsClicked(self, btn):
        self.onSimpleClicked(btn)
        status = self.sensiVisible("c_sectionHeads")
        self.builder.get_object("c_parallelRefs").set_active(status)
        if not status:
            self.set("c_headingInMargin", False)
        self.updateHeadingInMargin()

    def onUseIllustrationsClicked(self, btn):
        changed = not self.loadingConfig
        pics = self.get("c_includeillustrations")
        self.colorTabs()
        if pics:
            self.loadPics(force=False)
        else:
            self.picinfos.clear(self)
            self.picListView.clear()
        self.onPicRescan(None)
        self.picPreviewShowHide(pics)
        self.changed(changed)
        
    def reloadDiglotPics(self, digView, old, new):
        super().reloadDiglotPics(digView, old, new)
        pics = self.get("c_includeillustrations")
        if pics and self.picListView:
            self.picListView.load(self.picinfos)
        
    def picPreviewShowHide(self, show=True):
        for w in ["bx_showImage", "tb_picPreview"]:
            self.builder.get_object(w).set_visible(show)
            
    def onUseCustomFolderclicked(self, btn):
        status = self.sensiVisible("c_useCustomFolder")
        if not status:
            self.builder.get_object("c_exclusiveFiguresFolder").set_active(status)
        else:
            if not self.get("lb_selectFigureFolder"):
                self.onSelectFigureFolderClicked(None)
        self.onPicRescan(btn)
        
    def onPrefImageTypeFocusOut(self, btn, foo):
        self.onPicRescan(btn)
        
    def onPicRescan(self, btn, changed=True):
        self.picListView.clearSrcPaths()
        self.picListView.onRadioChanged()
        self.changed(changed)
        
    def onPageNumTitlePageChanged(self, btn):
        if self.get("c_pageNumTitlePage"):
            self.builder.get_object("c_printConfigName").set_active(False)

    def onPrintConfigNameChanged(self, btn):
        if self.get("c_printConfigName"):
            self.builder.get_object("c_pageNumTitlePage").set_active(False)

    def onResetFNcallersClicked(self, btn_resetFNcallers):
        w = self.builder.get_object("t_fncallers")
        ptset = re.sub(" ", ",", self.ptsettings.get('footnotes', ""))
        if ptset == "" or w.get_text() == ptset:
            w.set_text("a,b,c,d,e,f,✶,☆,✦,✪,†,‡,§")
        else:
            w.set_text(ptset)
        self.changed()

    def onResetXRcallersClicked(self, btn_resetXRcallers):
        w = self.builder.get_object("t_xrcallers")
        ptset = re.sub(" ", ",", self.ptsettings.get('crossrefs', ""))
        if ptset == "" or w.get_text() == ptset:
            w.set_text("†,‡,§,∥,#")
        else:
            w.set_text(ptset)
        self.changed()

    def onResetTabGroupsClicked(self, btn_resetTabGroups):
        grps = "RUT 1SA; EZR NEH EST; ECC SNG; HOS JOL AMO OBA JON MIC; NAM HAB ZEP HAG ZEC MAL; " + \
               "GAL EPH PHP COL; 1TH 2TH 1TI 2TI TIT PHM; JAS 1PE 2PE 1JN 2JN 3JN JUD"
        self.set("t_thumbgroups", grps)

    def onverseNumbersClicked(self, btn):
        self.onSimpleClicked(btn)
        x = "" if btn.get_active() else "non"
        try:
            self.styleEditor.setval("v", "TextProperties", "{}publishable verse".format(x))
        except KeyError:
            return

    def onDirectionChanged(self, btn, *a):
        rtl = self.get("fcb_textDirection") == "rtl"
        if self.loadingConfig:
            self.rtl = rtl
        if rtl == self.rtl:
            return
        else:
            self.rtl = rtl
            self.set("c_RTLbookBinding", rtl)

    def onEditStyleClicked(self, btn, *a):
        """ Also the activate-link handler of style links (a = (uri,)): returns True so that GTK
            doesn't then try to open the link's text as a URI """
        mkr = Gtk.Buildable.get_name(btn)[9:].strip("_")
        if mkr == "toc3" and self.get("r_thumbText") == "zthumbtab":  # "c_thumbIsZthumb"):
            self.set("c_styTextProperties", True, mod=False)  # MH: why is this being done?
            mkr = "zthumbtab"
        elif mkr == "x-credit|fig":
            dialog = self.builder.get_object("dlg_overlayCredit")
            dialog.hide()
        elif mkr.endswith("strong-s"):
            simple = mkr.split("+",1)[0]
            for a in ("+strong-s", ""):
                if simple+a in self.styleEditor.allStyles():
                    mkr = simple+a
                    break # skip the next else
            else:
                mkr = None
        if mkr is not None:
            self.styleEditor.selectMarker(mkr)
            mpgnum = self.notebooks['Main'].index("tb_StyleEditor")
            self.builder.get_object("nbk_Main").set_current_page(mpgnum)
            self.mainapp.win.present()
            self.wiggleCurrentTabLabel()
        return True

    # def hoverOverStyleLink(self, *argv):  # signal: query_tooltip
        # self.wiggleCurrentTabLabel()

    def onProcessScriptClicked(self, btn):
        self.colorTabs()
        if not self.sensiVisible("c_processScript"):
            self.builder.get_object("btn_editScript").set_sensitive(False)
        else:
            if self.customScript != None:
                self.builder.get_object("btn_editScript").set_sensitive(True)
        self.changed()

    def onIntroOutlineClicked(self, btn):
        if not self.sensiVisible("c_introOutline"):
            self.builder.get_object("c_prettyIntroOutline").set_active(False)
        self.changed()

    def setupTeXOptions(self):
        groupCats = {
            'LAY': 'Page Layout and Spacing',
            'CVS': 'Chapter and Verse',
            'BDY': 'Body Text',
            'FNT': 'Fonts and Underline',
            'NTS': 'Footnotes, Cross-references, Study Notes',
            'DIG': 'Diglot',
            'PIC': 'Pictures, Figures, Images, Sidebars', 
            'PDF': 'PDF Options, Covers, Show/Hide',
            'PRV': 'Preview Pane: Adjustment and Analysis Settings',
            'APF': 'Automatic Page Filler',
            'OTH': 'Other Miscellaneous Settings' }

        texopts = self.builder.get_object("gr_texoptions")
        expanders = {} # Dictionary to hold expanders for each group
        row_index = 0  # Track the overall row index for the main grid
        for k, opt, wname in TeXpert.opts():
            # Check if the group already has an expander, if not create one
            if opt.group not in expanders:
                expander_label = Gtk.Label()
                expander_label.set_markup(f"<span weight='bold' foreground='cornflowerblue'>{groupCats[opt.group]}</span>")
                expander_label.set_halign(Gtk.Align.START)
                expander_label.set_margin_top(9)  # Add some top margin for padding
                expander_label.set_margin_bottom(9)  # Add bottom margin for padding

                expander = Gtk.Expander()
                expander.set_label_widget(expander_label)  # Use the custom label widget for the expander
                expander.set_halign(Gtk.Align.FILL)
                expander.set_hexpand(True)
                expander.set_vexpand(False)
                texopts.insert_row(row_index)
                texopts.attach(expander, 0, row_index, 3, 1)
                row_index += 1
                expanders[opt.group] = expander
                self.builder.expose_object("ex_texpert"+opt.group, expander)

                # Create a new grid for each expander
                grid = Gtk.Grid()
                grid.set_column_spacing(6)
                grid.set_row_spacing(6)
                
                # Set the width of the first column to a fixed value (e.g., 200)
                grid.get_column_homogeneous()
                grid.get_style_context().add_class("grid")
                grid.set_column_homogeneous(True)  # Ensures uniform column width distribution               
                self.builder.expose_object("gr_texpert"+opt.group, grid)

                expander.add(grid)
            else:
                grid = expanders[opt.group].get_child()

            # Add the widgets to the grid within the appropriate expander
            row = len(grid.get_children()) // 2  # Calculate current row based on number of children
            label = Gtk.Label(label=opt.name + ":")
            label.set_halign(Gtk.Align.END)
            lname = "l_"+wname[wname.index("_")+1:]
            self.builder.expose_object(lname, label)

            findname = wname
            changeMethod = None
            if opt.group == "PRV":
                changeMethod = "viewerValChanged"
            if wname.startswith("c_"):
                obj = Gtk.CheckButton()
                self.btnControls.add(wname)
                v = opt.val
                tiptext = "{k}:\t[{val}]\n\n{descr}".format(k=k, **asdict(opt))
                findname = lname
                self.initValues[wname] = v
                changeMethod = changeMethod or getattr(opt, "method", None) or "buttonChanged"
                obj.connect("clicked", getattr(self, changeMethod))
            elif wname.startswith("s_"):
                x = opt.val
                adj = Gtk.Adjustment(value=x[0], lower=x[1], upper=x[2], step_increment=x[3], page_increment=x[4])
                obj = Gtk.SpinButton()
                obj.set_adjustment(adj)
                obj.set_digits(x[5])  # Set the number of decimal places
                changeMethod = changeMethod or getattr(opt, "method", None) or "labelledChanged"
                # put the label in an EventBox and then add button-release-event on the eventbox
                obj.connect("value-changed", getattr(self, changeMethod))
                eb = Gtk.EventBox()
                eb.add(label)
                eb.connect("button-release-event", getattr(self, "resetLabel"))
                label = eb
                v = f2s(x[0])
                self.initValues[wname] = v
                tiptext = "{k}:\t[{val}]\n\n{descr}".format(k=k, **asdict(opt))
            elif wname.startswith("fcb_"):
                obj = Gtk.ComboBoxText()
                for i, (a, b) in enumerate(opt.val.items()):
                    obj.append(a, b)
                    if i == 0:
                        v = a
                obj.set_entry_text_column(0)
                obj.set_id_column(1)
                obj.set_active_id(v)
                tiptext = "{k}:\t[{v}]\n\n{descr}".format(k=k, v=v, **asdict(opt))

            grid.attach(label, 0, row, 1, 1)
            label.show()
            label.set_tooltip_text(tiptext)
            self.finddata[tiptext.lower()] = (findname, 1)
            self.finddata[opt.name.lower()] = (findname, 4)
            self.widgetnames[findname] = opt.name
            obj.set_tooltip_text(tiptext)
            obj.set_halign(Gtk.Align.START)
            obj.connect("button-release-event", self.button_release_callback, label if wname.startswith("c_") else None)
            grid.attach(obj, 1, row, 1, 1)
            self.builder.expose_object(wname, obj)
            if wname in self.dict:
                v = self.dict[wname]
            self.set(wname, v, mod=False)
            if wname.startswith("c_"): # Making sure that even the unchecked labels get bold applied if not default
                lbl = obj.get_child()
                self.changeLabel(wname, lbl)
            self.allControls.append(wname)
            obj.show()
            expanders[opt.group].show_all()  # Ensure that the expander and its content are shown

    def setup_book_button_styles(self):
        """Generates and applies CSS for book button coloring. Call once at init."""
        css_style = ""
        for category_key, colors in _categoryColors.items():
            normal_bg = colors["normal"]
            checked_bg = colors["checked"]
            text_color = colors["text"]
            try:
                gdk_rgba_normal = Gdk.RGBA()
                gdk_rgba_normal.parse(normal_bg)
                gdk_rgba_normal_darker = Gdk.RGBA(
                    red=max(0, gdk_rgba_normal.red - 0.05),
                    green=max(0, gdk_rgba_normal.green - 0.05),
                    blue=max(0, gdk_rgba_normal.blue - 0.05),
                    alpha=gdk_rgba_normal.alpha
                )
                hover_bg = gdk_rgba_normal_darker.to_string()
            except:
                hover_bg = normal_bg
            css_class_name = f"category-{category_key.lower().replace('_', '-')}-button"
            css_style += f"""
            .book-toggle-button.{css_class_name} {{
                background-image: none;
                background-color: {normal_bg};
                color: {text_color};
                border: 1px solid #D0D0D0; /* Lighter border for subtler look */
                border-radius: 3px;
            }}
            .book-toggle-button.{css_class_name}:checked {{
                background-color: {checked_bg};
                color: {text_color};
                border: 1px solid #909090;
                font-weight: bold; /* This line is new! */
            }}
            .book-toggle-button.{css_class_name}:hover {{
                background-color: {hover_bg};
            }}
            """
        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(css_style.encode('utf-8'))
        screen = Gdk.Screen.get_default()
        if screen:
            Gtk.StyleContext.add_provider_for_screen(screen, css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def onChooseBooksClicked(self, btn):
        dialog = self.builder.get_object("dlg_multiBookSelector")
        mbs_grid = self.builder.get_object("mbs_grid")
        mbs_grid.forall(mbs_grid.remove)
        lsbooks = self.builder.get_object("ls_books")
        bl = self.getBooks(scope="multiple", local=True)
        self.alltoggles = []
        self._lastClickedToggle = None
        for i, b_row in enumerate(lsbooks):
            book_id = b_row[0]
            tbox = Gtk.ToggleButton(label=book_id)
            tbox.get_style_context().add_class("book-toggle-button")
            category = _bookToCategory.get(book_id, "Default")
            css_class_name = f"category-{category.lower().replace('_', '-')}-button"
            tbox.get_style_context().add_class(css_class_name)
            tbox.show()
            if book_id in bl:
                tbox.set_active(True)
            tbox.connect("button-press-event", self._onBookTogglePress, i)
            self.alltoggles.append(tbox)
            mbs_grid.attach(tbox, i // 13, i % 13, 1, 1)
        response = dialog.run()
        if response != Gtk.ResponseType.OK:     # cancel changes nothing
            dialog.hide()
            return
        try:
            booklist = sorted((b.get_label() for b in self.alltoggles if b.get_active()), \
                                    key=lambda x:_allbkmap.get(x, len(_allbkmap)))
            self.set("ecb_booklist", " ".join(b for b in booklist), mod=False)
            if not self.loadingConfig and self.get("r_book") in ("single", "multiple"):
                self.set("r_book", "multiple" if len(booklist) else "single", mod=False)
            self.doBookListChange()
            self.updateDialogTitle()
            self.disableLayoutAnalysis()
            self.updateExamineBook()
            self.updatePicList()
        finally:
            dialog.hide()       # even if what OK does failed
        
    def onChooseTargetProjectsClicked(self, btn):
        if (self.cfgid or "Default") == "Default":      # the button is disabled for Default; don't allow it by any other route
            return
        dialog = self.builder.get_object("dlg_multiProjSelector")
        mps_grid = self.builder.get_object("mps_grid")
        mps_grid.forall(mps_grid.remove)
        self.alltoggles = []
        self._mpsUpdating = False
        ecb = self.builder.get_object("ecb_mpsTargets")
        if ecb is not None:
            ecb.get_child().set_text("")
        prjs = self.builder.get_object("ls_projects")
        prjCtr = len(prjs)
        cols = int(prjCtr**0.6) if prjCtr <= 70 else 5
        for i, b in enumerate(prjs):
            if self.project.guid == b[1]:
                tbox = Gtk.Label()
                tbox.set_text('<span background="black" foreground="white" font-weight="bold">  {} </span>'.format(b[0]))
                tbox.set_use_markup(True)
            else:
                tbox = Gtk.ToggleButton(b[0])
                tbox.connect("toggled", lambda w: self._mpsUpdateEcbFromToggles())
            tbox.show()
            self.alltoggles.append((tbox, b[1]))
            mps_grid.attach(tbox, i % cols, i // cols, 1, 1)
        response = dialog.run()
        try:
            projlist = []
            if response == Gtk.ResponseType.OK:
                cfg = self.cfgid
                for b, g in self.alltoggles:
                    try:
                        if b.get_active():
                            projlist.append(self.prjTree.getProject(g))
                    except AttributeError:
                        pass
                for p in projlist:
                    try:
                        skipvars = self.get("c_copyConfig_skipVars")
                        if self.get("r_copyConfig") == "noReplace":
                            self.applyConfig(cfg, cfg, newprj=p, skipvars=skipvars)
                        elif self.get("r_copyConfig") == "merge":
                            self.applyConfig(cfg, cfg, action=1, newprj=p, skipvars=skipvars)
                        elif self.get("r_copyConfig") == "overwrite":
                            self.applyConfig(cfg, cfg, action=0, newprj=p, skipvars=skipvars)
                        with open(os.path.join(p.path, "unique.id"), "w") as outf:
                            outf.write("ptxprint-{}".format(datetime.datetime.now().isoformat(" ")))
                    except FileNotFoundError as e:
                        self.doError(_("File not found"), str(e))
                if projlist and self.get("c_diglot"):
                    # the copy can't know which project each target uses for its other text(s)
                    self.doStatus(_("Diglot layout copied to: {}. Now open each of them and set its own "
                                    "secondary (R) project on the Diglot tab.").format(
                                    " ".join(p.prjid for p in projlist)), warning=True)
                if projlist:
                    ecb = self.builder.get_object("ecb_mpsTargets")
                    sel_text = ecb.get_child().get_text().strip() if ecb is not None else ""
                    if sel_text:
                        self._mpsSaveToMRU(sel_text)
        finally:
            dialog.hide()       # even if what OK does failed

    def _mpsUpdateEcbFromToggles(self):
        if self._mpsUpdating:
            return
        selected = [b.get_label() for b, g in self.alltoggles
                    if hasattr(b, 'get_active') and b.get_active()]
        ecb = self.builder.get_object("ecb_mpsTargets")
        if ecb is not None:
            ecb.get_child().set_text(" ".join(selected))

    def _mpsUpdateTogglesFromEcb(self, text):
        self._mpsUpdating = True
        try:
            names = set(text.split())
            for b, g in self.alltoggles:
                if hasattr(b, 'set_active'):
                    b.set_active(b.get_label() in names)
        finally:
            self._mpsUpdating = False
        self._mpsUpdateEcbFromToggles()

    def _mpsSaveToMRU(self, selection_text):
        if selection_text in self.mruCopyTargets:
            return
        self.mruCopyTargets.insert(0, selection_text)
        ecb = self.builder.get_object("ecb_mpsTargets")
        if ecb is not None:
            ecb.prepend_text(selection_text)
        while len(self.mruCopyTargets) > 10:
            self.mruCopyTargets.pop(10)
            if ecb is not None:
                ecb.remove(10)
        self.userconfig.set('init', 'mruCopyTargets', "\n".join(self.mruCopyTargets))

    def onMpsTargetsChanged(self, widget):
        text = widget.get_active_text() or ""
        if text:
            self._mpsUpdateTogglesFromEcb(text)
        
    def updateExamineBook(self):
        try:
            bks = self.getBooks()
        except (SyntaxError, ValueError):     # mid typing the reflist may be bad
            return
        if bks is not None and len(bks):
            self.builder.get_object("ecb_examineBook").set_active_id(bks[0])

    def _onBookTogglePress(self, widget, event, idx):
        if event.button != 1:
            return False
        if (event.state & Gdk.ModifierType.SHIFT_MASK) and self._lastClickedToggle is not None:
            new_state = not widget.get_active()
            lo, hi = min(self._lastClickedToggle, idx), max(self._lastClickedToggle, idx)
            for i in range(lo, hi + 1):
                self.alltoggles[i].set_active(new_state)
            self._lastClickedToggle = idx
            return True  # suppress default toggle since we set state explicitly
        self._lastClickedToggle = idx
        return False

    def toggleBooks(self,start,end):
        bp = self.ptsettings['BooksPresent']
        cPresent = sum(1 for x in bp[start:end] if x == "1")
        cActive = 0
        toggle = False
        for b in self.alltoggles:
            if b.get_active() and b.get_label() in allbooks[start:end]:
                cActive += 1
        if cActive < cPresent:
            toggle = True
        for b in self.alltoggles:
            if b.get_label() in allbooks[start:end]:
                b.set_active(toggle)
        self.updatePicList()

    def onClickmbs_all(self, btn):
        self.toggleBooks(0,124)

    def onClickmbs_OT(self, btn):
        self.toggleBooks(0,39)
        
    def onClickmbs_NT(self, btn):
        self.toggleBooks(40,67)

    def onClickmbs_DC(self, btn):
        self.toggleBooks(67,85)

    def onClickmbs_xtra(self, btn):
        self.toggleBooks(85,124)

    def onClickmbs_toggle(self, btn):
        for b in self.alltoggles:
            if b.get_label() in allbooks[0:124]:
                b.set_active(not b.get_active())

    def onClickmbs_none(self, btn):
        for b in self.alltoggles:
            if b.get_label() in allbooks[0:124]:
                b.set_active(False)

    def onTocClicked(self, btn):
        if not self.get("c_usetoc1") and not self.get("c_usetoc2") and not self.get("c_usetoc3"):
            self.set("c_usetoc1", True)
        self.updateThumbTextChoice()
        
    def filter_numbers(self, wid):
        w = Gtk.Buildable.get_name(wid)
        tbx = self.builder.get_object(w)
        text = tbx.get_text().strip().split('.')[0]
        tbx.set_text(''.join([i for i in text if i in '0123456789']))
        # print("filter_numbers-s")
        self.set("r_book", "single", mod=False)
            
    def fromChapChange(self, x, y):
        fr = self.get("t_chapfrom")
        frCh = round(float(fr)) if fr != '' else 0 
        self.set("t_chapfrom", str(frCh))
        to = self.get("t_chapto")
        toCh = round(float(to)) if to != '' else 999
        if frCh < 1:
            self.set("t_chapfrom", "1")
        bk = self.get("ecb_book")
        if bk is not None and bk != "" and self.get("r_book") != "module":
            maxCh = int(chaps.get(str(bk), 999))
        else:
            self.set("t_chapfrom", "1")
            maxCh = 999
        if frCh > maxCh:
            self.set("t_chapfrom", str(maxCh))
            frCh = maxCh
        if frCh > toCh:
            self.set("t_chapto", str(frCh))
        # print("fromChapChange-s")
        self.set("r_book", "single")

    def toChapChange(self, x, y):
        fr = self.get("t_chapfrom")
        frCh = round(float(fr)) if fr != '' else 0 
        to = self.get("t_chapto")
        toCh = round(float(to)) if to != '' else 999
        self.set("t_chapto", str(toCh))
        bk = self.get("ecb_book")
        if bk is not None and bk != "" and self.get("r_book") != "module":
            maxCh = int(chaps.get(str(bk), 999))
            if toCh > maxCh:
                self.set("t_chapto", str(maxCh))
            elif toCh < frCh:
                self.set("t_chapfrom", str(toCh))
        # print("toChapChange-s")
        self.set("r_book", "single")
        self.blInitValue = self.get("ecb_booklist")

    def onBookChange(self, cb_book):
        bk = self.get("ecb_book")
        if bk == "NON":
            self.set("ecb_book", "")
            return
        if bk is not None and bk != "" and self.get("r_book") != "module":
            if not self.loadingConfig:
                # self.set("r_book", "single")
            # else:
                self.set("t_chapfrom", "1")
                self.set("t_chapto", str(chaps.get(str(bk), 999)))
            self.updateExamineBook()
        self.updateDialogTitle()
        self.disableLayoutAnalysis()
        self.updatePicList()
        # print("onBookChange-s")
        self.set("r_book", "single")
        if not self.loadingConfig:
            self.showmybook()

    def _setNoteSpacingRange(self, fromTo, minimum, maximum, value):
        initSpace = int(float(self.get('s_notespacing'+fromTo)))
        spacing = self.builder.get_object('s_notespacing'+fromTo)
        spacing.set_range(minimum, maximum)
        if value:
            spacing.set_value(value if value in range(minimum, maximum) else (minimum if fromTo == "min" else maximum))
        else:
            spacing.set_value(initSpace if initSpace in range(minimum, maximum) else (minimum if fromTo == "min" else initSpace + 4))
        self.changed()

    def onNoteSpacingChanged(self, btn):
        if self.loadingConfig:
            return
        strt = int(float(self.get("s_notespacingmin"))) + 4
        self._setNoteSpacingRange("max", strt, 40, 0)

    def onstyColorSet(self, btn):
        def coltohex(s):
            vals = s[s.find("(")+1:-1].split(",")
            h = "#"+"".join("{:02x}".format(int(x)) for x in vals)
            return h
        c = self.get("col_styColor")
        col = coltohex(c)
        self.set("l_styColor", _("Color:")+"\n"+col)
        if col[:7] != "#000000" and not self.get("c_colorfonts"):      # (an rgba value has alpha after)
            self.set("c_colorfonts", True)
            self.doStatus(_("'Enable Colored Text' has now been turned on. (See Fonts+Script tab for details.)"))

    def getConfigName(self):
        cfg = self.pendingConfig or self.get("ecb_savedConfig") or ""
        cfgName = re.sub('[^-a-zA-Z0-9_()]+', '', cfg)
        if self.pendingConfig is None:
            self.set("ecb_savedConfig", cfgName)
        else:
            self.pendingConfig = cfgName
        return cfgName or self.cfgid

    def onSaveAsNewConfig(self, w):
        self.set("t_configName", "")
        self.autoCfgName = ""       # the name filled in from a template, until the user types their own
        self.set("c_overwriteConfig", False)    # replacing must be chosen afresh each time
        self.fillCfgTemplates()
        dialog = self.builder.get_object("dlg_configName")
        response = dialog.run()
        dialog.hide()
        if response == Gtk.ResponseType.OK:
            cfg = self.get("t_configName")
            tid = self.chosenCfgTemplate()
            done = None
            self.showBusy(w, _("Creating the layout {}...").format(cfg))
            try:
                if tid:
                    done = self.newConfigFromTemplate(tid, cfg)
                elif self.replaceConfigFor(cfg):
                    self.set("ecb_savedConfig", cfg)
                    self.doConfigNameChange(cfg)
                    self.changed()
                    self.onSaveConfig(None)
                    self.updateConfigIdentity(cfg)
            finally:
                self.showBusy(w, None)
            if done is not None:
                self.msgInfo(*done)

    def showBusy(self, btn, msg):
        """ Show that a long job started from btn is running (msg in the status line) by keeping the
            button pressed (a printbutton shows green) with a busy cursor; msg None ends it """
        win = self.builder.get_object("ptxprint").get_window()
        if msg is not None:
            btn.set_state_flags(Gtk.StateFlags.ACTIVE, False)
            if win is not None:
                win.set_cursor(Gdk.Cursor.new_from_name(win.get_display(), "wait"))
            self.busyMsg = msg
            self.doStatus(msg)
            while Gtk.events_pending():     # let it paint before we block
                Gtk.main_iteration_do(False)
        else:
            btn.unset_state_flags(Gtk.StateFlags.ACTIVE)
            if win is not None:
                win.set_cursor(None)
            if self.get("l_statusLine") == getattr(self, "busyMsg", None):
                self.doStatus("")

    def fillCfgTemplates(self, selectid=""):
        """ List what a new configuration can start from (a copy of this one, or a template),
            with selectid chosen, or the copy if it is not there """
        self.cfgTemplates = TemplateList()     # before the list changes: changing it shows the chosen one
        # changing text doesn't resize the dialog
        self.fixLabelSize("l_cfgTemplateDesc")
        self.fixLabelSize("l_configNameMsg", 2, "scr_configNameMsg", chars=44)
        ls = self.builder.get_object("ls_cfgTemplates")
        ls.clear()
        chosen = ls.append(["", _("A copy of the current layout ({})").format(self.cfgid or "Default")])
        for t in self.cfgTemplates.list():
            it = ls.append([t.id, t.name])
            if t.id == selectid:
                chosen = it
        self.builder.get_object("tv_cfgTemplates").get_selection().select_iter(chosen)
        self.showCfgTemplate()

    def fixLabelSize(self, wid, numlines=None, holder=None, chars=None):
        """ Make a label (or the holder it sits in) as tall as numlines lines (by default the
            label's maximum number of lines), and as wide as chars characters if given, in the
            label's font, whatever text it has """
        label = self.builder.get_object(wid)
        lines = label.create_pango_layout("\n".join(["X"] * (numlines or label.get_lines())))
        w = self.builder.get_object(holder) if holder else label
        width = w.get_size_request()[0]
        if chars:
            charwidth = label.get_pango_context().get_metrics(None, None).get_approximate_char_width()
            width = chars * charwidth // Pango.SCALE
        w.set_size_request(width, lines.get_pixel_size()[1])

    def showCfgTemplate(self):
        """ Show the description and picture of what the new configuration starts from """
        tid = self.chosenCfgTemplate()
        tpl = self.cfgTemplates.find(tid) if tid else None
        if tpl is None:
            desc = _("The new layout starts as a copy of the current one ({}).").format(self.cfgid or "Default")
        else:
            desc = tpl.description
        self.builder.get_object("l_cfgTemplateDesc").set_text(desc)
        img = self.builder.get_object("img_cfgTemplatePreview")
        pixbuf = None
        if tpl is not None and tpl.preview is not None:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(tpl.preview), 300, 300, True)
            except GLib.Error:
                pass
        if pixbuf is None:
            img.clear()
        else:
            img.set_from_pixbuf(self.framedPixbuf(pixbuf))

    def framedPixbuf(self, pixbuf, colour=0x787878ff):
        """ The picture with a 1px border round it, so a white page stands out from the dialog
            (template previews are made without one) """
        w, h = pixbuf.get_width(), pixbuf.get_height()
        res = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, pixbuf.get_has_alpha(), 8, w + 2, h + 2)
        res.fill(colour)
        pixbuf.copy_area(0, 0, w, h, res, 1, 1)
        return res

    def chosenCfgTemplate(self):
        """ The id of the template a new configuration starts from, or "" for a copy of this one """
        model, it = self.builder.get_object("tv_cfgTemplates").get_selection().get_selected()
        return model.get_value(it, 0) if it is not None else ""

    def onCfgTemplateChanged(self, sel):
        self.showCfgTemplate()
        tid = self.chosenCfgTemplate()
        if self.get("t_configName") in ("", getattr(self, "autoCfgName", "")):
            self.set("t_configName", tid)
            self.autoCfgName = tid
        self.checkNewConfigName()

    def onAddTemplatesClicked(self, btn):
        zipfiles = self.fileChooser(_("Select an add-on ZIP file of templates"),
                filters={"ZIP files": {"pattern": "*.zip", "mime": "application/zip", "default": True}},
                multiple=False)
        if not zipfiles:
            return
        try:
            ids = installAddon(str(zipfiles[0]))
        except (ValueError, OSError, BadZipFile) as e:
            self.doError(_("Could not add the templates in {}").format(zipfiles[0]), secondary=str(e))
            return
        self.fillCfgTemplates(ids[0] if ids else "")

    def newConfigFromTemplate(self, tid, cfg):
        """ Make the configuration cfg from template tid and switch to it. Returns the title and
            Pango markup of a message saying how it was fitted to this project, and that a font
            must be chosen if none was found, or None if nothing was made """
        cpath = self.project.srcPath(cfg) if cfg else None
        if cfg == self.cfgid and self.get("c_overwriteConfig") and cpath is not None and os.path.exists(cpath):
            # leave the config we are in before it is replaced
            self.updateProjectSettings(self.project.prjid, self.project.guid, saveCurrConfig=False,
                                       configName="Default", readConfig=True)
            if self.cfgid == cfg:
                self.doStatus(_("Could not switch to the Default layout, so nothing was made."), warning=True)
                return
        if not self.replaceConfigFor(cfg):
            return
        try:
            report = self.createConfigFromTemplate(tid, cfg)
        except ValueError as e:
            self.doError(_("Could not create the layout {}").format(cfg), secondary=str(e))
            return
        self.updateSavedConfigList()
        self.updateConfigIdentity(cfg)
        lines = [GLib.markup_escape_text("{}: {} ({})".format(k, v, src)) for k, v, src in report]
        font = self.get("bl_fontR", skipmissing=True)
        if font is None or not font.name:
            lines.append('<span foreground="red">{}</span>'.format(GLib.markup_escape_text(
                _("No font was found for the text of this project. Choose a body font on the "
                  "Fonts+Script tab before you print."))))
        tpl = self.cfgTemplates.find(tid)
        tname = tpl.name if tpl is not None and tpl.name else tid
        return (_("Created layout {} from template {}").format(cfg, tname), "\n".join(lines), True)

    def setPrjid(self, prjid, prjguid, saveCurrConfig=False, startup=False):
        if not self.initialised:
            self.pendingPid = (prjid, prjguid)
        else:
            w = self.builder.get_object("fcb_project")
            m = w.get_model()
            i = m.get_iter_first()
            while i is not None:
                if m.get_value(i,0) == prjid and m.get_value(i, 1) == prjguid:
                    # shame startup doesn't propagate
                    w.set_active_iter(i)
                    break
                i = m.iter_next(i)

    def setConfigId(self, configid, saveCurrConfig=False):
        if not configid:
            configid="Default"
        if not self.initialised:
            self.pendingConfig = configid
        else:
            self.set("ecb_savedConfig", configid)
            self.doConfigNameChange(None)
            
    def setPrjConfig(self, prjid, prjguid, configid):
        self.setPrjid(prjid, prjguid, startup=True)
        # while (Gtk.events_pending()):
            # Gtk.main_iteration_do(False)        
        self.setConfigId(configid)

    def onProjectChange(self, cb_prj):
        if not self.initialised:
            return
        self.builder.get_object("btn_saveConfig").set_sensitive(True)
        # self.builder.get_object("btn_deleteConfig").set_sensitive(False)
        lockBtn = self.builder.get_object("btn_lockunlock")
        # lockBtn.set_label("Lock")
        lockBtn.set_sensitive(False)
        w = self.builder.get_object("fcb_project")
        m = w.get_model()
        project = self.project
        aid = w.get_active_iter()
        if aid is None:
            return
        prjid = m.get_value(aid, 0)
        guid = m.get_value(aid, 1)
        if guid == "__IMPORT_PROJECT__":
            if not self.onImportProject() and project is not None:
                self.setPrjid(project.prjid, project.guid)
            return
        else:
            cfgname = self.pendingConfig or self.userconfig.get('projects', prjid, fallback="Default")
            # Q: Why is saveme never used below?
            saveme = self.pendingPid is None and self.pendingConfig is None
            self.updateProjectSettings(prjid, guid, saveCurrConfig=True, configName=cfgname)
        self.updateSavedConfigList()
        for o in _olst:
            self.builder.get_object(o).set_sensitive(True)
        self.setPrintBtnStatus(1)
        self.updateFonts()
        if self.ptsettings is not None:
            self.builder.get_object("l_projectFullName").set_label(self.ptsettings.get('FullName', ""))
            self.builder.get_object("l_projectFullName").set_tooltip_text(self.ptsettings.get('Copyright', ""))
        else:
            self.builder.get_object("l_projectFullName").set_label("")
            self.builder.get_object("l_projectFullName").set_tooltip_text("")
        if self.get("txbf_copyright") == "":
            self.fillCopyrightDetails()
        # print(f"In onProjectChanged. About to call onUseIllustrationsClicked {self.initialised=}  {self.loadingConfig=}")
        # self.onUseIllustrationsClicked(None) # Not sure why this was there. Removed 16-1-2025
        self.updatePrjLinks()
        self.checkFontsMissing()
        self.changed(False)

    def updatePrjLinks(self):
        if self.project is not None:
            self.set("lb_projects_dir", '<a href="{0}">{0}</a>'.format(self.prjTree.treedirs[0]))
            winfix = '\\' if sys.platform.startswith("win") else ''
            self.set("lb_ptxprintdir", '<a href="{0}">{0}</a>'.format(pt_bindir()+winfix))
            self.set("lb_prjdir", '<a href="{0}">{0}</a>'.format(self.project.path))
            stngdir = self.project.srcPath(self.cfgid) or ""
            self.set("lb_settings_dir", '<a href="{0}">{0}</a>'.format(stngdir))
            tmp = self.project.printPath(self.cfgid)
            outdir = tmp.rstrip(self.cfgid) or "" if tmp is not None else ""
            self.set("lb_working_dir", '<a href="{0}">{0}</a>'.format(outdir))
            
    def updateProjectSettings(self, prjid, guid, saveCurrConfig=False, configName=None, readConfig=None):
        if self.testing is not None:
            self.testing.pause()
        if prjid == getattr(self.project, 'prjid', None) and configName == self.cfgid and (getattr(self.project, 'guid', None) is None or guid == self.project.guid):
            if self.testing is not None:
                self.testing.setid(self.project, self.cfgid)
                self.testing.unpause()
            return True
        if saveCurrConfig and getattr(self.project, 'prjid', None) is not None:
            self.savePics()     # clearing below would stop the save that follows from writing them
        self.picListView.clear()
        if self.picinfos is not None:
            self.picinfos.clear()
        if not super(GtkViewModel, self).updateProjectSettings(prjid, guid, saveCurrConfig=saveCurrConfig, configName=configName, readConfig=readConfig):
            for fb in ['bl_fontR', 'bl_fontB', 'bl_fontI', 'bl_fontBI', 'bl_fontExtraR']:
                fblabel = self.builder.get_object(fb).set_label("Select font...")
        if self.project.prjid:
            self.updatePrjLinks()
            self.userconfig.set("init", "project", self.project.prjid)
            if self.cfgid is not None:
                self.userconfig.set("init", "config", self.cfgid)
                if not self.userconfig.has_section("projects"):
                    self.userconfig.add_section("projects")
                self.userconfig.set('projects', self.project.prjid, self.cfgid)
        books = self.getBooks()
        if self.get("r_book") in ("single", "multiple") and (books is None or not len(books)):
            books = self.getAllBooks()
            for b in allbooks:
                if b in books.keys():
                    self.set("ecb_book", b)
                    self.set("r_book", "single")
                    break
        for i in self.notebooks['Viewer']:
            obj = self.builder.get_object("l_{1}".format(*i.split("_")))
            if obj is not None:
                obj.set_tooltip_text(None)
        books = self.getBooks()
        if len(books):
            self.adjView.set_model(self.get_adjlist(books[0], gtk=Gtk))
        self.updatePrjLinks()
        self.setEntryBoxFont()
        self._setup_digits()
        self.updatePicList()
        self.updateDialogTitle()
        self.disableLayoutAnalysis()  # Do we need this here?
        self.styleEditor.editMarker()
        self.updateMarginGraphics()
        self.loadPolyglotSettings()
        self.enableTXLoption()
        self.onBodyHeightChanged(None)
        self.updateFonts()      # no font yet (e.g. a fresh Default): use the Paratext project's default font
        self.checkFontsMissing()
        self.clearEditableBuffers()
        self.updateViewNedit()
        logger.debug(f"Changed project to {prjid} {configName=}")
        self.builder.get_object("nbk_Main").set_current_page(0)
        self.changed(False)
        self.showmybook(True)
        if self.testing is not None:
            self.testing.setid(self.project, self.cfgid)
            self.testing.unpause()

    def updateViewNedit(self):
        for a in [('c_useModsTex',           'onEditModsTeX'), 
                  ('c_usePrintDraftChanges', 'onEditChangesFile'), 
                  ('c_inclMaps',             'onEditMaps')]:
            if self.get(a[0]):
                getattr(self, a[1])(None)
        
    def updateConfigIdentity(self, cfg):
        self.cfgid = cfg
        self.loadPolyglotSettings(cfg)

    def showmybook(self, isfirst=False, nodate=False):
        if self.otherDiglot is None and self.initialised and self.showPDFmode == "preview": # preview is on
            prvw = self.builder.get_object("dlg_preview")
            pdffile = os.path.join(self.project.printPath(None), self.getPDFname(noext=True))
            logger.debug(f"Trying to show {pdffile} exists={os.path.exists(pdffile)}")
            if os.path.exists(pdffile):
                pdft = os.stat(pdffile).st_mtime
                cfgfile = os.path.join(self.project.srcPath(self.cfgid), "ptxprint.cfg")
                if not os.path.exists(cfgfile):
                    return
                cfgt = os.stat(cfgfile).st_mtime
                for bk in self.getBooks():
                    adj = self.get_adjlist(bk, gtk=Gtk)
                logger.debug(f"time({pdffile})={pdft}, time({cfgfile})={cfgt}")
                if pdft > cfgt or nodate:
                    if isfirst:
                        prvw.set_gravity(Gdk.Gravity.NORTH_EAST)
                    pdfname = self.baseTeXPDFnames()[0]
                    if len(pdfname):
                        plocname = os.path.join(self.project.printPath(self.cfgid), pdfname+".parlocs")
                        self.pdf_viewer.loadnshow(pdffile, rtl=self.get("c_RTLbookBinding", False), parlocs=plocname, widget=prvw, page=1,
                                                    isdiglot=self.get("c_diglot"))
                        return
            self.pdf_viewer.clear(widget=prvw)

    def enableTXLoption(self):
        txlpath = os.path.join(self.project.path, "pluginData", "Transcelerator", "Transcelerator")
        w = "c_txlQuestionsInclude"
        if os.path.exists(txlpath):
            self.builder.get_object(w).set_sensitive(True)
        else:
            self.builder.get_object(w).set_sensitive(False)
            self.set(w, False, mod=False)

    def _updateConfigButtons(self, configName=None):
        """Update Reset/Delete button visibility and lock-button sensitivity for configName."""
        if configName is None:
            configName = self.cfgid or "Default"
        isDefault = configName == "Default"
        lockBtn = self.builder.get_object("btn_lockunlock")
        lockBtn.set_sensitive(not isDefault)
        self.builder.get_object("btn_deleteConfig").set_visible(not isDefault)
        self.builder.get_object("btn_resetDefaults").set_visible(isDefault)
        # The Default configuration is never copied to other projects
        copyBtn = self.builder.get_object("btn_copyToTargetProj")
        if not hasattr(self, "_copyBtnTooltip"):
            self._copyBtnTooltip = copyBtn.get_tooltip_text()
        copyBtn.set_sensitive(not isDefault)
        copyBtn.set_tooltip_text(_("The Default layout cannot be copied to other projects.\n"
                                   "Save it under another name first.") if isDefault else self._copyBtnTooltip)

    def doConfigNameChange(self, w):
        if self.configNoUpdate or self.get("ecb_savedConfig") == "":
            return
        self.builder.get_object("t_invisiblePassword").set_text("")
        self.builder.get_object("btn_saveConfig").set_sensitive(True)
        self.builder.get_object("btn_deleteConfig").set_sensitive(True)
        configName = self.getConfigName()
        # Use the newly-selected config name (not self.cfgid which is still the old config).
        self._updateConfigButtons(configName)
        if self.gtkpolyglot is not None:
            self.gtkpolyglot.changeConfigName(configName)
        lockBtn = self.builder.get_object("btn_lockunlock")
        if len(self.get("ecb_savedConfig")):
            if configName != "Default":
                lockBtn.set_sensitive(True)
        else:
            lockBtn.set_sensitive(False)
        cpath = self.project.srcPath(configName) if self.project is not None else None
        if cpath is not None and os.path.exists(cpath):
            self.updateProjectSettings(self.project.prjid, self.project.guid, saveCurrConfig=False, configName=configName, readConfig=True) # False means DON'T Save!
            self.updateDialogTitle()
        self.disableLayoutAnalysis()

    def onConfigNameChanged(self, btn, *a):
        if self.configKeypressed:
            self.configKeypressed = False
            return
        # self.doConfigNameChange(None)

    def onConfigKeyPressed(self, btn, *a):
        self.configKeypressed = True
        self.checkNewConfigName()

    def onOverwriteConfigToggled(self, btn):
        self.checkNewConfigName()

    def checkNewConfigName(self):
        self.builder.get_object("btn_cfg_ok").set_sensitive(False) 
        msg = ""
        cfg = self.get("t_configName")
        cleanCfg = re.sub('[^-a-zA-Z0-9_()]+', '', cfg)
        cpath = self.project.srcPath(cleanCfg)
        if cfg != cleanCfg:
            msg = _("Do not use spaces or special characters")
        elif not len(cfg):
            pass
        elif cpath is not None and os.path.exists(cpath):
            if cfg == self.cfgid:
                if self.get("c_overwriteConfig"):
                    src = self.configSource(cfg)
                    if self.chosenCfgTemplate():
                        msg = _("That is the layout you are in.\nIt will be made again from the template.")
                    elif src is not None:
                        msg = _("That is the layout you are in.\nIt will be made again from {}.").format(src)
                    else:
                        msg = _("That is the layout you are in.\nIts current settings will be saved.")
                    self.builder.get_object("btn_cfg_ok").set_sensitive(True)
                else:
                    msg = _("That is the layout you are in.\nUse another name, or tick Replace.")
            elif cfg == "Default":
                msg = _("The Default layout can't be replaced.\nUse another name.")
            elif self.get("c_overwriteConfig"):
                msg = _("That layout already exists\nand will be replaced.")
                self.builder.get_object("btn_cfg_ok").set_sensitive(True)
            else:
                msg = _("That layout already exists.\nUse another name, or tick Replace.")
        else:
            self.builder.get_object("btn_cfg_ok").set_sensitive(True) 
        self.builder.get_object("l_configNameMsg").set_text(msg) 

    def configSource(self, cfg):
        """ The config that cfg was copied from, if PTXprint recorded it (in cfg's base/) and it
            still exists; otherwise None """
        cpath = self.project.srcPath(cfg) if cfg else None
        if cpath is None:
            return None
        basecfg = os.path.join(cpath, "base", "ptxprint.cfg")
        if not os.path.exists(basecfg):
            return None
        config = configparser.ConfigParser(interpolation=None)
        try:
            config.read(basecfg, encoding="utf-8")
        except configparser.Error:
            return None
        src = config.get("config", "name", fallback=None)
        if not src or src == cfg:
            return None
        spath = self.project.srcPath(src)
        if spath is None or not os.path.exists(os.path.join(spath, "ptxprint.cfg")):
            return None
        return src

    def replaceConfigFor(self, cfg):
        """ Before saving the current settings as a new config called cfg: if one exists,
            remove it when the user chose to replace it. Returns whether to go ahead. """
        cpath = self.project.srcPath(cfg) if cfg else None
        if cpath is None or not os.path.exists(cpath):
            return True
        if not self.get("c_overwriteConfig"):
            # saving would load the existing config instead of copying the current settings
            self.doStatus(_("The layout {} already exists, so nothing was saved.").format(cfg), warning=True)
            return False
        if cfg == self.cfgid:
            # Replacing the config we are in: make it again from the config it was copied from
            # (as recorded in its base/), as deleting it and copying again would. Without that,
            # all we can do is save its current settings.
            src = self.configSource(cfg)
            if src is None:
                return True
            self.updateProjectSettings(self.project.prjid, self.project.guid, saveCurrConfig=False,
                                       configName=src, readConfig=True)
            if self.cfgid != src:
                self.doStatus(_("Could not switch to {} to make {} again, so nothing was saved.").format(src, cfg), warning=True)
                return False
        if cfg == "Default":
            self.doStatus(_("The Default layout can't be replaced, so nothing was saved."), warning=True)
            return False
        try:
            rmtree(cpath)
        except OSError as e:
            self.doStatus(_("Could not replace the layout {}: {}").format(cfg, e), warning=True)
            return False
        # and its working files, as Delete does (its PDFs in local/ptxprint stay)
        outPath = self.project.printPath(cfg, noext=True)
        cwd, outAbs = (os.path.normcase(os.path.abspath(p)) for p in (os.getcwd(), outPath))
        if cwd == outAbs or cwd.startswith(outAbs + os.sep):
            os.chdir(self.project.printPath(None))
        rmtree(outPath, ignore_errors=True)
        return True

    def onCfgFocusOutEvent(self, btn, *a):
        self.configKeypressed = False

    def onProjectNameChanged(self, btn, *a):
        if self.projectKeypressed:
            self.projectKeypressed = False
            return

    def onProjectKeyPressed(self, btn, *a):
        self.projectKeypressed = True
        self.builder.get_object("btn_dbl_ok").set_sensitive(False) 
        msg = ""
        prj = self.get("t_DBLprojName")
        cleanPrj = re.sub('[^-a-zA-Z0-9_()]+', '', prj)
        prjpath = os.path.join(self.prjTree.treedirs[0], cleanPrj)
        if prj != cleanPrj:
            msg = _("Do not use spaces or special characters")
        elif not len(prj):
            pass
        elif prjpath is not None and os.path.exists(prjpath):
            msg = _("That Project already exists.\nUse another name.")
        else:
            self.builder.get_object("btn_dbl_ok").set_sensitive(True) 
        self.builder.get_object("l_projectNameMsg").set_text(msg) 

    def onPrjFocusOutEvent(self, btn, *a):
        self.projectKeypressed = False

    def changeProjectTree(self, treedir):
        super().changeProjectTree(treedir)
        self.resetProjectsList()
        self.resetToInitValues(updatebklist=False)
        self.set("lb_projects_dir", '<a href="{0}">{0}</a>'.format(str(treedir)))
        # self.prjTree.addToConfig(self.userconfig)
        self.set("l_projectFullName", _("<<< Select a project to get started"))
        self.setPrintBtnStatus(1, _("No project set"))

    def onChangeProjectTreeClicked(self, btn):
        chosen = chooseProjectsDir(find_pt_candidates())
        if chosen is not None:
            self.changeProjectTree(chosen)
            self.builder.get_object("nbk_Main").set_current_page(0)

    # def onDBLprojNameChanged(self, widget):
        # text = self.get("t_DBLprojName")
        # btn = self.builder.get_object("btn_locateDBLbundle") #should have been btn_dbl_ok
        # lsp = self.builder.get_object("ls_projects")
        # allprojects = [x[0] for x in lsp]
        # btn.set_sensitive(not text in allprojects)

    def updateFonts(self):
        if self.ptsettings is None:
            return
        ptfont = self.get("bl_fontR", skipmissing=True)
        if ptfont is None:
            ptfont = FontRef(self.ptsettings.get("DefaultFont", "Arial"), "")
            self.set('bl_fontR', ptfont)
            self.onFontChanged(None)

    def disableLayoutAnalysis(self):
        self.set('c_layoutAnalysis', False)
        
    def updateDialogTitle(self):
        titleStr = super(GtkViewModel, self).getDialogTitle()
        #self.builder.get_object("ptxprint").set_title(titleStr)
        if self.mainapp.win:
            self.mainapp.win.set_title(titleStr)
        # the book selection may have changed: keep the Analyse & Fill window in step
        self.refreshFillerBooks()

    def _locFile(self, file2edit, loc, fallback=False):
        fpath = None
        if loc == "wrk":
            fpath = os.path.join(self.project.printPath(self.cfgid), file2edit)
        elif loc == "prj":
            fpath = os.path.join(self.project.path, file2edit)
        elif loc == "cfg":
            cfgname = self.cfgid
            fpath = os.path.join(self.project.srcPath(cfgname), file2edit)
        elif "\\" in loc or "/" in loc:
            fpath = os.path.join(loc, file2edit)
        return fpath

    def editFile(self, file2edit, loc="wrk", pgid="tb_Settings1", switch=None): # keep param order
        if switch is None:
            switch = pgid == "tb_Settings1"
        pgnum = self.notebooks["Viewer"].index(pgid)
        mpgnum = self.notebooks["Main"].index("tb_Viewer")
        fpath = self._locFile(file2edit, loc)
        if fpath is None:
            return
        label = self.builder.get_object("l_{1}".format(*pgid.split("_")))
        
        if switch:
            labels = [self.builder.get_object("l_Settings{}".format(i)) for i in range(1,4)]
            paths = [l.get_tooltip_text() for l in labels]
            for i, p in enumerate(paths):
                if fpath == p:
                    start = i
                    break
            else:
                # only shift if we are inserting a file not replacing
                for i in range(2, 0, -1):     # shift from right hand end
                    buf = self.fileViews[pgnum+i-1][0]
                    txt = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
                    self.fileViews[pgnum+i][0].set_text(txt)
                    labels[i].set_text(labels[i-1].get_text())
                    labels[i].set_tooltip_text(paths[i-1])
                start = 0
            pgnum += start
            label = labels[start]
            label.set_text(file2edit)

        label.set_tooltip_text(fpath)
        if os.path.exists(fpath):
            with open(fpath, "r", encoding="utf-8") as inf:
                txt = inf.read()
            self.fileViews[pgnum][0].set_text(txt)
            self.onViewerFocus(self.fileViews[pgnum][1], None)
        else:
            self.fileViews[pgnum][0].set_text(_("# This file doesn't exist yet!\n# Edit here and Click 'Save' to create it."))
        if switch:
            self.builder.get_object("nbk_Main").set_current_page(mpgnum)
            self.builder.get_object("nbk_Viewer").set_current_page(pgnum)

    def editFile_delayed(self, *a):
        GLib.idle_add(self.editFile, *a)

    def onViewerLostFocus(self, widget, event):
        pgnum = self.notebooks['Viewer'].index(widget.pageid)
        buf = self.fileViews[pgnum][0]
        t = buf.get_iter_at_mark(self.fileViews[pgnum][0].get_insert())
        self.cursors[pgnum] = (t.get_line(), t.get_line_offset())
        currentText = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        label = self.builder.get_object("l"+_allpgids[pgnum][2:])
        tt = label.get_tooltip_text()
        # by now the notebook may already show the tab being moved to: work on this one
        if tt is not None and not currentText == self.uneditedText[pgnum]:
            if self.get("c_autoSave"):
                self.onSaveEdits(None, pgid=widget.pageid)
            elif self.msgQuestion(_("Save changes?"), _("Do you wish to save the changes you made?") + \
                                                        "\n\n" + _("File: ") + tt):
                self.onSaveEdits(None, pgid=widget.pageid)
            else:
                self.onRefreshViewerTextClicked(None, pgnum=pgnum)
        self.onViewEdited()
                
    def onViewerFocus(self, widget, event):
        pgnum = self.notebooks['Viewer'].index(widget.pageid)
        tbuf = self.fileViews[pgnum][0]
        tmark = tbuf.get_insert()
        titer = tbuf.get_iter_at_mark(tmark)
        titer.set_line(self.cursors[pgnum][0])
        titer.set_line_offset(self.cursors[pgnum][1])
        tbuf.move_mark(tmark, titer)
        tbuf.place_cursor(titer)
        GLib.idle_add(self.fileViews[pgnum][1].scroll_mark_onscreen, tmark)

    def onViewEdited(self, *argv):
        pg = self.builder.get_object("nbk_Viewer").get_current_page()
        if pg in (1,):
            return
        buf = self.fileViews[pg][0]
        currentText = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        label = self.builder.get_object("l"+_allpgids[pg][2:])
        if not currentText == self.uneditedText[pg]:
            txtcol = " color='crimson'" 
            self.pauseNoUpdate()
        else:
            txtcol = ""
        label.set_markup("<span{}>".format(txtcol)+label.get_text()+"</span>")

    def _editProcFile(self, fname, loc, intro=""):
        fpath = self._locFile(fname, loc)
        if intro != "" and not os.path.exists(fpath):
            os.makedirs(os.path.dirname(fpath), exist_ok=True)    # config may not be saved yet
            openfile = open(fpath,"w", encoding="utf-8")
            openfile.write(intro)
            openfile.close()
        self.editFile(fname, loc)

    def onEditScriptFile(self, btn):
        scriptName = os.path.basename(self.customScript)
        scriptPath = os.path.dirname(self.customScript)
        if self.customScript:
            self._editProcFile(scriptName, scriptPath)

    def onEditChangesFile(self, btn):
        if btn is not None and self.project is not None and \
                  os.path.exists(os.path.join(self.project.path, "PrintDraftChanges.txt")):
            self._editProcFile("PrintDraftChanges.txt", "prj")
        self._editProcFile("changes.txt", "cfg")
        self.onRefreshViewerTextClicked(None)
        
    def onEditModule(self, btn):
        if self.moduleFile is not None:
            self._editProcFile(str(self.moduleFile), "prj")
            self.onRefreshViewerTextClicked(None)
            self.builder.get_object('l_Settings1').set_label(os.path.basename(self.moduleFile))
        
    def onEditMaps(self, btn):
        mapbkid = self.get("fcb_ptxMapBook") 
        mapfile = self.getBookSrcPath(mapbkid)
        if mapfile is not None and len(mapfile):
            self._editProcFile(str(mapfile), "prj")
            self.onRefreshViewerTextClicked(None)
            self.builder.get_object('l_Settings1').set_label(os.path.basename(mapfile))
        
    def onEditModsTeX(self, btn):
        cfgname = self.cfgid
        self._editProcFile("ptxprint-mods.tex", "cfg",
            intro=_(_("""% This is the .tex file specific for the {} project used by PTXprint.
% Saved Layout name: {}
""").format(self.project.prjid, cfgname)))
        self.onRefreshViewerTextClicked(None)

    def onEditPreModsTeX(self, btn):
        cfgname = self.cfgid
        self._editProcFile("ptxprint-premods.tex", "cfg",
            intro=_(_("""% This is the preprocessing .tex file specific for the {} project used by PTXprint.
% Saved Layout name: {}
""").format(self.project.prjid, cfgname)))
        self.onRefreshViewerTextClicked(None)

    def onEditCustomSty(self, btn):
        self._editProcFile("custom.sty", "prj", intro="# This file is currently empty\n")
        self.onRefreshViewerTextClicked(None)

    def onEditModsSty(self, btn):
        self._editProcFile("ptxprint-mods.sty", "cfg", intro="# This file is currently empty\n")
        self.onRefreshViewerTextClicked(None)

    def onExtraFileClicked(self, btn):
        self.onSimpleClicked(btn)
        self.colorTabs()
        if btn.get_active():
            self.triggervcs = True
        self.onRefreshViewerTextClicked(None)

    def onChangesFileClicked(self, btn):
        self.onExtraFileClicked(btn)
        if self.project is None:
            return
        cpath = self.project.srcPath(self.cfgid)
        if not os.path.isdir(cpath):    # config not saved yet (or gone): don't create folders from a toggle
            return
        cfile = os.path.join(cpath, "changes.txt")
        logger.debug(f"in onChangesFileClicked: {self.loadingConfig=} {cfile=}")
        if not os.path.exists(cfile):
            try:
                with open(cfile, "w", encoding="utf-8") as outf:
                    outf.write(chgsHeader)
            except PermissionError:
                logger.debug(f"Cannot write file (Permission Error): {cfile}")
        self.onRefreshViewerTextClicked(None)

    def onMainBodyTextChanged(self, btn):
        self.sensiVisible("c_mainBodyText")

    def onSelectScriptClicked(self, btn_selectScript):
        customScript = self.fileChooser("Select a Custom Script file", 
                filters = {"Executable Scripts": {"patterns": ["*.bat", "*.exe", "*.py", "*.sh"] , "mime": "application/bat", "default": True},
                           "All Files": {"pattern": "*"}},
                           # "TECkit Mappings": {"pattern": ["*.map", "*.tec"]},
                           # "CC Tables": {"pattern": "*.cct"},
                multiple = False, basedir=self.project.printPath(self.cfgid))
        if customScript is not None:
            self.customScript = customScript[0]
            self.builder.get_object("c_processScript").set_active(True)
            btn_selectScript.set_tooltip_text(str(customScript[0]))
            for c in ("r_when2processScript_before", "r_when2processScript_after", "btn_editScript"):
                self.builder.get_object(c).set_sensitive(True)
        elif getattr(self, 'customScript', None) is None:     # cancelled with none chosen before (else keep it)
            self.customScript = None
            btn_selectScript.set_tooltip_text("")
            self.builder.get_object("c_processScript").set_active(False)
            for c in ("r_when2processScript_before", "r_when2processScript_after", "btn_editScript"):
                self.builder.get_object(c).set_sensitive(False)

    def onSelectXrFileClicked(self, btn_selectXrFile):
        prjdir = self.project.path
        customXRfile = self.fileChooser("Select a Custom Cross-Reference file", 
                filters = {"Paratext XRF Files": {"patterns": ["*.xrf"] , "mime": "text/plain", "default": True},
                           "Extended XRF files": {"pattern": "*.xre"},
                           "XML Cross-Ref Files": {"pattern": "*.xml"},
                           "All Files": {"pattern": "*"}},
                multiple = False, basedir=os.path.join(prjdir, "..", "_Cross References"))
        if customXRfile is not None:
            self.customXRfile = customXRfile[0]
            self.builder.get_object("r_xrSource_custom").set_active(True)
            btn_selectXrFile.set_tooltip_text(str(customXRfile[0]))
        elif getattr(self, 'customXRfile', None) is None:     # cancelled with none chosen before (else keep it)
            self.customXRfile = None
            btn_selectXrFile.set_tooltip_text("")
            self.builder.get_object("r_xrSource_custom").set_active(False)

    def onCreateZipArchiveClicked(self, btn_createZipArchive):
        cfname = self.cfgid
        zfname = self.project.prjid+("-"+cfname if cfname else "")+"PTXprintArchive.zip"
        archiveZipFile = self.fileChooser(_("Select the location and name for the Archive file"),
                filters={"ZIP files": {"pattern": "*.zip", "mime": "application/zip"}},
                multiple=False, folder=False, save=True,
                basedir=os.path.join(self.project.printPath(self.cfgid), '..'), defaultSaveName=zfname)
        if archiveZipFile is not None:
            # (the help tooltip used to be replaced here by the archive path for the rest of the session;
            #  the folder is opened afterwards, so the path isn't needed)
            btn_createZipArchive.set_sensitive(False)
            busyMsg = _("Creating archive...")
            self.doStatus(busyMsg)
            while Gtk.events_pending():     # let the disabled state paint before we block
                Gtk.main_iteration_do(False)
            try:
                self.createArchive(str(archiveZipFile[0]))
                startfile(os.path.dirname(archiveZipFile[0]))
            except Exception as e:
                s = traceback.format_exc()
                s += "\n{}: {}".format(type(e), str(e))
                self.doError(s, copy2clip=True)
            finally:
                btn_createZipArchive.set_sensitive(True)
                if self.get("l_statusLine") == busyMsg:
                    self.doStatus("")
        else:
            self.doStatus(_("No Archive File Created"), warning=True)

    def onSelectModuleClicked(self, btn):
        prjdir = self.project.path
        tgtfldr = os.path.join(prjdir, "Modules")
        if not os.path.exists(tgtfldr):
            tgtfldr = os.path.join(prjdir, "_Modules")
        moduleFile = self.fileChooser("Select a Paratext Module", 
                filters = {"Modules": {"patterns": ["*.sfm"] , "mime": "text/plain", "default": True},
                           "Markdown": {"patterns": ["*.md"]},
                           "All Files": {"pattern": "*"}},
                multiple = False, basedir=tgtfldr)
        if moduleFile is not None:
            moduleFile = [Path(saferelpath(x, prjdir)) for x in moduleFile]
            self.moduleFile = moduleFile[0]
            self.builder.get_object("lb_bibleModule").set_label(os.path.basename(moduleFile[0]))
            self.builder.get_object("btn_chooseBibleModule").set_tooltip_text(str(moduleFile[0]))
            self.set("r_book", "module")

        elif getattr(self, 'moduleFile', None) is None:      # cancelled with no module before (else keep it)
            self.builder.get_object("r_book_single").set_active(True)
            self.builder.get_object("lb_bibleModule").set_label("")
            self.moduleFile = None
            self.builder.get_object("btn_chooseBibleModule").set_tooltip_text("")
            self.set("r_book", "single")
        self.updateDialogTitle()
        self.disableLayoutAnalysis()

    def onSelectFigureFolderClicked(self, btn_selectFigureFolder):
        customFigFolder = self.fileChooser(_("Select the folder containing image files"),
                filters = None, multiple = False, folder = True)
        if customFigFolder is not None:
            if len(customFigFolder):
                self.customFigFolder = customFigFolder[0]
                self.set("lb_selectFigureFolder", str(customFigFolder[0]))
                self.set("c_useCustomFolder", True)
            else:
                self.customFigFolder = None
                self.set("lb_selectFigureFolder", "")
                self.set("c_useCustomFolder", False)
                self.builder.get_object("btn_selectFigureFolder").set_sensitive(False)
            if self.picListView is not None and self.picListView.picinfo is not None:
                self.picListView.onRadioChanged()
                
    def onSelectTargetFolderClicked(self, btn_tgtFolder):
        impTargetFolder = self.fileChooser(_("Select a folder to extract the settings into"),
                filters = None, multiple = False, folder = True)
        if impTargetFolder is not None:
            if len(impTargetFolder):
                self.impTargetFolder = impTargetFolder[0]
                self.set("lb_tgtFolder", str(impTargetFolder[0]))
            else:
                self.impTargetFolder = None
                self.set("lb_tgtFolder", "")
                self.builder.get_object("btn_tgtFolder").set_sensitive(False)
        self.setImportButtonOKsensitivity(None)

    def _onPDFClicked(self, title, isSingle, basedir, ident, attr, btn, chkbx=True):
        fldr = str(basedir)
        vals = self.fileChooser(title,
                filters = {"PDF files": {"pattern": "*.pdf", "mime": "application/pdf"}},
                multiple = not isSingle, basedir=fldr)
        if vals != None and len(vals) and str(vals[0]) != "None":
            if chkbx:
                self.builder.get_object("c_"+ident).set_active(True)
            if isSingle:
                setattr(self, attr, vals[0])
                btn.set_tooltip_text(str(vals[0]))
                self.set("lb_"+ident, pdfre.sub(r"\1", str(vals[0])))
            else:
                # included in alphabetical order (as the tooltips say), not the file chooser's order
                vals = sorted(vals, key=lambda p: os.path.basename(str(p)).lower())
                setattr(self, attr, vals)
                btn.set_tooltip_text("\n".join(str(s) for s in vals))
                self.set("lb_"+ident, ", ".join(pdfre.sub(r"\1", str(s)) for s in vals))
        # else: # Commented out as a result of #887
            # setattr(self, attr, None)
            # btn.set_tooltip_text("")
            # self.set("lb_"+ident, "")
            # if chkbx:
                # btn.set_sensitive(False)
                # self.set("c_"+ident, False)
                
    def onImportSegmentClicked(self, w):
        name = Gtk.Buildable.get_name(w)[2:]
        mpgnum = self.notebooks['Import'].index("tb_"+name)
        self.builder.get_object("nbk_Import").set_current_page(mpgnum)
        self.setImportButtonOKsensitivity(None)

    def setImportButtonOKsensitivity(self, w):
        status = (self.get('r_impSource') == 'pdf' and self.get('lb_impSource_pdf') == "") or \
                 (self.get('r_impTarget') == 'folder' and self.get('lb_tgtFolder') == "") or \
                 (self.get('r_impSource') == 'config' and ((self.get('fcb_impProject') is None or self.get('ecb_impConfig') is None) or \
                 (str(self.get('fcb_impProject')) == str(self.get("ecb_targetProject")) and \
                  str(self.get('ecb_impConfig'))  == str(self.get('ecb_targetConfig'))))) or \
                 (self.get('r_impTarget') == 'prjcfg' and (not len(self.get('ecb_targetProject')) or not len(self.get('ecb_targetConfig')))) or \
                 (self.get('r_impTarget') == 'prjcfg' and self._getProject('ecb_targetProject') is None)  # typed name of no existing project
                 # (str(self.get('fcb_impProject')) == str(self.get("fcb_project")) and \
                 #  str(self.get('ecb_impConfig'))  == str(self.get('ecb_savedConfig'))) or \
        
        # Also turn on Everything setting under certain conditions:
        somethingON = False
        # ...an external folder, or a target config that doesn't exist yet: a new config starts from
        # defaults, so importing only some groups would leave the rest at default (as the tab text says)
        tgtPrj = self._getProject('ecb_targetProject') if self.get('r_impTarget') == 'prjcfg' else None
        tgtCfg = self.get('ecb_targetConfig') or ""
        newTarget = tgtPrj is not None and len(tgtCfg) > 0 and tgtCfg not in tgtPrj.configs
        turnONall = (self.get('r_impTarget') == 'folder' and self.get('lb_tgtFolder') != "") or newTarget
        if turnONall:
            self.set("c_impEverything", True)
            self._impAutoEverything = True
        elif getattr(self, "_impAutoEverything", False):   # only ticked automatically: undo it
            self.set("c_impEverything", False)
            self._impAutoEverything = False
        for c in ['Pictures', 'Layout', 'FontsScript', 'Styles', 'Other', 'Everything']:
            somethingON = somethingON or self.get("c_imp"+c, False)
            self.builder.get_object("c_imp"+c).set_sensitive(not turnONall)
        
        # The Custom Script file is NOT stored in a PDF file, so don't offer importing it as an option
        fname = str(getattr(self, "impSourcePDF", None))
        cstmScr = self.builder.get_object("c_oth_customScript")
        csStat = self.get("r_impSource") == "pdf" and fname.lower().endswith(".pdf")
        cstmScr.set_sensitive(not csStat)
        if csStat:
            cstmScr.set_active(False)

        self.builder.get_object("btn_importSettingsOK").set_sensitive(not status and somethingON)

    def _findProjectInArchive(self, zf):
        trials = [f for f in zf.namelist() if 'ptxprint.cfg' in f and 'shared' in f]
        respath = None
        if len(trials) > 1:
            for t in trials:
                with zf.open(t) as inf:
                    for l in inf.readlines():
                        s = l.decode("utf-8")
                        if s.lstrip().startswith("ifdiglot"):
                            if s.rstrip().endswith("True"):
                                # this is our answer
                                respath = t
                                break
        if respath is None:
            if len(trials) == 1:
                respath = trials[0]
            else:
                respath = None
        if respath is not None:
            res = os.path.dirname(respath)
        else:
            res = None
        return res

    def onImportClicked(self, btn_importPDF):
        dialog = self.builder.get_object("dlg_importSettings")
        # Default "Everything" to True when no category has been explicitly selected
        # (covers first-run and any state where the OK button would be disabled anyway).
        if not any(self.get(f"c_imp{c}", False) for c in ['Pictures', 'Layout', 'FontsScript', 'Styles', 'Other', 'Everything']):
            self.set("c_impEverything", True)
        self.setImportButtonOKsensitivity(None)
        self.set("ecb_targetProject", self.project.prjid)
        self.set("ecb_targetConfig", self.cfgid)
        response = dialog.run()
        try:
            if response == Gtk.ResponseType.OK:
                zipinf = None
                prefix = None
                if self.get("r_impSource") == "pdf":
                    fname = str(getattr(self, "impSourcePDF", None))
                    try:
                        if fname.lower().endswith(".pdf") and os.path.exists(fname):
                            confstream = getPDFconfig(fname)
                            zipinf = BytesIO(confstream)
                            zipdata = ZipFile(zipinf, compression=ZIP_DEFLATED)
                        elif os.path.exists(fname):
                            zipdata = ZipFile(fname)
                            prefix = self._findProjectInArchive(zipdata)
                        else:
                            zipdata = None
                    except (BadZipFile, TypeError, ValueError) as e:     # e.g. a PDF without PTXprint settings in it
                        self.doError(_("No PTXprint settings could be read from {}").format(fname), secondary=str(e))
                        zipdata = None
                elif self.get("fcb_impProject"):
                    impprj = self._getProject("fcb_impProject")
                    dpath = os.path.join(impprj.srcPath(self.get("ecb_impConfig", "Default")))
                    zipdata = UnzipDir(dpath)
                else:
                    zipdata = None
                statMsg = None
                if zipdata is not None:
                    if self.get("r_impTarget") == "folder":
                        outdir = str(getattr(self, "impTargetFolder", None))
                        if outdir is not None:
                            os.makedirs(outdir, exist_ok=True)
                            zipdata.extractall(outdir)
                            statMsg = _("Exported Settings to: {}").format(outdir)
                        else:
                            statMsg = _("Undefined target folder. Could not export settings!")
                    elif self._getProject('ecb_targetProject') is None:
                        # A typed name that matches no project used to crash in importConfig (tgtPrj.guid)
                        statMsg = None
                        self.doStatus(_("There is no project called '{}', so nothing was imported.").format(
                                        self.get('ecb_targetProject')), warning=True)
                    else:
                        tp = self._getProject('ecb_targetProject')
                        tc = self.get('ecb_targetConfig',  None)
                        self.importConfig(zipdata, prefix=prefix, tgtPrj=tp, tgtCfg=tc)
                        if tp.prjid == self.project.prjid:
                            self.updateAllConfigLists()
                        self.setPrjConfig(tp.prjid, tp.guid, tc)
                        # Importing into the current config doesn't reload it, and the import's own changes
                        # (e.g. ticking Ornamental Decorations) skip their handlers, so refresh what they'd do
                        for f, g, key, d in _collapsibleSections:
                            self.sensiVisible(key)
                            self._updateSectionVisibility(key)
                        self.colorTabs()
                        statMsg = _("Imported Settings into: {}::{}").format(tp.prjid, tc)
                    zipdata.close()
                if zipinf is not None:
                    zipinf.close()
                if self.get("c_impPictures") or self.get("c_impEverything"):  # MH - FIX ME!
                    self.updatePicList()
                self.onRefreshViewerTextClicked(None)
                if statMsg is not None:
                    self.doStatus(statMsg)
        finally:
            dialog.hide()       # even if what OK does failed

    def onResetCurrentConfigClicked(self, btn):
        self.resetToInitValues(updatebklist=False)

    def onSelectPDForZIPfileToImport(self, btn_importPDF):
        pdfORzipFile = self.fileChooser(_("Select a PDF (or ZIP archive) to import the settings from"),
                filters = {"PDF/ZIP files": {"patterns": ["*.pdf", "*.zip"], "mime": "application/pdf", "default": True}},
                multiple = False, basedir=os.path.join(self.project.printPath(self.cfgid), ".."))

        if pdfORzipFile == None or not len(pdfORzipFile) or str(pdfORzipFile[0]) == "None":
            self.set("r_impSource", "config")
            setattr(self, "impSourcePDF", None)
            btn_importPDF.set_tooltip_text("")
            self.set("lb_impSource_pdf", "")
            return

        zipdata = getPDFconfig(pdfORzipFile[0])
        if zipdata is None:
            self.doError(_("PDF/ZIP Import Layout Error"), 
                    secondary=_("Cannot find any settings to import from the selected file.\n\n") + \
                            _("If importing from a PDF (created with PTXprint version 2.3 or later) check ") + \
                            _("if it was created with 'Include Layout Settings Within PDF' option enabled."))
            return

        self.set("r_impSource", "pdf")
        setattr(self, "impSourcePDF", pdfORzipFile[0])
        btn_importPDF.set_tooltip_text(str(pdfORzipFile[0]))
        self.set("lb_impSource_pdf", pdfre.sub(r"\1", str(pdfORzipFile[0])))

        self.setImportButtonOKsensitivity(None)

    def onFrontPDFsClicked(self, btn_selectFrontPDFs):
        self._onPDFClicked(_("Select one or more PDF(s) for FRONT matter"), False, 
                self.project.path, "inclFrontMatter", "FrontPDFs", btn_selectFrontPDFs)

    def onBackPDFsClicked(self, btn_selectBackPDFs):
        self._onPDFClicked(_("Select one or more PDF(s) for BACK matter"), False, 
                self.project.path, "inclBackMatter", "BackPDFs", btn_selectBackPDFs)

    def onWatermarkPDFclicked(self, btn_selectWatermarkPDF):
        self._onPDFClicked(_("Select Watermark PDF file"), True,
                os.path.join(pycodedir(), "PDFassets", "watermarks"),
                "applyWatermark", "watermarks", btn_selectWatermarkPDF)

    def onPageBorderPDFclicked(self, btn_selectPageBorderPDF):
        self._onPDFClicked(_("Select Page Border PDF file"), True,
                os.path.join(pycodedir(), "PDFassets", "border-art"),
                "inclPageBorder", "pageborder", btn_selectPageBorderPDF)

    def onSectionHeaderPDFclicked(self, btn_selectSectionHeaderPDF):
        self._onPDFClicked(_("Select Section Header PDF file"), True,
                os.path.join(pycodedir(), "PDFassets", "border-art"),
                "inclSectionHeader", "sectionheader", btn_selectSectionHeaderPDF)

    def onEndOfBookPDFclicked(self, btn_selectEndOfBookPDF):
        self._onPDFClicked(_("Select End of Book PDF file"), True,
                os.path.join(pycodedir(), "PDFassets", "border-art"),
                "inclEndOfBook", "endofbook", btn_selectEndOfBookPDF)

    def onVerseDecoratorPDFclicked(self, btn_selectVerseDecoratorPDF):
        self._onPDFClicked(_("Select Verse Decorator PDF file"), True,
                os.path.join(pycodedir(), "PDFassets", "border-art"),
                "inclVerseDecorator", "versedecorator", btn_selectVerseDecoratorPDF)


    def onSelectDiffPDFclicked(self, btn_selectDiffPDF):
        self._onPDFClicked(_("Select a PDF file to compare with"), True,
                os.path.join(self.project.printPath(None)), "diffPDF", "diffPDF", btn_selectDiffPDF, False)
        if self.get("lb_diffPDF") == "":
            self.set("lb_diffPDF", _("Previous PDF (_1)"))
            self.makeLabelBold("l_selectDiffPDF", False)
        else:
            self.makeLabelBold("l_selectDiffPDF", True)

    def checkDiffPDF(self, announce=False):
        """ The PDF to compare with is either a file the user chose or, when there is none, the previous
            output (_1). Old configs can hold anything in there (the text of a tooltip, a file that has since
            gone, a path from another computer), and then nothing gets compared. So keep a file that exists
            and otherwise go back to the previous PDF. Returns True if something unusable was reset. """
        x = self.get("btn_selectDiffPDF")
        if x is not None and len(x.strip()) and os.path.isfile(x) and x.lower().endswith(".pdf"):
            self.diffPDF = Path(x, self)        # so that it is saved with the config again
            self.makeLabelBold("l_selectDiffPDF", True)
            self.set("lb_diffPDF", pdfre.sub(r"\1", x))
            return False
        stale = x is not None and len(x.strip()) > 0
        self.set("btn_selectDiffPDF", None)
        self.diffPDF = None
        self.makeLabelBold("l_selectDiffPDF", False)
        self.set("lb_diffPDF", _("Previous PDF (_1)"))
        if stale:
            logger.debug(f"Reset the PDF to compare with, which was: {x}")
            if announce:
                self.doStatus(_("The PDF to compare with was not found, so the previous PDF (_1) will be used"))
        return stale

    def makeLabelBold(self, lbl, bold=True):
        lb = self.builder.get_object(lbl)
        ctxt = lb.get_style_context()
        if not bold:
            ctxt.remove_class("changed")
        else:
            ctxt.add_class("changed")

    def resetComparePDFfileToPrevious(self, btn, foo):
        self.makeLabelBold("l_selectDiffPDF", False)
        self.set("btn_selectDiffPDF", None)
        self.set("lb_diffPDF", _("Previous PDF (_1)"))

    def ontv_sizeallocate(self, atv, dummy):
        b = atv.get_buffer()
        it = b.get_iter_at_offset(-1)
        atv.scroll_to_iter(it, 0, False, 0, 0)

    def fileChooser(self, title, filters=None, multiple=True, folder=False,
                    save=False, basedir=None, defaultSaveName=None, preview=None):
        if folder:
            action = Gtk.FileChooserAction.SELECT_FOLDER
            btnlabel = "Select"
        elif save:
            action = Gtk.FileChooserAction.SAVE
            btnlabel = "Create"
        else:
            action = Gtk.FileChooserAction.OPEN
            btnlabel = Gtk.STOCK_OPEN

        dialog = Gtk.FileChooserDialog(title, None,
            (action),
            (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            (btnlabel), Gtk.ResponseType.OK))
        dialog.set_default_size(400, 300)
        dialog.set_select_multiple(multiple)
        if basedir:
            dialog.set_current_folder(str(basedir))
        if save:
            dialog.set_do_overwrite_confirmation(True)
            if defaultSaveName is None:
                dialog.set_current_name("XYZptxPrintArchive.zip")
            else:
                dialog.set_current_name(defaultSaveName)
        if preview is not None:
            preview_image = Gtk.Image()
            def dopreview(dialog):
                pixbuf = preview(dialog)
                dialog.set_preview_widget_active(pixbuf is not None)
                if pixbuf is not None:
                    preview_image.set_from_pixbuf(pixbuf)
            dialog.connect("update-preview", dopreview)
            dialog.set_preview_widget(preview_image)
        if filters != None:
            # filters = {"PDF files": {"pattern": "*.pdf", "mime": "application/pdf"}}
            for k, f in filters.items():
                filter_in = Gtk.FileFilter()
                filter_in.set_name(k)
                deffilter = False
                for t, v in f.items():
                    if t == "pattern":
                        filter_in.add_pattern(v)
                    elif t == "patterns":
                        for p in ([v] if isinstance(v, str) else v):     # a string would go in a letter at a time
                            filter_in.add_pattern(p)
                    elif t == "mime":
                        filter_in.add_mime_type(v)
                    elif t == "default":
                        deffilter = True
                dialog.add_filter(filter_in)
                if deffilter:
                    dialog.set_filter(filter_in)

        response = dialog.run()
        fcFilepath = None
        if response == Gtk.ResponseType.OK:
            if folder or save:
                fcFilepath = [Path(dialog.get_filename()+"/")]
            else:
                fcFilepath = [Path(x) for x in dialog.get_filenames()]
        dialog.destroy()
        return fcFilepath

    def changeBtnLabel(self, w, lbl):
        b = self.builder.get_object(w)
        b.set_visible(False)
        b.set_label(lbl)
        b.set_visible(True)
        
    def onimpProjectChanged(self, btn):
        self.set("r_impSource", "config")
        self.updateimpProjectConfigList()
        self.setImportButtonOKsensitivity(None)
        
    def onimpConfigChanged(self, btn):
        self.set("r_impSource", "config")
        self.setImportButtonOKsensitivity(None)
        
    def ontgtProjectChanged(self, btn):
        self.set("r_impTarget", "prjcfg")
        self.updatetgtProjectConfigList()
        self.setImportButtonOKsensitivity(None)
        
    def ontgtConfigChanged(self, btn):
        self.set("r_impTarget", "prjcfg")
        self.setImportButtonOKsensitivity(None)
        
    def onCoverFrontBackClicked(self, w):
        status = self.get("c_oth_FrontMatter") or self.get("c_oth_Cover")
        self.builder.get_object("c_oth_OverwriteFrtMatter").set_sensitive(status)
        if not status:
            self.set("c_oth_OverwriteFrtMatter", False)
        
    def onGenerateHyphenationListClicked(self, btn):
        scrsnpt = self.getScriptSnippet()
        # Show dialog with various options
        dialog = self.builder.get_object("dlg_createHyphenList")
        self.set("l_createHyphenList_booklist", " ".join(self.getBooks(errors=True)))
        sylbrk = scrsnpt.isSyllableBreaking(self)
        if not sylbrk:
            self.set("c_addSyllableBasedHyphens", False)
        self.builder.get_object("c_addSyllableBasedHyphens").set_sensitive(sylbrk)
        response = dialog.run()
        try:
            if response == Gtk.ResponseType.OK:
                prjdir = self.project.path
                self.hyphenation = Hyphenation.fromPTXFile(self, self.project.prjid, prjdir,
                                                inbooks=self.get("c_hyphenLimitBooks"),
                                                addsyls=self.get("c_addSyllableBasedHyphens"),
                                                strict=self.get("c_hyphenApprovedWords"),
                                                hyphen="\u2011" if self.get('c_nonBreakingHyphens') else "\u2010",
                                                minaffix=int(self.get('s_hyphMinprefix')),
                                                minword=int(self.get("s_hyphMinWord")),
                                                minblock=int(self.get("s_hyphMinBlock")))
                self.doError(self.hyphenation.m1, secondary=self.hyphenation.m2)
        finally:
            dialog.hide()       # even if what OK does failed

    def onHyphenateClicked(self, w1):
        if self.loadingConfig:
            return
        w2 = "c_letterSpacing"
        if self.get(w2) and self.get(Gtk.Buildable.get_name(w1)):
            self.set(w2, False)
            self.highlightwidget(w2)
            self.doStatus(_("The Between Letters Spacing Adjustments have been disabled due to Hyphenate being enabled."))

    def onFindMissingCharsClicked(self, btn_findMissingChars):
        missing = super(GtkViewModel, self).onFindMissingCharsClicked(btn_findMissingChars)
        missingcodes = " ".join(repr(c.encode('raw_unicode_escape'))[2:-1].replace("\\\\","\\") for c in missing)
        self.builder.get_object("t_missingChars").set_tooltip_text(missingcodes)
        if len(missing):
            self.set("c_useFallbackFont", True)
        else:
            self.set("c_useFallbackFont", False)
            self.doError(_("FYI: The Regular font already supports all the characters in the text."),
                    _("A fallback font is not required so\nthe 'Use Fallback Font' option will be disabled."))
        self.sensiVisible("c_useFallbackFont")
        
    def msgQuestion(self, title, question, default=False):
        win = getattr(self.mainapp, "win", None)
        if win and not isinstance(win, Gtk.Window):
            win = win.get_toplevel() if hasattr(win, "get_toplevel") else None
        dialog = Gtk.MessageDialog(parent=win, flags=Gtk.DialogFlags.MODAL, type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.YES_NO, message_format=title)
        dialog.format_secondary_text(question)
        response = dialog.run()
        dialog.destroy()
        return True if response == Gtk.ResponseType.YES else False

    def msgInfo(self, title, text="", markup=False):
        """ Show the user something to read, and wait until they close it. With markup, text
            is Pango markup """
        win = getattr(self.mainapp, "win", None)
        if win and not isinstance(win, Gtk.Window):
            win = win.get_toplevel() if hasattr(win, "get_toplevel") else None
        dialog = Gtk.MessageDialog(parent=win, flags=Gtk.DialogFlags.MODAL, type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, message_format=title)
        if text and markup:
            dialog.format_secondary_markup(text)
        elif text:
            dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()

    def onOpenOutputFolderclicked(self, w):
        startfile(self.project.printPath(None))

    def onOpenFolderClicked(self, btn, *argv):
        p = re.search(r'(?<=href=\")[^<>]+(?=\")',btn.get_label())
        startfile(p[0])

    def finished(self, passed=True):
        GLib.idle_add(lambda: self._incrementProgress(val=0.))
        if not passed and self.showPDFmode == "preview":
            self.pdf_viewer.loadnshow(None)
        GLib.idle_add(self._setStaleIndicator, not passed)
        # TO DO: enable/disable the Permission Letter button
        if getattr(self, 'printerTab', None) is not None:
            GLib.idle_add(self.printerTab.refreshPageCount)

    def _setStaleIndicator(self, stale):
        w = self.builder.get_object("bx_statusMsgBar")
        if w is not None:
            sc = w.get_style_context()
            if stale:
                sc.add_class("highlighted")
            else:
                sc.remove_class("highlighted")

    def _setPrvReportStatus(self, summary, detail, severity):
        prv = self.builder.get_object("btn_prvReport")
        if prv is None:
            return
        sc = prv.get_style_context()
        sc.remove_class("report-warn")
        sc.remove_class("report-error")
        if severity == "error":
            sc.add_class("report-error")
        elif severity == "warn":
            sc.add_class("report-warn")
        parts = [t for t in [summary, detail] if t]
        if len(parts) == 2 and parts[0] == parts[1]:
            parts = parts[:1]
        tooltip = "\n".join(parts) or _("Display a report on the current layout.")
        prv.set_tooltip_text(tooltip)
        img = self.builder.get_object("icon_prvReport")
        if img is not None:
            img.set_tooltip_text(tooltip)

    def _incrementProgress(self, val=None):
        wid = self.builder.get_object("t_find")
        if val is None:
            val = wid.get_progress_fraction()
            val = 0.10 if val < 0.1 else (1. + 19 * val) / 20
        wid.set_progress_fraction(val)

    def incrementProgress(self, inproc=False, stage="pr", run=0):
        GLib.idle_add(self._incrementProgress)
        currMsg = self.builder.get_object("t_find").get_placeholder_text()
        if stage == 'lo' and run > 0:
            msg = _("Redoing layout {run}...").format(run=run)
        elif stage is None:
            msg = ""
        else:
            msg = _progress[stage]
        GLib.idle_add(lambda: self.builder.get_object("t_find").set_placeholder_text(msg))
        if inproc:
            self._incrementProgress()
            i = 0
            while i < 10 and (Gtk.events_pending()):
                i += 1
                Gtk.main_iteration_do(False)

    def onIdle(self, fn, *args, **kwargs):
        if len(kwargs):
            partialfn = partial(fn, **kwargs)
        else:
            partialfn = fn
        GLib.idle_add(partialfn, *args)

    def showLogFile(self):
        mpgnum = self.notebooks['Main'].index("tb_Viewer")
        self.builder.get_object("nbk_Main").set_current_page(mpgnum)
        vpgnum = self.notebooks['Viewer'].index("tb_XeTeXlog")
        self.builder.get_object("nbk_Viewer").set_current_page(vpgnum)

    def onBorderClicked(self, btn):
        if self.loadingConfig:
            return
        self.onSimpleClicked(btn)
        self.sensiVisible("c_useOrnaments")
        self._updateSectionVisibility("c_useOrnaments")
        self.colorTabs()
        self.setPublishableTextBorder()

    def onOpenTextBorderDialog(self, btn, *a):
        # Open the Border dialog for \textborder directly (users rely on this shortcut).
        # setPublishableTextBorder() selects textborder in the style editor, which sets its marker.
        self.setPublishableTextBorder()
        if self.styleEditor.marker == "textborder":
            self.styleEditor.onSBborderClicked()
        else:
            self.onEditStyleClicked(btn)    # fallback: show the style on the Styles tab
        return True     # handled: don't try to open the link's uri

    def setPublishableTextBorder(self):
        x = "" if self.get("c_useOrnaments") and self.get("c_inclPageBorder") \
              and self.get("r_border_text") else "non"
        try:
            self.styleEditor.selectMarker("textborder")
            self.styleEditor.setval("textborder", "TextProperties", "{}publishable verse".format(x))
            self.set("c_styTextProperties", False if x == "non" else True)
        except KeyError:
            return

    def onSectHeadingsBorderClicked(self, btn):
        if self.loadingConfig:
            return
        self.onSimpleClicked(btn)
        self.sensiVisible("c_useOrnaments")
        self._updateSectionVisibility("c_useOrnaments")
        self.colorTabs()
        self.setPublishableSectionBorder()

    def setPublishableSectionBorder(self):
        x = "" if self.get("c_useOrnaments") and self.get("c_inclSectionHeader") \
              and self.get("r_sectHead_dynamic") else "non"
        try:
            self.styleEditor.selectMarker("cat:headingsbox|esb")
            self.styleEditor.setval("cat:headingsbox|esb", "TextProperties", "{}publishable verse".format(x))
            self.set("c_styTextProperties", False if x == "non" else True)
        except KeyError:
            return

    def onBookTitleClicked(self, btn):
        if self.loadingConfig:
            return
        self.onSimpleClicked(btn)
        self.sensiVisible("c_useOrnaments")
        self._updateSectionVisibility("c_useOrnaments")
        self.colorTabs()
        self.setPublishableTitleBorder()

    def setPublishableTitleBorder(self):
        x = "" if self.get("c_useOrnaments") and self.get("c_inclTitleBorders") else "non"
        try:
            self.styleEditor.selectMarker("cat:titlebox|esb")
            self.styleEditor.setval("cat:titlebox|esb", "TextProperties", "{}publishable verse".format(x))
            self.set("c_styTextProperties", False if x == "non" else True)
        except KeyError:
            return

    def _setupCollapsibleSections(self):
        for frame_id, grid_id, key, desc in _collapsibleSections:
            frame = self.builder.get_object(frame_id)
            grid = self.builder.get_object(grid_id)
            if desc is not None:
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                box.set_visible(True)
                lbl = Gtk.Label(label=desc)
                lbl.set_halign(Gtk.Align.START)
                lbl.set_margin_start(7)
                lbl.set_margin_top(4)
                lbl.set_margin_bottom(6)
                lbl.set_visible(True)
                self._section_desc_labels[key] = lbl
                frame.remove(grid)
                box.pack_start(lbl, False, False, 0)
                box.pack_start(grid, False, False, 0)
                frame.add(box)
            grid.set_no_show_all(True)  # prevent show_all() from making grid visible
            checked = bool(self.get(key))
            grid.set_visible(checked)
            if desc is not None:
                self._section_desc_labels[key].set_visible(not checked)

    def _updateSectionVisibility(self, key):
        if not hasattr(self, '_section_desc_labels'):
            return
        grid_ids = {k: g for f, g, k, d in _collapsibleSections}
        if (grid_id := grid_ids.get(key)) is None:
            return
        checked = bool(self.get(key))
        self.builder.get_object(grid_id).set_visible(checked)
        if key in self._section_desc_labels:
            self._section_desc_labels[key].set_visible(not checked)

    def onCollapsibleSectionClicked(self, btn):
        self._updateSectionVisibility(Gtk.Buildable.get_name(btn))

    def onTabsClicked(self, btn):
        self.onSimpleClicked(btn)
        self.sensiVisible("c_thumbtabs")
        self._updateSectionVisibility("c_thumbtabs")
        self.colorTabs()
        self.onNumTabsChanged()
        self.updateThumbTextChoice()

    def updateThumbTextChoice(self):
        # Thumb tab text: \toc3 can only be used if the ToC includes \toc3. When the ToC is on without
        # it, use \zthumbtab and grey out the choice. (onTabsClicked and onTocClicked used to disagree.)
        noToc3 = self.get("c_autoToC") and not self.get("c_usetoc3")
        if noToc3 and self.get("c_thumbtabs"):
            self.set("r_thumbText", "zthumbtab")
        for w in ("r_thumbText_toc3", "r_thumbText_zthumbtab"):
            self.builder.get_object(w).set_sensitive(not noToc3)

    def onNumTabsChanged(self, *a):
        if not super().onNumTabsChanged(*a):
            return
        if self.get("c_thumbtabs"):
            self.updateThumbLines()
            self.onThumbColorChange()
        self.tabsHorizVert()
            
    def tabsHorizVert(self):
        if self.get("c_thumbtabs"):
            self.builder.get_object("l_thumbVerticalL").set_visible(self.get("c_thumbrotate") and not self.get("c_tabsOddOnly"))
            self.builder.get_object("l_thumbVerticalR").set_visible(self.get("c_thumbrotate"))
            self.builder.get_object("l_thumbHorizontalL").set_visible(not self.get("c_thumbrotate") and not self.get("c_tabsOddOnly"))
            self.builder.get_object("l_thumbHorizontalR").set_visible(not self.get("c_thumbrotate"))
        else:
            for w in ["l_thumbHorizontalL", "l_thumbVerticalL", "l_thumbHorizontalR", "l_thumbVerticalR"]:
                self.builder.get_object(w).set_visible(False)
                
    def onThumbColorChange(self, *a):
        def coltohex(s):
            vals = s[s.find("(")+1:-1].split(",")
            h = "#"+"".join("{:02x}".format(int(x)) for x in vals)
            return h
        bcol = coltohex(self.get("col_thumbback"))
        self.set("l_thumbbackValue", bcol)
        tabstyle = "zthumbtab" if self.get("r_thumbText") == "zthumbtab" else "toc3"
        colval = self.styleEditor.getval(tabstyle, "color", includebase=True)
        fcol = coltohex(textocol(colval))
        bold = "bold" if self.styleEditor.getval(tabstyle, "bold", includebase=True) else "normal"
        ital = "italic" if self.styleEditor.getval(tabstyle, "italic", includebase=True) else "normal"
        markup = '<span background="{}" foreground="{}" font-weight="{}" font-style="{}">  {{}}  </span>'.format(bcol, fcol, bold, ital)
        # print(f"{colval=}  {markup=}")
        for w in ("VerticalL", "VerticalR", "HorizontalL", "HorizontalR"):
            wid = self.builder.get_object("l_thumb"+w)
            wid.set_text(markup.format(w[:-1]))
            wid.set_use_markup(True)
        self.changed()

    def onRotateTabsChanged(self, *a):
        orientation = self.get("fcb_rotateTabs")
        self.builder.get_object("l_thumbVerticalL").set_angle(_vertical_thumb[orientation][0])
        self.builder.get_object("l_thumbVerticalR").set_angle(_vertical_thumb[orientation][1])

    def onPLsizeChanged(self, *a):
        self.onSizeChanged("pl")
        
    def onSBsizeChanged(self, *a):
        self.onSizeChanged("sb")
        
    def onSizeChanged(self, plsb):
        size = self.get("fcb_{}Size".format(plsb))
        wids = ["l_{}Horiz".format(plsb), "fcb_{}Horiz".format(plsb)]
        # if size in ["col", "span"]:
        self._updatePgPosOptions(size, plsb)
        if size == "span":
            for w in wids:
                self.builder.get_object("fcb_{}Horiz".format(plsb)).set_active_id("-")
                self.builder.get_object(w).set_sensitive(False)
        else:
            for w in wids:
                if size == "col":
                    self.builder.get_object("fcb_{}Horiz".format(plsb)).set_active_id("l")
                self.builder.get_object(w).set_sensitive(True)

    def onPLpgPosChanged(self, *a):
        self.onPgPosChanged("pl")
        
    def onSBpgPosChanged(self, *a):
        self.onPgPosChanged("sb")
        
    def onPgPosChanged(self, plsb):
        pgpos = self.get("fcb_{}PgPos".format(plsb))
        wids = ["l_{}OffsetNum".format(plsb), "s_{}Lines".format(plsb)]
        if pgpos in ["p", "c"]:
            for w in wids:
                self.builder.get_object(w).set_sensitive(True)
            if pgpos == "p":
                self.builder.get_object("l_{}OffsetNum".format(plsb)).set_label("Number of\nparagraphs:")
                self.set("s_{}Lines".format(plsb), int(float(self.get("s_{}Lines".format(plsb)))))
                self.builder.get_object("s_{}Lines".format(plsb)).set_digits(0)
                self.builder.get_object("s_{}Lines".format(plsb)).set_increments(1.00, 2)  # Climb rate 1.00, step increment 2
            else:
                self.builder.get_object("l_{}OffsetNum".format(plsb)).set_label("Number of\nlines:")
                self.builder.get_object("s_{}Lines".format(plsb)).set_digits(2)
                self.builder.get_object("s_{}Lines".format(plsb)).set_increments(0.10, 1)  # Climb rate 0.10, step increment 1
        else:
            for w in wids:
                self.builder.get_object(w).set_sensitive(False)
        self._updateHorizOptions(self.get("fcb_{}Size".format(plsb)), self.get("fcb_{}PgPos".format(plsb)), plsb)

    def _updatePgPosOptions(self, size, plsb):
        lsp = self.builder.get_object("ls_{}PgPos".format(plsb))
        fcb = self.builder.get_object("fcb_{}PgPos".format(plsb))
        lsp.clear()
        if size in ["page", "full"]:
            # Note: "Fill" is only applicable if in a Sidebar (but not in a normal picture)
            options = ["Top", "Center", "Bottom"] if plsb == 'pl' else ["Top", "Center", "Fill", "Bottom"]
            for posn in options:
                lsp.append([posn, "{}{}".format(size[:1].upper(), posn[:1].lower())])
            fcb.set_active(1)
        elif size == "span":
            for posn in ["Top", "Bottom", "Below Notes"]:
                lsp.append([posn, _pgpos[posn]])
            fcb.set_active(0)
        else: # size == "col"
            for posn in _pgpos.keys():
                if posn != "Below Notes":
                    lsp.append([posn, _pgpos[posn]])
            fcb.set_active(0)
        self._updateHorizOptions(size, self.get("fcb_{}PgPos".format(plsb)), plsb)
 
    def _updateHorizOptions(self, size, pgpos, plsb):
        lsp = self.builder.get_object("ls_{}Horiz".format(plsb))
        fcb = self.builder.get_object("fcb_{}Horiz".format(plsb))
        initVal = self.get("fcb_{}Horiz".format(plsb))
        valid = ""
        lsp.clear()
        for horiz in ["Left", "Center", "Right", "Inner", "Outer", "-"]:
            if horiz == "Center" and \
               size not in ["page", "full"] and \
               pgpos not in ["h", "p"]:
               if initVal == "Center":
                    fcb.set_active(0)
               continue
            else:
                valid += _horiz[horiz]
                lsp.append([horiz, _horiz[horiz]])
        if initVal is not None:
            if initVal in valid:
                self.set("fcb_{}Horiz".format(plsb), initVal)
            else:
                fcb.set_active(0)
 
    def onPLrowActivated(self, *a):
        self.set("nbk_PicList", 1)

    def onScrSettingsClicked(self, btn):
        script = self.get("fcb_script")
        gclass = getattr(scriptsnippets, script.lower(), None)
        if gclass is None or gclass.dialogstruct is None:
            return
        d = MiniDialog(self, gclass.dialogstruct, _("{script} Script Settings").format(script=script))
        response = d.run()
        d.destroy()
        
    def onstyTextPropertiesClicked(self, btn):
        self.onSimpleClicked(btn)
        self.styleEditor.item_changed(btn, "_publishable")
        return

    def onFontStyclicked(self, btn):
        if self.getFontNameFace("bl_font_styFontName"): #, noStyles=True)
            self.styleEditor.item_changed(btn, "font")
        
    def onColophonClicked(self, btn):
        self.onSimpleClicked(btn)
        self._updateSectionVisibility("c_colophon")
        if self.get("c_colophon") and self.get("txbf_colophon") == "":
            self.localizeDefColophon()

    def onColophonResetClicked(self, btn):
        self.localizeDefColophon()
        
    def localizeDefColophon(self):
        ct = _defaultDigColophon if self.get("c_diglot") else _defaultColophon
        clang = uiLangCode(self.lang, _availableColophons)
        if clang is not None:
            ct = re.sub(r'\\zimagecopyrights', r'\\zimagecopyrights' + clang, ct)
        self.set("txbf_colophon", ct)

    def onResetCopyrightClicked(self, btn):
        self.fillCopyrightDetails()

    def autoCorrectTidyUp(self, t):
        t = re.sub("</?p>", "", t)
        t = re.sub(r"\([cC]\)", "\u00a9", t)
        t = re.sub(r"\([rR]\)", "\u00ae", t)
        t = re.sub(r"\([tT][mM]\)", "\u2122", t)
        return t

    def fillCopyrightDetails(self):
        pts = self._getPtSettings()
        if pts is not None:
            t = pts.get('Copyright', "")
            if len(t):
                self.set("txbf_copyright", self.autoCorrectTidyUp(t))
            else:
                self.doStatus(_("No copyright statement found in Paratext settings!"), warning=True)
        else:
            self.doStatus(_("Paratext settings not found!"), warning=True)

    def copyrightTextBufferChanged(self, btn, x):
        orig = self.get("txbf_copyright", "")
        new = self.autoCorrectTidyUp(orig)
        if new != orig:
            self.set("txbf_copyright", new)
            self.changed()
        
    def onCopyrightStatementChanged(self, btn):
        btname = Gtk.Buildable.get_name(btn)
        w = self.builder.get_object(btname)
        orig = w.get_text()
        new = self.autoCorrectTidyUp(orig)
        if btname == 't_plCreditText' and len(new) == 3:
            if self.get('c_sensitive'):
                new = re.sub(r"(?i)dcc", "\u00a9 DCC", new)
            else:
                new = re.sub(r"(?i)dcc", "\u00a9 David C Cook", new)
        if new != orig:
            w.set_text(new)
            self.changed()
        
    def onAdvancedNotebookChanged(self, nb, page, page_num):
        btn = self.builder.get_object("btn_texpertFilter")
        if btn is None:
            return
        is_other = page_num == 1
        btn.set_sensitive(is_other)
        if not is_other and btn.get_active():
            btn.set_active(False)  # restores all expanders via onTexpertFilter

    def onTexpertFilter(self, btn):
        active = btn.get_active()
        changed_groups = set()
        for k, opt, wname in TeXpert.opts():
            is_changed = wname in self.initValues and self.get(wname) != self.initValues[wname]
            suffix = wname[wname.index("_")+1:]
            ctrl = self.builder.get_object(wname)
            lbl  = self.builder.get_object("l_" + suffix)
            if active:
                if is_changed:
                    changed_groups.add(opt.group)
                if ctrl: ctrl.set_visible(is_changed)
                if lbl:  lbl.set_visible(is_changed)
            else:
                if ctrl: ctrl.set_visible(True)
                if lbl:  lbl.set_visible(True)
        for grp in ('LAY', 'CVS', 'BDY', 'FNT', 'NTS', 'DIG', 'PIC', 'PDF', 'PRV', 'OTH'):
            ex = self.builder.get_object("ex_texpert" + grp)
            if ex is None:
                continue
            if active:
                ex.set_visible(grp in changed_groups)
                ex.set_expanded(grp in changed_groups)
            else:
                ex.set_visible(True)
                ex.set_expanded(False)

    def onEditMarkerChanged(self, mkrw):
        # people type the marker with its backslash; and milestone markers have - in them
        m = mkrw.get_text().strip().lstrip("\\")
        t = self.get("t_styName")
        self.set("t_styName", re.sub(r"^\S*\s+-(?=\s)", lambda x: m + " -", t), mod=False)

    def onAnchorRefChanged(self, t_plAnchor, foo): # called on "focus-out-event"
        # Ensure that the anchor ref only uses . (and not :) as the ch.vs separator and that _bk_ is upperCASE
        a = self.get('t_plAnchor')
        a = a[:4].upper() + re.sub(r'(\d+):(\d+)', r'\1.\2', a[4:])
        # Make sure there are no spaces after the _bk_ code (easy to paste in a \k "Phrase with spaces:"\k*
        #                                                   which gets converted to k.Phrasewithspaces:
        a = a[:5] + re.sub(' ', '', a[5:])
        a = re.sub(r'\\\+?[a-z0-9\-]+\*? ', '', a)
        self.set("t_plAnchor", a)

    def resetParam(self, btn, foo):
        w = btn.get_child() if isinstance(btn, Gtk.Bin) else btn     # an event box round the label, or the label
        label = Gtk.Buildable.get_name(w)
        self.styleEditor.resetParam(label)
        self.changed()

    def resetLabel(self, btn, foo):
        lb = btn.get_child()
        ctxt = lb.get_style_context()
        if not ctxt.has_class("changed"):
            return
        label = Gtk.Buildable.get_name(lb)
        (pref, name) = label.split("_")
        ctrl = "s_"+name
        w = self.builder.get_object(ctrl)
        if not w.get_sensitive():
            return
        if ctrl in self.initValues:
            self.set(ctrl, self.initValues[ctrl])

    def changeLabel(self, ctrl, lb):
        if lb is None:
            (pref, name) = ctrl.split("_")
            lb = self.builder.get_object("l_"+name)
        if lb is None or ctrl not in self.initValues:
            return
        v = self.get(ctrl)
        logger.debug(f"{ctrl} changed to {v}, default is {self.initValues[ctrl]}")
        ctxt = lb.get_style_context()
        if v == self.initValues[ctrl]:
            ctxt.remove_class("changed")
        else:
            ctxt.add_class("changed")
        self.changed()

    def labelledChanged(self, widg, *a):
        ctrl = Gtk.Buildable.get_name(widg)
        logger.debug(f"{ctrl} changed")
        self.changeLabel(ctrl, None)

    def buttonChanged(self, widg, *a):
        ctrl = Gtk.Buildable.get_name(widg)
        lbl = widg.get_child()
        self.changeLabel(ctrl, lbl)

    def viewerValChanged(self, widg, *a):
        self.labelledChanged(widg, *a)
        if self.pdf_viewer is not None:
            self.pdf_viewer.settingsChanged()
            self.pdf_viewer.show_pdf()

    def adjustGridSettings(self, btn, foo=None):      # foo: the event, from button-release-event
        dialog = self.builder.get_object("dlg_gridSettings")
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            self.showGridClicked(None)
        elif response == Gtk.ResponseType.CANCEL:
            pass
        dialog.hide()

    def onRefreshGridDefaults(self, btn):
        self.set("fcb_gridUnits", "cm")
        self.set("s_gridMinorDivisions", "5")
        self.set("fcb_gridOffset", "page")
        self.set("s_gridMajorThick", "0.2")
        self.set("col_gridMajor", "rgb(204,0,0)")
        self.set("s_gridMinorThick", "0.2")
        self.set("col_gridMinor", "rgb(98,160,234)")

    def onPLpageChanged(self, nbk_PicList, scrollObject, pgnum):
        page = 99
        if nbk_PicList is None:
            nbk_PicList = self.builder.get_object("nbk_PicList")
        if pgnum == -1:
            pgnum = nbk_PicList.get_current_page()
        page = nbk_PicList.get_nth_page(pgnum)
        pgid = Gtk.Buildable.get_name(page).split('_')[-1]
        filterSensitive = True if pgid == "checklist" else False
        self.builder.get_object("c_filterPicList").set_visible(False)
        self.builder.get_object("gr_picButtons").set_visible(not filterSensitive)
        self.builder.get_object("fr_plChecklistFilter").set_sensitive(filterSensitive)
        self.builder.get_object("fr_plChecklistFilter").set_visible(filterSensitive)
        self.builder.get_object("c_filterPicList").set_visible(True)
        for w in _allcols:
            if w in _selcols[pgid]:
                self.builder.get_object("col_{}".format(w)).set_visible(True)
            else:
                self.builder.get_object("col_{}".format(w)).set_visible(False)

    def _expandDBLBundle(self, prj, dblfile):
        tdir = self.prjTree.findWriteable()
        if UnpackBundle(dblfile, prj, tdir):
            self._selectProject(prj, tdir)
        else:
            self.doError("Faulty Scripture Text Bundle", secondary="Check if you have selected a valid scripture text bundle (ZIP) file.")

    def _selectProject(self, prj, tdir):
        if self.initialised and self.project is not None:
            self.saveConfig()
        pjct = self.prjTree.addProject(prj, os.path.join(tdir, prj), None)
        logger.debug(f"{prj=} {tdir=} {self.project=} {pjct=}")
        v = [getattr(pjct, a) for a in ['prjid', 'guid']]
        extras = [Pango.Weight.NORMAL, "#000000"]
        # add prj to ls_project before selecting it.
        for a in ("ls_projects", "ls_digprojects", "ls_strongsfallbackprojects"):
            lsp = self.builder.get_object(a)
            allprojects = [x[0] for x in lsp]
            if any(prj.casefold() == x.casefold() for x in allprojects):
                continue
            for i, p in enumerate(allprojects):
                if prj.casefold() < p.casefold():
                    lsp.insert(i, v + (extras if a == "ls_projects" else []))
                    break
            else:
                lsp.append(v + (extras if a == "ls_projects" else []))
        ui = self.uilevel
        self.setPrjid(pjct.prjid, pjct.guid)
        self.set_uiChangeLevel(ui)

    def onImportProject(self):
        dialog = self.builder.get_object("dlg_DBLbundle")
        response = dialog.run()
        dialog.hide()
        if response == Gtk.ResponseType.OK and self.builder.get_object("btn_locateDBLbundle").get_sensitive():
            prj = self.get("t_DBLprojName")
            if prj != "":
                self._expandDBLBundle(prj, self.DBLfile)
                return True
        else:
            return False

    def onLocateDBLbundleClicked(self, btn):
        DBLfile = self.fileChooser("Select a DBL Bundle file", 
                filters = {"DBL Bundles": {"patterns": ["*.zip"] , "mime": "text/plain", "default": True},
                           "All Files": {"pattern": "*"}},
                multiple = False, basedir=os.path.join(self.prjTree.treedirs[0], "Bundles"))
        if DBLfile is not None:
            # DBLfile = [x.relative_to(prjdir) for x in DBLfile]
            self.DBLfile = DBLfile[0]
            self.builder.get_object("lb_DBLbundleFilename").set_label(os.path.basename(DBLfile[0]))
            dblname = GetDBLName(self.DBLfile)
            while True:
                pdir = self.prjTree.findProject(dblname)
                if pdir is None:
                    break
                if dblname[-1].isdigit():
                    dblname = dblname[:-1] + str(int(dblname[-1]) + 1)
                else:
                    dblname += "1"
            self.set("t_DBLprojName", dblname, mod=False)
            self.builder.get_object("btn_locateDBLbundle").set_tooltip_text(str(DBLfile[0]))
        else:
            self.builder.get_object("lb_DBLbundleFilename").set_label("")
            self.set("t_DBLprojName", "", mod=False)
            self.DBLfile = None
            self.builder.get_object("btn_locateDBLbundle").set_tooltip_text("")
    
    def onParagraphednotesClicked(self, btn):
        status = not (self.get("c_fneachnewline") and self.get("c_xreachnewline"))
        for w in ["l_paragraphedNotes", "s_notespacingmin", "s_notespacingmax", "l_min", "l_max"]:
            wid = self.builder.get_object(w)
            if wid is not None:
                wid.set_sensitive(status)

    def changeInterfaceLang(self, mnu, lang):
        if lang == self.lang:
            return
        try:
            setup_i18n(lang)
        except locale.Error:
            self.doError(_("Unsupported Locale"),
                         secondary=_("This locale is not supported on your system, you may need to install it"))
            return
        self.lang = lang
        # The window is rebuilt from the saved config (main.py), so save first or unsaved changes are
        # lost. (saveConfig leaves a locked config alone.)
        if self.project is not None:
            self.saveConfig()
        self.langChanged = True     # tells main.py to reopen the window rather than exit
        self.builder.get_object("ptxprint").destroy()
        self.builder.get_object("dlg_preview").destroy()
        self.onDestroy(None)
        self.i18nizeURIs()
            
    def onRHruleClicked(self, btn):
        status = self.get("c_rhrule")
        self.updateMarginGraphics()
        for w in ["l_rhruleposition", "s_rhruleposition"]:
            self.builder.get_object(w).set_sensitive(status)

    def onBodyHeightChanged(self, btn):
        textheight, linespacing = self.calcBodyHeight()
        lines = textheight / linespacing
        self.set("l_linesOnPage", "{:.1f}".format(lines))
        self.colorLinesOnPage()
        
    def colorLinesOnPage(self):
        lines = float(self.get("l_linesOnPage"))
        lb = self.builder.get_object("l_linesOnPage")
        ctxt = lb.get_style_context()
        if int(lines * 20) == int(lines) * 20:
            self.setMagicAdjustSensitive(False)
            ctxt.add_class("blue-label")
            ctxt.remove_class("red-label")
        else:
            self.setMagicAdjustSensitive(True)
            ctxt.add_class("red-label")
            ctxt.remove_class("blue-label")

    def onMagicAdjustClicked(self, btn):
        param = Gtk.Buildable.get_name(btn).split("_")[-1]
        textheight, linespacing = self.calcBodyHeight()
        lines = textheight / linespacing
        extra = int(lines) - lines
        if extra < -0.5:
            extra += 1.
            lines += 1
        extra *= linespacing

        if param == "spacing":
            l = float(self.get("s_linespacing"))
            l -= (extra * 72.27 / 25.4) / (int(lines))
            self.set("s_linespacing", l)
        elif param == "top":
            self.set("s_topmargin", float(self.get("s_topmargin")) - extra)
        elif param == "bottom":
            self.set("s_bottommargin", float(self.get("s_bottommargin")) - extra)
            
    def setMagicAdjustSensitive(self, clickable=False):
        btns = ["spacing", "top", "bottom"]
        for w in btns:
            self.builder.get_object("btn_adjust_{}".format(w)).set_sensitive(clickable)
    
    def updateMarginGraphics(self):
        self.setOneTwoColumnLabel()
        for tb in ["top", "bot", "nibot"]:
            self.builder.get_object("img_{}grid".format(tb)).set_visible(False)
            self.builder.get_object("img_{}vrule".format(tb)).set_visible(False)
            for c in ["1", "2"]:
                self.builder.get_object("img_{}{}col".format(tb,c)).set_visible(False)
        self.showColouredArrows(True)

        cols = 2 if self.get("c_doublecolumn") else 1
        vert = self.get("c_verticalrule") and self.get("c_doublecolumn")
        horiz = self.get("c_rhrule")
        ni = "ni" if self.get("c_noinkinmargin") else ""
        
        for tb in ["top", ni+"bot"]:
            self.builder.get_object("img_{}grid".format(tb)).set_visible(True)
            self.builder.get_object("img_{}{}col".format(tb,cols)).set_visible(True)
            self.builder.get_object("img_{}vrule".format(tb)).set_visible(vert)
        self.builder.get_object("img_tophrule".format(tb)).set_visible(horiz)

    def onOverlayCreditClicked(self, btn):
        dialog = self.builder.get_object("dlg_overlayCredit")
        crParams = self.get("t_piccreditbox")
        crParams = "bl,0,None" if not len(crParams) else crParams
        m = re.match(r"^([tcb]?)([lrc]?),(-?9?0?|None),(\w*)", crParams)
        if m:
            self.set("fcb_plCreditVpos", m[1], mod=False)
            self.set("fcb_plCreditHpos", m[2], mod=False)
            self.set("fcb_plCreditRotate", m[3], mod=False)
            self.set("ecb_plCreditBoxStyle", m[4] or "None", mod=False)   # empty box = "None"
        self.set("t_plCreditText", self.get("l_piccredit") if len(self.get("l_piccredit")) else "", mod=False)
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            vpos = self.get("fcb_plCreditVpos")
            hpos = self.get("fcb_plCreditHpos")
            rota = self.get("fcb_plCreditRotate")
            bbox = self.get("ecb_plCreditBoxStyle")
            if bbox is None or bbox in ("None", "<Enter ID>"):
                bbox = ""       # TeX treats an empty box as no box; anything else is a style name
            text = self.get("t_plCreditText")
            crParams = "{}{},{},{}".format(vpos, hpos, (rota if rota is not None else "0"), bbox)
            self.set("t_piccreditbox", crParams)
            self.set("l_piccredit", text)
            if self.get("c_plCreditApply2all"):
                srcs = set(v.get('src', None) for v in self.picinfos.get_pics())
                self.picChecksView.setMultiCreditOverlays(srcs, text, crParams, self.get("t_plFilename"))
        dialog.hide()       # also for Esc and the close button, or it stays up but dead

    def onSBpositionClicked(self, btn):
        reswid = "t_mapPgPos" if btn == self.builder.get_object("btn_mapSizePosition") else "t_sbPgPos"
        dialog = self.builder.get_object("dlg_sbPosition")
        sbParams = self.get(reswid)
        sbParams = "t" if not len(sbParams) else sbParams
        sbParams = re.sub(r'^([PF])([lcrio])([tcbf])', r'\1\3\2', sbParams)
        m = re.match(r"^([PF]?)([tcbf])([lrcio]?)([\d\.\-]*)", sbParams)
        if m:
            try:
                self.set("fcb_sbSize", _fullpage[m[1]])
            except KeyError:
                self.set("fcb_sbSize", m[1], mod=False)
            frSize = self.get("fcb_sbSize")
            self.set("fcb_sbPgPos", m[2], mod=False)
            self.set("fcb_sbHoriz", m[3], mod=False)
            self.set("s_sbLines", m[4], mod=False)
        self.updatePosnPreview()
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            self.set(reswid, self.get("l_sbPosition"))
        dialog.hide()       # also for Esc and the close button

    def _getLines(self):
        w = "s_sbLines"
        lines = ""
        v = self.get(w, "0.0") 
        if self.builder.get_object(w).get_sensitive():
            lines = v if float(v) != 0.0 else ""
        return lines
                
    def updatePosnPreview(self, *a):
        cols = 2 if self.get("c_doublecolumn") else 1
        frSize = self.get("fcb_sbSize")
        hpos = self.get("fcb_sbHoriz")
        if hpos is None:
            return
        hpos = "" if hpos == "-" else hpos
        pgposLocn = self.get("fcb_sbPgPos", "c") + hpos + self._getLines()
        pgposLocn = re.sub(r'([PF])([tcbf])([lcrio])', r'\1\3\2', pgposLocn)
        self.set("l_sbPosition", pgposLocn)
        locKey = getLocnKey(cols, frSize, pgposLocn)
        pixbuf = dispLocPreview(locKey)
        pic = self.builder.get_object("img_sbPreview")
        if pixbuf is None:
            pic.clear()
        else:
            pic.set_from_pixbuf(pixbuf)

    def onFootnotesClicked(self, btn):
        if not self.sensiVisible("c_includeFootnotes"):
            if self.get("r_xrpos") == "below" or self.get("r_xrpos") == "blend":
                self.set("r_xrpos", "centre") if self.get("c_useXrefList") else self.set("r_xrpos", "normal")

    def onMarginNotesClicked(self, btn):
        self.onSimpleClicked(btn)
        if not self.get("c_useMarginNotes"):
            for n in ("fn", "xr"):
                if self.get("r_{}pos".format(n)) == "margin":
                    self.set("r_{}pos".format(n), "normal")
        self.updateMarginNotesInner()
        self.updateHeadingInMargin()

    def updateHeadingInMargin(self):
        # Headings can only go in the margin if there are both margin notes and section headings
        self.builder.get_object("c_headingInMargin").set_sensitive(
                bool(self.get("c_useMarginNotes")) and bool(self.get("c_sectionHeads")))

    def updateMarginNotesInner(self, mod=True):
        # 2-column layouts only allow margin notes on the outer edge
        twocol = bool(self.get("c_doublecolumn"))
        self.builder.get_object("c_marginNotesInner").set_sensitive(bool(self.get("c_useMarginNotes")) and not twocol)
        if twocol and self.get("c_marginNotesInner"):
            self.set("c_marginNotesInner", False, mod=mod)

    def updateColxrefSetting(self, btn):
        xrc = self.get("r_xrpos") == "centre" # i.e. Column Cross-References
        self.builder.get_object("fr_colXrefs").set_sensitive(xrc)
        self.builder.get_object("ex_xrListSettings").set_expanded(self.get("c_useXrefList", False))
        # self.builder.get_object("ex_xrefs").set_expanded(not self.get("c_useXrefList", False))

    def onGenerateStrongsClicked(self, btn):
        dialog = self.builder.get_object("dlg_strongsGenerate")
        response = dialog.run()
        try:
            if response == Gtk.ResponseType.OK: # Create Index... clicked
                cols = 2 if self.get("c_strongs2cols") else 1
                bkid = self.get("fcb_strongsNdxBookId") or "XXS"
                self.generateStrongs(bkid=bkid, cols=cols)
                bl = self.getBooks()
                self.set("r_book", "multiple")
                if bkid not in bl:
                    bls = " ".join(bl)+ " " + bkid
                    self.set('ecb_booklist', bls)
                self.doStatus(_("Strong's Index generated in: {}").format(bkid))
                if self.get("c_strongsOpenIndex"):
                    fpath = self.getBookSrcPath(bkid)
                    startfile(fpath)
        finally:
            dialog.hide()       # even if creating the index failed
        
    def hasLegacyCover(self):
        ''' Cover settings in this config that the Cover Wizard did not make '''
        return len(self.styleEditor.coverStyles()) > 0 or len(self.coverPeriphsInFrontMatter()) > 0

    def confirmWipeLegacyCover(self, why="legacy"):
        ''' Returns "wipe" (delete and start again), "keep" (open the wizard with its own last settings,
            only offered when it made this cover) or None (cancel) '''
        win = getattr(self.mainapp, "win", None)
        if win and not isinstance(win, Gtk.Window):
            win = win.get_toplevel() if hasattr(win, "get_toplevel") else None
        dialog = Gtk.MessageDialog(parent=win, flags=Gtk.DialogFlags.MODAL, type=Gtk.MessageType.WARNING,
                                   buttons=Gtk.ButtonsType.NONE,
                                   message_format=_("Existing cover settings found"))
        if why == "changed":
            what = _("The cover settings in this layout (in the styles and/or the local Front Matter) "
                     "have been changed since the Cover Wizard made them, so it no longer knows what they are.")
        else:
            what = _("This layout already has cover settings (in the styles and/or the local Front Matter) "
                     "that were not made by the Cover Wizard.")
        if why == "changed":
            # The wizard still has its own settings for this cover, so it can carry on from those
            dialog.format_secondary_text(what + "\n\n" + _(
                "Open Anyway: the Cover Wizard opens with the settings it last used. When you click "
                "Finish, it replaces the cover settings it manages, so any of those changes made "
                "outside the wizard will be lost.\n\n"
                "Delete and Start Again: PTXprint DELETES all the cover settings and the Cover Wizard "
                "starts the cover from scratch."))
        else:
            dialog.format_secondary_text(what + "\n\n" + _(
                "The Cover Wizard can't build on them: you can't put new wine into old wineskins! "
                "To use it, PTXprint must DELETE those old cover settings and start the cover from scratch.\n\n"
                "Delete the old cover settings and open the Cover Wizard?"))
        dialog.add_button(_("Cancel (keep my settings)"), Gtk.ResponseType.CANCEL)
        if why == "changed":
            dialog.add_button(_("Open Anyway"), Gtk.ResponseType.APPLY)
            dialog.add_button(_("Delete and Start Again"), Gtk.ResponseType.OK)
        else:
            dialog.add_button(_("Delete and Continue"), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return {Gtk.ResponseType.OK: "wipe", Gtk.ResponseType.APPLY: "keep"}.get(response, None)

    def wipeLegacyCover(self):
        mkrs = self.styleEditor.removeCoverStyles()
        removed = self.removeCoverPeriphs()
        logger.info(f"Removed old cover settings: styles {mkrs}, front matter {removed}")
        self.styleEditor.editMarker()       # in case a cover style is on show
        self.onViewerChangePage(None, None, 0, forced=True)     # reload the Front Matter tab

    def coverWizardFingerprint(self):
        ''' What the Cover Wizard last left behind for this config, or None if it has never made a cover here '''
        if self.coverwiz is not None:
            return None if self.coverwiz.applied is None else self.coverwiz.applied.get("fingerprint", "")
        if self._coverwiz_cfg_stash is not None:
            return self._coverwiz_cfg_stash.get("coverwiz", "fingerprint", fallback="")
        return None

    def coverNeedsWiping(self):
        ''' "legacy" if the cover was not made by the wizard, "changed" if it was but has been altered since
            (or was made before PTXprint recorded fingerprints), None if there is nothing in the way '''
        if not self.hasLegacyCover():
            return None
        fp = self.coverWizardFingerprint()
        if fp is None:
            return "legacy"
        return None if fp == self.coverFingerprint() else "changed"

    def onCoverWizardClicked(self, btn):
        if self.coverwiz is not None and self.coverwiz.window.get_visible():
            self.coverwiz.window.present()
            return
        fresh = False
        why = self.coverNeedsWiping()
        if why is not None:
            choice = self.confirmWipeLegacyCover(why)
            if choice is None:
                return
            if choice == "wipe":
                self.wipeLegacyCover()
                self.coverwiz = None            # start from scratch, and save nothing of the old cover
                self._coverwiz_cfg_stash = None
                fresh = True
            # "keep": carry on with the wizard's own last settings (in self.coverwiz or the config stash)
        if self.coverwiz is None:
            self.coverwiz = CoverWizardApp(view=self)
            if self._coverwiz_cfg_stash is not None:
                self.coverwiz.loadConfig(self._coverwiz_cfg_stash)
                self._coverwiz_cfg_stash = None
            elif not fresh:
                self.coverwiz.state.readFromView(self)
        self.coverwiz.run()
    
    def createCoverPeriphs(self, **kw):
        self.periphs['coverfront'] = r'''
{noDiglot}
\periph front|id="coverfront"
\zgap|30pt\*
\mt1 \zvar|maintitle\*
\mt2 \zvar|subtitle\*
\vfill
\endgraf'''.format(**kw)
        self.periphs['coverspine'] = r'''
{noDiglot}
\periph spine|id="coverspine"
\mt2 \zvar|maintitle\* ~~-~~ \zvar|subtitle\*
\p'''.format(**kw)
        self.periphs['coverback'] = r'''
{noDiglot}
\periph back|id="coverback"
\zgap|1in\*
\pc ~
\vfill
\zifvarset|var="isbn" emptyok="F"\*
\ztruetext
\esb \cat ISBNbox\cat* \pc \zISBNbarcode|var="isbn" height="medium"\* \esbe
\zgap|10pt\*
\ztruetext*'''.format(**kw)
        self.periphs['coverwhole'] = r'''
{noDiglot}
\periph spannedCover|id="coverwhole"
\zgap|1pt\*
\vfill
\pc ~
\vfill
\endgraf'''.format(**kw)
        self.updateFrontMatter()
        self.onLocalFRTclicked(None)

    def onInterlinearClicked(self, btn):
        if self.sensiVisible("c_interlinear"):
            if self.get("c_letterSpacing"):
                self.set("c_letterSpacing", False)
                self.doError(_("FYI: This Interlinear option is not compatible with the\n" +\
                               "'Spacing Adjustments Between Letters' on the Fonts+Script page.\n" +\
                               "So that option has just been disabled."))
        self.changed()

    def _checkUpdate(self, wid, file_age_seconds, background):
        version = None
        try:
            logger.debug(f"Trying to access URL to see if updates are available")
            with urllib.request.urlopen("https://software.sil.org/downloads/r/ptxprint/latest.win.json") as inf:
                info = json.load(inf)
                version = info.get('version')
        except (OSError, KeyError, ValueError) as e:
            logger.debug(f"Update check failed: {e}")
            return # Exit silently on any error

        # version = "4.2.0" # useful for testing - set a hypothetical (new) version number
        if version is None:
            logger.debug(f"Returning because version is None.")
            return

        newv_str = version.split('.')
        currv_str = VersionStr.split('.')
        
        # Ensure version lists are of equal length for safe comparison by padding with 0
        max_len = max(len(newv_str), len(currv_str))
        newv = [int(x) for x in newv_str] + [0] * (max_len - len(newv_str))
        currv = [int(x) for x in currv_str] + [0] * (max_len - len(currv_str))

        logger.debug(f"Available version: {newv}, Current version: {currv}")

        # Determine update severity if a new version is available
        severity_color = None
        # file_age_seconds = 190 * 24 * 3600 # 36000 # useful for testing - set a hypothetical age of the executable
        if newv > currv:
            already2monthsOld = file_age_seconds > 60 * 24 * 3600
            already6monthsOld = file_age_seconds > 180 * 24 * 3600

            # Base severity is driven purely by the size of the version delta
            if newv[0] > currv[0]:
                severity_color = "red" # Major version change (e.g., 1.x -> 2.x)
                extraMsg = _("WARNING: This is a very old version!")
            elif newv[0] == currv[0] and newv[1] > currv[1]:
                severity_color = "orange" # Minor version change (e.g., 2.7.x -> 2.8.x)
                extraMsg = _("You are using an outdated version!")
            else:
                severity_color = "blue" # Patch version change (e.g., 2.8.15 -> 2.8.17)
                extraMsg = _("FYI: Minor patch version change.")

            # Install age is only a minor factor: it may nudge severity up by
            # at most one tier, but it never overrides the version-delta color.
            if severity_color == "blue" and already2monthsOld:
                severity_color = "orange"
                extraMsg = _("You are using an outdated version!")
                logger.debug(f"Update is ORANGE because installation is 2+ months old.")
            elif severity_color == "orange" and already6monthsOld:
                severity_color = "red"
                extraMsg = _("WARNING: This is a very old version!")
                logger.debug(f"Update is RED because installation is very old.")

        def enabledownload(extraMsg):
            tip = _("A newer version of PTXprint ({}) is available.\nClick to visit download page on the website.").format(version)
            wid.set_tooltip_text(f"{extraMsg}\n{tip}")

            # Apply color via CSS classes
            style_context = wid.get_style_context()
            # First, remove any existing color classes to reset the state
            style_context.remove_class("update-blue")
            style_context.remove_class("update-orange")
            style_context.remove_class("update-red")
            
            # Add the class for the current severity
            if severity_color:
                style_context.add_class(f"update-{severity_color}")
                logger.debug(f"Setting update icon color to {severity_color}")

            wid.set_visible(True)
            self.thread = None

        def disabledownload():
            wid.set_visible(False)
            self.thread = None

        # Schedule the UI update on the main GTK thread
        if severity_color:
            GLib.idle_add(enabledownload, extraMsg)
        else:
            GLib.idle_add(disabledownload)

    def checkUpdates(self):
        wid = self.builder.get_object("btn_download_update")

        lastchecked = self.userconfig.getfloat("init", "checkedupdate", fallback=0)
        if time.time() - self.startedtime < 300: # i.e. started less than 5 mins ago
            logger.debug("Check for updates didn't run as it hasn't been 5 mins since startup")
            # pass - enable for testing
            return
        elif lastchecked != 0 and time.time() - lastchecked < 24*3600: # i.e. checked less than 24 hours ago
            logger.debug("Check for updates didn't run as it hasn't been 24 hours since the last check")
            # pass - enable for testing
            return
        else:
            logger.debug(f"Check for updates. OS is {sys.platform}")
            self.lastUpdatetime = time.time()
            self.userconfig.set("init", "checkedupdate", str(self.lastUpdatetime))

        if not sys.platform.startswith("win"):
            return

        # Calculate the age of the running executable
        # sys.executable only points to ptxprint.exe in a frozen build; when running
        # from source it points at the Python interpreter, whose mtime is meaningless here.
        file_age_seconds = 0
        if getattr(sys, "frozen", False):
            try:
                exe_mtime = os.path.getmtime(sys.executable)
                file_age_seconds = time.time() - exe_mtime
                logger.debug(f"Current PTXprint installation is {file_age_seconds / (24*3600):.1f} days old.")
            except OSError as e:
                logger.warning(f"Could not determine executable modification time: {e}")

        version = None
        if self.noInt is None or self.noInt:
            logger.debug(f"Returning because no Internet connection is available.")
            return
            
        self.thread = Thread(target=self._checkUpdate, args=(wid, file_age_seconds, True))
        self.thread.start()

    def openURL(self, url):
        if self.noInt is None or self.noInt:
            self.deniedInternet()
            return
        webbrowser.open(url)

    def onUpdateButtonClicked(self, btn):
        self.openURL("https://software.sil.org/ptxprint/download")

    def onGiveFeedbackClicked(self, btn):
        self.popdownMainMenu()
        self.openURL(r"http://tiny.cc/ptxprintfeedback")
                    
    def onDonateClicked(self, btn):
        self.popdownMainMenu()
        self.openURL(r"https://give.sil.org/campaign/725128/donate")
                    
    def deniedInternet(self):
        self.doError(_("Internet Access Disabled"), secondary=_("All Internet URLs have been disabled \nusing the option on the Advanced Tab"))

    def editZvarsClicked(self, btn):
        self.rescanFRTvarsClicked(None, autosave=True)
        mpgnum = self.notebooks['Main'].index("tb_Peripherals")
        self.builder.get_object("nbk_Main").set_current_page(mpgnum)
        self.set("c_frontmatter", True)

    def editFrontMatterClicked(self, btn):
        mpgnum = self.notebooks['Main'].index("tb_Viewer")
        self.builder.get_object("nbk_Main").set_current_page(mpgnum)
        pgnum = self.notebooks["Viewer"].index("tb_FrontMatter")
        self.builder.get_object("nbk_Viewer").set_current_page(pgnum)

    def rescanFRTvarsClicked(self, btn, autosave=True):
        prjid = self.get("fcb_project")
        if autosave:
            self.onSaveEdits(None, pgid="tb_FrontMatter") # make sure that FRTlocal has been saved
        fpath = self.configFRT()
        with universalopen(fpath) as inf:
            frtxt = inf.read()
        vlst = regex.findall(r"(\\zvar ?\|)([a-zA-Z0-9\-]+)\\\*", frtxt)
        for a, b in vlst:
            if b == "copiesprinted" and self.getvar(b) is None:
                self.setvar(b, "50")
            elif b == "toctitle":
                pass
            elif self.getvar(b, default=None) is None:
                self.setvar(b, _("<Type Value Here>"))
                
    def onEnglishClicked(self, btn):
        self.styleEditor.editMarker()
        self.userconfig.set("init", "englinks", "true" if self.get("c_useEngLinks") else "false")
        self.i18nizeURIs()

    def onvarEdit(self, renderer, path, text):
        tv = self.builder.get_object("tv_zvarEdit")
        model = tv.get_model()
        it = model.get_iter_from_string(path)
        text = (text or "").strip()
        if model.get(it, 1)[0] != text:
            model.set(it, 1, text)
            self.setvar(model.get(it, 0)[0], text)
            self.changed()
        
    def onzvarAdd(self, btn):
        def responseToDialog(entry, dialog, response):
            dialog.response(response)
        dialog = Gtk.MessageDialog(parent=None, message_type=Gtk.MessageType.QUESTION,
                 buttons=Gtk.ButtonsType.OK_CANCEL, text=_("Variable Name"))
        entry = Gtk.Entry()
        entry.connect("activate", responseToDialog, dialog, Gtk.ResponseType.OK)
        dbox = dialog.get_content_area()
        dbox.pack_end(entry, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            k = entry.get_text()
            if self.getvar(k, default=None) is None:
                self.setvar(k, "")
        dialog.destroy()

    def onzvarDel(self, btn):
        tv = self.builder.get_object("tv_zvarEdit")
        selection = tv.get_selection()
        model, i = selection.get_selected_rows()
        for r in reversed(i):
            itr = model.get_iter(r)
            model.remove(itr)
            self.changed()

    # def onPageSizeChanged(self, btn): # was a signal on ecb_pagesize
        # val = "cropmarks" in self.get("ecb_pagesize")
        # for w in ["c_cropmarks", "c_grid"]:
            # self.set(w, val)

    def onFootnoteRuleClicked(self, btn):
        status = self.sensiVisible("c_footnoterule")
        self.builder.get_object("rule_footnote").set_visible(status)

    def onXrefRuleClicked(self, btn):
        status = self.sensiVisible("c_xrefrule")
        self.builder.get_object("rule_xref").set_visible(status)

    def button_release_callback(self, widget, event, data=None):
        # If a user wants to highlight a control (for training or documentation
        # purposes) using Ctrl to toggle state then we want it to be a 
        # different color from the peachpuff which carries another meaning.
        if event.get_state() & Gdk.ModifierType.CONTROL_MASK:
            widgets = [widget]
            if data is not None:
                widgets.append(data)
            for w in widgets:
                sc = w.get_style_context()
                if sc.has_class("yellowlighted"):
                    sc.remove_class("yellowlighted")
                else:
                    sc.add_class("yellowlighted")
            return True

    def grab_notify_event(self, widget, event, data=None):
        pass

    def onCatListAdd(self, btn):
        def responseToDialog(entry, dialog, response):
            dialog.response(response)
        dialog = Gtk.MessageDialog(parent=None, message_type=Gtk.MessageType.QUESTION,
                 buttons=Gtk.ButtonsType.OK_CANCEL, text=_("Category Name"))
        entry = Gtk.Entry()
        entry.connect("activate", responseToDialog, dialog, Gtk.ResponseType.OK)
        dbox = dialog.get_content_area()
        dbox.pack_end(entry, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            k = entry.get_text()
            self.sbcatlist.append([k, True, True])   
        dialog.destroy()

    def onCatListDel(self, btn):
        tv = self.builder.get_object("tv_sbCatEdit")
        selection = tv.get_selection()
        model, i = selection.get_selected_rows()
        for r in reversed(i):
            itr = model.get_iter(r)
            model.remove(itr)

    def onReScanCatList(self, btn):
        myDict = self.getAllBooks()
        allCats = set()
        for f in myDict.values():
            with open(f, encoding = "utf-8") as inf:
                dat = inf.read()
                for m in re.findall(r"\\cat\s+(.*?)\s*\\cat\*", dat):
                    allCats.add(m)
        self.sbcatlist.clear()
        for c in sorted(allCats):
            self.sbcatlist.append([c, True, True])
            
    def onFilterCatsClicked(self, btn):
        if btn.get_active() and not len(self.sbcatlist):
            self.onReScanCatList(None)
    
    def onCatEFtoggled(self, cell, path):
        self.sbcatlist[path][1] = not cell.get_active()

    def onCatSBtoggled(self, cell, path):
        self.sbcatlist[path][2] = not cell.get_active()

    def onBorderLineClicked(self, btn):
        btname = Gtk.Buildable.get_name(btn)
        if btname[-3:] in ["inn", "out"] and self.get(btname):
            self.set("c_sbBorder_lhs", False)
            self.set("c_sbBorder_rhs", False)
        elif btname[-3:] in ["lhs", "rhs"] and self.get(btname):
            self.set("c_sbBorder_inn", False)
            self.set("c_sbBorder_out", False)
        
    def onSBimageClicked(self, btn):
        btname = Gtk.Buildable.get_name(btn)
        self.set("lb_sbFilename", "")
        isbg = btname == "btn_sbBGIDia"
        self.styleEditor.sidebarImageDialog(isbg)
        
    def onSBimageFileChooser(self, btn):
        picpath = self.project.path
        def update_preview(dialog):
            picpath = dialog.get_preview_filename()
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(picpath, 200, 300)
            except Exception as e:
                pixbuf = None
            return pixbuf

        picfiles = self.fileChooser(_("Choose Image"),
                                  filters={"Images": {"patterns": ['*.jpg', '*.png', '*.pdf'], "mime": "application/image"}},
                                   multiple=False, basedir=picpath, preview=update_preview)
        self.set("lb_sbFilename", str(picfiles[0]) if picfiles is not None and len(picfiles) else "")
        self.changed()

    def onDeleteTempFolders(self, btn):
        notDeleted = []
        for p in self.project.configs.keys():
            path2del = os.path.join(self.project.printPath(p))
            if os.path.exists(path2del):
                try:
                    rmtree(path2del)
                except OSError:
                    notDeleted += [path2del]
        if len(notDeleted):
            self.doError(_("Warning: Could not completely delete\nsome temporary folder(s):"),
                    secondary="\n".join(set(notDeleted)))

    def btn_RemoveSBimage(self, btn):
        self.set("lb_sbFilename", "")
        self.changed()

    def onMarginalVersesClicked(self, btn):
        self.onSimpleClicked(btn)
        if self.sensiVisible("c_marginalverses"):
            self.builder.get_object("c_hangpoetry").set_active(False)

    def onBaseFontSizeChanged(self, btn):
        if self.loadingConfig or self.noUpdate:
            return
        self.noUpdate = True
        lnsp = -1
        if self.get("c_lockFontSize2Baseline"):
            lnsp = float(self.get("s_fontsize")) / self.font2baselineRatio
            self.set("s_linespacing", lnsp)
        else:
            self.updateFont2BaselineRatio()
        if self.gtkpolyglot:
            if lnsp >= 0:
                self.gtkpolyglot.setbaseline(lnsp)
            self.gtkpolyglot.setfontsize(self.get("s_fontsize"))
        self.noUpdate = False

    def onBaseLineSpacingChanged(self, btn):
        if self.loadingConfig or self.noUpdate:
            return
        self.noUpdate = True
        fntsz = -1
        if self.get("c_lockFontSize2Baseline"):
            fntsz = float(self.get("s_linespacing")) * self.font2baselineRatio
            self.noUpdate = True
            self.set("s_fontsize", fntsz)
        else:
            self.updateFont2BaselineRatio()
        if self.gtkpolyglot:
            if fntsz >= 0:
                self.gtkpolyglot.setfontsize(fntsz)
            self.gtkpolyglot.setbaseline(self.get("s_linespacing"))
        self.noUpdate = False
            
    def onLockRatioClicked(self, btn):
        if self.loadingConfig:
            return
        if self.get("c_lockFontSize2Baseline"):
            self.updateFont2BaselineRatio()

    def onMarginEnterNotifyEvent(self, btn, *args):
        self.highlightMargin(btn, True)

    def onMarginLeaveNotifyEvent(self, btn, *args):
        self.highlightMargin(btn, False)

    def showColouredArrows(self, status=True):
        for i in _clr:
            self.builder.get_object("img_{}".format(_clr[i])).set_visible(status)
            if _clr[i].startswith("bot"):
                if self.get("c_noinkinmargin"):
                    self.builder.get_object("img_ni{}".format(_clr[i])).set_visible(status)
                    self.builder.get_object("img_{}".format(_clr[i])).set_visible(False)
                else:
                    self.builder.get_object("img_ni{}".format(_clr[i])).set_visible(False)
                    self.builder.get_object("img_{}".format(_clr[i])).set_visible(status)
                
    def highlightMargin(self, btn, highlightMargin=True):
        self.showColouredArrows(False)
        n = Gtk.Buildable.get_name(btn)
        iname = _clr[n[2:]]
        ni = "ni" if self.get("c_noinkinmargin") and iname.startswith("bot") else ""
        wid = "img_" + ni + iname

        if highlightMargin:
            self.builder.get_object(wid).set_visible(True)
        else:
            self.updateMarginGraphics()

    def onOnlyShowVerseumsToggled(self, btn):
        self.strongs = None
        
    def onExtListSourceChanges(self, fcb):
        self.Strongs = None
        s = self.get("fcb_xRefExtListSource")
        ttt = self.builder.get_object("r_xrSource_{}".format(s.split("_")[0])).get_tooltip_text()
        self.builder.get_object("btn_infoXrefSource").set_tooltip_text(ttt)
        self.builder.get_object("fr_strongs").set_sensitive(s.startswith("strongs"))
        self.builder.get_object("btn_selectXrFile").set_sensitive(s == "custom")

    def onNoInkInMarginClicked(self, btn):
        self.updateMarginGraphics()

    def onPagesPerSpreadChanged(self, btn):
        self.colorTabs()
        status = self.get("fcb_pagesPerSpread") != "1"
        for w in ["s_sheetsPerSignature", "s_foldCutMargin", "c_foldFirst",
                  "l_sheetsPerSignature", "l_sheetSize",   "l_foldCutMargin"]:
            self.builder.get_object(w).set_sensitive(status)
        for w in ["c_scaleToFit"]:
            self.builder.get_object(w).set_sensitive(not status)

    def onTxlOptionsChanged(self, btn):
        o = _("What did Mary say that God had done?")
        # ov = "<b>"+o+"</b>" if self.get("c_txlBoldOverview") else o
        ov = o
        t1 = _("What does it means to bless someone?")
        t2 = _("What do you know about the high priest?")
        overview = self.get("c_txlQuestionsOverview")
        numberedQs = self.get("c_txlQuestionsNumbered")
        showRefs = self.get("c_txlQuestionsRefs")
        if numberedQs and showRefs:
            ex = f"13. (3:25) {t1}\n14. (4:6) {t2}"
            l = f"12. (1:46-56) {ov}\n{ex}" if overview else ex
        elif numberedQs:
            ex = f"13. {t1}\n14. {t2}"
            l = f"12. {ov}\n{ex}" if overview else ex
        elif showRefs:
            ex = f"3:25 {t1}\n4:6 {t2}"
            l = f"1:46-56 {ov}\n{ex}" if overview else ex
        else:
            ex = f"{t1}\n{t2}"
            l = f"{ov}\n{ex}" if overview else ex
        self.builder.get_object("l_txlExample").set_label(l)

    def onFillRequestIllustrationsForm(self, btn):
        # These 3 are intentionally NOT filled in. They will need 
        # to be filled in manually on the form before submission
        # &entry.404873931=email@address.org
        # &entry.1412507746=Supervisor+name
        # &entry.1562752049=Supervisor+email
        _formURL = 'https://docs.google.com/forms/d/e/1FAIpQLScCAOsNhonkU8H9msz7eUncVVme4MvtJ7Tnzjgl9s-KAtL3oA/viewform?usp=pp_url'
        entries = []

        booklist = set(self.getBooks())
        pics = self.getPicsInConfig(booklist)
        if not len(pics):
            return

        prjName = self.ptsettings.get('FullName', "") if self.ptsettings is not None else ""
        entries.append(f"&entry.344966571={prjName}")                       # Paratext Project Name
        entries.append(f"&entry.732448545={self.getUserName()}")            # Paratext Registration Name
        entries.append(f"&entry.751047469={self.getvar('pubentity', '')}")  # Organization
        entries.append(f"&entry.920891476={',+'.join(pics)}")               # List of Illustrations
        
        ans1 = "1. I am requesting access to a specific set of illustrations to be used in one translation project."
        entries.append(f"&entry.1554405631={ans1}")
        entries.append(f"&entry.634072881={ans1}")
        ans2 = "2. Typesetting for print publications using PTXprint."
        entries.append(f"&entry.75078676={ans2}")
        ans3 = "Yes, I agree."
        entries.append(f"&entry.1763079060={ans3}")
        entries.append(f"&entry.646337528={ans3}")
        ans4 = "Yes"
        entries.append(f"&entry.580369903={ans4}")

        url = f"{_formURL}{''.join(entries)}".replace(" ", "+")
        logger.debug(f"Opening Pre-populated Request for Illustrations Form: {url}")
        self.openURL(url)
        
    def getUserName(self):
        unfpath = self.prjTree.findFile("localUsers.txt")
        ptregname = ""
        if unfpath is not None and os.path.exists(unfpath):
            with open(unfpath, 'r') as file:
                ptregname = file.readline().strip()  # Read the first line and strip any extra whitespace
        return ptregname

    def getPicsInConfig(self, booklist):
        pics = [newBase(x["src"]) for x in self.picinfos.get_pics() if x["anchor"][:3] in booklist]
        if len(pics) == 0:
            _errText = _("No illustrations were detected for this layout.")
            self.doError("Request Error", secondary=_errText, \
                      title="PTXprint", copy2clip=False, show=True)
        return pics

    def onFillPicturePermissionForm(self, btn):
        _formURL = 'https://docs.google.com/forms/d/e/1FAIpQLScGc_jhYmu2KrVzlX8oL0-Iw32-0UY6kzD6j_wm5j-VD6RsAw/viewform?usp=pp_url'
        entries = []
        pics = []
        metadata = {"country":       "<Country>", 
                    "langiso":       "<Ethnologue code>", 
                    "languagename":  "<Language>", 
                    "maintitle":     "<Title>", 
                    "englishtitle" : "<Title in English>",
                    "pubtype":       "<[Portion|NT|Bible]>",
                    "copiesprinted": "<99>",
                    "pubentity":     "<Publishing Entity>"}
        entryIDs = {"1044245222": "pubentity",       #Organization
                    "1280052018": "country",         #Country Name
                    "1836240032": "languagename",    #Language Name
                    "117154869" : "langiso",         #Language Identifier
                    "1711096593": "maintitle",       #Vernacular Publication Title
                    "670351452" : "englishtitle",    #English Publication Title
                    "1279725472": "copiesprinted"}   #Number of Copies

        booklist = set(self.getBooks())
        pics = self.getPicsInConfig(booklist)
        if not len(pics):
            return
        # If meta-data fields are missing, ask the user to fill them in.
        missing = False
        for k, v in metadata.items():
            if self.getvar(k, default=None) is None:
                missing = True
                self.setvar(k, v)
        if missing:
            mpgnum = self.notebooks['Main'].index("tb_Peripherals")
            self.builder.get_object("nbk_Main").set_current_page(mpgnum)
            _errText = _("Please fill in any missing <Values> on") + "\n" + \
                       _("the Peripherals tab before proceeding.")
            self.doError("Missing details for permission request form", secondary=_errText, \
                      title="PTXprint", copy2clip=False, show=True)
            return
        entries.append(f"&entry.1518194895={self.getUserName()}")
        validRegKey = False
        if self.ptsettings is not None:
            regKey = self.ptsettings.get('ParatextRegistryId', "")
            if len(regKey):
                validRegKey = True
        if validRegKey:
            entries.append(f"&entry.1337767606=Yes")
            entries.append(f"&entry.1765920399=https://registry.paratext.org/projects/{regKey}")
        else:
            entries.append(f"&entry.1337767606=No")

        for k, v in entryIDs.items():
            entries.append(f"&entry.{k}={self.getvar(v, '')}")

        sensitive = "Yes" if self.get('c_sensitive') else "No"
        entries.append(f"&entry.912917069={sensitive}")
        entries.append(f"&entry.1060720564=Scripture,+including+Study+Bible")                     #Publication Type()
        entries.append(f"&entry.1928747119={self.getvar('pubtype', '')} ({' '.join(booklist)})")  #Scope of Publication
        entries.append(f"&entry.667305653={',+'.join(pics)}")
        entries.append(f"&entry.933375377=print")
        entries.append(f"&entry.882233224=No")                                  #Reprint(Yes/No)
        # entries.append(f"&entry.437213008" : "",           #Questions or Comments
        # entries.append(f"&entry.1059397738": "",           #Sign(get them to fill it in manually!)
        
        if self.noInt is None or self.noInt:
            # If the user has internet access disabled, draft an e-mail and put it on the clipboard.
            if self.get('c_sensitive'):
                sensitive = "\nDue to regional sensitivities, we plan to use the abbreviated form " + \
                "(© DCC, or © BFBS) in the copyright statement for these illustration.\n"
            else:
                sensitive = ""
            _permissionRequest = """
TO: International Publishing Services Coordinator
7500 West Camp Wisdom Road
Dallas, TX 75236 USA\n
I am writing to request permission to use the following illustrations in a publication.\n
1. The name of the country, language, Ethnologue code:
\t{}, {}, {}\n
2. The title of the book in the vernacular:
\t{}\n
3. The title of the book in English:
\t{}\n
4. The kind of book:
\t{}\n
5. The number of books to be printed:
\t{} copies\n
6. The number of illustrations and specific catalog number(s) of the illustrations/pictures:
\t{} illustrations:\n{}\n{}
Thank you,
{}
{}
""".format(self.getvar("country", ""), self.getvar("languagename",  ""), \
           self.getvar("langiso", ""), self.getvar("maintitle",     ""), \
           self.getvar("englishtitle", ""), self.getvar("pubtype", "") + " (" + ' '.join(booklist) + ")", \
           self.getvar("copiesprinted", ""), len(pics), ', '.join(pics), sensitive, \
           self.getUserName(), self.getvar("pubentity", ""))
            self.doError("Illustration Usage Permission Request", secondary=_permissionRequest, \
                          title="PTXprint", copy2clip=True, show=True, \
                          who2email="scripturepicturepermissions_intl@sil.org")
        else:
            url = f"{_formURL}{''.join(entries)}".replace(" ", "+")
            logger.debug(f"Opening Pre-populated Permission Request Form: {url}")
            self.openURL(url)
            
    def getPageCount(self):
        if self.getBooks() == [] or self.project is None:
            return
        xdvname = os.path.join(self.project.printPath(self.cfgid), self.baseTeXPDFnames()[0] + ".xdv")
        if os.path.exists(xdvname):
            return xdvigetpages(xdvname)
        else:
            return 99

    def onCatalogClicked(self, btn):
        catpdf = os.path.join(pycodedir(), "PDFassets", "reference", "OrnamentsCatalogue.pdf")
        logger.debug(f"{catpdf=}")
        if not os.path.exists(catpdf):
            catpdf = os.path.join(pycodedir(), "..", "..", "..", "docs", "documentation", "OrnamentsCatalogue.pdf")
        if not os.path.exists(catpdf):
            logger.warning(f"Ornaments Catalogue not found: {catpdf}")
        else:
            if Gtk.Buildable.get_name(btn) == "lb_openOrnamentsCatalog" \
               or not self.showPDFmode == "preview":
                startfile(catpdf)
            else:
                showref = self.builder.get_object("dlg_preview")
                self.pdf_viewer.loadnshow(catpdf, widget=showref, tab="manual")
                showref.present()
                self.pdf_viewer.fitWhenSized()

        logger.debug(f"{catpdf=}")

    def onManualClicked(self, btn):
        """ Opens the PTXprint User Manual in the Manual tab of the PDF Preview window """
        self.manualHelp.openManual()
        return True

    def onTechRefClicked(self, btn):
        techref = os.path.join(pycodedir(), "PDFassets", "reference", "PTXprintTechRef.pdf")
        logger.debug(f"{techref=}")
        if not os.path.exists(techref):
            techref = os.path.join(pycodedir(), "..", "..", "..", "docs", "documentation", "PTXprintTechRef.pdf")
        if not os.path.exists(techref):
            logger.warning(f"Technical Reference not found: {techref}")
        else:
            startfile(techref)
                
        logger.debug(f"{techref=}")

    def onGetPicturesClicked(self, btn): # Catalogue...
        dialog = self.builder.get_object("dlg_imagePicker")
        gridbox = self.builder.get_object("box_images")
        self.thumbnails = ThumbnailDialog(dialog, self, gridbox)
        res = self.thumbnails.run()
        if res:
            if self.picinfos is not None:
                # keep what has been changed in the list, since it is reloaded below
                self.picListView.updateinfo(self.picinfos)
            for p in res:
                ref = p[1]
                if ref is None:
                    ref = Ref("UNK 0:0")
                ref = ref.first
                if not ref.verse and hasattr(ref, 'numverses'):
                    ref.verse = ref.numverses() // 2 + 1
                bref = self.get_usfms().resolve_bridge(ref)
                self.picinfos.addpic(suffix=self.digSuffix, anchor=bref.str(env=Environment(cvsep='.')), src=p[0]+p[3],
                        ref=bref.str(env=self.getRefEnv(nobook=True)), alt=p[2], size='col', pgpos='tl')
            self.picListView.load(self.picinfos)

    def onArtistToggled(self, btn, path):
        model = self.builder.get_object("ls_artists")
        model[path][0] = not model[path][0]
        
        if model[path][0]:
            self.thumbnails.add_artist(model[path][1].lower())
        else:
            self.thumbnails.remove_artist(model[path][1].lower())
        logger.debug(f"Toggled {path}")

    def btnImageRefreshClicked(self, btn):
        self.thumbnails.refresh()
        
    def onImgClearSelected(self, btn):
        self.thumbnails.clear()
        
    def onImageSearchChanged(self, btn):
        t = self.get('t_artSearch')
        self.thumbnails.set_filter(t)
        if not t:
            self.btnImageRefreshClicked(None)

    def onImageRefRangeChanged(self, btn):
        t = self.get('t_artRefRange')
        self.thumbnails.set_reflist(t)

    def onImageSetChosen(self, ecb, *a):
        imgset = self.get('ecb_artPictureSet')
        if imgset and hasattr(self, 'thumbnails'):
            if not self.userconfig.has_section("imagesets"):
                self.userconfig.add_section("imagesets")
            self.userconfig.set("imagesets", "last", imgset)
        try:
            self.thumbnails.set_imageset(imgset)
        except AttributeError:
            pass

    def onlockXeTeXLayoutClicked(self, wid):
        if self.get("c_lockXeTeXLayout"):
            self.set("s_ptxversion", str(TexModel._ptxversion))
        else:
            self.set("s_ptxversion", "0")

    def onlockUI4LayoutClicked(self, wid):
        self.sensiVisible('c_lockUI4Layout')

    def onProtectPicListClicked(self, wid):
        status = self.get("c_protectPicList")
        self.builder.get_object('l_picListWarn1').set_visible(not status)
        self.builder.get_object('l_picListWarn2').set_visible(not status)

    def onMoveEndOfAyahClicked(self, wid):
        self.set('c_verseNumbers', not self.get("c_decorator_endayah"))
        if not self.get("c_decorator_endayah") or self.loadingConfig:
            return
        fnstyle = None
        for a in (("Footnotes", "f"), ("Xrefs", "x")):
            if not self.get("c_include"+a[0]):
                continue
            s = self.styleEditor.asStyle(a[1])
            if 'callerstyle' not in s or 'notecallerstyle' not in s:
                if fnstyle is None:
                    fnstyle = self.styleEditor.asStyle("fncaller")
                    if not len(fnstyle):
                        vstyle = self.styleEditor.asStyle("v")
                        self.styleEditor.addMarker("fncaller", "fncaller")
                        self.styleEditor.sheet["fncaller"].update(vstyle)
                        self.styleEditor.setval("fncaller", "name", "fncaller")
                        self.styleEditor.setval("fncaller", "TextProperties", "publishable")
                for b in ("", "note"):
                    if b+'callerstyle' not in s:
                        self.styleEditor.setval(a[1], b+'callerstyle', 'fncaller')
        
    def onGridSettingChanged(self, wid, status):
        if self.loadingConfig:
            return
        status = self.get("c_noGrid")
        self.builder.get_object('c_variableLineSpacing').set_sensitive(status)
        self.set("c_variableLineSpacing", status)
        self.set("c_allowUnbalanced", status)
        if status and self.get("c_doublecolumn") and float(self.get("s_bottomrag")) == 0:
            self.highlightwidget("c_allowUnbalanced")

    def onAllowUnbalancedClicked(self, wid):
        if self.loadingConfig:
            return
        if self.get("c_doublecolumn") \
           and self.get("c_allowUnbalanced") and float(self.get("s_bottomrag")) == 0:
            self.highlightwidget("c_allowUnbalanced")
            self.set("s_bottomrag", 3.0)
        else: # float(self.get("s_bottomrag")) > 0:
            self.highlightwidget("c_allowUnbalanced", highlight=False)

    def onNoteLinesClicked(self, wid):
        if self.loadingConfig:
            return
        status = self.sensiVisible("c_noteLines")
        self.set("c_pagegutter", status)
        self.set("c_outerGutter", status)
        self.builder.get_object('col_noteLines').set_visible(status)
        if status:
            if float(self.get("s_pagegutter",0)) < 30:
                self.set("s_pagegutter", 40)

    def set_showPDFmode(self, menuitem, option_value):
        self.showPDFmode = option_value
        self.userconfig.set('init', 'showPDFmode', option_value)
        self.updateShowPDFmenu()
        self.popdownMainMenu()
        self.onShowPDF(None)

    def onShowPDF(self, path=None, extras={}):
        pdffile = os.path.join(self.project.printPath(None), self.getPDFname(noext=True)) if path is None else str(path)
        if self.showPDFmode == "preview":
            prvw = self.builder.get_object("dlg_preview")
            if os.path.exists(pdffile):
                tab = None
                if pdffile.endswith("_cover.pdf"):
                    pdffile = pdffile.replace("_cover.pdf", ".pdf")
                    plocname = None
                elif pdffile.endswith("_diff.pdf"):
                    pdffile = pdffile.replace("_diff.pdf", ".pdf")
                    plocname = None
                else:
                    plocname = os.path.join(self.project.printPath(self.cfgid), self.baseTeXPDFnames()[0]+".parlocs")
                self.pdf_viewer.loadnshow(pdffile, rtl=self.get("c_RTLbookBinding", False), parlocs=plocname, \
                                          widget=prvw, page=None, isdiglot=self.get("c_diglot"), extras=extras)
            else:
                self.pdf_viewer.clear(widget=prvw)

        elif os.path.exists(pdffile):
            if self.showPDFmode == "sysviewer":
                startfile(pdffile)
            elif self.showPDFmode == "openfolder":
                startfile(self.project.printPath(None))
    
    def onClosePreview(self, widget):
        self.builder.get_object("dlg_preview").hide()

    def onShowMainDialogClicked(self, btn):
        prvw = self.builder.get_object("dlg_preview")
        if prvw and not prvw.get_visible():
            prvw.show_all()
        # Now bring main in front
        self.mainapp.win.present()

    def saveWindowGeometry(self):
        """Saves geometry for the main window and preview dialog."""
        dialogs = {
            "ptxprint": self.mainapp.win,
            "dlg_preview": self.builder.get_object("dlg_preview")
        }

        logger.debug(f"Saving Window Geometry for {len(dialogs)} dialogs. From {getcaller(1)}")
        for name, dialog in dialogs.items():
            geom = WindowGeometry.fromDialog(dialog)
            if geom:
                geom.toConfig(self.userconfig, name)
        # don't do this since it writes out adjlists etc. which may mess with other apps
        # self.saveConfig(force=True)

    def restoreWindowGeometry(self):
        """Restores window geometries using a sequential, state-managed approach."""
        screen = self.mainapp.win.get_screen()
        prvw = self.builder.get_object("dlg_preview")
        showPreview = getattr(self, "showPDFmode", None) == "preview"

        self._setupPreviewWindow(prvw, showPreview)
        if showPreview:
            # bring the main window in front of the preview as soon as it is on screen, rather than
            # after both windows have been placed
            win = self.mainapp.win
            def raiseMain(*a):
                win.disconnect(hid[0])
                GLib.idle_add(lambda: win.present() and False)
                return False
            if win.get_mapped():
                GLib.idle_add(lambda: win.present() and False)
            else:
                hid = [win.connect("map-event", raiseMain)]

        tasks = [("ptxprint", self.mainapp.win, None)]
        if showPreview:
            tasks.append(("dlg_preview", prvw, self.pdf_viewer))

        def runNextTask(iterator):
            try:
                name, dialog, view = next(iterator)
                savedGeom = WindowGeometry.fromConfig(self.userconfig, name)
                # Chain the next task in the callback
                restorer = WindowRestorer(screen, dialog, name, savedGeom, onDoneCallback=lambda: windowCB(iterator, view))
                restorer.run()
            except StopIteration:
                # All tasks are done, now ensure main window has focus
                self._finishAndPresentMain()
                
        def windowCB(iterator, view):
            if view is not None:
                view.onmaximized()
            runNextTask(iterator)
            
        runNextTask(iter(tasks))

    def _setupPreviewWindow(self, prvw, showPreview):
        """Configures the preview window's state (visibility, modality, etc.)."""
        if not prvw:
            return
        try:
            if showPreview:
                prvw.set_modal(False)
                prvw.set_keep_above(False)
                prvw.set_transient_for(None)
                prvw.set_focus_on_map(False)
                if not prvw.get_visible():
                    prvw.show_all()
            elif prvw.get_visible():
                prvw.hide()
        except Exception as e:
            logging.warning(f"Error setting up preview window: {e}")

    def _finishAndPresentMain(self):
        """ Bring the main window to the front, once the windows have been put in place.
            (restoreWindowGeometry already raises it over the preview as soon as it is mapped.) """
        def present():
            win = self.mainapp.win
            if win.get_realized():      # not if PTXprint closed first (e.g. a short test replay)
                win.present()
            return False
        GLib.idle_add(present)
        
    def onPolyglotLayoutFocusOut(self, a, b):
        if self.gtkpolyglot is not None:
            self.gtkpolyglot.update_layout_preview()

    def onSpinnerClicked(self, btn, foo):
        self.highlightwidget('s_autoupdatedelay')
        self.mainapp.win.present()
        
    def onAnalysisSettingsClicked(self, btn, foo):
        self.highlightwidget('s_spaceEms')
        self.mainapp.win.present()

    # Glade dialogs that handle their own close button (an earlier handler would stop theirs running)
    _ownDeleteHandlers = {"dlg_preview", "dlg_makeTatweelRule"}

    def _hideDialogsOnDelete(self):
        """ The builder's dialogs are made once and reused, so their X must hide them, never destroy
            them: a destroyed one comes back as an empty box until PTXprint is restarted. run()
            protects a dialog only while it waits, not if the work after it fails before hide(). """
        for obj in self.builder.get_objects():
            if not isinstance(obj, Gtk.Dialog) or obj.get_parent() is not None:
                continue
            if Gtk.Buildable.get_name(obj) in self._ownDeleteHandlers:
                continue
            obj.connect("delete-event", lambda d, *a: d.hide_on_delete())

    def onPreviewDeleteEvent(self, widget, event): # PDF Preview dialog (X button)
        widget.hide()  # Hide the dialog instead of destroying it
        return True    # Returning True prevents the default destroy behavior

    def onGenerateReportClicked(self, btn):
        fpath = self.runReport()
        if fpath is not None:
            startfile(fpath)

    def addMapsClicked(self, btn):
        self.mapcntr = 0
        self.mapusfm = []
        self.mappics = []           # pictures added while the dialog is up, to take out on cancel
        dialog = self.builder.get_object("dlg_addMap")
        response = dialog.run()
        dialog.hide()
        if response != Gtk.ResponseType.OK:
            for p in self.mappics:  # "Add another" already put them in the list
                self.picinfos.remove(p)
            if len(self.mappics):
                self.picListView.load(self.picinfos)
            return
        if not self.builder.get_object("lb_mapFilename").get_label().startswith("<"):
            self.addAnotherMapClicked(None)
        if len(self.mapusfm):       # also maps added with "Add another" before OK
            mapbkid = self.get("fcb_ptxMapBook") 
            outfile = self.getBookSrcPath(mapbkid)
            if outfile is None:
                outfname = self.getBookFilename(mapbkid)
                outfile = os.path.join(self.project.srcPath(self.cfgid), outfname)
            new_map_usfm = "\n".join(self.mapusfm)
            # 1. If the file already exists, open in append mode ("a") and just add the new content
            if os.path.exists(outfile):
                with open(outfile, "a", encoding="utf-8") as outf:
                    outf.write("\n" + new_map_usfm)
            else:
                # 2. If it does not exist, create it
                title = "Maps"
                os.makedirs(os.path.dirname(outfile), exist_ok=True)    # config may not be saved yet
                with open(outfile, "w", encoding="utf-8") as outf:
                    outf.write("\\id {0} Maps index\n\\h {1}\n\\toc3 {1}\n\\mt1 {1}\n".format(mapbkid, title))
                    outf.write(new_map_usfm)
            self.set('c_inclMaps', True)
            self.updateBooklist4maps(None)

    def updateBooklist4maps(self, btn):
        bkid = self.get("fcb_ptxMapBook") or "XXM"
        lsbooks = self.builder.get_object("ls_books")
        if self.get('c_inclMaps', False):
            if bkid not in (row[0] for row in lsbooks):
                lsbooks.append([bkid])
            bl = self.getBooks()
            self.set("r_book", "multiple")
            if bkid not in bl:
                bls = " ".join(bl)+ " " + bkid
                self.set('ecb_booklist', bls)
            self.saveConfig(force=True)
            self.doStatus(_("Maps added to: {}").format(bkid))
        else:
            bl = self.getBooks()
            if (self.get("r_book") or "multiple") and bkid in bl:
                bls = self.get('ecb_booklist', "")
                bls = re.sub(f"\\s?{bkid}\\s?"," ",bls)
                self.set('ecb_booklist', bls)
                self.saveConfig(force=True)
                self.doStatus(_("Maps book ({}) removed from list of books to print.").format(bkid))
    
    def onSelectMapClicked(self, btn_selectMap):
        picroot = self.project.path
        for a in ("figures", "Figures", "FIGURES"):
            picdir = os.path.join(picroot, a)
            if os.path.exists(picdir):
                break
        else:
            picdir = picroot
        def update_preview(dialog):
            picpath = dialog.get_preview_filename()
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(picpath, 200, 300)
            except Exception as e:
                pixbuf = None

            return pixbuf
        mapfile = self.fileChooser(_("Choose Map Image"),
                                  filters={"Images": {"patterns": ['*.tif', '*.png', '*.jpg', '*.pdf'], "mime": "application/image"}},
                                   multiple=False, basedir=picdir, preview=update_preview)
        if mapfile is not None:

            fpath = str(mapfile[0])
            self.builder.get_object("lb_mapFilename").set_label(fpath)
            if fpath is not None and os.path.exists(fpath):
                if self.picrect is None:
                    picframe = self.builder.get_object("fr_mapPreview")
                    self.picrect = picframe.get_allocation()
                if self.picrect.width > 10 and self.picrect.height > 10:
                    try:
                        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(fpath, self.picrect.width - 6, self.picrect.height - 6)
                    except GLib.GError:
                        pixbuf = None
                    self.setPreview(pixbuf, tooltip=fpath)
                else:
                    self.setPreview(None)
            else:
                self.setPreview(None)

    def setPreview(self, pixbuf, tooltip=None):
        pic = self.builder.get_object("img_mapPreview")
        if pixbuf is None:
            pic.clear()
            tooltip = ""
        else:
            pic.set_from_pixbuf(pixbuf)
        if tooltip is not None:
            pic.set_tooltip_text(tooltip)
            self.builder.get_object("img_mapPreview").set_tooltip_text(tooltip)

    def addAnotherMapClicked(self, btn):
        mapfile = self.get("lb_mapFilename")
        if not len(mapfile):
            return
        caption = self.get("t_mapCaption")
        size = self.get("fcb_sbSize", "page")
        posn = self.get("t_mapPgPos", "Pc")
        scale = self.get("s_mapScale", 1.0)
        rotate = self.get("fcb_mapRotate")
        x = "rotated {}".format(rotate) if rotate != '0' else ""
        mapbk = self.get("fcb_ptxMapBook", "XXM")
        mapcntr = 1
        if os.path.exists(mapfile):
            while True:
                anchor = f"{mapbk} map{mapcntr:02d}"
                if not self.picinfos.find(anchor=anchor):
                    break
                mapcntr += 1
            p = self.picinfos.addpic(anchor=anchor, caption=caption, srcfile=mapfile, src=os.path.basename(mapfile),
                                     size=size, pgpos=posn, scale=scale, **{"x-xetex": x}, sync=True)
            self.set("nbk_PicList", 1)
            self.picListView.add_row(p)
            getattr(self, 'mappics', []).append(p)
            self.mapusfm.append(f'\\pb\n\\zfiga |id="{anchor[4:]}" rem="{caption}"\\*') # fixme for polyglot

        # Clear the form, ready for the next map to be selected
        self.builder.get_object("lb_mapFilename").set_label(_("<== Select an image file of the map to be added (.png, .jpg, .pdf, .tif)"))
        self.builder.get_object("t_mapCaption").set_text("")
        self.setPreview(None)

    def locateOptionsChanged(self, foo):
        if self.loadingConfig:
            return
        self.pdf_viewer.updatePageNavigation()

    def onInstallBSBclicked(self, btn):
        logger.debug("Installing BSB...")
        tdir = self.prjTree.findWriteable()
        prjid = "BSB"
        zipfile = os.path.join(getResourcesDir(), "bsb.zip")
        if UnpackBundle(zipfile, prjid, tdir):
            self._selectProject(prjid, tdir)
            logger.debug("Done installing the Berean Standard Bible")
        dialog = self.builder.get_object("dlg_DBLbundle")
        dialog.hide()

    def onPDFviewerTabChanged(self, widget, parent, page):
        self.pdf_viewer.onTabChange(page)

    def onCreateDiffClicked(self, w):
        if self.get("c_createDiff"):
            self.checkDiffPDF(announce=True)
        else:
            self.pdf_viewer.clear(view="diff", remove=True)
            diffname = self.baseTeXPDFnames(diff=True)[1]+".pdf"
            diffpath = os.path.join(self.project.printPath(None), diffname)
            if os.path.exists(diffpath):
                os.remove(diffpath)
                self.doStatus(_("Removed _diff file"))
            self.pdf_viewer.selectTab("content")

    def pauseNoUpdate(self):
        w = self.builder.get_object("c_noupdate")
        if w.get_inconsistent():
            return
        self.noupdate_state = self.get("c_noupdate")
        self.set("c_noupdate", False)
        if self.noupdate_state:
            w.set_inconsistent(True)

    def unpauseNoUpdate(self):
        w = self.builder.get_object("c_noupdate")
        if not w.get_inconsistent():
            return
        w.set_inconsistent(False)
        self.set("c_noupdate", self.noupdate_state)

    def onNoUpdateClicked(self, w):
        if w.get_inconsistent():
            w.set_inconsistent(False)
        # PTXprint pauses and restores this check box from code (at the end of every config load, around
        # prints and errors), which fires this too. Only the user ticking it may switch the Colophon off,
        # or the saved setting is lost on every restart (#1270). A real click leaves the box focused.
        if not w.has_focus():
            return
        if self.get("c_noupdate") and self.get("c_colophon"):
            self.set("c_colophon", False)
            self.doStatus(_("Colophon updates have also been disabled in 'Layout Only' mode"))

    def _fillBooks(self):
        """ What a fill works on: the books, or for a module its file, which is filled as one job """
        if self.get("r_book") == "module":
            return self.getBooks(files=True)
        return self.getBooks()

    def _onFillPagesClicked(self, resume=False, analyse=False):
        self.saveAdjlists()
        # save shared files once here; the parallel fill workers must not rewrite them
        self.savePics()
        self.saveStyles()
        mprint = getattr(self, 'mprint', None)
        if mprint is not None:
            self.mprint.terminate()
        numproc = int(self.get("s_maxproc"))
        if numproc == 0:
            numproc = 1
        self.mprint = MultiPrint(numproc=numproc, progress=True)

        args = argparse.Namespace(**vars(self.args))
        args.restart = resume
        args.analyse = analyse
        tout = float(self.get("s_pbtimeout")) * 60
        if tout < 1:
            tout = None
        build_params = BuildParams(
                prjtree = self.prjTree,
                config = self.userconfig,
                macrosdir = self.scriptsdir,
                scriptsdir = self.scriptsdir,
                args = args,
                restart = resume,
                pid = self.project.prjid,
                guid = self.project.guid,
                cfgid = self.cfgid,
                timeout = tout,
                loglevel = int(getattr(logging, args.logging.upper(), args.logging)) if args.logging else None)
        bks = self._fillBooks()
        # the window is not modal: the user may change project or config before this finishes
        self._fillTarget = (self.project.prjid, self.cfgid, list(bks))
        self.mprint.submit_fill_jobs(bks, build_params, stop=False)
        self.mprint.start_clock()
        # Poll for progress events every 100 ms — simpler and more reliable
        # on Windows than io_add_watch + socketpair.
        if getattr(self, '_progress_watch_id', None) is not None:
            GLib.source_remove(self._progress_watch_id)
        self._progress_watch_id = GLib.timeout_add(1000, self._pollFillProgress)
        if self.bkProgressDlg is None:
            self.bkProgressDlg = BookProgressDialog(self.mainapp.win, self)  
        self.bkProgressDlg.populate(bks, mode="analyse" if analyse else "fill")

    def onAnalyseOnlyClicked(self, widget, *a):
        self._onFillPagesClicked(analyse=True)

    def onResumeFillClicked(self, widget, *a):
        self._onFillPagesClicked(resume=True)

    def onRestartFillClicked(self, widget, *a):
        # Start Fill throws away every adjustment in these books, so check first if there are any
        adjusted = []
        for bk in self.getBooks():
            adj = self.get_adjlist(bk, save=False)
            n = adj.adjustedCount() if adj is not None else 0
            if n:
                adjusted.append(f"{bk} ({n})")
        if adjusted and not self.msgQuestion(_("Throw away existing adjustments?"),
                _("These books already have paragraph adjustments: {0}\n\n"
                  "Start Fill begins again from scratch and throws them all away, including any you made by hand. "
                  "To keep them and only fill the pages that still need it, use Resume Fill instead.\n\n"
                  "Throw them away and start again?").format(", ".join(adjusted))):
            return
        self._onFillPagesClicked(resume=False)

    def _pollFillProgress(self):
        """GLib.timeout_add callback: drain all pending progress events."""
        mprint = getattr(self, 'mprint', None)
        q = None if mprint is None else mprint.progress_q
        if q is None:
            self._progress_watch_id = None
            return GLib.SOURCE_REMOVE
        mprint.sample_usage()
        cpuSecs = mprint.totalCpuSecs
        elapsed = time.time() - mprint.time
        try:
            while True:
                event = q.get_nowait()
                if event is not None:
                    self._fill_progress(event, cpuSecs=cpuSecs, elapsed=elapsed)
        except queue.Empty:
            self._fill_progress(None, cpuSecs=cpuSecs, elapsed=elapsed)

        if mprint.is_finished():
            self._progress_watch_id = None
            self.bkProgressDlg.finished()
            mprint.teardown()
            target = getattr(self, '_fillTarget', None)
            if target is not None and target[:2] != (self.project.prjid, self.cfgid):
                # don't reload, save or print whatever is open now in place of what was filled
                self.doStatus(_("Finished filling {} ({}): open it and print to see the result").format(target[0], target[1]))
                return GLib.SOURCE_REMOVE
            for i, bk in enumerate(self._fillBooks()):
                self.adjlists.pop(bk, None)
                a = self.get_adjlist(bk, save=False)
                if i == 0:
                    self.adjView.set_model(a)
            qr = self.get("c_quickRun")
            self.set("c_quickRun", False)
            self.onOK(None)
            self.set("c_quickRun", qr)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def onFillCancelled(self):
        # Workers stop cooperatively after their current layout run; queued books are skipped.
        # _pollFillProgress tears the pool down once every job has returned.
        if self.mprint is not None:
            self.mprint.cancel()

    def _fill_progress(self, event, cpuSecs=0., elapsed=0.):
        if self.bkProgressDlg is None:
            return
        self.bkProgressDlg.updateEvent(event, cpuSecs=cpuSecs, elapsed=elapsed)

    def isFilling(self):
        """ True while an Analyse & Fill run is under way """
        return getattr(self, '_progress_watch_id', None) is not None

    def refreshFillerBooks(self, force=False):
        """ Show the books in What to Print in the Analyse & Fill window. The bars are only
            rebuilt when the book list has changed (so the last run's results stay visible
            for the same books), never during a run, and only while the window is shown
            unless force is set. """
        dlg = getattr(self, 'bkProgressDlg', None)
        if dlg is None or self.isFilling() or not (force or dlg.window.get_visible()):
            return
        bks = list(self._fillBooks())
        if bks != list(dlg._cells.keys()):
            dlg.populate(bks, running=False)

    def onProgressMonitorToggle(self, widget, *a):
        if self.bkProgressDlg is None:
            self.bkProgressDlg = BookProgressDialog(self.mainapp.win, self)
        dlg = self.bkProgressDlg
        if getattr(self, '_relatchingFill', False):
            return
        if widget.get_active():
            self.refreshFillerBooks(force=True)
            dlg.show()
        elif dlg.window.get_visible() and not dlg.isForeground():
            # open but behind other windows: the first click brings it forward, the next closes it
            self._relatchingFill = True
            try:
                widget.set_active(True)
            finally:
                self._relatchingFill = False
            dlg.show()
        else:
            dlg.hide()

    def onRunTutorial(self, btn):
        GtkTester.tutorialFromUser(self)

    def onConfigWizardClicked(self, widget):
        launchWizard(self, parentWindow=self.builder.get_object("mainapp_win"),
             projectDir=self.project.path, configName=self.cfgid,
             ptxprintVersion=VersionStr, onApply=lambda _: self.saveConfig())

    def onStartTestRecording(self, btn):
        if self.args.capture:
            raise Exception("--capture was specified on the command line, so test recording is already in progress.")

        if btn.get_active():    # testing has just been turned on
            if self.testing is None:
                self.testing = GtkTester.recordFromUser(self)
                if self.testing is None:        # no file chosen
                    btn.set_active(False)
        else:  # testing has just been turned off
            self.finalise_testing()

    def finalise_testing(self):
        if self.testing is None:
            return
        self.testing.stopRecording()
        self.testing.setid(self.project, self.cfgid)
        self.testing.finalise()
        self.testing = None
        self.builder.get_object("c_testrecording").set_active(False)

    def onPublicationsClicked(self, *a):
        pass

    def onAddPub(self, *a):
        pass

    def onRmPub(self, *a):
        pass
    
