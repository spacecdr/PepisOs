"""Persistent libinput touchpad options, mirrored by raw-input console clients."""
import json,pathlib,subprocess,tempfile
CONFIG=pathlib.Path('/etc/pepisos/touchpad.conf')
DEFAULT={'tap':False,'natural_scroll':False}
def options(settings):return {key:bool(settings.get('touchpad',{}).get(key,default)) for key,default in DEFAULT.items()}
def apply(values):
 if set(values)!=set(DEFAULT) or any(type(v) is not bool for v in values.values()):raise ValueError('Impostazioni touchpad non valide')
 commands=['input type:touchpad tap '+('enabled' if values['tap'] else 'disabled'),'input type:touchpad natural_scroll '+('enabled' if values['natural_scroll'] else 'disabled'),'input type:touchpad scroll_method two_finger']
 CONFIG.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.NamedTemporaryFile(mode='w',dir=CONFIG.parent,delete=False) as f:
  f.write('# Managed by PepisOs web settings\n'+'\n'.join(commands)+'\n');tmp=pathlib.Path(f.name)
 tmp.chmod(0o644);tmp.replace(CONFIG)
 try:session=json.loads(pathlib.Path('/run/pepisos-wayland/session.json').read_text())
 except (OSError,ValueError):return dict(values)
 result=subprocess.run(['swaymsg','-s',session['SWAYSOCK'],'; '.join(commands)],capture_output=True,text=True,timeout=3)
 if result.returncode or not all(r.get('success') for r in json.loads(result.stdout)):raise ValueError('Configurazione touchpad non applicata alla sessione grafica')
 return dict(values)
