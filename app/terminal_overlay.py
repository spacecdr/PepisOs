#!/usr/bin/python3
from language import tr
"""A local login shell above the active Wayland surface."""
import os
from pathlib import Path
import json
session = json.loads(Path('/run/pepisos-wayland/session.json').read_text())
os.environ['WAYLAND_DISPLAY'] = str(Path(session['XDG_RUNTIME_DIR']) / session['WAYLAND_DISPLAY'])
os.environ['GDK_BACKEND'] = 'wayland'
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
gi.require_version('Vte', '2.91')
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell as Layer, Pango, Vte


def rgba(value):
    color = Gdk.RGBA()
    color.parse(value)
    return color


def main():
    Gtk.init([])
    window = Gtk.Window()
    window.set_title(tr('PepisOs · Terminale'))
    window.set_visual(window.get_screen().get_rgba_visual())
    style = Gtk.CssProvider()
    style.load_from_data(b'window {background:transparent} headerbar {background:#192326;color:#e8c788} button {color:#e8c788;background:#192326}')
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Layer.init_for_window(window)
    Layer.set_namespace(window, 'pepisos-terminal')
    Layer.set_layer(window, Layer.Layer.OVERLAY)
    Layer.set_keyboard_mode(window, Layer.KeyboardMode.EXCLUSIVE)
    for edge in (Layer.Edge.TOP,Layer.Edge.LEFT,Layer.Edge.BOTTOM,Layer.Edge.RIGHT):
        Layer.set_anchor(window,edge,True)
    layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.HeaderBar(title=tr('PepisOs · Terminale'))
    close = Gtk.Button(label=tr('Chiudi'))
    close.connect('clicked',lambda *_: window.destroy())
    bar.pack_end(close)
    layout.pack_start(bar,False,False,0)
    term = Vte.Terminal()
    term.set_color_foreground(rgba('#f3e7ce'))
    term.set_color_background(rgba('rgba(10,16,18,0.82)'))
    term.set_font(Pango.FontDescription('DejaVu Sans Mono 13'))
    layout.pack_start(term,True,True,0)
    window.add(layout)
    term.connect('child-exited',lambda *_: window.destroy())
    window.connect('destroy',Gtk.main_quit)
    window.show_all()
    term.grab_focus()
    term.spawn_sync(Vte.PtyFlags.DEFAULT,os.path.expanduser('~'),['/bin/bash','-l'],
                    None,GLib.SpawnFlags.DEFAULT,None,None,None)
    Gtk.main()


if __name__ == '__main__':
    main()
