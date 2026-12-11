# -*- mode: python ; coding: utf-8 -*-

block_cipher = None
import sys, os, platform, logging, shutil, datetime, json, re
from glob import glob
from subprocess import call, run
from pathlib import Path
import xml.etree.ElementTree as et

print("sys.executable: ", sys.executable)
print("sys.path: ", sys.path)
print("Platform:", sys.platform)
if sys.platform.startswith("win"):
    bindir = "win32_x86_64"
else:
    bindir = sys.platform + "_" + platform.machine()
print("bindir:", bindir)

import types

class MockExtensionModule(types.ModuleType):
    def __init__(self, name):
        super().__init__(name)
        self.generate_time_safe = None
        self.__file__ = f"<built-in extension {name}>"

if '_uuid' not in sys.modules:
    sys.modules['_uuid'] = MockExtensionModule('_uuid')

import usfmtc           # so we can find its data files

version="3.1.13"
logger = logging.getLogger(__name__)

#if 'Analysis' not in dir():
#    def printme(*a, **kw):
#        print(a, kw)
#    for a in ('Analysis', 'PYZ', 'EXE', 'COLLECT'):
#        setattr(__builtins__, a, printme)

# hunt around for the latest version of a file (where the version is at the end of the filename)
def anyver(p, path=".", ext=".dll"):
    spath = os.path.join(path, p)
    s = spath + "*{}".format(ext)
    allfiles = glob(s)
    best = None
    for a in allfiles:
        ver = a[len(spath):-(len(ext))]
        try:
            intver = int(ver)
        except ValueError:
            continue
        if best is None or intver > best:
            best = intver
    if best is not None:
        res = p + str(best)
    else:
        res = None
    return res

def getfiles(basedir, outbase, extin=[], excldirs=[], stripdir=False, debug=False):
    res = []
    for dp, dn, fs in os.walk(basedir):
        rpath = os.path.relpath(dp, basedir)
        rpath = "" if rpath == "." else rpath+"/"
        if any(x in dp for x in excldirs):
            continue
        for f in fs:
            if len(extin) and os.path.splitext(f)[1] not in extin:
                continue
            res.append((f'{dp}/{f}', f'{outbase}/{rpath}' if stripdir else f'{outbase}/{dp}'))
    if debug:
        logger.info(res)
    return res

def stripbinaries(binaries, basedir):
    allfiles = [f for dp, dn, fs in os.walk(basedir) for f in fs]
    res = []
    for b in binaries:
        if b[0] in allfiles:
            continue
        res.append(b)
    return res

def findall(root, fname, exts):
    for dp, dn, fn in os.walk(root or "."):
        if fname in fn:
            yield (fname, dp)
        for e in exts:
            f = fname + e
            if f in fn:
                yield (f, dp)

def parseglade(fname):
    doc = et.parse(fname)
    res = set()
    for e in doc.findall('.//object'):
        isstock = False
        for c in e:
            if c.tag == "property":
                n = c.get("name")
                if n == "label":
                    l = c.text
                elif n in ["use_stock", "use-stock"]:
                    isstock = True if c.text == "True" else False
        if isstock and l in icon_mappings:
            res.add(icon_mappings.get(l, l))
    return res

def gladeicons(fname):
    """ The icon names a glade file asks for """
    res = set()
    for e in et.parse(fname).iter('property'):
        n = e.get("name", "").replace("-", "_")
        if n in ("icon_name", "primary_icon_name", "secondary_icon_name") and e.text:
            res.add(e.text.strip())
        elif n in ("stock", "stock_id", "primary_icon_stock", "secondary_icon_stock") and e.text in icon_mappings:
            res.add(icon_mappings[e.text])
    return res

def icondatas(icons, src, dest="share/icons", themes=("Adwaita", "AdwaitaLegacy", "hicolor"),
               contexts=("places", "devices", "mimetypes")):
    """ The datas entries for just the icons the program uses, in all their sizes and variants, from the icon
        themes in src, so the build doesn't carry whole themes. GTK's file chooser also wants the place, device
        and file type icons, so those contexts come whole. Each theme keeps its index.theme, but not its
        icon-theme.cache, which would list icons that are not there, nor its cursors (the system's own are
        used instead). """
    res = []
    names = set()
    for i in icons:
        base = i[:-len("-symbolic")] if i.endswith("-symbolic") else i
        for b in (base, base + "-symbolic"):
            names.update((b, b + "-rtl", b + "-ltr"))
    found = set()
    for theme in themes:
        tdir = os.path.join(src, theme)
        for dp, dn, fn in os.walk(tdir):
            parts = os.path.relpath(dp, tdir).split(os.sep)
            wholedir = any(c in parts for c in contexts)
            for f in fn:
                name = f.split(".")[0]
                if f == "index.theme" and dp == tdir or wholedir and f != "icon-theme.cache" or name in names:
                    found.add(name)
                    rel = os.path.relpath(dp, tdir).replace(os.sep, "/")
                    res.append((os.path.join(dp, f), f"{dest}/{theme}" + ("" if rel == "." else "/" + rel)))
    for i in sorted(icons - found):
        print(f"Failed to find source for {i}")
    return res

def unwantedbinary(dest):
    """ True for the libraries the program never loads: GIO's network modules (TLS and proxies, which
        bring GnuTLS and libproxy), and the image loaders for formats no one uses for pictures (AVIF brings
        its codecs, about 24MB) """
    d = dest.replace("\\", "/").lower()
    if d.startswith("gio_modules/"):
        return True
    if d.startswith("lib/gdk-pixbuf/loaders/"):
        return not any(f in d for f in ("png", "jpeg", "gif", "tiff", "bmp", "svg", "ico"))
    return False

def prunebinaries(analyses, unwanted):
    """ Leaves out of every analysis the binaries unwanted picks, and the libraries only they use.
        Returns the destination names of everything left out. """
    from PyInstaller.depend.bindepend import get_imports
    srcs = {}
    for a in analyses:
        for b in a.binaries:
            srcs.setdefault(b[0].replace("\\", "/").lower(), b[1])
    bybase = {}
    for d in srcs:
        bybase.setdefault(os.path.basename(d), []).append(d)
    imports = {}
    for d, s in srcs.items():
        try:
            imports[d] = [e for n, p in get_imports(s) for e in bybase.get(os.path.basename(n).lower(), [])]
        except Exception as e:
            print(f"Can't read the imports of {s} ({e}): libraries only it uses may be left out")
            imports[d] = []

    def closure(starts, within=None):
        seen, todo = set(), list(starts)
        while todo:
            d = todo.pop()
            for e in imports.get(d, []):
                if e not in seen and (within is None or e in within):
                    seen.add(e)
                    todo.append(e)
        return seen

    dropped = {d for d in srcs if unwanted(d)}
    maybe = closure(dropped) - dropped
    needed = closure(set(srcs) - dropped - maybe, within=maybe)
    gone = dropped | (maybe - needed)
    for a in analyses:
        a.binaries = [b for b in a.binaries if b[0].replace("\\", "/").lower() not in gone]
    return gone

def fixloadercache(analyses, gone):
    """ Takes the image loaders that were left out of the build out of GdkPixbuf's list of loaders too """
    gonenames = {os.path.basename(g) for g in gone}
    for a in analyses:
        for b in a.datas:
            if os.path.basename(b[0]) != "loaders.cache":
                continue
            with open(b[1], encoding="utf-8") as inf:
                blocks = inf.read().split("\n\n")
            keep = []
            for blk in blocks:
                m = re.match(r'"([^"]+)"', blk.strip())
                if m and re.split(r"[\\\\/]+", m.group(1))[-1].lower() in gonenames:
                    print(f"Loader left out: {m.group(1)}")
                    continue
                keep.append(blk)
            with open(b[1], "w", encoding="utf-8") as outf:
                outf.write("\n\n".join(keep))

def add_manual(exe, root):
    """Puts the user manual PDF, for the Help tab's User Manual link, in the build in root, beside the other
    reference PDFs. It is typeset by the program just built, from the Markdown edition in git. If it cannot
    be made the build goes on without it, and the program says the manual is missing."""
    outdir = os.path.join(DISTPATH, "manual")
    pdfname = "PTXprint-User-Manual.pdf"
    res = run([sys.executable, "python/scripts/uimanual/build_manual.py", "--pdf-only", "--ptxprint", exe, "--out", outdir])
    pdf = os.path.join(outdir, pdfname)
    if res.returncode or not os.path.exists(pdf):
        print("WARNING: the user manual PDF could not be made, so this build does not have it")
        return
    # where F1 and Ctrl+click on a tab go in the manual; made with the Markdown edition and kept in git with it
    helpmap = os.path.join("docs", "uimanual", "output", "PTXprint-User-Manual-help.json")
    for ref in glob(os.path.join(root, "**", "OrnamentsCatalogue.pdf"), recursive=True):
        for name, src in ((pdfname, pdf), (os.path.basename(helpmap), helpmap)):
            dest = os.path.join(os.path.dirname(ref), name)
            if os.path.lexists(dest) or not os.path.exists(src):
                continue
            if os.path.islink(ref):     # a macOS bundle links Contents/Frameworks to the files in Contents/Resources
                os.symlink(os.path.join(os.path.dirname(os.readlink(ref)), name), dest)
            else:
                shutil.copy2(src, dest)

# mac build functions
def create_dmg_staging(app_name):
    # Create DMG staging directory in dist/dmg
    dmg_staging = os.path.join(DISTPATH, "dmg")
    if os.path.exists(dmg_staging):
        shutil.rmtree(dmg_staging)
    os.makedirs(dmg_staging)
    # Copy the .app bundle to dist/dmg
    shutil.copytree(os.path.join(DISTPATH, f"{app_name}.app"), os.path.join(dmg_staging, f"{app_name}.app"), symlinks=True)
    return dmg_staging

def code_sign(app_name, dmg_staging):
    # Sign all Mach-O binaries
    print("Codesigning all binaries")
    sign_script = os.path.abspath("mac-sign-all-binaries.sh")
    app_bundle_path = os.path.join(dmg_staging, f"{app_name}.app")
    if not os.path.exists(sign_script):
        raise Exception(f"Signing script not found: {sign_script}")
    run(["bash", sign_script, app_bundle_path], check=True)

def create_dmg(app_name, version, dmg_staging):
    # Clean up any old DMG files
    for old in glob('*.dmg', root_dir=DISTPATH): 
        os.remove(os.path.join(DISTPATH, old))
    
    dmg_path = os.path.join(DISTPATH, f"{app_name}_{version}.dmg")
    appdmg_config_file = os.path.join(DISTPATH, f"appdmg-{app_name}-{version}.json")
    background_image = os.path.abspath("dmg-background.tiff")
    
    # DMG configuration settings
    dmg_window_width = 540
    dmg_window_height = 340
    dmg_icon_size = 128
    dmg_app_icon_x = 150
    dmg_app_icon_y = 150
    dmg_applications_icon_x = 390
    dmg_applications_icon_y = 150
    
    # Create appdmg configuration
    appdmg_config = {
        "title": f"{app_name} {version}",
        "format": "UDZO",
        "window": {
            "position": {"x": 100, "y": 100},
            "size": {"width": dmg_window_width, "height": dmg_window_height}
        },
        "icon-size": dmg_icon_size,
        "contents": [
            {"x": dmg_app_icon_x, "y": dmg_app_icon_y, "type": "file", "path": os.path.join(dmg_staging, f"{app_name}.app")},
            {"x": dmg_applications_icon_x, "y": dmg_applications_icon_y, "type": "link", "path": "/Applications"}
        ]
    }
    
    # Add background image if it exists
    if os.path.exists(background_image):
        appdmg_config["background"] = background_image
    
    # Write appdmg configuration file
    with open(appdmg_config_file, 'w') as f:
        json.dump(appdmg_config, f, indent=2)
    
    print(f"Creating {app_name}.dmg using appdmg")
    run(["appdmg", appdmg_config_file, dmg_path], check=True)
    
    # Clean up config file
    os.remove(appdmg_config_file)
    
    return dmg_path

def notarize(dmg_path):
    # Notarize the DMG using xcrun notarytool
    apple_id = os.environ.get("NOTARIZATION_USERNAME")
    password = os.environ.get("NOTARIZATION_PASSWORD")
    team_id = os.environ.get("NOTARIZATION_TEAM")
    if apple_id and password and team_id:
        try:
            # Run xcrun notarytool submit and capture output
            print(f"Notarizing {dmg_path}")
            result = run([
                "xcrun", "notarytool", "submit", dmg_path,
                "--apple-id", apple_id,
                "--password", password,
                "--team-id", team_id,
                "--output-format", "json"
            ], check=True, capture_output=True, text=True)
            output_json = json.loads(result.stdout)
            request_id = output_json.get("id")
            if not request_id:
                raise Exception("No request ID found in notarytool output.")
            print(f"Notarization RequestID: {request_id}")
            # Run the mac-check-notarized.sh script with dmg path and request_id
            script_path = os.path.abspath("mac-check-notarized.sh")
            if not os.path.exists(script_path):
                raise Exception("No check notarized script found")
            run(["bash", script_path, dmg_path, request_id], check=True)
            print("Notarization check script complete.")
        except Exception as e:
            print(f"Notarization failed: {e}")
    else:
        print("Notarization skipped: NOTARIZATION_TEAM, NOTARIZATION_USERNAME, or NOTARIZATION_PASSWORD not set in environment.")


icon_mappings = {
"gtk-dialog-authentication": "dialog-password",
"gtk-dialog-error": "dialog-error",
"gtk-dialog-info": "dialog-information",
"gtk-dialog-question": "dialog-question",
"gtk-dialog-warning": "dialog-warning",
"gtk-close": "window-close",
"gtk-add": "list-add",
"gtk-justify-center": "format-justify-center",
"gtk-justify-fill": "format-justify-fill",
"gtk-justify-left": "format-justify-left",
"gtk-justify-right": "format-justify-right",
"gtk-goto-bottom": "go-bottom",
"gtk-cdrom": "media-optical",
"gtk-copy": "edit-copy",
"gtk-cut": "edit-cut",
"gtk-go-down": "go-down",
"gtk-execute": "system-run",
"gtk-quit": "application-exit",
"gtk-goto-first": "go-first",
"gtk-fullscreen": "view-fullscreen",
"gtk-leave-fullscreen": "view-restore",
"gtk-harddisk": "drive-harddisk",
"gtk-help": "help-contents",
"gtk-home": "go-home",
"gtk-info": "dialog-information",
"gtk-jump-to": "go-jump",
"gtk-goto-last": "go-last",
"gtk-go-back": "go-previous",
"gtk-missing-image": "image-missing",
"gtk-network": "network-idle",
"gtk-new": "document-new",
"gtk-open": "document-open",
"gtk-print": "document-print",
"gtk-print-error": "printer-error",
"gtk-print-paused": "printer-paused",
"gtk-print-preview": "document-print-preview",
"gtk-print-report": "printer-info",
"gtk-print-warning": "printer-warning",
"gtk-properties": "document-properties",
"gtk-redo": "edit-redo",
"gtk-remove": "list-remove",
"gtk-refresh": "view-refresh",
"gtk-revert-to-saved": "document-revert",
"gtk-go-forward": "go-next",
"gtk-save": "document-save",
"gtk-floppy": "media-floppy",
"gtk-save-as": "document-save-as",
"gtk-find": "edit-find",
"gtk-find-and-replace": "edit-find-replace",
"gtk-sort-descending": "view-sort-descending",
"gtk-sort-ascending": "view-sort-ascending",
"gtk-spell-check": "tools-check-spelling",
"gtk-stop": "process-stop",
"gtk-bold": "format-text-bold",
"gtk-italic": "format-text-italic",
"gtk-strikethrough": "format-text-strikethrough",
"gtk-underline": "format-text-underline",
"gtk-indent": "format-indent-more",
"gtk-unindent": "format-indent-less",
"gtk-goto-top": "go-top",
"gtk-delete": "edit-delete",
"gtk-undo": "edit-undo",
"gtk-go-up": "go-up",
"gtk-file": "text-x-generic",
"gtk-directory": "folder",
"gtk-about": "help-about",
"gtk-media-forward": "media-seek-forward",
"gtk-media-next": "media-skip-forward",
"gtk-media-pause": "media-playback-pause",
"gtk-media-play": "media-playback-start",
"gtk-media-previous": "media-skip-backward",
"gtk-media-record": "media-record",
"gtk-media-rewind": "media-seek-backward",
"gtk-media-stop": "media-playback-stop",
"gtk-zoom-100": "zoom-original",
"gtk-zoom-in": "zoom-in",
"gtk-zoom-out": "zoom-out",
"gtk-zoom-fit": "zoom-fit-best",
"gtk-select-all": "edit-select-all",
"gtk-clear": "edit-clear",
}

icons = set("""applications-system-symbolic changes-allow changes-prevent document-print-symbolic document-revert document-save-as-symbolic edit-clear edit-clear-rtl edit-clear-symbolic-rtl emblem-documents view-list-bullet-symbolic folder-documents folder-download folder-music folder-new-symbolic folder-open folder-open-symbolic folder-pictures-symbolic folder-videos-symbolic format-justify-fill go-bottom go-first-symbolic go-previous-symbolic go-next-symbolic go-last-symbolic go-top help-about-symbolic list-add list-remove media-seek-backward-symbolic media-seek-forward-symbolic object-select-symbolic open-menu-symbolic pan-down-symbolic pan-end-symbolic pan-up-symbolic preferences-system-sharing printer software-update-available system-run user-desktop user-home x-office-document-symbolic text-x-generic-symbolic view-refresh-symbolic view-dual-symbolic view-grid-symbolic view-fullscreen-symbolic media-seek-backward-symbolic-rtl media-seek-forward-symbolic-rtl process-working process-working-symbolic edit-copy-symbolic thunderbolt-symbolic""".split())

icons.update([icon_mappings["gtk-"+i] for i in \
        ("cdrom", "harddisk", "network", "directory", "floppy", "file", "home", "find")])
icons.update(parseglade("python/lib/ptxprint/ptxprint.glade"))
for g in glob("python/lib/ptxprint/**/*.glade", recursive=True):
    icons.update(gladeicons(g))
# add all the library dependency dlls (not python ones, but the dlls they typically call)
# including GTK, etc.
if sys.platform in ("win32", "cygwin"):
    for a in ("ucrt64", "mingw64"):
        msys2def = fr"C:\msys64\{a}"
        if os.path.exists(msys2def):
            break
    MSYS2 = Path(os.environ.get("MSYS2_DIR", msys2def))
    print(f"{MSYS2} = '{os.environ.get('MSYS2_DIR')}'")
    mingwb = MSYS2 / 'bin'
    iconsrc = str(MSYS2 / 'share' / 'icons')
    binaries = [(f'{mingwb}\\{x}', 'ptxprint') for x in ('gspawn-win64-helper.exe', 'broadwayd.exe')] \
              + [(f'{mingwb}\\{x}.dll', '.') for x in
                    (anyver('libpoppler-', mingwb), 'libpoppler-glib-8', 'libcurl-4',
                     'libnspr4', 'nss3', 'nssutil3', 'libplc4', 'smime3', 'libidn2-0', 'libnghttp2-14', 
                     'libpsl-5', 'libssh2-1', 'libplds4', anyver('libunistring-', mingwb)) if x is not None] 
            #   + [(x,'.') for x in mingwb.glob('*.dll')]
elif sys.platform == "darwin":
    hbpath = os.getenv('HOMEBREW_PREFIX')
    print("Homebrew path:", hbpath)
    iconsrc = os.path.join(hbpath, 'share', 'icons')
    binaries = []
    for a in (('poppler', 'libpoppler-glib.8'),):
        for dp, dn, f in os.walk(os.path.join(hbpath, 'Cellar', a[0])):
            print(dp, dn, f)
            if a[1]+'.dylib' in f:
                binaries.append((os.path.join(dp, a[1]+".dylib"), '.'))
else:
    binaries = []
    iconsrc = None

                # all the binary files from the source tree that are used by the application.
                # These end up where specified (each entry is a 2 tuple: (source, target dir)
binaries = (binaries 
      + [('python/lib/ptxprint/PDFassets/border-art/'+y, 'ptxprint/PDFassets/border-art') for y in 
        ('A5 section head border.pdf', 'A5 section head border 2 column.pdf', 'A5 section head border-RTL-taller.pdf',
         'A5 page border.pdf', 'A5 page border - no footer.pdf', 'Verse number star.pdf', 'decoration.pdf',
         'Verse number rounded box.pdf')]
      + [('python/lib/ptxprint/PDFassets/watermarks/'+z, 'ptxprint/PDFassets/watermarks') for z in 
        ('A4-Draft.pdf', 'A5-Draft.pdf', 'A5-EBAUCHE.pdf',
         '5.8x8.7-Draft.pdf', 'A4-CopyrightWatermark.pdf', 'A5-CopyrightWatermark.pdf')]
      + [('python/lib/ptxprint/'+x, 'ptxprint') for x in 
        ('Google-Noto-Emoji-Objects-62859-open-book.ico', '62859-open-book-icon(128).png', 
         'picLocationPreviews.png', 'marginNotesPreviews.png', 'sakura.css',
         'FRTtemplateBasic.txt', 'FRTtemplateAdvanced.txt', 'FRTtemplateDiglot.txt',
         'top1col.png', 'top2col.png', 'topblue.png', 'topgreen.png', 'topgrid.png', 
         'tophrule.png', 'toporange.png', 'toppurple.png', 'topred.png', 'topvrule.png',
         'bot1col.png', 'bot2col.png', 'botblue.png', 'botgrid.png', 
         'botpurple.png', 'botred.png', 'botvrule.png', 
         'nibot1col.png', 'nibot2col.png', 'nibotblue.png', 'nibotgrid.png', 
         'nibotpurple.png', 'nibotred.png', 'nibotvrule.png')]
      + [('python/lib/ptxprint/unicode/*.bz2', 'ptxprint/unicode')]
      + [('python/lib/ptxprint/images/*.jpg', 'ptxprint/images')]
      + [('python/lib/ptxprint/syntax/*.*', 'ptxprint/syntax')]
      + [('fonts/' + f, 'fonts') for f in ['empties.ttf', 'SourceCodePro-Regular.ttf'] + [f'Charis-{x}.ttf' for x in 'Regular Bold Italic BoldItalic'.split()]]
      + [('src/mappings/*.tec', 'ptxprint/ptx2pdf/mappings')]
      + [('docs/documentation/OrnamentsCatalogue.pdf', 'ptxprint/PDFassets/reference')]
      + [('docs/documentation/PTXprintTechRef.pdf',  'ptxprint/PDFassets/reference')]
      + getfiles('resources', 'ptxprint', extin=['.zip'])
      + getfiles(f"xetex/bin/{bindir}", "ptxprint")
      + getfiles("xetex", "ptxprint", extin=[".tfm", ".pfm", ".pfb"])
      + getfiles("python/graphics/icons", "share/icons", stripdir=True)
      )

# data files are considered text and end up where specified by the tuple.
datas = (   [('python/lib/ptxprint/'+x, 'ptxprint') for x in 
        ('ptxprint.glade', 'template.tex', 'picCopyrights.json', 'codelets.json', 'sRGB.icc', 'default_cmyk.icc', 'default_gray.icc', 'eng.vrs',
         'imagesets.json')]
      + [('python/lib/ptxprint/wizards/configuration/'+z, 'ptxprint/wizards/configuration') for z in 
        ('wizardQuestions.json', 'wizardQuestions.schema.json', 'wizardDialog.glade')]
      + [(f'python/lib/ptxprint/{x}/*.*y', f'ptxprint/{x}') for x in ('unicode', 'pdf', 'printers', 'pdfrw', 'pdfrw/objects')]
      + getfiles("xetex", "ptxprint", excldirs=["bin", "tfm", "pfb"])
      + getfiles('resources', 'ptxprint', extin=['.sfm'])
      + getfiles('resources/templates', 'ptxprint',
                 extin=['.json', '.cfg', '.sty', '.tex', '.sfm', '.txt', '.png'])
              + [(f'src{d}/*.*', f'ptxprint/ptx2pdf{d}') for d in ('/', '/contrib', '/contrib/ornaments')]
              + [(f'src/mappings/*.map', f'ptxprint/ptx2pdf/mappings')]
      + [('python/lib/ptxprint/unicode/*.txt*', 'ptxprint/unicode')]       # allkeys.txt may be gzipped
      + [('python/lib/ptxprint/xrefs/*.*', 'ptxprint/xrefs')]
      + [('docs/inno-docs/*.txt', 'ptxprint')]
      + [(os.path.dirname(usfmtc.__file__)+"/"+x, "usfmtc") for x in ("*.vrs", "*.rng")]
      + [(f'python/lib/ptxprint/mo/{lang}/LC_MESSAGES/ptxprint.mo', f'ptxprint/mo/{lang}/LC_MESSAGES')
         for lang in os.listdir('python/lib/ptxprint/mo')
         if os.path.isdir(f'python/lib/ptxprint/mo/{lang}')]
    )

if iconsrc:
    # Just the icons the program uses, not whole themes. The theme's own Adwaita/index.theme, which inherits
    # AdwaitaLegacy, wins over the out of date one in python/graphics/icons.
    binaries = [b for b in binaries if not b[0].replace("\\", "/").endswith("icons/Adwaita/index.theme")]
    datas += icondatas(icons, iconsrc)

print("binaries:", binaries)
print("datas:", datas)

if sys.platform.startswith("win"):
    hiddenimports = ['_winreg', 'gi.repository.win32', "_uuid", "_wmi"]
elif sys.platform == "darwin":
    hiddenimports = ["psutil"]
else:
    hiddenimports = []
hiddenimports += ['gi.repository.fontconfig', 'gi.repository.Poppler', 'numpy._core._exceptions']

# Modules no part of the program uses, which would otherwise come in with their libraries
excludes = ['tkinter', 'scipy',
            'PIL.AvifImagePlugin', 'PIL._avif',         # AVIF codecs: libaom, SvtAv1Enc, rav1e, dav1d, ~24MB
            'numpy.random', 'numpy.fft', 'numpy.f2py', 'numpy.testing', 'numpy.typing', 'numpy.distutils',
            'numpy._pyinstaller']
# Where icondatas gives the icons the program uses, the GTK hook needn't collect whole themes
hooksconfig = {"gi": {"icons": []}} if iconsrc else {}

jobs = {
    "runsplash": {"py": "python/lib/ptxprint/runsplash.py", "datas": [('python/lib/ptxprint/splash.glade', 'ptxprint')]},
    "pdfinish":  {"py": "python/scripts/pdfinish", "datas": [('python/lib/ptxprint/pdfinish.glade', 'ptxprint')]},
    # The multi-project manager: a program of its own, that runs ptxprint.exe (beside it) for test prints
    "ptxprint-manager": {"py": "python/scripts/ptxprint-manager",
                         "datas": [('python/lib/ptxprint/ptxprint-manager.png', 'ptxprint')],
                         "hiddenimports": hiddenimports,
                         "icon": "icon/ptxprint-manager.ico"}
}
tcolls = []
for k, v in jobs.items():
    s = v.pop('py')
    jobicon = v.pop('icon', None)
    a = Analysis([s],
             pathex = ['python/lib'],
             binaries = binaries,
             hookspath = [os.path.abspath("pyinstallerhooks")],
             runtime_hooks = [],
             excludes = excludes,
             hooksconfig = hooksconfig,
             win_no_prefer_redirects = False,
             win_private_assemblies = False,
             noarchive = False,
             **v)
    pz = PYZ(a.pure, a.zipped_data)
    e = EXE(pz, a.scripts, [],
          exclude_binaries=True,
          name = k,
          debug = False,
          bootloader_ignore_signals = False,
          strip = False,
          upx = False,
          onefile = False,
          upx_exclude = ['tcl'],
          runtime_tmpdir = None,
          contents_directory = '.',
          windowed=True,
          console = False,
          **({"icon": jobicon} if jobicon else {}))
    a.binaries = stripbinaries(a.binaries, f'xetex/bin/{bindir}')
    tcolls.append((e, a))

a1 = Analysis(['python/scripts/ptxprint'],
            pathex =   ['python/lib'],
            binaries = binaries,
            datas = datas,
                # The registry tends not to get included
            hiddenimports = hiddenimports,
            runtime_hooks = [],
            hookspath = [os.path.abspath("pyinstallerhooks")],
                # These can drift in from the analysis and we don't want them
            excludes = excludes,
            hooksconfig = hooksconfig,
            win_no_prefer_redirects = False,
            win_private_assemblies = False,
            noarchive = False)

a1.binaries = stripbinaries(a1.binaries, f'xetex/bin/{bindir}')
if sys.platform in ("win32", "cygwin", "darwin"):
    analyses = [a1] + [a for e, a in tcolls]
    gone = prunebinaries(analyses, unwantedbinary)
    print("Left out:", sorted(gone))
    fixloadercache(analyses, gone)
print("Binaries:", a1.binaries)
pyz1 = PYZ(a1.pure, a1.zipped_data)
app_name = 'PTXprint'
exe1 = EXE(pyz1,
          a1.scripts,
          [],
          exclude_binaries=True,
          name=f"{app_name}-app" if sys.platform == "darwin" else app_name,
          debug = False,
          bootloader_ignore_signals = False,
          strip = False,
          upx = False,
          onefile = False,
          upx_exclude = ['tcl'],
          runtime_tmpdir = None,
          contents_directory = '.',
          windowed=True,
          console = False,
          icon="icon/Google-Noto-Emoji-Objects-62859-open-book.ico")

# one has to do an analysis and exe for every application (what a pain)
colls = [[exe1, a1.binaries, a1.zipfiles, a1.datas]] + [[e, a.binaries, a.zipfiles, a.datas] for e, a in tcolls]
allcolls = sum(colls, [])

# Then bring all the bits together here for the final build
coll = COLLECT(*allcolls,
               strip=False,
               upx=True,
               upx_exclude=['tcl'],
               name=app_name)

if sys.platform in ("win32", "cygwin"):
    srcdir = MSYS2 / "share"
    for a in ('fontconfig', 'glib-2.0', 'gtksourceview-3.0', 'themes'):
        shutil.copytree(f"{srcdir}/{a}", f"dist/ptxprint/share/{a}", dirs_exist_ok=True)
    # Only the translations of the libraries the program shows text from (not binutils, glade, ...)
    for lang in os.listdir(f"{srcdir}/locale"):
        for domain in ("gtk30", "glib20", "gtksourceview-3.0", "gdk-pixbuf"):
            mo = f"{srcdir}/locale/{lang}/LC_MESSAGES/{domain}.mo"
            if os.path.exists(mo):
                os.makedirs(f"dist/ptxprint/share/locale/{lang}/LC_MESSAGES", exist_ok=True)
                shutil.copy2(mo, f"dist/ptxprint/share/locale/{lang}/LC_MESSAGES")
    add_manual(os.path.join(DISTPATH, app_name, f"{app_name}.exe"), os.path.join(DISTPATH, app_name))
    innosetup_path_raw = os.getenv("INNOSETUP_PATH", "C:/Program Files (x86)/Inno Setup 6")
    innosetup_path = Path(innosetup_path_raw.strip('"'))
    print(repr(innosetup_path), innosetup_path.exists(), innosetup_path.is_file())
    run([innosetup_path / "ISCC.exe", "InnoSetupPTXprint.iss"])

elif sys.platform == "darwin":
    app = BUNDLE(coll,
                name=f"{app_name}.app",
                icon='icon/Google-Noto-Emoji-Objects-62859-open-book.ico',
                bundle_identifier=f"org.sil.{app_name}",
                info_plist={
                    'NSPrincipalClass':'NSApplication',
                    'NSAppleScriptEnabled':False,
                    'CFBundleExecutable':f"{app_name}-app"
                })
    add_manual(os.path.join(DISTPATH, app_name, f"{app_name}-app"), os.path.join(DISTPATH, f"{app_name}.app"))

    dmg_staging = create_dmg_staging(app_name)
    if not os.environ.get("SKIP_CODESIGN") == "1":
        code_sign(app_name, dmg_staging)
    dmg_path = create_dmg(app_name, version, dmg_staging)
    if not os.environ.get("SKIP_NOTARIZE") == "1":
        notarize(dmg_path)
    shutil.rmtree(dmg_staging)

    # Generate download_info file
    for old in glob('*.download_info', root_dir=DISTPATH):
        os.remove(os.path.join(DISTPATH, old))
    with open(f"{dmg_path}.download_info", "wt") as outf:
        outf.write(f'''
            {{
                "description": "PTXprint macOS dmg"
                "date": "{datetime.date.today().isoformat()}",
                "version": "{version!s}",
                "category": "installer",
                "architecture": "{platform.machine()}",
                "platform": "mac",
                "type": "dmg",
                "name": "PTXPrint",
                "size": "{os.stat(dmg_path).st_size!s}"
                "file": "{app_name}_{version!s}.dmg",
            }}
        ''')
    print(f"Created download_info file: {dmg_path}.download_info")
