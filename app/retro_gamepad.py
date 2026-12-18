"""Generate missing ES mappings from SDL's controller database, preserving user mappings."""
import ctypes as C
import os
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

CONFIG=Path('/var/lib/pepisos/retro/.emulationstation/es_input.cfg')

class GUID(C.Structure):
    _fields_=[('data',C.c_ubyte*16)]

def configure(path=CONFIG):
    lib=C.CDLL('libSDL2-2.0.so.0')
    lib.SDL_JoystickGetDeviceGUID.argtypes=[C.c_int]
    lib.SDL_JoystickGetDeviceGUID.restype=GUID
    lib.SDL_GameControllerMappingForDeviceIndex.argtypes=[C.c_int]
    lib.SDL_GameControllerMappingForDeviceIndex.restype=C.c_void_p
    lib.SDL_free.argtypes=[C.c_void_p]
    lib.SDL_JoystickNameForIndex.restype=C.c_char_p
    os.environ.setdefault('SDL_JOYSTICK_HIDAPI','0')
    if lib.SDL_Init(0x2000):return
    try:
        tree=ET.parse(path) if path.exists() else ET.ElementTree(ET.Element('inputList'))
        known={e.get('deviceGUID') for e in tree.getroot().findall('inputConfig')}
        changed=False
        for key in tree.findall("inputConfig[@type='keyboard']/input"):
            # Migrate the shipped F1/F2 defaults, preserving custom bindings.
            mapping={'start':('1073741882','49'),'select':('1073741883','50')}.get(key.get('name'))
            if mapping and key.get('type')=='key' and key.get('id')==mapping[0]:
                key.set('id',mapping[1]);changed=True
        for i in range(lib.SDL_NumJoysticks()):
            guid=bytes(lib.SDL_JoystickGetDeviceGUID(i).data).hex()
            if guid in known:continue
            pointer=lib.SDL_GameControllerMappingForDeviceIndex(i)
            if not pointer:continue
            try:mapping=dict(field.split(':',1) for field in C.string_at(pointer).decode(errors='replace').split(',')[2:] if ':' in field)
            finally:lib.SDL_free(pointer)
            node=ET.Element('inputConfig',type='joystick',deviceGUID=guid,
                            deviceName=(lib.SDL_JoystickNameForIndex(i) or b'Gamepad').decode(errors='replace'))
            for source,target in [('dpup','up'),('dpdown','down'),('dpleft','left'),('dpright','right'),
                    ('a','a'),('b','b'),('x','x'),('y','y'),('start','start'),('back','select'),
                    ('leftshoulder','leftshoulder'),('rightshoulder','rightshoulder')]:
                value=mapping.get(source,'')
                if value.startswith('b') and value[1:].isdigit():
                    kind,idx,direction='button',value[1:],'1'
                elif value.startswith('h') and all(x.isdigit() for x in value[1:].split('.')) and value.count('.')==1:
                    kind='hat';idx,direction=value[1:].split('.')
                elif source.startswith('dp'):
                    axis='leftx' if target in ('left','right') else 'lefty'
                    value=mapping.get(axis,'')
                    if not value.startswith('a') or not value[1:].isdigit():continue
                    kind,idx,direction='axis',value[1:],'-1' if target in ('left','up') else '1'
                else:continue
                ET.SubElement(node,'input',name=target,type=kind,id=idx,value=direction)
            if {'up','down','left','right','a','b'} <= {e.get('name') for e in node}:
                tree.getroot().append(node);known.add(guid);changed=True
        if changed:
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
                tree.write(out,encoding='utf-8',xml_declaration=True)
            try:
                if path.exists():
                    meta=path.stat();os.chmod(out.name,meta.st_mode & 0o777)
                    if os.getuid()==0:os.chown(out.name,meta.st_uid,meta.st_gid)
                os.replace(out.name,path)
            finally:Path(out.name).unlink(missing_ok=True)
    finally:lib.SDL_Quit()
