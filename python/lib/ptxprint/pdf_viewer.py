import gi, os, datetime, ctypes, math, gc
gi.require_version("Gtk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gtk, Poppler, GdkPixbuf, Gdk, GLib, Pango
import cairo, re, time, sys, json
import numpy as np
from cairo import ImageSurface, Context
from colorsys import rgb_to_hsv, hsv_to_rgb
from ptxprint.version import VersionStr
from ptxprint.utils import _, f2s, uiLangCode, coltoonemax, getcaller, \
    cleanParatextRef, sendRefToParatext, startfile, refKey
from ptxprint.gtkutils import background_msg, pump_gtk
from ptxprint.piclist import Piclist
from ptxprint.gtkpiclist import PicList
from ptxprint.parlocs import Paragraphs, ParInfo, FigInfo
from ptxprint.xdv.spacing_oddities import SpacingOddities
from pathlib import Path
from shutil import copy2
from typing import Optional
from threading import Timer
from types import SimpleNamespace
import logging

# These libs are for Windows-only functionality to make 
# Paratext+Logos scroll to a Book ch:vs reference
if sys.platform.startswith("win"):
    import winreg
    import ctypes
    from ctypes import wintypes
    
logger = logging.getLogger(__name__)

reset  = {'para': _("Paragraph"), 'col': _("Column"), 'page': _("Page"), 'sprd': _("Spread"), 'doc': _("End of Book")}
frame  = {'col': _("Column"), 'span': _("Span"), 'page': _("Page"), 'full': _("Full")}  # 'cut': _("Cutout"), 
mirror = {'': _("Never"), 'both': _("Always"), 'odd': _("If on odd page"), 'even': _("If on even page")}
vpos   = {'t': _("Top"), '-': _("Center"), 'b': _("Bottom"), 'h': _("Before Verse"), 'p': _("After Paragraph"), 'c': _("Cutout"), 'B': _("Below Notes")}
hpos   = {'l': _("Left"), 'c': _("Center"), 'r': _("Right"), 'i': _("Inner"), 'o': _("Outer"), '-': _("Unspecified")}

rev_reset  = {v:k for k, v in reset.items()}
rev_frame  = {v:k for k, v in frame.items()}
rev_mirror = {v:k for k, v in mirror.items()}
rev_vpos   = {v:k for k, v in vpos.items()}
rev_hpos   = {v:k for k, v in hpos.items()}

dsplyOpts = {'col':  ('tbhpc', 'lrio-'), 
             'span': ('tbB',''),
             'page': ('t-b','lcrio-'),
             'full': ('t-b','lcrio-')    }

mstr = {
    'sstm':       _("SpeedSlice"),  # Not yet ™
    'yesminus':   _("Yes! Shrink -1 line"),
    'tryminus':   _("Try Shrink -1 line"),
    'plusline':   _("Expand +1 line"),
    'rp':         _("Reset Adjustments"),
    'shrnkboth':  _("Shrink Both"),
    'expandboth': _("Expand Both"),
    'st':         _("Shrink Text"),
    'et':         _("Expand Text"),
    'es':         _("Edit Style"),
    'ecs':        _("Edit Caption Style"),
    'j2pt':       _("Jump to Ref in Paratext"),
    'z2f':        _("Zoom to Fit"),
    'ancrdat':    _("Anchored at:"),
    'ianf':       _("Image Anchor Not Found"),
    'cnganc':     _("Change Anchor Ref"),
    'frmsz':      _("Frame Size"),
    'vpos':       _("Vertical Position"),
    'hpos':       _("Horizontal Position"),
    'mirror':     _("Mirror Picture"),
    'shrinkpic':  _("Shrink by 1 line"),
    'growpic':    _("Grow by 1 line"),
    'shwdtl':     _("Show Details..."),
    'custom':     _("Custom"),
    'smshrinkpara': _("Shrink Paragraph"),
    'smshrinkcol':  _("Shrink Column"),
    'smshrinkpage': _("Shrink Page"),
    'smgrowpara':   _("Grow Paragraph"),
    'smgrowcol':    _("Grow Column"),
    'smgrowpage':   _("Grow Page"),
    'classic':      _("Classic Adjustments"),
    'smartfirst':   _("Smart Shrink/Grow: Analyse First…"),
}

def mm_pts(n):
    return n * 72.27 / 25.4

def render_page_image(page, zoomlevel, pnum, annotatefns):
    width, height = page.get_size()
    width, height = int(width * zoomlevel), int(height * zoomlevel)
    buf = bytearray(width * height * 4)
    render_page(page, zoomlevel, buf, pnum, annotatefns)
    return arrayImage(buf, width, height)

def render_page(page, zoomlevel, imarray, pnum, annotatefns):
    # Get page size, applying zoom factor
    width, height = page.get_size()
    width, height = width * zoomlevel, height * zoomlevel

    surface = ImageSurface.create_for_data(memoryview(imarray), cairo.FORMAT_ARGB32, int(width), int(height))
    context = Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    context.scale(zoomlevel, zoomlevel)
    page.render(context)
    for f in annotatefns:
        f(page, pnum, context, zoomlevel)

def arrayImage(imarray, width, height):
    stride = cairo.Format.ARGB32.stride_for_width(width)
    if sys.byteorder == "little":       # vs "big"
        # a pixbuf assumes data comes as uint32s (or uint24s) not byte arrays.
        # cairo stores data in effect in big endian order
        # using new_from_bytes() makes no difference
        myarray = np.frombuffer(imarray, dtype=np.uint8)
        myarray = myarray.reshape(-1, 4)
        myarray[:, [0, 2]] = myarray[:, [2, 0]]
    pixbuf = GdkPixbuf.Pixbuf.new_from_data(
        bytes(imarray),
        GdkPixbuf.Colorspace.RGB,
        True,
        8,
        width, height, stride)
    return Gtk.Image.new_from_pixbuf(pixbuf)


class PDFViewer:
    boxcodes = {v: i for i, v in enumerate("""content cover diff manual""".split())}
    boxnames = ["bx_previewPDF", "bx_previewCover", "bx_previewDiff", "bx_previewManual"]

    _methods = """onBookViewClicked onPdfAdjOverlayChanged onPdfParaBoxesChanged
                  onPdfAnalysisChanged onPrintItClicked onZoomLevelChanged onSeekPage2fill
                  onNavigatePageClicked onPgNumChanged onEditingPgNum onSavePDFasClicked
                  onAnchorKeyRelease onOpenItClicked showRulesClicked showGridClicked
                  showRulesOrGridClicked onZoomFitClicked onAnchorFocusOut
                  set_preview_pages onHistoryClicked
               """.split()

    def __init__(self, model, nbook, tv):
        self.model = model
        self.model.register(self, self._methods)
        self.nbook = nbook
        self.lastpage = 0
        nbook.connect("notify::page", self.onPageChanged)
        self.viewers = []
        for k in self.boxnames:
            w = model.builder.get_object(k)
            if k == "bx_previewPDF":
                self.viewers.append(PDFContentViewer(model, w, tv))
            elif k == "bx_previewManual":
                self.viewers.append(PDFFileViewer(model, w, tv=model.builder.get_object("tv_manualContents")))
            else:
                self.viewers.append(PDFFileViewer(model, w))
        self.hide_unused()

    def _currview(self):
        curr = self.nbook.get_current_page()
        return self.viewers[curr]

    def __getattr__(self, name):
        """ Anything else is the current viewer's, or else the main (content) viewer's """
        views = self.__dict__.get('viewers', None)
        if not views or 'nbook' not in self.__dict__:     # still being set up
            raise AttributeError(name)
        v = self._currview()
        if hasattr(v, name):
            return getattr(v, name)
        if hasattr(views[0], name):
            return getattr(views[0], name)
        raise AttributeError(f"{type(self).__name__} has no {name}")

    def set(self, name, val):
        v = self._currview()
        # print(f"viewer page={self.nbook.get_current_page()}: {name}={val}")
        if hasattr(v, name):
            setattr(v, name, val)
        elif hasattr(self.views[0], name):
            setattr(self.views[0], name, val)
        else:
            raise AttributeError(f"No attribute {name} setting to {val}")

    def onTabChange(self, p):
        # called before the page is changed
        self.lastpage = self.nbook.get_current_page()
        
    def selectTab(self, name):
        i = self.boxcodes.get(name, None)
        if i is not None and i < len(self.viewers) and self.viewers[i] is not None:
            self.nbook.set_current_page(i)

    def onPageChanged(self, widget, pspec):
        # called after the page is changed
        p = self.nbook.get_current_page()
        page = self.viewers[p].current_page        # t_pgNum is read as a folio, not a page index
        if page is not None:
            self.model.set("t_pgNum", str(page), mod=False)
        z = self.viewers[p].zoomLevel
        self.model.set("s_pdfZoomLevel", str(z*100), mod=False)
        self.model.set_preview_pages(self.numpages, _("Pages:"))
        self.viewers[p].updatePageNavigation()
        self.viewers[p].updateHistoryButtons()

    def onmaximized(self):
        c = self.nbook.get_current_page()
        for i,p in enumerate(self.viewers):
            p.set_zoom_fit_to_screen(c==i)

    def loadnshow(self, fname, tab=None, extras={}, **kw):
        fbits = os.path.splitext(fname) if fname is not None else None
        if tab is None:
            for i, a in enumerate(("{}{}", "{}_cover{}", "{}_diff{}")):
                if fbits is not None:
                    fpath = a.format(*fbits)
                v = self.nbook.get_nth_page(i)
                if fbits is not None and os.path.exists(fpath):
                    self.viewers[i].loadnshow(fpath, i==self.nbook.get_current_page(), **kw)
                    v.show()
                    self.nbook.set_current_page(0)
                else:
                    v.hide()
            for k, v in sorted(extras.items()):
                if k == ' Original':
                    continue
                n = k.strip()
                if n not in self.boxcodes:
                    i = len(self.boxcodes)
                    self.boxcodes[n] = i
                    self.boxnames.append("bx_preview{}".format(n))
                    if i >= self.nbook.get_n_pages():
                        b = Gtk.Box()
                        b.set_halign(Gtk.Align.CENTER)
                        b.set_valign(Gtk.Align.CENTER)
                        b.set_hexpand(True)
                        b.set_vexpand(True)
                        sc = Gtk.ScrolledWindow()
                        sc.set_shadow_type(Gtk.ShadowType.IN)
                        sc.set_propagate_natural_height(True)
                        sc.get_style_context().add_class("graybox")
                        sc.add_with_viewport(b)
                        tab = Gtk.Label(n)
                        tab.set_angle(270)
                        self.viewers.append(PDFFileViewer(self.model, b, alloc=self.nbook.get_nth_page(0).get_allocation()))
                        self.nbook.append_page(sc, tab)
                else:
                    i = self.boxcodes[n]
                self.viewers[i].loadnshow(v, i==self.nbook.get_current_page(), **kw)
                t = self.nbook.get_nth_page(i)
                t.show()
        elif fname is not None and os.path.exists(fname):
            i = self.boxcodes[tab]
            v = self.nbook.get_nth_page(i)
            self.viewers[i].loadnshow(fname, i==self.nbook.get_current_page(), **kw)
            v.show()
            self.nbook.set_current_page(i)
        self.hide_unused()
        p = self.nbook.get_current_page()
        if p < len(self.viewers) and self.viewers[p] is not None:
            self.viewers[p].updatePageNavigation()

    def hide_unused(self):
        for i in range(1, self.nbook.get_n_pages()):
            if i >= len(self.viewers) or self.viewers[i].document is None:
                v = self.nbook.get_nth_page(i)
                v.hide()

    def clear(self, widget=None, view=None, remove=False):
        if view is None:
            viewIDs = range(len(self.viewers))
        else:
            viewIDs = [self.boxcodes.get(view, None)]
        for i in viewIDs:
            if i is None:
                continue
            v = self.viewers[i]
            if v is not None:
                v.clear(widget=widget)
                if remove:
                    t = self.nbook.get_nth_page(i)
                    t.hide()
        gc.collect()

    def settingsChanged(self):
        self.viewers[0].settingsChanged()

    def set_preview_pages(self, npages, units=None):
        if units:
            self.model.builder.get_object("l_pdfPgsSprds").set_label(units)
        lpcount = self.model.builder.get_object("l_pdfPgCount")
        if npages is None:
            lpcount.set_label("")
        else:
            pgmin, pgmax, pgnum = self.minmaxnumpages()
            if npages < pgnum:
                lpcount.set_label(f"{str(npages)}")  # Default to total pages
            elif pgmin < 1:
                lpcount.set_label(f"({str(abs(pgmin))})+{str(pgmax)}")
            else:
                lpcount.set_label(f"{str(pgmax)}")

    def onBookViewClicked(self, widget):
        """ Book view (spreads) only applies to the main PDF: redraw it at once, fitted to the window """
        v = self.viewers[0]
        if v.document is None or v.current_index is None:
            return
        v.spread_mode = self.model.get("c_bkView", False)      # the fit depends on it
        oldzoom = v.zoomLevel
        v.set_zoom_fit_to_screen(self._currview() is v)
        if v.zoomLevel == oldzoom:          # set_zoom only redraws when the zoom changes
            v.show_pdf(v.current_index)

    def onPdfAdjOverlayChanged(self, widget):
        self.setShowAdjOverlay(self.model.get("c_pdfadjoverlay"))
        
    def onPdfParaBoxesChanged(self, widget):
        self.setShowParaBoxes(self.model.get("c_pdfparabounds"))

    def onPdfAnalysisChanged(self, widget):
        self.setShowAnalysis(self.model.get("c_layoutAnalysis"), float(self.model.get("s_spaceEms", 3.0)))
        
    def onPrintItClicked(self, widget):
        self.print_document()

    def onZoomLevelChanged(self, widget):
        if self.model.loadingConfig:
            return
        adj_zl = max(10, min(int(float(self.model.get("s_pdfZoomLevel", 100))), 800))
        spin = self.model.builder.get_object("s_pdfZoomLevel")
        if spin is not None:
            step = max(10, int(adj_zl / 100 + 0.5) * 10)
            spin.get_adjustment().set_step_increment(step)
        self.set_zoom(adj_zl / 100, scrolled=True, setz=False)
            
    def onZoomFitClicked(self, btn):
        self.set_zoom_fit_to_screen(True)

    def onSeekPage2fill(self, btn):
        direction = Gtk.Buildable.get_name(btn).split("_")[-1]
        self.seekUFpage(direction)

    def onNavigatePageClicked(self, btn):
        if self.model.loadingConfig:
            return
        n = Gtk.Buildable.get_name(btn)
        x = n.split("_")[-1]
        self.set_page(x)

    def onHistoryClicked(self, btn):
        """ The Back / Forward buttons and the lists of places beside them, for the current tab """
        v = self._currview()
        what = Gtk.Buildable.get_name(btn).split("_")[-1]
        if what == "back":
            v.goBack()
        elif what == "forward":
            v.goForward()
        else:
            v.showHistoryMenu(btn, what == "backlist")

    def onPgNumChanged(self, widget, *args):
        if widget is None:
            widget = self.model.builder.get_object("t_pgNum")
        txt = widget.get_text().strip()
        if not txt:
            return False

        try:
            typedPg = int(txt)
        except ValueError:
            return False

        # cancel previous delayed jump
        if getattr(self, "_pgNumTimerId", None):
            GLib.source_remove(self._pgNumTimerId)
            self._pgNumTimerId = None

        self._pgNumTimerId = GLib.timeout_add(300, self._jumpToTypedPgNum, typedPg)
        return False

    def onEditingPgNum(self, widget, *args):
        txt = widget.get_text().strip()
        if not txt:
            return False
        try:
            typedPg = int(txt)
        except ValueError:
            return False
        if getattr(self, "_pgNumTimerId", None):
            GLib.source_remove(self._pgNumTimerId)
            self._pgNumTimerId = None
        return self._jumpToTypedPgNum(typedPg)

    def _jumpToTypedPgNum(self, typedPg):
        self._pgNumTimerId = None
        if self.document is None:
            return False
        typedPg = self.closestpnum(typedPg)
        if self.parlocs is not None:
            cpage = self.parlocs.pnums.get(typedPg, typedPg)
        else:
            cpage = typedPg
        cpage = max(1, min(int(cpage), int(self.numpages or 1)))
        self.show_pdf(cpage)
        return False

    def onSavePDFasClicked(self, btn): # Move me to pdf_viewer!
        srcpath = getattr(self,  "fname", None)
        if srcpath is None:
            self.model.doStatus(_("No PDF is currently open to save"), warning=True)
            return
        dialog = Gtk.FileChooserDialog(
            title="Save PDF As...",
            parent = self.nbook.get_toplevel(),
            action=Gtk.FileChooserAction.SAVE,
            buttons=(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                     Gtk.STOCK_SAVE,Gtk.ResponseType.OK))
        dialog.set_current_folder(self.model.userconfig.get('init', 'saveasfolder', fallback=os.path.expanduser("~")))
        dialog.set_current_name(os.path.basename(srcpath))
        pdf_filter = Gtk.FileFilter()
        pdf_filter.set_name("PDF files")
        pdf_filter.add_mime_type("application/pdf")
        dialog.add_filter(pdf_filter)
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            new_file_path = dialog.get_filename()
            if not new_file_path.lower().endswith('.pdf'):
                new_file_path += '.pdf'
            try:
                pdffilepath = os.path.join(self.model.project.printPath(None), srcpath)
                copy2(pdffilepath, new_file_path)
                self.model.doStatus(_("PDF saved as: ") + new_file_path)
                self.model.userconfig.set('init', 'saveasfolder', os.path.dirname(new_file_path).replace("\\", "/"))
            except Exception as e:
                self.model.doError(_("Error saving PDF: ") + str(e), 
                    secondary=_("Unable to save the PDF in the new location:") + "\n" + new_file_path)
                self.model.doStatus(_("Error saving PDF: ") + new_file_path, warning=True)
        dialog.destroy()
      
    def onAnchorKeyRelease(self, btn, *a):
        self.model.builder.get_object("btn_anc_ok").set_sensitive(False) 
        curpos = self.model.builder.get_object("t_newAnchor").get_position() 
        msg = ""
        anc = re.sub(':', '.', self.model.get("t_newAnchor"))
        pattern = r"(^[123A-Z]{3})([LRA-G]?)*\s((\d+)\.(\d+)(-\d+)*|k\.\S+)$"  # includes possibility if GLO k.keywordinglossary
        match = re.match(pattern, anc)
        if not match:
            msg = _("Invalid Anchor; use format: JHN 3.16")
        else:
            self.model.set("t_newAnchor", anc, mod=False)
            self.model.builder.get_object("t_newAnchor").set_position(curpos) 
            piciter = self.model.picListView.find_row(anc)
            if piciter is not None:
                msg = _("There is a picture at that verse.{}Choose a different verse as anchor.").format("\n")
            else:
                self.model.builder.get_object("btn_anc_ok").set_sensitive(True)
            self.anchorKeypressed = True
        self.model.builder.get_object("l_newAnchorMsg").set_text(msg)

    def onAnchorFocusOut(self, btn, *a):
        self.anchorKeypressed = False

    def onOpenItClicked(self, btn):
        startfile(self.fname)

    def showRulesClicked(self, btn):
        v = self.model.get("c_gridLines")
        self.set('showguides', v)
        self.show_pdf()

    def showGridClicked(self, btn):
        v = self.model.get("c_gridGraph")
        self.set('showgrid', v)
        self.show_pdf()

    def showRulesOrGridClicked(self, btn):
        if self.model.loadingConfig:
            return
        if self.model.get('c_updatePDF', False):
            self.model.onOK(None)

def hasTop(dest):
    """ Whether a destination says how far down its page it is (dest.change_top is not reliable) """
    return dest.type in (Poppler.DestType.XYZ, Poppler.DestType.FITH, Poppler.DestType.FITBH)


def linkInfo(mapping):
    """ ((x1, y1, x2, y2), ("uri", address) or ("dest", destination)) for a Poppler link mapping, or None.
        Plain copies: a mapping's action is freed with the page's list of mappings. """
    a, action = mapping.area, mapping.action
    if action.type == Poppler.ActionType.URI:
        return ((a.x1, a.y1, a.x2, a.y2), ("uri", action.uri.uri))
    if action.type == Poppler.ActionType.GOTO_DEST and action.goto_dest.dest is not None:
        d = action.goto_dest.dest
        return ((a.x1, a.y1, a.x2, a.y2), ("dest", SimpleNamespace(type=d.type, named_dest=d.named_dest,
                                                                     page_num=d.page_num, top=d.top)))
    return None


class PDFFileViewer:
    def __init__(self, model, widget, alloc=None, tv=None): # widget is bx_previewPDF (which will have 2x .hbox L/R pages inside it); tv shows the PDF's contents
        self.hbox = widget
        self.model = model      # a view/gtkview
        self.sw = widget.get_parent()
        self.sw.add_events(Gdk.EventMask.SCROLL_MASK)
        self.sw.connect("button-press-event", self.on_button_press)
        self.sw.connect("button-release-event", self.on_button_release)
        self.sw.connect("motion-notify-event", self.on_mouse_motion)
        self.sw.connect("scroll-event", self.on_scroll_parent_event)
        # Also connect to the GtkScrolledWindow itself — the gray border area can belong
        # to its GdkWindow rather than the Viewport's, so the Viewport handler may never fire.
        real_sw = self.sw.get_parent()
        if isinstance(real_sw, Gtk.ScrolledWindow):
            real_sw.add_events(Gdk.EventMask.SCROLL_MASK)
            real_sw.connect("scroll-event", self.on_scroll_parent_event)
        
        self.swh = self.sw.get_hadjustment()
        self.swv = self.sw.get_vadjustment()
        self.numpages = 0
        self.document = None
        self.fname = None
        self.current_page = None    # current folio page number
        self.current_index = None   # current pdf page index starts at 1
        self.zoomLevel = 1.0        # Initial zoom level is 100%
        self.old_zoom = 1.0
        self.spread_mode = False    # self.model.get("c_bkView", False)
        self.psize = (0, 0)
        self.piczoom = 85
        self.rtl_mode = False
        self.widget = None
        self.timer = None
        self.is_dragging = False
        self.linkCache = {}         # page index -> the page's Poppler link mappings
        self.history = []           # places (page index, scroll, zoom, height) to go back to after following links
        self.future = []            # places to go forward to again, after going back
        self.outline = None         # [(page index, -height on page, title)] of the PDF's bookmarks, in reading order
        self.arrived = None         # the place a link or the history last went to
        self.onLink = False         # the pointer is over a link (and shows a hand)
        self.toctv = tv
        self.cr = Gtk.CellRendererText()
        if tv is not None:
            tv.append_column(Gtk.TreeViewColumn("Title", self.cr, text=0))
            tv.set_activate_on_single_click(True)      # one click on a contents line goes there
            tv.connect("row-activated", self.pickToc)

        # Enable focus and event handling
        self.hbox.set_can_focus(True)
        self.hbox.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)

        # Connect keyboard events
        self.hbox.connect("key-press-event", self.on_key_press_event)
        self.hbox.connect("scroll-event", self.on_scroll_event)
        self.hbox.set_can_focus(True)  # Ensure the widget can receive keyboard focus
        if alloc is not None:
            self.sw.set_allocation(alloc)
            self.hbox.set_allocation(alloc)

    def create_boxes(self, num):
        boxes = self.hbox.get_children()
        if len(boxes) == num:
            return
        elif len(boxes) > num:
            for c in boxes[num:]:
                self.hbox.remove(c)
        elif len(boxes) < num:
            while len(boxes) < num: 
                event_box = Gtk.EventBox()
                event_box.set_events(Gdk.EventMask.SCROLL_MASK |
                                     Gdk.EventMask.BUTTON_PRESS_MASK |
                                     Gdk.EventMask.BUTTON_RELEASE_MASK |
                                     Gdk.EventMask.POINTER_MOTION_MASK)
                
                event_box.connect("scroll-event", self.on_scroll_event)
                event_box.connect("button-release-event", self.on_button_release)
                event_box.connect("motion-notify-event", self.on_page_motion)
                # always in order: get_spread() already puts an RTL spread's pages right to left
                self.hbox.pack_start(event_box, False, False, 1)
                boxes.append(event_box)

    def update_boxes(self, images, index=0):
        self.hbox.hide()
        children = self.hbox.get_children()
        for i,c in enumerate(children):
            if i >= len(images):
                break
            im = images[i]
            for oldim in c.get_children():     # only 1 child (in theory)
                oldim.destroy()                # removes from parent
            c.add(im)
            im.show()
            c.show()
        self.hbox.show()
        self.hbox.grab_focus()

    def load_pdf(self, pdf_path, **kw):
        if pdf_path is not None and os.path.exists(pdf_path):
            logger.debug(f"Loading pdf: {pdf_path}")
            file_uri = Path(pdf_path).as_uri()
            try:
                self.document = Poppler.Document.new_from_file(file_uri, None)
                self.numpages = self.document.get_n_pages()
            except Exception as e:
                self.model.doStatus(_("Error opening PDF: {}").format(e), warning=True)
                self.document = None
                return False
            self.linkCache = {}
            self.outline = None
            if self.toctv is not None:
                self.toctv.set_model(self.load_toc(self.document, self.toctv))
            self.hbox.show()
        else:
            self.hbox.hide()
        return True

    def show_pdf(self, cpage=None, rtl=False, setpnum=True):
        """ cpage is a index (1 based) """
        if self.document is None:
            self.clear()
            return
        if cpage is None:
            cpage = self.current_index or 1
        page = cpage
        images = []
        pg = None
        if 1 <= cpage <= self.numpages:
            self.create_boxes(1)
            pg = self.document.get_page(cpage-1)
            if pg is not None:
                self.psize = pg.get_size()
                images.append(render_page_image(pg, self.zoomLevel, cpage, []))

        self.current_page = page
        self.current_index = cpage
        if setpnum and str(page) != self.model.get("t_pgNum"):
            self.model.set("t_pgNum", str(page), mod=False)
        self.update_boxes(images)
        self.updatePageNavigation()
        return pg

    def loadnshow(self, fname, iscurrent, rtl=False, widget=None, page=None, hook=None, **kw):
        self.rtl_mode = rtl
        if fname is None:
            fname = self.fname
        else:
            self.fname = fname
        if fname is None:
            return False
        if not self.load_pdf(fname, **kw):
            return False
        if hook is not None:
            if not hook(self):
                return False
        self.show_pdf(rtl=rtl)
        pdft = os.stat(fname).st_mtime
        mod_time = datetime.datetime.fromtimestamp(pdft)
        formatted_time = mod_time.strftime("   %d-%b %H:%M")
        if widget is None:
            widget = self.widget
        self.widget = widget
        # if widget is not None:
        #    widget.set_title(_("PDF Preview {}").format(VersionStr) + "   " + os.path.basename(self.fname) + formatted_time)
        if iscurrent:
            self.model.set_preview_pages(self.numpages, _("Pages:"))
        self.widget.show_all()
        self.set_zoom_fit_to_screen(iscurrent)
        self.updatePageNavigation()
        return True

    def clear(self, widget=None):
        self.create_boxes(0)
        self.document = None
        if widget is not None:
            widget.set_title(_("PDF Preview {}").format(VersionStr))

    def minmaxnumpages(self):
        rmin = 0
        rmax = self.document.get_n_pages() if self.document else 0
        return (rmin, rmax, rmax)

    def getpnum(self, n=1, d=1):
        return n

    def closestpnum(self, pg):
        return pg

    def seekUFpage(self, direction):
        pass

    def set_zoom(self, zoomLevel, scrolled=False, setz=True):
        if math.fabs(zoomLevel - self.zoomLevel) < 0.01:
            return
        if setz and self.model.get("s_pdfZoomLevel") != str(int(zoomLevel * 100)):
            self.zoomLevel = zoomLevel
            self.model.set("s_pdfZoomLevel", str(int(zoomLevel * 100)), mod=False)
        self.old_zoom = self.zoomLevel
        self.zoomLevel = zoomLevel
        width, height = self.psize
        width, height = int(width * self.zoomLevel), int(height * self.zoomLevel)

        children = self.hbox.get_children()
        if not len(children):
            return self.show_pdf()

        if scrolled:
            images = []
            for i,c in enumerate(children):
                im = c.get_children()[0]
                pbuf = im.get_pixbuf()
                np = pbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
                nim = Gtk.Image.new_from_pixbuf(np)
                images.append(nim)
            self.update_boxes(images)

        def redraw():
            self.show_pdf()
            self.timer = None

        if self.timer is not None:
            GLib.source_remove(self.timer)
        if scrolled:
            self.timer = GLib.timeout_add(300, redraw)
        else:
            self.show_pdf()

    def _scroll_zoom_direction(self, event):
        """Return (zoom_in, zoom_out) booleans from a scroll event, handling both
        discrete (UP/DOWN) and smooth (trackpad/precise wheel) directions."""
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _, dx, dy = event.get_scroll_deltas()
            return dy < 0, dy > 0
        return (event.direction == Gdk.ScrollDirection.UP,
                event.direction == Gdk.ScrollDirection.DOWN)

    def on_scroll_parent_event(self, widget, event):
        ctrl_pressed = event.state & Gdk.ModifierType.CONTROL_MASK
        if ctrl_pressed:
            zoom_in, zoom_out = self._scroll_zoom_direction(event)
            if zoom_in or zoom_out:
                hbox_width = self.hbox.get_allocated_width()
                posn = 1 if (self.spread_mode and event.x > hbox_width / 2) else 0
                self.zoom_at_point(event.x, event.y, posn, zoom_in)
            return True
        fit_zoom = self.get_fit_zoom()
        if fit_zoom is not None and self.zoomLevel >= fit_zoom * 1.1:
            return False  # zoomed in enough — let ScrolledWindow pan naturally
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _, _, z = event.get_scroll_deltas()
            if z < 0:
                self.set_page(self.swap4rtl("previous"))
            elif z > 0:
                self.set_page(self.swap4rtl("next"))
        elif event.direction == Gdk.ScrollDirection.UP:
            self.set_page(self.swap4rtl("previous"))
        elif event.direction == Gdk.ScrollDirection.DOWN:
            self.set_page(self.swap4rtl("next"))
        return True

    def on_scroll_event(self, widget, event):
        ctrl_pressed = event.state & Gdk.ModifierType.CONTROL_MASK

        if ctrl_pressed:
            zoom_in, zoom_out = self._scroll_zoom_direction(event)
            mouse_x, mouse_y = event.x, event.y
            posn = self.widgetPosition(widget)
            if posn < 0:
                posn = 1 if (self.spread_mode and mouse_x > self.hbox.get_allocated_width() / 2) else 0
            if zoom_in or zoom_out:
                self.zoom_at_point(mouse_x, mouse_y, posn, zoom_in)
            return True

        fit_zoom = self.get_fit_zoom()
        if fit_zoom is not None and self.zoomLevel >= fit_zoom * 1.1:
            return False  # zoomed in enough — let ScrolledWindow scroll naturally
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _, _, z = event.get_scroll_deltas()
            if z < 0:
                self.set_page(self.swap4rtl("previous"))
            elif z > 0:
                self.set_page(self.swap4rtl("next"))
        elif event.direction == Gdk.ScrollDirection.UP:
            self.set_page(self.swap4rtl("previous"))
        elif event.direction == Gdk.ScrollDirection.DOWN:
            self.set_page(self.swap4rtl("next"))
        return True

    def widgetPosition(self, widget):
        children = self.hbox.get_children()
        for index, child in enumerate(children):
            if child == widget:
                return index  # Return the position (index) of the widget
        return -1  # If widget is not found, return -1

    def zoom_at_point(self, mouse_x, mouse_y, posn, zoom_in):
        self.old_zoom = self.zoomLevel
        zoomLevel = (min(self.zoomLevel * 1.1, 8.0) if zoom_in else max(self.zoomLevel * 0.9, 0.3))
        scale_factor = zoomLevel / self.old_zoom

        self.set_zoom(zoomLevel, scrolled=True)
        scrolled_window = self.hbox.get_parent()
        h_adjustment = scrolled_window.get_hadjustment()
        v_adjustment = scrolled_window.get_vadjustment()
        h_value = h_adjustment.get_value() if h_adjustment else 0
        v_value = v_adjustment.get_value() if v_adjustment else 0

        hbox_width  = self.hbox.get_allocated_width()
        page_width  = hbox_width / 2 if self.spread_mode else hbox_width
        page_offset = (posn * page_width)
        
        new_h_value = (scale_factor - 1) * (mouse_x + page_offset) + h_value 
        new_v_value = (scale_factor - 1) *  mouse_y                + v_value
        h_adjustment.set_upper(h_adjustment.get_upper() * scale_factor)
        v_adjustment.set_upper(v_adjustment.get_upper() * scale_factor)
        h_adjustment.set_value(new_h_value)
        v_adjustment.set_value(new_v_value)

        # Redraw the canvas with the updated zoom level

    # Handle keyboard shortcuts for navigation
    def on_key_press_event(self, widget, event):
        keyval = event.keyval
        state = event.state
        # Check if Control key is pressed
        ctrl = (state & Gdk.ModifierType.CONTROL_MASK)

        alt = (state & Gdk.ModifierType.MOD1_MASK)
        if (alt and keyval == Gdk.KEY_Left) or keyval == Gdk.KEY_BackSpace:  # back to where a link was followed from
            self.goBack()
            return True
        if alt and keyval == Gdk.KEY_Right:     # forward again
            self.goForward()
            return True
        if ctrl and keyval == Gdk.KEY_Home:  # Ctrl+Home (Go to first page)
            self.set_page(self.swap4rtl("first"))
            return True
        elif ctrl and keyval == Gdk.KEY_End:  # Ctrl+End (Go to last page)
            self.set_page(self.swap4rtl("last"))
            return True
        elif keyval == Gdk.KEY_Page_Down:  # Page Down (Next page/spread)
            self.set_page(self.swap4rtl("next"))
            return True
        elif keyval == Gdk.KEY_Page_Up:  # Page Up (Previous page/spread)
            self.set_page(self.swap4rtl("previous"))
            return True
        elif ctrl and keyval in {Gdk.KEY_equal, Gdk.KEY_plus}:  # Ctrl+Plus (Zoom In)
            self.on_zoom_in(widget)
            return True
        elif ctrl and keyval in {Gdk.KEY_minus, Gdk.KEY_underscore}:  # Ctrl+Minus (Zoom Out)
            self.on_zoom_out(widget)
            return True
        elif ctrl and keyval == Gdk.KEY_0:  # Ctrl+Zero (Fit to screen)
            self.set_zoom_fit_to_screen(True)
            return True
        elif ctrl and keyval in {Gdk.KEY_F, Gdk.KEY_f}:  # Ctrl+F (Fit to screen)
            self.set_zoom_fit_to_screen(True)
            self.show_pdf()  # Redraw the current page
            return True
        elif keyval == Gdk.KEY_Right:  # Right arrow (RTL-aware: decreases page in RTL layouts)
            self.set_page("next")
            return True
        elif keyval == Gdk.KEY_Left:  # Left arrow (RTL-aware: increases page in RTL layouts)
            self.set_page("previous")
            return True
            
    def updatePageNavigation(self):
        """Update button sensitivity and tooltips dynamically based on the current index."""
        is_rtl = self.rtl_mode and uiLangCode(self.model.lang, ['ar_SA']) is None
        pg = self.current_index or 1
        num_pages = self.numpages

        # Enable or disable navigation buttons based on position
        if is_rtl:
            self.model.builder.get_object("btn_page_first").set_sensitive(pg < num_pages)
            self.model.builder.get_object("btn_page_previous").set_sensitive(pg < num_pages)
            self.model.builder.get_object("btn_page_last").set_sensitive(pg > 1)
            self.model.builder.get_object("btn_page_next").set_sensitive(pg > 1)
        else:
            self.model.builder.get_object("btn_page_first").set_sensitive(pg > 1)
            self.model.builder.get_object("btn_page_previous").set_sensitive(pg > 1)
            self.model.builder.get_object("btn_page_last").set_sensitive(pg < num_pages)
            self.model.builder.get_object("btn_page_next").set_sensitive(pg < num_pages)

        seekPrevBtn = self.model.builder.get_object("btn_seekPage2fill_previous")
        seekNextBtn = self.model.builder.get_object("btn_seekPage2fill_next")
        seekPrevBtn.set_sensitive(False)
        seekNextBtn.set_sensitive(False)

    def on_button_press(self, widget, event):
        if event.button == 2:
            self.is_dragging = True
            self.mouse_start_x = event.x_root
            self.mouse_start_y = event.y_root
            return True
        return False

    def on_mouse_motion(self, widget, event):
        if self.is_dragging:
            mh = (self.mouse_start_x - event.x_root)
            mv = (self.mouse_start_y - event.y_root)
            self.mouse_start_x = event.x_root
            self.mouse_start_y = event.y_root
            self.swh.set_value(self.swh.get_value() + mh)
            self.swv.set_value(self.swv.get_value() + mv)
            return True

    def on_button_release(self, widget, event):
        # This handles the release of the middle-mouse button for panning
        if event.button == 2: # middle click
            self.is_dragging = False
            return True
        if self.followLinkAt(widget, event):
            return True
        return False

    def show_context_menu(self, widget, event):
        pass

    def _add_toctree(self, tocts, toci, parent):
        action = toci.get_action()
        if action.type != Poppler.ActionType.GOTO_DEST:
            return
        title = action.any.title
        dest = action.goto_dest.dest
        if dest.type == Poppler.DestType.NAMED:
            dest = self.document.find_dest(dest.named_dest)
        pnum = dest.page_num
        parent = tocts.append(parent, [title, pnum, dest.top if hasTop(dest) else -1.])
        toci = toci.get_child()
        havei = toci is not None
        while havei:
            self._add_toctree(tocts, toci, parent)
            havei = toci.next()

    def load_toc(self, document, treeview):
        ''' Table of Contents: [name:str, pagenum:int, height on the page:float (-1 if not known)] '''
        res = Gtk.TreeStore(str, int, float)
        indexi = None
        if document is not None:
            try:
                indexi = Poppler.IndexIter.new(document)
            except TypeError:
                return res
        if indexi is not None:
            havei = True
            while havei:
                self._add_toctree(res, indexi, None)
                havei = indexi.next()

        # Expand nodes conditionally based on top-level count
        num_top_level_nodes = self._count_top_level_nodes(res)
        if num_top_level_nodes == 1:
            self._expand_all_nodes(treeview, res)

        return res

    def _count_top_level_nodes(self, treestore):
        """Counts only the top-level nodes in the TreeStore."""
        count = 0
        iter = treestore.get_iter_first()  # Start with the first top-level node
        while iter is not None:
            count += 1
            iter = treestore.iter_next(iter)  # Move to the next top-level node
        return count

    def _expand_all_nodes(self, treeview, treestore):
        def expand_later():
            def expand_recursive(model, path, iter, data):
                treeview.expand_row(path, False)
            treestore.foreach(expand_recursive, None)
            return False

        GLib.idle_add(expand_later)
    
    def pickToc(self, tv, path, col):
        """ Goes to a contents entry, its heading at the top, as following a link does """
        row = tv.get_model()[path]
        pnum, top = row[1], row[2]
        self.history.append(self.place())
        self.future = []
        scroll = max(0, (self.psize[1] - top) * self.zoomLevel - 20) if top >= 0 else 0
        self.goTo((pnum, scroll, self.zoomLevel, top if top >= 0 else None))

    # Links: a plain left click on a link follows it; Alt+Left or Backspace goes back

    def pageForWidget(self, widget):
        """ The page index (1 based) shown in widget, one of the page boxes """
        return self.current_index

    def linkAt(self, widget, event):
        """ The link (see linkInfo) under the mouse in widget (a page box), or None """
        if self.document is None or widget not in self.hbox.get_children():
            return None
        pnum = self.pageForWidget(widget)
        if not pnum or pnum > self.numpages:
            return None
        links = self.linkCache.get(pnum)
        if links is None:
            links = self.linkCache[pnum] = [l for l in map(linkInfo, self.document.get_page(pnum - 1).get_link_mapping()) if l]
        x = event.x / self.zoomLevel
        y = self.psize[1] - event.y / self.zoomLevel     # link areas count up from the foot of the page
        for (x1, y1, x2, y2), link in links:
            if min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
                return link
        return None

    def followLinkAt(self, widget, event):
        """ Follows the link under a plain left click. Returns whether there was one. """
        mods = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.MOD1_MASK
        if event.button != 1 or event.state & mods:
            return False
        link = self.linkAt(widget, event)
        return link is not None and self.followLink(link)

    def followLink(self, link):
        """ Goes to a link's destination (see linkInfo): a place in this PDF, or a web page in the browser """
        kind, dest = link
        if kind == "uri":
            try:
                Gtk.show_uri_on_window(None, dest, Gdk.CURRENT_TIME)
            except GLib.Error as e:
                self.model.doStatus(_("Could not open {}: {}").format(dest, e), warning=True)
            return True
        if dest is not None and dest.type == Poppler.DestType.NAMED:
            dest = self.document.find_dest(dest.named_dest)
        return self.gotoDest(dest)

    def gotoNamedDest(self, name):
        """ Goes to a named destination (an anchor) in this PDF, as a link to it does. Returns whether it is there. """
        if self.document is None:
            return False
        return self.gotoDest(self.document.find_dest(name))

    def gotoDest(self, dest):
        """ Goes to a place in this PDF (a Poppler.Dest), remembering where we were for Back """
        if dest is None or not 0 < dest.page_num <= self.numpages:
            return False
        if self.current_index is not None:
            self.history.append(self.place())
        self.future = []
        top = max(0, (self.psize[1] - dest.top) * self.zoomLevel - 20) if hasTop(dest) else 0
        self.goTo((dest.page_num, top, self.zoomLevel, dest.top if hasTop(dest) else None))
        return True

    def place(self):
        """ Where we are: (page index, vertical scroll, zoom, height on the page or None). The height is
            known exactly after following a link; otherwise it is worked out from the scroll. """
        if self.arrived is not None and self.arrived[:3] == (self.current_index, self.swv.get_value(), self.zoomLevel):
            return self.arrived
        return (self.current_index, self.swv.get_value(), self.zoomLevel, None)

    def goTo(self, place):
        """ Shows a place, scrolled to where it was, once the page has its size """
        pnum, top = place[:2]
        self.show_pdf(pnum)
        self.arrived = place
        def settle():       # the scroll GTK allows (a short view can't scroll); here is still that place
            self.swv.set_value(min(top, max(0, self.swv.get_upper() - self.swv.get_page_size())))
            self.arrived = (place[0], self.swv.get_value()) + tuple(place[2:])
            return False
        GLib.idle_add(settle)
        self.updateHistoryButtons()

    def goBack(self, steps=1):
        """ Returns to where a link was followed from, steps links ago """
        if len(self.history) < steps:
            return False
        self.future.append(self.place())
        for _ in range(steps - 1):
            self.future.append(self.history.pop())
        self.goTo(self.history.pop())
        return True

    def goForward(self, steps=1):
        """ Goes forward again, steps places, after going back """
        if len(self.future) < steps:
            return False
        self.history.append(self.place())
        for _ in range(steps - 1):
            self.history.append(self.future.pop())
        self.goTo(self.future.pop())
        return True

    def placeLabel(self, place):
        """ How a place is named in the history lists: the bookmark it is in (the last one at or above
            the top of the view), and its page number """
        pnum, scroll, zoom, height = place
        if self.outline is None:
            self.outline = []
            def walk(it):
                while True:
                    a = it.get_action()
                    if a.type == Poppler.ActionType.GOTO_DEST:
                        d = a.goto_dest.dest
                        if d is not None and d.type == Poppler.DestType.NAMED:
                            d = self.document.find_dest(d.named_dest)
                        if d is not None:
                            self.outline.append((d.page_num, -d.top if hasTop(d) else 0, a.any.title))
                    child = it.get_child()
                    if child is not None:
                        walk(child)
                    if not it.next():
                        break
            it = Poppler.IndexIter.new(self.document) if self.document is not None else None
            if it is not None:
                walk(it)
            self.outline.sort(key=lambda x: x[:2])     # stable: at one height, the last bookmark wins
        page = self.document.get_page(pnum - 1) if self.document is not None and 0 < pnum <= self.numpages else None
        height = page.get_size()[1] if page is not None else 0
        if place[3] is None:     # where the view's top was, give or take where a link puts its place
            viewtop = -(height - (scroll + 20) / zoom)
        else:
            viewtop = -place[3]
        title = None
        for p, y, t in self.outline:
            if (p, y) > (pnum, viewtop):
                break
            title = t
        folio = (page.props.label if page is not None else None) or str(pnum)
        return _("{} · p. {}").format(title, folio) if title else _("Page {}").format(folio)

    def showHistoryMenu(self, btn, back):
        """ The places Back (or Forward) can go to, nearest first; choosing one goes straight there """
        places = list(reversed(self.history if back else self.future))[:15]
        if not places:
            return
        menu = Gtk.Menu()
        for i, place in enumerate(places):
            item = Gtk.MenuItem(label=self.placeLabel(place))
            item.connect("activate", lambda w, n=i + 1: self.goBack(n) if back else self.goForward(n))
            menu.append(item)
        menu.show_all()
        menu.popup_at_widget(btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def updateHistoryButtons(self):
        """ Back and Forward (and their lists) are only usable when there is somewhere to go """
        for name, places, tip, tipTo in (
                ("back", self.history, _("Go back in the clicked link history"), _("Go back in the clicked link history, to {}")),
                ("forward", self.future, _("Go forward in the clicked link history"), _("Go forward in the clicked link history, to {}"))):
            for b in ("btn_history_" + name, "btn_history_" + name + "list"):
                w = self.model.builder.get_object(b)
                if w is not None:
                    w.set_sensitive(bool(places))
            w = self.model.builder.get_object("btn_history_" + name)
            if w is not None:
                w.set_tooltip_text(tipTo.format(self.placeLabel(places[-1])) if places else tip)

    def on_page_motion(self, widget, event):
        """ Shows a pointing hand over links """
        onLink = self.linkAt(widget, event) is not None
        if onLink != self.onLink and widget.get_window() is not None:
            self.onLink = onLink
            cursor = Gdk.Cursor.new_from_name(widget.get_display(), "pointer") if onLink else None
            widget.get_window().set_cursor(cursor)
        return False

    # Zoom functionality
    def on_zoom_in(self, widget):
        if self.zoomLevel < 2.0:
            zoomLevel = (1.2 * self.zoomLevel)  # Increase zoom by 20% of current level
        elif self.zoomLevel < 5.0:
            zoomLevel = (1.5 * self.zoomLevel)  # Increase zoom by 50% of current level
        elif self.zoomLevel < 8.0:
            zoomLevel = min(self.zoomLevel * 2, 8.0)  # Double zoom, cap at 8.0
        else:
            zoomLevel = 8.0  # Ensure max zoom is 8.0
        self.set_zoom(zoomLevel)

    def on_reset_zoom(self, widget):
        self.set_zoom(1.0)

    def on_zoom_out(self, widget):
        min_zoom = 0.3  # Set a minimum zoom level of 30%
        if self.zoomLevel > 5.0:
            zoomLevel = max(self.zoomLevel / 2, 5.0)  # Halve zoom, cap at 5.0
        elif self.zoomLevel > 2.0:
            zoomLevel = (0.5 * self.zoomLevel)  # Decrease zoom by 50% of current level
        elif self.zoomLevel > min_zoom:
            zoomLevel = (0.8 * self.zoomLevel)  # Decrease zoom by 20% of current level
            if self.zoomLevel < min_zoom:
                zoomLevel = min_zoom  # Prevent going below 0.3
        else:
            zoomLevel = min_zoom  # Ensure minimum zoom is 0.3
        self.set_zoom(zoomLevel)

    def on_window_size_allocate(self, widget, allocation):
        if self.current_page is None:
            return
        self.set_zoom_fit_to_screen(False)

    def get_fit_zoom(self):
        if not hasattr(self, "document") or self.document is None or self.current_page is None:
            return None
        try:
            page = self.document.get_page(self.current_page - 1)
            page_width, page_height = page.get_size()
        except (AttributeError, Exception):
            return None
        if page_width < 10 or page_height < 10:
            return None
        parent_widget = self.hbox.get_parent()
        if parent_widget is not None:
            alloc = parent_widget.get_allocation()
            scale_x = alloc.width / (page_width * (2 if self.spread_mode else 1))
            scale_y = alloc.height / page_height
            return min(scale_x, scale_y)
        return None

    def set_zoom_fit_to_screen(self, iscurrent):
        fit = self.get_fit_zoom()
        if fit is not None:
            self.set_zoom(fit, setz=iscurrent)

    def fitWhenSized(self):
        """ Fits the page to the window once the view has its real size. A tab that has just been shown
            (or a window just opened) has not been laid out yet, so fitting at once uses a stale size. """
        view = self.hbox.get_parent()
        if view is None:
            return
        if getattr(self, "fitHandler", None) is not None:
            view.disconnect(self.fitHandler)
        def onSized(w, alloc):
            if alloc.width <= 1 or alloc.height <= 1:   # not laid out yet: wait for the next one
                return
            w.disconnect(self.fitHandler)
            self.fitHandler = None
            GLib.idle_add(lambda: self.set_zoom_fit_to_screen(True) and False)    # not while being laid out
        self.fitHandler = view.connect("size-allocate", onSized)
        view.queue_resize()

    def set_page(self, action):
        if self.current_index is None or not self.numpages:
            return
        pg = min(self.current_index, self.numpages)
        increment = 1
        if self.spread_mode:
            # spreads are (1), (2, 3), (4, 5)... by page index (not folio): step from the start of this one
            pg = min(self.get_spread(pg))
            increment = 2 if pg > 1 else 1
        try:
            if action == self.swap4rtl("first"):
                pg = 1
            elif action == self.swap4rtl("last"):
                pg = self.numpages
            elif action == self.swap4rtl("next"):
                pg = min(pg + increment, self.numpages)
            elif action == self.swap4rtl("previous"):
                pg = max(pg - 2, 1) if self.spread_mode else max(pg - 1, 1)
            else:
                logger.error(f"Unknown action: {action}")
                return
        except IndexError:
            pg = 1
        logger.debug(f"page {pg=} {self.current_page=}")
        self.show_pdf(pg)
    
    def swap4rtl(self, action):
        # Only swap the buttons for RTL if we're NOT in Arabic UI mode
        if (self.rtl_mode or False) and uiLangCode(self.model.lang, ['ar_SA']) is None:
            if action == _('first'):
                return _('last')
            elif action == _('last'):
                return _('first')
            elif action == _('next'):
                return _('previous')
            elif action == _('previous'):
                return _('next')
            else:
                return action
        else:
            return action

    def print_document(self, fitToPage=False):
        if not hasattr(self, 'document') or self.document is None:
            return
        self.fitToPage = fitToPage
        print_op = Gtk.PrintOperation()
        if self.model.userconfig.has_section('printer'):
            settings = print_op.get_print_settings()
            if settings is not None and settings.get("printer") == self.model.userconfig.get("printer", "printer"):
                for k, v in self.model.userconfig.items('printer'):
                    settings.set(k, v)
                print_op.set_print_settings(settings)
        print_op.set_n_pages(self.numpages)
        print_op.connect("draw_page", self.on_draw_page)

        try:
            result = print_op.run(Gtk.PrintOperationAction.PRINT_DIALOG, None)
        except Exception as e:
            self.model.doStatus(_("An error occurred while printing: {}").format(e), warning=True)
            return
        if result == Gtk.PrintOperationResult.APPLY:
            self.model.doStatus(_("Print job sent to printer."))
            if not self.model.userconfig.has_section("printer"):
                self.model.userconfig.add_section("printer")
            settings = print_op.get_print_settings()
            settings.foreach(self._saveSetting)
        else:
            self.model.doStatus(_("Print job canceled or failed."), warning=True)

    def on_draw_page(self, operation, context, page_number):
        if not getattr(self, 'document', None):
            return

        pdf_page = self.document.get_page(page_number)
        if pdf_page is None:
            return

        cairo_context = context.get_cairo_context()
        cairo_context.save()
        cairo_context.set_source_rgb(1, 1, 1)
        cairo_context.paint()

        pdf_width, pdf_height = pdf_page.get_size()
        paper_width = context.get_width()
        paper_height = context.get_height()

        dpi_x = context.get_dpi_x()
        dpi_y = context.get_dpi_y()
        scale_x = dpi_x / 72  # Convert from PDF points per inch to printer DPI
        scale_y = dpi_y / 72
        scale = min(scale_x, scale_y)

        offset_x = (paper_width - pdf_width * scale) / 2
        offset_y = (paper_height - pdf_height * scale) / 2
        cairo_context.translate(offset_x, offset_y)
        cairo_context.scale(scale, scale)

        pdf_page.render(cairo_context)
        cairo_context.restore()

    def _saveSetting(self, key, value):
        self.model.userconfig.set('printer', key, value)


class PDFContentViewer(PDFFileViewer):

    def __init__(self, model, widget, tv): # widget is bx_previewPDF (which will have 2x .hbox L/R pages inside it)
        super().__init__(model, widget, tv=tv)
        self.parlocfile = None
        self.parlocs = None
        self.widget = None
        # self.drag_start_x = None
        # self.drag_start_y = None
        self.adjlist = None
        self.showadjustments = True
        self.showguides = False
        self.showgrid = False
        self.showrects = False # self.model.get("c_pdfadjoverlay", False)
        self.showanalysis = False
        self.spacethreshold = 0
        self.charthreshold = 0
        self.ufCurrIndex = 0
        self.currpref = None
        self.timer_id = None  # Stores the timer reference
        self.contextMenu = None     # the menu the last right-click opened, and what it was on
        self.contextTarget = None
        self.last_click_time = 0  # Timestamp of the last right-click
        self.linespacing = float(self.model.get("s_linespacing", "12"))
        self.collisionpages = []
        self.spacepages = []
        self.riverpages = []
        self.badglyphpages = []
        # UI extensions loaded from <config>/UIExtensions.json
        self.uiExtensions = []
        self.uiExtensionsLoaded = False
        self.uiExtensionsCfgDir = None
        display = Gdk.Display.get_default()
        screen = display.get_default_screen()
        window = screen.get_root_window()
        scale = window.get_scale_factor()
        logger.debug(f"Window scaling = {scale}")

    def setShowAdjOverlay(self, val):
        self.showadjustments = val
        self.show_pdf()

    def setShowParaBoxes(self, val):
        self.showrects = val
        self.show_pdf()

    def setShowAnalysis(self, val, threshold):
        self.showanalysis = val
        self.spacethreshold = threshold
        if self.showanalysis:
            self.loadnshow(None, True, rtl=self.rtl_mode, page=self.current_page)
        self.show_pdf()

    def settingsChanged(self):
        self.shrinkStep = int(self.model.get('s_shrinktextstep', 2))
        self.expandStep = int(self.model.get('s_expandtextstep', 3))
        self.shrinkLimit = int(self.model.get('s_shrinktextlimit', 90))
        self.expandLimit = int(self.model.get('s_expandtextlimit', 110))
        self.riverparms = {
            'max_v_gap': float(self.model.get("s_rivergap", 0.4)),
            'min_h': float(self.model.get('s_riverminwidth', 0.5)),
            'min_overlap': float(self.model.get('s_riveroverlap', 0.4)),
            'minmax_h': float(self.model.get('s_riverminmaxwidth', 1)),
            'total_width': float(self.model.get("s_riverthreshold", 3)),
        }
        self.spacethreshold = float(self.model.get("s_spaceEms", 3.0))
        self.charthreshold = float(self.model.get("s_charSpaceEms", 0))

    def loadUIExtensions(self, force=False):
        cfgDir = self.model.project.srcPath(self.model.cfgid)
        if not cfgDir:
            return
        if not force and self.uiExtensionsLoaded and self.uiExtensionsCfgDir == cfgDir:
            return

        self.uiExtensionsCfgDir, self.uiExtensionsLoaded, self.uiExtensions = cfgDir, True, []
        extFile = os.path.join(cfgDir, "UIExtensions.json")
        if not os.path.exists(extFile):
            return
        try:
            data = json.load(open(extFile, "r", encoding="utf-8", errors="ignore"))
            if not isinstance(data, list):
                return
            seen = set()
            for e in data:
                if not isinstance(e, dict):
                    continue
                entryId, entryType, menuEntry = e.get("id"), e.get("type"), e.get("menuEntry")
                if not entryId or not entryType or not menuEntry or entryId in seen:
                    continue
                seen.add(entryId)
                self.uiExtensions.append({
                    "id": entryId,
                    "type": entryType,
                    "menuEntry": menuEntry,
                    "tooltip": e.get("tooltip"),
                    "content": e.get("content")
                })
        except Exception as ex:
            logger.warning(f"UIExtensions.json read failed: {extFile}: {ex}")
            self.uiExtensions = []

    def onUITriggerToggled(self, widget, triggerContent, entryId, info, parref, pgindx):
        if self.adjlist is None:
            return
        adjRef = self.parInfoToAdjRef(parref)
        self.adjlist.addTrigger(adjRef, triggerContent, enabled=widget.get_active(), insert=True)
        self.show_pdf()
        self.hitPrint()

    def load_pdf(self, pdf_path, adjlist=None, isdiglot=False, **kw):
        self.settingsChanged()
        self.loadUIExtensions()
        self.adjlist = adjlist
        self.isdiglot = isdiglot
        if pdf_path is None or not os.path.exists(pdf_path):
            self.document = None
            return False

        file_uri = Path(pdf_path).as_uri()
        self.fname = pdf_path
        try:
            self.document = Poppler.Document.new_from_file(file_uri, None)
            self.numpages = self.document.get_n_pages()
        except Exception as e:
            self.model.doStatus(_("Error opening PDF: {}").format(e), warning=True)
            self.document = None
            return False
        self.linkCache = {}         # the new PDF's links and bookmarks are read when first needed
        self.outline = None

        tocts = self.load_toc(self.document, self.toctv)
        self.toctv.set_model(tocts)
        fontR = str(self.model.get('bl_fontR', None)).split("|")[0]
        if fontR:
            font_desc = Pango.FontDescription(fontR + " 12")  # Font name and size
            self.cr.set_property("font-desc", font_desc)
        
        return True

    def _tocOnPage(self, model, it, cpage):
        ''' Returns the sibling entries starting at it that have content on pdf page cpage '''
        res = []
        while it is not None:
            if model[it][1] > cpage:
                break
            nxt = model.iter_next(it)
            if nxt is None or model[nxt][1] >= cpage:
                res.append(it)
            it = nxt
        return res

    def highlightTocBook(self, cpage):
        ''' Select (without activating) the outline entry for the book containing
            pdf page index cpage, or the chapter if that book is expanded '''
        model = self.toctv.get_model()
        if model is None:
            return
        sel = self.toctv.get_selection()
        smodel, siter = sel.get_selected()
        spath = model.get_path(siter) if siter is not None and smodel is model else None

        def pick(cands):
            # Prefer the current selection (or its ancestor) if it is on this page,
            # so a user's choice of e.g. ACT 21 isn't replaced by ACT 22 on the same page
            if spath is not None:
                for c in cands:
                    cpath = model.get_path(c)
                    if spath == cpath or spath.is_descendant(cpath):
                        return c
            return cands[-1] if cands else None

        book = pick(self._tocOnPage(model, model.get_iter_first(), cpage))
        if book is None:
            sel.unselect_all()
            return
        target = book
        bpath = model.get_path(book)
        if self.toctv.row_expanded(bpath):
            chap = pick(self._tocOnPage(model, model.iter_children(book), cpage))
            if chap is not None:
                target = chap
        tpath = model.get_path(target)
        if spath is not None and spath == tpath:
            return
        # select_path() does not emit row-activated, so this doesn't change page
        sel.select_path(tpath)
        self.toctv.scroll_to_cell(tpath, None, False, 0., 0.)

    def show_pdf(self, cpage=None, rtl=False, setpnum=True):
        """ cpage is a index (1 based) """
        if self.document is None:
            self.clear()
            return
        if cpage is None:
            cpage = self.current_index or self.parlocs.pnums.get(1, 1) if self.parlocs is not None else 1
        if not self.numpages:   # e.g. empty/half-written PDF: nothing to render
            return
        cpage = max(1, min(cpage, self.numpages))
        self.spread_mode = self.model.get("c_bkView", False)
        # page = self.parlocs.pnumorder[cpage-1] if self.parlocs is not None and cpage > 0 and cpage <= len(self.parlocs.pnumorder) else cpage 
        if self.parlocs and self.parlocs.pnumorder and 0 < cpage <= len(self.parlocs.pnumorder):
            page = self.parlocs.pnumorder[cpage - 1]
        else:
            page = cpage
        # print(f"{self.parlocs.pnums}")
        # print(f"in show_pdf: {cpage=}   {page=}")
        layerfns = []
        if self.showgrid:
            layerfns.append(self._draw_grid)
        if self.showguides:
            layerfns.append(self._draw_guides)
        if self.showadjustments:        # draw annotations over the rest
            layerfns.append(self.add_hints)
        if self.showrects:
            layerfns.append(self._draw_rectangles)
        if self.showanalysis:
            layerfns.append(self._draw_spaces)
            layerfns.append(self._draw_collisions)
            layerfns.append(self._draw_whitespace_rivers)
            layerfns.append(self._draw_badglyphs)
        
        images = []
        if self.spread_mode:
            spread = self.get_spread(cpage, self.rtl_mode)
            self.create_boxes(len(spread))
            for i in spread:
                if 1 <= i <= self.numpages:
                    pg = self.document.get_page(i-1)
                    if pg is None:
                        continue
                    self.psize = pg.get_size()
                    images.append(render_page_image(pg, self.zoomLevel, i, layerfns))
                    self.parlocs.load_page(self.document, pg, i)
        else:
            self.create_boxes(1)
            pg = self.document.get_page(cpage-1)
            if pg is not None:
                self.psize = pg.get_size()
                images.append(render_page_image(pg, self.zoomLevel, cpage, layerfns))
                self.parlocs.load_page(self.document, pg, cpage)

        self.current_page = page
        self.current_index = cpage
        if setpnum and str(page) != self.model.get("t_pgNum"):
            self.model.set("t_pgNum", str(page), mod=False)
        self.update_boxes(images)
        self.updatePageNavigation()
        self.highlightTocBook(cpage)

    def _get_margins(self, pindex):
        margin = mm_pts(float(self.model.get("s_margins")))
        gutter = mm_pts(float(self.model.get("s_pagegutter"))) if self.model.get("c_pagegutter") else 0.
        left = margin
        right = margin
        if self.model.get("c_pagegutter"):
            pnum = self.parlocs.pnumorder[pindex-1] if self.parlocs is not None \
                        and pindex <= len(self.parlocs.pnumorder) else pindex

            flip = self.rtl_mode  # Reverse logic if RTL mode is enabled
            if self.model.get("c_outerGutter") == ((pnum & 1 == 0) == flip):
                right += gutter
            else:
                left += gutter
        return (left, right)

    def parInfoToAdjRef(self, parInfo):
        ref = getattr(parInfo, "ref", "") or ""
        parnum = getattr(parInfo, "parnum", 1) or 1
        return f"{ref}[{parnum}]" if parnum > 1 else ref
    
    def _hasCropMargin(self):
        """ Whether the typeset pages have the 36pt crop mark margin. As in texmodel, they only
            do when printing 1-up: for 2-up etc. the crop marks are added to the sheet later. """
        if not self.model.get("c_cropmarks"):
            return False
        try:
            return int(float(self.model.get("fcb_pagesPerSpread") or 1)) < 2
        except (TypeError, ValueError):
            return True

    def _draw_guides(self, page, pindex, context, zoomlevel):
        def drawline(x, y, width, height, col):
            context.set_source_rgba(col[0], col[1], col[2], 1)
            context.rectangle(x, y, width, height)
            context.fill()

        haveCrop = self._hasCropMargin()
        pwidth, pheight = page.get_size()
        (marginmms, topmarginmms, bottommarginmms, headerpos, footerpos, rulerpos,
                headerlabel, footerlabel, hfontsizemms) = self.model.getMargins()
        texttop = mm_pts(float(self.model.get("s_topmargin"))) + (36 if haveCrop else 0)
        hdrbot = float(self.model.get("s_headerposition"))
        ftrtop = float(self.model.get("s_footerposition"))
        textbot = mm_pts(float(self.model.get("s_bottommargin"))) + (36 if haveCrop else 0)
        lineheight = float(self.model.get("s_linespacing")) * 72 / 72.27
        textsize = float(self.model.get("s_fontsize"))
        colgutterwidth = mm_pts(float(self.model.get("s_colgutterfactor")))
        minorcol = (0.68, 0.85, 0.68)
        majorcol = (0.8, 0.6, 0.6)
        left, right = self._get_margins(pindex)
        innerheight = pheight - texttop - textbot
        if haveCrop:
            left += 36
            right += 36

        # header
        drawline(left, mm_pts(headerpos) + (36 if haveCrop else 0), pwidth - right - left, 0.5, minorcol)
        drawline(left, mm_pts(headerpos) + mm_pts(hfontsizemms) + (36 if haveCrop else 0), pwidth - right - left, 0.5, minorcol)
        drawline(0, texttop - 0.4, pwidth, 0.8, majorcol)       # main top margin
        tstop = pheight - textbot
        tstart = texttop
        while tstart < tstop:
            tstart += lineheight
            drawline(0, tstart, pwidth, 0.5, minorcol)          # text base lines
        # footer
        drawline(0, pheight - textbot, pwidth, 0.8, majorcol)   # main bottom margin
        drawline(left, pheight - textbot + ftrtop, pwidth - right - left, 0.5, minorcol)
        drawline(left, pheight - textbot + ftrtop + textsize, pwidth - right - left, 0.5, minorcol)

        # vertical lines
        drawline(left - 0.4, 0, 0.8, pheight, majorcol)         # left margin
        drawline(pwidth - right - 0.4, 0, 0.8, pheight, majorcol)       # right margin

        if self.model.get("c_doublecolumn"):
            centre = 0.5 * (left + pwidth - right)
            drawline(centre - 0.4, 0, 0.8, pheight, majorcol)   # centre line
            gap = colgutterwidth * 0.5
            if self.model.get("r_xrpos") == "centre":
                gap += (float(self.model.get("s_centreColWidth")) + float(self.model.get("s_xrGutterWidth"))) * 0.5
            lgap = rgap = gap
            if self.model.get("c_marginalverses"):
                cshift = float(self.model.get("s_columnShift"))
                mode = self.model.get("fcb_marginVrsPosn")
                if mode == "left" or mode == "inner":
                    rgap += cshift
                if mode == "left" or mode == "outer":
                    drawline(left + cshift - 0.25, texttop, 0.5, innerheight, minorcol)     # extra margin verses
                if mode == "right" or mode == "inner":
                    lgap += cshift
                if mode == "right" or mode == "outer":
                    drawline(pwidth - right - 0.25, texttop, 0.5, innerheight, minorcol)    # extra margin verses
            drawline(centre - lgap - 0.25, texttop, 0.5, innerheight, minorcol)     # left of centre mini margin
            drawline(centre + rgap - 0.25, texttop, 0.5, innerheight, minorcol)     # right of centre mini margin

    def _draw_grid(self, page, pnum, context, zoomlevel):
        def drawline(x, y, width, height, col):
            context.set_source_rgba(col[0], col[1], col[2], 1)
            context.rectangle(x, y, width, height)
            context.fill()

        haveCrop = self._hasCropMargin()
        pwidth, pheight = page.get_size()
        units = self.model.get("fcb_gridUnits")
        minordivs = int(self.model.get("s_gridMinorDivisions"))
        edge = self.model.get("fcb_gridOffset")
        majorcol = coltoonemax(self.model.get("col_gridMajor"))
        majorthick = float(self.model.get("s_gridMajorThick"))
        minorcol = coltoonemax(self.model.get("col_gridMinor"))
        minorthick = float(self.model.get("s_gridMinorThick"))
        texttop = mm_pts(float(self.model.get("s_topmargin"))) + (36 if haveCrop else 0)
        textbot = mm_pts(float(self.model.get("s_bottommargin"))) + (36 if haveCrop else 0)
        (left, right) = self._get_margins(pnum)
        if haveCrop:
            left += 36
            right += 36

        if edge == "page":
            jobs = [((0,0), (pwidth, pheight))]
        elif edge == "text":
            jobs = [((left, texttop), (pwidth - right, pheight - textbot))]
        elif edge == "margin":
            jobs = [((0, 0), (pwidth, texttop))]
            jobs.append(((0, pheight - textbot), (pwidth, pheight))) 
            jobs.append(((0, texttop), (left, pheight - textbot))) 
            jobs.append(((pwidth - right, texttop), (pwidth, pheight - textbot))) 
        # now we can do multiple jobs for bits outside the margins
        for j in jobs:
            major = 72.27 if units == "in" else mm_pts(10)
            minor = major / minordivs
            # horizontals
            start = j[0][1]     # y
            while start < j[1][1]:
                nextv = min(start + major, j[1][1])
                if start > j[0][1]:
                    drawline(j[0][0], start, j[1][0] - j[0][0], majorthick, majorcol)
                v = start + minor
                while v < nextv:
                    drawline(j[0][0], v, j[1][0] - j[0][0], minorthick, minorcol)
                    v += minor
                start += major
            # verticals
            start = j[0][0]
            while start < j[1][0]:
                nextv = min(start + major, j[1][0])
                if start > j[0][0]:
                    drawline(start, j[0][1], majorthick, j[1][1] - j[0][1], majorcol)
                v = start + minor
                while v < nextv:
                    drawline(v, j[0][1], minorthick, j[1][1] - j[0][1], minorcol)
                    v += minor
                start += major

    def _draw_rectangles(self, page, pnum, context, zoomlevel):
        def make_rect(r, width, col=(0.2, 0.2, 0.8, 0.4)):
            context.set_source_rgba(*col)
            context.rectangle(r.xstart, self.psize[1] - r.ystart, r.xend - r.xstart, r.ystart - r.yend)
            context.set_line_width(width)
            context.stroke()
        for p, r in self.parlocs.getParas(pnum):
            make_rect(r, 1)

    def _draw_spaces(self, page, pnum, context, zoomlevel):
        def make_rect(x, y, width, col=(0.2, 0.7, 0.8, 0.5), height=6):
            context.set_source_rgba(*col)
            context.rectangle(x, y - height, width, height)
            context.fill()
        threshold = self.spacethreshold
        if threshold == 0:
            if not hasattr(self, 'badspaces'):
                self.badspaces = self.parlocs.getnbadspaces()
            if len(self.badspaces):
                self.model.set("s_spaceEms", self.badspaces[0].widthem)
            for s in self.badspaces:
                if s.pnum == pnum:
                    make_rect(*s.pos, s.width)
        else:
            for s in self.parlocs.getbadspaces(pnum, threshold, self.charthreshold if self.model.get('c_letterSpacing', False) else 0.):
                make_rect(*s.pos, s.width)

    def _draw_collisions(self, page, pnum, context, zoomlevel):
        def make_rect(r, col=(1.0, 0, 0.2, 0.6)):
            context.set_source_rgba(*col)
            context.rectangle(*r)
            context.fill()
        for c in self.parlocs.getcollisions(pnum):
            make_rect(c)
            
    def _draw_whitespace_rivers(self, page, pnum, context, zoomlevel):
        def make_rect(r, col=(1, 1, 0.1, 0.4)):
            context.set_source_rgba(*col)
            context.rectangle(*r)
            context.fill()
            
        for r in self.parlocs.getrivers(pnum, **self.riverparms):
            for s in r.spaces:
                make_rect(s)

    def _draw_badglyphs(self, page, pnum, context, zoomlevel):
        def make_rect(r, col=(0.7, 0.25, 0.85, 0.6)):
            context.set_source_rgba(*col)
            context.rectangle(*r)
            context.fill()
        for r in self.parlocs.getbadglyphs(pnum):
            make_rect([r.xmin, r.ymin, r.xmax-r.xmin, r.ymax-r.ymin])

    # incomplete code calling for major refactor for cairo drawing
    def add_hints(self, pdfpage, page, context, zoomlevel):
        """ page is a page index"""
        def make_dashed(context, col, r, width, length):
            red, green, blue = hsv_to_rgb(*col)
            context.set_source_rgba(red, green, blue, 0.4)
            s = self.psize[1] - r.ystart
            e = self.psize[1] - r.yend
            if length < 0:
                s -= length
                length = -length
            y = s
            x = r.xstart if width >= 0 else r.xend + width
            while y < e:
                l = length if y + length < e else e - y
                context.rectangle(x, y, abs(width), l)
                context.fill()
                logger.log(7, f"dash({x}, {y}, {abs(width)}, {l}) @ ({red}, {green}, {blue})")
                y += 2 * length
            
        def make_rect(context, col, r, width):
            red, green, blue = hsv_to_rgb(*col)
            context.set_source_rgba(red, green, blue, 0.4)
            context.rectangle((r.xstart if width >= 0 else r.xend + width),
                              (self.psize[1] - r.ystart), abs(width), (r.ystart - r.yend))
            logger.log(7, f"rect({r.xstart if width >= 0 else r.xend + width}, {self.psize[1] -r.ystart}, {abs(width)}, {r.ystart - r.yend}) @ ({red}, {green}, {blue})")
            context.fill()
        bk = None
        for p, r in self.parlocs.getParas(page):
            if not isinstance(p, ParInfo):
                continue
            # print(f"{p.ref=}[{getattr(p, 'parnum', '')}]")
            nbk = getattr(p, "ref", bk or "")[:3].upper()
            if not len(nbk):
                continue
            if nbk != bk:
                adjlist = self.model.get_adjlist(nbk, gtk=Gtk)
                bk = nbk
            parnum = getattr(p, 'parnum', 0) or 0
            parnum = "["+str(parnum)+"]" if parnum > 1 else ""            
            ref = getattr(p, 'ref', (bk or "") + "0.0") + parnum
            info = adjlist.getinfo(ref)
            if not info:
                continue
            col = None
            s = info[0]
            sv = int(re.sub(r"^[+-]*", "", s))  # num lines
            sv = -sv if "-" in s else sv
            # right is grow, left is shrink
            # lines = blue, orange = text
            blue = (173 / 255., 1., 1.)
            orange = (0., 1., 1.)
            lwidth = sv * -3
            twidth = 100 - info[1]
            lh = 2 * p.baseline / 3.
            if sv < 0:      # compress (lhs)
                if info[1] < 100:       # both compress
                    make_dashed(context, blue, r, lwidth, lh)  # dashed for lines
                    make_dashed(context, orange, r, twidth, -lh)  # dashed for text
                else:
                    make_rect(context, blue, r, lwidth)
                    if info[1] > 100:
                        make_rect(context, orange, r, twidth)
            elif sv > 0:    # expand (rhs)
                if info[1] > 100:       # both expand
                    make_dashed(context, blue, r, lwidth, lh)
                    make_dashed(context, orange, r, twidth, -lh)
                else:
                    make_rect(context, blue, r, lwidth)
                    if info[1] < 100:
                        make_rect(context, orange, r, twidth)
            elif info[1] != 100:
                make_rect(context, orange, r, twidth)

    def loadnshow(self, fname, iscurrent, rtl=False, adjlist=None, parlocs=None, widget=None, page=None, isdiglot=False, **kw):
        def plocs(self):
            self.load_parlocs(self.parlocfile, rtl=rtl)
            if page is not None and self.parlocs is not None and page in self.parlocs.pnums:
                self.current_page = page
                self.current_index = self.parlocs.pnums[page]
            return True
        if parlocs is None:
            parlocs = self.parlocfile
        if parlocs is not None:
            self.parlocfile = parlocs
        if not super().loadnshow(fname, iscurrent, rtl=rtl, page=page, parlocs=parlocs, widget=widget, isdiglot=isdiglot, hook=plocs, **kw):
            return False
        if fname is None:
            fname = self.fname
        if fname is None:
            return False
        pdft = os.stat(fname).st_mtime
        mod_time = datetime.datetime.fromtimestamp(pdft)
        formatted_time = mod_time.strftime("   %d-%b %H:%M")
        if widget is not None:
            widget.set_title(_("PDF Preview {}").format(VersionStr) + "   " + os.path.basename(self.fname) + formatted_time)
        if iscurrent:
            self.model.set_preview_pages(self.numpages, _("Pages:"))
        return True

    def clear(self, widget=None):
        super().clear(widget=widget)
        m = self.toctv.get_model()
        if m:
            m.clear()
        self.model.set_preview_pages(None)

    def load_parlocs(self, fname, rtl=False):
        self.parlocs = Paragraphs()
        res = None
        try:
            large_pdf = self.fname is not None and os.path.getsize(self.fname) > 2 * 1024 * 1024
            res = self.parlocs.readParlocs(fname, rtl=rtl, gui=large_pdf, parent=self.hbox)
            if res:
                res = self.parlocs.load_dests(self.document)
                self.parlocs.measure_spaces()
            elif res is False:
                # Cancelled part way: discard the partial page info, otherwise the page
                # count and page navigation are limited to the pages read so far.
                self.parlocs.clear()
                self.parlocs.readParlocs(None)
        except (IndexError,):
            self.parlocs.clear()
            self.parlocs.readParlocs(None)
        finally:
            dlg = getattr(self.parlocs, '_parloc_dlg', None)
            if dlg is not None:
                dlg.response(Gtk.ResponseType.OK)
                self.parlocs._parloc_dlg = None
        if res and self.showanalysis:
            res = self.load_analysis(fname)
        return res

    def load_analysis(self, fname):
        xdvname = fname.replace(".parlocs", ".xdv")
        keepgoing = True
        def dlgresponse(rid):
            nonlocal keepgoing
            if rid == Gtk.ResponseType.CANCEL:
                keepgoing = False
        dlg = background_msg(_("Analysing text. Press Cancel to stop"), dlgresponse, parent=self.hbox)
        try:
            cthreshold = float(self.model.get("s_paddingwidth", 0.5))
            xdvreader = SpacingOddities(xdvname, parent=self.parlocs, collision_threshold=cthreshold,
                                        fontsize=float(self.model.get("s_fontsize", 1)),
                                        outlines=self.model.get("c_collisionPrecise", False))
            i = 0
            for (opcode, data) in xdvreader.parse():
                i += 1
                if not i % 100:
                    pump_gtk()
                    if not keepgoing:
                        return False

            if self.spacethreshold == 0:
                self.badspaces = self.parlocs.getnbadspaces()
                if len(self.badspaces):
                    self.model.set("s_spaceEms", self.badspaces[0].widthem)
            wanted = 7
            self.spacepages, self.collisionpages, self.riverpages, self.badglyphpages = \
                self.parlocs.getstats(wanted, float(self.model.get('s_spaceEms', 4)),
                        float(self.model.get('s_charSpaceEms', 4) if self.model.get('c_letterSpacing', False) else 0.))
        finally:
            if keepgoing:       # (cancelling has closed it already)
                dlg.response(Gtk.ResponseType.OK)     # also if the parsing failed
        return True

    def get_spread(self, page, rtl=False):
        """ page is a page index not folio """
        logger.debug(f"get_spread({page}, {rtl=})")
        if page == 1:
            return (1,)
        if page % 2 == 0:
            page += 1
        if page > int(self.numpages):
            return (int(self.numpages),)
        if rtl:
            return (page, page - 1)
        else:
            return (page - 1, page)

    def seekUFpage(self, direction):
        pages = self.numpages
        if not pages or not self.all_pages:
            return
        pgnum = self.current_index
        try:
            current_pg = self.parlocs.pnumorder[pgnum - 1] if self.parlocs is not None else 1
        except IndexError:
            print(f"Index Error in seekUFpage: {pgnum=} {pages=}")
            current_pg = 1
        if direction == self.swap4rtl('next'):
            next_page = None
            for pg in self.all_pages:
                if pg > current_pg:
                    next_page = pg
                    break
            if next_page:
                self.ufCurrIndex = self.all_pages.index(next_page)
        else:  # 'previous'
            prev_page = None
            for pg in reversed(self.all_pages):
                if pg < current_pg:
                    prev_page = pg
                    break
            if prev_page:
                self.ufCurrIndex = self.all_pages.index(prev_page)
        pg = self.all_pages[self.ufCurrIndex]
        pnum = self.parlocs.pnums.get(pg, pg) if self.parlocs is not None else pg
        self.show_pdf(pnum)
        
    def updatePageNavigation(self):
        super().updatePageNavigation()

        self.all_pages = []
        pg = self.current_index or 1
        pnumpg = self.parlocs.pnumorder[pg - 1] if self.parlocs and pg <= len(self.parlocs.pnumorder) else 1
        is_rtl = self.rtl_mode and uiLangCode(self.model.lang, ['ar_SA']) is None
        num_pages = self.numpages

        seekPrevBtn = self.model.builder.get_object("btn_seekPage2fill_previous")
        seekNextBtn = self.model.builder.get_object("btn_seekPage2fill_next")
        if not self.model.get('c_layoutAnalysis', False):
            ufPages         = self.model.ufPages or []
            collisionPages  = []
            horizWhitespace = []
            vertRivers      = []
            badGlyphs       = []
        else:
            ufPages         = self.model.ufPages or [] if self.model.get('c_findUnbalanced', False) else []
            collisionPages  = self.collisionpages      if self.model.get('c_findCollisions', False) else []
            horizWhitespace = self.spacepages          if self.model.get('c_findWhitespace', False) else []
            vertRivers      = self.riverpages          if self.model.get('c_findRivers',     False) else []
            badGlyphs       = self.badglyphpages       if self.model.get('c_findBadGlyphs',  False) else []

        # Merge lists in order with uniqueness
        for lst in [ufPages, collisionPages, horizWhitespace, vertRivers, badGlyphs]:
            for p in lst:
                if p not in self.all_pages:
                    self.all_pages.append(p)
        self.all_pages = sorted(self.all_pages)
        
        total_count = len(self.all_pages)
        self.model.builder.get_object("bx_seekPage").set_sensitive(total_count > 0)

        for btn in [
            "btn_page_first", "btn_page_previous", "btn_page_next", "btn_page_last",
            "btn_seekPage2fill_previous", "btn_seekPage2fill_next"
        ]:
            action = btn.split("_")[-1]
            o = self.model.builder.get_object(btn)

            if not 'seekPage' in btn:
                # Update navigation tooltips for normal page buttons
                tt = o.get_tooltip_text()
                o.set_tooltip_text(re.sub(action.title(), self.swap4rtl(action).title(), tt))
                continue

            # "Seek" buttons — build multi-color tooltip
            if total_count < 1:
                seekText = _("Locate {} issue page.{}(None identified)").format(self.swap4rtl(action), "\n")
            else:
                curr_pos = 0
                if pnumpg in self.all_pages:
                    curr_pos = self.all_pages.index(pnumpg)

                locatefirstPage = self.all_pages[0]
                locatelastPage  = self.all_pages[-1]

                if is_rtl:  # Fix later to include Arabic UI detection
                    hide_prev = pnumpg >= locatelastPage or pg == num_pages
                    hide_next = pnumpg <= locatefirstPage or pg == 1
                else:
                    hide_prev = pnumpg <= locatefirstPage or pg == 1
                    hide_next = pnumpg >= locatelastPage or pg == num_pages

                seekPrevBtn.set_sensitive(not hide_prev)
                seekNextBtn.set_sensitive(not hide_next)

                window_size = 5  # Show 3 numbers before and after the current one

                # Determine which pages to display
                if total_count <= 12:
                    display_pages = self.all_pages
                    elipsis = ""
                else:
                    start_idx = max(0, curr_pos - window_size)
                    end_idx   = min(total_count, curr_pos + window_size + 1)
                    display_pages = self.all_pages[start_idx:end_idx]
                    elipsis = f" (of {total_count})"
                    if start_idx > 0:
                        display_pages.insert(0, "...")
                    if end_idx < total_count:
                        display_pages.append("...")

                # Color-code pages
                formatted_pages = []
                for p in display_pages:
                    if p == "...":
                        formatted_pages.append("...")
                        continue
                    if p in collisionPages:
                        text = f"<span foreground='red'><b>{p}</b></span>"
                    elif p in horizWhitespace and p in vertRivers:
                        text = f"<span foreground='lightgreen'><b>{p}</b></span>"
                    elif p in horizWhitespace:
                        text = f"<span foreground='lightblue'><b>{p}</b></span>"
                    elif p in vertRivers:
                        text = f"<span foreground='yellow'><b>{p}</b></span>"
                    elif p in badGlyphs:
                        text = f"<span foreground='#A05080'><b>{p}</b></span>"
                    else: # if p in ufPages:
                        text = f"<b>{p}</b>"

                    # Mark current page with <>
                    if p == pnumpg:
                        text = f"&lt;{text}&gt;"

                    formatted_pages.append(text)

                # RTL handling
                if is_rtl or uiLangCode(self.model.lang, ['ar_SA']) is not None:
                    formatted_pages = list(reversed(formatted_pages))

                pgs = "  ".join(formatted_pages)
                seekText = _("Locate {} issue page.").format(self.swap4rtl(action)) + "\n" + pgs + elipsis
            # Use markup so colors are shown
            o.set_tooltip_markup(seekText)

    def minmaxnumpages(self):
        if self.parlocs is None or not len(self.parlocs.pnums):
            return super().minmaxnumpages()
        minPg = min(self.parlocs.pnums)
        last_key = list(self.parlocs.pnums.keys())[-1]
        numpg = len(self.parlocs.pnums)
        return (minPg, last_key, numpg)

    def getpnum(self, n, d):
        if self.parlocs is not None:
            return self.parlocs.pnums.get(self.current_page, d)
        else:
            return n

    def closestpnum(self, pg):
        if self.parlocs is not None:
            available_pnums = self.parlocs.pnums.keys()
            if len(available_pnums) and pg not in available_pnums:
                pg = min(available_pnums, key=lambda p: abs(p - pg))
        return pg

    def pageForWidget(self, widget):
        if self.spread_mode:
            side = self.widgetPosition(widget)      # the boxes are in the order of the spread's pages
            spread = self.get_spread(self.current_index, self.rtl_mode)
            return spread[side] if 0 <= side < len(spread) else spread[0]
        return self.current_index

    def get_parloc(self, widget, event):
        x = event.x / self.zoomLevel
        y = event.y / self.zoomLevel
        pnum = self.pageForWidget(widget)
        p = None
        a = self.hbox.get_allocation()
        self.lastParRect = None

        if self.parlocs is not None:
            p, r, a = self.parlocs.findPos(pnum, x, self.psize[1] - y, rtl=self.rtl_mode)
            self.lastParRect = r        # which column of the paragraph was clicked
        return p, pnum, a

    # Tests click on paragraphs and pictures as people do, naming them as ParInfo.ident does

    _modifiers = {"ctrl": Gdk.ModifierType.CONTROL_MASK, "shift": Gdk.ModifierType.SHIFT_MASK,
                  "alt": Gdk.ModifierType.MOD1_MASK}

    def clickIdent(self, ident, button, mods=""):
        """ Click a paragraph or picture in the preview with the mouse button (1 left, 2 middle,
            3 right) while holding down the keys in mods (e.g. "ctrl+shift"). Returns the menu the
            click opened, if it opened one. """
        if self.parlocs is None:
            raise ValueError("There is no preview to click in: print first")
        target = self.parlocs.findIdent(ident)
        if target is None:
            raise ValueError(f"The preview has no {ident}")
        r = target.rects[0]
        self.show_pdf(r.pagenum)
        side = 0
        if self.spread_mode:
            spread = self.get_spread(self.current_index, self.rtl_mode)
            side = spread.index(r.pagenum) if r.pagenum in spread else 0
        box = self.hbox.get_children()[side]
        state = 0
        for m in filter(None, mods.lower().split("+")):
            state |= self._modifiers[m]
        ev = Gdk.Event.new(Gdk.EventType.BUTTON_RELEASE)
        ev.button = int(button)
        ev.x = (r.xstart + max(r.xend, r.xstart + 2)) / 2 * self.zoomLevel
        ev.y = (self.psize[1] - (r.ystart + r.yend) / 2) * self.zoomLevel
        ev.state = Gdk.ModifierType(state)
        ev.window = box.get_window()
        ev.send_event = True
        ev.time = Gtk.get_current_event_time()
        found = self.get_parloc(box, ev)[0]
        if found is not target:
            others = ", ".join(self.parlocs.identsOnPage(r.pagenum))
            raise ValueError(f"Clicking the middle of {ident} finds {found.ident() if found else 'nothing'}"
                             f" (the page has {others})")
        self.contextMenu = None
        box.emit("button-release-event", ev)
        return self.contextMenu

    def chooseFromMenu(self, names):
        """ Choose from the menu the last click opened, as a test does: names are the item's
            name (see addMenuItem) and before it the names of the submenus it is in """
        menu = self.contextMenu
        if menu is None:
            raise ValueError("The click didn't open a menu")
        try:
            for i, n in enumerate(names):
                item = next((c for c in menu.get_children() if c.get_name() == n), None)
                if item is None:
                    raise ValueError(f"The menu has no {n}: it has " + ", ".join(c.get_name()
                                     for c in menu.get_children() if c.get_name().startswith("mi_")))
                if not item.is_sensitive():
                    raise ValueError(f"{n} in the menu is greyed out")
                if i < len(names) - 1:
                    menu = item.get_submenu()
                    if menu is None:
                        raise ValueError(f"{n} in the menu has no submenu")
        finally:
            self.contextMenu.popdown()
        item.activate()

    def menuChoice(self, item):
        """ What a test records for choosing this item from the menu a click opened: (what was
            clicked, [names of the submenus and the item]), or None if it is from another menu """
        names = [item.get_name()]
        menu = item.get_parent()
        while menu is not getattr(self, 'contextMenu', None):
            owner = menu.get_attach_widget() if isinstance(menu, Gtk.Menu) else None
            if owner is None:
                return None
            names.insert(0, owner.get_name())
            menu = owner.get_parent()
        return (self.contextTarget, names)

    def identAt(self, widget, event):
        """ What a test calls the paragraph or picture a click in the preview is on, or None """
        if widget not in self.hbox.get_children():
            return None
        target = self.get_parloc(widget, event)[0]
        return target.ident() if hasattr(target, 'ident') else None

    def printPending(self):
        """ Whether an adjustment has asked for the PDF to be updated, and it hasn't started yet """
        return self.timer_id is not None

    def addMenuItem(self, menu, label, fn, *args, sensitivity=None, tooltip=None, name=None):
        """ name gives the item a fixed name (mi_<name>), so that tests can choose it """
        if label is None:
            res = Gtk.SeparatorMenuItem.new()
        else:
            # We must use a Gtk.Label to support Pango markup (colors)
            res = Gtk.MenuItem()
            lbl = Gtk.Label(label=label) 
            lbl.set_use_markup(True) 
            lbl.set_xalign(0.0) 
            res.add(lbl)

            if sensitivity is not None:
                res.set_sensitive(sensitivity)
            if tooltip is not None:
                res.set_tooltip_text(tooltip)
            if fn is not None:
                res.connect("activate", fn, *args)
            if name is not None:
                res.set_name("mi_" + name)
        
        res.show_all() # Important to show the child label
        menu.append(res)
        return res

    def hitPrint(self):
        self.autoUpdateDelay = float(self.model.get('s_autoupdatedelay', 3.0))
        """ Delayed execution of print with a N-second debounce timer. """
        if self.model.get("c_updatePDF"):
            now = time.time()
            self.last_click_time = now
            if self.timer_id:
                GLib.source_remove(self.timer_id)  # Cancel previous timer if it exists
            # Schedule a delayed execution, but check timestamp before running
            self.timer_id = GLib.timeout_add(self.autoUpdateDelay * 1000, self.executePrint)

    def executePrint(self):
        """ Actually triggers print only if no new clicks happened in the last N seconds. """
        self.timer_id = None  # Reset timer reference
        # If the last click (e.g. a right-click for the menu) was within the last N seconds, wait
        # out the rest of the delay rather than drop the update
        remaining = self.autoUpdateDelay - (time.time() - self.last_click_time)
        if remaining > 0:
            self.timer_id = GLib.timeout_add(int(remaining * 1000) + 1, self.executePrint)
            return False
        self.model.onOK(None)
        self.updatePageNavigation()
        return False

    def on_update_pdf(self, x): # From middle-button click
        self.model.onOK(None)
        self.updatePageNavigation()

    def addSubMenuItem(self, parent_menu, label, submenu, name=None):
        menu_item = Gtk.MenuItem(label=label)  # Create a menu item for the parent
        if name is not None:
            menu_item.set_name("mi_" + name)
        menu_item.set_submenu(submenu)         # Attach the submenu
        parent_menu.append(menu_item)          # Add the parent item to the parent menu
        menu_item.show()                       # Show the parent item

    def clear_menu(self, menu):
        for child in menu.get_children():
            child.destroy()
            
    def menuFitToScreen(self, x):
        self.set_zoom_fit_to_screen(True)

    def on_button_release(self, widget, event):
        # Check the state of the modifier keys
        ctrl_pressed = event.state & Gdk.ModifierType.CONTROL_MASK
        shift_pressed = event.state & Gdk.ModifierType.SHIFT_MASK
        alt_pressed = event.state & Gdk.ModifierType.MOD1_MASK

        # This handles the release of the middle-mouse button for panning or resetting
        if event.button == 2: # middle click
            self.is_dragging = False
            if (ctrl_pressed or shift_pressed):
                parref, pgindx, _ = self.get_parloc(widget, event)
                if isinstance(parref, ParInfo):
                    parnum = getattr(parref, 'parnum', 0) or 0
                    parnum = f"[{parnum}]" if parnum > 1 else ""
                    ref = parref.ref
                    self.adjlist = self.model.get_adjlist(ref[:3].upper(), gtk=Gtk)
                    if self.adjlist:
                        info = self.adjlist.getinfo(ref + parnum, insert=True)
                        self.on_reset_adjustments(widget, 'para', pgindx, info, parref)
            return True

        if self.followLinkAt(widget, event):
            return True

        # Check if we are in the main content viewer and if any modifier key was pressed
        if (ctrl_pressed or shift_pressed or alt_pressed):
            # Get the paragraph information at the click location
            parref, pgindx, _ = self.get_parloc(widget, event)

            # With page filler data: Shift = paragraph, Ctrl = column, Alt = page;
            # Left = shrink, Right = grow. Without it, the classic actions below.
            singleMod = [bool(ctrl_pressed), bool(shift_pressed), bool(alt_pressed)].count(True) == 1
            if isinstance(parref, ParInfo) and event.button in (1, 3) and singleMod:
                scope = 'para' if shift_pressed else 'col' if ctrl_pressed else 'page'
                if scope in [sc for sc, m in self.smartScopes()] and self.smartAdjustClick(parref, pgindx, scope, -1 if event.button == 1 else 1):
                    return True
                if alt_pressed:
                    return True     # no classic action for Alt

            # Proceed only if we clicked on a valid paragraph
            if isinstance(parref, ParInfo) and (ctrl_pressed or shift_pressed):
                parnum = getattr(parref, 'parnum', 0) or 0
                parnum = f"[{parnum}]" if parnum > 1 else ""
                ref = parref.ref
                self.adjlist = self.model.get_adjlist(ref[:3].upper(), gtk=Gtk)

                if self.adjlist:
                    info = self.adjlist.getinfo(ref + parnum, insert=True)

                    # Case 1: Ctrl + Shift are both held down
                    if ctrl_pressed and shift_pressed:
                        if event.button == 1:  # Ctrl+Shift+Left-Click
                            self.on_shrink_both(widget, info, parref)
                            return True
                        elif event.button == 3:  # Ctrl+Shift+Right-Click
                            self.on_expand_both(widget, info, parref)
                            return True

                    # Case 2: Only Shift is held down
                    elif shift_pressed:
                        if event.button == 1:  # Shift+Left-Click
                            self.on_shrink_paragraph(widget, info, parref)
                            return True
                        elif event.button == 3:  # Shift+Right-Click
                            self.on_expand_paragraph(widget, info, parref)
                            return True

                    # Case 3: Only Ctrl is held down
                    elif ctrl_pressed:
                        if event.button == 1:  # Ctrl+Left-Click
                            self.on_shrink_text(widget, info, parref)
                            return True
                        elif event.button == 3:  # Ctrl+Right-Click
                            self.on_expand_text(widget, info, parref)
                            return True

        # Fallback to the default context menu if only the right-click is used
        if event.button == 3:
            self.show_context_menu(widget, event)
            return True
            
        return False

    def hasActiveUIExtensions(self, adjRef):
        return
        # to be implemented when there are OTHER kinds of UI Extensions (apart from Triggers)
        
    def addClassicItems(self, menu, info, parref, b_bar, r_bar, shortcuts=True):
        """ The original shrink/expand items (used when there is no page filler data) """
        shrLim = max(self.shrinkLimit, info[1]-self.shrinkStep)
        shrinkText = mstr['yesminus'] if ("-" in str(info[0]) and str(info[0]) != "-1") else mstr['tryminus']
        
        # Shrink Line: Blue bar
        self.addMenuItem(menu, f"{b_bar}    {shrinkText} ({parref.lines - 1})", 
                         self.on_shrink_paragraph, info, parref, name="shrinkline",
                         tooltip=None if not shortcuts else "Shift + Left-Click")
        
        # Shrink Text: Red bar
        self.addMenuItem(menu, f"{r_bar}    {mstr['st']} ({shrLim}%)", 
                         self.on_shrink_text, info, parref, name="st",
                         sensitivity=not info[1] <= shrLim,
                         tooltip=None if not shortcuts else "Ctrl + Left-Click")
                         
        # Shrink Both: Uses Blue and Red bar
        self.addMenuItem(menu, f"{b_bar}{r_bar} {mstr['shrnkboth']} ({int(info[1])+self.shrinkBothAmt(info)}%)", 
                         self.on_shrink_both, info, parref, name="shrnkboth",
                         sensitivity=not info[1] <= shrLim,
                         tooltip=None if not shortcuts else "Ctrl + Shift + Left-Click")
        
        self.addMenuItem(menu, None, None)
        
        # Expand Line: Blue bar
        self.addMenuItem(menu, f"{mstr['plusline']} ({parref.lines + 1})       {b_bar}", 
                         self.on_expand_paragraph, info, parref, name="plusline",
                         tooltip=None if not shortcuts else "Shift + Right-Click")
        
        # Expand Text: Red bar
        expLim = min(self.expandLimit, info[1]+self.expandStep)
        self.addMenuItem(menu, f"{mstr['et']} ({expLim}%)       {r_bar}", 
                         self.on_expand_text, info, parref, name="et",
                         sensitivity=not info[1] >= expLim,
                         tooltip=None if not shortcuts else "Ctrl + Right-Click")

        # Expand Both: Uses Blue and Red bar
        self.addMenuItem(menu, f"{mstr['expandboth']} ({int(info[1])+self.expandBothAmt(info)}%)   {r_bar}{b_bar}", 
                         self.on_expand_both, info, parref, name="expandboth",
                         sensitivity=not info[1] >= expLim,
                         tooltip=None if not shortcuts else "Ctrl + Shift + Right-Click")

    def show_context_menu(self, widget, event):
        self.autoUpdateDelay = float(self.model.get('s_autoupdatedelay', 3.0))
        self.last_click_time = time.time()
        
        # Color-coded bars using a vertical block character
        bar = "\u258C"
        # Blue for Line operations, Pinkish-Red for Text operations
        b_bar = f'<span foreground="#A099FF">{bar}</span>'
        r_bar = f'<span foreground="#FF9999">{bar}</span>'

        menu = Gtk.Menu()
        self.clear_menu(menu)
        
        info = []
        parref = None
        parref, pgindx, annot = self.get_parloc(widget, event)
        if isinstance(parref, ParInfo):
            parnum = getattr(parref, 'parnum', 0) or 0
            parnum = "["+str(parnum)+"]" if parnum > 1 else ""
            ref = parref.ref
            self.adjlist = self.model.get_adjlist(ref[:3].upper(), gtk=Gtk)
            if self.adjlist is not None:
                info = self.adjlist.getinfo(ref + parnum, insert=True)
            logger.debug(f"{event.x=},{event.y=}")

            if len(info) and re.search(r'[.:]', parref.ref):
                if ref[3:4] in "LRABCDEFG":
                    pref = ref[3:4]
                    o = 4
                else:
                    pref = "L"
                    o = 3
                l = info[0]
                if l[0] not in '+-':
                    l = '+' + l
                hdr = f"{ref[:o]} {ref[o:]}{parnum} \\{parref.mrk} {l} {info[1]}%"
                avgspace = parref.avgspace()
                if avgspace is not None:
                    hdr += f" \u2423={avgspace:.2g} em"
                self.addMenuItem(menu, hdr, None, info, sensitivity=False)
                self.addMenuItem(menu, None, None)

                if self.smartState(parref) is not None:
                    # The page filler's data is good for this paragraph: offer the smart choices
                    self.addSmartItems(menu, parref, pgindx)
                    self.addMenuItem(menu, None, None)
                    classicMenu = Gtk.Menu()
                    self.addClassicItems(classicMenu, info, parref, b_bar, r_bar, shortcuts=False)
                    self.addSubMenuItem(menu, mstr['classic'], classicMenu, name='classic')
                else:
                    self.addClassicItems(menu, info, parref, b_bar, r_bar)
                    if isinstance(parref, ParInfo) and re.search(r'[.:]', parref.ref):
                        # Point the way to the smart choices, which need the paragraphs measured first
                        self.addMenuItem(menu, None, None)
                        self.addMenuItem(menu, "<i>" + GLib.markup_escape_text(mstr['smartfirst']) + "</i>",
                                self.on_openAnalyse, name='smartfirst', tooltip=_("Smart Shrink and Grow make the least noticeable change "
                                "to a paragraph, column or page. They need the paragraphs measured first, and again "
                                "after the text or layout changes.\n\nThis opens Analyse & Fill: click Analyse Only."))
                self.addMenuItem(menu, None, None)

                # Custom submenu (only show if UIExtensions.json has entries)
                self.loadUIExtensions()
                if self.uiExtensions:
                    customMenu = Gtk.Menu()
                    self.clear_menu(customMenu)
                    adjRef = self.parInfoToAdjRef(parref)
                    enabled = set(self.adjlist.getTriggers(adjRef)) if self.adjlist is not None else set()
                    activeContents = {
                        entry.get("content")
                        for entry in self.uiExtensions
                        if entry.get("type") == "trigger" and entry.get("content")
                    }
                    hasActiveCustom = bool(enabled & activeContents)

                    for entry in self.uiExtensions:
                        entryType = entry["type"]
                        menuText = entry["menuEntry"]
                        content = entry.get("content")
                        entryId = entry["id"]
                        tooltip = entry.get("tooltip")

                        if entryType == "trigger" and content:
                            item = Gtk.CheckMenuItem.new_with_label(menuText)
                            item.set_name(f"mi_{entryId}")
                            item.set_active(content in enabled)
                            item.connect("toggled", self.onUITriggerToggled, content, entryId, info, parref, pgindx)
                        else:
                            item = Gtk.MenuItem.new_with_label(menuText)
                            item.set_name(f"mi_{entryId}")
                            item.connect("activate", self.onUIExtensionSelected, entryType, content, entryId, info, parref, pgindx)
                        if tooltip:
                            item.set_tooltip_text(tooltip)
                        customMenu.append(item)
                        item.show()
                    customItem = Gtk.MenuItem()
                    customItem.set_name("mi_custom")
                    customLabel = Gtk.Label()
                    customLabel.set_use_markup(True)
                    customLabel.set_xalign(0)
                    labelText = GLib.markup_escape_text(mstr["custom"])
                    customLabel.set_markup(f"<b>{labelText}</b>" if hasActiveCustom else labelText)
                    customItem.add(customLabel)
                    customItem.set_submenu(customMenu)
                    menu.append(customItem)
                    customItem.show_all()
                    self.addMenuItem(menu, None, None)
    
                reset_menu = Gtk.Menu()
                self.clear_menu(reset_menu)
                for k, v in reset.items():
                    if k == "sprd" and not self.spread_mode or \
                            k == "sprd" and len(self.get_spread(pgindx)) < 2 or \
                            k == "col" and not self.model.get('c_doublecolumn', True):
                        continue
                    menu_item = Gtk.MenuItem(label=f"{v}")
                    menu_item.set_name("mi_" + k)
                    if k == 'para':
                        menu_item.set_tooltip_text("Ctrl/Shift + Middle-Click")
                    menu_item.connect("activate", self.on_reset_adjustments, k, pgindx, info, parref)
                    menu_item.set_sensitive((k == "para" and not (info[1] == 100 and int(l.replace("+","")) == 0)) \
                                            or (k == "col" ) or (k == "page") \
                                            or (k == "sprd" and self.spread_mode and len(self.get_spread(pgindx))) \
                                            or k == 'doc')
                    menu_item.show()
                    reset_menu.append(menu_item)
                self.addSubMenuItem(menu, mstr['rp'], reset_menu, name='rp')
                self.addMenuItem(menu, None, None)

                if not self.model.get("c_diglot", False) and parref.mrk in ("p", "m"): # add other conditions like: odd page, 1st rect on page, etc
                    self.addMenuItem(menu, mstr['sstm'], self.speed_slice, info, parref, name='sstm') # , sensitivity=False)

                if parref and parref.mrk is not None:
                    self.addMenuItem(menu, f"{mstr['es']} \\{parref.mrk}", self.edit_style, (parref.mrk, pref if pref != "L" else None), name='es')

                if sys.platform.startswith("win"): # and ALSO (later) check for valid ref
                    self.addMenuItem(menu, mstr['j2pt'], self.on_broadcast_ref, ref, name='j2pt')

                self.addMenuItem(menu, mstr['z2f']+" (Ctrl + F)", self.menuFitToScreen, name='z2f')
                if not self.model.get("c_updatePDF"):
                    self.addMenuItem(menu, "Print (Update PDF)", self.on_update_pdf, name='update')

        elif parref is not None and isinstance(parref, FigInfo):
            showmenu = True
            imgref = parref.ref.strip('-preverse')
            pic = None
            if m := re.match(r"^(\d?[A-Z]+)(.*)$", imgref):
                imgref = m.group(1) + " " + m.group(2)
            if not self.model.picinfos:
                showmenu = False
            else:
                pics = self.model.picinfos.find(anchor=imgref)
                if len(pics):
                    pic = pics[0]
                    self.addMenuItem(menu, mstr['ancrdat']+" "+imgref, None, sensitivity=False)
                else:
                    showmenu = False
                    self.addMenuItem(menu, mstr['ianf'], None, sensitivity=False)
            if pic is not None:
                pgpos = pic.get('pgpos', 'tl')
                curr_frame = pic.get('size', 'col')
                if curr_frame in ('page', 'full'): # P,Pl,Pr,Pt,Pb,Pct,Pco,
                    pgpos = pgpos.strip("PF")[::-1]
                    
                if len(pgpos) == 1:
                    curr_vpos = pgpos[:1]
                    curr_hpos = '-'
                elif len(pgpos) > 1:
                    curr_vpos = pgpos[:1]
                    curr_hpos = next((char for char in reversed(pgpos) if char.isalpha()), None) # pgpos[2:3]
                else:
                    curr_vpos = 'c'
                    curr_hpos = 'c'
                if showmenu:
                    self.addMenuItem(menu, mstr['cnganc'], self.on_edit_anchor, (pic, parref), name='cnganc')

                frame_menu = Gtk.Menu()
                self.clear_menu(frame_menu)
                for k, frame_opt in frame.items():
                    menu_item = Gtk.MenuItem(label=f"● {frame_opt}" if frame_opt == frame[curr_frame] else f" {frame_opt}")
                    menu_item.set_name("mi_" + k)
                    if frame_opt == frame[curr_frame]:
                        menu_item.set_sensitive(False)
                    menu_item.connect("activate", self.on_set_image_frame, (pic, frame_opt))
                    menu_item.show()
                    frame_menu.append(menu_item)
                self.addSubMenuItem(menu, mstr['frmsz'], frame_menu, name='frmsz')

                vpos_menu = Gtk.Menu()
                self.clear_menu(vpos_menu)
                for k, vpos_opt in vpos.items():
                    if k in dsplyOpts[pic['size']][0]:
                        menu_item = Gtk.MenuItem(label=f"● {vpos_opt}" if vpos_opt == vpos[curr_vpos] else f" {vpos_opt}")
                        menu_item.set_name("mi_" + k)
                        if vpos_opt == vpos[curr_vpos]:
                            menu_item.set_sensitive(False)
                        menu_item.connect("activate", self.on_set_image_vpos, (pic, vpos_opt, curr_vpos, curr_hpos))
                        menu_item.show()
                        vpos_menu.append(menu_item)
                self.addSubMenuItem(menu, mstr['vpos'], vpos_menu, name='vpos')

                if curr_frame != 'span':
                    hpos_menu = Gtk.Menu()
                    self.clear_menu(hpos_menu)
                    p = pic.get('pgpos', 'o')
                    for k, hpos_opt in hpos.items():
                        if k in dsplyOpts[pic['size']][1]:
                            menu_item = Gtk.MenuItem(label=f"● {hpos_opt}" if hpos_opt == hpos[curr_hpos] else f" {hpos_opt}")
                            menu_item.set_name("mi_" + k)
                            if hpos_opt == hpos[curr_hpos]:
                                menu_item.set_sensitive(False)
                            menu_item.connect("activate", self.on_set_image_hpos, (pic, hpos_opt, curr_vpos, curr_hpos))
                            menu_item.show()
                            hpos_menu.append(menu_item)
                    self.addSubMenuItem(menu, mstr['hpos'], hpos_menu, name='hpos')

                mirror_menu = Gtk.Menu()
                self.clear_menu(mirror_menu)
                curr_mirror = pic.get('mirror', '')
                for k, mirror_opt in mirror.items():
                    menu_item = Gtk.MenuItem(label=f"● {mirror_opt}" if mirror_opt == mirror[curr_mirror] else f" {mirror_opt}")
                    menu_item.set_name("mi_" + (k or "never"))
                    if mirror_opt == mirror[curr_mirror]:
                        menu_item.set_sensitive(False) 
                    menu_item.connect("activate", self.on_set_image_mirror, (pic, mirror_opt))
                    menu_item.show()
                    mirror_menu.append(menu_item)
                self.addSubMenuItem(menu, mstr['mirror'], mirror_menu, name='mirror')

                self.addMenuItem(menu, None, None)
                self.addMenuItem(menu, mstr['shrinkpic'], self.on_shrink_image, (pic, parref), name='shrinkpic')
                self.addMenuItem(menu, mstr['growpic'], self.on_grow_image, (pic, parref), name='growpic')
                self.addMenuItem(menu, None, None)

                self.addMenuItem(menu, mstr['shwdtl'], self.on_image_show_details, pic, name='shwdtl')
                self.addMenuItem(menu, mstr['ecs']+" \\fig", self.edit_fig_style, name='ecs')
            if showmenu:
                if sys.platform.startswith("win"):
                    self.addMenuItem(menu, None, None)
                    self.addMenuItem(menu, mstr['j2pt'], self.on_broadcast_ref, imgref)
                if not self.model.get("c_updatePDF"):
                    self.addMenuItem(menu, None, None)
                    self.addMenuItem(menu, "Print (Update PDF)", self.on_update_pdf, name='update')
        if len(menu):
            self.contextMenu = menu
            self.contextTarget = parref.ident() if hasattr(parref, 'ident') else None
            menu.popup(None, None, None, None, event.button, event.time)

    def on_edit_anchor(self, widget, data):
        pic, parref = data
        a = pic['anchor']
        piciter = self.model.picListView.find_row(a)
        self.model.set("t_newAnchor", a, mod=False)
        dialog = self.model.builder.get_object("dlg_newAnchor")
        response = dialog.run()
        try:
            if response == Gtk.ResponseType.OK:
                v = self.model.get("t_newAnchor")
                if piciter is not None:
                    pic['anchor'] = v
                    self.model.picListView.set_val(piciter, anchor=v)
                    parref.ref = v.replace(" ","")+'-preverse'
                    self.hitPrint()
        finally:
            dialog.hide()       # even if what OK does failed

    def on_set_image_frame(self, widget, data):
        pic, frame_opt = data
        f = rev_frame[frame_opt]
        orig_pgpos = pic['pgpos']
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            pic['size'] = f
            self.model.picListView.set_val(piciter, size=f)
            if f in ('page', 'full'):
                pic['pgpos'] = f[:1].upper()
                self.model.picListView.set_val(piciter, pgpos=f[:1].upper())
            elif f == 'span':
                pic['pgpos'] = 't'
                self.model.picListView.set_val(piciter, pgpos='t')
            else: # 'col'
                pic['pgpos'] = 'tl'
                self.model.picListView.set_val(piciter, pgpos='tl')
            self.hitPrint()     # for every size, not just col

    def on_set_image_vpos(self, widget, data):
        pic, vpos_opt, orig_v, orig_h = data
        orig_pgpos = pic['pgpos']
        if orig_pgpos[:1] in ('P', 'F'):
            v = orig_pgpos[:1] + orig_h + rev_vpos[vpos_opt]
            v = v.strip('c')
        else:
            v = re.sub(orig_v, rev_vpos[vpos_opt], orig_pgpos)
        v = re.sub('-', '', v)
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            pic['pgpos'] = v
            self.model.picListView.set_val(piciter, pgpos=v)
            self.hitPrint()

    def on_set_image_hpos(self, widget, data):
        pic, hpos_opt, orig_v, orig_h = data
        orig_pgpos = pic['pgpos']
        if orig_pgpos[:1] in ('P', 'F'):
            h = orig_pgpos[:1] + rev_hpos[hpos_opt] + orig_v
            h = h.strip('c')
        elif len(orig_pgpos) == 1:
            h = orig_pgpos + rev_hpos[hpos_opt]
        else:
            h = re.sub(orig_h, rev_hpos[hpos_opt], orig_pgpos)
        h = re.sub('-', '', h)
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            pic['pgpos'] = h
            self.model.picListView.set_val(piciter, pgpos=h)
            self.hitPrint()

    def on_set_image_mirror(self, widget, data):
        pic, mirror_opt = data
        m = rev_mirror[mirror_opt]
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            pic['mirror'] = m
            self.model.picListView.set_val(piciter, mirror=m)
            self.hitPrint()
            
    def on_shrink_image(self, widget, data):
        pic, parref = data
        line_height = float(self.model.get("s_linespacing", 12))
        self.adjust_fig_size(pic, parref.size, -1 * line_height)
        
    def on_grow_image(self, widget, data):
        pic, parref = data
        line_height = float(self.model.get("s_linespacing", 12))
        self.adjust_fig_size(pic, parref.size, line_height)

    def adjust_fig_size(self, pic, psize, adj):
        '''adj is the value in pts (+ve/-ve)'''
        if psize[1] == 0:
            return
        
        ratio = float(pic.get('scale', 1))
        nr = ratio * (adj / psize[1] + 1)
        if nr < .05 or nr > 2. :
            return
        v = f2s(nr)
        pic['scale'] = v
        vint = int(float(v) * 100)
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            self.model.picListView.set_val(piciter, scale=vint)
            self.hitPrint()

    def on_image_show_details(self, widget, pic):
        piciter = self.model.picListView.find_row(pic['anchor'])
        if piciter is not None:
            mpgnum = self.model.notebooks['Main'].index("tb_Pictures")
            self.model.builder.get_object("nbk_Main").set_current_page(mpgnum)
            self.model.builder.get_object("nbk_PicList").set_current_page(1)
            self.model.mainapp.win.present()
            self.model.wiggleCurrentTabLabel()
            treeview = self.model.builder.get_object("tv_picListEdit")
            model = treeview.get_model()
            path = model.get_path(piciter)
            treeview.scroll_to_cell(path, None, True, 0.5, 0.0)  # Ask MH: How to do this for the StyleEditor jumps?
            self.model.picListView.select_row(piciter)

    def disableLayoutOnly(self):
        return
        if self.model.get("c_noupdate", False):
            self.model.set("c_noupdate", False, mod=False)
            self.model.doStatus(_("'Layout Only' mode disabled"))

    def speed_slice(self, widget, info, parref):
        self.disableLayoutOnly()
        if parref.ref is not None and parref.ref != self.model.get("t_sliceRef", ""):
            self.model.set("t_sliceWord", "", mod=False)
        if parref.ref is not None:
            ref = parref.ref[:3]+' '+parref.ref[3:].replace(".",":")
        self.model.set("t_sliceRef", ref, mod=False)
        dialog =   self.model.builder.get_object("dlg_slice4speed")
        textview = self.model.builder.get_object("t_sliceWord")
        fontR = str(self.model.get('bl_fontR', None)).split("|")[0]
        if fontR:
            font_desc = Pango.FontDescription(fontR + " 12")
            textview.modify_font(font_desc)
        response = dialog.run()
        dialog.hide()
        if response != Gtk.ResponseType.OK:
            self.model.set("t_sliceRef", "", mod=False)
        self.model.pauseNoUpdate()
        self.hitPrint()

    def shrinkBothAmt(self, info):
        offset = int(0.5 * (self.shrinkLimit - info[1]) - 0.1)
        if offset > -self.shrinkStep:
            offset = self.shrinkLimit - info[1]
        return offset

    def on_shrink_both(self, widget, info, parref):
        if self.adjlist is not None:
            if info[1] > self.shrinkLimit:
                self.adjlist.expand(info[2], self.shrinkBothAmt(info), mrk=parref.mrk)
            if int(info[0]) >= 0:
                offset = -(int(info[0]) + 1)
                self.adjlist.increment(info[2], offset)
        self.show_pdf()
        self.hitPrint()

    def expandBothAmt(self, info):
        # Half of the remaining room up to expandLimit (integer step), but
        # when we’re close to the limit, just go straight to the limit.
        offset = int(0.5 * (self.expandLimit - info[1]) + 0.1)
        if offset < self.expandStep:
            offset = self.expandLimit - info[1]
        return offset

    def on_expand_both(self, widget, info, parref):
        if self.adjlist is not None:
            if info[1] + self.expandStep > self.expandLimit:
                self.adjlist.expand(info[2], self.expandLimit - info[1], mrk=parref.mrk)
            else:
                self.adjlist.expand(info[2], self.expandStep, mrk=parref.mrk)
            offset = 1 - int(info[0])
            self.adjlist.increment(info[2], offset)
        self.show_pdf()
        self.hitPrint()

    # Smart adjustments: use what the page filler found (the least distorting setting for
    # each line delta of each paragraph, stored in the adjlist) to shrink or grow by one line.

    def parAdjRef(self, p):
        parnum = getattr(p, 'parnum', 0) or 0
        return p.ref + (f"[{parnum}]" if parnum > 1 else "")

    def smartState(self, p):
        """ (adjlist, row index, shapes, current delta) if the filler data for this paragraph
            can be trusted, else None """
        if not isinstance(p, ParInfo) or not re.search(r'[.:]', p.ref):
            return None
        adj = self.model.get_adjlist(p.ref[:3].upper(), gtk=Gtk)
        if adj is None:
            return None
        res = adj.getSmartRow(self.parAdjRef(p))
        if res is None or res[3] is None or res[4] is None:
            return None
        idx, orig, shapes, curr, printed = res
        # The PDF shows the paragraph as it was when last saved (printed), which may differ
        # from now if it has been adjusted or reset since
        if p.lines != orig + printed:
            return None         # text, font, width etc. changed since the filler ran
        return (adj, idx, shapes, curr)

    def smartScopeParas(self, parref, pgindx, scope):
        """ Paragraphs to choose from, those that start in the clicked column or page first and
            then any that only continue into it """
        if scope == 'para':
            return [parref], []
        rect = getattr(self, 'lastParRect', None)
        col = rect.col if rect is not None and rect.pagenum == pgindx else None
        started, continuing, seen = [], [], set()
        for p, r in self.parlocs.getParas(pgindx):
            if not isinstance(p, ParInfo) or p.pid() in seen:
                continue
            if scope == 'col' and (col is None or r.col != col or p.glot != parref.glot):
                continue
            seen.add(p.pid())
            first = p.rects[0]
            if first.pagenum == pgindx and (scope == 'page' or first.col == col):
                started.append(p)
            else:
                continuing.append(p)
        return started, continuing

    def pickSmartTarget(self, parref, pgindx, scope, direction):
        """ The paragraph to change by one line (direction -1 shrink, +1 grow) and how:
            (paragraph, adjlist, row index, current delta, (expand, stretch, badness)) or None.
            Undoing an earlier change in the other direction comes first, then least badness. """
        for paras in self.smartScopeParas(parref, pgindx, scope):
            best = None
            for p in paras:
                st = self.smartState(p)
                if st is None:
                    continue
                adj, idx, shapes, curr = st
                shape = shapes.get(curr + direction)
                if shape is None:
                    continue
                undo = abs(curr + direction) < abs(curr)
                distortion = abs(shape[0] - adj.centre) + 2 * abs(shape[1])
                rank = (not undo, shape[2] is None, shape[2] or 0., distortion)
                if best is None or rank < best[0]:
                    best = (rank, (p, adj, idx, curr, shape))
            if best is not None:
                return best[1]
        return None

    def applySmart(self, target):
        p, adj, idx, curr, shape = target
        self.disableLayoutOnly()
        adj.applyShape(idx, shape[0], shape[1], mrk=p.mrk)
        self.show_pdf()
        self.hitPrint()

    def on_openAnalyse(self, widget, *a):
        """ Show the Analyse & Fill window, where Analyse Only measures the paragraphs """
        btn = self.model.builder.get_object("btn_prvAutoFill")
        if btn is None:
            return
        if btn.get_active() and getattr(self.model, 'bkProgressDlg', None) is not None:
            self.model.refreshFillerBooks(force=True)
            self.model.bkProgressDlg.show()
        else:
            btn.set_active(True)        # its handler fills in the books and shows the window

    def on_smart_adjust(self, widget, target):
        self.applySmart(target)

    def smartAdjustClick(self, parref, pgindx, scope, direction):
        """ For a modifier click: True if a smart adjustment was made """
        if self.smartState(parref) is None:
            return False
        target = self.pickSmartTarget(parref, pgindx, scope, direction)
        if target is None:
            return False
        self.applySmart(target)
        return True

    def smartIcon(self, scope):
        blue, grey = "#1E6FD9", "#A8A8A8"
        def blk(ch, c):
            return f'<span foreground="{c}">{ch}</span>'
        return {'para': blk("▖", blue) + blk("▌", grey),
                'col':  blk("▌", blue) + blk("▌", grey),
                'page': blk("▌", blue) + blk("▌", blue)}[scope]

    def addSmartMenuItem(self, menu, icon, text, fn, target, iconRight=False, tooltip=None, name=None):
        """ A menu item with its icon on the left, or with the text and icon at the right """
        item = Gtk.MenuItem()
        if name is not None:
            item.set_name("mi_" + name)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label=text)
        ilbl = Gtk.Label()
        ilbl.set_markup(icon)
        if iconRight:
            lbl.set_xalign(1.0)
            lbl.set_hexpand(True)
            box.pack_start(lbl, True, True, 0)
            box.pack_end(ilbl, False, False, 0)
        else:
            lbl.set_xalign(0.0)
            box.pack_start(ilbl, False, False, 0)
            box.pack_start(lbl, True, True, 0)
        item.add(box)
        item.set_sensitive(target is not None)
        if tooltip is not None:
            item.set_tooltip_text(tooltip)
        if target is not None:
            item.connect("activate", fn, target)
        item.show_all()
        menu.append(item)
        return item

    def smartScopes(self):
        """ Paragraph always; column if there is more than one (glots count as columns);
            page except for diglots/polyglots """
        res = [('para', 'Shift')]
        if self.isdiglot or self.model.get("c_doublecolumn"):
            res.append(('col', 'Ctrl'))
        if not self.isdiglot:
            res.append(('page', 'Alt'))
        return res

    def addSmartItems(self, menu, parref, pgindx):
        scopes = self.smartScopes()
        for direction, dirkey, button in ((-1, 'shrink', _("Left-Click")), (1, 'grow', _("Right-Click"))):
            for scope, mod in scopes:
                target = self.pickSmartTarget(parref, pgindx, scope, direction)
                text = mstr['sm' + dirkey + scope]
                if target is not None:
                    p, adj, idx, curr, shape = target
                    detail = f"{shape[0]}% {shape[1]:+d}" if shape[1] else f"{shape[0]}%"
                    if p is not parref:
                        o = 4 if p.ref[3:4].isalpha() else 3     # skip a polyglot column letter
                        detail = f"{p.ref[o:].replace('.', ':')} {detail}"
                    text += f"  ({detail})"
                self.addSmartMenuItem(menu, self.smartIcon(scope), text, self.on_smart_adjust, target,
                                      iconRight=direction > 0, tooltip=f"{mod} + {button}",
                                      name='sm' + dirkey + scope)
            if direction < 0:
                self.addMenuItem(menu, None, None)

    def on_shrink_paragraph(self, widget, info, parref):
        if self.adjlist is not None:
            self.adjlist.increment(info[2], -1)
        self.show_pdf()
        self.hitPrint()

    def on_expand_paragraph(self, widget, info, parref):
        if self.adjlist is not None:
            self.adjlist.increment(info[2], 1)
        self.show_pdf()
        self.hitPrint()

    def on_reset_adjustments(self, widget, scope, pgindx, info, parref):
        self.disableLayoutOnly()
        if self.adjlist is None:
            return
        def adjKey(p):
            # A paragraph with no number is paragraph 1, as when an adjustment is added (see getinfo)
            return (p.ref, getattr(p, 'parnum', 0) or 1)

        firstpage = pgindx
        paras = []
        if scope == 'para':
            paras.append(parref)
        elif scope == 'col':
            paras = [p for p, r in self.parlocs.getParasByColumnOrParref(parref=parref)]
        elif scope == 'page':
            paras = [p for p, r in self.parlocs.getParas(pgindx)]
        elif scope == 'doc':
            # From the clicked paragraph to the end of its book (and side, in a diglot), in document
            # order. Refs can't be compared: the introduction (JOL0.1, JOLk.word:) has no verse order.
            target = adjKey(parref)
            started = False
            for p, r in self.parlocs.getParas(pgindx, inclafter=True):
                if not started:
                    started = p is parref or (adjKey(p) == target and p.book() == parref.book())
                if started and p.book() == parref.book():
                    paras.append(p)
            if not started:
                paras = [parref]
        elif scope == 'sprd':
            spread = self.get_spread(pgindx)
            firstpage = min(spread) if spread else pgindx
            for pg in spread:
                paras.extend(p for p, r in self.parlocs.getParas(pg))

        # Leave alone a paragraph carried over from an earlier page: changing it would change that page
        if scope in ('col', 'page', 'sprd') and len(paras) > 1:
            rects = getattr(paras[0], 'rects', None)
            if rects and rects[0].pagenum < firstpage:
                paras = paras[1:]

        # Remove duplicates while preserving order
        refs2del = list(dict.fromkeys(adjKey(p) for p in paras))

        # x = '\n'.join(map(str, refs2del))
        # print(f"\n\nDeleting Adjustments for:\n{x}\n")
        model = self.adjlist.liststore
        for row in model:
            row_ref = (row[0] + str(row[1]), int(row[2]))
            if row_ref in refs2del:
                row[3] = "0"    # stretch
                row[5] = self.adjlist.centre    # expand: the font's own width (100 unless the font is extended)
                self.adjlist.changed = True

        self.show_pdf()
        self.hitPrint()

    def on_shrink_text(self, widget, info, parref):
        if self.adjlist is not None:
            if info[1] - self.shrinkStep < self.shrinkLimit:
                self.adjlist.expand(info[2], self.shrinkLimit - info[1], mrk=parref.mrk)
            else:
                self.adjlist.expand(info[2], -self.shrinkStep, mrk=parref.mrk)
        self.show_pdf()
        self.hitPrint()

    def on_expand_text(self, widget, info, parref):
        if self.adjlist is not None:
            if info[1] + self.expandStep > self.expandLimit:
                self.adjlist.expand(info[2], self.expandLimit - info[1], mrk=parref.mrk)
            else:
                self.adjlist.expand(info[2], self.expandStep, mrk=parref.mrk)
        self.show_pdf()
        self.hitPrint()

    def onUIExtensionSelected(self, widget, entryType, content, entryId, info, parref, pgindx):
        # Next stage: send (entryType, content) to the adjustment mechanism
        logger.debug(
            f"UI extension selected: id={entryId} type={entryType} content={content} "
            f"ref={getattr(parref, 'ref', '?')} page={pgindx}"
        )
        self.model.doStatus(_("Custom action selected: {0}").format(entryId))
        
    def edit_style(self, widget, a):
        (mkr, pref) = a
        self.model.switchToDiglot(pref)
        if mkr is not None:
            self.model.styleEditor.selectMarker(mkr)
            mpgnum = self.model.notebooks['Main'].index("tb_StyleEditor")
            self.model.builder.get_object("nbk_Main").set_current_page(mpgnum)
            self.model.mainapp.win.present()
            self.model.wiggleCurrentTabLabel()
        
    def edit_fig_style(self, widget):
        self.model.styleEditor.selectMarker('fig')
        mpgnum = self.model.notebooks['Main'].index("tb_StyleEditor")
        self.model.builder.get_object("nbk_Main").set_current_page(mpgnum)
        self.model.mainapp.win.present()
        self.model.wiggleCurrentTabLabel()
        
    def on_broadcast_ref(self, widget, ref):
        sendRefToParatext(cleanParatextRef(ref))

