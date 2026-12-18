#!/usr/bin/python3
"""Fixed emulator commands, with user saves/BIOS outside the program directory."""
import json,os,pathlib,sys,subprocess,signal,time
ROOT=pathlib.Path('/var/lib/pepisos/retro')
def main():
 if len(sys.argv)!=3:raise SystemExit('Sistema e ROM richiesti')
 system,filename=sys.argv[1:];systems=json.loads((ROOT/'systems.json').read_text());spec=systems.get(system)
 if not spec:raise SystemExit('Sistema non configurato')
 rom=pathlib.Path(filename).resolve();folder=(ROOT/'roms'/system).resolve()
 if not rom.is_file() or not rom.is_relative_to(folder):raise SystemExit('ROM non valida')
 core_name=spec['core']
 if system=='mame-mame4all' and (ROOT/'arcade-index.json').exists():
  core_name=json.loads((ROOT/'arcade-index.json').read_text()).get(rom.name,core_name)
  if core_name not in ('mame2000','mame2003'):raise SystemExit('Motore arcade non valido')
 binary_name=core_name+'-keymap' if core_name in ('mame2000','mame2003') else core_name
 core=pathlib.Path('/opt/pepisos/libretro')/(binary_name+'_libretro.so')
 if not core.is_file():raise SystemExit('Motore emulatore mancante')
 from display_session import apply
 apply();os.environ['PULSE_SERVER']='unix:/run/pepisos-audio/native'
 os.chdir(rom.parent)
 command=['/usr/bin/retroarch','--config',str(ROOT/'retroarch.cfg'),'--appendconfig','/opt/pepisos/retro-runtime.cfg','--verbose','--log-file',str(ROOT/'logs/last-game.log'),'-L',str(core),str(rom)]
 child=subprocess.Popen(command)
 state=pathlib.Path('/run/pepisos-game.json');state.write_text(json.dumps({'pid':child.pid,'rom':str(rom),'system':system,'started':time.time()}))
 def stop(*args):
  if child.poll() is None:child.terminate()
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 try:return child.wait()
 finally:state.unlink(missing_ok=True)
if __name__=='__main__':raise SystemExit(main())
