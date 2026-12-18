#!/usr/bin/python3
import os,pathlib,sys
ROOT=pathlib.Path('/var/lib/pepisos/retro')
name=pathlib.Path(sys.argv[1]).stem if len(sys.argv)>1 else ''
if name=='Impostazioni RetroArch':os.execv('/usr/bin/retroarch',['retroarch','--config',str(ROOT/'retroarch.cfg'),'--menu'])
elif name=='Come aggiungere giochi e BIOS':os.execv('/usr/bin/python3',['python3','/opt/pepisos/retro_info.py'])
else:raise SystemExit('Strumento sconosciuto')
