"""SSH controls for the local web panel. Authenticate against the installed system."""
import ctypes
import hmac
from pathlib import Path
import pwd
import subprocess
import threading
import time

lock = threading.Lock()
retry_after = 0


def physical_browser(handler):
    if not handler.local_browser():
        return False
    # Match the client end (not the server end) of this exact HTTP connection.
    # An SSH forward also connects from loopback, but has a different socket owner.
    try:
        uid = pwd.getpwnam('pepisos-browser').pw_uid
        peer = '0100007F:%04X' % handler.client_address[1]
        local = '0100007F:%04X' % handler.connection.getsockname()[1]
        for row in Path('/proc/net/tcp').read_text().splitlines()[1:]:
            fields = row.split()
            if fields[1:4] == [peer, local, '01']:
                return int(fields[7]) == uid
    except (OSError, KeyError, ValueError, IndexError):
        pass
    return False


def systemctl(*args, check=True):
    return subprocess.run(['systemctl', *args], check=check, capture_output=True,
                          text=True, timeout=30)


def servers():
    units = []
    for name in ('ssh.service', 'ssh.socket', 'dropbear.service'):
        # A masked unit still has its vendor file and can be enabled locally.
        if any((Path(base)/name).is_file() for base in ('/usr/lib/systemd/system','/lib/systemd/system','/etc/systemd/system')):
            units.append(name)
    return units


def active(unit):
    return systemctl('is-active', '--quiet', unit, check=False).returncode == 0


def status(handler):
    units = servers()
    return {'enabled':any(active(unit) for unit in units), 'available':bool(units),
            'local':physical_browser(handler)}


def verify(password):
    if not isinstance(password,str) or not 1<=len(password.encode())<=512 or '\x00' in password:
        return False
    rows = Path('/etc/shadow').read_text().splitlines()
    stored = next((row.split(':')[1] for row in rows if row.startswith('dietpi:')), '')
    if not stored.startswith('$'):
        return False
    lib = ctypes.CDLL('libcrypt.so.1')
    lib.crypt.argtypes = [ctypes.c_char_p,ctypes.c_char_p]
    lib.crypt.restype = ctypes.c_char_p
    result = lib.crypt(password.encode(),stored.encode())
    return bool(result and hmac.compare_digest(result,stored.encode()))


def change_password(value):
    if not isinstance(value,str) or not 8<=len(value)<=128 or not value.isprintable() or ':' in value:
        raise ValueError('Scegli una password da 8 a 128 caratteri, senza due punti.')
    # chpasswd -e checks all accounts before committing the shadow file.
    users = {'root','dietpi'}
    users.add(systemctl('show','-p','User','--value','pepisos-dashboard').stdout.strip() or 'root')
    for user in users:
        pwd.getpwnam(user)
    import secrets
    lib = ctypes.CDLL('libcrypt.so.1')
    lib.crypt.argtypes = [ctypes.c_char_p,ctypes.c_char_p]
    lib.crypt.restype = ctypes.c_char_p
    lines = []
    for user in sorted(users):
        salt = ''.join(secrets.choice('./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz') for _ in range(16))
        digest = lib.crypt(value.encode(),('$6$rounds=100000$'+salt+'$').encode())
        if not digest or not digest.startswith(b'$6$'):
            raise RuntimeError('Impossibile preparare la password')
        lines.append(user+':'+digest.decode())
    subprocess.run(['/usr/sbin/chpasswd','-e'],input='\n'.join(lines)+'\n',
                   text=True,check=True,capture_output=True,timeout=15)


def post(handler,data):
    global retry_after
    if handler.headers.get('Origin') != 'http://'+handler.headers.get('Host',''):
        return handler.send(403,{'error':'Apri il Telegrafo per modificare SSH.'})
    with lock:
        if not physical_browser(handler):
            if time.monotonic()<retry_after:
                return handler.send(429,{'error':'Attendi qualche secondo e riprova.'})
            if not verify(data.get('previous')):
                retry_after=time.monotonic()+3
                return handler.send(403,{'error':'Password di sistema attuale non corretta.'})
        units=servers()
        if data.get('action')=='password':
            change_password(data.get('password'))
        elif data.get('action')=='enable' and type(data.get('enabled')) is bool:
            if not units:return handler.send(409,{'error':'Server SSH assente.'})
            if data['enabled']:
                if not any(active(unit) for unit in units):
                    unit=next((u for u in units if u.endswith('.service')))
                    if unit=='dropbear.service':
                        key=Path('/etc/dropbear/dropbear_ed25519_host_key')
                        if not key.exists():
                            subprocess.run(['dropbearkey','-t','ed25519','-f',str(key)],
                                           check=True,capture_output=True,timeout=30)
                    elif unit=='ssh.service':
                        subprocess.run(['ssh-keygen','-A'],check=True,capture_output=True,timeout=30)
                    systemctl('unmask',unit)
                    systemctl('enable','--now',unit)
            else:
                for unit in sorted(units,key=lambda u:not u.endswith('.socket')):
                    if active(unit) or systemctl('is-enabled','--quiet',unit,check=False).returncode==0:
                        systemctl('disable','--now',unit)
        else:return handler.send(400,{'error':'Operazione SSH non valida.'})
    return handler.send(200,status(handler))
