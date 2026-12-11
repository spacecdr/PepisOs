"""Compositor shortcut: use the local API, never privileged runtime files."""
from ota_common import local_open
import json,urllib.request
try:
 state=json.loads(local_open('http://127.0.0.1/api/cast',timeout=2).read())
 path='/api/cast' if state.get('active') else '/api/browser'
 local_open(urllib.request.Request('http://127.0.0.1'+path,b'{"action":"exit"}',{'Content-Type':'application/json'}),timeout=3).close()
except Exception:pass
