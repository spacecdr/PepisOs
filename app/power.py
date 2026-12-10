"""Explicit power actions only; no automatic idle action."""
import subprocess, threading
COMMANDS={'reboot':['systemctl','reboot'],'suspend':['systemctl','start','suspend.target'],'poweroff':['systemctl','start','poweroff.target','--job-mode=replace-irreversibly']}
def request(action):
 if action not in COMMANDS:raise ValueError('Comando alimentazione sconosciuto')
 # Let the HTTP response reach the caller before networking is suspended.
 def execute():subprocess.run(COMMANDS[action],timeout=120,check=False)
 timer=threading.Timer(1,execute);timer.daemon=True;timer.start()
