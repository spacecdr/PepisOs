import subprocess
import time
from ota_common import state, public_snapshot

def wake(unit):
    subprocess.run(['systemctl','start','--no-block','pepisos-ota-'+unit+'.service'],check=True,timeout=4)

def post(handler,data):
    action=data.get('action')
    if action=='repair':
        from ota_common import DATA,locked
        try:
            with locked(DATA/'worker.lock',wait=False):wake('repair')
        except BlockingIOError:
            return handler.send(409,{'error':'Aggiornamento ancora attivo. Attendi il completamento.'})
        return handler.send(202,public_snapshot())
    command=None
    with state() as s:
        if action=='mode' and type(data.get('auto')) is bool:
            s['auto']=data['auto']
            if not s['auto']:
                s['deadline']=0
                if s.get('phase')=='countdown':s['phase']='available'
            else:command='process'
        elif action=='check':
            s['checking']=True
            command='check'
        elif action in ('install','defer'):
            if not s.get('available') or s.get('phase')=='installing':
                handler.send(409,{'error':'Nessun aggiornamento disponibile per questa operazione.'})
                return
            s['deadline']=0
            if action=='defer':
                s.update(manual=False,deferred_until=time.time()+86400,phase='deferred')
            else:
                s.update(manual=True,deferred_until=0,phase='waiting',stage='Verifica delle attività in corso',progress=0)
                command='process'
        else:
            handler.send(400,{'error':'Operazione non valida'})
            return
    if command:wake(command)
    handler.send(200,public_snapshot())
