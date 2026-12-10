import pathlib,subprocess
import browser_control
def get(handler,path):
 if path!='/browser':return False
 handler.send(200,(pathlib.Path('/opt/pepisos')/'browser_home.html').read_bytes(),'text/html; charset=utf-8');return True
def post(handler,path,data):
 if path=='/api/browser/reset-profile':
  if not isinstance(data,dict) or data.get('confirm') is not True:
   handler.send(400,{'error':'Conferma richiesta per azzerare il profilo Chrome.'})
   return True
  try:
   browser_control.reset_profile()
  except ValueError as error:handler.send(409,{'error':str(error)})
  except (OSError,subprocess.SubprocessError):handler.send(500,{'error':'Azzeramento non completato. Riprova.'})
  else:handler.send(200,{'ok':True})
  return True
 if path!='/api/browser':return False
 try:browser_control.command(data.get('action'),data.get('value'));handler.send(200,{'ok':True})
 except Exception:handler.send(409,{'error':'Browser non disponibile o comando non riuscito'})
 return True
