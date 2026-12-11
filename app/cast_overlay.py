#!/usr/bin/python3
"""Receiver instructions and controls underneath incoming Wayland video."""
from ota_common import local_open
from language import tr
import gi,json,urllib.request,threading
gi.require_version('Gtk','3.0');gi.require_version('GtkLayerShell','0.1')
from gi.repository import Gtk,Gdk,GtkLayerShell,GLib
css=Gtk.CssProvider();css.load_from_data(b'window{background:#101719;color:#e8c788} label{color:#e8c788} button{color:#e8c788;background:#192326;border:1px solid #ba9456;border-radius:8px;padding:10px 16px} .title{font-size:38px;color:#e8c788} .instructions{font-size:22px}');Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
base=Gtk.Window();base.set_title('PepisOs · Telegrafo senza fili');GtkLayerShell.init_for_window(base)
GtkLayerShell.set_namespace(base,'pepisos-cast-instructions')
GtkLayerShell.set_layer(base,GtkLayerShell.Layer.BOTTOM)
for edge in (GtkLayerShell.Edge.TOP,GtkLayerShell.Edge.BOTTOM,GtkLayerShell.Edge.LEFT,GtkLayerShell.Edge.RIGHT):
 GtkLayerShell.set_anchor(base,edge,True)
GtkLayerShell.set_keyboard_mode(base,GtkLayerShell.KeyboardMode.ON_DEMAND)
box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=25);box.set_margin_start(80);box.set_margin_end(80);base.add(box)
for text,style in [('⚙  IL TELEGRAFO SENZA FILI','title'),('PepisOs · Telegrafo','title'),('Collega telefono e PepisOs alla stessa rete Wi-Fi.','instructions'),('iPHONE — Centro di Controllo → Duplica schermo → PepisOs · Telegrafo\nYouTube → Trasmetti → AirPlay e Bluetooth → PepisOs · Telegrafo','instructions'),('ANDROID — Audio/video con un’app DLNA, ad esempio BubbleUPnP.\nPer duplicare tutto lo schermo: pannello web → Ricezione.','instructions'),('Pannello: http://pepisos.local/telegrafo#cast\nUscita: Esc, Ctrl+Alt+Q oppure pulsante in alto.','instructions')]:
 label=Gtk.Label(label=tr(text));label.set_line_wrap(True);label.set_justify(Gtk.Justification.CENTER);label.get_style_context().add_class(style);box.pack_start(label,True,True,0)
buttons=Gtk.Box(spacing=12)
buttons.set_border_width(5)
box.pack_start(buttons,False,False,0)
box.reorder_child(buttons,0)
status=Gtk.Label(label='Ricezione')
def send(data):
 def work():
  try:local_open(urllib.request.Request('http://127.0.0.1/api/cast',json.dumps(data).encode(),{'Content-Type':'application/json'}),timeout=5).close()
  except Exception:GLib.idle_add(status.set_text,'Comando non riuscito')
 threading.Thread(target=work,daemon=True).start()
for label,data in [('⚙ AirPlay',{'action':'open','mode':'airplay'}),('⚙ Android / DLNA',{'action':'open','mode':'dlna'}),('✕ Esci alla console',{'action':'exit'})]:
 b=Gtk.Button(label=tr(label));b.connect('clicked',lambda _,d=data:send(d));buttons.pack_start(b,False,False,0)
buttons.pack_end(status,False,False,0)
def poll():
 try:
  s=json.loads(local_open('http://127.0.0.1/api/cast',timeout=1).read());status.set_text({'airplay':'AIRPLAY','dlna':'DLNA','android':'ANDROID'}.get(s.get('mode'),'ATTESA')+' · '+(s.get('message') or 'Pronto'))
 except Exception:pass
 return True
base.connect('destroy',Gtk.main_quit);base.show_all();GLib.timeout_add_seconds(2,poll);Gtk.main()
