"""Fixed casting commands; no shell, media credentials or arbitrary programs."""
from ota_common import launch_marker
import ipaddress,json,os,pathlib,pwd,re,subprocess,tempfile
STATE=pathlib.Path('/run/pepisos-cast.json')
REQUEST=pathlib.Path('/run/pepisos-cast-command.json')
LAUNCH=launch_marker('cast')
EXIT=pathlib.Path('/run/pepisos-cast-exit')
MODES=('airplay','dlna','android')
def write(path,value):
 with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix=path.name+'.',delete=False) as f:
  json.dump(value,f);tmp=pathlib.Path(f.name)
 try:tmp.replace(path)
 finally:tmp.unlink(missing_ok=True)
def active():
 try:
  s=json.loads(STATE.read_text());os.kill(s['pid'],0);return s
 except (OSError,ValueError,KeyError):return {}
def endpoint(value):
 try:
  host,port=str(value).strip().split(':');ip=ipaddress.IPv4Address(host);port=int(port)
  if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or not 1024<=port<=65535:raise ValueError()
  return f'{ip}:{port}'
 except (ValueError,TypeError):raise ValueError('Usa IP privato del telefono:porta (1024–65535)')
def env():
 user=pwd.getpwnam('pepisos-cast')
 return dict(os.environ,HOME=user.pw_dir,USER=user.pw_name,LOGNAME=user.pw_name,ADB_SERVER_SOCKET='tcp:127.0.0.1:5039')
def adb(*args,input=None,timeout=40):
 return subprocess.run(['runuser','-u','pepisos-cast','--','adb',*args],env=env(),input=input,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
def command(action,mode='airplay',address=None):
 if action=='exit':
  EXIT.touch();LAUNCH.unlink(missing_ok=True);REQUEST.unlink(missing_ok=True);return
 if action=='open':
  if mode not in MODES:raise ValueError('Modalità sconosciuta')
  EXIT.unlink(missing_ok=True);write(REQUEST,{'mode':mode});LAUNCH.touch();return
 if action=='android':
  if not active():raise ValueError('Apri prima la ricezione')
  address=endpoint(address);write(REQUEST,{'mode':'android','address':address});return
 raise ValueError('Comando sconosciuto')
if __name__=='__main__':
 import sys
 if len(sys.argv)>1 and sys.argv[1]=='exit':command('exit')
