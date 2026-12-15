"""Private, local Wayland launcher for short-lived Remmina sessions."""

from contextlib import nullcontext
import remote_store
from remote_store import STORE, host_value
import json
import os
import re
from pathlib import Path
import signal
import socket
import sys
import subprocess
import tempfile
from threading import Thread
import uuid

from display_session import SESSION

if __name__ == "__main__":
    from display_session import wait_for_session
    session = wait_for_session()
    os.environ["WAYLAND_DISPLAY"] = str(
        Path(session["XDG_RUNTIME_DIR"]) / session["WAYLAND_DISPLAY"]
    )

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
from language import selected, tr
from console_theme import heading, install, label, section

RUN = Path("/run/pepisos-remote")
MODULE = Path("/opt/pepisos/remote_thumbnail.so")
PICTURES = Path.home() / "Pictures" / "PepisOs"
QUALITY = [("0", "Bassa"), ("1", "Media"), ("2", "Alta"), ("9", "Massima")]
def set_profile(path, fields):
    keyfile = GLib.KeyFile()
    if path.exists():
        keyfile.load_from_file(str(path), GLib.KeyFileFlags.NONE)
    for key, value in fields.items():
        keyfile.set_string("remmina", key, str(value))
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(keyfile.to_data()[0])
            handle.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def button(text, callback, primary=False):
    item = Gtk.Button(label=tr(text))
    if primary:
        item.get_style_context().add_class("primary")
    item.connect("clicked", lambda _: callback())
    return item


def combo(options, active):
    item = Gtk.ComboBoxText()
    for key, title in options:
        item.append(key, tr(title))
    item.set_active_id(active)
    return item


def column(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def placeholder(widget, cr):
    w, h = widget.get_allocated_width(), widget.get_allocated_height()
    cr.set_source_rgb(0.075, 0.115, 0.12)
    cr.paint()
    cr.save()
    cr.translate(w / 2 - 51, h / 2 - 26)
    cr.set_source_rgb(0.71, 0.57, 0.36)
    cr.set_line_width(2)
    for x, y in ((0, 0), (52, 18)):
        cr.rectangle(x, y, 48, 30)
        cr.stroke()
        cr.move_to(x + 24, y + 31)
        cr.line_to(x + 24, y + 36)
        cr.move_to(x + 15, y + 36)
        cr.line_to(x + 33, y + 36)
        cr.stroke()
    cr.set_source_rgb(0.48, 0.75, 0.63)
    cr.set_dash([3, 3])
    cr.move_to(16, 39)
    cr.line_to(16, 46)
    cr.line_to(46, 46)
    cr.stroke()
    cr.restore()
    return False


def discover_desktops():
    entries = {}
    available = False
    for service, protocol, default_port in (("_rfb._tcp", "VNC", 5900), ("_rdp._tcp", "RDP", 3389)):
        try:
            result = subprocess.run(
                ["avahi-browse", "--parsable", "--no-db-lookup", "--resolve", "--terminate", "--ignore-local", service],
                capture_output=True, timeout=5, check=True,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        available = True
        for line in result.stdout.splitlines():
            fields = line.split(b";", 9)
            if len(fields) < 9 or fields[0] != b"=" or fields[4] != service.encode():
                continue
            try:
                port = int(fields[8])
                if not 0 < port < 65536:
                    continue
                host = fields[6].decode("ascii").rstrip(".")
                endpoint = host_value(host if port == default_port else f"{host}:{port}")
                name = re.sub(rb"\\([0-9]{3})", lambda m: bytes([int(m[1])]), fields[3])
            except (UnicodeError, ValueError):
                continue
            caption = " ".join(name.decode("utf-8", "replace").split()) or host
            entries[protocol, endpoint.lower()] = (caption, protocol, endpoint)
    return available, sorted(entries.values(), key=lambda row: (row[0].casefold(), row[1], row[2]))


class ProxyFields(Gtk.Box):
    def __init__(self, values=None):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        values = values or {}
        self.previous = values
        self.enabled = Gtk.Switch(active=values.get("enabled", False))
        self.enabled.set_valign(Gtk.Align.CENTER)
        self.enabled.get_accessible().set_name(tr("Proxy HTTP CONNECT"))
        self.add(label(tr("Proxy HTTP CONNECT")))
        self.add(self.enabled)
        self.grid = Gtk.Grid(column_spacing=6)
        self.grid.set_hexpand(True)
        self.pack_start(self.grid, True, True, 0)
        self.inputs = {}
        for index, (key, title, caption, width) in enumerate((
            ("host", "Hostname o IP del proxy", "Hostname / IP", 13),
            ("port", "Porta proxy", "Porta proxy", 5),
            ("user", "Utente proxy (facoltativo)", "Utente", 9),
            ("password", "Password proxy (facoltativa)", "Password", 10),
        )):
            entry = Gtk.Entry()
            entry.set_width_chars(width)
            entry.set_hexpand(key != "port")
            entry.set_placeholder_text(tr(caption))
            entry.set_tooltip_text(tr(title))
            entry.get_accessible().set_name(tr(title))
            if key == "password":
                entry.set_visibility(False)
                entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            if key == "password" and values.get("password"):
                entry.set_placeholder_text("••••••••")
            else:
                entry.set_text(str(values.get(key, 3128 if key == "port" else "")))
            self.grid.attach(entry, index, 0, 1, 1)
            self.inputs[key] = entry
        self.forget = Gtk.ToggleButton()
        if values.get("password"):
            title = tr("Rimuovi la password salvata")
            self.forget.set_image(Gtk.Image.new_from_icon_name("edit-clear-symbolic", Gtk.IconSize.BUTTON))
            self.forget.set_tooltip_text(title)
            self.forget.get_accessible().set_name(title)
            self.grid.attach(self.forget, 4, 0, 1, 1)
        self.grid.show_all()
        self.grid.set_no_show_all(True)
        self.grid.set_visible(self.enabled.get_active())
        self.enabled.connect("notify::active", lambda *_: self.grid.set_visible(self.enabled.get_active()))

    def values(self):
        data = {k: entry.get_text() for k, entry in self.inputs.items()}
        if not self.enabled.get_active():
            try:
                return self._options(data)
            except ValueError:
                return dict(self.previous, enabled=False) if self.previous else remote_store.proxy_options({"enabled": False})
        return self._options(data)

    def _options(self, data):
        if not data["port"].isascii() or not data["port"].isdigit() or len(data["port"]) > 5:
            raise ValueError(tr("Porta proxy non valida."))
        data.update(port=int(data["port"]), enabled=self.enabled.get_active())
        if not data["password"] and not self.forget.get_active():
            data.pop("password")
        return remote_store.proxy_options(data, self.previous)


class Desktop:
    def __init__(self):
        self.proxy_proc = None
        self.book = STORE / "connections.json"
        self.rows = remote_store.read()
        self.book_stamp = self.stamp()
        self.check_count = 0
        self.proc = self.temp = self.dialog = None
        self.window = Gtk.Window(title=tr("Desktop remoto"))
        self.window.connect("delete-event", lambda *_: self.leave())
        self.window.connect("key-press-event", self.key)
        root = column(9)
        root.set_border_width(18)
        self.body = root
        self.layers = Gtk.Overlay()
        self.window.add(self.layers)
        self.layers.add(root)
        header = heading(tr("Desktop remoto"), "desktop", button("Torna alla console", self.leave))
        root.pack_start(header, False, False, 0)
        settings = column(8)
        settings.get_style_context().add_class("plate")
        root.pack_start(settings, False, False, 0)
        settings.add(section(tr("Connessione veloce")))
        quick = Gtk.Box(spacing=8)
        settings.add(quick)
        self.host = Gtk.Entry()
        self.host.set_placeholder_text(tr("Hostname o indirizzo IP"))
        self.host.connect("activate", lambda _: self.quick(False))
        quick.pack_start(self.host, True, True, 0)
        self.proto = combo([("RDP", "RDP"), ("VNC", "VNC")], "RDP")
        for widget in (
            self.proto,
            button("Connetti", lambda: self.quick(False), True),
            button("Salva…", lambda: self.quick(True)),
        ):
            quick.pack_start(widget, False, False, 0)
        self.quick_proxy = ProxyFields()
        settings.add(self.quick_proxy)
        found = Gtk.Box(spacing=8)
        settings.add(found)
        found.pack_start(label(tr("Rilevati in rete"), "muted"), False, False, 0)
        self.nearby = Gtk.ComboBoxText()
        cell = self.nearby.get_cells()[0]
        cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        cell.set_property("max-width-chars", 45)
        found.pack_start(self.nearby, False, False, 0)
        self.nearby.connect("changed", self.choose_nearby)
        self.discovery = None
        self.scanning = False
        self.nearby.append_text(tr("Ricerca in corso…"))
        self.nearby.set_active(0)
        self.nearby.set_sensitive(False)
        self.message = label("", "error")
        self.message.set_no_show_all(True)
        self.message.connect("notify::label", lambda item, *_: item.set_visible(bool(item.get_text())))
        root.pack_start(self.message, False, False, 0)
        root.pack_start(section(tr("Connessioni salvate")), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root.pack_start(scroll, True, True, 0)
        self.cards = Gtk.FlowBox()
        self.cards.set_selection_mode(Gtk.SelectionMode.NONE)
        self.cards.set_min_children_per_line(1)
        self.cards.set_max_children_per_line(30)
        self.cards.set_halign(Gtk.Align.START)
        self.cards.set_homogeneous(True)
        self.cards.set_column_spacing(12)
        self.cards.set_row_spacing(10)
        self.cards.set_valign(Gtk.Align.START)
        scroll.add(self.cards)
        self.refresh()
        self.window.fullscreen()
        self.window.show_all()
        self.host.grab_focus()
        GLib.timeout_add(200, self.poll)
        self.scan_network()
        GLib.timeout_add_seconds(30, self.scan_network)

    def scan_network(self):
        if not self.scanning and not self.proc and not self.dialog:
            self.scanning = True

            def scan():
                GLib.idle_add(self.show_nearby, *discover_desktops())

            Thread(target=scan, daemon=True).start()
        return True

    def show_nearby(self, available, entries):
        self.scanning = False
        if self.nearby.get_property("popup-shown") or self.discovery == (available, entries):
            return False
        self.discovery = available, entries
        self.nearby.remove_all()
        if entries:
            title = "Scegli un dispositivo…"
        else:
            title = "Nessun servizio VNC o RDP annunciato" if available else "Ricerca di rete non disponibile"
        self.nearby.append_text(tr(title))
        for name, protocol, host in entries:
            self.nearby.append_text(f"{name} · {protocol} · {host}")
        self.nearby.set_active(0)
        self.nearby.set_sensitive(bool(entries))
        return False

    def choose_nearby(self, combo):
        index = combo.get_active()
        if index > 0 and self.discovery:
            _, protocol, host = self.discovery[1][index - 1]
            self.host.set_text(host)
            self.proto.set_active_id(protocol)
            self.message.set_text("")
            combo.set_active(0)

    def key(self, widget, event):
        if event.keyval == Gdk.KEY_Escape and self.dialog:
            self.close_popup()
            return True
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_F4) and not self.dialog:
            self.leave()
            return True
        return False

    def leave(self):
        if self.proc:
            self.disconnect()
        else:
            Gtk.main_quit()
        return True

    def popup(self, title):
        # A separate transient window can be obscured by the fullscreen compositor.
        shade = Gtk.EventBox()
        shade.get_style_context().add_class("modal-shade")
        card = column(10)
        card.get_style_context().add_class("editor")
        card.set_valign(Gtk.Align.CENTER)
        card.set_halign(Gtk.Align.CENTER)
        card.pack_start(label(tr(title), "section"), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(card)
        shade.add(scroll)
        self.body.set_sensitive(False)
        self.layers.add_overlay(shade)
        self.dialog = shade
        return card

    def close_popup(self):
        self.dialog.destroy()
        self.dialog = None
        self.body.set_sensitive(True)
        self.host.grab_focus()

    def stamp(self):
        try:
            st = self.book.stat()
            return st.st_ino, st.st_mtime_ns
        except FileNotFoundError:
            return None

    def reload(self):
        self.book_stamp = self.stamp()
        self.rows = remote_store.read()
        self.refresh()

    def refresh(self):
        for old in self.cards.get_children():
            self.cards.remove(old)
        for key, row in self.rows.items():
            card = column(6)
            card.set_size_request(248, -1)
            card.get_style_context().add_class("card")
            photo = Gtk.Button()
            photo.set_tooltip_text(tr("Apri connessione"))
            photo.connect("clicked", lambda _, k=key: self.connect(self.rows[k], k))
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(self.thumbnail(key)), 200, 112, True
                )
                picture = Gtk.Image.new_from_pixbuf(pix)
            except GLib.Error:
                picture = Gtk.DrawingArea()
                picture.connect("draw", placeholder)
            picture.set_size_request(200, 112)
            photo.add(picture)
            card.pack_start(photo, False, False, 0)
            for title, style in (
                (row["name"], "card-title"),
                (row["host"], None),
                (row["protocol"], "muted"),
            ):
                if title:
                    item = label(title, style)
                    item.set_ellipsize(3)
                    item.set_max_width_chars(23)
                    item.set_tooltip_text(title)
                    card.pack_start(item, False, False, 0)
            actions = Gtk.Box(spacing=5)
            actions.add(button("Modifica", lambda k=key: self.edit(dict(self.rows[k]), k)))
            actions.add(button("Elimina", lambda k=key: self.remove(k)))
            card.pack_end(actions, False, False, 0)
            self.cards.add(card)
        self.cards.show_all()

    def thumbnail(self, key):
        return STORE / (str(uuid.UUID(key)) + ".png")

    def quick(self, save):
        host = self.host.get_text().strip()
        if not save:
            try:
                host = host_value(host)
            except ValueError as exc:
                self.message.set_text(str(exc))
                self.host.grab_focus()
                return
        self.message.set_text("")
        row = dict(
            host=host,
            protocol=self.proto.get_active_id(),
            name="",
            scale="local",
            quality="2",
            share=False,
        )
        try:
            row["proxy"] = self.quick_proxy.values()
        except ValueError as exc:
            self.message.set_text(str(exc))
            return
        if save:
            self.edit(row)
        else:
            self.connect(row)

    def remove(self, key):
        original = self.rows[key]
        card = self.popup("Elimina connessione")
        card.add(label(original["name"] or original["host"]))
        actions = Gtk.Box(spacing=8)

        def confirm():
            try:
                remote_store.change("delete", key, expected=original)
            except (OSError, ValueError) as exc:
                self.message.set_text(str(exc))
            self.close_popup()
            self.reload()

        cancel = button("Annulla", self.close_popup)
        actions.add(cancel)
        actions.add(button("Elimina", confirm))
        card.add(actions)
        self.dialog.show_all()
        cancel.grab_focus()

    def edit(self, row, key=None):
        card = self.popup("Modifica connessione" if key else "Salva connessione")
        grid = Gtk.Grid(column_spacing=16, row_spacing=10)
        card.add(grid)
        host = Gtk.Entry(text=row["host"])
        name = Gtk.Entry(text=row["name"])
        name.set_max_length(80)
        proto = combo([("VNC", "VNC"), ("RDP", "RDP")], row["protocol"])
        scale = combo(
            [("local", "Adatta localmente"), ("remote", "Ridimensiona il desktop remoto")],
            row["scale"],
        )
        quality = combo(QUALITY, row["quality"])
        share = Gtk.ToggleButton()
        share.set_active(row["share"])
        contents = Gtk.Box(spacing=10)
        share.add(contents)
        contents.pack_start(label(tr("Condividi la mia home")), True, True, 0)
        state = label("")
        contents.add(state)
        track = Gtk.Box()
        track.get_style_context().add_class("home-track")
        track.set_valign(Gtk.Align.CENTER)
        knob = Gtk.DrawingArea()
        knob.get_style_context().add_class("home-knob")
        track.pack_start(knob, True, True, 0)
        contents.add(track)
        for i, (title, w) in enumerate(
            [
                ("Hostname o indirizzo IP", host),
                ("Protocollo", proto),
                ("Nome (facoltativo)", name),
                ("Risoluzione", scale),
                ("Qualità", quality),

            ]
        ):
            grid.attach(label(tr(title)), 0, i, 1, 1)
            grid.attach(w, 1, i, 1, 1)

        grid.attach(share, 0, 5, 2, 1)
        hint = label("", "muted")
        grid.attach(hint, 0, 6, 2, 1)

        def supports_share(*_):
            available = proto.get_active_id() == "RDP"
            share.set_sensitive(available)
            active = available and share.get_active()
            knob.set_halign(Gtk.Align.END if active else Gtk.Align.START)
            state.set_text(tr(("Attivata" if active else "Disattivata") if available else "Solo RDP"))
            hint.set_text("" if available else tr("Puoi ricordare la password al primo accesso VNC."))

        share.connect("toggled", supports_share)
        proto.connect("changed", supports_share)
        supports_share()
        error = label("", "error")
        proxy = ProxyFields(row.get("proxy"))
        grid.attach(proxy, 0, 7, 2, 1)
        grid.attach(error, 0, 8, 2, 1)
        def submit(connect=False):
            try:
                new = dict(
                    host=host_value(host.get_text()),
                    protocol=proto.get_active_id(),
                    name=name.get_text().strip(),
                    quality=quality.get_active_id(),
                    scale=scale.get_active_id(),
                    proxy=proxy.values(),
                    share=proto.get_active_id() == "RDP" and share.get_active(),
                )
                ident = remote_store.change("update" if key else "create", key, new, row if key else None)
            except (ValueError, OSError) as exc:
                error.set_text(str(exc))
                return
            self.close_popup()
            self.reload()
            if connect:
                self.connect(self.rows[ident], ident)

        actions = Gtk.Box(spacing=8)
        actions.add(button("Annulla", self.close_popup))
        actions.add(button("Salva", submit, True))
        actions.add(button("Salva e connetti", lambda: submit(True)))
        card.add(actions)
        self.dialog.show_all()
        (name if row["host"] else host).grab_focus()

    def start_proxy(self, row, work, fields):
        rdp = row["protocol"] == "RDP"
        with socket.socket(socket.AF_INET if rdp else socket.AF_UNIX) as listener:
            if rdp:
                listener.bind(("127.0.0.1", 0))
                fields.update(proxy_type="socks5", proxy_hostname="127.0.0.1",
                              proxy_port=listener.getsockname()[1], useproxyenv=0)
            else:
                path = work / "vnc.sock"
                listener.bind(str(path))
                fields["server"] = "unix://" + str(path)
            listener.listen(4)
            self.proxy_proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("remote_proxy.py")),
                 str(listener.fileno()), str(work / "proxy-status")],
                pass_fds=(listener.fileno(),), stdin=subprocess.PIPE, text=True,
            )
        self.proxy_address = f'{row["proxy"]["host"]}:{row["proxy"]["port"]}'
        with self.proxy_proc.stdin as stream:
            json.dump({key: row[key] for key in ("host", "protocol", "proxy")}, stream)

    def stop_proxy(self):
        if self.proxy_proc:
            self.proxy_proc.terminate()
            self.proxy_proc.wait()
            self.proxy_proc = None

    def connect(self, row, key=None):
        if self.proc:
            return
        try:
            self.temp = tempfile.TemporaryDirectory(dir=RUN)
            work = Path(self.temp.name)
            PICTURES.mkdir(mode=0o700, parents=True, exist_ok=True)
            fields = dict(
                name=row["host"],
                server=row["host"],
                protocol=row["protocol"],
                viewmode=4,
                scale=2 if row["scale"] == "remote" else 1,
                resolution_mode=1,
                quality=row["quality"],
                colordepth=32,
                disablepasswordstoring=int(key is None),
            )
            if row["protocol"] == "RDP":
                fields["security"] = ""  # Remmina's Automatic negotiation setting.
                # Override mutable settings every time a persistent profile is opened.
                fields["drive"] = "Home," + str(Path.home()) if row["share"] else ""
                fields.update(proxy_type="no_proxy", proxy_hostname="", proxy_port=0, useproxyenv=0)
            if row.get("proxy", {}).get("enabled"):
                self.start_proxy(row, work, fields)
            location = remote_store.profile_directory(key, row["host"], row["protocol"]) if key is not None else nullcontext(work)
            with location as directory:
                config = directory / "config"
                cfg = config / "remmina"
                cfg.mkdir(mode=0o700, parents=True, exist_ok=True)
                if not (cfg / "remmina.pref").exists():
                    (cfg / "remmina.pref").write_text(
                        "[remmina_pref]\nconfirm_close=false\nrecent_maximum=0\n"
                        "disable_tray_icon=true\nfloating_toolbar_placement=0\nfullscreen_toolbar_visibility=0\n"
                        "screenshot_name=Desktop_%Y%m%d-%H%M%S\nscreenshot_path=" + str(PICTURES) + "\n"
                    )
                if key is not None and row["protocol"] == "RDP":
                    certs = STORE / "certificates"
                    certs.mkdir(mode=0o700, exist_ok=True)
                    trust = config / "freerdp"
                    if not trust.is_symlink():
                        trust.symlink_to(certs)
                profile = directory / "session.remmina"
                set_profile(profile, fields)
            env = dict(
                os.environ,
                XDG_CONFIG_HOME=str(config),
                XDG_CACHE_HOME=str(work / "cache"),
                XDG_DATA_HOME=str(work / "data"),
                XDG_STATE_HOME=str(work / "state"),
                GTK_MODULES=str(MODULE),
                PEPIS_REMOTE_PICTURES=str(PICTURES),
                LANGUAGE=selected(),
                XDG_CURRENT_DESKTOP="sway",
            )
            if key:
                env["PEPIS_REMOTE_PREVIEW"] = str(self.thumbnail(key))
            self.proc = subprocess.Popen(
                [
                    "/usr/bin/remmina",
                    "--no-tray-icon",
                    "--disable-toolbar",
                    "--enable-fullscreen",
                    "--disable-stats",
                    "--disable-news",
                    "-c",
                    str(profile),
                ],
                env=env,
            )
        except (ValueError, OSError, GLib.Error) as exc:
            self.stop_proxy()
            self.message.set_text(str(exc))
            if self.temp:
                self.temp.cleanup()
                self.temp = None
            return
        self.window.hide()

    def disconnect(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGUSR1)
            proc = self.proc

            def fallback():
                if proc.poll() is None:
                    proc.terminate()
                return False

            GLib.timeout_add_seconds(4, fallback)

    def poll(self):
        self.check_count += 1
        if not self.proc and self.check_count % 5 == 0 and self.stamp() != self.book_stamp:
            self.reload()
        stop = RUN / "exit"
        if stop.exists():
            stop.unlink(missing_ok=True)
            self.leave()
        if self.proc and self.proc.poll() is not None:
            code = self.proc.returncode
            self.proc = None
            error_file = Path(self.temp.name) / "proxy-status"
            self.stop_proxy()
            message = "Sessione terminata." if code == 0 else "Connessione chiusa o non riuscita."
            if error_file.exists():
                status = error_file.read_text()
                if status == "unreachable":
                    message = tr("Proxy irraggiungibile ({proxy}). Verifica hostname e porta.").format(proxy=self.proxy_address)
                else:
                    message = {"403": "Il proxy ha negato la connessione.",
                           "407": "Il proxy richiede credenziali valide."}.get(status, "Connessione tramite proxy non riuscita.")
            self.temp.cleanup()
            self.temp = None
            self.message.set_text(tr(message))
            self.refresh()
            self.window.show_all()
            self.window.present()
        return True


def main():
    os.umask(0o077)
    Gtk.init([])
    if '--check-display' in sys.argv:
        return
    install()
    Desktop()
    Gtk.main()


if __name__ == "__main__":
    main()
