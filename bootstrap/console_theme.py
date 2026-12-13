"""Appearance shared by the GTK screens of the PepisOs console."""
import ctypes
import math
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, Pango

CSS = b"""
* { font-family: "DejaVu Sans", sans-serif; font-size: 15px; }
window, dialog, scrolledwindow, viewport { background-color: #101719; color: #f3e7ce; }
label { color: #f3e7ce; }
.title, .section { font-family: "Steamwreck", "Pirata One", "DejaVu Serif", serif;
  font-weight: normal; color: #e8c788; text-shadow: 1px 2px #100b08; }
.title { font-size: 42px; }
.section { font-size: 28px; }
.card-title { font-weight: bold; color: #e8c788; }
.muted { color: #b4b8aa; }
.error { color: #ffb995; }
.console-header { padding: 0 0 8px; border-bottom: 2px solid #946b42; }
.emblem { color: #e8c788; padding: 9px; border-radius: 7px; border: 1px solid #ac8551;
  background-image: linear-gradient(145deg,#37403c,#192326); }
.plate, .card, .editor { background-image: linear-gradient(145deg,#233032,#192326);
  border: 1px solid #806346; border-radius: 9px; box-shadow: inset 0 1px #505348; }
.plate { padding: 10px 12px; }
.card { padding: 10px; }
button, combobox button { background-image: linear-gradient(#384341,#253032);
  color: #f3e7ce; border: 1px solid #96774f; border-radius: 6px; padding: 5px 10px; }
button label, button image { color: inherit; }
button:hover, button:focus, entry:focus { border-color: #ebcb8d; }
button:hover { background-image: linear-gradient(#45514b,#303d3b); }
button:focus, switch:focus { outline: 2px solid #e8c788; outline-offset: -2px; }
button:checked, .primary { background-image: linear-gradient(#386350,#25473d);
  border-color: #95b493; color: #fff1cd; }
button:disabled, switch:disabled { opacity: 0.55; }
entry { color:#fff1d2; background:#10191b; border:1px solid #796a51; border-radius:5px;
  padding:5px 9px; caret-color:#e8c788; }
entry selection { background:#476451; color:#fff1cd; }
switch, .home-track { color: transparent; background-image: linear-gradient(#171e20,#39403d);
  border:1px solid #a68a62; border-radius:18px; padding:2px; box-shadow: inset 0 2px 3px #111; }
switch { min-width:42px; min-height:20px; font-size:0; }
switch slider, .home-knob { min-width:18px; min-height:18px; border:1px solid #e0c596;
  border-radius:50%; background-image:linear-gradient(140deg,#fff1cd,#d6b57d 55%,#a48251);
  box-shadow:0 1px 2px #111; }
switch:checked, button:checked .home-track { background-image:linear-gradient(#287058,#336853);
  border-color:#9ec7a8; }
.home-track { min-width:40px; }
combobox button cellview, combobox button arrow { color: #fff0cf; }
menu, .menu, popover.background, window.popup decoration { background: #192526; color:#fff0cf; }
menu { padding:4px; border:1px solid #bb9459; }
menuitem { padding:7px 12px; border-radius:3px; background:#192526; color:#fff0cf; }
menuitem label, menuitem cellview, menuitem arrow { color:#fff0cf; }
menuitem:hover, menuitem:selected, menuitem:focus { background:#edcc91; }
menuitem:hover *, menuitem:selected *, menuitem:focus * { color:#201b14; }
.modal-shade { background-color:rgba(5,10,11,0.82); }
.editor { padding:14px; border:2px solid #ae8b56; }
.status { color:#a0d8b7; font-weight:bold; }
.rule { background:#6b563d; min-height:1px; }
.address { font-family:"DejaVu Sans Mono", monospace; color:#dec597; }
"""


def install():
    fc = ctypes.CDLL("libfontconfig.so.1")
    fc.FcConfigGetCurrent.restype = ctypes.c_void_p
    fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    config = fc.FcConfigGetCurrent()
    for name in ("steamwreck/Steamwreck.otf", "pirataone/PirataOne-Regular.ttf"):
        path = Path("/opt/pepisos/fonts") / name
        if path.is_file():
            fc.FcConfigAppFontAddFile(config, bytes(path))
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def label(text, style=None):
    item = Gtk.Label(label=text, xalign=0)
    if style:
        item.get_style_context().add_class(style)
    return item


def instrument_icon(kind):
    icon = Gtk.DrawingArea()
    icon.set_size_request(28, 28)
    icon.set_valign(Gtk.Align.CENTER)

    def draw(widget, cr):
        cr.translate((widget.get_allocated_width() - 28) / 2, (widget.get_allocated_height() - 28) / 2)
        cr.set_source_rgb(.91, .78, .53)
        cr.set_line_width(1.7)
        if kind == "receiver":
            for radius in (6, 11):
                cr.arc(14, 12, radius, -.8, .8)
                cr.stroke()
                cr.arc(14, 12, radius, math.pi - .8, math.pi + .8)
                cr.stroke()
            cr.arc(14, 12, 2, 0, math.tau)
            cr.fill()
            cr.move_to(14, 15)
            cr.line_to(10, 25)
            cr.line_to(18, 25)
            cr.close_path()
        elif kind == "phone":
            cr.rectangle(7, 2, 14, 24)
            cr.move_to(8, 21)
            cr.line_to(20, 21)
        else:
            cr.rectangle(2, 4, 24, 16)
            if kind == "airplay":
                cr.stroke()
                cr.move_to(14, 16)
                cr.line_to(8, 25)
                cr.line_to(20, 25)
                cr.close_path()
                cr.fill()
            else:
                cr.move_to(14, 20)
                cr.line_to(14, 25)
                cr.move_to(8, 25)
                cr.line_to(20, 25)
        cr.stroke()
        return False

    icon.connect("draw", draw)
    return icon


def heading(title, icon, exit_button):
    row = Gtk.Box(spacing=12)
    row.get_style_context().add_class("console-header")
    emblem = Gtk.Box()
    emblem.add(instrument_icon(icon))
    emblem.set_valign(Gtk.Align.CENTER)
    emblem.get_style_context().add_class("emblem")
    row.pack_start(emblem, False, False, 0)
    caption = label(title, "title")
    caption.set_ellipsize(Pango.EllipsizeMode.END)
    row.pack_start(caption, True, True, 0)
    exit_button.set_valign(Gtk.Align.CENTER)
    row.pack_end(exit_button, False, False, 0)
    return row


def section(text):
    row = Gtk.Box(spacing=12)
    row.add(label(text, "section"))
    rule = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    rule.set_valign(Gtk.Align.CENTER)
    rule.get_style_context().add_class("rule")
    row.pack_start(rule, True, True, 0)
    return row
