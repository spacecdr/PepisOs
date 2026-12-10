"""Compositor shortcut: use the local API, never privileged runtime files."""
import json,urllib.request
try:
 state=json.loads(urllib.request.urlopen('http://127.0.0.1/api/cast',timeout=2).read())
 path='/api/cast' if state.get('active') else '/api/browser'
 urllib.request.urlopen(urllib.request.Request('http://127.0.0.1'+path,b'{"action":"exit"}',{'Content-Type':'application/json'}),timeout=3).close()
except Exception:pass
