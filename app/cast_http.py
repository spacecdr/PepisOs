import pathlib,re,threading
import cast_control as cast
_lock=threading.Lock();_message='';_busy=False
def get(h,path):
 if path!='/api/cast':return False
 s=cast.active();h.send(200,{'active':bool(s),'mode':s.get('mode'),'message':_message or s.get('message',''),'pairing':_busy,'name':'PepisOs · Telegrafo'});return True
def post(h,path,data):
 global _busy,_message
 if path!='/api/cast':return False
 try:
  if data.get('action')=='pair':
   address=cast.endpoint(data.get('address'));code=str(data.get('code','')).strip()
   if not re.fullmatch(r'\d{6}',code):raise ValueError('Inserisci il codice di abbinamento a 6 cifre del telefono')
   with _lock:
    if _busy:raise ValueError('Abbinamento già in corso')
    _busy=True;_message='Abbinamento Android in corso…'
   def work():
    global _busy,_message
    try:
     result=cast.adb('pair',address,input=code+'\n');ok=result.returncode==0 and 'Successfully paired' in result.stdout
     _message='Abbinamento riuscito. Inserisci ora la porta di connessione e premi Duplica.' if ok else 'Abbinamento non riuscito. Verifica codice e porta di abbinamento sul telefono.'
    except Exception:_message='Abbinamento non riuscito o scaduto.'
    finally:_busy=False
   threading.Thread(target=work,daemon=True).start()
  else:
   cast.command(data.get('action'),data.get('mode','airplay'),data.get('address'));_message=''
  h.send(202,{'ok':True})
 except ValueError as e:h.send(400,{'error':str(e)})
 return True
