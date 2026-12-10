#!/usr/bin/python3
"""Create frontend configuration without installing any game content."""
import json,pathlib,xml.etree.ElementTree as X
ROOT=pathlib.Path('/var/lib/pepisos/retro');ES=ROOT/'.emulationstation';ES.mkdir(parents=True,exist_ok=True)
for name in ('roms','bios','saves','states','screenshots','logs','tools'): (ROOT/name).mkdir(exist_ok=True)
# Extensions refer to user-provided files. Empty systems are hidden by ES itself.
specs=[('nes','Nintendo NES','nes','nestopia','.nes .fds .zip .7z'),('snes','Super Nintendo','snes','snes9x','.sfc .smc .zip .7z'),('gb','Game Boy','gb','gambatte','.gb .zip .7z'),('gbc','Game Boy Color','gbc','gambatte','.gbc .zip .7z'),('gba','Game Boy Advance','gba','mgba','.gba .zip .7z'),('mastersystem','Sega Master System','mastersystem','genesis_plus_gx','.sms .zip .7z'),('megadrive','Sega Mega Drive','megadrive','genesis_plus_gx','.md .gen .smd .bin .zip .7z'),('gamegear','Sega Game Gear','gamegear','genesis_plus_gx','.gg .zip .7z'),('segacd','Sega CD','segacd','genesis_plus_gx','.cue .chd .m3u'),('pcengine','PC Engine','pcengine','mednafen_pce_fast','.pce .cue .chd .zip .7z'),('psx','Sony PlayStation','psx','mednafen_psx','.cue .chd .pbp .m3u'),('n64','Nintendo 64','n64','mupen64plus_next','.n64 .v64 .z64 .zip .7z'),('psp','Sony PSP','psp','ppsspp','.iso .cso .pbp .chd'),('arcade','Arcade - FinalBurn Neo','arcade','fbneo','.zip .7z'),('atari2600','Atari 2600','atari2600','stella','.a26 .bin .zip .7z'),('dos','DOS','pc','dosbox_pure','.zip .dosz .exe .com .bat .conf')]
specs.append(('mame-mame4all','Arcade - MAME4ALL','arcade','mame2000','.zip'))
root=X.Element('systemList');systems={}
for name,title,platform,core,extensions in specs:
 folder=ROOT/'roms'/name;folder.mkdir(exist_ok=True)
 systems[name]={'name':title,'core':core,'extensions':extensions.split()}
 item=X.SubElement(root,'system')
 for tag,value in [('name',name),('fullname',title),('path',str(folder)),('extension',extensions+' '+extensions.upper()),('command','/usr/bin/python3 /opt/pepisos/run_emulator.py '+name+' %ROM%'),('platform',platform),('theme',name)]:X.SubElement(item,tag).text=value
item=X.SubElement(root,'system')
for tag,value in [('name','retropie'),('fullname','Officina - Strumenti'),('path',str(ROOT/'tools')),('extension','.tools'),('command','/usr/bin/python3 /opt/pepisos/retro_tool.py %ROM%'),('platform','ignore'),('theme','retropie')]:X.SubElement(item,tag).text=value
X.indent(root);X.ElementTree(root).write(ES/'es_systems.cfg',encoding='utf-8',xml_declaration=True)
(ROOT/'systems.json').write_text(json.dumps(systems,indent=2,ensure_ascii=False))
for name in ('Impostazioni RetroArch','Come aggiungere giochi e BIOS'):(ROOT/'tools'/(name+'.tools')).touch()
settings=X.Element('config')
for typ,key,val in [('string','ThemeSet','pepisos'),('string','GamelistViewStyle','basic'),('string','TransitionStyle','instant'),('string','AudioCard','hw:0'),('string','AudioDevice','DAC'),('int','ScreenSaverTime','0'),('int','MaxVRAM','96'),('bool','ShowExit','true'),('bool','ConfirmQuit','true'),('bool','EnableSounds','false'),('bool','ThreadedLoading','false'),('bool','PreloadUI','true')]:X.SubElement(settings,typ,{'name':key,'value':val})
if not (ES/'es_settings.cfg').exists():(ES/'es_settings.cfg').write_text('<?xml version="1.0"?>\n'+'\n'.join(X.tostring(node,encoding='unicode') for node in settings))
else:
 text=(ES/'es_settings.cfg').read_text()
 if '<config>' in text:
  migrated=X.fromstring(text);(ES/'es_settings.cfg').write_text('<?xml version="1.0"?>\n'+'\n'.join(X.tostring(node,encoding='unicode') for node in migrated))
inputs=X.Element('inputList');keyboard=X.SubElement(inputs,'inputConfig',{'type':'keyboard','deviceName':'Keyboard','deviceGUID':'-1'})
keys={'up':1073741906,'down':1073741905,'left':1073741904,'right':1073741903,'a':13,'b':27,'x':120,'y':121,'start':1073741882,'select':1073741883,'leftshoulder':1073741899,'rightshoulder':1073741902,'lefttrigger':113,'righttrigger':119}
for name,code in keys.items():X.SubElement(keyboard,'input',{'name':name,'type':'key','id':str(code),'value':'1'})
if not (ES/'es_input.cfg').exists():X.ElementTree(inputs).write(ES/'es_input.cfg',encoding='utf-8',xml_declaration=True)
(ROOT/'roms/LEGGIMI.txt').write_text('Copia le ROM nella cartella della console corrispondente. Non inserire file compressi per sistemi CD: preferire CHD o CUE+BIN, un file M3U per dischi multipli. Nessuna ROM installata.\n')
(ROOT/'bios/LEGGIMI.txt').write_text('BIOS da fornire: PlayStation scph5500.bin (JP), scph5501.bin (USA), scph5502.bin (EU); Sega CD bios_CD_U.bin / bios_CD_E.bin / bios_CD_J.bin; PC Engine CD syscard3.pce; Famicom Disk System disksys.rom; Neo Geo neogeo.zip compatibile FBNeo. PPSSPP usa helper asset redistribuibili già installati, non richiede BIOS PSP. Altri sistemi classici non richiedono BIOS per i giochi cartuccia normali.\n')
print('Configured',len(specs),'systems; no ROMs installed')

# Include a common fallback and automatic collection themes as well as consoles.
import subprocess,sys
subprocess.run([sys.executable,'/opt/pepisos/retro-theme/build_theme.py'],check=True)
