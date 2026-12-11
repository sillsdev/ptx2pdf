""" Text shaping with HarfBuzz, for measuring text (fontfit.measureText).

    This talks to a HarfBuzz shared library through ctypes, so that ptxprint needs no Python HarfBuzz
    package. It prefers a HarfBuzz built with Graphite, so that fonts with Graphite tables are measured
    as XeTeX prints them: the one shipped with the build (MSYS2's on Windows, the system one on Linux),
    else the system one, else Pillow's own copy (which has no Graphite). """

import ctypes, ctypes.util, glob, logging, os, sys

logger = logging.getLogger(__name__)

class GlyphInfo(ctypes.Structure):
    _fields_ = [("codepoint", ctypes.c_uint32), ("mask", ctypes.c_uint32), ("cluster", ctypes.c_uint32),
                ("var1", ctypes.c_uint32), ("var2", ctypes.c_uint32)]

class GlyphPosition(ctypes.Structure):
    _fields_ = [("x_advance", ctypes.c_int32), ("y_advance", ctypes.c_int32),
                ("x_offset", ctypes.c_int32), ("y_offset", ctypes.c_int32), ("var", ctypes.c_uint32)]

class GlyphExtents(ctypes.Structure):
    _fields_ = [("x_bearing", ctypes.c_int32), ("y_bearing", ctypes.c_int32),
                ("width", ctypes.c_int32), ("height", ctypes.c_int32)]

class _Feature(ctypes.Structure):
    _fields_ = [("tag", ctypes.c_uint32), ("value", ctypes.c_uint32),
                ("start", ctypes.c_uint), ("end", ctypes.c_uint)]

_DIRECTIONS = {"ltr": 4, "rtl": 5}
_OTSHAPERS = (ctypes.c_char_p * 3)(b"ot", b"fallback", None)     # every shaper but Graphite
_p = ctypes.c_void_p
_SIGNATURES = {     # name: (result, [arguments])
    "hb_version_string": (ctypes.c_char_p, []),
    "hb_shape_list_shapers": (ctypes.POINTER(ctypes.c_char_p), []),
    "hb_blob_create_from_file": (_p, [ctypes.c_char_p]),
    "hb_blob_get_length": (ctypes.c_uint, [_p]),
    "hb_blob_destroy": (None, [_p]),
    "hb_face_create": (_p, [_p, ctypes.c_uint]),
    "hb_face_get_upem": (ctypes.c_uint, [_p]),
    "hb_face_reference_table": (_p, [_p, ctypes.c_uint32]),
    "hb_face_destroy": (None, [_p]),
    "hb_font_create": (_p, [_p]),
    "hb_font_get_glyph_extents": (ctypes.c_int, [_p, ctypes.c_uint32, ctypes.POINTER(GlyphExtents)]),
    "hb_font_destroy": (None, [_p]),
    "hb_buffer_create": (_p, []),
    "hb_buffer_add_utf32": (None, [_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int, ctypes.c_uint, ctypes.c_int]),
    "hb_buffer_guess_segment_properties": (None, [_p]),
    "hb_buffer_set_script": (None, [_p, ctypes.c_uint32]),
    "hb_buffer_set_language": (None, [_p, _p]),
    "hb_buffer_set_direction": (None, [_p, ctypes.c_int]),
    "hb_buffer_get_glyph_infos": (ctypes.POINTER(GlyphInfo), [_p, ctypes.POINTER(ctypes.c_uint)]),
    "hb_buffer_get_glyph_positions": (ctypes.POINTER(GlyphPosition), [_p, ctypes.POINTER(ctypes.c_uint)]),
    "hb_buffer_destroy": (None, [_p]),
    "hb_script_from_string": (ctypes.c_uint32, [ctypes.c_char_p, ctypes.c_int]),
    "hb_language_from_string": (_p, [ctypes.c_char_p, ctypes.c_int]),
    "hb_feature_from_string": (ctypes.c_int, [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(_Feature)]),
    "hb_shape_full": (ctypes.c_int, [_p, _p, ctypes.POINTER(_Feature), ctypes.c_uint, ctypes.POINTER(ctypes.c_char_p)]),
}

def _candidates():
    """ Paths or names of HarfBuzz libraries to try, best first """
    if sys.platform.startswith("win"):
        names = ["libharfbuzz-0.dll"]
    elif sys.platform == "darwin":
        names = ["libharfbuzz.0.dylib"]
    else:
        names = ["libharfbuzz.so.0"]
    dirs = [getattr(sys, "_MEIPASS", None), os.path.dirname(sys.executable)]
    res = [os.path.join(d, n) for d in dirs if d for n in names]
    res += names
    found = ctypes.util.find_library("harfbuzz")
    if found:
        res.append(found)
    pildirs = [getattr(sys, "_MEIPASS", None)]
    try:
        import PIL
        pildirs.append(os.path.dirname(os.path.dirname(PIL.__file__)))
    except ImportError:
        pass
    for d in pildirs:
        if d:
            res += sorted(glob.glob(os.path.join(d, "pillow.libs", "libharfbuzz*")))
            res += sorted(glob.glob(os.path.join(d, "PIL", ".dylibs", "libharfbuzz*")))
    return res

def _shapers(lib):
    p = lib.hb_shape_list_shapers()
    res = []
    i = 0
    while p[i]:
        res.append(p[i].decode("ascii"))
        i += 1
    return res

_hb = None
def harfbuzz():
    """ Returns the HarfBuzz library to use, preferring one with Graphite. Raises ImportError if there is none. """
    global _hb
    if _hb is not None:
        return _hb
    best = None
    for c in _candidates():
        try:
            lib = ctypes.CDLL(c)
            for name, (res, args) in _SIGNATURES.items():
                f = getattr(lib, name)
                f.restype = res
                f.argtypes = args
        except (OSError, AttributeError):
            continue
        lib.shapers = _shapers(lib)
        lib.path = c
        if best is None:
            best = lib
        if "graphite2" in lib.shapers:
            best = lib
            break
    if best is None:
        raise ImportError("No HarfBuzz library found")
    logger.debug(f"HarfBuzz {best.hb_version_string().decode()} from {best.path}, shapers {best.shapers}")
    _hb = best
    return _hb

def _tag(s):
    s = (s + "    ")[:4].encode("ascii")
    return (s[0] << 24) | (s[1] << 16) | (s[2] << 8) | s[3]

class Font:
    """ A font to shape text with. hasGraphite says whether the font has Graphite tables, canGraphite
        whether the HarfBuzz library can use them. """

    def __init__(self, path, index=0):
        self.hb = hb = harfbuzz()
        blob = hb.hb_blob_create_from_file(os.fsencode(path))
        if not hb.hb_blob_get_length(blob):
            hb.hb_blob_destroy(blob)
            raise OSError(f"Can't read font {path}")
        self._face = hb.hb_face_create(blob, index)
        hb.hb_blob_destroy(blob)            # the face keeps its own reference
        self._font = hb.hb_font_create(self._face)
        self.upem = hb.hb_face_get_upem(self._face)
        silf = hb.hb_face_reference_table(self._face, _tag("Silf"))
        self.hasGraphite = hb.hb_blob_get_length(silf) > 0
        hb.hb_blob_destroy(silf)
        self.canGraphite = "graphite2" in hb.shapers

    def __del__(self):
        hb = getattr(self, "hb", None)
        if hb is not None and getattr(self, "_font", None):
            hb.hb_font_destroy(self._font)
            hb.hb_face_destroy(self._face)

    def shape(self, text, script=None, lang=None, direction=None, features=None, graphite=False):
        """ Shapes text. Returns (glyph infos, glyph positions), with clusters as character indices
            into text. script is an ISO 15924 code, lang a language tag, direction "ltr" or "rtl",
            features {tag: value}. Graphite is used only if graphite (as XeTeX does only for a font
            set to Graphite), and if the font and the library have it; otherwise OpenType. """
        hb = self.hb
        buf = hb.hb_buffer_create()
        try:
            codes = (ctypes.c_uint32 * len(text))(*map(ord, text))
            hb.hb_buffer_add_utf32(buf, codes, len(text), 0, len(text))
            hb.hb_buffer_guess_segment_properties(buf)
            if script:
                s = hb.hb_script_from_string(script.encode("ascii", "replace"), -1)
                if s:
                    hb.hb_buffer_set_script(buf, s)
            if lang:
                hb.hb_buffer_set_language(buf, hb.hb_language_from_string(lang.encode("ascii", "replace"), -1))
            if direction in _DIRECTIONS:
                hb.hb_buffer_set_direction(buf, _DIRECTIONS[direction])
            feats = []
            for k, v in (features or {}).items():
                f = _Feature()
                fs = "{}={}".format(k, int(v)).encode("ascii", "replace")
                if hb.hb_feature_from_string(fs, -1, ctypes.byref(f)):
                    feats.append(f)
            farray = (_Feature * len(feats))(*feats) if feats else None
            shapers = None if graphite else _OTSHAPERS
            hb.hb_shape_full(self._font, buf, farray, len(feats), shapers)
            n = ctypes.c_uint()
            infos = hb.hb_buffer_get_glyph_infos(buf, ctypes.byref(n))
            infos = [GlyphInfo.from_buffer_copy(infos[i]) for i in range(n.value)]
            poss = hb.hb_buffer_get_glyph_positions(buf, ctypes.byref(n))
            poss = [GlyphPosition.from_buffer_copy(poss[i]) for i in range(n.value)]
        finally:
            hb.hb_buffer_destroy(buf)
        return infos, poss

    def glyph_extents(self, gid):
        """ Returns the ink extents of a glyph, or None if it has none """
        ext = GlyphExtents()
        if self.hb.hb_font_get_glyph_extents(self._font, gid, ctypes.byref(ext)):
            return ext
        return None
