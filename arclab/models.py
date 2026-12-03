#!/usr/bin/env python3
"""Single-GPU model manager. Standard library + Docker + curl. No credentials required."""
import argparse, re, shutil, contextlib, fcntl, hashlib, json, os, pathlib, signal, subprocess, sys, time, urllib.request, urllib.parse
from arclab.backends import BACKENDS, active_backend, wait_for_gpu
from arclab.terminal_ui import panel, clear, prompt, notice, screen, interactive, report_progress
HOME=pathlib.Path.home()
DATA=pathlib.Path(os.environ.get('ARCLAB_DATA_DIR') or (pathlib.Path(os.environ.get('XDG_DATA_HOME') or HOME/'.local/share')/'arclab')).expanduser().resolve()
MODELS=DATA
COMPOSE=DATA/'compose.json'
CONTAINER='arclab-server'
API='http://127.0.0.1:18081'
PHASES={'download':'СКАЧИВАЕТСЯ','verify':'ПРОВЕРКА','metadata':'ПОДГОТОВКА','paused':'ПАУЗА','error':'ОШИБКА','complete':'ГОТОВО'}
CATALOG=[
 dict(id='coder30-q4',name='Qwen3-Coder 30B-A3B',quant='Q4_K_M',repo='unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF',file='Qwen3-Coder-30B-A3B-Instruct-Q4_K_M.gguf',note='MoE · первый кандидат для кода'),
 dict(id='coder30-q5',name='Qwen3-Coder 30B-A3B',quant='Q5_K_M',repo='unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF',file='Qwen3-Coder-30B-A3B-Instruct-Q5_K_M.gguf',note='MoE · меньше запаса под контекст'),
 dict(id='qwen36-35b-q4',name='Qwen3.6 35B-A3B',quant='UD-Q4_K_XL',repo='unsloth/Qwen3.6-35B-A3B-GGUF',file='Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf',note='MoE · совместимость зависит от движка'),
 dict(id='qwen38-27b-q4s',name='Qwen3.8 27B',quant='UD-Q4_K_S',repo='unsloth/Qwen3.8-27B-GGUF',file='Qwen3.8-27B-UD-Q4_K_S.gguf',note='Компактнее · больше места под контекст'),
 dict(id='qwen38-27b-q4m',name='Qwen3.8 27B',quant='Q4_K_M',repo='ggml-org/Qwen3.8-27B-GGUF',file='Qwen3.8-27B-Q4_K_M.gguf',note='Проверена на B60, 64К'),
 dict(id='qwen3-8b-q4',name='Qwen3 8B',quant='Q4_K_M',repo='Qwen/Qwen3-8B-GGUF',file='Qwen3-8B-Q4_K_M.gguf',note='Быстрые простые задачи'),
 dict(id='huihui30-q4',name='Huihui Qwen3 30B-A3B',quant='Q4_K_M',repo='mradermacher/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF',file='Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf',note='Общение · abliterated · запуск на B60 не проверен'),
 dict(id='gpt-oss20-mxfp4',name='OpenAI gpt-oss-20b',quant='MXFP4',repo='ggml-org/gpt-oss-20b-GGUF',file='gpt-oss-20b-MXFP4.gguf',note='Рассуждения и инструменты · запуск SYCL не проверен'),
]
def read(p,default=None):
 try:return json.loads(pathlib.Path(p).read_text())
 except (OSError,ValueError):return {} if default is None else default

def save(p,d):
 p=pathlib.Path(p);p.parent.mkdir(parents=True,exist_ok=True);t=p.with_name(p.name+'.tmp');t.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n');t.replace(p)

def run(args,**kw):return subprocess.run(args,check=True,text=True,**kw)
def output(args):return subprocess.check_output(args,text=True).strip()
def live_base():
 return API

def api(path,body=None,timeout=10,base=None):
 base=base or live_base()
 r=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(r,timeout=timeout) as f:return json.load(f)
def catalog():
 from arclab.hf_catalog import custom
 return CATALOG+custom(__import__('types').SimpleNamespace(DATA=DATA,CATALOG=CATALOG))

def entry(mid):
 for m in catalog():
  if m['id']==mid:return m
 raise ValueError('Нет такой модели: '+mid)
def target(m):return MODELS/'models'/m['id']/m['file']
def local(m):
 p=target(m)
 if p.is_file() and p.stat().st_size>1024:
  with p.open('rb') as f:
   if f.read(4)==b'GGUF':return p
 return None

def backup(p):
 p=pathlib.Path(p)
 if p.exists():
  import shutil
  dest=DATA/'backups'/str(time.time_ns())/p.name;dest.parent.mkdir(parents=True);shutil.copy2(p,dest)

def inspect():
 try:
  containers=json.loads(subprocess.check_output(
   ['docker','inspect','--type','container',CONTAINER],text=True,stderr=subprocess.DEVNULL,timeout=5))
  container=containers[0]
  labels=container.get('Config',{}).get('Labels') or {}
  return container if labels.get('com.docker.compose.project')=='arclab' else {}
 except (OSError,subprocess.SubprocessError,ValueError,IndexError):return {}

def container_model(container):
 config=container.get('Config',{})
 label=(config.get('Labels') or {}).get('arclab.catalog-model')
 if label:return label
 args=config.get('Cmd') or []
 return args[args.index('--alias')+1] if '--alias' in args else None

def display_name(m):
 default=' '.join((m['name'].removesuffix('-GGUF').replace('-', ' '),m['quant']))
 return read(DATA/'model-names.json').get(m['id'],default)

def api_model_name(m):
 return re.sub(r'-+', '-', re.sub(r'[^\w.-]+','-',display_name(m))).strip('-') or pathlib.PurePosixPath(m['file']).stem

def set_display_name(m,name):
 name=name.strip()
 if len(name)>80 or any(ord(char)<32 for char in name):
  raise ValueError('Имя может содержать до 80 символов')
 with locked('catalog'):
  path=DATA/'model-names.json';names=read(path)
  if name:names[m['id']]=name
  else:names.pop(m['id'],None)
  save(path,names)
 print('Имя сохранено. Клиенты получат его при следующем запуске модели.')

def launch_defaults(m):
 if 'inkling-2-mini' in m['file'].lower():return 4096,'f16'
 if m['id']=='qwen3-8b-q4':return 32768,'q8_0'
 return 65536,'q8_0'

def busy_requests():
 if not inspect().get('State',{}).get('Running'):return 0
 try:
  slots=api('/slots',timeout=3)
  if isinstance(slots,list) and all('is_processing' in slot for slot in slots):
   return sum(bool(slot['is_processing']) for slot in slots)
  return None
 except Exception:
  return None

def status():
 c=inspect();state=c.get('State',{}).get('Status','не создан');a=c.get('Config',{}).get('Cmd',[])
 def val(k):return a[a.index(k)+1] if k in a else '?'
 ready=False
 if state=='running':
  try:ready=api('/health').get('status')=='ok'
  except Exception:pass
 return state,container_model(c) or '?',val('--ctx' if active_backend(c).id=='tensorfold' else '-c'),ready

def taskfile(m):return DATA/(m['id']+'.download.json')
def alive(pid):
 try:os.kill(int(pid),0);return True
 except (OSError,TypeError,ValueError):return False

def pause_download(m):
 state=download_state(m)
 if state.get('phase') not in ('metadata','download','verify'):return
 pid=state.get('pid')
 if not isinstance(pid,int) or pid<=1:return
 try:fd=os.pidfd_open(pid)
 except ProcessLookupError:return
 try:
  try:cmd=(pathlib.Path('/proc')/str(pid)/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
  except FileNotFoundError:return
  if cmd[1:]==[b'-m',b'arclab',b'_download',m['id'].encode()]:
   try:signal.pidfd_send_signal(fd,signal.SIGTERM)
   except ProcessLookupError:pass
 finally:os.close(fd)

def download_state(m):
 d=read(taskfile(m))
 if d.get('phase') in ('download','verify','metadata') and not alive(d.get('pid')):d['phase']='paused'
 return d

def metadata(m):
 cache=DATA/(m['id']+'.metadata.json');d=read(cache)
 if d:return d
 url='https://huggingface.co/api/models/'+m['repo']+('/revision/'+urllib.parse.quote(m['revision'],safe='') if m.get('revision') else '')+'?blobs=true'
 with urllib.request.urlopen(url,timeout=40) as r:info=json.load(r)
 f=next((x for x in info['siblings'] if x['rfilename']==m['file']),None)
 if not f or not f.get('lfs',{}).get('sha256'):raise ValueError('Файл или контрольная сумма не найдены на Hugging Face')
 d={'size':f['size'],'sha256':f['lfs']['sha256'],'url':'https://huggingface.co/'+m['repo']+'/resolve/'+info['sha']+'/'+urllib.parse.quote(m['file'])}
 save(cache,d);return d

@contextlib.contextmanager
def locked(name):
 DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
 with (DATA/(name+'.lock')).open('w') as f:
  try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise RuntimeError('Операция уже выполняется в другом окне')
  yield

def worker(mid):
 m=entry(mid);proc=None;state={'pid':os.getpid(),'phase':'metadata','started':time.time()}
 def put(**kw):state.update(kw);save(taskfile(m),state)
 def interrupt(*_):raise KeyboardInterrupt
 signal.signal(signal.SIGTERM,interrupt)
 with locked(mid):
  try:
   put();md=metadata(m);p=target(m);p.parent.mkdir(parents=True,exist_ok=True);part=p.with_suffix('.gguf.part')
   import shutil
   remaining=md['size']-(part.stat().st_size if part.exists() else 0)
   if shutil.disk_usage(p.parent).free<remaining+2*1024**3:raise RuntimeError('Недостаточно места: нужен размер файла + 2 ГБ')
   put(phase='download',total=md['size'])
   log=(DATA/(mid+'.curl.log')).open('w')
   proc=subprocess.Popen(['curl','--disable','-fL','--proto','=http,https','--proto-redir','=https','--retry','8','--retry-delay','3','--connect-timeout','20','--speed-limit','1024','--speed-time','120','-C','-','-o',str(part),'--',md['url']],stdout=log,stderr=log)
   while proc.poll() is None:
    put(bytes=part.stat().st_size if part.exists() else 0);time.sleep(1)
   log.close()
   if proc.returncode:raise RuntimeError('Загрузка прервалась. Повторите — файл будет докачан. Код curl '+str(proc.returncode))
   put(phase='verify',bytes=part.stat().st_size,verified=0);h=hashlib.sha256();verified=0;last_update=0
   with part.open('rb') as f:
    for b in iter(lambda:f.read(16*1024*1024),b''):
     h.update(b);verified+=len(b)
     if time.monotonic()-last_update>=1:put(verified=verified);last_update=time.monotonic()
   if part.stat().st_size!=md['size'] or h.hexdigest()!=md['sha256']:
    part.rename(part.with_suffix('.bad-'+str(int(time.time()))));raise RuntimeError('Контрольная сумма не совпала. Повреждённый файл отложен; скачайте заново.')
   part.replace(p);put(phase='complete',bytes=md['size'])
  except (Exception,KeyboardInterrupt) as e:
   if proc and proc.poll() is None:proc.terminate();proc.wait(timeout=10)
   put(phase='paused' if isinstance(e,KeyboardInterrupt) else 'error',error=str(e))

def progress_line(text):
 # Leave one column free to avoid terminal auto-wrap, including over SSH.
 if sys.stdout.isatty():
  width=max(1,shutil.get_terminal_size(fallback=(80,24)).columns-1)
  print('\r\x1b[2K'+text[:width],end='',flush=True)
 else:
  print(text,flush=True)

def watch(m):
 panel('DOWNLOAD // '+m['name'], ['Ctrl+C — назад; загрузка продолжится.', 'Пауза — отдельный пункт меню.'])
 last=0;last_t=time.time();last_print=0;last_phase=None
 try:
  while True:
   d=download_state(m);n=d.get('bytes',0);total=d.get('total',0);now=time.time();speed=max(0,(n-last)/(now-last_t)) if last else 0;last=n;last_t=now
   frac=min(1,n/total) if total else 0;bar='█'*int(frac*24)+'░'*(24-int(frac*24));eta=(total-n)/speed/60 if speed else 0
   if os.environ.get('ARCLAB_PROGRESS')=='1':
    phase=d.get('phase');count=d.get('verified',0) if phase=='verify' else n
    detail=f'{count/1e9:.2f} / {total/1e9:.2f} ГБ' if total else 'Получаю размер файла'
    if phase=='download' and speed:detail+=f' · {speed/1e6:.1f} МБ/с · {eta:.0f} мин осталось'
    report_progress(PHASES.get(phase,'Подготовка')+' · '+detail,count,total or None)
   elif sys.stdout.isatty() or now-last_print>=30 or d.get('phase')!=last_phase:
    if interactive():
     screen('DOWNLOAD // '+m['name'], [PHASES.get(d.get('phase'),'ПОДГОТОВКА'), f'[{bar}] {frac:5.1%}', f'{n/1e9:.2f} / {total/1e9:.2f} ГБ', f'Скорость: {speed/1e6:.1f} МБ/с | Осталось ~{eta:.0f} мин', '', 'Ctrl+C — назад; скачивание продолжится.', 'Пауза — отдельный пункт меню.'])
    else:progress_line(f"{frac:5.1%} {speed/1e6:.1f} МБ/с {n/1e9:.2f}/{total/1e9:.2f} ГБ {PHASES.get(d.get('phase'),'подготовка')}")
    last_print=now;last_phase=d.get('phase')
   if d.get('phase') in ('complete','error','paused'):
    notice(d.get('error','Готово: SHA256 проверена.' if d['phase']=='complete' else 'Приостановлено'),'DOWNLOAD // RESULT')
    if d['phase']=='error':raise RuntimeError(d.get('error','Загрузка завершилась ошибкой'))
    return
   time.sleep(1)
 except KeyboardInterrupt:notice('Загрузка продолжится в фоне.','DOWNLOAD // BACKGROUND')

def download(m,background=False,announce=True):
 existing=local(m)
 if existing:
  if announce:notice('Уже скачана: '+str(existing))
  return
 d=download_state(m)
 if d.get('phase') not in ('metadata','download','verify'):
  DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
  log=(DATA/(m['id']+'.worker.log')).open('a')
  p=subprocess.Popen([sys.executable,'-m','arclab','_download',m['id']],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True);log.close()
  # worker owns the state; don't race its writes
  time.sleep(.5)
 if background:
  if announce:notice('Загрузка в фоне. Прогресс: arclab')
  return
 watch(m)

def wait_ready(timeout=300):
 started=time.monotonic()
 stage=1
 while time.monotonic()-started<timeout:
  age=int(time.monotonic()-started)
  try:
   if api('/health',timeout=3).get('status')=='ok':
    report_progress('API готово',4,4)
    return
  except Exception:pass
  c=inspect()
  if c.get('State',{}).get('Status') not in ('running','restarting'):
   raise RuntimeError('Контейнер остановился до готовности API')
  logs=subprocess.run(['docker','logs','--tail','100',CONTAINER],capture_output=True,text=True,timeout=5)
  tail=logs.stdout+logs.stderr
  if 'warming up the model' in tail or 'sched_reserve:' in tail:stage=max(stage,3)
  elif 'loading model' in tail or 'load_tensors:' in tail or 'loaded layer' in tail:stage=max(stage,2)
  label=('','Контейнер запущен','Загружаю веса','Готовлю буферы и прогреваю модель')[stage]
  loaded=re.findall(r'loaded layer (\d+)/(\d+)',tail)
  if loaded and stage==2:label+=f' · слои {loaded[-1][0]}/{loaded[-1][1]}'
  report_progress(f'{label} · {age} с',stage,4)
  time.sleep(2)
 raise RuntimeError(f'API не готово за {timeout} с. Последний этап: {label}')

def show_logs(args,title='MODEL // EVENT LOG'):
 result=run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 panel(title,(result.stdout or 'Журнал пуст.').splitlines())

def model_profile(m,backend=None):
 settings=read(DATA/'launch-profiles.json').get(m['id'],{})
 choice=backend or settings.get('backend','llama')
 if choice not in BACKENDS:choice='llama'
 ctx,cache=launch_defaults(m)
 options=settings.get(choice,{})
 return choice,options.get('context',ctx),options.get('cache',cache if BACKENDS[choice].supports_cache else None)

def initial_compose():
 from arclab.engine import SYCL_IMAGE
 return {'name':'arclab','services':{'arclab-server':{
  'image':SYCL_IMAGE,'container_name':CONTAINER,'restart':'unless-stopped','pull_policy':'never',
  'ports':[{'host_ip':'127.0.0.1','published':'18081','target':8080,'protocol':'tcp'}],
  'security_opt':['no-new-privileges:true'],'cap_drop':['ALL']}}}

def launch(m,ctx=None,cache=None,allow_busy=False,backend=None):
 choice,default_ctx,default_cache=model_profile(m,backend)
 selected=BACKENDS[choice]
 ctx=default_ctx if ctx is None else ctx
 if cache is not None and not selected.supports_cache:
  raise ValueError(f'{selected.name} использует встроенный кэш')
 cache=(default_cache if cache is None else cache) if selected.supports_cache else None
 if not 4096<=ctx<=131072:raise ValueError('Контекст: от 4096 до 131072')
 if m['id']=='qwen3-8b-q4' and ctx>40960:raise ValueError('У этой Qwen3 8B исходный контекст 40К. Выберите 32К; расширение без проверки не включено.')
 p=local(m)
 if not p:raise RuntimeError('Сначала скачайте модель')
 if '$' in p.name:raise ValueError('The GGUF filename cannot contain a dollar sign')
 if p.stat().st_size>24*1024**3:raise RuntimeError('Веса превышают 24 ГБ VRAM. Этот менеджер не включает медленную выгрузку в RAM.')
 with locked('service'):
  current=inspect()
  previous=active_backend(current)
  running=current.get('State',{}).get('Running')
  switching=previous.id!=selected.id
  check_budget=selected.id=='tensorfold' and ctx>16384
  release_gpu=(running and switching) or check_budget
  requests=busy_requests() if running and not allow_busy else 0
  if requests is None or requests:
   raise RuntimeError('Есть активные запросы или их состояние неизвестно. Дождитесь завершения либо подтвердите переключение.')
  report_progress('Проверяю настройки запуска',0,4)
  old=read(COMPOSE);new=json.loads(json.dumps(old or initial_compose()))
  reason=selected.incompatibility(m,p)
  if reason:raise RuntimeError(reason)
  s=new['services']['arclab-server']
  s['volumes']=[{'type':'bind','source':str(p.parent).replace('$','$$'),'target':'/models','read_only':True}]
  from arclab.gpu_monitor import b60_render_node
  s['devices']=[b60_render_node()]
  s['group_add']=[str(pathlib.Path(s['devices'][0]).stat().st_gid)]
  manager=__import__('types').SimpleNamespace(COMPOSE=COMPOSE,CONTAINER=CONTAINER,DATA=DATA,api=api,
      read=read,run=run,output=output,inspect=inspect,api_model_name=api_model_name)
  selected.configure(manager,s,m,p,ctx,cache)
  s.setdefault('labels',{}).update({'arclab.catalog-model':m['id'],'arclab.backend':selected.id})
  if COMPOSE.exists():backup(COMPOSE)
  try:
   if release_gpu:
    if running:previous.stop(manager)
    wait_for_gpu()
   if check_budget:selected.check_context_budget(ctx)
   save(COMPOSE,new);selected.up(manager)
   wait_ready()
   advertised=api('/v1/models')['data'][0]['id']
   if advertised!=api_model_name(m):raise RuntimeError('Сервер объявил другое имя модели')
  except BaseException:
   record_launch(m,ctx,cache,error=str(sys.exception()),backend=choice)
   try:show_logs(['docker','logs','--tail','16',CONTAINER],'Последние строки движка')
   except Exception:pass
   notice('\nЗапуск не удался — возвращаю предыдущую конфигурацию.')
   if old:save(COMPOSE,old)
   else:COMPOSE.unlink(missing_ok=True)
   container=inspect()
   if release_gpu and container.get('Id')!=current.get('Id') and active_backend(container).id==selected.id and container.get('State',{}).get('Running'):
    selected.stop(manager)
    if running:wait_for_gpu()
   if running:previous.up(manager)
   else:
    if container.get('State',{}).get('Running'):selected.stop(manager)
    if current and container.get('Id')!=current.get('Id'):previous.create(manager)
   raise
  active={'id':m['id'],'context':ctx,'cache':cache,'backend':choice,'alias':advertised}
  save(DATA/'active.json',active)
  path=DATA/'launch-profiles.json';profiles=read(path);profile=profiles.setdefault(m['id'],{})
  profile.update({'backend':choice,choice:{'context':ctx,'cache':cache}})
  save(path,profiles)
  record_launch(m,ctx,cache,backend=choice)
def record_launch(m,ctx,cache,error=None,backend="llama"):
 # Metadata failure must never interfere with service recovery.
 try:
  import datetime
  from arclab.model_metadata import migrate,cache_path
  manager=__import__('types').SimpleNamespace(DATA=DATA,read=read,save=save)
  data=migrate(manager,m)
  event={'date':datetime.datetime.now(datetime.timezone.utc).isoformat(),'context':ctx,'cache':cache,'success':error is None,'error':error,'backend':backend}
  data['history'].append(event)
  if error is None and backend=='llama':
   data['launch']={'context':ctx,'cache':cache}
   data['capabilities']['sycl']='successful launch; quality not verified'
  save(cache_path(manager,m),data)
 except Exception as exc:notice('Не удалось записать историю: '+str(exc))

def stop():
 with locked('service'):
  container=inspect()
  if container.get('State',{}).get('Running'):
   active_backend(container).stop(sys.modules[__name__])
  notice('Модель остановлена.')

def restart(allow_busy=False):
 with locked('service'):
  container=inspect()
  if not container.get('State',{}).get('Running'):
   raise RuntimeError('Сначала запустите модель')
  if not allow_busy and busy_requests()!=0:
   raise RuntimeError('Есть активный запрос или его состояние неизвестно')
  active_backend(container).restart(sys.modules[__name__])
  wait_ready()


def listing():
 state,mid,ctx,ready=status()
 lines=['ArcHomeLab / B60 MODEL CONTROL',
        ('> ONLINE' if ready else '> '+state.upper())+'  |  '+mid+'  |  CONTEXT: '+ctx,
        '', 'КАТАЛОГ МОДЕЛЕЙ', '']
 for i,m in enumerate(catalog(),1):
  p=local(m);d=download_state(m);label='СКАЧАНА' if p else 'не скачана'
  active=mid==m['id'] and state=='running'
  if active:label='РАБОТАЕТ' if ready else 'ЗАПУСК'
  if not p and d.get('phase') in ('download','verify','metadata','paused','error'):
   total=d.get('total',0);label=PHASES.get(d['phase'],d['phase'])+(f" {d.get('bytes',0)/total:.0%}" if total else '')
  size=p.stat().st_size if p else read(DATA/(m['id']+'.metadata.json')).get('size',0)
  lines.append(('> ' if active else '  ')+f"[{i:02}] {m['name']} / {m['quant']}")
  lines.append('     '+label+(f'  |  {size/1e9:.2f} GB' if size else ''))
  lines.append('     '+m['note']);lines.append('')
 lines+=['',
         'Веса + кеш + буферы должны помещаться в VRAM.',
         'Новые модели: сначала скачать, затем запустить.']
 panel('B60 // PERSONAL MODEL TERMINAL',lines)

def main():
 parser=argparse.ArgumentParser(prog='arclab',description='Менеджер моделей Intel B60')
 from importlib.metadata import PackageNotFoundError, version
 try:project_version=version('ArcHomeLab')
 except PackageNotFoundError:project_version='source checkout'
 parser.add_argument('--version',action='version',version='ArcHomeLab '+project_version)
 parser.add_argument('action',nargs='?',default='menu',choices=['menu','list','download','start','stop','logs','gpu','benchmark','_download','pause','engine','name','restart'])
 parser.add_argument('--contexts',default='1024,4096,16384,32768');parser.add_argument('--repeats',type=int,default=3);parser.add_argument('--tokens',type=int,default=256);parser.add_argument('model',nargs='?');parser.add_argument('--context',type=int);parser.add_argument('--cache',choices=['f16','q8_0','q4_0']);parser.add_argument('--backend',choices=BACKENDS);parser.add_argument('--allow-busy',action='store_true');parser.add_argument('--display-name',default='');parser.add_argument('--background',action='store_true');a=parser.parse_args()
 if a.action=='menu':
  from arclab.models_tui import run as run_tui
  run_tui(sys.modules[__name__])
 elif a.action=='pause':pause_download(entry(a.model))
 elif a.action=='benchmark':
  from arclab.benchmark import benchmark
  benchmark(sys.modules[__name__],[int(x) for x in a.contexts.split(',')],a.repeats,a.tokens)
 elif a.action=='list':listing()
 elif a.action=='stop':stop()
 elif a.action=='restart':restart(a.allow_busy)
 elif a.action=='gpu':
  from arclab.gpu_monitor import monitor
  monitor()
 elif a.action=='logs':show_logs(active_backend(inspect()).logs(sys.modules[__name__]))
 elif a.action=='_download':worker(a.model)
 elif a.action=='download':download(entry(a.model),a.background)
 elif a.action=='start':launch(entry(a.model),a.context,a.cache,a.allow_busy,a.backend)
 elif a.action=='name':set_display_name(entry(a.model),a.display_name)
 elif a.action=='engine':
  from arclab.engine import engine_action
  action=a.model or 'status'
  if action not in ('status','check','update','rollback','vulkan'):parser.error('engine: status, check, update, rollback или vulkan')
  engine_action(sys.modules[__name__],action)
def cli():
 try:main()
 except KeyboardInterrupt:notice('Отменено.','SYSTEM // CANCELLED');sys.exit(130)
 except Exception as e:
  if interactive():notice(str(e),'SYSTEM // ERROR')
  else:print('Ошибка: '+str(e),file=sys.stderr)
  sys.exit(1)
