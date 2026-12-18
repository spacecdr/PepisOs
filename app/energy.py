"""Expose real platform profiles, or CPU governor/frequency policies when absent."""
import pathlib
PLATFORM=pathlib.Path('/sys/firmware/acpi/platform_profile')
def policies():return sorted(pathlib.Path('/sys/devices/system/cpu/cpufreq').glob('policy*'))
def choices():
 try:
  names=PLATFORM.with_name('platform_profile_choices').read_text().split()
  if names:return [{'id':n,'name':{'performance':'Prestazioni','balanced':'Normale','low-power':'Eco','quiet':'Silenzioso','cool':'Fresco','balanced-performance':'Bilanciato veloce','custom':'Personalizzato'}.get(n,n)} for n in names]
 except OSError:pass
 ps=policies()
 if not ps:return []
 try:governors=set(ps[0].joinpath('scaling_available_governors').read_text().split())
 except OSError:return []
 result=[]
 if 'schedutil' in governors or 'ondemand' in governors:result=[{'id':'eco','name':'Eco'},{'id':'normal','name':'Normale'}]
 if 'performance' in governors:result.append({'id':'performance','name':'Prestazioni'})
 return result
def apply(profile):
 available=choices()
 if not available:return None
 if profile not in {p['id'] for p in available}:profile=next((p['id'] for p in available if p['id'] in ('normal','balanced')),available[0]['id'])
 if PLATFORM.exists():PLATFORM.write_text(profile)
 else:
  for p in policies():
   governors=(p/'scaling_available_governors').read_text().split();maximum=int((p/'cpuinfo_max_freq').read_text());minimum=int((p/'cpuinfo_min_freq').read_text())
   limit=max(minimum,int(maximum*.6)//100000*100000) if profile=='eco' else maximum
   # Restore the hardware minimum first, so a previously raised lower bound cannot reject the cap.
   (p/'scaling_min_freq').write_text(str(minimum));(p/'scaling_max_freq').write_text(str(limit))
   governor='performance' if profile=='performance' else 'schedutil' if 'schedutil' in governors else 'ondemand'
   (p/'scaling_governor').write_text(governor)
 return profile
