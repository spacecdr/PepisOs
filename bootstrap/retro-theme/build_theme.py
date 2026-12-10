#!/usr/bin/python3
"""Install a complete ES theme, including automatic collections, without ROM edits."""
from pathlib import Path
import math,shutil,xml.etree.ElementTree as X
from PIL import Image,ImageDraw,ImageFont
ROOT=Path('/var/lib/pepisos/retro/.emulationstation');DEST=ROOT/'themes/pepisos';SRC=Path(__file__).parent
DEST.mkdir(parents=True,exist_ok=True)
font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf';bold='/opt/pepisos/fonts/steamwreck/Steamwreck.otf'
if not Path(bold).is_file():bold='/opt/pepisos/fonts/pirataone/PirataOne-Regular.ttf'
def svg_background(system=False):
 pieces=['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"><rect width="1920" height="1080" fill="#101719"/>']
 for y in range(0,1080,8):pieces.append(f'<path d="M0 {y}H1920" stroke="#162023"/>')
 pieces+=['<rect x="26" y="24" width="1868" height="1030" rx="24" fill="none" stroke="#9b613d" stroke-width="3"/>','<path d="M76 198H1844 M76 946H1844" stroke="#9b613d" stroke-width="2"/>']
 boxes=[(70,250,1780,555)] if system else [(70,250,1095,670),(1200,250,650,670)]
 for x,y,w,h in boxes:
  pieces.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#192326" stroke="#775035" stroke-width="2"/>')
  for xx in (x+15,x+w-15):
   for yy in (y+15,y+h-15):pieces.append(f'<circle cx="{xx}" cy="{yy}" r="4" fill="#ba9456"/>')
 pieces.append('</svg>');return ''.join(pieces)
(DEST/'background-list.svg').write_text(svg_background());(DEST/'background-system.svg').write_text(svg_background(True))
star='<polygon points="120,22 145,88 216,91 161,137 178,207 120,166 62,207 79,137 24,91 95,88" fill="#e8c788"/>'
clock='<circle cx="120" cy="120" r="90" fill="none" stroke="#e8c788" stroke-width="10"/><path d="M120 52V120L164 148" stroke="#e8c788" stroke-width="12" fill="none"/>'
pad='<rect x="24" y="64" width="192" height="120" rx="35" fill="none" stroke="#e8c788" stroke-width="9"/><path d="M52 123H104 M78 97V149" stroke="#e8c788" stroke-width="9"/><circle cx="160" cy="108" r="10" fill="#ba9456"/><circle cx="186" cy="139" r="10" fill="#9b613d"/>'
def emblem(kind):return '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240">'+({'star':star,'clock':clock}.get(kind,pad))+'</svg>'
(DEST/'emblem.svg').write_text(emblem('pad'))
(DEST/'star.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 240 240">'+star+'</svg>')
shutil.copy2(SRC/'theme.xml',DEST/'theme.xml')
systems=[(n.findtext('theme',n.findtext('name')),n.findtext('fullname'),'pad','LA TUA SALA GIOCHI') for n in X.parse(ROOT/'es_systems.cfg').findall('system')]
systems += [('retropie','OFFICINA','pad','STRUMENTI DI BORDO'),('auto-favorites','PREFERITI','star','I TUOI GIOCHI DEL CUORE'),('auto-lastplayed','RECENTI','clock','RIPRENDI L’ULTIMA PARTITA'),('auto-allgames','TUTTI I GIOCHI','pad','L’ARCHIVIO COMPLETO'),('auto-random','A SORPRESA','pad','SCEGLI LA PROSSIMA AVVENTURA'),('custom-collections','COLLEZIONI','star','LE TUE RACCOLTE')]
for name,title,kind,subtitle in systems:
 folder=DEST/name;folder.mkdir(exist_ok=True)
 # Native ES text handles headers; carousel cards are PNG so SVG font support is irrelevant.
 im=Image.new('RGBA',(700,400));d=ImageDraw.Draw(im);d.rounded_rectangle((8,8,692,392),26,fill='#182326',outline='#ba9456',width=4)
 d.rounded_rectangle((20,20,680,380),18,outline='#9b613d',width=2)
 for cx,cy in ((35,35),(665,35),(35,365),(665,365)):d.ellipse((cx-4,cy-4,cx+4,cy+4),fill='#ba9456')
 if kind=='star':
  points=[]
  for i in range(10):
   a=-math.pi/2+i*math.pi/5;r=76 if i%2==0 else 34;points.append((350+math.cos(a)*r,130+math.sin(a)*r))
  d.polygon(points,fill='#e8c788')
 elif kind=='clock':
  d.ellipse((278,58,422,202),outline='#e8c788',width=7);d.line((350,80,350,130,385,153),fill='#e8c788',width=8)
 else:
  d.rounded_rectangle((240,76,460,182),28,outline='#e8c788',width=6);d.line((265,128,320,128),fill='#e8c788',width=7);d.line((292,101,292,155),fill='#e8c788',width=7);d.ellipse((384,106,402,124),fill='#ba9456');d.ellipse((415,137,433,155),fill='#9b613d')
 size=55
 while size>22:
  f=ImageFont.truetype(bold,size)
  if d.textlength(title.upper(),font=f)<620:break
  size-=1
 d.text((352,267),title.upper(),font=f,fill='#100b08',anchor='mm')
 d.text((351,266),title.upper(),font=f,fill='#61412c',anchor='mm')
 d.text((350,263),title.upper(),font=f,fill='#e8c788',anchor='mm');d.text((350,322),subtitle,font=ImageFont.truetype(font,18),fill='#a3aa9f',anchor='mm');im.save(folder/'logo.png')
 (folder/'emblem.svg').write_text(emblem(kind))
 theme=X.Element('theme');X.SubElement(theme,'formatVersion').text='6';X.SubElement(theme,'include').text='../theme.xml'
 v=X.SubElement(theme,'view',{'name':'system'});img=X.SubElement(v,'image',{'name':'logo'});X.SubElement(img,'path').text='./logo.png'
 v=X.SubElement(theme,'view',{'name':'basic,detailed'});t=X.SubElement(v,'text',{'name':'logoText'});X.SubElement(t,'text').text=title.upper()
 shadow=X.SubElement(v,'text',{'name':'logoShadow','extra':'true'})
 X.SubElement(shadow,'text').text=title.upper()
 image=X.SubElement(v,'image',{'name':'emblem','extra':'true'});X.SubElement(image,'path').text='./emblem.svg'
 X.indent(theme);X.ElementTree(theme).write(folder/'theme.xml',encoding='utf-8',xml_declaration=True)
print('Tema generato:',len(systems),'sistemi e collezioni, nessuna ROM modificata')
