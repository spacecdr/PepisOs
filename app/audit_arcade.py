#!/usr/bin/python3
"""Index local arcade archives against official DAT metadata, without changing ROMs."""
import json,pathlib,xml.etree.ElementTree as X,zipfile
ROOT=pathlib.Path('/var/lib/pepisos/retro')
ROMS=ROOT/'roms/mame-mame4all'
META=pathlib.Path('/opt/pepisos/retro-metadata')
catalogs={core:{g.get('name'):g for g in X.parse(META/(core+'.dat')).findall('.//game')} for core in ('mame2000','mame2003')}
archives={};errors={}
for p in ROMS.glob('*.zip'):
 try:
  with zipfile.ZipFile(p) as z:archives[p.stem]={(i.CRC,i.file_size) for i in z.infolist()}
 except (zipfile.BadZipFile,OSError) as e:errors[p.stem]=type(e).__name__
def available(name,catalog,seen=None):
 seen=set() if seen is None else seen
 if name in seen:return set()
 seen.add(name);result=set(archives.get(name,set()));g=catalog.get(name)
 if g is not None:
  for parent in {g.get('romof'),g.get('cloneof')}-{None}:result|=available(parent,catalog,seen)
 return result
out=ROOT/'.emulationstation/gamelists/mame-mame4all/gamelist.xml'
try:previous={g.findtext('path'):g for g in X.parse(out).getroot().findall('game')}
except (OSError,X.ParseError):previous={}
try:overrides=json.loads((ROOT/'rom-settings.json').read_text())
except (OSError,ValueError):overrides={}
index={};report={};root=X.Element('gameList')
for p in sorted(ROMS.rglob('*.zip')):
 name=p.stem;chosen=None;node=None;reason='Archivio accessorio o gioco non riconosciuto'
 if p.parent==ROMS:
  if name in errors:reason='ZIP non leggibile: '+errors[name]
  else:
   for core,catalog in catalogs.items():
    g=catalog.get(name)
    if g is None:continue
    node=g;required={(int(r.get('crc'),16),int(r.get('size'))) for r in g.findall('rom') if r.get('crc') and r.get('status')!='nodump'}
    if required<=available(name,catalog):chosen=core;break
    reason='ROM richieste mancanti o CRC diversi dai DAT disponibili'
 if chosen and (node.get('isbios')=='yes' or node.get('runnable')=='no'):chosen=None;reason='BIOS di supporto, non gioco'
 g=X.SubElement(root,'game');X.SubElement(g,'path').text='./'+str(p.relative_to(ROMS))
 X.SubElement(g,'name').text=node.findtext('description',name) if node is not None else name
 X.SubElement(g,'hidden').text='false' if chosen else 'true'
 if chosen:
  index[p.name]=chosen
  for tag,src in [('developer','manufacturer'),('releasedate','year')]:
   value=node.findtext(src,'')
   if tag=='releasedate':value=value+'0101T000000' if value.isdigit() and len(value)==4 else ''
   if value:X.SubElement(g,tag).text=value
 else:report[str(p.relative_to(ROMS))]=reason
for game in root.findall('game'):
 old=previous.get(game.findtext('path'));override=overrides.get('mame-mame4all/'+game.findtext('path','').removeprefix('./'))
 if old is not None:
  for field in old:
   if field.tag in ('path','hidden'):continue
   existing=game.find(field.tag)
   if existing is not None:game.remove(existing)
   import copy
   game.append(copy.deepcopy(field))
 if override is not None:game.find('hidden').text='false' if override['visible'] else 'true'
out.parent.mkdir(parents=True,exist_ok=True)
X.indent(root);X.ElementTree(root).write(out.with_suffix('.tmp'),encoding='utf-8',xml_declaration=True);out.with_suffix('.tmp').replace(out)
(ROOT/'arcade-index.json').write_text(json.dumps(index,indent=2))
(ROOT/'arcade-import-report.json').write_text(json.dumps({'visible':len(index),'by_core':{c:list(index.values()).count(c) for c in catalogs},'hidden':report},indent=2,ensure_ascii=False))
print('Indexed',len(index),'games;',len(report),'support/unverified archives retained and hidden')
