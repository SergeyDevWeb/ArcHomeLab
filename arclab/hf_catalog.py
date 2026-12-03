"""User-owned GGUF catalog. Public HF repositories, single-file text models."""
import hashlib
import json
import pathlib
import re
import shlex
import urllib.error
import urllib.parse
import urllib.request
from arclab.terminal_ui import screen, panel, prompt, notice


def safe_path(value):
 return isinstance(value,str) and bool(value) and not value.startswith('/') and all(x not in ('','.','..') for x in value.split('/')) and not any(ord(c)<32 or c=='\\' for c in value)


def parse_source(source):
 source=source.strip();revision='main';filename=None
 if source.startswith('hf download '):
  args=shlex.split(source)
  if len(args)!=3:raise ValueError('Вставьте hf download и одну hf:// ссылку без дополнительных параметров')
  source=args[2]
 if source.startswith('hf://'):
  parts=source[5:].split('/',2)
  if len(parts)!=3:raise ValueError('Пример: hf://автор/репозиторий/модель.gguf')
  source='https://huggingface.co/'+parts[0]+'/'+parts[1]+'/resolve/main/'+parts[2]
 if source.startswith(('https://','http://')):
  u=urllib.parse.urlsplit(source)
  if u.scheme!='https' or u.netloc!='huggingface.co':raise ValueError('Нужна HTTPS-ссылка на huggingface.co')
  parts=u.path.strip('/').split('/')
  if len(parts)<2:raise ValueError('Укажите автора и репозиторий')
  repo='/'.join(parts[:2])
  if len(parts)>2:
   if len(parts)<4 or parts[2] not in ('blob','resolve','tree'):raise ValueError('Нужна ссылка на репозиторий или GGUF-файл')
   revision=urllib.parse.unquote(parts[3])
   if parts[2] in ('blob','resolve'):
    filename=urllib.parse.unquote('/'.join(parts[4:]))
    if not safe_path(filename):raise ValueError('Некорректный путь файла')
 elif re.fullmatch(r'[\w.-]+/[\w.-]+',source):repo=source
 else:raise ValueError('Пример: автор/имя-GGUF или https://huggingface.co/автор/имя-GGUF')
 if not re.fullmatch(r'[\w.-]+/[\w.-]+',repo) or not safe_path(repo):raise ValueError('Некорректное имя репозитория')
 if not revision or any(ord(c)<32 for c in revision):raise ValueError('Некорректная ревизия')
 return repo,revision,filename


def fetch(repo,revision):
 url='https://huggingface.co/api/models/'+repo+'/revision/'+urllib.parse.quote(revision,safe='')+'?blobs=true'
 try:
  with urllib.request.urlopen(url,timeout=40) as response:return json.load(response)
 except urllib.error.HTTPError as e:
  e.close()
  if e.code in (401,403):raise ValueError('Репозиторий закрыт или требует согласия. Сейчас поддерживаются публичные модели без токена.') from e
  if e.code==404:raise ValueError('Репозиторий или ревизия не найдены; проверьте ссылку и публичный доступ.') from e
  raise


def supported_file(name):
 return safe_path(name) and name.lower().endswith('.gguf') and not re.search(r'-\d{5}-of-\d{5}\.gguf$',name,re.I) and 'mmproj' not in pathlib.PurePosixPath(name).name.lower()


def custom(manager):
 path=manager.DATA/'custom-models.json'
 if not path.exists():return []
 try:items=json.loads(path.read_text())
 except (OSError,ValueError) as e:raise ValueError('Не удалось прочитать '+str(path)) from e
 if not isinstance(items,list):raise ValueError('Повреждён пользовательский каталог')
 ids={m['id'] for m in manager.CATALOG}
 for item in items:
  if not isinstance(item,dict) or not all(isinstance(item.get(k),str) for k in ('id','name','quant','repo','file','note','revision')):raise ValueError('Повреждена запись пользовательского каталога')
  if not re.fullmatch(r'hf-[a-f0-9]{16}',item['id']) or item['id'] in ids or not supported_file(item['file']) or 'existing' in item:raise ValueError('Некорректная запись пользовательского каталога')
  parse_source(item['repo'])
  if not re.fullmatch(r'[a-f0-9]{40,64}',item['revision']):raise ValueError('Некорректная ревизия каталога')
  ids.add(item['id'])
 return items


def register(manager,repo,info,file):
 name=file['rfilename']
 if not supported_file(name):raise ValueError('Нужен одиночный GGUF; части модели и mmproj пока не поддерживаются.')
 sha=file.get('lfs',{}).get('sha256');size=file.get('size',file.get('lfs',{}).get('size'));commit=info.get('sha','')
 if not isinstance(size,int) or size<=0 or not re.fullmatch(r'[a-f0-9]{64}',sha or '') or not re.fullmatch(r'[a-f0-9]{40,64}',commit):raise ValueError('Нет размера файла, SHA256 или версии репозитория')
 with manager.locked('catalog'):
  items=custom(manager)
  for item in manager.CATALOG+items:
   if item['repo']==repo and item['file']==name and item.get('revision')==commit:return item,False
  mid='hf-'+hashlib.sha256((repo+'\n'+name+'\n'+commit).encode()).hexdigest()[:16]
  from arclab.model_metadata import quantization
  item=dict(id=mid,name=repo.split('/')[1],quant=quantization(name),repo=repo,file=name,revision=commit,note='Добавлена вами · совместимость и контекст не проверены')
  manager.save(manager.DATA/(mid+'.metadata.json'),{'size':size,'sha256':sha,'url':'https://huggingface.co/'+repo+'/resolve/'+commit+'/'+urllib.parse.quote(name)})
  from arclab.model_metadata import migrate, hf_metadata, cache_path
  enriched=migrate(manager,item)
  enriched['artifact'].update(hf_metadata(repo,info,name))
  manager.save(cache_path(manager,item),enriched)
  manager.save(manager.DATA/'custom-models.json',items+[item])
  return item,True


def add_menu(manager):
 screen('HUGGING FACE // ADD MODEL',['Вставьте ссылку на репозиторий или GGUF-файл.', 'Также: hf://… или hf download hf://…', 'Можно указать автор/имя-GGUF. Enter — назад.', 'Поддерживаются публичные одиночные GGUF для текстовых моделей.'])
 source=prompt('Hugging Face > ').strip()
 if not source:return
 repo,revision,filename=parse_source(source)
 notice('Получаю список файлов...','HUGGING FACE // CONNECTING')
 info=fetch(repo,revision)
 files=sorted([x for x in info.get('siblings',[]) if supported_file(x.get('rfilename',''))],key=lambda x:x['rfilename'])
 if filename:
  files=[x for x in files if x['rfilename']==filename]
  if not files:raise ValueError('Этот файл не найден или не поддерживается. Нужен одиночный GGUF, не mmproj и не часть модели.')
 if not files:raise ValueError('Нет одиночных GGUF. Найдите GGUF-версию модели; safetensors и разбитые на части GGUF пока не поддерживаются.')
 if not filename:
  page=0
  while True:
   visible=files[page*10:(page+1)*10]
   screen('HUGGING FACE // SELECT GGUF', [repo]+[f"[{page*10+i+1}] {x['rfilename']}  |  {x.get('size',x.get('lfs',{}).get('size',0))/1e9:.2f} ГБ" for i,x in enumerate(visible)]+['[n] Далее  [p] Назад  [Enter] Отмена'])
   choice=prompt('Номер файла > ').strip().lower()
   if not choice:return
   if choice=='n':page=min(page+1,(len(files)-1)//10);continue
   if choice=='p':page=max(0,page-1);continue
   if choice.isdigit() and 1<=int(choice)<=len(files):selected=files[int(choice)-1];break
   notice('Введите номер файла из списка.')
 else:selected=files[0]
 size=selected.get('size',selected.get('lfs',{}).get('size',0))
 panel('HUGGING FACE // REGISTER',[repo,selected['rfilename'],f'Вес файла: {size/1e9:.2f} ГБ','Добавление сохраняет модель в меню. Скачивание — отдельное действие.', 'Совместимость с движком и доступный контекст зависят от модели.']+(['Веса больше 24 ГиБ: текущий менеджер не сможет запустить их целиком на GPU.'] if size>24*1024**3 else []))
 if prompt('Добавить? [Enter — да / n — отмена] ').strip().lower()=='n':return
 item,created=register(manager,repo,info,selected)
 notice(('Добавлена: ' if created else 'Уже есть в каталоге: ')+item['name']+'\nВыберите её номер → 1, чтобы скачать.','CATALOG // SAVED')
