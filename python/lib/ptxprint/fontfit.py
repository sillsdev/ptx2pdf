#!/usr/bin/env python3
""" fontfit: choose a body font, digit mapping, font size and line spacing that
    suit a project's writing system, by analysing and measuring its own text.
    Used by dbl2ptx and by config templates. """

import os, re, json, shutil, logging
import unicodedata, urllib.request, urllib.parse, bisect
from collections import Counter
from dataclasses import dataclass, field
import xml.etree.ElementTree as et
import regex

from ptxprint.dbl import guessBookFile
from ptxprint.utils import bookcodes, allbooks
from ptxprint.unicode.ucd import get_ucd

logger = logging.getLogger("fontfit")

LFF_LANG_URL = "https://lff.api.languagetechnology.org/lang/{}"
FAMILIES_URL = "https://raw.githubusercontent.com/silnrsi/fonts/main/families.json"

# The visual size of a font is taken from the height of its tallest commonly
# used base characters: the BASE_PERCENTILE (by occurrence) of the heights of
# the base (decomposed, unmarked) letters in the text. Unlike an average, this
# hardly depends on the language's letter frequencies. For Latin text in
# Charis SIL it is the ascender height, 0.737em, whatever the language.
# --textsize is the point size of Charis SIL; other fonts and scripts are
# scaled so their tallest base height matches REF_BASE_TOP at that size.
REF_BASE_TOP = 0.737
BASE_PERCENTILE = 95

# Line spacing = (TOP_PERCENTILE cluster top + average cluster depth) x size + gap x size,
# with clusters measured in context within their shaped words. The gaps (em) for each
# --spacing level are the 25th percentile, median and 75th percentile of the gaps found in
# 150 real ptxprint configurations. Naskh Arabic is set markedly tighter than other scripts
# (Nastaliq is not, once its height is measured). Myanmar and Tai Tham also looked a little
# tighter, but each came mostly from one project, so they use the default for now.
TOP_PERCENTILE = 95
# A template is fitted to this many chapters of the text (whole books, from the first):
# 50 chapters (Genesis) fit a font as a whole Bible does, in a twentieth of the time
FIT_CHAPTERS = 50
# The font tried for text in a script when the project names none, before asking the
# language font finder. Only scripts with one clear usual font belong here.
SCRIPT_FONTS = {"Latn": "Charis"}
SPACING_LEVELS = ("tight", "normal", "loose")
SPACING_GAPS = {
    "default":  (0.38, 0.45, 0.52),
    "Arab":     (0.18, 0.30, 0.42),     # naskh styles only
}

# Digit mappings available in ptx2pdf (src/mappings/<name>digits.*)
DIGIT_MAPPINGS = set("""adlam ahom arabic-indic balinese bengali bhaiksuki brahmi burmese chakma cham
    devanagari ethiopic extended-arabic fullwidth gujarati gunjala-gondi gurmukhi hanifi-rohingya
    hebrew javanese kannada kayah-li khmer khudawadi lao lepcha limbu malayalam masaram-gondi
    meetei-mayek modi mongolian mro myanmar myanmar-shan myanmar-tai-laing new-tai-lue newa nko
    nyiakeng-puachue-hmong ol-chiki oriya osmanya pahawh-hmong rumi saurashtra sharada sinhala-lith
    sora-sompeng sundanese tai-tham-hora tai-tham-tham takri tamil telugu thai tibetan tirhuta vai
    wancho warang-citi western-cham""".split())

# DBL language/numerals values to digit mappings (None = default European digits)
NUMERALS_MAP = {"arabic": None, "roman": None, "chinese": None, "farsi": "extended-arabic",
                "burmese": "myanmar", "eastern arabic": "arabic-indic", "arabic-indic": "arabic-indic"}


@dataclass
class ProjectInfo:
    prjid: str
    prjpath: str
    langtag: str = ""
    iso: str = ""
    script: str = ""
    direction: str = ""
    numerals: str = ""
    langname: str = ""
    autonym: str = ""
    books: list = field(default_factory=list)
    booknames: dict = field(default_factory=dict)       # bk: (long, short, abbr)
    copyright: str = ""
    rightsholder: str = ""
    fonthints: list = field(default_factory=list)       # [(family, source)]
    fontfeats: dict = field(default_factory=dict)       # family.casefold(): featstring
    ptfontsize: float = 0.0                             # Settings.xml DefaultFontSize, 0 if unset
    titles: list = field(default_factory=list)          # [TitleCandidate]
    subtitles: list = field(default_factory=list)       # [TitleCandidate] forced subtitles
    basefont: str = None                                # body font family of the base config
    bookfiles: dict = None                              # bk: path, as the project's settings name them
    basefontdir: str = None                             # fonts that came with a base archive
    report: list = field(default_factory=list)

    def note(self, key, value, source):
        self.report.append((key, value, source))


@dataclass
class TextStats:
    clusters: Counter = field(default_factory=Counter)
    words: set = field(default_factory=set)             # casefolded vocabulary, for titles
    wordcounts: Counter = field(default_factory=Counter)    # word frequencies, for measuring
    digits: Counter = field(default_factory=Counter)
    scripts: Counter = field(default_factory=Counter)
    bidi: Counter = field(default_factory=Counter)
    bookorder: list = field(default_factory=list)
    tocs: dict = field(default_factory=dict)            # bk: [toc1, toc2, toc3]

    @property
    def mainscript(self):
        return self.scripts.most_common(1)[0][0] if len(self.scripts) else None

    def chars(self):
        res = Counter()
        for g, n in self.clusters.items():
            for c in g:
                res[c] += n
        return res


# ---------------------------------------------------------------------------
# Project settings

def _innertext(e):
    return "".join(e.itertext()).strip() if e is not None else ""

def fillLanguage(info, pts):
    """ Fills in the language tag, language name and books of a project from its
        Paratext settings, where they are not already known """
    if not info.langtag:
        lt = pts.get("LanguageIsoCode", "")
        if lt:
            info.langtag = re.sub('-(?=-|$)', '', lt.replace(":", "-"))
        else:
            ldmls = [f for f in os.listdir(info.prjpath) if f.endswith(".ldml")]
            if len(ldmls) == 1:
                info.langtag = ldmls[0][:-5]
    if not info.iso and info.langtag:
        info.iso = info.langtag.split("-")[0]
    if not info.langname:
        info.langname = pts.get("Language", "")
    if not info.books:
        bp = pts.get("BooksPresent", "")
        info.books = [allbooks[i] for i, c in enumerate(bp) if c == "1" and i < len(allbooks)]

def fillFromLdml(info, ldml):
    """ Fills in the direction, autonym and font hints (with their features) of a
        project from its LDML, where they are not already known """
    if ldml is None:
        return
    silns = "{urn://www.sil.org/ldml/0.1}"
    if not info.direction:
        d = ldml.findtext(".//layout/orientation/characterOrder")
        if d:
            info.direction = "rtl" if d.lower() == "right-to-left" else "ltr"
            info.note("direction", info.direction, "LDML")
    if not info.autonym and info.iso:
        for lang in ldml.findall(".//localeDisplayNames/languages/language"):
            if lang.get("type", "").split("-")[0].split("_")[0] == info.iso and lang.text:
                info.autonym = lang.text.strip()
                break
    fonts = ldml.findall('.//special/{0}external-resources/{0}font'.format(silns))
    for t in ("default", None):
        for f in fonts:
            if f.get('type', None) == t and f.get('name'):
                info.fonthints.append((f.get('name'), "LDML"))
                if f.get('features'):
                    info.fontfeats[f.get('name').casefold()] = f.get('features')

def _rawSettings(prjpath):
    """ Returns the values in a project's own Settings.xml, as written there,
        before the LDML overrides any of them """
    for a in ("Settings.xml", "ptxSettings.xml"):
        path = os.path.join(prjpath, a)
        if os.path.exists(path):
            try:
                doc = et.parse(path)
            except et.ParseError:
                continue
            return {c.tag: c.text or "" for c in doc.getroot()}
    return {}

def projectInfo(view):
    """ Returns the ProjectInfo of the project open in a ViewModel. The project's own
        Settings.xml DefaultFont is the first font hint, ahead of the LDML fonts. The
        script and direction come from the language data or else the text, never from the
        config: a config made from a template only has the UI's defaults for them. """
    info = ProjectInfo(view.project.prjid, view.project.path)
    raw = _rawSettings(info.prjpath)
    font = (raw.get("DefaultFont") or "").strip()
    if font:
        info.fonthints.append((font, "Settings.xml"))
    try:
        info.ptfontsize = float(raw.get("DefaultFontSize") or 0)
    except ValueError:
        info.ptfontsize = 0.
    pts = view.ptsettings
    if pts is not None:
        fillLanguage(info, pts)
        fillFromLdml(info, pts.ldml)
        files = {}
        for bk in allbooks:
            path = os.path.join(info.prjpath, pts.getBookFilename(bk))
            if os.path.isfile(path):
                files[bk] = path
        info.bookfiles = files or None
    return info


# ---------------------------------------------------------------------------
# Text analysis

def bookFiles(prjpath):
    res = {}
    for f in sorted(os.listdir(prjpath)):
        if not f.lower().endswith((".sfm", ".usfm")):
            continue
        bk, _ = guessBookFile(f)
        if bk is not None and bk in bookcodes and bk not in res:
            res[bk] = os.path.join(prjpath, f)
    return res

def analyseText(info, maxchapters=None):
    """ Returns the TextStats of the project's books. With maxchapters, reading stops
        after the book that brings the chapters read to that many: enough text to fit
        a font to, without the wait of reading a whole Bible. """
    from ptxprint.usxutils import Usfm, tokenStats
    stats = TextStats()
    chapters = 0
    tokens = Counter()
    files = info.bookfiles or bookFiles(info.prjpath)
    order = [b for b in info.books if b in files] + sorted((b for b in files if b not in info.books),
                    key=lambda b: int(bookcodes.get(b, 999)) if str(bookcodes.get(b, "999")).isdigit() else 999)
    for bk in order:
        try:
            doc = Usfm.readfile(files[bk])
        except Exception as e:
            logger.warning(f"Failed to read {files[bk]}: {e}")
            continue
        if doc is None:
            continue
        stats.bookorder.append(bk)
        doc.collectTokens(tokens)
        root = doc.getroot()
        stats.tocs[bk] = [_innertext(root.find('.//para[@style="toc{}"]'.format(i))) for i in range(1, 4)]
        for e in root.iter():
            if e.tag in ("verse", "chapter"):
                for c in e.get("number", "") + e.get("pubnumber", ""):
                    if unicodedata.category(c) == "Nd":
                        stats.digits[c] += 1
            if e.tag == "chapter":
                chapters += 1
        if maxchapters is not None and chapters >= maxchapters:
            break
    tokenStats(tokens, stats.clusters, stats.wordcounts, stats.words)
    for g, n in stats.clusters.items():
        c = g[0]
        cat = unicodedata.category(c)
        if cat == "Nd":
            stats.digits[c] += n
        if cat.startswith("L") or cat.startswith("M"):
            sc = get_ucd(ord(c), "sc")
            if sc not in ("Zyyy", "Zinh", None):
                stats.scripts[sc] += n
            stats.bidi[unicodedata.bidirectional(c)] += n
    return stats

def digitMapping(stats, numerals=""):
    """ Returns the ptx2pdf digit mapping name needed to show chapter and verse
        numbers in the digits the text uses, or None for European digits """
    blocks = Counter()
    for c, n in stats.digits.items():
        if "0" <= c <= "9":
            blocks[None] += n
            continue
        try:
            name = unicodedata.name(c)
        except ValueError:
            continue
        m = re.match(r"^(.*?) DIGIT", name)
        if m is None:
            continue
        b = m.group(1).lower().replace(" ", "-")
        if b == "extended-arabic-indic":
            b = "extended-arabic"
        blocks[b] += n
    if len(blocks):
        best = blocks.most_common(1)[0][0]
        return (best if best in DIGIT_MAPPINGS else None), "text"
    if numerals:
        n = numerals.casefold()
        if n in NUMERALS_MAP:
            return NUMERALS_MAP[n], "metadata"
        n = n.replace(" ", "-")
        if n in DIGIT_MAPPINGS:
            return n, "metadata"
    return None, "default"


# ---------------------------------------------------------------------------
# Fonts

def _fetchjson(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "ptxprint-dbl2ptx"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def _download(url, dest, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "ptxprint-dbl2ptx"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as outf:
        shutil.copyfileobj(resp, outf)

def _normfam(s):
    return re.sub(r"[\s_-]", "", s or "").casefold()

class FontFinder:
    """ Finds font families via the Language Font Finder and SIL fonts data """
    def __init__(self, fetch=_fetchjson, download=_download):
        self.fetch = fetch
        self.download = download
        self._families = None

    def lang_families(self, langtag):
        """ Returns (defaultfamilies, {familyid: familyinfo}) for a language tag """
        tag = re.sub(r"-x-.*$", "", langtag or "")
        tags = []
        bits = tag.split("-")
        for i in range(len(bits), 0, -1):
            tags.append("-".join(bits[:i]))
        for t in tags:
            if not t or t == "und":
                continue
            try:
                res = self.fetch(LFF_LANG_URL.format(urllib.parse.quote(t)))
            except Exception as e:
                logger.info(f"Language font finder failed for {t}: {e}")
                continue
            if not isinstance(res, dict):
                continue
            fams = res.get("families", {}) or {}
            defs = (res.get("roles", {}) or {}).get("default", []) or res.get("defaultfamily", []) or []
            if isinstance(defs, str):
                defs = [defs]
            if len(fams) or len(defs):
                return defs, fams
        return [], {}

    def families(self):
        if self._families is None:
            try:
                self._families = self.fetch(FAMILIES_URL) or {}
            except Exception as e:
                logger.info(f"Failed to get font families list: {e}")
                self._families = {}
        return self._families

    def family(self, name):
        """ Returns family info for a family name or id """
        k = _normfam(name)
        fams = self.families()
        for fid, f in fams.items():
            if not isinstance(f, dict):
                continue
            if _normfam(fid) == k or _normfam(f.get("family")) == k:
                return f
        return None

    def fetch_family(self, finfo, destdir):
        """ Downloads regular, bold, italic, bold italic ttf files. Returns list of paths """
        files = finfo.get("files", {}) or {}
        want = {}
        for fname, fdata in files.items():
            if not fname.lower().endswith(".ttf") or not isinstance(fdata, dict):
                continue
            axes = fdata.get("axes", {}) or {}
            wght = axes.get("wght", 700 if re.search("bold", fname, re.I) else 400)
            ital = axes.get("ital", 1 if re.search("italic", fname, re.I) else 0)
            try:
                key = ("B" if float(wght) >= 600 else "R") + ("I" if float(ital) else "")
            except (TypeError, ValueError):
                continue
            if float(wght) not in (400, 700) and key in want:
                continue
            url = fdata.get("flourl") or fdata.get("url")
            if url:
                want[key] = (fname, url)
        res = []
        os.makedirs(destdir, exist_ok=True)
        for k, (fname, url) in sorted(want.items()):
            dest = os.path.join(destdir, fname)
            try:
                self.download(url, dest)
                res.append(dest)
            except Exception as e:
                logger.warning(f"Failed to download {url}: {e}")
        return res

def fontFamilyInfo(path):
    """ Returns (family, subfamily) of a font file """
    from fontTools.ttLib import TTFont as FTFont
    try:
        f = FTFont(path, fontNumber=0, lazy=True)
        n = f["name"]
        fam = n.getDebugName(16) or n.getDebugName(1)
        sub = n.getDebugName(17) or n.getDebugName(2)
        f.close()
        return fam, sub
    except Exception:
        return None, None

def fontExtent(path):
    """ Returns the height of a line of the font set solid (ascent plus descent), in
        ems, or None if the font can't be read """
    from fontTools.ttLib import TTFont as FTFont
    try:
        f = FTFont(path, fontNumber=0, lazy=True)
        hhea = f["hhea"]
        res = (hhea.ascent - hhea.descent) / f["head"].unitsPerEm
        f.close()
        return res
    except Exception:
        return None

def fontCoverage(path, chars):
    """ Returns (fraction of character occurrences not covered, missing chars) """
    from fontTools.ttLib import TTFont as FTFont
    try:
        f = FTFont(path, fontNumber=0, lazy=True)
        cmap = f.getBestCmap() or {}
        f.close()
    except Exception:
        return 1., []
    total = 0
    missed = 0
    missing = []
    for c, n in chars.items():
        cat = unicodedata.category(c)
        if cat[0] in "ZC":              # spaces, controls, ZWJ etc.
            continue
        total += n
        if ord(c) not in cmap:
            missed += n
            missing.append(c)
    return (missed / total if total else 0.), missing

def _familyFiles(fontdir):
    """ Returns {family: {subfamily: path}} for the fonts in a directory """
    res = {}
    if not os.path.isdir(fontdir):
        return res
    for f in sorted(os.listdir(fontdir)):
        if not f.lower().endswith((".ttf", ".otf")):
            continue
        p = os.path.join(fontdir, f)
        fam, sub = fontFamilyInfo(p)
        if fam:
            res.setdefault(fam, {})[sub or "Regular"] = p
    return res

def _cachedRegular(fcache, name):
    """ Path to the regular face of a family in the ptxprint font cache. Fonts
        added from directories store the regular face under an empty style. """
    faces = fcache.cache.get(name, None) if hasattr(fcache, "cache") else None
    if faces is None:
        for k, v in getattr(fcache, "cache", {}).items():
            if _normfam(k) == _normfam(name):
                faces = v
                break
    if not faces:
        return None
    for k in ("Regular", "", "regular", "Book", "Roman", "Normal"):
        if faces.get(k):
            return faces[k]
    return None

def _regular(faces):
    for k in ("Regular", "Book", "Roman", "Normal"):
        if k in faces:
            return faces[k]
    return sorted(faces.items())[0][1]

def findFont(info, stats, fontdir, finder, forcefont=None, maxmissing=0.001, preferred=(), script=None):
    """ Returns (family, path to regular face, source) for the first candidate
        font that covers the text. When nothing about the project names a font,
        the fonts the language font finder gives for the text's script (or script,
        if the text has none) are tried. A font hint whose source is in preferred is taken
        as it is, without checking it covers the text, and the path is None if the
        font can't be found here. """
    from ptxprint.font import getfontcache
    chars = stats.chars()
    fcache = getfontcache()
    tried = set()

    def located(name):
        local = _familyFiles(fontdir)
        for fam, faces in local.items():
            if _normfam(fam) == _normfam(name):
                return fam, _regular(faces)
        fcache.wait()
        p = _cachedRegular(fcache, name)
        if p is not None:
            return name, p
        finfo = finder.family(name)
        if finfo is not None:
            if finder.fetch_family(finfo, fontdir):
                return located_local(name, finfo.get("family"))
        return None, None

    def located_local(*names):
        local = _familyFiles(fontdir)
        for name in names:
            for fam, faces in local.items():
                if _normfam(fam) == _normfam(name):
                    return fam, _regular(faces)
        return None, None

    def test(name, source):
        if not name or _normfam(name) in tried:
            return None
        tried.add(_normfam(name))
        fam, path = located(name)
        if path is None:
            logger.info(f"Font {name} ({source}) not found")
            return None
        miss, missing = fontCoverage(path, chars)
        if miss > maxmissing:
            logger.info(f"Font {name} ({source}) lacks {''.join(missing[:20])}")
            return None
        return (fam, path, source)

    for name, src in info.fonthints:
        if src in preferred and name:
            fam, path = located(name)
            if path is None:
                logger.info(f"Font {name} ({src}) not found here")
            return (fam or name, path, src)
    cands = []
    if forcefont:
        cands.append((forcefont, "--font"))
    for fam in _familyFiles(fontdir).keys():
        cands.append((fam, "bundled font"))
    cands.extend(info.fonthints)
    for name, src in cands:
        r = test(name, src)
        if r is not None:
            return r
    def covers(fam, path, source):
        tried.add(_normfam(fam))
        miss, missing = fontCoverage(path, chars)
        if miss > maxmissing:
            logger.info(f"Font {fam} ({source}) lacks {''.join(missing[:20])}")
            return None
        return (fam, path, source)

    def fromFinder(langtag, source):
        """ The first of the finder's default families for langtag that covers the
            text: one already on this machine if there is one, else one downloaded """
        defs, fams = finder.lang_families(langtag)
        cands = []
        for fid in (defs or list(fams.keys())):
            finfo = fams.get(fid, None) or {}
            cands.append((finfo.get("family", fid), finfo))
        fcache.wait()
        for name, finfo in cands:
            if _normfam(name) in tried:
                continue
            fam, path = located_local(name)
            if path is None:
                fam, path = name, _cachedRegular(fcache, name)
            if path is not None:
                r = covers(fam, path, source)
                if r is not None:
                    return r
        for name, finfo in cands:
            if _normfam(name) in tried or not finfo.get("files"):
                continue
            tried.add(_normfam(name))
            finder.fetch_family(finfo, fontdir)
            fam, path = located_local(name)
            if path is None:
                logger.info(f"Font {name} ({source}) could not be downloaded")
                continue
            r = covers(fam, path, source + ", downloaded")
            if r is not None:
                return r
        return None

    script = stats.mainscript or script
    if script in SCRIPT_FONTS and _normfam(SCRIPT_FONTS[script]) not in tried:
        # nothing in the project names a font: the usual one for the script, if it is
        # here and covers the text, saves asking the finder (which mostly gives it too)
        name = SCRIPT_FONTS[script]
        fam, path = located_local(name)
        if path is None:
            fcache.wait()
            fam, path = name, _cachedRegular(fcache, name)
        if path is not None:
            r = covers(fam, path, f"default for script {script}")
            if r is not None:
                return r
    r = fromFinder(info.langtag, "language font finder")
    if r is not None:
        return r
    # no language, or none of its fonts will do: ask for the fonts of the text's script
    if script and script not in ("Zyyy", "Zinh", "Zzzz"):
        r = fromFinder(f"und-{script}", f"language font finder for script {script}")
        if r is not None:
            return r
    # last resort: the base configuration's own font, if it covers the text
    if info.basefont and _normfam(info.basefont) not in tried:
        if info.basefontdir:
            for fam, faces in _familyFiles(info.basefontdir).items():
                if _normfam(fam) == _normfam(info.basefont):
                    for p in faces.values():
                        shutil.copy(p, fontdir)
        r = test(info.basefont, "base configuration")
        if r is not None:
            return r
    return None


# ---------------------------------------------------------------------------
# Measurement

def _weighted_percentile(pairs, pct):
    """ pairs is [(value, weight)]. Returns the value at the given percentile """
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    if not total:
        return 0
    if pct >= 100:
        return pairs[-1][0]
    limit = total * pct / 100.
    acc = 0
    for v, w in pairs:
        acc += w
        if acc >= limit:
            return v
    return pairs[-1][0]

@dataclass
class Measurement:
    upem: int
    top: float              # font units: TOP_PERCENTILE of cluster tops
    depth: float            # font units: average cluster depth (positive)
    basetop: float          # font units: tallest base character height (BASE_PERCENTILE)
    topmax: float = 0.      # font units: 99.5th percentile, for reporting
    depthmax: float = 0.
    fontsize: float = 0.
    linespacing: float = 0.
    gap: float = 0.         # em
    gappt: float = 0.       # pt, after the mingap floor
    floored: bool = False
    nographite: bool = False    # the font has Graphite tables but was shaped without Graphite

def measureText(fontpath, words, clusters=None, script=None, lang=None, direction=None, features=None,
                graphite=False):
    """ Shapes each distinct word and measures the ink of each grapheme cluster where
        it sits in its word, so that joining, cascading (Nastaliq) and stacking across
        cluster boundaries (viramas, sakot, coeng) are measured as printed. Clusters
        are weighted by their word's frequency. Base character heights, for font
        sizing, come from the base letters of clusters shaped alone. With graphite (the font
        is set to Graphite), a font with Graphite tables is shaped with Graphite, as XeTeX
        prints it. """
    from ptxprint.hbshape import Font
    font = Font(fontpath)       # ImportError if there is no HarfBuzz library to load
    upem = font.upem

    def shape(text):
        return font.shape(text, script=script, lang=lang, direction=direction, features=features,
                          graphite=graphite)

    def inks(text, starts):
        """ {cluster index: (top, bottom)} for the grapheme clusters starting at starts """
        res = {}
        y = 0
        infos, poss = shape(text)
        for info, pos in zip(infos, poss):
            if info.codepoint != 0:             # skip .notdef
                ext = font.glyph_extents(info.codepoint)
                if ext is not None and ext.height != 0:
                    k = bisect.bisect_right(starts, info.cluster) - 1
                    gt = y + pos.y_offset + ext.y_bearing
                    gb = gt + ext.height
                    t, b = res.get(k, (None, None))
                    res[k] = (gt if t is None else max(t, gt), gb if b is None else min(b, gb))
            y += pos.y_advance
        return res

    tops = Counter()
    depths = Counter()
    for w, n in words.items():
        starts = [m.start() for m in regex.finditer(r"\X", w)]
        for t, b in inks(w, starts).values():
            tops[t] += n
            depths[max(0, -b)] += n
    basetops = Counter()
    basecache = {}
    for g, n in (clusters or {}).items():
        b = unicodedata.normalize("NFD", g)[0]      # é -> e: precomposed accents aren't base height
        if unicodedata.category(b).startswith("L"):
            if b not in basecache:
                basecache[b] = inks(b, [0]).get(0, (None, None))[0]
            if basecache[b] is not None:
                basetops[basecache[b]] += n
    if len(basetops):
        basetop = _weighted_percentile(list(basetops.items()), BASE_PERCENTILE)
    else:
        basetop = upem * REF_BASE_TOP
    total = sum(depths.values())
    return Measurement(upem,
                top=_weighted_percentile(list(tops.items()), TOP_PERCENTILE) if total else 0,
                depth=sum(v * n for v, n in depths.items()) / total if total else 0,
                basetop=basetop,
                topmax=_weighted_percentile(list(tops.items()), 99.5) if total else 0,
                depthmax=_weighted_percentile(list(depths.items()), 99.5) if total else 0,
                nographite=graphite and font.hasGraphite and not font.canGraphite)

def isNastaliq(script, family, m=None):
    if script == "Aran" or "nastaliq" in (family or "").lower():
        return True
    return m is not None and m.upem and m.top / m.upem > 1.2

def spacingGap(level="normal", script=None, family=None, m=None):
    """ Returns (gap in em, table row used) for a --spacing level """
    row = "Arab" if script == "Arab" and not isNastaliq(script, family, m) else "default"
    gaps = SPACING_GAPS.get(row, SPACING_GAPS["default"])
    return gaps[SPACING_LEVELS.index(level)], row

def sizeFromMeasurement(m, textsize=8., gap=SPACING_GAPS["default"][1], mingap=0.5):
    """ Sets m.fontsize from the tallest base height and m.linespacing from the
        measured ink plus the perceived gap between lines (never below mingap pt) """
    ratio = m.basetop / m.upem
    if ratio <= 0:
        ratio = REF_BASE_TOP
    m.fontsize = round(textsize * REF_BASE_TOP / ratio, 2)
    m.gap = gap
    m.floored = gap * m.fontsize < mingap
    m.gappt = max(gap * m.fontsize, mingap)
    m.linespacing = round((m.top + m.depth) / m.upem * m.fontsize + m.gappt, 1)
    return m


# ---------------------------------------------------------------------------
# Fitting

def scriptDirection(info, stats):
    """ Returns the settings for the script and direction of the text """
    settings = {}
    # script
    script = info.script
    tscript = stats.mainscript
    if not script:
        script = tscript or "Zyyy"
        info.note("script", script, "text")
    elif tscript and tscript != script and stats.scripts[tscript] > 0.8 * sum(stats.scripts.values()):
        logger.warning(f"Metadata script {script} disagrees with text script {tscript}; using {tscript}")
        script = tscript
        info.note("script", script, "text (overrides metadata)")
    settings["fcb_script"] = script
    # direction
    direction = info.direction
    if not direction:
        rtl = stats.bidi.get("R", 0) + stats.bidi.get("AL", 0)
        direction = "rtl" if rtl > 0.5 * sum(stats.bidi.values()) else "ltr"
        info.note("direction", direction, "text")
    settings["fcb_textDirection"] = direction
    settings["c_RTLbookBinding"] = direction == "rtl"
    settings["c_RTLpagination"] = direction == "rtl"
    return settings

def fitFont(info, stats, fontdir, finder, textsize=8., spacing="normal", gap=None, mingap=0.5,
            forcefont=None, script=None, direction=None, preferred=()):
    """ Returns (settings, font family or None). The settings give the body font that
        covers the text, with its digit mapping, and the font size and line spacing
        that suit it. With no text, the size is textsize and the lines are set solid.
        When the font can't be found here, there is no size or line spacing. When
        script is not given, the settings also give the script and direction of the
        text. A font hint whose source is in preferred is used without question. """
    from ptxprint.font import cachepath
    settings = {}
    if script is None:
        settings.update(scriptDirection(info, stats))
        script = settings["fcb_script"]
        direction = settings["fcb_textDirection"]
    os.makedirs(fontdir, exist_ok=True)
    found = findFont(info, stats, fontdir, finder, forcefont=forcefont, preferred=preferred, script=script)
    family = None
    if found is None:
        logger.error("No font found that covers the text")
    else:
        family, fpath, fsource = found
        cachepath(fontdir)
        info.note("font", family, fsource)
        feats = info.fontfeats.get(family.casefold(), "")
        mapping, msource = digitMapping(stats, info.numerals)
        if mapping:
            info.note("digits", mapping, msource)
        settings["_font"] = (family, feats, mapping, script)
        if fpath is None:
            info.note("note", "font not found here; template size kept", fsource)
            return settings, family
        if not len(stats.clusters):
            extent = fontExtent(fpath)
            if extent is None:
                info.note("note", "font can't be read; template size kept", fpath)
                return settings, family
            settings["s_fontsize"] = round(textsize, 2)
            settings["s_linespacing"] = round(extent * textsize, 1)
            settings["c_lockFontSize2Baseline"] = False
            info.note("font size", settings["s_fontsize"], "template (no text to measure)")
            info.note("line spacing", settings["s_linespacing"], f"set solid: ascent + descent {extent:.3f}em")
            return settings, family
        hbfeats = {}
        # a leading /GR (or /GR/B...), as in a TeX font name, sets the font to Graphite
        flags = re.match(r"(?:/[^:;,/]+)*", feats or "").group(0)
        graphite = "gr" in [x.lower() for x in flags.split("/")]
        for f in re.split(r"[,\s]+", (feats or "")[len(flags):].lstrip(":")):
            if "=" in f:
                k, v = f.split("=", 1)
                try:
                    hbfeats[k.strip()] = int(v)
                except ValueError:
                    pass
        try:
            m = measureText(fpath, stats.wordcounts, stats.clusters, script=script.lower() if script else None,
                            lang=info.langtag.split("-")[0] if info.langtag else None,
                            direction=direction, features=hbfeats, graphite=graphite)
        except ImportError as e:
            logger.warning(f"Can't measure the text: {e}")
            info.note("note", "text can't be measured (no HarfBuzz); template size kept", str(e))
            return settings, family
        gap, row = (gap, "--gap") if gap is not None else spacingGap(spacing, script, family, m)
        sizeFromMeasurement(m, textsize, gap, mingap)
        info.note("font size", m.fontsize, f"tallest base height {m.basetop/m.upem:.3f}em")
        info.note("line spacing", m.linespacing,
                  f"top {m.top/m.upem:.3f}em + depth {m.depth/m.upem:.3f}em + gap {m.gap:.2f}em "
                  f"({spacing}, {row})" + (f", raised to --mingap {mingap}pt" if m.floored else ""))
        if m.nographite:
            info.note("note", "measured without Graphite (this HarfBuzz has none), but the font is set "
                      "to Graphite: it may print taller or deeper", fpath)
        inkmax = (m.topmax + m.depthmax) / m.upem * m.fontsize
        if m.linespacing < inkmax:
            info.note("note", f"rare tall/deep clusters ({inkmax:.1f}pt) may touch adjacent lines",
                      "99.5% ink extent")
        settings["s_fontsize"] = m.fontsize
        settings["s_linespacing"] = m.linespacing
        settings["c_lockFontSize2Baseline"] = False
    return settings, family

def _nofetch(url, *a, **kw):
    return None

def _nodownload(url, dest, *a, **kw):
    return False

def fitSettings(view, tmeta, nointernet=False):
    """ Returns (settings, report) for a new config from a template: the script,
        direction, body font, font size and line spacing that suit the open project's
        text. tmeta is the template's metadata. The report is a list of
        (key, value, source) notes. """
    info = projectInfo(view)
    stats = analyseText(info, maxchapters=FIT_CHAPTERS)
    finder = FontFinder(fetch=_nofetch, download=_nodownload) if nointernet else FontFinder()
    fontdir = os.path.join(info.prjpath, "shared", "fonts")
    spacing = tmeta.get("spacing", "normal")
    if spacing not in SPACING_LEVELS:
        logger.warning(f"Unknown template spacing {spacing}; using normal")
        spacing = "normal"
    gap = tmeta.get("gap", None)
    settings, family = fitFont(info, stats, fontdir, finder,
                               textsize=float(tmeta.get("textsize", 8.)), spacing=spacing,
                               gap=float(gap) if gap is not None else None,
                               mingap=float(tmeta.get("mingap", 0.5)),
                               preferred=("Settings.xml",))     # the font the user of the project has
    if info.ptfontsize > 0 and "s_fontsize" in settings:
        ratio = info.ptfontsize / 12
        settings["s_fontsize"] = round(settings["s_fontsize"] * ratio, 2)
        settings["s_linespacing"] = round(settings["s_linespacing"] * ratio, 1)
        info.note("size ratio", f"{ratio:.3f}",
                  f"Settings.xml DefaultFontSize {info.ptfontsize:g}: font size {settings['s_fontsize']}, "
                  f"line spacing {settings['s_linespacing']}")
    for k in tmeta.get("keep", None) or []:
        settings.pop("_font" if k == "bl_fontR" else k, None)
    return settings, info.report

def applyFitted(view, settings):
    """ Sets fitted settings on a view. The fitted font becomes the body font, with
        its features and digit mapping, and the bold and italic faces follow it. """
    from ptxprint.font import FontRef
    font = None
    for k, v in settings.items():
        if k == "_font":
            font = v
        else:
            view.set(k, v)
    if font is not None:
        family, feats, mapping, script = font
        fref = FontRef(family, "")
        if feats:
            fref.updateFeats(feats)
        if mapping:
            fref.feats['mapping'] = 'mappings/{}digits'.format(mapping)
        view.set("bl_fontR", fref)
        view.onFontChanged(None)
