#!/usr/bin/python3
"""Global multimedia keys forwarded by the appliance compositor."""
from ota_common import local_open
import json,sys,urllib.request
if len(sys.argv)==2 and sys.argv[1] in {'volume_up','volume_down','mute','brightness_up','brightness_down','mic_mute'}:
 try:
  local_open(urllib.request.Request('http://127.0.0.1/api/controls',data=json.dumps({'action':sys.argv[1]}).encode(),headers={'Content-Type':'application/json'}),timeout=3).close()
 except Exception:pass
