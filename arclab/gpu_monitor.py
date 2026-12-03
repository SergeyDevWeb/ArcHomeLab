"""Read-only Intel xe telemetry: DRM memory query + sysfs/hwmon."""
import ctypes, os, pathlib, time, select, sys
from arclab.terminal_ui import screen
def b60_device():
 devices=[]
 for path in pathlib.Path('/sys/bus/pci/devices').glob('*'):
  try:
   if ((path/'vendor').read_text().strip() == '0x8086'
       and (path/'device').read_text().strip() == '0xe211'
       and (path/'driver').resolve().name == 'xe'):
    devices.append(path)
  except OSError:
   continue
 if len(devices) != 1:
  raise OSError('ArcHomeLab requires one Intel Arc Pro B60 bound to the xe driver')
 return devices[0]

def b60_render_node():
 node = pathlib.Path('/dev/dri/by-path') / f'pci-{b60_device().name}-render'
 return str(node.resolve(strict=True))

class Query(ctypes.Structure):
 _fields_=[('extensions',ctypes.c_uint64),('query',ctypes.c_uint32),('size',ctypes.c_uint32),('data',ctypes.c_uint64),('reserved',ctypes.c_uint64*2)]
class Region(ctypes.Structure):
 _fields_=[('mem_class',ctypes.c_uint16),('instance',ctypes.c_uint16),('page',ctypes.c_uint32),('total',ctypes.c_uint64),('used',ctypes.c_uint64),('visible',ctypes.c_uint64),('visible_used',ctypes.c_uint64),('reserved',ctypes.c_uint64*6)]
def memory():
 fd=os.open(b60_render_node(),os.O_RDWR|os.O_CLOEXEC)
 try:
  libc=ctypes.CDLL(None,use_errno=True);q=Query(query=1);cmd=(3<<30)|(ctypes.sizeof(Query)<<16)|(ord('d')<<8)|0x40
  def call():
   if libc.ioctl(fd,ctypes.c_ulong(cmd),ctypes.byref(q))<0:raise OSError(ctypes.get_errno(),'xe memory query')
  call()
  if not 8<=q.size<=1024*1024:raise ValueError('Invalid xe query size')
  buf=ctypes.create_string_buffer(q.size);q.data=ctypes.addressof(buf);call();n=ctypes.c_uint32.from_buffer(buf).value
  if 8+n*ctypes.sizeof(Region)>q.size:raise ValueError('Invalid xe region count')
  total=used=0
  for i in range(n):
   r=Region.from_buffer(buf,8+i*ctypes.sizeof(Region))
   if r.mem_class==1:total+=r.total;used+=r.used
  return total,used
 finally:os.close(fd)
def number(p):
 try:return float(p.read_text().strip())
 except (OSError,ValueError):return None

def sample():
 result={'time':time.monotonic(),'total':None,'used':None}
 try:dev=b60_device()
 except OSError:return result
 gt=dev/'tile0/gt0';result['idle']=number(gt/'gtidle/idle_residency_ms');result['freq']=number(gt/'freq0/act_freq')
 try:result['total'],result['used']=memory()
 except (OSError,ValueError):result['total']=result['used']=None
 for h in pathlib.Path('/sys/class/hwmon').glob('hwmon*'):
  try:
   if h.joinpath('name').read_text().strip()!='xe' or dev.name not in str((h/'device').resolve()):continue
  except OSError:continue
  result['energy']=number(h/'energy1_input');result['fan']=number(h/'fan1_input')
  for label in h.glob('temp*_label'):
   name=label.read_text().strip()
   if name in ('pkg','vram'):result[name]=number(label.with_name(label.name.replace('_label','_input')))
 return result

def activity(a,b):
 dt=(b['time']-a['time'])*1000
 if dt<=0 or a.get('idle') is None or b.get('idle') is None or b['idle']<a['idle']:return None
 return max(0,min(100,100*(1-(b['idle']-a['idle'])/dt)))
def bar(percent):
 if percent is None:return '[нет данных]'
 n=int(max(0,min(100,percent))/100*30);return '['+'█'*n+'░'*(30-n)+f'] {percent:5.1f}%'
def render(a,b):
 dt=b['time']-a['time'];power=None
 if dt>0 and a.get('energy') is not None and b.get('energy') is not None and b['energy']>=a['energy']:power=(b['energy']-a['energy'])/dt/1e6
 used,total=b.get('used'),b.get('total');load=activity(a,b)
 lines=['B60 · ВИДЕОКАРТА','', 'Активность GPU  '+bar(load),'Видеопамять     '+bar(100*used/total if total and used is not None else None)]
 if total:lines.append(f'                {used/1024**3:.2f} / {total/1024**3:.2f} ГиБ')
 for label,key,scale,suffix in [('Температура GPU','pkg',1000,'°C'),('Температура VRAM','vram',1000,'°C'),('Частота GPU','freq',1,'МГц'),('Вентилятор','fan',1,'об/мин')]:
  value=b.get(key);lines.append(f'{label:<18} '+(f'{value/scale:.0f} {suffix}' if value is not None else 'нет данных'))
 lines.append('Потребление       '+(f'{power:.1f} Вт' if power is not None else 'нет данных'))
 lines+=['','Активность = доля времени GPU вне состояния простоя.','Это не процент занятости отдельных вычислительных блоков.','Память — оценка драйвера xe. Обновление раз в секунду.','Enter или Ctrl+C — назад.']
 return '\n'.join(lines)
def monitor(once=False):
 a=sample();time.sleep(1)
 try:
  while True:
   b=sample()
   screen('B60 // HARDWARE TELEMETRY',render(a,b).splitlines());a=b
   if once:return
   if select.select([sys.stdin],[],[],1)[0]:sys.stdin.readline();return
 except KeyboardInterrupt:print('\n')
