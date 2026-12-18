"""Language preference for the local appliance and its first web client."""
import json
import os
import re
import time
from pathlib import Path
from ota_common import atomic,locked

PREF=Path('/etc/pepisos/language.json')
CATALOG=Path(__file__).with_name('en.json')
OPTIONS=('it','en')
_cache={}
_next=0
_lang='it'

def system_language():
    try:locale=Path('/etc/default/locale').read_text()
    except OSError:locale=''
    match=re.search(r'^LANG=["\']?([a-zA-Z]{2})',locale,re.M)
    return 'en' if (match[1] if match else os.environ.get('LANG','it')[:2])=='en' else 'it'

def selected():
    global _next,_lang
    if time.monotonic()>=_next:
        try:_lang=json.loads(PREF.read_text())['language']
        except (OSError,ValueError,KeyError):_lang=system_language()
        _next=time.monotonic()+1
    return _lang

def set_language(value,initial=False):
    global _next
    if value not in OPTIONS:raise ValueError('Lingua non disponibile')
    with locked(Path('/run/pepisos-language.lock')):
        if not initial or not PREF.exists():
            atomic(PREF,{'language':value})
            # Compositor and desktop applications also read this non-secret preference.
            PREF.chmod(0o644)
    _next=0
    return selected()

def detect(header):
    candidates=[]
    for item in header.split(','):
        language,_,weight=item.strip().partition(';')
        code=language.lower().split('-')[0]
        if code not in OPTIONS:continue
        try:q=float(weight.strip().removeprefix('q=')) if weight else 1
        except ValueError:continue
        if 0<q<=1:candidates.append((q,code))
    return max(candidates,key=lambda x:x[0])[1] if candidates else system_language()

def catalog():
    if not _cache:_cache.update(json.loads(CATALOG.read_text()))
    return _cache

def tr(text):
    if not isinstance(text,str) or selected()!='en':return text
    data=catalog()
    if text in data:return data[text]
    for sep in (' · ',': ','  /  ',' / ',' → ','  '):
        if sep in text:
            return sep.join(data.get(part,part) for part in text.split(sep))
    for prefix in ('Gateway ','Partizione ','Aggiornamento ','Software ','Verifica '):
        if text.startswith(prefix):return data.get(prefix.strip(),prefix.strip())+' '+text[len(prefix):]
    return text
