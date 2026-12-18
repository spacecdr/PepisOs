#!/usr/bin/python3
"""Short native guide displayed from the EmulationStation tools menu."""
import select,time
from PIL import Image,ImageDraw
from dashboard import Dashboard,E,txt,panel,gear,C
from gpu_display import GPUDisplay
ui=Dashboard(False);gpu=GPUDisplay(1920,1080);im=Image.new('RGB',(1280,720),C['bg']);d=ImageDraw.Draw(im)
panel(d,(30,25,1250,695),True);gear(d,1150,90,54)
txt(d,(65,55),'OFFICINA RETROGAMING',33,'gold','serif')
lines=[('I GIOCHI','Copia le ROM nelle sottocartelle di /var/lib/pepisos/retro/roms.'),('I BIOS','Inserisci i BIOS necessari in /var/lib/pepisos/retro/bios.'),('I SALVATAGGI','Salvataggi e stati sono in retro/saves e retro/states.'),('MENU E CONTROLLI','Frecce + INVIO navigano. F1 apre il menu di EmulationStation.'),('DURANTE IL GIOCO','Frecce: movimento. ASDZXC: azioni. 1: Start. 2: credito. Esc: esci.'),('GAMEPAD','Pad comuni rilevati automaticamente. Nel gioco SELECT + START esce.'),('TORNA ALLA CONSOLE','F4 torna alla home. F1 apre il menu del programma attivo.')]
for n,(title,body) in enumerate(lines):
 y=132+n*68;txt(d,(65,y),title,14,'brass','bold');txt(d,(65,y+25),body,19,'ink',maxw=1135)
txt(d,(65,652),'INVIO, ESC o click per tornare a EmulationStation',18,'gold')
gpu.upload(im.tobytes('raw','RGBX'))
try:
 while ui.running:
  if time.monotonic()-ui.last_device>2:ui.input_devices();ui.last_device=time.monotonic()
  for dev in select.select(list(ui.devices.values()),[],[],0)[0] if ui.devices else []:
   try:
    for event in dev.read():
     if event.type==E.EV_KEY and event.value==1 and event.code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_ESC,E.BTN_LEFT):ui.running=False
     else:ui.event(dev,event)
   except OSError:pass
  gpu.present(ui.visible_cursor())
finally:ui.running=False;ui.release_inputs();gpu.close()
