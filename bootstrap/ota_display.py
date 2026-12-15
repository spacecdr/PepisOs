"""Keep the progress panel visible while the dashboard and HTTP services restart."""
import os
from display_session import apply
from ota_common import snapshot

def main():
    if not apply():return
    os.environ['GDK_BACKEND']='wayland'
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GLib
    from console_theme import install
    from language import tr
    if not Gtk.init_check()[0]:return
    install()
    window=Gtk.Window(title='PepisOs')
    window.set_deletable(False)
    window.connect('delete-event',lambda *_:True)
    window.fullscreen()
    center=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=22)
    center.set_halign(Gtk.Align.CENTER)
    center.set_valign(Gtk.Align.CENTER)
    center.set_border_width(28)
    heading=Gtk.Label(label=tr('AGGIORNAMENTO PEPISOS'))
    heading.get_style_context().add_class('heading')
    stage=Gtk.Label()
    bar=Gtk.ProgressBar(show_text=True)
    for widget in (heading,stage,bar,Gtk.Label(label=tr('Attendi il completamento. Non spegnere il computer.'))):
        center.pack_start(widget,False,False,0)
    window.add(center)
    def refresh():
        state=snapshot()
        if state.get('phase')!='installing':
            Gtk.main_quit()
            return False
        stage.set_text(tr(state.get('stage') or 'Preparazione in corso'))
        bar.set_fraction(min(1,max(0,state.get('progress',3)/100)))
        return True
    if snapshot().get('phase')!='installing':return
    window.show_all()
    GLib.timeout_add(250,refresh)
    Gtk.main()

if __name__=='__main__':main()
