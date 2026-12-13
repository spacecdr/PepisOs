#!/usr/bin/python3
"""Receiver controls on the background layer beneath incoming video."""
import json
import threading
import urllib.request

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import GLib, Gtk, GtkLayerShell, Pango

from console_theme import heading, install, instrument_icon, label, section
from language import tr
from ota_common import local_open

API = "http://127.0.0.1/api/cast"


class Receiver:
    def __init__(self):
        self.base = Gtk.Window(title="PepisOs · Telegrafo senza fili")
        GtkLayerShell.init_for_window(self.base)
        GtkLayerShell.set_namespace(self.base, "pepisos-cast-instructions")
        GtkLayerShell.set_layer(self.base, GtkLayerShell.Layer.BOTTOM)
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(self.base, edge, True)
        GtkLayerShell.set_keyboard_mode(self.base, GtkLayerShell.KeyboardMode.ON_DEMAND)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_border_width(18)
        self.base.add(root)
        exit_button = Gtk.Button(label=tr("Torna alla console"))
        exit_button.connect("clicked", lambda *_: self.send({"action": "exit"}))
        root.pack_start(heading(tr("Ricezione"), "receiver", exit_button), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root.pack_start(scroll, True, True, 0)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_valign(Gtk.Align.CENTER)
        scroll.add(body)
        body.add(section(tr("PepisOs · Telegrafo")))
        body.add(label(tr("Collega il dispositivo alla stessa rete di PepisOs."), "muted"))
        self.cards = Gtk.Box(spacing=12, homogeneous=True)
        self.buttons = {}
        for mode, title, icon, notes in (
            ("airplay", "AirPlay", "airplay", (
                "Su iPhone apri Centro di Controllo → Duplica schermo e scegli PepisOs · Telegrafo.",
                "Da YouTube scegli Trasmetti → AirPlay e Bluetooth.",
            )),
            ("dlna", "Android / DLNA", "phone", (
                "Da un’app DLNA come BubbleUPnP scegli PepisOs · Telegrafo per inviare audio o video.",
                "Per duplicare lo schermo, apri Ricezione dal pannello web.",
            )),
        ):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.get_style_context().add_class("plate")
            top = Gtk.Box(spacing=8)
            top.add(instrument_icon(icon))
            top.add(label(title, "section"))
            card.add(top)
            for note in notes:
                text = label(tr(note))
                text.set_line_wrap(True)
                text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                text.set_max_width_chars(55)
                card.pack_start(text, False, False, 0)
            control = Gtk.Button(label=tr("Attiva AirPlay" if mode == "airplay" else "Attiva DLNA"))
            control.set_halign(Gtk.Align.START)
            control.connect("clicked", lambda _, m=mode: self.send({"action": "open", "mode": m}))
            card.pack_end(control, False, False, 0)
            self.buttons[mode] = control
            self.cards.pack_start(card, True, True, 0)
        body.add(self.cards)
        self.base.connect("size-allocate", self.layout)
        self.status = label(tr("In attesa"), "status")
        self.status.set_line_wrap(True)
        body.add(self.status)
        footer = Gtk.Box(spacing=12)
        footer.pack_start(label("http://pepisos.local/#cast", "address"), True, True, 0)
        footer.add(label(tr("Esc o Ctrl+Alt+Q per uscire"), "muted"))
        root.pack_end(footer, False, False, 0)
        self.base.connect("destroy", Gtk.main_quit)
        self.base.show_all()
        self.poll()
        GLib.timeout_add_seconds(2, self.poll)

    def layout(self, widget, allocation):
        direction = Gtk.Orientation.VERTICAL if allocation.width < 700 else Gtk.Orientation.HORIZONTAL
        if self.cards.get_orientation() != direction:
            self.cards.set_orientation(direction)

    def send(self, data):
        def work():
            try:
                request = urllib.request.Request(API, json.dumps(data).encode(), {"Content-Type": "application/json"})
                local_open(request, timeout=5).close()
            except OSError:
                GLib.idle_add(self.status.set_text, tr("Comando non riuscito"))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            with local_open(API, timeout=1) as response:
                state = json.load(response)
            mode = state.get("mode")
            self.status.set_text(" · ".join(({"airplay": "AirPlay", "dlna": "DLNA", "android": "Android"}.get(mode, tr("In attesa")), tr(state.get("message") or "Pronto"))))
            for key, control in self.buttons.items():
                style = control.get_style_context()
                if mode == key:
                    style.add_class("primary")
                else:
                    style.remove_class("primary")
        except (OSError, ValueError):
            self.status.set_text(tr("Stato ricevitore non disponibile"))
        return True


if __name__ == "__main__":
    install()
    Receiver()
    Gtk.main()
