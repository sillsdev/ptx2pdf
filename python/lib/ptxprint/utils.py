import gettext
import locale, codecs, traceback
import os, sys, re, pathlib, zipfile
if sys.platform.startswith("win"):
    import winreg, ctypes
    from ctypes import wintypes
import xml.etree.ElementTree as et
from ptxprint.pdfrw.pdfreader import PdfReader
from ptxprint.pdfrw.uncompress import uncompress
from ptxprint.changes import runChanges as crunChanges
from shutil import copy2
from inspect import currentframe
from struct import unpack
from dataclasses import dataclass, field
from typing import Any, Optional, Callable, Literal
import contextlib, pickle, gzip, hashlib
import regex
import threading
from subprocess import check_output, call
import logging

try:
    import platformdirs
    appdirs = platformdirs
except ModuleNotFoundError:
    import appdirs

logger = logging.getLogger(__name__)

# Bump this number up in order to reset everyone's Cached files
DataVersion = 7

# For future Reference on how Paratext treats this list:
# G                                     M M                         RT                P        X      FBO    ICGTND          L  OT X NT DC  -  X Y  -  Z  --  L
# E                                     A A                         EO                S        X      RAT    NNLDDA          A  
# N                                     L T                         VB                2        ABCDEFGTKH    TCOXXG          O  39+1+27+18+(8)+7+3+(4)+6+(10)+1 = 124
# 1111111111111111111111111111111111111110111111111111111111111111111111111111111111111000000001111111111000011111100000000001  CompleteCanon (all books possible)

# 0000000001111111111222222222233333333334444444444555555555566666666667777777777888888888899999999991AAAAAAAAAABBBBBBBBBBCCCC
# 1234567890123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890012345678901234567890123
#                                                                                                    0
_bookslist = """GEN|50 EXO|40 LEV|27 NUM|36 DEU|34 JOS|24 JDG|21 RUT|4 1SA|31 2SA|24 1KI|22 2KI|25 1CH|29 2CH|36 EZR|10 NEH|13
        EST|10 JOB|42 PSA|150 PRO|31 ECC|12 SNG|8 ISA|66 JER|52 LAM|5 EZK|48 DAN|12 HOS|14 JOL|3 AMO|9 OBA|1 JON|4 MIC|7 NAM|3
        HAB|3 ZEP|3 HAG|2 ZEC|14 MAL|4 ZZZ|0
        MAT|28 MRK|16 LUK|24 JHN|21 ACT|28 ROM|16 1CO|16 2CO|13 GAL|6 EPH|6 PHP|4 COL|4
        1TH|5 2TH|3 1TI|6 2TI|4 TIT|3 PHM|1 HEB|13 JAS|5 1PE|5 2PE|3 1JN|5 2JN|1 3JN|1 JUD|1 REV|22
        TOB|14 JDT|16 ESG|10 WIS|19 SIR|51 BAR|6 LJE|1 S3Y|1 SUS|1 BEL|1 1MA|16 2MA|15 3MA|7 4MA|18 1ES|9 2ES|16 MAN|1 PS2|1
        ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 XXA|999 XXB|999 XXC|999 XXD|999 XXE|999 XXF|999 XXG|999 FRT|0 BAK|999 OTH|999 XXM|0 XXS|0 ZZZ|0 
        ZZZ|0 ZZZ|0 INT|999 CNC|999 GLO|999 TDX|999 NDX|999 DAG|14 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 LAO|1"""
        
_hebOrder = ["GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "1SA", "2SA", "1KI", "2KI", "ISA", "JER", "EZK", "HOS", "JOL", "AMO",
             "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL", "PSA", "PRO", "JOB", "SNG", "RUT", "LAM", "ECC", "EST", 
             "DAN", "EZR", "NEH", "1CH", "2CH"]
             
_endBkCodes = {'XXG':'100', 'FRT':'A0', 'BAK':'A1', 'OTH':'A2', 'INT':'A7', 'CNC':'A8', 'GLO':'A9',
               'TDX':'B0', 'NDX':'B1', 'DAG':'B2', 'LAO':'C3', 'XXM': '101', 'XXS': '102'} 

_allbooks = ["FRT", "INT", 
            "GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "RUT", "1SA", "2SA", "1KI", "2KI", "1CH", "2CH", "EZR", "NEH", "EST",
            "JOB", "PSA", "PRO", "ECC", "SNG", "ISA", "JER", "LAM", "EZK", "DAN", "HOS", "JOL", "AMO", "OBA", "JON", "MIC", "NAM",
            "HAB", "ZEP", "HAG", "ZEC", "MAL", 
            "TOB", "JDT", "ESG", "WIS", "SIR", "BAR", "LJE", "S3Y", "SUS", "BEL", 
            "1MA", "2MA", "3MA", "4MA", "1ES", "2ES", "MAN", "PS2", "DAG", "LAO",
            "MAT", "MRK", "LUK", "JHN", "ACT", "ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT",
            "PHM", "HEB", "JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD", "REV", 
            "XXA", "XXB", "XXC", "XXD", "XXE", "XXF", "XXG", "XXS", "XXM",
            "GLO", "TDX", "NDX", "CNC", "OTH", "BAK"]

nonScriptureBooks = ["FRT", "INT", "GLO", "TDX", "NDX", "CNC", "OTH", "BAK", 
            "XXA", "XXB", "XXC", "XXD", "XXE", "XXF", "XXG", "XXM", "XXS"]

_bookCategories = {
    "Pentateuch": ["GEN", "EXO", "LEV", "NUM", "DEU"],
    "OT_Historical": ["JOS", "JDG", "RUT", "1SA", "2SA", "1KI", "2KI", "1CH", "2CH", "EZR", "NEH", "EST"],
    "Wisdom": ["JOB", "PSA", "PRO", "ECC", "SNG"],
    "Major_Prophets": ["ISA", "JER", "LAM", "EZK", "DAN"],
    "Minor_Prophets": ["HOS", "JOL", "AMO", "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL"],
    "Gospels": ["MAT", "MRK", "LUK", "JHN"],
    "Acts": ["ACT"],
    "Pauline_Epistles": ["ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM"],
    "General_Epistles": ["HEB", "JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD"],
    "Apocalyptic": ["REV"],
    "Deuterocanon": ["TOB", "JDT", "ESG", "WIS", "SIR", "BAR", "LJE", "S3Y", "SUS", "BEL", 
                     "1MA", "2MA", "3MA", "4MA", "1ES", "2ES", "MAN", "PS2", "DAG", "LAO",],
    "Extra_Material": ["FRT", "INT", "XXA", "XXB", "XXC", "XXD", "XXE", "XXF", "XXG", "BAK", "OTH", "CNC", "GLO", "TDX", "NDX"],
    "Unique_Extras": ["XXM", "XXS"],
}

_bookToCategory = {
    book_code: category
    for category, books in _bookCategories.items()
    for book_code in books
}

_categoryColors = {
    # Category:           {"normal": "lighter_bg", "checked": "darker_bg_for_checked", "text": "text_color"}
    "Pentateuch":         {"normal": "#E3F2FD", "checked": "#BBDEFB", "text": "#000000"}, # Very Light Blue
    "OT_Historical":      {"normal": "#E8F5E9", "checked": "#C8E6C9", "text": "#000000"}, # Very Light Green
    "Wisdom":             {"normal": "#FFFDE7", "checked": "#FFF9C4", "text": "#000000"}, # Very Light Yellow
    "Major_Prophets":     {"normal": "#FFEBEE", "checked": "#FFCDD2", "text": "#000000"}, # Very Light Red
    "Minor_Prophets":     {"normal": "#F3E5F5", "checked": "#E1BEE7", "text": "#000000"}, # Very Light Purple
    "Gospels":            {"normal": "#FFF8E1", "checked": "#FFECB3", "text": "#000000"}, # Very Light Amber
    "Acts":               {"normal": "#E0F7FA", "checked": "#B2EBF2", "text": "#000000"}, # Very Light Cyan
    "Pauline_Epistles":   {"normal": "#FCE4EC", "checked": "#F8BBD0", "text": "#000000"}, # Very Light Pink
    "General_Epistles":   {"normal": "#EDE7F6", "checked": "#D1C4E9", "text": "#000000"}, # Very Light Deep Purple
    "Apocalyptic":        {"normal": "#F5F5F5", "checked": "#E0E0E0", "text": "#000000"}, # Almost White/Grey
    "Deuterocanon":       {"normal": "#FBE9E7", "checked": "#FFCCBC", "text": "#000000"}, # Very Light Deep Orange
    "Extra_Material":     {"normal": "#FAFAFA", "checked": "#F0F0F0", "text": "#000000"}, # Neutral Grey
    "Unique_Extras":      {"normal": "#E0F2F1", "checked": "#B2DFDB", "text": "#000000"}, # Very Light Teal
    "Default":            {"normal": "#FAFAFA", "checked": "#EAEAEA", "text": "#000000"}
}

rtlScripts = "Arab Armi Avst Hebr Mand Mani Nkoo Phli Phlp Phnx Prti Samr Sarb Sogd Sogo Syrc Thaa Yezi".split()
nonSpacingScripts = "Khmr Laoo Mymr Thai".split()

def booknum(bookcode):
    if len(bookcode):
        if bookcode[0] in "ABC":
            return int(bookcode[1:]) + (ord(bookcode[0])-64) * 10 + 100
        else:
            return int(bookcode)
    else:
        return 0

_allbkmap = {k: i for i, k in enumerate(_allbooks)} 

allbooks = [b.split("|")[0] for b in _bookslist.split()] # if b != "ZZZ|0"]
books = dict((b.split("|")[0], i) for i, b in enumerate(_bookslist.split()) if b[-2:] != "|0")
bookcodes = dict((b.split("|")[0], "{:02d}".format(i+1)) for i, b in enumerate(_bookslist.split()[:99]) if b[-2:] != "|0")
bookcodes.update(_endBkCodes)
booknumbers = {k: booknum(v) for k, v in bookcodes.items()}
chaps = dict(b.split("|") for b in _bookslist.split())
oneChbooks = [b.split("|")[0] for b in _bookslist.split() if b[-2:] == "|1"]

def parseBookList(text, **kw):
    """ Parses a list of books/references (e.g. 'RUT JON', 'MAT 5:3-7:29').
        Returns (RefList, None) on success or (None, error message) on failure,
        so callers can warn the user rather than crash on a bad reference. """
    from usfmtc.reference import RefList
    kw.setdefault("bookranges", True)
    try:
        res = RefList(text, **kw)
    except SyntaxError as e:
        return (None, str(e))
    except ValueError as e:
        refs = re.findall(r"Ref\('([^']*)'\)", str(e))
        if len(refs) == 2:
            return (None, _("The range from {} to {} goes backwards. "
                            "The start of a range must come before its end.").format(*refs))
        return (None, str(e))
    bad = []
    for r in res:
        for ref in (r.first, r.last):
            if ref.book not in bookcodes:
                bad.append(_("Unknown book code: {}").format(ref.book))
                continue
            maxch = int(chaps.get(ref.book, "0"))
            ch = ref.chapter
            if maxch > 0 and ch is not None and ch > maxch:
                bad.append(_("{} only has {} chapters").format(ref.book, maxch))
    if len(bad):
        return (None, "\n".join(dict.fromkeys(bad)))
    return (res, None)

APP = 'ptxprint'

chgsHeader = """# This (changes.txt) file is for layout-specific changes (not affecting other layouts).
# More generic project-wide changes can be specified in PrintDraftChanges.txt.
include "../../../PrintDraftChanges.txt"
"""

@dataclass
class BuildParams:
    prjtree: Any
    config: Any
    macrosdir: str
    args: Any
    restart: bool
    pid: str
    guid: str
    cfgid: str
    scriptsdir: str
    timeout: Optional[int] = 0
    loglevel: Optional[int] = 0
    setupfn: Optional[Callable] = None
    setupargs: Optional[Any] = field(default=None, compare=False)
    resultfn: Optional[Callable] = None
    pubid: Optional[str] = None

@dataclass
class ProgressEvent:
    book:   str
    page:   int
    mode:   Literal["probe", "complete", "failed", "badpage", "goodpage", "page", "already_filled", "analysed"]
    msg:    Optional[str] = None
    total:  Optional[int] = None


_ = gettext.gettext
__file__ = os.path.abspath(__file__)

lang = None

def setup_i18n(i18nlang):
    global lang    
    localedir = pycodedir("mo")
    if i18nlang is not None:
        os.environ["LANG"] = i18nlang
        lang = i18nlang
    else:
        lang, enc = locale.getlocale()
        if lang is None:
            lang = "en"
    enc = "UTF-8"
    logger.debug(f"Loading locale for {lang}.{enc} from {localedir}")
    if sys.platform.startswith('win'):
        from ctypes import cdll, windll
        from ctypes.util import find_msvcrt
        putenv('LANG', lang)
        msvcrt = find_msvcrt()
        msvcrtname = str(msvcrt).split('.')[0] if '.' in msvcrt else str(msvcrt)
        cdll.LoadLibrary(msvcrt)._putenv('LANG={}'.format(lang))        
        windll.kernel32.SetEnvironmentVariableW("LANG", lang)
        libintl = cdll.LoadLibrary("libintl-8.dll")
        libintl.bindtextdomain(APP, localedir)
        libintl.textdomain(APP)
        locale.setlocale(locale.LC_ALL, '')
    else:
        locale.setlocale(locale.LC_ALL, (lang, enc))
        gettext.bindtextdomain(APP, localedir)
        os.environ["LANGUAGE"] = lang
        #gettext.bindtextdomain(APP, localedir)
    # print(f"Lang = ({lang}, {enc}) from {i18nlang} and LANG={os.environ['LANG']}")
    langs = {x: os.getenv(x, "") for x in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")}
    logger.debug(f"Langs are: {langs}")
    gettext.bindtextdomain(APP, localedir=localedir)
    gettext.textdomain(APP)
    if "_" in lang:
        lang = lang[:lang.find("_")].lower()
    
def uiLangCode(uilang, known):
    """ Which of the known language codes ('ar_SA', 'fr', ...) the UI language is: it may come with
        an encoding or a region, e.g. 'ar_SA.UTF-8', 'fr_FR'. None if none of them. """
    base = (uilang or "").split(".")[0].replace("-", "_")
    if base in known:
        return base
    short = base.split("_")[0].lower()
    for k in known:
        if k.split("_")[0].lower() == short:
            return k
    return None

def putenv(k, v):
    if sys.platform.startswith('win'):
        from ctypes import cdll
        from ctypes.util import find_msvcrt
        cdll.msvcrt._putenv('{}={}'.format(k, v))
    os.environ[k] = v
    
def getlang():
    global lang
    return lang.replace('-','_').split('_')

_outputPDFtypes = {"Screen" : "", "Digital" : "RGB", "Transparent" : "CMYK-Transparent",
                   "CMYK" : "CMYK", "Gray" : "BW", "Spot" : "Spot"}

def f_(s):
    frame = currentframe().f_back
    return eval("f'{}'".format(_(s)), dict(frame.f_locals), dict(frame.f_globals))

def calledme(s=0):
    res = traceback.format_stack(limit=s+2)[-s-2].strip()
    return res

def getcaller(count=0):
    frame = currentframe().f_back.f_back
    for i in range(count):
        frame = frame.f_back
    return f"{frame.f_code.co_name}({frame.f_code.co_filename}:{frame.f_lineno})"

def refKey(r, info=""):
    """ Returns (bknum, chap, versenum, book/glot, info, verseextra, extras) """
    # bk, glot, c, v, postv, extras
    m = re.match(r"^(\d\D\D|\D{3})?([A-Z]?)\s*(\d*)[.:]?(\d*)([^\s.]*?)\.?(\s+.*)?$", r)
    if m:
        bkid = m.group(1) or ""
        return (books.get(bkid[:3], 99)+1, int(m.group(3) or 0), int(m.group(4) or 0), m.group(2), info, m.group(5), m.group(6) or "")
    # bk, glot, postv, extras
    elif (m := re.match(r"^(\d\D\D|\D{3})?([A-Z]?)\s*(\S+)(\s+.*)?$", r)):
        bkid = m.group(1) or ""
        return (books.get(bkid[:3], 99)+1, 0, 0, m.group(2), info, m.group(3) or "",  m.group(4) or "")
    else:
        return (100, 0, 0, r, info, "", "")

def refSort(r, info=""):
    res = refKey(r, info=info)
    if res[1] == 0 and res[2] == 0 and len(res[5]):
        return (100, 0, 0, res[3], info, res[5], res[6])
    return res

def dediglotref(r):
    return re.sub(r'^([\dA-Z][A-Z]{2})[A-Z]', r"\1", r)

def coltotex(s):
    vals = s[s.find("(")+1:-1].split(",")
    try:
        return "x"+"".join("{:02X}".format(int(float(x))) for x in vals[:3])
    except (ValueError, TypeError):
        return ""

def coltoonemax(s):
    try:
        # 0-255 channel values map onto 0-1 by dividing by 255 (not 256), so that converting back
        # and forth (textocol) gives the same colour, rather than drifting a little each time.
        if "," in s:
            return [float(x)/255. for x in s[s.find("(")+1:-1].split(",")]
        elif " " in s:
            return [float(x) for x in s.split(" ")]
        elif s.startswith("#"):
            return [float(int(s[i:i+2], 16))/255. for i in range(1, 6, 2)]
        else:
            return [0.8, 0.8, 0.8]
    except (ValueError, TypeError):
        return [0.8, 0.8, 0.8]
        
def textocol(s):
    if s is None:
        vals = [0, 0, 0]
    elif s.startswith("x") or s.startswith("#"):
        try:
            vals = [int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)]
        except (ValueError, TypeError):
            vals = [0, 0, 0]
    elif " " in s:
        vals = [int(round(float(x) * 255)) for x in s.split(" ")]   # round, not truncate: see coltoonemax
    elif "rgb" in s:
        vals = [float(x) for x in s[s.find("(")+1:-1].split(",")]
    else:
        try:
            v = int(s)
        except (ValueError, TypeError):
            v = 0
        vals = []
        while v:
            vals.append(v % 256)
            v //= 256
        vals.extend([0] * (3 - len(vals)))
    return "rgb({0},{1},{2})".format(*vals)

_wincodepages = {
    'cp950' : 'big5',
    'cp951' : 'big5hkscs',
    'cp20932': 'euc_jp',
    'cp954':  'euc_jp',
    'cp20866': 'ko18_r',
    'cp20936': 'gb2312',
    'cp10000': 'mac_roman',
    'cp10002': 'big5',
    'cp10006': 'mac_greek',
    'cp10007': 'mac_cyrillic',
    'cp10008': 'gb2312',
    'cp10029': 'mac_latin2',
    'cp10079': 'mac_iceland',
    'cp10081': 'mac_turkish',
    'cp1200':  'utf_16_le',
    'cp1201':  'utf_16_be',
    'cp12000': 'utf_32',
    'cp12001': 'utf_32_be',
    'cp65000': 'utf_7',
    'cp65001': 'utf_8'
}
_wincodepages.update({"cp{}".format(i+28590) : "iso8859_{}".format(i) for i in range(2, 17)})

def wincpaliases(enc):
    if enc in _wincodepages:
        return codecs.lookup(_wincodepages[enc])
    return None

codecs.register(wincpaliases)

def universalopen(fname, rewrite=False, cp=65001):
    """ Opens a file with the right codec from a small list and perhaps rewrites as utf-8 """
    encoding = "cp{}".format(cp) if str(cp) != "65001" else "utf-8"
    try:
        codecs.lookup(encoding)
    except LookupError:         # a codepage we don't know
        encoding = "utf-8"
    fh = open(fname, "r", encoding=encoding)
    try:
        fh.readline()
        fh.seek(0)
        return fh
    except ValueError:
        pass
    try:
        fh = open(fname, "r", encoding="utf-16")
        fh.readline()
        failed = False
    except UnicodeError:
        failed = True
    if failed:
        try:
            fh = open(fname, 'r', encoding="cp1252")
            fh.readline()
            failed = False
        except UnicodeError:        # callers expect a file, so give them what we can
            logger.warning(f"Can't work out the encoding of {fname}, reading it as UTF-8")
            fh = open(fname, 'r', encoding="utf-8", errors="replace")
    fh.seek(0)
    if rewrite:
        dat = fh.readlines()
        fh.close()
        with open(fname, "w", encoding="utf-8") as fh:
            for d in dat:
                fh.write(d)
        fh = open(fname, "r", encoding="utf-8", errors="ignore")
    return fh

def print_traceback(f=None):
    traceback.print_stack(f=f)

def startfile(fpath):
    if os.path.exists(fpath):
        if sys.platform.startswith("win"):
            os.startfile(fpath)
        elif sys.platform == "darwin": # macOS
            call(['open', fpath])
        else: # assume Linux / Unix
            call(['xdg-open', fpath])

def getPDFconfig(fname):
    if str(fname).lower().endswith(".zip"):
        with open(fname, "rb") as inf:
            dat = inf.read()
        return dat
    trailer = PdfReader(fname)
    p = trailer.Root.PieceInfo
    if p is None:
        return None
    pp = p.ptxprint
    if pp is None:
        return None
    pd = pp.Private
    if not isinstance(pd, bytes):
        uncompress([pd], leave_raw=True)
        try:
            return pd.stream
        except AttributeError:
            return None
    return None

if sys.platform.startswith("win"):
    import winreg, ctypes
    kernel32 = ctypes.windll.kernel32

    def openkey(path):
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\\" + path.replace("/", "\\"))
        except FileNotFoundError:
            k = None
        return k

    def queryvalue(base, value):
        return winreg.QueryValueEx(base, value)[0]

    def attach_console():
        if kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", buffering=1)
            sys.stderr = open("CONOUT$", "w", buffering=1)
            return True
        return False
else:
    def openkey(path, doError=None):
        basepath = os.path.expanduser("~/.config/paratext/registry/LocalMachine/software")
        valuepath = os.path.join(basepath, path.lower(), "values.xml")
        if not os.path.exists(valuepath):
            return None
        doc = et.parse(valuepath)
        return doc

    def queryvalue(base, value):
        res = base.getroot().find('.//value[@name="{}"]'.format(value))
        if res is None:
            return ""
        else:
            return res.text

    def attach_console():
        return False

def saferelpath(p, r="."):
    if p is None or not len(str(p)):
        return p
    try:
        res = os.path.relpath(p, r)
    except ValueError:      # different drives on Windows
        return p
    return res.rstrip("/")

def pycodedir(*subdirs):
    logger.debug(f"pycodedir {subdirs}")
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, 'ptxprint', *subdirs)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), *subdirs))

def pt_bindir():
    basedir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
    if not os.path.exists(basedir):
        basedir = os.path.abspath(os.path.dirname(__file__))
    res = getattr(sys, '_MEIPASS', None)
    res = basedir if res is None else os.path.join(res, 'ptxprint')
    logger.debug(f"pt_bindir= {res}")
    return res

def _dir_has_projects(path):
    """Return True if path contains at least one apparent Paratext project directory."""
    try:
        for d in os.listdir(path):
            p = os.path.join(path, d)
            if not os.path.isdir(p):
                continue
            if any(os.path.exists(os.path.join(p, f)) for f in ('Settings.xml', 'ptxSettings.xml')):
                return True
            try:
                if any(f.lower().endswith('.sfm') for f in os.listdir(p)):
                    return True
            except OSError:
                pass
    except OSError:
        pass
    return False


def find_pt_candidates():
    """Return a list of dicts {'path': str, 'label': str, 'has_projects': bool}
    for every Paratext projects directory found on this machine.
    Candidates are deduplicated by resolved absolute path.
    """
    seen = set()
    candidates = []

    def _add(path, label):
        if not path:
            return
        path = str(path)
        if not os.path.isdir(path):
            return
        real = os.path.realpath(os.path.abspath(path))
        if real in seen:
            return
        seen.add(real)
        has = _dir_has_projects(path)
        candidates.append({'path': path, 'label': label, 'has_projects': has})
        logger.debug(f"Found Paratext candidate: {path!r} ({label}, has_projects={has})")

    # Paratext 10 Studio (Linux/macOS)
    pt10base = os.path.join(os.path.expanduser("~/.paratext-10-studio"), "projects", "Paratext 9 Projects")
    _add(pt10base, "Paratext 10 Studio")

    # Windows registry (Paratext 8/9)
    ptob = openkey("Paratext/8")
    if ptob is not None:
        reg_path = queryvalue(ptob, 'Settings_Directory')
        if reg_path:
            _add(reg_path, "Paratext (registry)")

    # Filesystem scan
    if sys.platform.startswith("win"):
        for v in ('9', '8'):
            for d in map(chr, range(ord('C'), ord('Z') + 1)):
                if os.path.exists("{}:\\".format(d)):
                    _add("{}:\\My Paratext {} Projects".format(d, v),
                         "Paratext {} Projects (drive {})".format(v, d))
    elif sys.platform.startswith("darwin"):
        for v in ('9', '8'):
            _add(os.path.expanduser("~/Library/Application Support/paratextlite/Paratext{}Projects".format(v)),
                 "Paratext {} Projects".format(v))
    else:
        # Linux — check both naming conventions Paratext uses
        for v in ('9', '8'):
            _add(os.path.expanduser("~/My Paratext {} Projects".format(v)),
                 "Paratext {} Projects".format(v))
            _add(os.path.expanduser("~/Paratext{}Projects".format(v)),
                 "Paratext {} Projects".format(v))
        _add(os.path.expanduser("~/My Paratext Projects"), "Paratext Projects")

    if not candidates:
        logger.debug("No Paratext project directories found on this machine")
    return candidates


def get_ptsettings():
    """Legacy wrapper — returns the path of the first candidate found, or None."""
    candidates = find_pt_candidates()
    return candidates[0]['path'] if candidates else None

def get_gitver(gitdir=None, version=None):
    if gitdir is None:
        if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
            return version
        gitdir = os.path.join(os.path.dirname(__file__), '..', '..', '..', '.git')
        if not os.path.exists(gitdir):
            return version
    try:
        with open(os.path.join(gitdir, 'HEAD')) as inf:
            l = inf.readline()
            try:
                ref = l[l.index(":")+1:].strip()
            except ValueError:
                return version
    except NotADirectoryError:
        return version
    refpath = os.path.join(gitdir, *ref.split("/"))
    if not os.path.exists(refpath):
        packedrefsfile = os.path.join(gitdir, "packed-refs")
        if not os.path.exists(packedrefsfile):
            return version
        with open(packedrefsfile) as inf:
            for l in inf.readlines():
                if l.startswith("#"):
                    continue
                b = l.strip().split(" ")
                if b[1] == ref:
                    return b[0][:8]
        return version
    with open(refpath) as inf:
        res = inf.readline().strip()[:8]
    if version is not None:
        res = f"{version}-g{res}"
    return res

headermappings = {
    "First Reference":           r"\firstref",
    "Last Reference":            r"\lastref",
    "Reference Range":           r"\rangeref",
    "Page Number":               r"\pagenumber",
    r"Book (\h)":                r"\book",
    r"Book Alt (\h1)":           r"\bookalt",
    "<Enter ID>":                r"\hrsmins",   # old configs saved this (stray glade item id); must precede the next line
    "Time (HH:MM)":              r"\hrsmins",
    "Date (YYYY-MM-DD)":         r"\isodate",
    "Date and Time":             r"\isodate\ \hrsmins",
    r"Printed on \isodate":      r"Printed\ on\ \isodate",  # old left-header id (unescaped spaces); must precede the next line
    "Printed on YYYY-MM-DD":     r"Printed\ on\ \isodate",
    "-empty-":                   r"\empty"
}

polyglotCodes = "LRABCDEFG"

def hdrColumn(v):
    """ The diglot/polyglot column (L, R, A-G) a header/footer item comes from.
        Configs from before polyglot headers say Pri/Sec instead. """
    v = (v or "").strip()
    if v == "Sec":
        return "R"
    if len(v) == 1 and v in polyglotCodes:
        return v
    return "L"

def localhdrmappings():
    return {
        _("First Reference"):           r"\firstref",
        _("Last Reference"):            r"\lastref",
        _("Reference Range"):           r"\rangeref",
        _("Page Number"):               r"\pagenumber",
        _(r"Book (\h)"):                r"\book",
        _(r"Book Alt (\h1)"):           r"\bookalt",
        _("Time (HH:MM)"):              r"\hrsmins",
        _("Date (YYYY-MM-DD)"):         r"\isodate",
        _("Date and Time"):             r"\isodate\ \hrsmins",
        _("Printed on YYYY-MM-DD"):     r"Printed\ on\ \isodate",
        _("-empty-"):                   r"\empty"
    }

def local2globalhdr(s):
    revglobal = {v:k for k,v in headermappings.items()}
    mkr = localhdrmappings().get(s, None)
    if mkr is not None:
        return revglobal.get(mkr, mkr)
    else:
        return s

def global2localhdr(s):
    revlocal = {v:k for k,v in localhdrmappings().items()}
    mkr = headermappings.get(s, None)
    if mkr is not None:
        return revlocal.get(mkr, mkr)
    else:
        return s

def asfloat(v, d):
    try:
        return float(v)
    except (ValueError, TypeError):
        return d

def strtobool(s):
    if isinstance(s, bool):
        return s
    return s.lower() in ('true', '1', 't')

def pluralstr(s, l):
    """CLDR plural rules"""
    if len(l) == 0:
        return ""
    elif len(l) == 1:
        return l[0]
    elif str(len(l)) in s:
        return s[str(len(l))].format(*l)
    if "end" in s:
        curr = s["end"].format(l[-2], l[-1])
        l = l[:-2]
    if "middle" in s:
        while len(l) > 1:
            curr = s["middle"].format(l.pop(), curr)
    if "start" in s:
        curr = s["start"].format(l[0], curr)
    elif "middle" in s:
        curr = s["middle"].format(l[0], curr)
    return curr

def multstr(template, lang, num, text, addon=""):
    if str(num) in template:
        res = template[str(num)].format(text)
    elif num > 1 and "mult" in template:
        res = template["mult"].format(text)
    else:
        res = ""
    if len(addon):
        res += " " + addon
    return res

def swapext(s, pref=None, ext=None, withpref=None, withext=None):
    base, extf = os.path.splitext(s)
    if pref is not None and base.endswith(pref):
        base = base[:-len(pref)]
    if withpref is not None:
        base += withpref
    if ext is not None and (ext.startswith(".") and extf == ext \
                            or not ext.startswith(".") and extf[1:] == ext):
        extf = ""
    if withext is not None:
        extf += withext
    return base + extf

def f2s(x, dp=3) :
    res = ("{:." + str(dp) + "f}").format(x)
    if res.endswith("." + ("0" * dp)) :
        return res[:-dp-1]
    res = re.sub(r"0*$", "", res)
    if res == "":
        res = "0"
    return res

def ustr(x):
    res = re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m:chr(int(m.group(1), 16)), x)
    res = re.sub(r"\\U([0-9A-Fa-f]{4})", lambda m:chr(int(m.group(1), 16)), res)
    return res

def runChanges(changes, bk, dat, errorfn=None):
    res = crunChanges(changes, dat, bk=bk, errorfn=errorfn)
    return res.res

_htmlentities = {
    '&': 'amp',
    '<': 'lt',
    '>': 'gt',
    "'": 'apos',
    '"': 'quot',
}

def htmlprotect(s):
    sc = '([' + "".join(_htmlentities.keys()) + '])'
    return re.sub(sc, lambda m: "&"+_htmlentities[m.group(1)]+";", s)

def texprotect(s):
    s = re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m:chr(int(m.group(1), 16)), s)
    s = re.sub(r"\\U([0-9A-Fa-f]{8})", lambda m:chr(int(m.group(1), 16)), s)
    s = s.replace("://", ":/\\ZWNBSP/")
    return s

wfreg = "\\p{L}\\p{M}\\p{Sk}\\-\u200C\u200D"
special_regexes = {
    'ba': f'(?=$|[^{wfreg}])',
    'BA': f'(?=$|[{wfreg}])',
    'bb': f'(?<=^|[^{wfreg}])',
    'BB': f'(?<=^|[{wfreg}])',
    'w': f'[{wfreg}]',
    'W': f'[^{wfreg}]'
}

def regex_localiser(r, script=None):
    specials = "|".join(special_regexes.keys())
    return re.sub(r"\\({})".format(specials), lambda m:special_regexes.get(m.group(1), "\\"+m.group(1)), r)

def datafile(filepath):
    """ Gives the path of a data file that may be stored gzipped to save space: the file itself if it is
        there, else its .gz form if that is there, else None. """
    if os.path.exists(filepath):
        return filepath
    if os.path.exists(filepath + ".gz"):
        return filepath + ".gz"
    return None

def opendata(filepath, binary=False):
    """ Opens a data file for reading, gzipped or not. A missing file is looked for as its .gz form.
        Returns a UTF-8 text file handle, or a bytes one if binary (best for XML, which says its own
        encoding). Raises FileNotFoundError if neither form is there. """
    path = datafile(filepath)
    if path is None:
        raise FileNotFoundError(filepath)
    mode = "rb" if binary else "rt"
    encoding = None if binary else "utf-8"
    if path.endswith(".gz"):
        return gzip.open(path, mode, encoding=encoding)
    return open(path, mode, encoding=encoding)

def cachedData(filepath, fn):
    filepath = datafile(filepath) or filepath    # so the cache follows the file actually read
    cfgdir = appdirs.user_cache_dir("ptxprint", "SIL")
    os.makedirs(cfgdir, exist_ok=True)
    # keyed on the whole path (same named files in two projects) and when it was changed (edits)
    pathkey = hashlib.sha1(os.path.abspath(filepath).encode("utf-8")).hexdigest()[:10]
    testbase = "{}.{}.pickle".format(os.path.basename(filepath), pathkey)
    cfgfilepath = os.path.join(cfgdir, "{}_{}_{}.gz".format(testbase, DataVersion, int(os.stat(filepath).st_mtime)))
    logger.debug(f"Reading cache file {cfgfilepath}")
    if os.path.exists(cfgfilepath):
        with contextlib.closing(gzip.open(cfgfilepath, "rb")) as inf:
            try:
                return pickle.load(inf)
            except:
                pass        # if the pickle loading fails, rebuild the pickle file
    oldbase = os.path.basename("{}.pickle_".format(filepath))     # from before the path key
    for l in os.listdir(cfgdir):
        if l.startswith((testbase, oldbase)):
            os.unlink(os.path.join(cfgdir, l))
    logger.debug(f"Writing cache file {filepath}")
    with opendata(filepath) as inf:
        res = fn(inf)
    with contextlib.closing(gzip.open(cfgfilepath, "wb")) as outf:
        pickle.dump(res, outf)
    return res

def extraDataDir(base, dirname, create=False):
    uddir = os.path.join(appdirs.user_data_dir("ptxprint", "SIL"), base)
    if not os.path.exists(uddir):
        if create:
            os.makedirs(uddir)
        else:
            return None
    if dirname is None:
        try:
            dirname = os.listdir(uddir)[0]
        except IndexError:
            return None
    ddir = os.path.join(uddir, dirname)
    if os.path.exists(ddir):
        return ddir
    elif create:
        os.makedirs(ddir)
        return ddir
    else:
        return None

def getResourcesDir():
    trials = []
    if hasattr(sys, '_MEIPASS'):
        trials.append(os.path.join(getattr(sys, '_MEIPASS'), 'ptxprint', 'resources'))
    else:
        trials.append(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'resources'))
    if sys.platform == "linux":
        trials.append("/usr/share/ptx2pdf/resources")
    for res in trials:
        if os.path.exists(res):
            return res
    return None

def xdvigetpages(xdv):
    with open(xdv, "rb") as inf:
        inf.seek(-12, 2)
        dat = inf.read(12).rstrip(b"\xdf")
        if len(dat) < 5:
            return 0
        postamble = unpack(">I", dat[-5:-1])[0]
        inf.seek(postamble, 0)
        dat = inf.read(5)
        if len(dat) < 5:
            return 0
        lastpage = unpack(">I", dat[1:])[0]
        inf.seek(lastpage, 0)
        dat = inf.read(5)
        if len(dat) < 5:
            return 0
        res = unpack(">I", dat[1:])[0]
    return res

def xdvigetfonts(xdv):
    res = set()
    try:
        with open(xdv, "rb") as inf:
            inf.seek(-12, 2)
            dat = inf.read(12).rstrip(b"\xdf")
            if len(dat) < 5:
                return res
            postpost = inf.tell() - 7 + len(dat)
            postamble = unpack(">I", dat[-5:-1])[0]
            inf.seek(postamble + 29, 0) # skip the postamble command itself
            while inf.tell() < postpost:
                dat = inf.read(12)
                if len(dat) < 12:
                    break
                flags = unpack(">H", dat[9:11])[0]
                a = dat[11]
                path = inf.read(a).decode(errors="ignore")
                ext = 4
                if flags & 0x200:
                    ext += 4
                if flags & 0x800:
                    ndat = inf.read(ext+2)
                    nvars = unpack(">H", ndat[-2:])
                    ext = 4 * nvars
                for a in (0x1000, 0x2000, 0x4000):
                    if flags & a:
                        ext += 4
                ndat = inf.read(ext)
                res.add(path)
    except OSError:
        pass
    return res

varpaths = (
    ('prjdir', lambda p,v: p.path),
    # the folder the projects are in: configs say ${settingsdir}/OtherPrj/... for a file in another project
    ('settingsdir', lambda p,v: os.path.normpath(os.path.join(p.path, '..'))),
    ('workingdir', lambda p,v: p.printPath(v.cfgid)),
)

class Path(pathlib.PureWindowsPath if os.name == "nt" else pathlib.PurePosixPath):

    @staticmethod
    def create_varlib(aView):
        res = {}
        for k, v in varpaths:
            res[k] = pathlib.Path(v(aView.project, aView))
        res['pdfassets'] = pathlib.Path(pycodedir(), 'PDFassets')
        return res

    def __new__(cls, txt, *args):
        if not isinstance(txt, str):
            return txt
        if not len(args) or not txt.startswith("${"):
            return pathlib.Path.__new__(cls, txt)
        varlib = cls.create_varlib(args[0])
        k = txt[2:txt.find("}")]
        # a path saved on Windows has \ in it, which only Windows reads as a separator
        return pathlib.Path.__new__(cls, varlib[k], txt[len(k)+4:].replace("\\", "/"))

    def __init__(self, txt, *args):
        if sys.version_info.major > 3 or sys.version_info.minor >= 12:
            if len(args) and str(txt).startswith("${"):
                varlib = self.create_varlib(args[0])
                k = txt[2:txt.find("}")]
                txt = str(varlib[k]) + "/" + txt[len(k)+4:].replace("\\", "/")
            super().__init__(txt)

    def withvars(self, aView, relto=None):
        if relto is None:
            base = self.as_posix()
        else:
            base = os.path.join(relto, self.as_posix())
        if not os.path.isabs(base):
            # e.g. a Windows C:/... path read on Linux: relative to nothing we know, so keep it
            return self.as_posix()
        varlib = self.create_varlib(aView)
        bestr = base
        bestk = None
        for k, v in varlib.items():
            try:
                rpath = os.path.relpath(base, start=v.as_posix())
            except (ValueError, TypeError):
                continue
            if len(str(rpath)) < len(bestr):
                bestk = k
                bestr = str(rpath)
        if bestk is not None:
            return "${"+bestk+"}/"+bestr.replace("\\", "/")      # relpath gives \ on Windows
        else:
            return self.as_posix()


def zipopentext(zf, fname, prefix=""):
    if isinstance(zf, UnzipDir):
        return zf.open(prefix+fname, mode="rt", encoding="utf-8")
    else:
        zp = zipfile.Path(zf, prefix+fname)
        return zp.open(encoding="utf-8")

class UnzipDir:
    ''' Emulates some of zipfile but backed by a simple filesystem directory '''
    def __init__(self, file, mode='r', **kw):
        self.filename = file
        self.mode = mode

    def infolist(self):
        """ As a ZipFile's: names relative to the folder, as open() and read() take them """
        res = []
        for n in self.namelist():
            res.append(zipfile.ZipInfo.from_file(os.path.join(self.filename, n), arcname=n))
        return res

    def namelist(self):
        res = []
        for dp, dn, fn in os.walk(self.filename):
            res.extend([os.path.relpath(os.path.join(dp, f), self.filename).replace("\\", "/") for f in fn])
        return res

    def open(self, name, mode='rb', encoding=None, **kw):
        if encoding is not None:
            return open(os.path.join(self.filename, name), mode, encoding=encoding)
        else:
            return open(os.path.join(self.filename, name), mode)

    def read(self, name, **kw):
        with open(os.path.join(self.filename, name), 'r') as inf:
            res = inf.read()
        return res

    def extract(self, member, path=None, pwd=None):
        copy2(os.path.join(self.filename, member), os.path.join(path, member) if path is not None else member)

    def extractall(self, path=None, members=None, pwd=None):
        for dp, dn, fn in os.walk(self.filename):
            for f in fn:
                fp = os.path.join(dp, f)
                if members is not None and fp not in members:
                    continue
                self.extract(fp, path=path)

    def close(self):
        pass


def brent(left, right, mid, fn, tol, log=None, maxiter=20):
    '''Brent method, see Numerical Recipes in C Ed. 2 p404'''
    GOLD = 0.3819660
    a = left
    b = right
    e = 0.
    x = w = v = mid
    fw = fv = fx = fn(mid)
    for i in range(maxiter):
        xm = 0.5 * (a + b)
        t1 = tol * abs(x) + 1e-8
        t2 = 2 * t1
        if abs(x - xm) <= t2 - 0.5 * (b - a):
            return x
        if abs(e) > t1:
            r = (x - w) * (fx - fv)
            q = (x - v) * (fx - fw)
            p = (x - v) * q - (x - w) * r
            q = 2 * (q - r)
            if q > 0:
                p = -p
            q = abs(q)
            etemp = e
            e = d
            if abs(p) > abs(0.5 * q * etemp) or p <= q * (a -x ) or p >= q * (b - x):
                e = a - x if x >= xm else b - x
                d = GOLD * e
            else:
                d = p / q
                u = x + d
                if u - a < t2 or b - u < t2:
                    return xm
        else:
            e = a - x if x >= xm else b - x
            d = GOLD * e
        u = x + d if abs(x) >= t1 else x + (t1 if d > 0. else -t1)
        fu = fn(u)
        if fu is None:
            fu = fx + d
        if log is not None:
            log.append((u, fu))
        if fu <= fx:
            if u >= x:
                a = x
            else:
                b = x
            v = w; w = x; x = u
            fv = fw; fw = fx; fx = fu
        else:
            if u < x:
                a = u
            else:
                b = u
            if fu <= fw or w == x:
                v = w; w = u
                fv = fw; fw = fu
            elif fu <= fv or v == x or v == w:
                v = u
                fv = fu
    return xm

# MLCS algorithm by Gareth Rees from https://codereview.stackexchange.com/questions/90194/multiple-longest-common-subsequence-another-algorithm

from bisect import bisect

def mlcs(strings):
    """Return a long common subsequence of the strings.
    Uses a greedy algorithm, so the result is not necessarily the
    longest common subsequence.
    """
    if not strings:
        raise ValueError("mlcs() argument is an empty sequence")
    strings = list(set(strings)) # deduplicate
    alphabet = set.intersection(*(set(s) for s in strings))

    # indexes[letter][i] is list of indexes of letter in strings[i].
    indexes = {letter:[[] for _ in strings] for letter in alphabet}
    for i, s in enumerate(strings):
        for j, letter in enumerate(s):
            if letter in alphabet:
                indexes[letter][i].append(j)

    # pos[i] is current position of search in strings[i].
    pos = [len(s) for s in strings]

    # Generate candidate positions for next step in search.
    def candidates():
        for letter, letter_indexes in indexes.items():
            distance, candidate = 0, []
            for ind, p in zip(letter_indexes, pos):
                i = bisect.bisect_right(ind, p - 1) - 1
                q = ind[i]
                if i < 0 or q > p - 1:
                    break
                candidate.append(q)
                distance += (p - q)**2
            else:
                yield distance, letter, candidate

    result = []
    while True:
        try:
            # Choose the closest candidate position, if any.
            _, letter, pos = min(candidates())
        except ValueError:
            return ''.join(reversed(result))
        result.append(letter)

def binsearch(arr, v, fn):
    low = 0
    high = len(arr) - 1
    mid = 0
    while low <= high:
        mid = (high + low) // 2
        res = fn(arr, mid, v)
        if res < 0:
            low = mid + 1
        elif res > 0:
            high = mid - 1
        else:
            return mid
    return mid

def convert2mm(measure):
    _unitConv = {'mm':1, 'cm':10, 'in':25.4, '"':25.4}
    units = _unitConv.keys()
    try:
        num = float(re.sub(r"([0-9\.]+).*", r"\1", str(measure)))
    except ValueError:      # not a measurement
        return 0.
    unit = str(measure)[len(str(num)):].strip(" ")
    return (num * _unitConv[unit]) if unit in units else num


# Paratext jump to reference integration

def cleanParatextRef(ref):
    """Normalise a scripture reference for Paratext.
    Strips optional diglot suffix and converts dot chapter-verse separator to colon.
    e.g. "JASL 3.4" → "JAS 3:4",  "MAT 5.3" → "MAT 5:3"
    """
    m = re.match(r'([123A-Z]{3})[LRABCDEFG]?\s*(\d+)\.(\d+)', ref.strip())
    if m:
        return f"{m.group(1)} {m.group(2)}:{m.group(3)}"
    return re.sub(r'(\d+)\.(\d+)', r'\1:\2', ref.strip())

def sendRefToParatext(ref):
    """Write *ref* to the SantaFe registry key and broadcast the SantaFeFocus
    Windows message so Paratext scrolls to that verse.
    Returns True on success, False on any failure or on non-Windows platforms.
    """
    if not sys.platform.startswith("win"):
        return False
    key_path = r"Software\SantaFe\Focus\ScriptureReference"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
    except FileNotFoundError:
        logger.debug(f"Paratext registry key not found: {key_path}")
        return False
    try:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, ref)
        winreg.CloseKey(key)
        logger.debug(f"Set Paratext ref to: {ref}")
    except WindowsError as e:
        logger.debug(f"Could not write Paratext registry key: {e}")
        return False
    user32 = ctypes.windll.user32
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype  = wintypes.UINT
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype  = wintypes.BOOL
    user32.AllowSetForegroundWindow(-1)     # ASFW_ANY — permit focus steal
    msg = user32.RegisterWindowMessageW("SantaFeFocus")
    if msg:
        user32.PostMessageW(0xFFFF, msg, 1, 0)
    threading.Timer(0.15, bringParatextToForeground).start()
    return True

def bringParatextToForeground():
    """Bring the Paratext main window to the foreground.
    Safe to call even if Paratext is not running (no-op in that case).
    Returns False so it can be used directly as a GLib.timeout_add callback.
    """
    if not sys.platform.startswith("win"):
        return False
    user32   = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    found = []

    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if 'paratext' in buf.value.lower():
                    found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(_enum), 0)
    if found:
        hwnd = found[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)      # SW_RESTORE — only if minimised
        our_tid = kernel32.GetCurrentThreadId()
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        user32.AttachThreadInput(our_tid, tgt_tid, True)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.AttachThreadInput(our_tid, tgt_tid, False)
    return False

# Marks where the Cover Wizard's periphs start in FRTlocal.sfm, so the user can find them
coverSeparator = r"\rem ============= Cover Page Settings ============="

# Paper weight (gsm) -> thickness (µm per sheet, approximate). Values below 60gsm
# are for thin Bible paper (from Pretore's figures); 60gsm and up are typical
# uncoated offset paper.
GSM_TO_UM = {
    36: 43, 40: 47, 50: 60,
    60: 82, 70: 95, 75: 100, 80: 106, 90: 118, 100: 130,
    110: 143, 120: 156, 130: 169, 140: 182, 150: 195,
    160: 208, 170: 221, 180: 234, 200: 260, 250: 325, 300: 390,
}

def _interpolate(pairs, x):
    """ Linear interpolation over sorted (x, y) pairs, clamping at both ends """
    if x <= pairs[0][0]:
        return pairs[0][1]
    if x >= pairs[-1][0]:
        return pairs[-1][1]
    for (x0, y0), (x1, y1) in zip(pairs, pairs[1:]):
        if x0 <= x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)

def gsmToUm(gsm: float) -> float:
    """ Approximate paper thickness in µm from gsm """
    return _interpolate(sorted(GSM_TO_UM.items()), gsm)

def umToGsm(um: float) -> float:
    """ Reverse: derive gsm from thickness µm """
    return _interpolate(sorted((v, k) for k, v in GSM_TO_UM.items()), um)

def spineWidthMm(pages, paper, units="weight", adjust=0.):
    """ Spine width in mm for a page count. paper is gsm if units == 'weight', else µm """
    um = gsmToUm(paper) if units == "weight" else paper
    return pages / 2. * um / 1000. + adjust
