#!/usr/bin/env python3
"""
coverwizard.py — PTXprint Cover Wizard
[PTXprint integration] markers indicate where fields map to project config.
"""

import os
import sys
import json
import math
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Pango, PangoCairo
import cairo
import re

from ptxprint.utils import coltoonemax, coltotex, gsmToUm, umToGsm, coverSeparator
from PIL import Image

# The cover's headings: wizard key -> (USFM marker, variable used by default, cover-only variable)
DEFAULT_TEXT_VARS = {"title": "maintitle", "subtitle": "subtitle", "langname": "languagename"}
COVER_ONLY_VARS = {"title": "covertitle", "subtitle": "coversubtitle", "langname": "coverlangname"}
TEXT_MARKERS = {"title": "mt1", "subtitle": "mt2", "langname": "mt3"}
VARNAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def coverFontFamily(view, mkr=None):
    """The font family cover text prints in: the cover style's font, else the marker's, else the body font.
    Falls back to 'Sans' (Pango then finds a font with the glyphs needed)."""
    if view is None:
        return "Sans"
    se = getattr(view, "styleEditor", None)
    if mkr and se is not None:
        for m in (f"cat:coverfront|{mkr}", f"cat:coverback|{mkr}", mkr):
            v = se.getval(m, "FontName", None, includebase=True)
            name = getattr(v, "name", None) or (str(v).strip() if v else "")
            if name and not name.startswith("["):       # [file.ttf] names a file, not a family
                return name
    try:
        f = view.get("bl_fontR")
        if getattr(f, "name", None):
            return f.name
    except Exception:
        pass
    return "Sans"


def coverTextBold(view, mkr):
    """Whether the cover style (or the marker it is based on) is bold."""
    se = getattr(view, "styleEditor", None) if view is not None else None
    if se is None:
        return mkr == "mt1"
    for m in (f"cat:coverfront|{mkr}", mkr):
        if se.getval(m, "Bold", None, includebase=True) is not None:
            return True
    return False


# TeX sets cover headings wider than Pango measures them (synthetic bold, word spacing): on the WSG cover a
# Telugu title line measured 72.6mm in Pango and printed 80.8mm. So wrapping is judged against a narrower width.
TEX_WIDTH_FACTOR = 1.12


def textLineCount(text, family, sizeMm, widthMm, bold=False):
    """How many lines 'text' takes when TeX sets it at sizeMm in 'family' across widthMm (measured with Pango,
    allowing for TeX setting it a little wider)."""
    if not text or widthMm <= 0:
        return 1
    widthMm = widthMm / TEX_WIDTH_FACTOR
    try:
        ctx = PangoCairo.FontMap.get_default().create_context()
        layout = Pango.Layout.new(ctx)
        unit = 10.0         # work in tenths of a mm so hinting doesn't matter
        fd = Pango.FontDescription()
        fd.set_family(family or "Sans")
        fd.set_absolute_size(max(0.1, sizeMm) * unit * Pango.SCALE)
        fd.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
        layout.set_font_description(fd)
        layout.set_width(int(widthMm * unit * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(text, -1)
        return max(1, layout.get_line_count())
    except Exception:
        return 1


def zvarUsage(frtText, name):
    r"""The \periph names (outside the cover periphs) in FRTlocal.sfm text that use \zvar|name\*."""
    body = frtText.split(coverSeparator)[0]
    res = []
    periph = None
    for line in body.splitlines():
        m = re.match(r"\s*\\periph\s+([^|\n]*)", line)
        if m:
            periph = m.group(1).strip()
        if rf"\zvar|{name}\*" in line:
            where = periph or "(before any \\periph)"
            if where not in res:
                res.append(where)
    return res


# ─────────────────────────────────────────────────────────────────────────────
# State
# ─────────────────────────────────────────────────────────────────────────────

class WorkingCoverState:
    modelmap = {
        "": "coverbleed",
        "spine_width_computed_mm": "spinewidth",
        "": "coverartbleed",
        "": "spineoverlapback",
        "": "spineoverlapfront"
    }

    def __init__(self):
        # Step 1
        self.spine_enabled: bool = False
        self.pagecount: int = 0
        self.binding_type: str = "paperback"
        self.rtl_binding: bool = False
        self.spine_width_mode: str = "auto"    # auto | manual
        self.paper_gsm: float = 80.0
        self.paper_thickness_um: float = 106.0  # matches 80 gsm
        self.spine_width_mm: float = 0.0        # manual override
        self.spine_width_computed_mm: float = 0.0

        # Step 2
        self.coverage_pattern: str = "none"
        self.img_primary_path: str = ""
        self.img_primary_fit: str = "stretch"
        self.img_primary_opacity: int = 100
        self.img_secondary_path: str = ""
        self.img_secondary_fit: str = "stretch"
        self.img_secondary_opacity: int = 100
        # decorative border
        self.border_enabled: bool = False
        self.border_style: str = "Han1"
        self.border_color: str = "#000000"
        
        # Step 3
        self.bg_mode: str = "white"
        self.bg_color: str = "#4a90d9"
        self.bg_opacity: int = 100

        # Step 4
        self.title: str = ""
        self.title_position_pct: int = 25        # near top-quarter by default
        self.title_in_box: bool = False
        self.title_color: str = "#0d0d20"
        self.title_size_pct: int = 100

        self.subtitle_enabled: bool = False
        self.subtitle: str = ""
        self.subtitle_position_pct: int = 38
        self.subtitle_color: str = "#1a1a30"
        self.subtitle_size_pct: int = 80

        self.langname_enabled: bool = False
        self.langname: str = ""
        self.langname_position_pct: int = 80     # near bottom by default
        self.langname_color: str = "#1a1a30"
        self.langname_size_pct: int = 75

        # The variable (\zvar) each heading is stored in; the text boxes edit that variable's value
        self.title_var: str = DEFAULT_TEXT_VARS["title"]
        self.subtitle_var: str = DEFAULT_TEXT_VARS["subtitle"]
        self.langname_var: str = DEFAULT_TEXT_VARS["langname"]

        self.fgimage_enabled: bool = False
        self.fgimage_path: str = ""
        self.fgimage_position_pct: int = 55      # centre-lower
        self.fgimage_size_pct: int = 80          # percentage of available width
        self.fgimage_bg_trans: int = 100  # 0=fully transparent, 100=opaque

        # Step 5
        # spine text styling
        self.spine_text_size_pct: int = 150
        self.spine_text_color: str = "#0d0d20"
        self.spine_text_vpos_pct: int = 50      # % down the spine
        self.spine_title: bool = True
        self.spine_subtitle: bool = False
        self.spine_langname: bool = False
        self.spine_orientation: str = "v_ttb"
        # publisher on spine
        self.spine_publisher_enabled: bool = False
        self.spine_publisher_size_pct: int = 75
        self.spine_publisher_vpos_pct: int = 85
        self.spine_publisher_color: str = "#0d0d20"
        self.spine_publisher: str = ""
        self.pub_orientation: str = "v_ttb"
        self.spine_pub_logo_enabled: bool = False
        self.spine_pub_logo_path: str = ""
        self.spine_pub_logo_scale: int = 70
        self.spine_pub_logo_vpos_pct: int = 90
        self.spine_pub_logo_rotation: str = "none"   # none | cw | ccw
        
        # Step 6
        self.backtext_enabled: bool = False
        self.backtext: str = ""
        self.logo_enabled: bool = False
        self.logo_path: str = ""
        self.logo_scale: int = 100
        self.logo_hpos: str = "centre"  # inner | centre | outer
        self.logo_vpos_pct: int = 90    # 0=top, 100=bottom (vertical position %)
        self.isbn_enabled: bool = False
        self.isbn: str = ""
        self.isbn_hpos: str = "inner"   # inner | centre | outer
        # Gap between the ISBN box and the spine (or outer edge), so it is not hard against the fold
        self.isbn_gap_mm: float = 10.0

        # Summary of the cover styles and periphs as the wizard left them (see ViewModel.coverFingerprint).
        # If they no longer match, something else has changed the cover since.
        self.fingerprint: str = ""

    def saveConfig(self, config):
        if not config.has_section("coverwiz"):
            config.add_section("coverwiz")
        for k, v in vars(self).items():
            if isinstance(v, bool):
                config.set("coverwiz", k, "true" if v else "false")
            elif isinstance(v, (int, float, str)):
                config.set("coverwiz", k, str(v))

    def loadConfig(self, config):
        if not config.has_section("coverwiz"):
            return False
        defaults = WorkingCoverState()
        for k, default_val in vars(defaults).items():
            if not config.has_option("coverwiz", k):
                continue
            raw = config.get("coverwiz", k)
            if isinstance(default_val, bool):
                setattr(self, k, raw.lower() == "true")
            elif isinstance(default_val, int):
                try:
                    setattr(self, k, int(float(raw)))
                except (ValueError, TypeError):
                    pass
            elif isinstance(default_val, float):
                try:
                    setattr(self, k, float(raw))
                except (ValueError, TypeError):
                    pass
            elif isinstance(default_val, str):
                setattr(self, k, raw)
        return True

    def readFromView(self, view):
        """Reconstruct wizard state from styles (ptxprint.sty) and FRTlocal.sfm.
        Called when opening the wizard after a restart with no coverwiz config section."""
        import os
        se = view.styleEditor

        def _color(mrk, key, default="#000000"):
            raw = se.getval(mrk, key, None)
            if not raw:
                return default
            raw = str(raw).strip().lstrip("x").lstrip("#")
            return ("#" + raw) if len(raw) == 6 else default

        def _float(mrk, key, default=0.0):
            try:
                return float(se.getval(mrk, key, default) or default)
            except (ValueError, TypeError):
                return default

        # ── Publication variables ─────────────────────────────────────
        t = view.getvar('maintitle', '')
        if t:
            self.title = t
        sub = view.getvar('subtitle', '')
        if sub:
            self.subtitle = sub
            self.subtitle_enabled = True
        ln = view.getvar('languagename', '')
        if ln:
            self.langname = ln
            self.langname_enabled = True
        isb = view.getvar('isbn', '')
        if isb:
            self.isbn = isb
            self.isbn_enabled = True

        # ── Cover tab settings ────────────────────────────────────────
        try:
            self.spine_enabled = bool(view.get("c_inclSpine"))
        except Exception:
            pass
        try:
            self.rtl_binding = bool(view.get("c_RTLbookBinding"))
        except Exception:
            pass
        try:
            sw = float(view.get("l_spineWidth") or 0)
            if sw > 0:
                self.spine_width_computed_mm = sw
                self.spine_width_mode = "manual"
                self.spine_width_mm = sw
        except (ValueError, TypeError, Exception):
            pass
        # Page count: prefer the cover tab's total-pages value, then PDF viewer
        try:
            if view.get("c_overridePageCount"):
                pc = int(view.get("s_totalPages") or 0)
            else:
                pc = int(getattr(getattr(view, "pdf_viewer", None), "numpages", 0) or 0)
            if pc > 0:
                self.pagecount = pc
        except (ValueError, TypeError, AttributeError, Exception):
            pass

        # ── Styles: border ────────────────────────────────────────────
        border_val = se.getval("cat:coverfront|esb", "Border", None)
        if border_val and str(border_val) not in ("", "None", "false"):
            self.border_enabled = True
            self.border_style = str(se.getval("cat:coverfront|esb", "BorderRef", "Han1"))
            self.border_color = _color("cat:coverfront|esb", "BorderColor")

        # ── Styles: background ────────────────────────────────────────
        for mrk in ("cat:coverwhole|esb", "cat:coverfront|esb"):
            bgc = se.getval(mrk, "BgColor", None)
            if bgc and str(bgc) not in ("", "None"):
                self.bg_mode = "solid"
                self.bg_color = _color(mrk, "BgColor")
                break
        for mrk in ("cat:coverwhole|esb", "cat:coverfront|esb"):
            alpha = se.getval(mrk, "Alpha", None)
            if alpha is not None:
                try:
                    self.bg_opacity = max(0, min(100, int(float(alpha) * 100)))
                except (ValueError, TypeError):
                    pass
                break

        # ── Styles: background image ──────────────────────────────────
        def _bgImage(part):
            v = se.getval(f"cat:cover{part}|esb", "BgImage", None)
            return str(v) if v and str(v) not in ("", "None") else None

        def _readImage(part, which):
            setattr(self, f"img_{which}_path", _bgImage(part))
            scale = str(se.getval(f"cat:cover{part}|esb", "BgImageScale", "1x1"))
            ofs = str(se.getval(f"cat:cover{part}|esb", "BgImageCropOfs", "0.5x0.5"))
            fits = {v: k for k, v in self.cropOffsets.items()}
            setattr(self, f"img_{which}_fit", "stretch" if scale == "1x1" else fits.get(ofs, "crop_centre"))
            a = se.getval(f"cat:cover{part}|esb", "BgImageAlpha", None)
            if a is not None:
                try:
                    setattr(self, f"img_{which}_opacity", max(0, min(100, int(float(a) * 100))))
                except (ValueError, TypeError):
                    pass

        if _bgImage("whole"):
            self.coverage_pattern = "wrap_all"
            _readImage("whole", "primary")
        elif _bgImage("front") and _bgImage("back"):
            self.coverage_pattern = "front_back_separate"
            _readImage("front", "primary")
            _readImage("back", "secondary")
        elif _bgImage("front"):
            self.coverage_pattern = "front_only"
            _readImage("front", "primary")
        elif _bgImage("back"):
            self.coverage_pattern = "back_only"
            _readImage("back", "primary")

        # ── Styles: ISBN box gap from the spine/edge ──────────────────
        ind = se.getval("cat:ISBNbox|esb", "FirstLineIndent", None)
        if ind is not None:
            try:
                self.isbn_gap_mm = round(float(ind) * self.indentUnitMm(view), 1)
            except (ValueError, TypeError):
                pass

        # ── Styles: text colours and sizes ────────────────────────────
        base_mt1 = _float("mt1", "FontSize", 12.0)
        v = se.getval("cat:coverfront|mt1", "FontSize", None)
        if v is not None and base_mt1 > 0:
            try:
                self.title_size_pct = max(50, min(400, int(round(float(v) / base_mt1 * 100))))
            except (ValueError, TypeError):
                pass
        c = se.getval("cat:coverfront|mt1", "Color", None)
        if c:
            self.title_color = _color("cat:coverfront|mt1", "Color")

        base_mt2 = _float("mt2", "FontSize", base_mt1 * 0.8)
        v = se.getval("cat:coverfront|mt2", "FontSize", None)
        if v is not None and base_mt2 > 0:
            try:
                self.subtitle_size_pct = max(50, min(200, int(round(float(v) / base_mt2 * 100))))
            except (ValueError, TypeError):
                pass
        c = se.getval("cat:coverfront|mt2", "Color", None)
        if c:
            self.subtitle_color = _color("cat:coverfront|mt2", "Color")

        spine_v = se.getval("cat:coverspine|mt1", "FontSize", None)
        if spine_v is not None and base_mt1 > 0:
            # wizard set: base_mt1 * 0.65 * spine_text_size_pct / 100
            try:
                self.spine_text_size_pct = max(50, min(200,
                    int(round(float(spine_v) / (base_mt1 * 0.65) * 100))))
            except (ValueError, TypeError):
                pass
        c = se.getval("cat:coverspine|mt1", "Color", None)
        if c:
            self.spine_text_color = _color("cat:coverspine|mt1", "Color")

        # ── FRTlocal.sfm ──────────────────────────────────────────────
        frt_path = view.configFRT()
        if frt_path and os.path.exists(frt_path):
            try:
                with open(frt_path, encoding="utf-8", errors="replace") as fh:
                    self._readFRTPeriphs(fh.read(), view)
            except OSError:
                pass

    def _readFRTPeriphs(self, frt_txt, view):
        """Parse FRTlocal.sfm for cover periph content and reconstruct wizard state."""
        import re

        # Split into periph sections keyed by id
        sections = {}
        cur_id = None
        cur_lines = []
        for line in frt_txt.splitlines(keepends=True):
            m = re.match(r'\s*\\periph\b[^|]*\|[^"]*id\s*=\s*"([^"]+)"', line)
            if m:
                if cur_id:
                    sections[cur_id] = "".join(cur_lines)
                cur_id = m.group(1)
                cur_lines = [line]
            elif cur_id is not None:
                cur_lines.append(line)
        if cur_id:
            sections[cur_id] = "".join(cur_lines)

        def _mm_from_zgap(val_str, unit):
            v = float(val_str)
            if unit == 'pt':
                return v * 25.4 / 72.0
            if unit == 'in':
                return v * 25.4
            return v  # assume mm

        # ── Front cover ───────────────────────────────────────────────
        front = sections.get("coverfront", "")
        if front:
            # a heading line is \mtN \zvar|name\*, whichever variable the user chose for it
            headings = {}
            for hkey, mkr in TEXT_MARKERS.items():
                hm = re.search(rf'\\{mkr}\s+\\zvar\|([A-Za-z0-9_-]+)\\\*', front)
                if hm:
                    headings[hkey] = hm.group(1)
            if "title" not in headings:
                self.title = ""         # title deliberately left off the cover (it's in the artwork)
            for hkey, name in headings.items():
                setattr(self, f"{hkey}_var", name)
                val = view.getvar(name, "") if view is not None else ""
                if val:
                    setattr(self, hkey, val)
            # First note what is on the cover and the gap before each part, then turn the gaps into
            # positions with the same geometry createCoverPeriphs uses, so the settings round-trip.
            order = []      # (key, gap before it in mm)
            gap_mm = 0.0
            for line in front.splitlines():
                line = line.strip()
                m = re.match(r'\\zgap\|([0-9.]+)(mm|pt|in|)\\?\*', line)
                if m:
                    gap_mm += _mm_from_zgap(m.group(1), m.group(2) or "mm")
                    continue
                hm = re.match(r'\\(mt[123])\s+\\zvar\|([A-Za-z0-9_-]+)\\\*', line)
                if hm:
                    key = {v: k for k, v in TEXT_MARKERS.items()}[hm.group(1)]
                    if key == "subtitle":
                        self.subtitle_enabled = True
                    elif key == "langname":
                        self.langname_enabled = True
                elif re.search(r'\\fig ?\|', line) and re.search(r'pgpos="[hp]c"', line):
                    self.fgimage_enabled = True
                    key = "fgimage"
                    src = re.search(r'src="([^"]+)"', line)
                    if src:
                        self.fgimage_path = src.group(1)
                    sc = re.search(r'scale="([0-9.]+)"', line)
                    try:
                        self.fgimage_size_pct = max(10, min(150, int(round(float(sc.group(1)) * 100)))) if sc else 100
                    except ValueError:
                        pass
                else:
                    continue
                order.append((key, gap_mm))
                gap_mm = 0.0
            try:
                height, items = self.frontCoverGeometry(view)
            except Exception:
                height, items = 0.0, []
            heights = {k: h for k, _, h, _ in items}
            basepos = 0.0
            for key, gap in order:
                top = basepos + gap
                h = heights.get(key, 0.0)
                if height - h > 0:
                    setattr(self, f"{key}_position_pct", max(0, min(100, int(round(top / (height - h) * 100)))))
                basepos = top + h

        # ── Back cover ────────────────────────────────────────────────
        back = sections.get("coverback", "")
        if back:
            # Back text: \m <text>  (may span one or more lines until next marker)
            m = re.search(r'\\m (.+)', back)
            if m:
                bt = m.group(1).strip()
                if bt:
                    self.backtext = bt
                    self.backtext_enabled = True

            # Logo figure
            logo_m = re.search(r'\\fig ?\|src="([^"]+)"[^\n]*?pgpos="([^"]*)"[^\n]*?\\fig\*', back)
            if logo_m:
                # (an optional scale group inside the pattern above never matches, as the lazy run before it skips it)
                scale_m = re.search(r'scale="([^"]*)"', logo_m.group(0))
                self.logo_enabled = True
                self.logo_path = logo_m.group(1)
                inner, outer = ("hl", "hr") if self.rtl_binding else ("hr", "hl")
                pgpos_rev = {inner: "inner", outer: "outer", "hc": "centre",
                             "qr": "inner", "p": "outer", "pc": "centre"}   # codes from older wizards
                self.logo_hpos = pgpos_rev.get(logo_m.group(2), "centre")
                if scale_m:
                    try:
                        # scale= is a fraction of the column width; the slider is a % of the preview's fit size
                        fitWidth, _aspect, colWidth = self.backLogoFit(view)
                        self.logo_scale = max(10, min(200,
                            int(round(float(scale_m.group(1)) * colWidth / fitWidth * 100))))
                    except (ValueError, TypeError):
                        pass
                # the logo's zgap is logo_vpos_pct/100*room - above (see backLogoGeometry),
                # so use the last zgap before the figure, not the cumulative total
                last_back_zgap_mm = 0.0
                for bl in back.splitlines():
                    bl = bl.strip()
                    m2 = re.match(r'\\zgap\|([0-9.]+)(mm|pt|in|)\\?\*', bl)
                    if m2:
                        last_back_zgap_mm = _mm_from_zgap(m2.group(1), m2.group(2) or "mm")
                    elif re.search(r'\\fig ?\|', bl) and 'pgpos=' in bl:
                        above, room = self.backLogoGeometry(view)
                        if room > 0:
                            self.logo_vpos_pct = max(0, min(100,
                                int(round((last_back_zgap_mm + above) / room * 100))))
                        break

            # ISBN horizontal position comes from the style of the ISBN box
            if re.search(r'\\cat ISBNbox\\cat\*', back):
                code = str(view.styleEditor.getval("cat:ISBNbox|esb", "Position", "hc", includebase=True))
                if code == "hc":
                    self.isbn_hpos = "centre"
                else:
                    inner = "hl" if self.rtl_binding else "hr"
                    self.isbn_hpos = "inner" if code == inner else "outer"

    # The style settings the wizard writes. They are cleared on every cover marker before being applied,
    # so nothing from an earlier layout (e.g. another coverage pattern) is left behind.
    managedStyleKeys = ("Alpha", "BgColor", "BgImage", "BgImageScale", "BgImageScaleTo", "BgImageAlpha",
                        "BgImageOversize", "BgImageCropOfs", "Border", "BorderStyle", "BorderRef", "BorderColor", "BorderFillColor",
                        "BorderMargin", "BorderWidth")

    # \BgImageCropOfs XxY for each crop fit: 0x0 anchors the image's bottom-left corner, 1x1 its top-right
    # (see docs/documentation/covers.md). Matches what the preview draws in _paintPixbuf.
    cropOffsets = {"crop_centre": "0.5x0.5", "crop_top": "0.5x1", "crop_bottom": "0.5x0",
                   "crop_left": "0x0.5", "crop_right": "1x0.5"}

    @staticmethod
    def indentUnitMm(view):
        """The size of one IndentUnit (Layout tab, set in inches) in mm."""
        try:
            return float(view.get("s_indentUnit") or 1.0) * 25.4
        except (ValueError, TypeError):
            return 25.4

    def isbnIndent(self, view):
        """The ISBN box's gap from the spine/edge as a FirstLineIndent value (in IndentUnits)."""
        return round(max(0.0, self.isbn_gap_mm) / self.indentUnitMm(view), 3)

    def varName(self, key):
        """The variable the heading 'key' (title, subtitle, langname) is stored in."""
        name = (getattr(self, f"{key}_var", "") or "").strip()
        return name if VARNAME_RE.match(name) else DEFAULT_TEXT_VARS[key]

    def zvar(self, key):
        return rf"\zvar|{self.varName(key)}\*"

    def hasTitle(self):
        """The title is optional: it can be left blank when it is already part of the cover artwork."""
        return bool(self.title.strip())

    def isbnPosition(self):
        """The Position of the ISBN box on the back cover. Inner is the spine side: the right of the
        back cover for a left-to-right binding, the left for a right-to-left one."""
        if self.isbn_hpos == "centre":
            return "hc"
        inner, outer = ("hl", "hr") if self.rtl_binding else ("hr", "hl")
        return inner if self.isbn_hpos == "inner" else outer

    def updateView(self, view):
        for part in ("whole", "front", "spine", "back"):
            view.styleEditor.clearUserKeys(f"cat:cover{part}|esb", self.managedStyleKeys)
        view.styleEditor.clearUserKeys("cat:ISBNbox|esb", ("Position", "FirstLineIndent"))
        def setfront(k, v, all=False):
            view.styleEditor.setval("cat:coverwhole|esb" if all else "cat:coverfront|esb", k, v)
        if self.border_enabled:
            setfront("BorderStyle", "ornaments")
            setfront("Border", "All")
            setfront("BorderRef", self.border_style)
            setfront("BorderColor", self.border_color)
            setfront("BorderFillColor", self.border_color)
            setfront("BorderMargin", 15)
            setfront("BorderWidth", 18)
            view.set("c_useOrnaments", True)
        else:
            setfront("Border", None)
            for a in "Style Ref Color".split():
                setfront("Border"+a, "")
        if self.bg_mode == "solid":
            setfront("BgColor", self.bg_color.replace("#", "x"), all=True)
        elif self.bg_mode == "white":
            setfront("BgColor", None, all=True)
            setfront("Alpha", "0", all=True)
        setfront("Alpha", self.bg_opacity / 100, all=True)
        for part in ("whole", "front", "spine", "back"):
            for c in ("BgImage", "BgImageScale", "BgImageScaleTo", "BgImageAlpha", "BgImageOversize", "BgImageCropOfs"):
                view.styleEditor.setval(f"cat:cover{part}|esb", c, None)
        # Which cover panel(s) each image goes on: (panel carrying the image, extra panels sharing its
        # transparency, image path, fit, opacity). This must match what the preview draws (_drawImages).
        primary = (self.img_primary_path, self.img_primary_fit, self.img_primary_opacity)
        secondary = (self.img_secondary_path, self.img_secondary_fit, self.img_secondary_opacity)
        placements = {
            "wrap_all":            [("coverwhole", [], primary)],
            "front_only":          [("coverfront", [], primary)],
            "front_spine":         [("coverfront", ["coverspine"], primary)],
            "back_only":           [("coverback", [], primary)],
            "back_spine":          [("coverback", ["coverspine"], primary)],
            "front_back_separate": [("coverfront", [], primary), ("coverback", [], secondary)],
        }.get(self.coverage_pattern, [])
        for target, shared, (path, fit, opacity) in placements:
            if not path:
                continue
            mkr = f"cat:{target}|esb"
            view.styleEditor.setval(mkr, "BgImage", path)
            view.styleEditor.setval(mkr, "BgImageScaleTo", "colbleed")
            if fit in self.cropOffsets:
                # Scale to cover the whole panel, then crop; the offset picks which part stays visible
                view.styleEditor.setval(mkr, "BgImageScale", "x")
                view.styleEditor.setval(mkr, "BgImageOversize", "crop")
                view.styleEditor.setval(mkr, "BgImageCropOfs", self.cropOffsets[fit])
            else:   # stretch: fill the panel exactly, ignoring the image's shape
                view.styleEditor.setval(mkr, "BgImageScale", "1x1")
            view.styleEditor.setval(mkr, "BgImageAlpha", opacity / 100)
            # Set Alpha (background-colour opacity) inversely on the cover style(s) carrying the image,
            # so high image-opacity → low white-overlay → image shows through.
            for t in [target] + shared:
                view.styleEditor.setval(f"cat:{t}|esb", "Alpha", 1 - opacity / 100)
            # todo: cropping images
        for m in (('mt1', 'title'), ('mt2', 'subtitle'), ('mt3', 'langname')):
            sz = self.baseFontSize(view, m[0])
            view.styleEditor.setval(f"cat:coverfront|{m[0]}", 'FontSize', self.coverFontSize(view, m[1]))
            view.styleEditor.setval(f"cat:coverfront|{m[0]}", 'Color', getattr(self, m[1]+"_color").replace("#", "x"))
            if self.spine_enabled and m[0] != 'mt3':
                view.styleEditor.setval(f"cat:coverspine|{m[0]}", 'FontSize', sz * 0.65 * getattr(self, "spine_text_size_pct") / 100)
                view.styleEditor.setval(f"cat:coverspine|{m[0]}", 'Color', getattr(self, "spine_text_color").replace("#", "x"))
        if self.hasTitle():
            # Left alone when blank: the variable may be used elsewhere (e.g. the title page)
            view.setvar(self.varName("title"), self.title)
        if self.subtitle_enabled:
            view.setvar(self.varName("subtitle"), self.subtitle)
        if self.langname_enabled:
            view.setvar(self.varName("langname"), self.langname)
        if self.isbn_enabled:
            view.setvar('isbn', self.isbn)
            view.styleEditor.setval("cat:ISBNbox|esb", "Position", self.isbnPosition())
            # Gap between the box and the edge it is aligned to: for an hl/hr sidebar, FirstLineIndent
            # (in IndentUnits) is kerned in on that side. Padding on coverback must NOT be used for this:
            # it moves the back cover's background image too.
            view.styleEditor.setval("cat:ISBNbox|esb", "FirstLineIndent", self.isbnIndent(view))
        # An earlier version of the wizard put the gap on the back cover as padding; remove it
        view.styleEditor.setval("cat:coverback|esb", "BoxHPadding", None)
        view.styleEditor.setval("cat:coverback|esb", "BoxBPadding", None)
        if self.spine_enabled and self.spine_width_computed_mm > 0.:
            view.set("l_spineWidth", str(self.spine_width_computed_mm))
            view.set("c_inclSpine", True)
            view.set("s_coverBleed", float(view.get("s_bleed")))
        else:
            view.set("c_inclSpine", False)
            view.set("s_coverBleed", 0)
        # The cover periphs live in the local front matter, so that has to be switched on
        if not view.get("c_frontmatter"):
            view.set("c_frontmatter", True)
            view.sensiVisible("c_frontmatter")
        self.createCoverPeriphs(view)

    def getBorderVal(self, view, mkr, vh, key):
        val = view.styleEditor.getval(mkr, f"{key}{vh}Padding", None)
        if val is None:
            val = float(view.styleEditor.getval(mkr, f"{key}Padding", 0))
        return val

    def backLogoFit(self, view):
        """Return (fitWidth, aspect, colWidth) in mm: the logo's width at 100%, its height/width, and the back
        cover's column width. As in the preview, 100% fits the logo inside a square whose side is the smaller of
        40% of the panel's width and 25% of its height, so wide and tall logos come out a similar size."""
        pwidth, pheight = view.calcPageSize()
        ptToMm = 25.4 / 72.27
        hpad = 0.0
        for v in ("L", "R"):
            hpad += max(0.0, float(self.getBorderVal(view, "cat:coverback|esb", v, "Box") or 0)) * ptToMm
        try:
            with Image.open(self.logo_path) as im:
                aspect = im.size[1] / max(1, im.size[0])
        except (OSError, ValueError, AttributeError):
            aspect = 1.0        # can't read it: assume a square logo
        ref = min(pwidth * 0.4, pheight * 0.25)
        return min(ref, ref / max(aspect, 1e-6)), aspect, max(1.0, pwidth - hpad)

    def backLogoSize(self, view):
        """Return (width, aspect, colWidth) in mm for the logo at logo_scale, as the preview draws it."""
        fitWidth, aspect, colWidth = self.backLogoFit(view)
        return min(fitWidth * self.logo_scale / 100, colWidth), aspect, colWidth

    def backLogoTexScale(self, view):
        r"""The scale= to write on the logo's size="col" \fig so that it prints the size the preview shows."""
        width, _aspect, colWidth = self.backLogoSize(view)
        return width / colWidth

    def backLogoGeometry(self, view):
        r"""Return (above, room) in mm for placing the back-cover logo.

        'above' is what the back cover already holds above the logo's gap (the 1in gap and the \m line);
        'room' is how far the logo's top edge can travel down the panel and still leave the whole logo on the page.
        The logo's top sits at logo_vpos_pct% of 'room' from the top of the panel (as the wizard's preview draws it),
        so the gap written before the logo is logo_vpos_pct/100*room - above.
        """
        _pwidth, pheight = view.calcPageSize()
        ptToMm = 25.4 / 72.27
        lineMm = float(view.get("s_linespacing") or 14) * ptToMm
        vpad = 0.0
        for v in ("T", "B"):
            vpad += max(0.0, float(self.getBorderVal(view, "cat:coverback|esb", v, "Box") or 0)) * ptToMm
        panelHeight = pheight - vpad
        mSpacing = float(view.styleEditor.getval("cat:coverback|m", "LineSpacing", 1.0) or 1.0)
        above = 25.4 + mSpacing * lineMm
        logoWidth, aspect, _colWidth = self.backLogoSize(view)
        logoHeight = min(logoWidth * aspect, panelHeight)
        # keep two lines in hand: one for the glue TeX adds around the gap and the picture (measured at ~4.4mm
        # on A5), one so that even at 100% the logo stays clear of the trim edge
        room = max(0.0, panelHeight - logoHeight - 2 * lineMm)
        return above, room

    def frontTextArea(self, view):
        """(height, width) in mm of the area the front cover is set in: the text area, less any box padding."""
        pwidth, _pheight = view.calcPageSize()
        ptToMm = 25.4 / 72.27
        vpad = hpad = 0.0
        for v in ("T", "B"):
            vpad += max(0.0, float(self.getBorderVal(view, "cat:coverfront|esb", v, "Box") or 0)) * ptToMm
        for v in ("L", "R"):
            hpad += max(0.0, float(self.getBorderVal(view, "cat:coverfront|esb", v, "Box") or 0)) * ptToMm
        return view.calcBodyHeight()[0] - vpad, pwidth - 2 * float(view.get("s_margins") or 0) - hpad

    def baseFontSize(self, view, mkr):
        r"""The FontSize of the ordinary heading the cover heading is scaled from. The style editor holds FontSize
        as a multiple of the body size (mt1's '\FontSize 20' in a .sty file is 20/12 = 1.67 here)."""
        try:
            return float(view.styleEditor.getval(mkr, 'FontSize', 1.0, includebase=True) or 1.0)
        except (ValueError, TypeError):
            return 1.0

    def coverFontSize(self, view, key):
        """The cover heading's FontSize (a multiple of the body size): its ordinary heading's size times the
        wizard's size slider."""
        return self.baseFontSize(view, TEXT_MARKERS[key]) * getattr(self, f"{key}_size_pct") / 100

    def coverFontMm(self, view, key):
        """The size the cover heading prints at, in mm."""
        bodyFontSize = float(view.get("s_fontsize") or 12) or 12
        return self.coverFontSize(view, key) * bodyFontSize * 25.4 / 72.27

    def frontCoverPlacement(self, view):
        r"""Return (height, width, placed): the front text area in mm, and for each part on the cover, in order down
        the page, (key, top, itemHeight, usfm, gap) in mm from the top of the text area, where gap is the \zgap
        written before it (None for none). A part that can't go where asked is pushed down below the one above;
        anything whose bottom passes 'height' won't fit on the cover."""
        height, items = self.frontCoverGeometry(view)
        _h, width = self.frontTextArea(view)
        order = sorted((max(0.0, pct / 100 * (height - h)), key, h, usfm) for key, pct, h, usfm in items)
        placed = []
        basepos = 0.0
        for top, key, h, usfm in order:
            gap = None
            if top > basepos + 1.0:     # positions are whole percentages, so ignore slivers of gap
                gap = top - basepos
                basepos = top
            elif usfm.startswith(r"\fig") and placed:
                # a picture straight after a heading belongs to the heading's paragraph and is set above it;
                # a \zgap ends that paragraph first
                gap = 0.0
            placed.append((key, basepos, h, usfm, gap))
            basepos += h
        return height, width, placed

    def frontCoverGeometry(self, view):
        r"""Return (height, items) in mm for laying out the front cover.

        The front cover is set in the text area, so 'height' is the body height (less any positive box padding)
        and size="col" means the text width. Each item is (key, pct, itemHeight, usfm) for the parts that are
        switched on. An item's top sits at pct% of (height - itemHeight), as the wizard's preview draws it.
        """
        height, colWidth = self.frontTextArea(view)
        lineMm = float(view.get("s_linespacing") or 14) * 25.4 / 72.27

        def textHeight(key):
            mkr = TEXT_MARKERS[key]
            spacing = float(view.styleEditor.getval(f"cat:coverfront|{mkr}", "LineSpacing", None, includebase=True)
                            or view.styleEditor.getval(mkr, "LineSpacing", 1.0, includebase=True) or 1.0)
            # FontSize is a multiple of the body size, and the line pitch grows with it
            pitch = lineMm * spacing * max(1.0, self.coverFontSize(view, key))
            nlines = textLineCount(getattr(self, key).strip(), coverFontFamily(view, mkr), self.coverFontMm(view, key),
                                   colWidth, coverTextBold(view, mkr))
            # plus a line for the space TeX puts around a heading (measured at 1-1.2 lines on A5)
            return nlines * pitch + lineMm

        items = []
        if self.hasTitle():     # optional: the title may already be part of the cover image
            items.append(("title", self.title_position_pct, textHeight("title"), r"\mt1 " + self.zvar("title")))
        if self.subtitle_enabled:
            items.append(("subtitle", self.subtitle_position_pct, textHeight("subtitle"), r"\mt2 " + self.zvar("subtitle")))
        if self.langname_enabled:
            items.append(("langname", self.langname_position_pct, textHeight("langname"), r"\mt3 " + self.zvar("langname")))
        if self.fgimage_enabled and self.fgimage_path:
            scale = self.fgimage_size_pct / 100
            try:
                with Image.open(self.fgimage_path) as im:
                    aspect = im.size[1] / max(1, im.size[0])
            except (OSError, ValueError, AttributeError):
                aspect = 1.0
            # plus two lines for the space TeX puts above and below a picture (measured at ~1.9 lines on A5)
            imgHeight = min(colWidth * scale * aspect, height) + 2 * lineMm
            scaleAttr = "" if self.fgimage_size_pct == 100 else f' scale="{scale:.2f}"'
            items.append(("fgimage", self.fgimage_position_pct, imgHeight,
                          fr'\fig |src="{texPath(self.fgimage_path)}" size="col" pgpos="hc"{scaleAttr}\fig*'))
        return height, items

    def frontCoverLines(self, view):
        r"""The \zgap-separated items of the front cover, in order down the page."""
        res = []
        for _key, _top, _h, usfm, gap in self.frontCoverPlacement(view)[2]:
            if gap is not None:
                res.append(fr"\zgap|{gap:.1f}mm\*")
            res.append(usfm)
        return res

    def createCoverPeriphs(self, view):
        for a in ('front', 'spine', 'back'):
            if a == "spine" and not self.spine_enabled:
                continue
            res = []
            if a == 'front':
                res.append(coverSeparator)      # the cover periphs follow in FRTlocal.sfm
            res.append(fr'\periph {a}|id="cover{a}"')
            if a == 'front':
                res.extend(self.frontCoverLines(view))
                res.append(r"\vfill")
                res.append(r"\endgraf")
            elif a == 'spine':
                theight = self.spine_width_computed_mm
                text_height = view.styleEditor.getval(f"cat:cover{a}|mt1", "LineSpacing", 1.0)
                parts = []
                if self.spine_title and self.hasTitle():
                    parts.append(self.zvar("title"))
                if self.spine_subtitle and self.subtitle_enabled:
                    parts.append(self.zvar("subtitle"))
                if self.spine_langname and self.langname_enabled:
                    parts.append(self.zvar("langname"))
                res.append(r"\mt2 " + " - ".join(parts) if parts else r"\p")
            elif a == "back":
                back_height = view.styleEditor.getval(f"cat:cover{a}|m", "LineSpacing", 1.0)
                # 'h' = here; post-paragraph ('p') pictures get held and come out on the front
                inner, outer = ("hl", "hr") if self.rtl_binding else ("hr", "hl")
                positions = {"inner": inner, "centre": "hc", "outer": outer}
                res.append(r"\zgap|1in\*")
                res.append(rf"\m {self.backtext}")
                if self.logo_enabled:
                    above, room = self.backLogoGeometry(view)
                    gap = max(0.0, self.logo_vpos_pct / 100 * room - above)
                    res.append(rf"\zgap|{gap:.1f}mm\*")
                    res.append(rf'\fig |src="{texPath(self.logo_path)}" size="col" pgpos="{positions[self.logo_hpos]}" scale="{self.backLogoTexScale(view):.3f}"\fig*')
                res.append(r"\vfill")
                if self.isbn_enabled:
                    res.append(r'\ztruetext')
                    # where it sits across the cover is the Position of the ISBNbox style (see updateView)
                    res.append(r'\esb \cat ISBNbox\cat*')
                    res.append(r'\zISBNbarcode|var="isbn" height="medium"\*')
                    res.append(r'\esbe')
                    res.append(r'\ztruetext*')     # the gap below comes from the back cover's BoxBPadding
            view.periphs['cover'+a] = "\n".join(res)
            view.updateFrontMatter()
            view.onLocalFRTclicked(None)
            view.onViewerChangePage(None, None, 0, forced=True)

    def computeSpineWidth(self):
        if self.spine_width_mode == "manual":
            self.spine_width_computed_mm = max(0.0, self.spine_width_mm)
        else:
            pages = max(0, self.pagecount)
            thickness_mm = self.paper_thickness_um / 1000.0
            self.spine_width_computed_mm = (pages / 2.0) * thickness_mm

    def toDict(self):
        return {k: v for k, v in self.__dict__.items() if isinstance(v, (int, bool, str))}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def hexToRgb(h: str):
    h = h.lstrip("#")
    if len(h) != 6:
        return (0.05, 0.05, 0.15)
    return (int(h[0:2], 16)/255, int(h[2:4], 16)/255, int(h[4:6], 16)/255)

def gdkColorToHex(rgba: Gdk.RGBA) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        int(rgba.red*255), int(rgba.green*255), int(rgba.blue*255))

def _applyColorToBtn(btn, hex_color):
    rgba = Gdk.RGBA()
    if rgba.parse(hex_color):
        btn.set_rgba(rgba)

def makeLabel(text, bold=False, dim=False, wrap=True, xalign=0.0):
    lbl = Gtk.Label()
    lbl.set_xalign(xalign)
    lbl.set_line_wrap(wrap)
    if bold:
        lbl.set_markup(f"<b>{text}</b>")
    else:
        lbl.set_text(text)
    if dim:
        lbl.get_style_context().add_class("dim-label")
    lbl.show()
    return lbl

def makeHBox(spacing=8):
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    b.show()
    return b

def makeVBox(spacing=6):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    b.show()
    return b

def makeCheck(label):
    c = Gtk.CheckButton(label=label)
    c.show()
    return c

def makeRadio(label, group=None):
    r = Gtk.RadioButton.new_with_label_from_widget(group, label)
    r.show()
    return r

def makeEntry(placeholder="", width=-1):
    e = Gtk.Entry()
    e.set_placeholder_text(placeholder)
    if width > 0:
        e.set_width_chars(width)
    e.set_valign(Gtk.Align.CENTER)
    e.show()
    return e

def makeButton(label):
    b = Gtk.Button(label=label)
    b.set_valign(Gtk.Align.CENTER)
    b.show()
    return b

def makeColorButton(hexColor="#000000"):
    cb = Gtk.ColorButton()
    rgba = Gdk.RGBA()
    rgba.parse(hexColor)
    cb.set_rgba(rgba)
    cb.set_valign(Gtk.Align.CENTER)
    cb.show()
    return cb

def makeHScale(val, lo, hi, digits=0):
    adj = Gtk.Adjustment(value=val, lower=lo, upper=hi,
                         step_increment=1, page_increment=10)
    s = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
    s.set_draw_value(True)
    s.set_value_pos(Gtk.PositionType.RIGHT)
    s.set_digits(digits)
    s.set_hexpand(True)
    s.set_vexpand(False)
    s.set_valign(Gtk.Align.CENTER)
    s.set_size_request(-1, 30)
    s.show()
    return s

def makeVScale(val, lo, hi):
    """Vertical slider: 0% at top, 100% at bottom."""
    adj = Gtk.Adjustment(value=val, lower=lo, upper=hi,
                         step_increment=1, page_increment=5)
    s = Gtk.Scale(orientation=Gtk.Orientation.VERTICAL, adjustment=adj)
    s.set_draw_value(True)
    s.set_value_pos(Gtk.PositionType.RIGHT)
    s.set_digits(0)
    s.set_vexpand(False)
    s.set_valign(Gtk.Align.FILL)
    s.set_size_request(60, 80)
    s.show()
    return s

def makeCombo(items):
    cb = Gtk.ComboBoxText()
    for item_id, item_label in items:
        cb.append(item_id, item_label)
    cb.set_active(0)
    cb.set_valign(Gtk.Align.CENTER)
    cb.set_hexpand(True)
    cb.show()
    return cb

def makeRevealer(child_widget, transition=Gtk.RevealerTransitionType.SLIDE_DOWN):
    rv = Gtk.Revealer()
    rv.set_transition_type(transition)
    rv.set_reveal_child(False)
    rv.add(child_widget)
    rv.show()
    return rv

def makeFrame(label_text=None, child=None, margin_start=0):
    fr = Gtk.Frame()
    if label_text:
        fr.set_label(label_text)
    if margin_start:
        fr.set_margin_start(margin_start)
    if child:
        fr.add(child)
    fr.show()
    return fr

def makeSpinner(val, lo, hi, step=1.0, digits=0):
    adj = Gtk.Adjustment(value=val, lower=lo, upper=hi,
                         step_increment=step, page_increment=step*10)
    sp = Gtk.SpinButton(adjustment=adj, climb_rate=1.0, digits=digits)
    sp.set_valign(Gtk.Align.CENTER)
    sp.set_numeric(True)
    sp.show()
    return sp

_lastImageDir = None

def texPath(path):
    """Paths in \\fig src= must use forward slashes: TeX would read backslashes as control sequences."""
    return path.replace("\\", "/")

def openImageChooser(parent, title="Choose image"):
    global _lastImageDir
    dlg = Gtk.FileChooserDialog(title=title, parent=parent,
                                action=Gtk.FileChooserAction.OPEN)
    if _lastImageDir and os.path.isdir(_lastImageDir):
        dlg.set_current_folder(_lastImageDir)
    dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                    Gtk.STOCK_OPEN,   Gtk.ResponseType.OK)
    ff = Gtk.FileFilter()
    ff.set_name("Image files")
    for p in ("*.png","*.jpg","*.jpeg","*.svg","*.tif","*.tiff","*.bmp"):
        ff.add_pattern(p)
    dlg.add_filter(ff)
    path = ""
    if dlg.run() == Gtk.ResponseType.OK:
        path = dlg.get_filename() or ""
        if path:
            _lastImageDir = os.path.dirname(path)
    dlg.destroy()
    return path

def wrapText(text, maxChars):
    words = text.split()
    lines, cur = [], ""
    for word in words:
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= maxChars:
            cur += " " + word
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


# ─────────────────────────────────────────────────────────────────────────────
# Controller
# ─────────────────────────────────────────────────────────────────────────────

class CoverWizardApp:

    STEPS_NO_SPINE   = ["pg_step1_spine","pg_step2_coverage","pg_step3_background",
                        "pg_step4_front","pg_step6_back","pg_step7_review"]
    STEPS_WITH_SPINE = ["pg_step1_spine","pg_step2_coverage","pg_step3_background",
                        "pg_step4_front","pg_step5_spine_content","pg_step6_back","pg_step7_review"]
    FIT_ITEMS = [
        ("stretch", "Stretch / Shrink"),
        ("crop_centre", "Crop Centre"),
        ("crop_top", "Crop Top"),
        ("crop_bottom", "Crop Bottom"),
        ("crop_left", "Crop Left"),
        ("crop_right", "Crop Right")
    ]

    def __init__(self, view=None):
        self.view = view
        self.state = WorkingCoverState()
        self._pixbufCache = {}

        # Guard re-entrant spinner updates
        self._updating_spinners = False

        # Guard widget population (suppresses _refresh and auto-toggles during restore)
        self._populating = False

        # Variable values typed this session, by variable name (applied to the project on Finish)
        self._varEdits = {}

        # ── Build window hierarchy programmatically (no .glade file) ────
        self.window = Gtk.Window(title="PTXprint Cover Wizard")
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.set_default_size(1180, 760)
        self.window.connect("destroy", self.onWindowDestroy)
        # Closing the window is a Cancel, but the window must survive for the next time the wizard opens
        self.window.connect("delete-event", self.onWindowDeleted)

        # What has actually been applied to the styles and periphs (set at Finish, or when loaded from
        # the config). The state the user is editing is only saved in the config once it is applied.
        self.applied = None
        self._openSnapshot = None

        bx_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.window.add(bx_root)

        # ── Main content (wizard left, preview right) ─────────────────
        bx_main = Gtk.Box()
        bx_main.set_vexpand(True)
        bx_root.pack_start(bx_main, True, True, 0)

        # Left: scrolled wizard panel
        sw_wizard = Gtk.ScrolledWindow()
        sw_wizard.set_size_request(440, -1)
        sw_wizard.set_margin_start(16)
        sw_wizard.set_margin_end(12)
        sw_wizard.set_margin_top(12)
        sw_wizard.set_margin_bottom(12)
        sw_wizard.set_hexpand(False)
        sw_wizard.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        vp_wizard = Gtk.Viewport()
        vp_wizard.set_shadow_type(Gtk.ShadowType.NONE)
        sw_wizard.add(vp_wizard)

        self.st_steps = Gtk.Stack()
        self.st_steps.set_hexpand(True)
        self.st_steps.set_vexpand(True)
        self.st_steps.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        vp_wizard.add(self.st_steps)

        self._pages = {}
        for num, name, title in (
            (1, "pg_step1_spine",         "Step 1"),
            (2, "pg_step2_coverage",      "Step 2"),
            (3, "pg_step3_background",    "Step 3"),
            (4, "pg_step4_front",         "Step 4"),
            (5, "pg_step5_spine_content", "Step 5"),
            (6, "pg_step6_back",          "Step 6"),
            (7, "pg_step7_review",        "Step 7"),
        ):
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            page.set_margin_bottom(12)
            self.st_steps.add_titled(page, name, title)
            self._pages[num] = page

        bx_main.pack_start(sw_wizard, False, True, 0)

        # Right: preview frame
        fr_preview = Gtk.Frame()
        fr_preview.set_size_request(400, -1)
        fr_preview.set_margin_end(16)
        fr_preview.set_margin_top(12)
        fr_preview.set_margin_bottom(12)
        fr_preview.set_hexpand(True)
        fr_preview.set_label_align(0.0, 0.5)

        self.da_preview = Gtk.DrawingArea()
        self.da_preview.set_hexpand(True)
        self.da_preview.set_vexpand(True)
        self.da_preview.connect("draw", self.onPreviewDraw)
        fr_preview.add(self.da_preview)

        bx_main.pack_start(fr_preview, True, True, 0)

        # ── Navigation footer ─────────────────────────────────────────
        bx_root.pack_start(Gtk.Separator(), False, True, 0)

        bx_nav = Gtk.Box(spacing=8)
        bx_nav.set_margin_start(16)
        bx_nav.set_margin_end(16)
        bx_nav.set_margin_top(8)
        bx_nav.set_margin_bottom(8)

        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.set_valign(Gtk.Align.CENTER)
        btn_cancel.connect("clicked", self.onCancelClicked)
        bx_nav.pack_start(btn_cancel, False, True, 0)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bx_nav.pack_start(spacer, True, True, 0)

        btn_advanced = Gtk.Button(label="Advanced\u2026")
        btn_advanced.set_valign(Gtk.Align.CENTER)
        btn_advanced.set_sensitive(False)
        btn_advanced.connect("clicked", self.onAdvancedClicked)
        bx_nav.pack_start(btn_advanced, False, True, 0)

        self.btn_back = Gtk.Button(label="\u2190 Back")
        self.btn_back.set_valign(Gtk.Align.CENTER)
        self.btn_back.set_sensitive(False)
        self.btn_back.connect("clicked", self.onBackClicked)
        bx_nav.pack_start(self.btn_back, False, True, 0)

        self.btn_next = Gtk.Button(label="Next \u2192")
        self.btn_next.set_valign(Gtk.Align.CENTER)
        self.btn_next.connect("clicked", self.onNextClicked)
        bx_nav.pack_start(self.btn_next, False, True, 0)

        self.btn_finish = Gtk.Button(label="Finish")
        self.btn_finish.set_valign(Gtk.Align.CENTER)
        self.btn_finish.set_sensitive(False)
        self.btn_finish.connect("clicked", self.onFinishClicked)
        bx_nav.pack_start(self.btn_finish, False, True, 0)

        bx_root.pack_start(bx_nav, False, True, 0)

        self._buildPage1()
        self._buildPage2()
        self._buildPage3()
        self._buildPage4()
        self._buildPage5()
        self._buildPage6()
        self._buildPage7()

    def markApplied(self):
        self.applied = dict(vars(self.state))

    def loadConfig(self, config):
        found = self.state.loadConfig(config)
        if found:
            self.markApplied()
        return found

    def saveConfig(self, config):
        ''' Save only what has been applied, so the config never describes a cover that was not made '''
        if self.applied is None:
            return
        tmp = WorkingCoverState()
        vars(tmp).update(self.applied)
        tmp.saveConfig(config)

    def run(self):
        self._openSnapshot = dict(vars(self.state))   # what Cancel goes back to
        # Pre-fill page count from the view's PDF if not already set
        if self.state.pagecount == 0 and self.view is not None:
            pc = self._getViewPageCount()
            if pc > 0:
                self.state.pagecount = pc
        self._populateWidgets()
        self._stepIndex = 0
        self._updateStepList()
        self._goToStep(0)
        self.window.show_all()

    def _getViewPageCount(self):
        if self.view is None:
            return 0
        if getattr(self.view, "get", None) and self.view.get("c_overridePageCount"):
            try:
                return int(self.view.get("s_totalPages") or 0)
            except (ValueError, TypeError):
                pass
        try:
            return int(getattr(self.view.pdf_viewer, "numpages", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            return 0

    def _populateWidgets(self):
        """Sync all GTK widgets to match self.state (called on every run())."""
        s = self.state
        self._populating = True
        try:
            # ── Step 1 ────────────────────────────────────────────────
            self._t_pagecount.set_text(str(s.pagecount))
            self._r_spine_yes.set_active(s.spine_enabled)
            self._r_spine_no.set_active(not s.spine_enabled)
            self._r_binding_hc.set_active(s.binding_type == "hardcover")
            self._r_binding_pb.set_active(s.binding_type == "paperback")
            is_auto = s.spine_width_mode == "auto"
            self._r_sw_auto.set_active(is_auto)
            self._r_sw_manual.set_active(not is_auto)
            self._updating_spinners = True
            self._sp_gsm.set_value(s.paper_gsm)
            self._sp_um.set_value(s.paper_thickness_um)
            self._updating_spinners = False
            self._sp_spine_mm.set_value(s.spine_width_mm)
            self._c_rtl.set_active(s.rtl_binding)
            self._rv_binding_type.set_reveal_child(s.spine_enabled)
            self._rv_sw_auto.set_reveal_child(is_auto)
            self._rv_sw_manual.set_reveal_child(not is_auto)
            self._updateSpineComputed()

            # ── Step 2 ────────────────────────────────────────────────
            _cov_radios = {
                "none":                self._r_cov_none,
                "wrap_all":            self._r_cov_wrap_all,
                "front_only":          self._r_cov_front_only,
                "front_spine":         self._r_cov_front_spine,
                "back_only":           self._r_cov_back_only,
                "back_spine":          self._r_cov_back_spine,
                "front_back_separate": self._r_cov_front_back_separate,
            }
            if s.coverage_pattern in _cov_radios:
                _cov_radios[s.coverage_pattern].set_active(True)
            for key in ("primary", "secondary"):
                path = getattr(s, f"img_{key}_path")
                lbl  = getattr(self, f"_l_img_{key}_status")
                if path:
                    lbl.set_text(os.path.basename(path))
                    lbl.set_tooltip_text(path)
                getattr(self, f"_cb_img_{key}_fit").set_active_id(
                    getattr(s, f"img_{key}_fit"))
                getattr(self, f"_sl_img_{key}_opacity").set_value(
                    getattr(s, f"img_{key}_opacity"))
            self._c_border_enable.set_active(s.border_enabled)
            self._cb_border_style.set_active_id(s.border_style)
            _applyColorToBtn(self._cb_border_color, s.border_color)
            self._rv_border.set_reveal_child(s.border_enabled)

            # ── Step 3 ────────────────────────────────────────────────
            self._r_bg_white.set_active(s.bg_mode == "white")
            self._r_bg_solid.set_active(s.bg_mode == "solid")
            _applyColorToBtn(self._cb_bgcolor, s.bg_color)
            self._sl_bg_opacity.set_value(s.bg_opacity)
            self._rv_bgcolor.set_reveal_child(s.bg_mode == "solid")

            # ── Step 4 ────────────────────────────────────────────────
            self._varEdits = {}
            self._applyTextBoxFonts()
            for key in ("title", "subtitle", "langname"):
                self._fillVarCombo(key)
                getattr(self, f"_t_{key}").set_text(getattr(s, key))
                _applyColorToBtn(getattr(self, f"_cb_{key}_color"),
                                 getattr(s, f"{key}_color"))
                getattr(self, f"_sl_{key}_size").set_value(
                    getattr(s, f"{key}_size_pct"))
                getattr(self, f"_sl_{key}_pos").set_value(
                    getattr(s, f"{key}_position_pct"))
            self._c_title_box.set_active(s.title_in_box)
            self._c_subtitle_enable.set_active(s.subtitle_enabled)
            self._rv_subtitle.set_reveal_child(s.subtitle_enabled)
            self._c_langname_enable.set_active(s.langname_enabled)
            self._rv_langname.set_reveal_child(s.langname_enabled)
            self._c_fgimage_enable.set_active(s.fgimage_enabled)
            if s.fgimage_path:
                self._l_fgimage_status.set_text(os.path.basename(s.fgimage_path))
                self._l_fgimage_status.set_tooltip_text(s.fgimage_path)
            self._sl_fgimage_bg_trans.set_value(s.fgimage_bg_trans)
            self._sl_fgimage_size.set_value(s.fgimage_size_pct)
            self._sl_fgimage_pos.set_value(s.fgimage_position_pct)
            self._rv_fgimage.set_reveal_child(s.fgimage_enabled)

            # ── Step 5 ────────────────────────────────────────────────
            self._c_spine_title.set_active(s.spine_title)
            self._c_spine_subtitle.set_active(s.spine_subtitle)
            self._c_spine_langname.set_active(s.spine_langname)
            _applyColorToBtn(self._cb_spine_text_color, s.spine_text_color)
            self._sl_spine_text_size.set_value(s.spine_text_size_pct)
            self._sl_spine_text_vpos.set_value(s.spine_text_vpos_pct)
            self._cb_spine_orientation.set_active_id(s.spine_orientation)
            self._c_spine_publisher.set_active(s.spine_publisher_enabled)
            self._t_spine_publisher.set_text(s.spine_publisher)
            _applyColorToBtn(self._cb_spine_publisher_color, s.spine_publisher_color)
            self._sl_spine_publisher_size.set_value(s.spine_publisher_size_pct)
            self._sl_spine_publisher_vpos.set_value(s.spine_publisher_vpos_pct)
            self._cb_pub_orientation.set_active_id(s.pub_orientation)
            self._rv_spine_publisher.set_reveal_child(s.spine_publisher_enabled)
            self._c_spine_pub_logo.set_active(s.spine_pub_logo_enabled)
            if s.spine_pub_logo_path:
                self._l_spine_pub_logo_status.set_text(
                    os.path.basename(s.spine_pub_logo_path))
                self._l_spine_pub_logo_status.set_tooltip_text(s.spine_pub_logo_path)
            self._sl_spine_pub_logo_scale.set_value(s.spine_pub_logo_scale)
            self._cb_spine_pub_logo_rot.set_active_id(s.spine_pub_logo_rotation)
            self._sl_spine_pub_logo_vpos.set_value(s.spine_pub_logo_vpos_pct)
            self._rv_spine_pub_logo.set_reveal_child(s.spine_pub_logo_enabled)

            # ── Step 6 ────────────────────────────────────────────────
            self._sp_isbn_gap.set_value(s.isbn_gap_mm)
            self._c_backtext_enable.set_active(s.backtext_enabled)
            self._t_backtext.get_buffer().set_text(s.backtext)
            self._rv_backtext.set_reveal_child(s.backtext_enabled)
            self._c_isbn_enable.set_active(s.isbn_enabled)
            self._t_isbn.set_text(s.isbn)
            self._cb_isbn_hpos.set_active_id(s.isbn_hpos)
            self._rv_isbn.set_reveal_child(s.isbn_enabled)
            self._c_logo_enable.set_active(s.logo_enabled)
            if s.logo_path:
                self._l_logo_status.set_text(os.path.basename(s.logo_path))
                self._l_logo_status.set_tooltip_text(s.logo_path)
            self._sl_logo_scale.set_value(s.logo_scale)
            self._cb_logo_hpos.set_active_id(s.logo_hpos)
            self._sl_logo_vpos.set_value(s.logo_vpos_pct)
            self._rv_logo.set_reveal_child(s.logo_enabled)
        finally:
            self._populating = False

    # ── Internal helpers ──────────────────────────────────────────────

    def _pack(self, page_num, widget, expand=False, fill=True, padding=0):
        self._pages[page_num].pack_start(widget, expand, fill, padding)

    def _refresh(self):
        if self._populating:
            return
        total   = len(self._steps)
        self.btn_back.set_sensitive(self._stepIndex > 0)
        self.btn_next.set_sensitive(self._stepIndex < total - 1)
        onLast  = self._stepIndex == total - 1
        self.btn_finish.set_sensitive(onLast)
        self._updateCoverageWidgets()
        self._updateSpineHorizVisibility()
        self._updateSummary()
        self.da_preview.queue_draw()

    def _updateStepList(self):
        self._steps = list(self.STEPS_WITH_SPINE if self.state.spine_enabled
                           else self.STEPS_NO_SPINE)

    def _goToStep(self, idx):
        self._stepIndex = max(0, min(idx, len(self._steps)-1))
        self.st_steps.set_visible_child_name(self._steps[self._stepIndex])
        self._refresh()

    def _updateCoverageWidgets(self):
        spine = self.state.spine_enabled
        self._r_cov_wrap_all.set_label(
            "Wrap all (one image across front + spine + back)" if spine
            else "Wrap all (one image across front + back)")
        for r in (self._r_cov_front_spine, self._r_cov_back_spine):
            r.set_visible(spine); r.set_sensitive(spine)
        if not spine and self.state.coverage_pattern in ("front_spine","back_spine"):
            self.state.coverage_pattern = "wrap_all"
            self._r_cov_wrap_all.set_active(True)
        noImg = self.state.coverage_pattern == "none"
        self._rv_img_primary.set_reveal_child(not noImg)
        isSep = self.state.coverage_pattern == "front_back_separate"
        self._rv_img_secondary.set_reveal_child(isSep)

    def _updateSpineHorizVisibility(self):
        """Reset horizontal orientation if page count drops below 500."""
        if self.state.pagecount < 500 and self.state.spine_orientation == "horiz":
            self.state.spine_orientation = "v_ttb"
            self._cb_spine_orientation.set_active(0)
            
    def _updateSummary(self):
        s = self.state
        s.computeSpineWidth()
        rows = []  # list of (key, value) tuples, or None for a section gap

        # ── Page 1: Book & spine ──────────────────────────────────────
        if s.spine_enabled:
            spine_mm = f"{s.spine_width_computed_mm:.1f} mm"
            binding  = "hardcover" if s.binding_type == "hardcover" else "paperback"
            book_val = f"{s.pagecount} pages · {binding} with spine ({spine_mm})"
        else:
            book_val = f"{s.pagecount} pages · no spine"
        if s.rtl_binding:
            book_val += " · RTL binding"
        rows.append(("Book", book_val))

        # ── Page 2: Coverage & images ─────────────────────────────────
        rows.append(None)
        cov_labels = {
            "wrap_all":            "full-spread image",
            "front_only":          "front image only",
            "front_spine":         "front + spine image",
            "back_only":           "back image only",
            "back_spine":          "back + spine image",
            "front_back_separate": "separate front & back images",
            "none":                "no cover image",
        }
        cov = cov_labels.get(s.coverage_pattern, s.coverage_pattern)
        img_parts = [cov]
        if s.coverage_pattern != "none":
            if s.img_primary_path:
                img_parts.append(os.path.basename(s.img_primary_path))
            if s.img_primary_opacity < 100:
                img_parts.append(f"{s.img_primary_opacity}% opacity")
            if s.coverage_pattern == "front_back_separate" and s.img_secondary_path:
                img_parts.append(f"back: {os.path.basename(s.img_secondary_path)}")
        if s.border_enabled:
            img_parts.append(f"border: {s.border_style}")
        rows.append(("Images", " · ".join(img_parts)))

        # ── Page 3: Background ────────────────────────────────────────
        if s.bg_mode == "solid":
            op_str = f" {s.bg_opacity}% opacity" if s.bg_opacity < 100 else ""
            rows.append(("Background", f"solid colour {s.bg_color}{op_str}"))
        elif s.bg_mode == "gradient":
            rows.append(("Background", "gradient"))

        # ── Page 4: Front cover text ──────────────────────────────────
        rows.append(None)
        if s.title:
            title_str = f'"{s.title}"'
            attrs = []
            if s.title_size_pct != 100:
                attrs.append(f"{s.title_size_pct}%")
            if s.title_in_box:
                attrs.append("boxed")
            if attrs:
                title_str += f" ({', '.join(attrs)})"
            rows.append(("Title", f"{title_str}  [pos {s.title_position_pct}%, variable {s.varName('title')}]"))
        else:
            rows.append(("Title", "(not set)"))

        if s.subtitle_enabled and s.subtitle:
            sub_attrs = []
            if s.subtitle_size_pct != 80:
                sub_attrs.append(f"{s.subtitle_size_pct}%")
            sub_str = f'"{s.subtitle}"'
            if sub_attrs:
                sub_str += f" ({', '.join(sub_attrs)})"
            rows.append(("Subtitle", f"{sub_str}  [pos {s.subtitle_position_pct}%, variable {s.varName('subtitle')}]"))

        if s.langname_enabled and s.langname:
            rows.append(("Language", f'"{s.langname}"  [pos {s.langname_position_pct}%, variable {s.varName("langname")}]'))

        if s.fgimage_enabled:
            fg_str = os.path.basename(s.fgimage_path) if s.fgimage_path else "(no file)"
            rows.append(("Fg image", f"{fg_str}  [pos {s.fgimage_position_pct}%]"))

        # ── Page 5: Spine text (only if spine exists) ─────────────────
        if s.spine_enabled:
            rows.append(None)
            spine_parts = []
            if s.spine_title:    spine_parts.append("title")
            if s.spine_subtitle and s.subtitle_enabled: spine_parts.append("subtitle")
            if s.spine_langname: spine_parts.append("language")
            orient_labels = {"v_ttb": "↓", "v_btt": "↑", "horiz": "→"}
            orient = orient_labels.get(s.spine_orientation, s.spine_orientation)
            if spine_parts:
                spine_str = ", ".join(spine_parts)
                size_str = f" {s.spine_text_size_pct}%" if s.spine_text_size_pct != 100 else ""
                rows.append(("Spine text",
                             f"{spine_str}{size_str} {orient}  [pos {s.spine_text_vpos_pct}%]"))
            else:
                rows.append(("Spine text", "(none selected)"))

            if s.spine_publisher_enabled:
                pub_parts = []
                if s.spine_publisher.strip():
                    pub_parts.append(f'"{s.spine_publisher.strip()}"')
                if s.spine_pub_logo_enabled:
                    logo_name = os.path.basename(s.spine_pub_logo_path) \
                                if s.spine_pub_logo_path else "(no file)"
                    rot = "" if s.spine_pub_logo_rotation == "none" \
                          else f" {s.spine_pub_logo_rotation}"
                    pub_parts.append(f"logo: {logo_name}{rot}")
                if pub_parts:
                    rows.append(("Publisher", " · ".join(pub_parts)))

        # ── Page 6: Back cover ────────────────────────────────────────
        rows.append(None)
        back_parts = []
        if s.backtext_enabled:
            snippet = s.backtext.strip()[:35]
            if len(s.backtext.strip()) > 35:
                snippet += "…"
            back_parts.append(f'text: "{snippet}"' if snippet else "text (empty)")
        if s.isbn_enabled:
            isbn_str = s.isbn if s.isbn else "(no number)"
            back_parts.append(f"ISBN: {isbn_str}")
        if s.logo_enabled:
            logo_name = os.path.basename(s.logo_path) if s.logo_path else "(no file)"
            logo_attrs = []
            if s.logo_scale != 100:
                logo_attrs.append(f"{s.logo_scale}%")
            if s.logo_hpos != "centre":
                logo_attrs.append(s.logo_hpos)
            logo_str = logo_name
            if logo_attrs:
                logo_str += f" ({', '.join(logo_attrs)})"
            back_parts.append(f"logo: {logo_str}")
        rows.append(("Back cover", " · ".join(back_parts) if back_parts else "(nothing added)"))

        # ── Rebuild the grid ──────────────────────────────────────────
        for child in self._summary_grid.get_children():
            self._summary_grid.remove(child)
        for grid_row, item in enumerate(rows):
            if item is None:
                spacer = Gtk.Label(label="")
                spacer.set_size_request(-1, 4)
                spacer.show()
                self._summary_grid.attach(spacer, 0, grid_row, 2, 1)
            else:
                key, value = item
                lbl_key = makeLabel(key, bold=True, xalign=1.0, wrap=False)
                lbl_key.set_valign(Gtk.Align.START)
                self._summary_grid.attach(lbl_key, 0, grid_row, 1, 1)
                lbl_val = Gtk.Label()
                lbl_val.set_markup(self._summaryMarkup(key, value))
                lbl_val.set_xalign(0.0)
                lbl_val.set_yalign(0.0)
                lbl_val.set_line_wrap(True)
                lbl_val.set_selectable(True)
                lbl_val.set_valign(Gtk.Align.START)
                lbl_val.show()
                self._summary_grid.attach(lbl_val, 1, grid_row, 1, 1)

    def _summaryMarkup(self, key, value):
        """Markup for a summary value, with the user's own text in the font it will print in (the UI font may
        not shape the script) and the rest in the UI font."""
        s = self.state
        own = {"Title": (s.title, "mt1"), "Subtitle": (s.subtitle, "mt2"), "Language": (s.langname, "mt3"),
               "Spine text": (None, "mt1"), "Publisher": (s.spine_publisher, None), "Back cover": (s.backtext, "m")}
        esc = GLib.markup_escape_text(value)
        if self.view is None or key not in own:
            return esc
        text, mkr = own[key]
        family = GLib.markup_escape_text(coverFontFamily(self.view, mkr))
        if text is None:        # the whole value is the user's text
            return f'<span font_family="{family}">{esc}</span>'
        for t in (text.strip(), text.strip()[:35]):     # the back text is shown cut short
            et = GLib.markup_escape_text(t)
            if t and et in esc:
                return esc.replace(et, f'<span font_family="{family}">{et}</span>', 1)
        return esc

    # ── Pixbuf cache ──────────────────────────────────────────────────

    def _loadPixbuf(self, path):
        if not path or not os.path.isfile(path): return None
        if path in self._pixbufCache: return self._pixbufCache[path]
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
            self._pixbufCache[path] = pb
            return pb
        except Exception:
            return None

    # ─────────────────────────────────────────────────────────────────
    # Page 1 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage1(self):
        p = 1
        self._pack(p, makeLabel("Step 1 — Book and Spine Setup", bold=True))
        self._pack(p, makeLabel(
            "Set the page count and whether this book has a spine. "
            "If it has a spine, configure the binding type and let the wizard "
            "calculate the spine width from paper weight, or enter it manually.",
            dim=True))

        # Page count
        row = makeHBox()
        row.pack_start(makeLabel("Approximate page count:"), False, False, 0)
        self._t_pagecount = makeEntry("0", width=6)
        self._t_pagecount.set_text("0")
        self._t_pagecount.set_input_purpose(Gtk.InputPurpose.NUMBER)
        self._t_pagecount.connect("changed", self.onPagecountChanged)
        row.pack_start(self._t_pagecount, False, False, 0)
        self._pack(p, row)
        self._pack(p, makeLabel("Typically spine text is only used at ~80+ pages.", dim=True))

        # Spine yes/no
        self._r_spine_no = makeRadio("No (thin booklet / under ~80 pages)")
        self._r_spine_no.set_active(True)
        self._r_spine_no.connect("toggled", self.onSpineToggled)
        self._pack(p, self._r_spine_no)
        self._r_spine_yes = makeRadio("Yes (printed book with spine)", group=self._r_spine_no)
        self._r_spine_yes.connect("toggled", self.onSpineToggled)
        self._pack(p, self._r_spine_yes)

        # ── Content revealed when spine enabled ───────────────────────
        spine_inner = makeVBox(8)
        spine_inner.set_margin_start(12)

        # Binding type
        sep_bt = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep_bt.show()
        spine_inner.pack_start(sep_bt, False, False, 0)
        spine_inner.pack_start(makeLabel("Binding type:", bold=True), False, False, 0)
        self._r_binding_pb = makeRadio("Paperback (same size as paper)")
        self._r_binding_pb.set_active(True)
        self._r_binding_pb.connect("toggled", self.onBindingTypeToggled)
        spine_inner.pack_start(self._r_binding_pb, False, False, 0)
        self._r_binding_hc = makeRadio(
            "Hardcover (cover extends beyond paper and wraps)", group=self._r_binding_pb)
        self._r_binding_hc.connect("toggled", self.onBindingTypeToggled)
        spine_inner.pack_start(self._r_binding_hc, False, False, 0)

        # Spine width
        sep_sw = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep_sw.show()
        spine_inner.pack_start(sep_sw, False, False, 0)
        spine_inner.pack_start(makeLabel("Spine width:", bold=True), False, False, 0)

        sw_mode_row = makeHBox(16)
        self._r_sw_auto   = makeRadio("Automatic")
        self._r_sw_auto.set_active(True)
        self._r_sw_auto.connect("toggled", self.onSpineWidthModeToggled)
        self._r_sw_manual = makeRadio("Manual", group=self._r_sw_auto)
        self._r_sw_manual.connect("toggled", self.onSpineWidthModeToggled)
        sw_mode_row.pack_start(self._r_sw_auto,   False, False, 0)
        sw_mode_row.pack_start(self._r_sw_manual, False, False, 0)
        spine_inner.pack_start(sw_mode_row, False, False, 0)

        # Auto sub-panel: both spinners always visible; each updates the other
        auto_box = makeVBox(4)
        auto_box.set_margin_start(12)

        row_gsm = makeHBox()
        row_gsm.pack_start(makeLabel("Paper weight (gsm):"), False, False, 0)
        self._sp_gsm = makeSpinner(80, 40, 400, 1.0, 0)
        self._sp_gsm.connect("value-changed", self.onGsmChanged)
        row_gsm.pack_start(self._sp_gsm, False, False, 8)
        auto_box.pack_start(row_gsm, False, False, 0)

        row_um = makeHBox()
        row_um.pack_start(makeLabel("Paper thickness (µm):"), False, False, 0)
        self._sp_um = makeSpinner(106, 50, 600, 1.0, 0)
        self._sp_um.connect("value-changed", self.onThicknessChanged)
        row_um.pack_start(self._sp_um, False, False, 8)
        auto_box.pack_start(row_um, False, False, 0)

        self._l_spine_computed = makeLabel("Computed spine: 0.0 mm")
        self._l_spine_computed.get_style_context().add_class("dim-label")
        auto_box.pack_start(self._l_spine_computed, False, False, 0)
        self._rv_sw_auto = makeRevealer(auto_box)
        self._rv_sw_auto.set_reveal_child(True)
        spine_inner.pack_start(self._rv_sw_auto, False, False, 0)

        # Manual sub-panel
        manual_box = makeHBox()
        manual_box.set_margin_start(12)
        manual_box.pack_start(makeLabel("Spine width (mm):"), False, False, 0)
        self._sp_spine_mm = makeSpinner(0, 0, 100, 0.5, 2)
        self._sp_spine_mm.set_digits(1)
        self._sp_spine_mm.connect("value-changed", self.onSpineMmChanged)
        manual_box.pack_start(self._sp_spine_mm, False, False, 8)
        self._rv_sw_manual = makeRevealer(manual_box)
        spine_inner.pack_start(self._rv_sw_manual, False, False, 0)

        self._rv_binding_type = makeRevealer(spine_inner)
        self._pack(p, self._rv_binding_type)

        # Separator before RTL
        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep2.set_margin_top(4); sep2.set_margin_bottom(4); sep2.show()
        self._pack(p, sep2)

        # RTL
        self._c_rtl = makeCheck("This book uses right-to-left (RTL) binding")
        self._c_rtl.set_tooltip_text(
            "RTL scripts (Arabic, Hebrew, Urdu, etc.) typically have "
            "the binding on the right side of the cover.")
        self._c_rtl.connect("toggled", self.onRTLBindingToggled)
        self._pack(p, self._c_rtl)

    # ─────────────────────────────────────────────────────────────────
    # Page 2 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage2(self):
        p = 2
        self._pack(p, makeLabel("Step 2 — Where should the main picture/decoration appear?", bold=True))
        self._pack(p, makeLabel("Choose where your artwork will be placed.", dim=True))

        # "No image" is first and is the group anchor
        self._r_cov_none = makeRadio("No image (colour/text only)")
        self._r_cov_none.connect("toggled", self.onCoverageToggled)
        self._pack(p, self._r_cov_none)

        for attr, label in [
            ("_r_cov_wrap_all",            "Wrap all (one image across front + back)"),
            ("_r_cov_front_only",          "Front only"),
            ("_r_cov_front_spine",         "Front + spine"),
            ("_r_cov_back_only",           "Back only"),
            ("_r_cov_back_spine",          "Back + spine"),
            ("_r_cov_front_back_separate", "Front and back (separate images)"),
        ]:
            r = makeRadio(label, group=self._r_cov_none)
            r.connect("toggled", self.onCoverageToggled)
            setattr(self, attr, r)
            self._pack(p, r)

        # Default selection
        self._r_cov_none.set_active(True)
        self.state.coverage_pattern = "none"

        pri_box = self._makeImgPickerBox("Primary image", "primary")
        self._rv_img_primary = makeRevealer(pri_box)
        self._rv_img_primary.set_reveal_child(True)
        self._pack(p, self._rv_img_primary)

        sec_box = self._makeImgPickerBox("Back cover image (separate)", "secondary")
        self._rv_img_secondary = makeRevealer(sec_box)
        self._pack(p, self._rv_img_secondary)

        # ── Decorative border ─────────────────────────────────────────
        sep_border = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep_border.set_margin_top(6); sep_border.set_margin_bottom(2)
        sep_border.show()
        self._pack(p, sep_border)

        self._c_border_enable = makeCheck("Add a decorative border to the front cover")
        self._c_border_enable.connect("toggled", self.onBorderEnableToggled)
        self._pack(p, self._c_border_enable)

        # Border controls (revealed when checkbox ticked)
        border_inner = makeVBox(6)
        border_inner.set_margin_start(24)
        border_inner.set_margin_top(4)

        row_style = makeHBox()
        row_style.pack_start(makeLabel("Border style:"), False, False, 0)
        self._cb_border_style = makeCombo([
            ("Han1",       "Han 1"),
            ("Han2",       "Han 2"),
            ("Han3",       "Han 3"),
            ("Han4",       "Han 4"),
            ("Han5",       "Han 5"),
            ("Vectorian1", "Vectorian 1"),
            ("Vectorian2", "Vectorian 2"),
            ("Vectorian3", "Vectorian 3"),
            ("Vectorian4", "Vectorian 4"),
            ("v85",        "v85"),
            ("v85r",       "v85r"),
            ("v85out",     "v85out"),
            ("v86c",       "v86c"),
            ("v86out",     "v86out"),
            ("v88r",       "v88r"),
            ("v88c",       "v88c"),
            ("v88out",     "v88out"),
        ])
        self._cb_border_style.connect("changed", self.onBorderStyleChanged)
        row_style.pack_start(self._cb_border_style, True, True, 0)
        border_inner.pack_start(row_style, False, False, 0)

        row_color = makeHBox()
        row_color.pack_start(makeLabel("Border colour:"), False, False, 0)
        self._cb_border_color = makeColorButton(self.state.border_color)
        self._cb_border_color.connect("color-set", self.onBorderColorSet)
        row_color.pack_start(self._cb_border_color, False, False, 0)
        border_inner.pack_start(row_color, False, False, 0)

        self._rv_border = makeRevealer(border_inner)
        self._pack(p, self._rv_border)

    def _makeImgPickerBox(self, frame_label, key):
        inner = makeVBox(5)
        inner.set_margin_top(6); inner.set_margin_bottom(6)
        inner.set_margin_start(8); inner.set_margin_end(8)

        row_file = makeHBox(6)
        btn = makeButton("Choose image…")
        btn.connect("clicked", lambda w: self._chooseImage(key))
        row_file.pack_start(btn, False, False, 0)
        lbl = Gtk.Label(label="(no file chosen)")
        lbl.set_ellipsize(3); lbl.set_max_width_chars(24)
        lbl.set_valign(Gtk.Align.CENTER); lbl.show()
        lbl.get_style_context().add_class("dim-label")
        row_file.pack_start(lbl, True, True, 0)
        setattr(self, f"_l_img_{key}_status", lbl)
        inner.pack_start(row_file, False, False, 0)

        row_fit = makeHBox()
        row_fit.pack_start(makeLabel("Fit:"), False, False, 0)
        cb = makeCombo(self.FIT_ITEMS)
        cb.connect("changed", lambda w: self._onImgFitChanged(key, w))
        row_fit.pack_start(cb, True, True, 0)
        setattr(self, f"_cb_img_{key}_fit", cb)
        inner.pack_start(row_fit, False, False, 0)

        row_op = makeHBox()
        row_op.pack_start(makeLabel("Opacity:"), False, False, 0)
        sl = makeHScale(100, 0, 100)
        sl.connect("value-changed", lambda w: self._onImgOpacityChanged(key, w))
        row_op.pack_start(sl, True, True, 0)
        setattr(self, f"_sl_img_{key}_opacity", sl)
        inner.pack_start(row_op, False, False, 0)

        return makeFrame(frame_label, inner)

    # ─────────────────────────────────────────────────────────────────
    # Page 3 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage3(self):
        p = 3
        self._pack(p, makeLabel("Step 3 — Background colour or shading", bold=True))
        self._pack(p, makeLabel("This colour fills the whole spread behind everything else.", dim=True))

        self._r_bg_white = makeRadio("White (no background colour)")
        self._r_bg_white.set_active(True)
        self._r_bg_white.connect("toggled", self.onBgToggled)
        self._pack(p, self._r_bg_white)

        self._r_bg_solid = makeRadio("Solid colour", group=self._r_bg_white)
        self._r_bg_solid.connect("toggled", self.onBgToggled)
        self._pack(p, self._r_bg_solid)

        color_row = makeHBox(10)
        color_row.set_margin_start(24); color_row.set_margin_top(2)
        color_row.pack_start(makeLabel("Colour:"), False, False, 0)
        self._cb_bgcolor = makeColorButton(self.state.bg_color)
        self._cb_bgcolor.connect("color-set", self.onBgcolorSet)
        color_row.pack_start(self._cb_bgcolor, False, False, 0)
        color_row.pack_start(makeLabel("Opacity:"), False, False, 0)
        self._sl_bg_opacity = makeHScale(100, 0, 100)
        self._sl_bg_opacity.set_hexpand(False)
        self._sl_bg_opacity.set_size_request(130, -1)
        self._sl_bg_opacity.connect("value-changed", self.onBgOpacityChanged)
        color_row.pack_start(self._sl_bg_opacity, False, False, 0)
        self._rv_bgcolor = makeRevealer(color_row)
        self._pack(p, self._rv_bgcolor)

        self._r_bg_gradient = makeRadio("Gradient shading (coming soon)", group=self._r_bg_white)
        self._r_bg_gradient.set_sensitive(False)
        self._r_bg_gradient.connect("toggled", self.onBgToggled)
        self._pack(p, self._r_bg_gradient)

    # ─────────────────────────────────────────────────────────────────
    # Page 4 builder  (REDESIGNED: vertical sliders for position)
    # ─────────────────────────────────────────────────────────────────

    def _makeTextElementBlock(self, key, frame_label, placeholder, default_color,
                              default_size, default_pos_pct, size_hi=200):
        """
        Build a frame containing:
          LEFT SIDE (vbox):  text entry | colour+size row
          RIGHT SIDE:        vertical position slider (0=top, 100=bottom)

        The outer container is a horizontal box so the slider sits to the
        right of all the other controls and spans their full height.
        """
        outer = makeHBox(0)
        outer.set_margin_top(4); outer.set_margin_bottom(4)
        outer.set_margin_start(8); outer.set_margin_end(4)

        # ── Left side: entry + controls ───────────────────────────────
        left = makeVBox(4)
        left.set_hexpand(True)

        # [variable ▾] [text]: the text box edits the value of the chosen variable
        text_row = makeHBox(6)
        var_combo = Gtk.ComboBoxText.new_with_entry()
        var_combo.get_child().set_width_chars(14)
        var_combo.set_tooltip_text(
            "The variable this text is kept in (as on the Peripherals tab). Pick one you have already set up, "
            f"or type a new name. Choose '{COVER_ONLY_VARS[key]}' to keep the cover's text separate from the "
            "title page.")
        var_combo.connect("changed", lambda w: self._onTextVarChanged(key, w))
        var_combo.get_child().connect("activate", lambda w: self._onTextVarEntryDone(key))
        var_combo.get_child().connect("focus-out-event", lambda w, e: self._onTextVarEntryDone(key))
        var_combo.show()
        text_row.pack_start(var_combo, False, False, 0)
        setattr(self, f"_cmb_{key}_var", var_combo)

        entry = makeEntry(placeholder)
        entry.set_hexpand(True)
        entry.connect("changed", lambda w: self._onTextEntryChanged(key, w))
        text_row.pack_start(entry, True, True, 0)
        setattr(self, f"_t_{key}", entry)
        left.pack_start(text_row, False, False, 0)

        uses = makeLabel("", dim=True)
        left.pack_start(uses, False, False, 0)
        setattr(self, f"_l_{key}_uses", uses)

        style_row = makeHBox(6)
        style_row.pack_start(makeLabel("Colour:"), False, False, 0)
        col_btn = makeColorButton(default_color)
        col_btn.connect("color-set", lambda w: self._onTextColorChanged(key, w))
        style_row.pack_start(col_btn, False, False, 0)
        setattr(self, f"_cb_{key}_color", col_btn)

        style_row.pack_start(makeLabel("Size:"), False, False, 0)
        size_sl = makeHScale(default_size, 50, size_hi)
        size_sl.set_size_request(110, -1)
        size_sl.set_hexpand(False)
        size_sl.connect("value-changed", lambda w: self._onTextSizeChanged(key, w))
        style_row.pack_start(size_sl, False, False, 0)
        style_row.pack_start(makeLabel("%"), False, False, 0)
        setattr(self, f"_sl_{key}_size", size_sl)

        if key == "title":
            self._c_title_box = makeCheck("In a box")
            self._c_title_box.connect("toggled", self.onTitleBoxToggled)
            style_row.pack_start(self._c_title_box, False, False, 4)

        left.pack_start(style_row, False, False, 0)
        outer.pack_start(left, True, True, 0)

        # ── Right side: vertical position slider ──────────────────────
        right = makeVBox(2)
        right.set_margin_start(8)

        pos_sl = makeVScale(default_pos_pct, 0, 100)
        pos_sl.set_tooltip_text("Vertical position (0% = top, 100% = bottom)")
        pos_sl.connect("value-changed", lambda w: self._onPosPctChanged(key, w))
        right.pack_start(pos_sl, True, True, 0)
        setattr(self, f"_sl_{key}_pos", pos_sl)

        outer.pack_start(right, False, False, 0)

        return makeFrame(frame_label, outer)

    def _buildPage4(self):
        p = 4
        self._pack(p, makeLabel("Step 4 — Front cover text and illustration", bold=True))
        self._pack(p, makeLabel(
            "Set the book's title and optionally a subtitle and language name. "
            "Leave the title blank if it is already part of your cover image. "
            "Drag the Pos % slider on the right of each element to set its "
            "vertical position (0 = top, 100 = bottom).", dim=True))

        # Title (optional: may already be in the cover artwork)
        title_frame = self._makeTextElementBlock(
            "title", "Title (optional)", "Enter the book title…",
            self.state.title_color, self.state.title_size_pct,
            self.state.title_position_pct, size_hi=400)
        self._pack(p, title_frame)

        # Subtitle
        self._c_subtitle_enable = makeCheck("Include a subtitle")
        self._c_subtitle_enable.connect("toggled", self.onSubtitleEnableToggled)
        self._pack(p, self._c_subtitle_enable)
        sub_frame = self._makeTextElementBlock(
            "subtitle", None, "Subtitle…",
            self.state.subtitle_color, self.state.subtitle_size_pct,
            self.state.subtitle_position_pct)
        sub_frame.set_margin_start(16)
        self._rv_subtitle = makeRevealer(sub_frame)
        self._pack(p, self._rv_subtitle)

        # Language name
        self._c_langname_enable = makeCheck("Include language / translation name")
        self._c_langname_enable.connect("toggled", self.onLangnameEnableToggled)
        self._pack(p, self._c_langname_enable)
        lang_frame = self._makeTextElementBlock(
            "langname", None, "Language / translation name…",
            self.state.langname_color, self.state.langname_size_pct,
            self.state.langname_position_pct)
        lang_frame.set_margin_start(16)
        self._rv_langname = makeRevealer(lang_frame)
        self._pack(p, self._rv_langname)

        # Foreground illustration
        self._c_fgimage_enable = makeCheck("Include a foreground picture / illustration")
        self._c_fgimage_enable.connect("toggled", self.onFgimageEnableToggled)
        self._pack(p, self._c_fgimage_enable)

        # Outer horizontal box: left controls | right position slider
        fg_outer = makeHBox(0)
        fg_outer.set_margin_top(4); fg_outer.set_margin_bottom(4)
        fg_outer.set_margin_start(8); fg_outer.set_margin_end(4)

        # Left side: file chooser + transparency slider
        fg_left = makeVBox(4)
        fg_left.set_hexpand(True)

        row_fgfile = makeHBox(6)
        self._btn_fgimage = makeButton("Choose image…")
        self._btn_fgimage.connect("clicked", lambda w: self._chooseFgImage())
        row_fgfile.pack_start(self._btn_fgimage, False, False, 0)
        self._l_fgimage_status = Gtk.Label(label="(no file chosen)")
        self._l_fgimage_status.set_ellipsize(3)
        self._l_fgimage_status.set_max_width_chars(20)
        self._l_fgimage_status.set_valign(Gtk.Align.CENTER)
        self._l_fgimage_status.get_style_context().add_class("dim-label")
        self._l_fgimage_status.show()
        row_fgfile.pack_start(self._l_fgimage_status, True, True, 0)
        fg_left.pack_start(row_fgfile, False, False, 0)

        row_fg_trans = makeHBox(4)
        row_fg_trans.pack_start(makeLabel("Transp:"), False, False, 0)
        self._sl_fgimage_bg_trans = makeHScale(self.state.fgimage_bg_trans, 0, 100)
        self._sl_fgimage_bg_trans.set_hexpand(True)
        self._sl_fgimage_bg_trans.set_tooltip_text("0% = fully transparent, 100% = opaque")
        self._sl_fgimage_bg_trans.connect("value-changed", self.onFgimageBgTransChanged)
        row_fg_trans.pack_start(self._sl_fgimage_bg_trans, True, True, 0)
        row_fg_trans.pack_start(makeLabel("%  Size:"), False, False, 0)
        self._sl_fgimage_size = makeHScale(self.state.fgimage_size_pct, 10, 150)
        self._sl_fgimage_size.set_hexpand(True)
        self._sl_fgimage_size.set_tooltip_text("Image size as % of available width")
        self._sl_fgimage_size.connect("value-changed", self.onFgimageSizeChanged)
        row_fg_trans.pack_start(self._sl_fgimage_size, True, True, 0)
        row_fg_trans.pack_start(makeLabel("%"), False, False, 0)
        fg_left.pack_start(row_fg_trans, False, False, 0)

        fg_outer.pack_start(fg_left, True, True, 0)

        # Right side: vertical position slider
        fg_right = makeVBox(2)
        fg_right.set_margin_start(8)
        self._sl_fgimage_pos = makeVScale(self.state.fgimage_position_pct, 0, 100)
        self._sl_fgimage_pos.set_tooltip_text("Vertical position (0% = top, 100% = bottom)")
        self._sl_fgimage_pos.connect("value-changed", self.onFgimagePosPctChanged)
        fg_right.pack_start(self._sl_fgimage_pos, True, True, 0)
        fg_outer.pack_start(fg_right, False, False, 0)

        fg_frame = makeFrame(None, fg_outer, margin_start=16)
        self._rv_fgimage = makeRevealer(fg_frame)
        self._pack(p, self._rv_fgimage)

    # ─────────────────────────────────────────────────────────────────
    # Page 5 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage5(self):
        p = 5
        self._pack(p, makeLabel("Step 5 — Spine text and Publisher Details", bold=True))
        self._pack(p, makeLabel("Choose what needs to appear on the spine.", dim=True))

        self._c_spine_title = makeCheck("Show title on spine")
        self._c_spine_title.set_active(True)
        self._c_spine_title.connect("toggled", self.onSpineContentToggled)
        self._pack(p, self._c_spine_title)
        self._c_spine_subtitle = makeCheck("Show subtitle on spine")
        self._c_spine_subtitle.set_sensitive(False)
        self._c_spine_subtitle.connect("toggled", self.onSpineContentToggled)
        self._pack(p, self._c_spine_subtitle)
        self._c_spine_langname = makeCheck("Show language name on spine")
        self._c_spine_langname.connect("toggled", self.onSpineContentToggled)
        self._pack(p, self._c_spine_langname)

        # ── Spine text style ──────────────────────────────────────────
        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep2.set_margin_top(6); sep2.set_margin_bottom(6); sep2.show()
        self._pack(p, sep2)
        self._pack(p, makeLabel("Spine text style:", bold=True))
        st_outer = makeHBox(0)
        st_outer.set_margin_end(4)
        st_left = makeVBox(6)
        st_left.set_hexpand(True)

        row_st = makeHBox(6)
        row_st.pack_start(makeLabel("Colour:"), False, False, 0)
        self._cb_spine_text_color = makeColorButton(self.state.spine_text_color)
        self._cb_spine_text_color.connect("color-set", self.onSpineTextColorChanged)
        row_st.pack_start(self._cb_spine_text_color, False, False, 0)
        row_st.pack_start(makeLabel("Size:"), False, False, 0)
        self._sl_spine_text_size = makeHScale(100, 50, 200)
        self._sl_spine_text_size.set_size_request(100, -1)
        self._sl_spine_text_size.set_hexpand(False)
        self._sl_spine_text_size.connect("value-changed", self.onSpineTextSizeChanged)
        row_st.pack_start(self._sl_spine_text_size, False, False, 0)
        row_st.pack_start(makeLabel("%"), False, False, 0)
        st_left.pack_start(row_st, False, False, 0)

        row_st_orient = makeHBox(6)
        row_st_orient.pack_start(makeLabel("Orientation:"), False, False, 0)
        self._cb_spine_orientation = makeCombo([
            ("v_ttb", "Vertical (top to bottom)"),
            ("v_btt", "Vertical (bottom to top)"),
            ("horiz", "Horizontal (500+ pages only)"),
        ])
        self._cb_spine_orientation.connect("changed", self.onSpineOrientationComboChanged)
        row_st_orient.pack_start(self._cb_spine_orientation, True, True, 0)
        st_left.pack_start(row_st_orient, False, False, 0)

        st_outer.pack_start(st_left, True, True, 0)
        st_right = makeVBox(2)
        st_right.set_margin_start(8)
        self._sl_spine_text_vpos = makeVScale(self.state.spine_text_vpos_pct, 0, 100)
        self._sl_spine_text_vpos.set_size_request(60, 80)
        self._sl_spine_text_vpos.set_tooltip_text(
            "Vertical position of spine text (0% = top, 100% = bottom)")
        self._sl_spine_text_vpos.connect("value-changed", self.onSpineTextVposChanged)
        st_right.pack_start(self._sl_spine_text_vpos, False, False, 0)
        st_outer.pack_start(st_right, False, False, 0)
        self._pack(p, st_outer)
        
        # ── Publisher name on spine ───────────────────────────────────
        sep3 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep3.set_margin_top(6); sep3.set_margin_bottom(6); sep3.show()
        self._pack(p, sep3)

        # TODO: implement publisher-on-spine rendering, then re-enable this control
        self._c_spine_publisher = makeCheck("Include publisher name on spine")
        self._c_spine_publisher.connect("toggled", self.onSpinePublisherToggled)
        self._c_spine_publisher.set_sensitive(False)
        self._c_spine_publisher.set_tooltip_text("Coming soon — publisher name on spine is not yet implemented.")
        self._pack(p, self._c_spine_publisher)

        pub_revealed = makeVBox(6)
        pub_revealed.set_margin_start(24)
        pub_revealed.set_margin_top(4)
        pub_revealed.set_margin_end(4)

        pub_outer = makeHBox(0)

        pub_left = makeVBox(6)
        pub_left.set_hexpand(True)

        row_pub_name = makeHBox(8)
        row_pub_name.pack_start(makeLabel("Name:"), False, False, 0)
        self._t_spine_publisher = makeEntry("Publisher name…")
        self._t_spine_publisher.connect("changed", self.onSpinePublisherNameChanged)
        row_pub_name.pack_start(self._t_spine_publisher, True, True, 0)
        pub_left.pack_start(row_pub_name, False, False, 0)

        row_pub_style = makeHBox(6)
        row_pub_style.pack_start(makeLabel("Colour:"), False, False, 0)
        self._cb_spine_publisher_color = makeColorButton(self.state.spine_publisher_color)
        self._cb_spine_publisher_color.connect("color-set", self.onSpinePublisherColorChanged)
        row_pub_style.pack_start(self._cb_spine_publisher_color, False, False, 0)
        row_pub_style.pack_start(makeLabel("Size:"), False, False, 0)
        self._sl_spine_publisher_size = makeHScale(75, 50, 200)
        self._sl_spine_publisher_size.set_size_request(100, -1)
        self._sl_spine_publisher_size.set_hexpand(False)
        self._sl_spine_publisher_size.connect("value-changed", self.onSpinePublisherSizeChanged)
        row_pub_style.pack_start(self._sl_spine_publisher_size, False, False, 0)
        row_pub_style.pack_start(makeLabel("%"), False, False, 0)
        pub_left.pack_start(row_pub_style, False, False, 0)

        row_pub_orient = makeHBox(6)
        row_pub_orient.pack_start(makeLabel("Orientation:"), False, False, 0)
        self._cb_pub_orientation = makeCombo([
            ("v_ttb", "Vertical (top to bottom)"),
            ("v_btt", "Vertical (bottom to top)"),
            ("horiz", "Horizontal"),
        ])
        self._cb_pub_orientation.connect("changed", self.onPubOrientationChanged)
        row_pub_orient.pack_start(self._cb_pub_orientation, True, True, 0)
        pub_left.pack_start(row_pub_orient, False, False, 0)

        pub_outer.pack_start(pub_left, True, True, 0)

        pub_right = makeVBox(2)
        pub_right.set_margin_start(8)
        self._sl_spine_publisher_vpos = makeVScale(90, 0, 100)
        self._sl_spine_publisher_vpos.set_size_request(60, 80)
        self._sl_spine_publisher_vpos.set_tooltip_text(
            "Vertical position on spine (0% = top, 100% = bottom)")
        self._sl_spine_publisher_vpos.connect("value-changed", self.onSpinePublisherVposChanged)
        pub_right.pack_start(self._sl_spine_publisher_vpos, False, False, 0)
        pub_outer.pack_start(pub_right, False, False, 0)

        pub_revealed.pack_start(pub_outer, False, False, 0)
        self._rv_spine_publisher = makeRevealer(pub_revealed)
        self._pack(p, self._rv_spine_publisher)

        # ── Publisher logo on spine ───────────────────────────────────
        sep4 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep4.set_margin_top(6); sep4.set_margin_bottom(6); sep4.show()
        self._pack(p, sep4)

        self._c_spine_pub_logo = makeCheck("Include publisher logo on spine")
        self._c_spine_pub_logo.connect("toggled", self.onSpinePubLogoToggled)
        self._pack(p, self._c_spine_pub_logo)

        logo_revealed = makeVBox(6)
        logo_revealed.set_margin_start(24)
        logo_revealed.set_margin_top(4)
        logo_revealed.set_margin_end(4)

        logo_outer = makeHBox(0)

        logo_left = makeVBox(6)
        logo_left.set_hexpand(True)

        row_logo_file = makeHBox(6)
        self._btn_spine_pub_logo = makeButton("Choose logo…")
        self._btn_spine_pub_logo.connect("clicked", lambda w: self._chooseSpinePubLogo())
        row_logo_file.pack_start(self._btn_spine_pub_logo, False, False, 0)
        self._l_spine_pub_logo_status = Gtk.Label(label="(no file chosen)")
        self._l_spine_pub_logo_status.set_ellipsize(3)
        self._l_spine_pub_logo_status.set_max_width_chars(18)
        self._l_spine_pub_logo_status.set_valign(Gtk.Align.CENTER)
        self._l_spine_pub_logo_status.get_style_context().add_class("dim-label")
        self._l_spine_pub_logo_status.show()
        row_logo_file.pack_start(self._l_spine_pub_logo_status, True, True, 0)
        logo_left.pack_start(row_logo_file, False, False, 0)

        row_logo_scale = makeHBox(6)
        row_logo_scale.pack_start(makeLabel("Scale:"), False, False, 0)
        self._sl_spine_pub_logo_scale = makeHScale(100, 10, 200)
        self._sl_spine_pub_logo_scale.connect("value-changed", self.onSpinePubLogoScaleChanged)
        row_logo_scale.pack_start(self._sl_spine_pub_logo_scale, True, True, 0)
        row_logo_scale.pack_start(makeLabel("%"), False, False, 0)
        logo_left.pack_start(row_logo_scale, False, False, 0)

        row_logo_rot = makeHBox(6)
        row_logo_rot.pack_start(makeLabel("Rotation:"), False, False, 0)
        self._cb_spine_pub_logo_rot = makeCombo([
            ("none", "None"),
            ("cw",   "Clockwise 90°"),
            ("ccw",  "Anti-clockwise 90°"),
        ])
        self._cb_spine_pub_logo_rot.connect("changed", self.onSpinePubLogoRotChanged)
        row_logo_rot.pack_start(self._cb_spine_pub_logo_rot, True, True, 0)
        logo_left.pack_start(row_logo_rot, False, False, 0)

        logo_outer.pack_start(logo_left, True, True, 0)

        logo_right = makeVBox(2)
        logo_right.set_margin_start(8)
        self._sl_spine_pub_logo_vpos = makeVScale(50, 0, 100)
        self._sl_spine_pub_logo_vpos.set_size_request(60, 80)
        self._sl_spine_pub_logo_vpos.set_tooltip_text(
            "Vertical position of logo on spine (0% = top, 100% = bottom)")
        self._sl_spine_pub_logo_vpos.connect("value-changed", self.onSpinePubLogoVposChanged)
        logo_right.pack_start(self._sl_spine_pub_logo_vpos, False, False, 0)
        logo_outer.pack_start(logo_right, False, False, 0)

        logo_revealed.pack_start(logo_outer, False, False, 0)
        self._rv_spine_pub_logo = makeRevealer(logo_revealed)
        self._pack(p, self._rv_spine_pub_logo)
    # ─────────────────────────────────────────────────────────────────
    # Page 6 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage6(self):
        p = 6
        self._pack(p, makeLabel("Step 6 — Back cover content", bold=True))


        # Back text
        self._c_backtext_enable = makeCheck("Include back cover text (blurb)")
        self._c_backtext_enable.connect("toggled", self.onBacktextEnableToggled)
        self._pack(p, self._c_backtext_enable)
        self._t_backtext = Gtk.TextView()
        self._t_backtext.set_wrap_mode(Gtk.WrapMode.WORD)
        self._t_backtext.show()
        sw_bt = Gtk.ScrolledWindow()
        sw_bt.set_min_content_height(60)
        sw_bt.set_max_content_height(300)
        sw_bt.set_propagate_natural_height(True)
        sw_bt.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw_bt.set_margin_start(24)
        sw_bt.set_shadow_type(Gtk.ShadowType.IN)
        sw_bt.set_hexpand(False)
        sw_bt.add(self._t_backtext)
        sw_bt.show()
        self._t_backtext.get_buffer().connect("changed", self.onBacktextBufferChanged)
        self._rv_backtext = makeRevealer(sw_bt)
        self._pack(p, self._rv_backtext)

        # ISBN
        self._c_isbn_enable = makeCheck("Include ISBN / barcode area")
        self._c_isbn_enable.connect("toggled", self.onIsbnEnableToggled)
        self._pack(p, self._c_isbn_enable)
        isbn_inner = makeVBox(4)
        isbn_inner.set_margin_start(24)

        self._t_isbn = makeEntry("ISBN number…")
        self._t_isbn.connect("changed", self.onIsbnChanged)
        isbn_inner.pack_start(self._t_isbn, False, False, 0)

        row_isbn_hpos = makeHBox(8)
        row_isbn_hpos.pack_start(makeLabel("Position:"), False, False, 0)
        self._cb_isbn_hpos = makeCombo([
            ("inner",  "Inner (near spine)"),
            ("centre", "Centre"),
            ("outer",  "Outer (near edge)"),
        ])
        self._cb_isbn_hpos.set_active_id("inner")
        self._cb_isbn_hpos.connect("changed", self.onIsbnHposChanged)
        row_isbn_hpos.pack_start(self._cb_isbn_hpos, True, True, 0)
        isbn_inner.pack_start(row_isbn_hpos, False, False, 0)

        row_isbn_gap = makeHBox(8)
        row_isbn_gap.pack_start(makeLabel("Gap from spine or edge:", wrap=False), False, False, 0)
        self._sp_isbn_gap = makeSpinner(self.state.isbn_gap_mm, 0, 50, step=1.0, digits=1)
        self._sp_isbn_gap.set_tooltip_text(
            "How far the ISBN box stays from the spine (Inner) or the outer edge (Outer),\n"
            "so it is not lost in the fold or trimmed off. Printers usually ask for\n"
            "at least 6 mm; hardcover books, which wrap round the board, need about 15 mm.\n"
            "Not used when the box is centred.")
        self._sp_isbn_gap.connect("value-changed", self.onIsbnGapChanged)
        row_isbn_gap.pack_start(self._sp_isbn_gap, False, False, 0)
        row_isbn_gap.pack_start(makeLabel("mm", wrap=False), False, False, 0)
        isbn_inner.pack_start(row_isbn_gap, False, False, 0)

        self._rv_isbn = makeRevealer(isbn_inner)
        self._pack(p, self._rv_isbn)

        # Logo
        self._c_logo_enable = makeCheck("Include a logo or emblem")
        self._c_logo_enable.connect("toggled", self.onLogoEnableToggled)
        self._pack(p, self._c_logo_enable)

        # Outer horizontal box: left controls | right vertical position slider
        logo_outer = makeHBox(0)
        logo_outer.set_margin_start(24)
        logo_outer.set_margin_top(4); logo_outer.set_margin_bottom(4)
        logo_outer.set_margin_end(4)

        # Left side
        logo_left = makeVBox(6)
        logo_left.set_hexpand(True)

        row_logo = makeHBox(8)
        self._btn_logo = makeButton("Choose logo file…")
        self._btn_logo.connect("clicked", lambda w: self._chooseLogo())
        row_logo.pack_start(self._btn_logo, False, False, 0)
        self._l_logo_status = Gtk.Label(label="(no file chosen)")
        self._l_logo_status.set_ellipsize(3)
        self._l_logo_status.set_max_width_chars(22)
        self._l_logo_status.set_valign(Gtk.Align.CENTER)
        self._l_logo_status.get_style_context().add_class("dim-label")
        self._l_logo_status.show()
        row_logo.pack_start(self._l_logo_status, True, True, 0)
        logo_left.pack_start(row_logo, False, False, 0)

        row_scale = makeHBox(8)
        row_scale.pack_start(makeLabel("Scale:"), False, False, 0)
        self._sl_logo_scale = makeHScale(100, 10, 200)
        self._sl_logo_scale.connect("value-changed", self.onLogoScaleChanged)
        row_scale.pack_start(self._sl_logo_scale, True, True, 0)
        row_scale.pack_start(makeLabel("%"), False, False, 0)
        logo_left.pack_start(row_scale, False, False, 0)

        row_logo_hpos = makeHBox(8)
        row_logo_hpos.pack_start(makeLabel("Horizontal:"), False, False, 0)
        self._cb_logo_hpos = makeCombo([
            ("inner",  "Inner (near spine)"),
            ("centre", "Centre"),
            ("outer",  "Outer (near edge)"),
        ])
        self._cb_logo_hpos.set_active_id("centre")
        self._cb_logo_hpos.connect("changed", self.onLogoHorizPosChanged)
        row_logo_hpos.pack_start(self._cb_logo_hpos, True, True, 0)
        logo_left.pack_start(row_logo_hpos, False, False, 0)

        logo_outer.pack_start(logo_left, True, True, 0)

        # Right side: vertical position slider
        logo_right = makeVBox(2)
        logo_right.set_margin_start(8)
        self._sl_logo_vpos = makeVScale(50, 0, 100)
        self._sl_logo_vpos.set_tooltip_text("Vertical position (0% = top, 100% = bottom)")
        self._sl_logo_vpos.connect("value-changed", self.onLogoVertPosChanged)
        logo_right.pack_start(self._sl_logo_vpos, True, True, 0)
        logo_outer.pack_start(logo_right, False, False, 0)

        self._rv_logo = makeRevealer(logo_outer)
        self._pack(p, self._rv_logo)

    # ─────────────────────────────────────────────────────────────────
    # Page 7 builder
    # ─────────────────────────────────────────────────────────────────

    def _buildPage7(self):
        p = 7
        self._pack(p, makeLabel("Step 7 — Review your cover", bold=True))
        self._pack(p, makeLabel(
            "Check the preview on the right, then click Finish to save your settings.",
            dim=True))
        self._summary_grid = Gtk.Grid()
        self._summary_grid.set_column_spacing(12)
        self._summary_grid.set_row_spacing(3)
        self._summary_grid.set_margin_top(8)
        self._summary_grid.show()
        vp = Gtk.Viewport()
        vp.set_shadow_type(Gtk.ShadowType.NONE)
        vp.add(self._summary_grid)
        vp.show()
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_hexpand(True)
        sw.add(vp)
        sw.show()
        self._pack(p, sw, expand=True)

    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 1
    # ─────────────────────────────────────────────────────────────────

    def onPagecountChanged(self, widget):
        try:
            self.state.pagecount = int(widget.get_text().strip())
        except ValueError:
            self.state.pagecount = 0
        if not self._populating:
            if self.state.pagecount >= 80:
                self._r_spine_yes.set_active(True)
            else:
                self._r_spine_no.set_active(True)
        self._updateSpineComputed()
        self._refresh()

    def onSpineToggled(self, widget):
        if not widget.get_active(): return
        if self._populating: return
        self.state.spine_enabled = self._r_spine_yes.get_active()
        self._rv_binding_type.set_reveal_child(self.state.spine_enabled)
        cur = self._steps[self._stepIndex]
        self._updateStepList()
        self._stepIndex = self._steps.index(cur) if cur in self._steps else 0
        self._refresh()

    def onBindingTypeToggled(self, widget):
        if not widget.get_active(): return
        self.state.binding_type = "paperback" if self._r_binding_pb.get_active() else "hardcover"
        self._refresh()

    def onSpineWidthModeToggled(self, widget):
        if not widget.get_active(): return
        self.state.spine_width_mode = "auto" if self._r_sw_auto.get_active() else "manual"
        self._rv_sw_auto.set_reveal_child(self.state.spine_width_mode == "auto")
        self._rv_sw_manual.set_reveal_child(self.state.spine_width_mode == "manual")
        self._updateSpineComputed()
        self._refresh()

    def onGsmChanged(self, widget):
        """GSM spinner changed: derive µm from gsm and update the other spinner."""
        if self._updating_spinners: return
        self.state.paper_gsm = widget.get_value()
        derived_um = gsmToUm(self.state.paper_gsm)
        self.state.paper_thickness_um = derived_um
        self._updating_spinners = True
        self._sp_um.set_value(round(derived_um))
        self._updating_spinners = False
        self._updateSpineComputed()
        self._refresh()

    def onThicknessChanged(self, widget):
        """µm spinner changed: derive gsm from µm and update the other spinner."""
        if self._updating_spinners: return
        self.state.paper_thickness_um = widget.get_value()
        derived_gsm = umToGsm(self.state.paper_thickness_um)
        self.state.paper_gsm = derived_gsm
        self._updating_spinners = True
        self._sp_gsm.set_value(round(derived_gsm))
        self._updating_spinners = False
        self._updateSpineComputed()
        self._refresh()

    def onSpineMmChanged(self, widget):
        self.state.spine_width_mm = widget.get_value()
        self._updateSpineComputed()
        self._refresh()

    def _updateSpineComputed(self):
        self.state.computeSpineWidth()
        self._l_spine_computed.set_text(
            f"Computed spine: {self.state.spine_width_computed_mm:.1f} mm")

    def onRTLBindingToggled(self, widget):
        self.state.rtl_binding = widget.get_active()
        self._refresh()

    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 2
    # ─────────────────────────────────────────────────────────────────

    def onCoverageToggled(self, widget):
        if not widget.get_active(): return
        patterns = [
            (self._r_cov_none,                "none"),
            (self._r_cov_wrap_all,            "wrap_all"),
            (self._r_cov_front_only,          "front_only"),
            (self._r_cov_front_spine,         "front_spine"),
            (self._r_cov_back_only,           "back_only"),
            (self._r_cov_back_spine,          "back_spine"),
            (self._r_cov_front_back_separate, "front_back_separate"),
        ]
        for radio, pattern in patterns:
            if widget is radio:
                self.state.coverage_pattern = pattern
                break
        self._refresh()

    def _chooseImage(self, key):
        path = openImageChooser(self.window)
        if path:
            setattr(self.state, f"img_{key}_path", path)
            self._pixbufCache.pop(path, None)
            getattr(self, f"_l_img_{key}_status").set_text(os.path.basename(path))
            getattr(self, f"_l_img_{key}_status").set_tooltip_text(path)
        self._refresh()

    def _onImgFitChanged(self, key, widget):
        fit = widget.get_active_id() or "stretch"
        setattr(self.state, f"img_{key}_fit", fit)
        self._refresh()

    def _onImgOpacityChanged(self, key, widget):
        setattr(self.state, f"img_{key}_opacity", int(widget.get_value()))
        self._refresh()

    def onBorderEnableToggled(self, widget):
        self.state.border_enabled = widget.get_active()
        self._rv_border.set_reveal_child(self.state.border_enabled)
        self._refresh()

    def onBorderStyleChanged(self, widget):
        self.state.border_style = widget.get_active_id() or "Han1"
        self._refresh()

    def onBorderColorSet(self, widget):
        self.state.border_color = gdkColorToHex(widget.get_rgba())
        self._refresh()

    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 3
    # ─────────────────────────────────────────────────────────────────

    def onBgToggled(self, widget):
        if not widget.get_active(): return
        if self._r_bg_white.get_active():   self.state.bg_mode = "white"
        elif self._r_bg_solid.get_active(): self.state.bg_mode = "solid"
        else:                               self.state.bg_mode = "gradient"
        self._rv_bgcolor.set_reveal_child(self.state.bg_mode == "solid")
        self._refresh()

    def onBgcolorSet(self, widget):
        self.state.bg_color = gdkColorToHex(widget.get_rgba())
        self._refresh()

    def onBgOpacityChanged(self, widget):
        self.state.bg_opacity = int(widget.get_value())
        self._refresh()

    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 4
    # ─────────────────────────────────────────────────────────────────

    def _onTextEntryChanged(self, key, widget):
        text = widget.get_text()
        setattr(self.state, key, text)
        self._varEdits[self.state.varName(key)] = text
        self._refresh()

    def _applyTextBoxFonts(self):
        """Show what is typed in the cover's own fonts. The default UI font may not cover (or shape) the
        script, which leaves e.g. Telugu vowel signs unattached on dotted circles while the preview is fine."""
        if self.view is None:
            return
        boxes = [(getattr(self, f"_t_{key}"), mkr) for key, mkr in TEXT_MARKERS.items()]
        boxes += [(self._t_spine_publisher, None), (self._t_backtext, "m")]
        for widget, mkr in boxes:
            family = coverFontFamily(self.view, mkr).replace('"', '')
            provider = getattr(widget, "_fontProvider", None)
            if provider is None:
                provider = Gtk.CssProvider()
                widget.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                widget._fontProvider = provider
            css = f'* {{ font-family: "{family}", sans-serif; }}' if family != "Sans" else "* {}"
            try:
                provider.load_from_data(css.encode("utf-8"))
            except Exception:
                pass

    def _varValue(self, name):
        """A variable's value as edited in this session, else as the project has it, else None."""
        if name in self._varEdits:
            return self._varEdits[name]
        if self.view is not None and name in self.view.allvars():
            return self.view.getvar(name, "")
        return None

    def _fillVarCombo(self, key):
        """List the project's variables, plus this heading's usual and cover-only ones, and select the current one."""
        combo = getattr(self, f"_cmb_{key}_var")
        names = set(self.view.allvars()) if self.view is not None else set()
        names |= set(self._varEdits) | {DEFAULT_TEXT_VARS[key], COVER_ONLY_VARS[key]}
        combo.remove_all()
        for n in sorted(names, key=str.lower):
            combo.append_text(n)
        combo.get_child().set_text(self.state.varName(key))
        self._updateVarUses(key)

    def _onTextVarChanged(self, key, combo):
        name = combo.get_child().get_text().strip()
        if not VARNAME_RE.match(name):
            getattr(self, f"_l_{key}_uses").set_text("A variable name can only use letters, digits, - and _")
            return
        setattr(self.state, f"{key}_var", name)
        # Picking from the list brings that variable's text; while a name is being typed the text stays put
        # (so passing through 'subtitle' on the way to 'subtitle2' doesn't swap it), and is picked up on Enter
        # or on leaving the box.
        if not self._populating and combo.get_active() >= 0:
            self._loadVarText(key)
        self._updateVarUses(key)
        self._refresh()

    def _loadVarText(self, key):
        """Show the chosen variable's text, if it has one; a new variable takes the text as it stands."""
        name = self.state.varName(key)
        val = self._varValue(name)
        entry = getattr(self, f"_t_{key}")
        if val is not None and val != entry.get_text():
            entry.set_text(val)

    def _onTextVarEntryDone(self, key):
        if not self._populating:
            self._loadVarText(key)
        return False

    def _updateVarUses(self, key):
        name = self.state.varName(key)
        uses = []
        if self.view is not None:
            try:
                frt_path = self.view.configFRT()
            except Exception:       # no project loaded
                frt_path = None
            if frt_path and os.path.exists(frt_path):
                try:
                    with open(frt_path, encoding="utf-8", errors="replace") as fh:
                        uses = zvarUsage(fh.read(), name)
                except OSError:
                    pass
        if uses:
            msg = (f"Kept in the variable '{name}', which is also used on: {', '.join(uses)}. "
                   f"Changing the text here changes it there too (choose '{COVER_ONLY_VARS[key]}' to keep them apart).")
        else:
            msg = f"Kept in the variable '{name}'."
        getattr(self, f"_l_{key}_uses").set_text(msg)

    def _onPosPctChanged(self, key, widget):
        """Vertical position slider changed (0=top, 100=bottom)."""
        setattr(self.state, f"{key}_position_pct", int(widget.get_value()))
        self._refresh()

    def _onTextColorChanged(self, key, widget):
        setattr(self.state, f"{key}_color", gdkColorToHex(widget.get_rgba()))
        self._refresh()

    def _onTextSizeChanged(self, key, widget):
        setattr(self.state, f"{key}_size_pct", int(widget.get_value()))
        self._refresh()

    def onTitleBoxToggled(self, widget):
        self.state.title_in_box = widget.get_active()
        self._refresh()

    def onSubtitleEnableToggled(self, widget):
        self.state.subtitle_enabled = widget.get_active()
        self._rv_subtitle.set_reveal_child(self.state.subtitle_enabled)
        if not self.state.subtitle_enabled:
            self.state.spine_subtitle = False
            self._c_spine_subtitle.set_active(False)
        self._refresh()

    def onLangnameEnableToggled(self, widget):
        self.state.langname_enabled = widget.get_active()
        self._rv_langname.set_reveal_child(self.state.langname_enabled)
        self._refresh()

    def _chooseFgImage(self):
        path = openImageChooser(self.window, "Choose foreground illustration")
        if path:
            self.state.fgimage_path = path
            self._pixbufCache.pop(path, None)
            self._l_fgimage_status.set_text(os.path.basename(path))
            self._l_fgimage_status.set_tooltip_text(path)
        self._refresh()

    def onFgimageEnableToggled(self, widget):
        self.state.fgimage_enabled = widget.get_active()
        self._rv_fgimage.set_reveal_child(self.state.fgimage_enabled)
        self._refresh()

    def onFgimagePosPctChanged(self, widget):
        self.state.fgimage_position_pct = int(widget.get_value())
        self._refresh()

    def onFgimageBgTransChanged(self, widget):
        self.state.fgimage_bg_trans = int(widget.get_value())
        self._refresh()

    def onFgimageSizeChanged(self, widget):
        self.state.fgimage_size_pct = int(widget.get_value())
        self._refresh()

    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 5
    # ─────────────────────────────────────────────────────────────────

    def onSpineContentToggled(self, widget):
        self.state.spine_title    = self._c_spine_title.get_active()
        self.state.spine_subtitle = self._c_spine_subtitle.get_active()
        self.state.spine_langname = self._c_spine_langname.get_active()
        self._refresh()

    def onSpinePublisherToggled(self, widget):
        self.state.spine_publisher_enabled = widget.get_active()
        self._rv_spine_publisher.set_reveal_child(self.state.spine_publisher_enabled)
        self._refresh()
        
    def onSpinePublisherNameChanged(self, widget):
        self.state.spine_publisher = widget.get_text()
        self._refresh()

    def onSpinePubLogoToggled(self, widget):
        self.state.spine_pub_logo_enabled = widget.get_active()
        self._rv_spine_pub_logo.set_reveal_child(self.state.spine_pub_logo_enabled)
        self._refresh()

    def _chooseSpinePubLogo(self):
        path = openImageChooser(self.window, "Choose publisher logo")
        if path:
            self.state.spine_pub_logo_path = path
            self._pixbufCache.pop(path, None)
            self._l_spine_pub_logo_status.set_text(os.path.basename(path))
            self._l_spine_pub_logo_status.set_tooltip_text(path)
        self._refresh()

    def onSpinePubLogoScaleChanged(self, widget):
        self.state.spine_pub_logo_scale = int(widget.get_value())
        self._refresh()

    def onSpinePubLogoRotChanged(self, widget):
        self.state.spine_pub_logo_rotation = widget.get_active_id() or "none"
        self._refresh()

    def onSpinePublisherVposChanged(self, widget):
        self.state.spine_publisher_vpos_pct = int(widget.get_value())
        self._refresh()

    def onSpineTextColorChanged(self, widget):
        self.state.spine_text_color = gdkColorToHex(widget.get_rgba())
        self._refresh()

    def onSpineTextSizeChanged(self, widget):
        self.state.spine_text_size_pct = int(widget.get_value())
        self._refresh()

    def onSpineTextVposChanged(self, widget):
        self.state.spine_text_vpos_pct = int(widget.get_value())
        self._refresh()

    def onSpinePublisherColorChanged(self, widget):
        self.state.spine_publisher_color = gdkColorToHex(widget.get_rgba())
        self._refresh()

    def onSpinePublisherSizeChanged(self, widget):
        self.state.spine_publisher_size_pct = int(widget.get_value())
        self._refresh()

    def onSpineOrientationComboChanged(self, widget):
        self.state.spine_orientation = widget.get_active_id() or "v_ttb"
        self._refresh()

    def onPubOrientationChanged(self, widget):
        self.state.pub_orientation = widget.get_active_id() or "v_ttb"
        self._refresh()

    def onSpinePubLogoVposChanged(self, widget):
        self.state.spine_pub_logo_vpos_pct = int(widget.get_value())
        self._refresh()
        
    # ─────────────────────────────────────────────────────────────────
    # Signal handlers — Step 6
    # ─────────────────────────────────────────────────────────────────

    def onBacktextEnableToggled(self, widget):
        self.state.backtext_enabled = widget.get_active()
        self._rv_backtext.set_reveal_child(self.state.backtext_enabled)
        self._refresh()

    def onBacktextBufferChanged(self, buf):
        self.state.backtext = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        self._refresh()

    def onIsbnEnableToggled(self, widget):
        self.state.isbn_enabled = widget.get_active()
        self._rv_isbn.set_reveal_child(self.state.isbn_enabled)
        self._refresh()

    def onIsbnChanged(self, widget):
        self.state.isbn = widget.get_text()
        self._refresh()

    def onIsbnHposChanged(self, widget):
        self.state.isbn_hpos = widget.get_active_id() or "inner"
        self._refresh()

    def onIsbnGapChanged(self, widget):
        self.state.isbn_gap_mm = widget.get_value()
        self._refresh()
        
    def onLogoEnableToggled(self, widget):
        self.state.logo_enabled = widget.get_active()
        self._rv_logo.set_reveal_child(self.state.logo_enabled)
        self._refresh()

    def _chooseLogo(self):
        path = openImageChooser(self.window, "Choose logo file")
        if path:
            self.state.logo_path = path
            self._pixbufCache.pop(path, None)
            self._l_logo_status.set_text(os.path.basename(path))
            self._l_logo_status.set_tooltip_text(path)
        self._refresh()

    def onLogoScaleChanged(self, widget):
        self.state.logo_scale = int(widget.get_value())
        self._refresh()

    def onLogoHorizPosChanged(self, widget):
        self.state.logo_hpos = widget.get_active_id() or "centre"
        self._refresh()

    def onLogoVertPosChanged(self, widget):
        self.state.logo_vpos_pct = int(widget.get_value())
        self._refresh()

    # ─────────────────────────────────────────────────────────────────
    # Navigation
    # ─────────────────────────────────────────────────────────────────

    def onBackClicked(self, widget):    self._goToStep(self._stepIndex - 1)
    def onNextClicked(self, widget):    self._goToStep(self._stepIndex + 1)
    def onCancelClicked(self, widget):
        self.discardChanges()
        self.window.hide()

    def onWindowDeleted(self, widget, event):
        self.discardChanges()
        self.window.hide()
        return True     # stop GTK destroying the window

    def discardChanges(self):
        if self._openSnapshot is not None:
            vars(self.state).update(self._openSnapshot)
            self._openSnapshot = None
            self._pixbufCache.clear()

    def onAdvancedClicked(self, widget):
        dlg = Gtk.MessageDialog(transient_for=self.window,
                                message_type=Gtk.MessageType.INFO,
                                buttons=Gtk.ButtonsType.OK,
                                text="Advanced options will be connected to PTXprint's "
                                     "full cover settings when integrated.")
        dlg.run(); dlg.destroy()

    def onFinishClicked(self, widget):
        if self.view is not None:
            self.state.updateView(self.view)
            self.state.fingerprint = self.view.coverFingerprint()
        self.markApplied()
        self._openSnapshot = None
        self.onWindowDestroy(self.window)

    def onWindowDestroy(self, widget):
        self.window.hide()

    # ─────────────────────────────────────────────────────────────────
    # Cairo preview
    # ─────────────────────────────────────────────────────────────────

    def onPreviewDraw(self, widget, cr):
        alloc = widget.get_allocation()
        W, H  = alloc.width, alloc.height
        s     = self.state
        s.computeSpineWidth()

        MARGIN = 18
        availW = W - 2*MARGIN
        availH = H - 2*MARGIN

        # Determine actual page size so we can lock the preview aspect ratio.
        try:
            pwidth_mm, pheight_mm = self.view.calcPageSize() if self.view is not None else (148.0, 210.0)
        except Exception:
            pwidth_mm, pheight_mm = 148.0, 210.0

        spine_mm   = s.spine_width_computed_mm if (s.spine_enabled and s.spine_width_computed_mm > 0) else 0.0
        cover_w_mm = 2 * pwidth_mm + spine_mm

        # Letterbox/pillarbox: fit cover into available space at correct ratio.
        target_ratio = cover_w_mm / pheight_mm if pheight_mm > 0 else 1.4
        if availH > 0 and availW / availH > target_ratio:
            drawH = availH
            drawW = int(availH * target_ratio)
        else:
            drawW = availW
            drawH = int(availW / target_ratio) if target_ratio > 0 else availH

        leftX = MARGIN + (availW - drawW) // 2
        topY  = MARGIN + (availH - drawH) // 2

        # Spine pixel width scaled to preview
        if s.spine_enabled and spine_mm > 0:
            spineFrac = spine_mm / cover_w_mm
            spinePx   = max(10, int(drawW * spineFrac))
        elif s.spine_enabled:
            spinePx = max(10, int(drawW * 0.06))
        else:
            spinePx = 0

        sideW  = (drawW - spinePx) // 2
        frontW = drawW - sideW - spinePx
        rtl    = s.rtl_binding

        if not rtl:
            backX = leftX;         backW = sideW
            spineX = leftX + sideW
            frontX = spineX + spinePx
        else:
            frontX = leftX
            spineX = leftX + frontW
            backX  = spineX + spinePx; backW = sideW

        panelH = drawH

        pg     = self._steps[self._stepIndex]
        hlFront = pg == "pg_step4_front"
        hlSpine = pg == "pg_step5_spine_content"
        hlBack  = pg == "pg_step6_back"
        hlAll   = pg in ("pg_step2_coverage","pg_step3_background","pg_step7_review")

        self._drawBg(cr, s, leftX, topY, drawW, panelH)
        self._drawCoverage(cr, s, backX, backW, spineX, spinePx, frontX, frontW, topY, panelH)

        # Dividers
        cr.set_source_rgb(0.45,0.45,0.45); cr.set_line_width(1)
        if s.spine_enabled:
            for x in (spineX, spineX+spinePx):
                cr.move_to(x,topY); cr.line_to(x,topY+panelH); cr.stroke()
        else:
            divX = frontX if not rtl else spineX
            cr.move_to(divX,topY); cr.line_to(divX,topY+panelH); cr.stroke()

        cr.set_source_rgb(0.3,0.3,0.3); cr.set_line_width(1)
        cr.rectangle(leftX,topY,drawW,panelH); cr.stroke()

        HL = 3
        def hl(x,y,w,h):
            cr.set_source_rgb(0,0,0); cr.set_line_width(HL)
            cr.rectangle(x+HL/2,y+HL/2,w-HL,h-HL); cr.stroke()
        if hlAll:    hl(leftX,topY,drawW,panelH)
        elif hlFront: hl(frontX,topY,frontW,panelH)
        elif hlSpine and s.spine_enabled: hl(spineX,topY,spinePx,panelH)
        elif hlBack:  hl(backX,topY,backW,panelH)

        cr.set_source_rgba(0,0,0,0.20); cr.select_font_face("Sans",0,0); cr.set_font_size(10)
        def clbl(x,y,w,h,t):
            e = cr.text_extents(t)
            cr.move_to(x+(w-e.width)/2, y+h-8); cr.show_text(t)
        clbl(backX,topY,backW,panelH,"BACK")
        clbl(frontX,topY,frontW,panelH,"FRONT")
        if s.spine_enabled and spinePx > 18:
            cr.set_font_size(8)
            e = cr.text_extents("SPINE")
            cr.save()
            cr.translate(spineX+spinePx/2, topY+panelH/2)
            cr.rotate(-math.pi/2)
            cr.move_to(-e.width/2, e.height/2); cr.show_text("SPINE")
            cr.restore()

        self._drawFrontContent(cr, s, frontX, topY, frontW, panelH)
        if s.spine_enabled:
            self._drawSpineText(cr, s, spineX, topY, spinePx, panelH)
            self._drawSpinePublisher(cr, s, spineX, topY, spinePx, panelH)
        pxPerMm = panelH / pheight_mm if pheight_mm > 0 else 2.0    # preview scale, for real distances
        self._drawBackContent(cr, s, backX, topY, backW, panelH, rtl, pxPerMm)

    # ── Sub-renderers ─────────────────────────────────────────────────

    def _drawBg(self, cr, s, x, y, w, h):
        if s.bg_mode == "white":
            cr.set_source_rgb(1,1,1); cr.rectangle(x,y,w,h); cr.fill()
        elif s.bg_mode == "solid":
            r,g,b = hexToRgb(s.bg_color)
            cr.set_source_rgb(1,1,1); cr.rectangle(x,y,w,h); cr.fill()
            cr.set_source_rgba(r,g,b,s.bg_opacity/100); cr.rectangle(x,y,w,h); cr.fill()
        else:
            pat = cairo.LinearGradient(x,y,x+w,y)
            pat.add_color_stop_rgb(0.0,0.85,0.90,0.98)
            pat.add_color_stop_rgb(0.5,0.60,0.72,0.92)
            pat.add_color_stop_rgb(1.0,0.40,0.55,0.80)
            cr.set_source(pat); cr.rectangle(x,y,w,h); cr.fill()

    def _paintPixbuf(self, cr, pb, x, y, w, h, opacity, fit):
        imgW, imgH = pb.get_width(), pb.get_height()
        cr.save()
        cr.rectangle(x,y,w,h); cr.clip()
        if fit == "stretch":
            cr.translate(x,y); cr.scale(w/imgW, h/imgH); sx, sy = 0, 0
        elif fit.startswith("crop"):
            # Handle directional cropping
            if fit == "crop_top":
                sc = max(w/imgW, h/imgH)
                sx = x + (w - imgW*sc)/2
                sy = y  # Align to top
            elif fit == "crop_bottom":
                sc = max(w/imgW, h/imgH)
                sx = x + (w - imgW*sc)/2
                sy = y + h - imgH*sc  # Align to bottom
            elif fit == "crop_left":
                sc = max(w/imgW, h/imgH)
                sx = x  # Align to left
                sy = y + (h - imgH*sc)/2
            elif fit == "crop_right":
                sc = max(w/imgW, h/imgH)
                sx = x + w - imgW*sc  # Align to right
                sy = y + (h - imgH*sc)/2
            else:  # fallback to centre crop
                sc = max(w/imgW, h/imgH)
                sx = x + (w - imgW*sc)/2
                sy = y + (h - imgH*sc)/2
            cr.translate(sx, sy)
            cr.scale(sc, sc)
            sx, sy = 0, 0
        else:
            sx = x+(w-imgW)/2; sy = y+(h-imgH)/2
            cr.translate(sx,sy); sx,sy = 0,0
        Gdk.cairo_set_source_pixbuf(cr, pb, sx, sy)
        cr.paint_with_alpha(opacity)
        cr.restore()

    def _drawCoverage(self, cr, s, backX, backW, spineX, spinePx, frontX, frontW, topY, panelH):
        IMG_R,IMG_G,IMG_B,IMG_A = 0.45,0.72,0.52,0.45

        def placeholder(x, w):
            cr.set_source_rgba(IMG_R,IMG_G,IMG_B,IMG_A)
            cr.rectangle(x,topY,w,panelH); cr.fill()
            cr.set_source_rgba(0.1,0.38,0.18,0.85)
            cr.select_font_face("Sans",0,1); cr.set_font_size(11)
            e = cr.text_extents("IMAGE")
            cr.move_to(x+(w-e.width)/2, topY+panelH/2); cr.show_text("IMAGE")

        def region(x, w, path, opacity, fit):
            pb = self._loadPixbuf(path) if path else None
            if pb:
                self._paintPixbuf(cr, pb, x, topY, w, panelH, opacity/100, fit)
            else:
                placeholder(x, w)

        p    = s.coverage_pattern
        priP = s.img_primary_path;   priO = s.img_primary_opacity;   priF = s.img_primary_fit
        secP = s.img_secondary_path; secO = s.img_secondary_opacity; secF = s.img_secondary_fit
        leftX = min(backX, frontX)
        totalW = backW + spinePx + frontW

        if p == "wrap_all":
            region(leftX, totalW, priP, priO, priF)
        elif p == "front_only":
            region(frontX, frontW, priP, priO, priF)
        elif p == "front_spine" and s.spine_enabled:
            lx = min(spineX, frontX)
            region(lx, spinePx+frontW, priP, priO, priF)
        elif p == "back_only":
            region(backX, backW, priP, priO, priF)
        elif p == "back_spine" and s.spine_enabled:
            lx = min(backX, spineX)
            region(lx, backW+spinePx, priP, priO, priF)
        elif p == "front_back_separate":
            region(frontX, frontW, priP, priO, priF)
            region(backX,  backW,  secP, secO, secF)

    def _previewFamily(self, mkr=None):
        """The font family the cover text will print in: the cover style's font, else the marker's, else the body
        font. Falls back to 'Sans' (Pango then finds a font with the glyphs needed)."""
        return coverFontFamily(self.view, mkr)

    def _textLayout(self, cr, text, size, bold=False, family="Sans", width=None, centre=False):
        """A Pango layout for user text, so any script is shaped properly (joining, conjuncts, marks) and
        right-to-left text runs the right way, which Cairo's own show_text cannot do."""
        layout = PangoCairo.create_layout(cr)
        fd = Pango.FontDescription()
        fd.set_family(family or "Sans")
        fd.set_absolute_size(max(1.0, size) * Pango.SCALE)
        fd.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
        layout.set_font_description(fd)
        if width is not None:
            layout.set_width(int(max(1, width) * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        if centre:
            layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_text(text, -1)
        return layout

    def _pctToY(self, pct, panelTop, panelH, blockH, margin=10):
        """Convert 0–100% slider to a y coordinate within the panel."""
        usable = panelH - 2*margin - blockH
        return panelTop + margin + (pct/100.0) * usable

    def _drawFrontToScale(self, cr, s, fx, fy, fw, fh):
        """Draw the front cover from the same layout createCoverPeriphs writes: real font sizes, text wrapped at
        the text width, the picture at its printed size, in the text area. Returns False if it can't."""
        view = self.view
        try:
            pwidth, pheight = view.calcPageSize()
            height, width, placed = s.frontCoverPlacement(view)
            lineMm = float(view.get("s_linespacing") or 14) * 25.4 / 72.27
            topMm = float(view.get("s_topmargin") or 0)
            leftMm = float(view.get("s_margins") or 0)
        except Exception:
            return False
        if pheight <= 0 or pwidth <= 0:
            return False
        pxPerMm = fh / pheight
        ax, ay = fx + leftMm * pxPerMm, fy + topMm * pxPerMm     # top left of the text area
        aw, ah = width * pxPerMm, height * pxPerMm

        # the text area, faintly, so it is clear what the positions are measured in
        cr.save()
        cr.set_source_rgba(0.5, 0.6, 0.8, 0.35)
        cr.set_line_width(0.8)
        cr.set_dash([3, 3])
        cr.rectangle(ax, ay, aw, ah); cr.stroke()
        cr.restore()

        cr.save()
        cr.rectangle(fx, fy, fw, fh); cr.clip()
        for key, top, h, _usfm, _gap in placed:
            y = ay + top * pxPerMm
            if key == "fgimage":
                pb = self._loadPixbuf(s.fgimage_path)
                if not pb:
                    continue
                iw = width * s.fgimage_size_pct / 100 * pxPerMm
                ih = iw * pb.get_height() / max(1, pb.get_width())
                if ih > ah:
                    iw, ih = iw * ah / ih, ah
                sc = iw / max(1, pb.get_width())
                cr.save()
                cr.translate(ax + (aw - iw) / 2, y + lineMm * pxPerMm)     # a line of space above, as in print
                cr.scale(sc, sc)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint_with_alpha(max(0.0, min(1.0, s.fgimage_bg_trans / 100.0)))
                cr.restore()
                continue
            mkr = TEXT_MARKERS[key]
            text = getattr(s, key).strip() or {"subtitle": "(subtitle)", "langname": "(language)"}.get(key, "")
            # wrap where TeX will (it sets the text a little wider than Pango; see TEX_WIDTH_FACTOR)
            layout = self._textLayout(cr, text, s.coverFontMm(view, key) * pxPerMm, bold=coverTextBold(view, mkr),
                                      family=coverFontFamily(view, mkr), width=aw / TEX_WIDTH_FACTOR, centre=True)
            ty = y + lineMm * pxPerMm / 2        # half the space around a heading sits above it
            if key == "title" and s.title_in_box:
                pad = 6
                cr.set_source_rgba(1, 1, 1, 0.60)
                cr.rectangle(ax, ty - pad, aw, layout.get_pixel_size()[1] + pad * 2); cr.fill()
            r, g, b = hexToRgb(getattr(s, f"{key}_color"))
            cr.set_source_rgba(r, g, b, 0.92)
            cr.move_to(ax + (aw - aw / TEX_WIDTH_FACTOR) / 2, ty)
            PangoCairo.show_layout(cr, layout)
        cr.restore()

        # Say so when it won't all fit: TeX would shrink the picture or lose what falls off the end
        if placed:
            over = max(top + h for _k, top, h, _u, _g in placed) - height
            if over > 0.5:
                warn = self._textLayout(cr, f"Too much for the front cover: about {over:.0f} mm won't fit. "
                                        "Make the text or picture smaller.", 8, bold=True, width=fw - 12, centre=True)
                wh = warn.get_pixel_size()[1]
                cr.set_source_rgba(1, 1, 1, 0.88)       # at the top, clear of whatever has run off the bottom
                cr.rectangle(fx + 2, fy + 2, fw - 4, wh + 6); cr.fill()
                cr.set_source_rgba(0.85, 0.1, 0.1, 0.95)
                cr.move_to(fx + 6, fy + 5)
                PangoCairo.show_layout(cr, warn)
        return True

    def _drawFrontContent(self, cr, s, fx, fy, fw, fh):
        BASE_FONT = 14.0
        if self.view is not None and self._drawFrontToScale(cr, s, fx, fy, fw, fh):
            self._drawFrontBorder(cr, s, fx, fy, fw, fh)
            return

        # Foreground illustration
        if s.fgimage_enabled and s.fgimage_path:
            pb = self._loadPixbuf(s.fgimage_path)
            if pb:
                szFrac = s.fgimage_size_pct / 100.0
                maxW, maxH = fw * szFrac, fh * szFrac
                sc = min(maxW/pb.get_width(), maxH/pb.get_height())
                iw,ih = pb.get_width()*sc, pb.get_height()*sc
                iy = self._pctToY(s.fgimage_position_pct, fy, fh, ih)
                ix = fx + (fw-iw)/2
                cr.save()
                cr.rectangle(fx,fy,fw,fh); cr.clip()
                cr.translate(ix,iy); cr.scale(sc,sc)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                # Apply transparency: ensure value is 0.0-1.0 range
                alpha = max(0.0, min(1.0, self.state.fgimage_bg_trans / 100.0))
                cr.paint_with_alpha(alpha)
                cr.restore()

        def drawTextLine(text, pos_pct, color_hex, size_pct, mkr, is_bold=True):
            fsize = BASE_FONT * (size_pct/100.0)
            layout = self._textLayout(cr, text, fsize, bold=is_bold, family=self._previewFamily(mkr))
            tw, th = layout.get_pixel_size()
            r,g,b = hexToRgb(color_hex)
            ty = self._pctToY(pos_pct, fy, fh, th)
            tx = fx + (fw - tw)/2
            # Draw box behind title if requested
            if s.title_in_box and pos_pct == s.title_position_pct:
                pad = 6
                cr.set_source_rgba(1,1,1,0.60)
                cr.rectangle(fx+8, ty-pad, fw-16, th+pad*2); cr.fill()
            cr.save()
            cr.rectangle(fx, fy, fw, fh); cr.clip()
            cr.set_source_rgba(r,g,b,0.92)
            cr.move_to(tx, ty)
            PangoCairo.show_layout(cr, layout)
            cr.restore()

        if s.hasTitle():
            drawTextLine(s.title.strip(),
                         s.title_position_pct, s.title_color, s.title_size_pct, "mt1", is_bold=True)
        if s.subtitle_enabled:
            drawTextLine(s.subtitle.strip() or "(subtitle)",
                         s.subtitle_position_pct, s.subtitle_color, s.subtitle_size_pct, "mt2", is_bold=False)
        if s.langname_enabled:
            drawTextLine(s.langname.strip() or "(language)",
                         s.langname_position_pct, s.langname_color, s.langname_size_pct, "mt3", is_bold=False)

        self._drawFrontBorder(cr, s, fx, fy, fw, fh)

    def _drawFrontBorder(self, cr, s, fx, fy, fw, fh):
        """Decorative border placeholder."""
        if s.border_enabled:
            r, g, b = hexToRgb(s.border_color)
            cr.set_source_rgba(r, g, b, 0.85)
            cr.set_line_width(3)
            inset = 16
            cr.rectangle(fx + inset, fy + inset, fw - inset*2, fh - inset*2)
            cr.stroke()
            # Style label in corner
            cr.set_font_size(7)
            cr.select_font_face("Sans", 0, 0)
            cr.move_to(fx + inset + 16, fy + inset + 10)
            cr.show_text(s.border_style)

    def _drawSpineText(self, cr, s, sx, sy, sw, sh):
        """Draw the main spine text (title / subtitle / language name)."""
        parts = []
        if s.spine_title and s.hasTitle(): parts.append(s.title.strip())
        if s.spine_subtitle and s.subtitle_enabled:
            parts.append(s.subtitle.strip() or "Subtitle")
        if s.spine_langname: parts.append(s.langname.strip() or "Language")
        txt = " • ".join(parts)
        if not txt:
            return

        BASE_FONT = 9.0
        fsize = BASE_FONT * (s.spine_text_size_pct / 100.0)
        r, g, b = hexToRgb(s.spine_text_color)
        cr.set_source_rgba(r, g, b, 0.92)

        # Position along the spine height
        cx = sx + sw / 2
        cy = sy + (s.spine_text_vpos_pct / 100.0) * sh

        cr.save()
        if s.spine_orientation == "v_ttb":
            cr.translate(cx, cy); cr.rotate(math.pi / 2)
        elif s.spine_orientation == "v_btt":
            cr.translate(cx, cy); cr.rotate(-math.pi / 2)
        else:
            cr.translate(cx, cy)
        layout = self._textLayout(cr, txt, fsize, family=self._previewFamily("mt1"))
        tw, th = layout.get_pixel_size()
        cr.move_to(-tw / 2, -th / 2)
        PangoCairo.show_layout(cr, layout)
        cr.restore()

    def _drawSpinePublisher(self, cr, s, sx, sy, sw, sh):
        """
        Draw the publisher name and/or logo on the spine.
        Called independently of _drawSpineText so it always runs
        regardless of whether the main spine text checkboxes are ticked.
        """
        if not s.spine_publisher_enabled:
            return

        BASE_FONT = 8.0
        fsize = BASE_FONT * (s.spine_publisher_size_pct / 100.0)

        # Publisher name text — uses spine_publisher_vpos_pct
        if s.spine_publisher.strip():
            pub_cx = sx + sw / 2
            pub_cy = sy + (s.spine_publisher_vpos_pct / 100.0) * sh
            r, g, b = hexToRgb(s.spine_publisher_color)
            cr.set_source_rgba(r, g, b, 0.88)
            cr.save()
            if s.pub_orientation == "v_btt":
                cr.translate(pub_cx, pub_cy); cr.rotate(-math.pi / 2)
            elif s.pub_orientation == "horiz":
                cr.translate(pub_cx, pub_cy)
            else:  # v_ttb default
                cr.translate(pub_cx, pub_cy); cr.rotate(math.pi / 2)
            layout = self._textLayout(cr, s.spine_publisher.strip(), fsize, family=self._previewFamily())
            tw, th = layout.get_pixel_size()
            cr.move_to(-tw / 2, -th / 2)
            PangoCairo.show_layout(cr, layout)
            cr.restore()

        # Publisher logo — uses spine_pub_logo_vpos_pct independently
        if s.spine_pub_logo_enabled and s.spine_pub_logo_path:
            pb = self._loadPixbuf(s.spine_pub_logo_path)
            if pb:
                logo_cx = sx + sw / 2
                logo_cy = sy + (s.spine_pub_logo_vpos_pct / 100.0) * sh
                REF = sw * 0.85
                baseFit = min(REF / max(pb.get_width(), 1),
                              REF / max(pb.get_height(), 1))
                finalScale = baseFit * (s.spine_pub_logo_scale / 100.0)
                drawW = pb.get_width()  * finalScale
                drawH = pb.get_height() * finalScale
                cr.save()
                cr.translate(logo_cx, logo_cy)
                if s.spine_pub_logo_rotation == "cw":
                    cr.rotate(math.pi / 2)
                elif s.spine_pub_logo_rotation == "ccw":
                    cr.rotate(-math.pi / 2)
                cr.translate(-drawW / 2, -drawH / 2)
                cr.scale(finalScale, finalScale)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint()
                cr.restore()

    def _drawBackContent(self, cr, s, bx, by, bw, bh, rtl, pxPerMm=2.0):
        curY = by + 14
        PAD  = 10

        # Back text with word-wrap + clip
        if s.backtext_enabled:
            boxW = bw - PAD*2
            raw = s.backtext.strip() if s.backtext.strip() else "Back text here"
            # Pango wraps and shapes the blurb, and lays right-to-left paragraphs out from the right
            layout = self._textLayout(cr, raw, 7, family=self._previewFamily("m"), width=boxW - 8)
            blkH = max(20, layout.get_pixel_size()[1] + 8)
            blkH = min(blkH, bh // 2)

            cr.set_source_rgba(0.93, 0.93, 0.88, 0.82)
            cr.rectangle(bx+PAD, curY, boxW, blkH); cr.fill()
            cr.save()
            cr.rectangle(bx+PAD, curY, boxW, blkH); cr.clip()
            cr.set_source_rgba(0.15, 0.15, 0.15, 0.88)
            cr.move_to(bx + PAD + 4, curY + 4)
            PangoCairo.show_layout(cr, layout)
            cr.restore()
            curY += blkH + 8

        if s.logo_enabled:
            pb = self._loadPixbuf(s.logo_path) if s.logo_path else None
            if pb:
                # Scale: fit to a reference size, then apply user slider
                REF = min(bw * 0.4, bh * 0.25)   # reference dimension
                baseFit = min(REF / max(pb.get_width(), 1),
                              REF / max(pb.get_height(), 1))
                finalScale = baseFit * (s.logo_scale / 100.0)
                drawW = pb.get_width()  * finalScale
                drawH = pb.get_height() * finalScale

                # Horizontal position.
                # The back panel is on the LEFT of the spread (LTR), so
                # "inner" means near the spine = RIGHT edge of back panel,
                # "outer" means near the outer edge = LEFT edge of back panel.
                # For RTL the back panel is on the right, so it flips again.
                if not rtl:
                    # LTR: back is on left, spine is on right side of back
                    if s.logo_hpos == "inner":    # near spine = right
                        drawX = bx + bw - PAD - drawW
                    elif s.logo_hpos == "outer":  # near outer edge = left
                        drawX = bx + PAD
                    else:                          # centre
                        drawX = bx + (bw - drawW) / 2
                else:
                    # RTL: back is on right, spine is on left side of back
                    if s.logo_hpos == "inner":    # near spine = left
                        drawX = bx + PAD
                    elif s.logo_hpos == "outer":  # near outer edge = right
                        drawX = bx + bw - PAD - drawW
                    else:                          # centre
                        drawX = bx + (bw - drawW) / 2

                # Vertical position: full panel height, 0%=top 100%=bottom
                usableV = bh - drawH
                drawY = by + (s.logo_vpos_pct / 100.0) * usableV

                cr.save()
                cr.rectangle(bx, by, bw, bh)   # clip to full panel, not just laH
                cr.clip()
                cr.translate(drawX, drawY)
                cr.scale(finalScale, finalScale)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint()
                cr.restore()

            else:
                # Placeholder box
                cr.set_source_rgba(0.75, 0.85, 0.95, 0.85)
                cr.rectangle(bx + PAD, curY, 36, 36); cr.fill()
                cr.set_source_rgba(0.2, 0.3, 0.5, 0.75)
                cr.select_font_face("Sans", 0, 0); cr.set_font_size(8)
                cr.move_to(bx + PAD + 4, curY + 22); cr.show_text("Logo")
        # ISBN + barcode
        if s.isbn_enabled:
            blkW = min(55, bw // 2); blkH = 32
            # TeX leaves about 10 mm below the box; the gap from the spine/edge is the user's setting
            isbnY = by + bh - blkH - 10 * pxPerMm
            GAP = max(1, s.isbn_gap_mm * pxPerMm)

            # Back panel is on the LEFT in LTR, so inner = right (spine side),
            # outer = left (outer edge). Flipped for RTL.
            if not rtl:
                if s.isbn_hpos == "inner":    # near spine = right of back panel
                    isbnX = bx + bw - blkW - GAP
                elif s.isbn_hpos == "outer":  # near outer edge = left of back panel
                    isbnX = bx + GAP
                else:                          # centre
                    isbnX = bx + (bw - blkW) // 2
            else:
                if s.isbn_hpos == "inner":    # near spine = left of back panel
                    isbnX = bx + GAP
                elif s.isbn_hpos == "outer":  # near outer edge = right of back panel
                    isbnX = bx + bw - blkW - GAP
                else:                          # centre
                    isbnX = bx + (bw - blkW) // 2

            cr.set_source_rgba(0.97, 0.97, 0.97, 0.95)
            cr.rectangle(isbnX, isbnY, blkW, blkH); cr.fill()
            cr.set_source_rgb(0, 0, 0); cr.set_line_width(0.8)
            cr.rectangle(isbnX, isbnY, blkW, blkH); cr.stroke()
            sx2, sy2, sh2 = isbnX + 3, isbnY + 3, blkH - 14
            for i in range(16):
                cr.set_source_rgb(0, 0, 0) if i % 3 != 1 else cr.set_source_rgb(1, 1, 1)
                cr.rectangle(sx2 + i*3, sy2, 2, sh2); cr.fill()
            cr.set_source_rgb(0, 0, 0)
            cr.select_font_face("Sans", 0, 0); cr.set_font_size(6)
            cr.move_to(isbnX + 3, isbnY + blkH - 4)
            cr.show_text((s.isbn if s.isbn else "ISBN")[:18])


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main():
    app = CoverWizardApp()
    Gtk.main()

if __name__ == "__main__":
    main()
