"""One-time Wi-Fi migration after the DietPi download, before switching to NM."""
from pathlib import Path
import os, re, subprocess, time, uuid

def connected():
    for device in Path('/sys/class/net').glob('wl*'):
        link=subprocess.run(['iw','dev',device.name,'link'],capture_output=True,timeout=5)
        for row in link.stdout.splitlines():
            if row.lstrip().startswith(b'SSID: '):
                yield row.lstrip()[6:]

def migrate(source, directory, active, *, pending=False):
    directory.mkdir(exist_ok=True,parents=True,mode=0o700)
    def write(name,data):
        path=directory/(name+'.nmconnection')
        if not path.exists():
            with path.open('x') as out:
                os.fchmod(out.fileno(),0o600)
                out.write(data)
    write('pepisos-ethernet',f"""[connection]
id=PepisOs Ethernet
uuid={uuid.uuid4()}
type=ethernet
interface-name=eth0
autoconnect=true

[ethernet]
cloned-mac-address=permanent

[ipv4]
method=auto
dhcp-client-id=mac
route-metric=100

[ipv6]
method=auto
route-metric=100
""")
    write('pepisos-ap',f"""[connection]
id=pepisos-ap
uuid={uuid.uuid4()}
type=wifi
autoconnect=false

[wifi]
mode=ap
ssid=PepisOs-Setup
band=bg

[ipv4]
method=shared
address1=10.42.0.1/24

[ipv6]
method=disabled
""")
    if not source.exists(): return
    for block in re.findall(rb'network=\{(.*?)\}',source.read_bytes(),re.S):
        ssid=re.search(rb'(?m)^\s*ssid="([^"\n]+)"',block)
        key=re.search(rb'(?m)^\s*psk=([a-fA-F0-9]{64})\s*$',block)
        if not ssid or not key: continue
        verified=ssid[1] in active
        if not verified and not pending: continue
        write('pepisos-first',f"""[connection]
id=PepisOs Wi-Fi
uuid={uuid.uuid4()}
type=wifi
timestamp={int(time.time()) if verified else 0}
autoconnect=true
autoconnect-priority=10

[wifi]
ssid={';'.join(map(str,ssid[1]))};
mode=infrastructure
powersave=2
cloned-mac-address=permanent

[wifi-security]
key-mgmt=wpa-psk
psk={key[1].decode()}

[ipv4]
method=auto

[ipv6]
method=auto
""")
        return

if __name__=='__main__':
    os.umask(0o077)
    migrate(Path('/etc/wpa_supplicant/wpa_supplicant.conf'),
            Path('/etc/NetworkManager/system-connections'),set(connected()),pending=True)
