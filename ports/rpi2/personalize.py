"""Generate a separate FAT partition for a single card, never edit the ZIP."""
from getpass import getpass
import hashlib, re, shutil, subprocess, sys
from pathlib import Path
from build import Firmware

def provision(work,ssid,password):
    if not re.fullmatch(r'[A-Za-z0-9._ -]{1,32}',ssid) or not 8<=len(password.encode())<=63:
        raise ValueError('Verifica SSID e lunghezza della password WPA2')
    key=hashlib.pbkdf2_hmac('sha1',password.encode(),ssid.encode(),4096,32).hex()
    private=work/'boot-private'
    with private.open('xb') as f, (work/'boot').open('rb') as src:
        private.chmod(0o600)
        shutil.copyfileobj(src,f)
    with Firmware(private) as fs:
        wifi=fs.readtext('/dietpi-wifi.txt')
        for field,value in [('SSID',ssid),('KEY',key)]:
            pattern=f"aWIFI_{field}[0]=''"
            if wifi.count(pattern)!=1: raise ValueError('Profilo iniziale inatteso')
            wifi=wifi.replace(pattern,pattern[:-1]+value+"'")
        fs.writetext('/dietpi-wifi.txt',wifi)
    subprocess.run(['fsck_msdos','-n',private],check=True)
    with Firmware(work/'boot',read_only=True) as generic:
        if key in generic.readtext('/dietpi-wifi.txt'): raise ValueError('Controllare la copia generica')

if __name__=='__main__':
    provision(Path(sys.argv[1]),sys.argv[2],getpass('Password Wi-Fi: '))
