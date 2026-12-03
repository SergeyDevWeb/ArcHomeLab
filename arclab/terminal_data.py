"""Read-only snapshots and view projections, independent of Textual."""
import datetime
import json
import os
import pathlib
import shutil
import subprocess
import urllib.request
from arclab.model_metadata import facts


def valid_time(value):
    if not value or str(value).startswith('0001-'): return None
    try:
        parsed=datetime.datetime.fromisoformat(value.replace('Z','+00:00'))
        return parsed if parsed.tzinfo else None
    except (TypeError,ValueError): return None


def format_time(value):
    parsed=valid_time(value)
    if parsed is None: return 'нет данных'
    moscow=datetime.timezone(datetime.timedelta(hours=3))
    return parsed.astimezone(moscow).strftime('%d.%m.%Y %H:%M:%S МСК')


def model_times(model, data, live):
    history=data.get('history',[])
    starts=[e.get('date') for e in history if e.get('success') and e.get('action','start')=='start']
    stops=[e.get('date') for e in history if e.get('success') and e.get('action')=='stop']
    if live.get('model')==model['id']:
        state=live.get('container',{}).get('State',{})
        starts.append(state.get('StartedAt'))
        stops.append(state.get('FinishedAt'))
    latest=lambda values:max((v for v in values if valid_time(v)),key=valid_time,default=None)
    return latest(starts),latest(stops)


def active_banner(items, cache, live):
    mid=live.get('model')
    model=next((m for m in items if m['id']==mid),{'id':mid,'name':mid or 'неизвестная модель','quant':'—','repo':''})
    state=live.get('container',{}).get('State',{})
    running=state.get('Running',False)
    start,stop=model_times(model,cache.get(mid,{}),live)
    name=model['name']+' / '+model['quant']+' / '+model.get('repo','').split('/')[0]
    headline=('▶ СЕЙЧАС РАБОТАЕТ: '+name) if running else ('■ МОДЕЛЬ НЕ ЗАПУЩЕНА' if state else '? СОСТОЯНИЕ МОДЕЛИ НЕДОСТУПНО')
    ready=(live.get('health') or {}).get('status')=='ok'
    lines=[headline]
    if not running and mid: lines.append('Последняя модель контейнера: '+name)
    lines.append('Последний старт: '+format_time(start))
    lines.append('Последняя остановка: '+format_time(stop))
    lines.append(('API: готова' if ready else 'API: не готова / недоступна')+' • контекст: '+str(live.get('context') or '—')+' • ID: '+str(mid or '—'))
    return '\n'.join(lines)


def command(args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=3).strip()
    except (OSError, subprocess.SubprocessError): return ''


def snapshot(manager, previous=None):
    from arclab.gpu_monitor import sample, activity
    gpu = sample()
    previous = previous or gpu
    gpu['activity'] = activity(previous, gpu)
    dt = gpu['time'] - previous['time']
    gpu['power'] = ((gpu['energy'] - previous['energy']) / dt / 1e6
                    if dt > 0 and gpu.get('energy') is not None and previous.get('energy') is not None and gpu['energy'] >= previous['energy'] else None)
    raw = command(['docker', 'inspect', manager.CONTAINER])
    container = json.loads(raw)[0] if raw else {}
    args = container.get('Config', {}).get('Cmd', []) or []
    def arg(key): return args[args.index(key)+1] if key in args and args.index(key)+1 < len(args) else None
    base = manager.API
    health = None
    if container.get('State', {}).get('Running'):
        try:
            with urllib.request.urlopen(base + '/health', timeout=2) as response: health = json.load(response)
        except Exception: pass
    metrics={}
    if health:
        try:
            with urllib.request.urlopen(base+'/metrics', timeout=2) as response:
                for line in response.read(262144).decode().splitlines():
                    if line and not line.startswith('#'):
                        key, value=line.rsplit(' ',1)
                        if key in ('llamacpp:requests_processing','llamacpp:requests_deferred','llamacpp:predicted_tokens_seconds'):
                            metrics[key]=float(value)
        except Exception: pass
    uptime=None
    try:
        started=datetime.datetime.fromisoformat(container['State']['StartedAt'].replace('Z','+00:00'))
        uptime=int((datetime.datetime.now(datetime.timezone.utc)-started).total_seconds())
    except (KeyError,ValueError): pass
    mem = {}
    try:
        for line in pathlib.Path('/proc/meminfo').read_text().splitlines():
            k, v = line.split(':'); mem[k] = int(v.strip().split()[0]) * 1024
    except OSError: pass
    from arclab.backends import active_backend
    runtime=active_backend(container)
    return {'gpu':gpu, 'container':container, 'model':manager.container_model(container) if hasattr(manager, 'container_model') else arg('--alias'), 'context':arg('--ctx' if runtime.id=='tensorfold' else '-c'),
            'health':health, 'metrics':metrics, 'uptime_seconds':uptime, 'backend':runtime.name, 'base':base,
            'memory':mem, 'load':os.getloadavg(), 'disk_free':shutil.disk_usage(manager.MODELS if manager.MODELS.exists() else manager.HOME).free}


def benchmarks(manager):
    reports = []
    for path in sorted((manager.DATA / 'benchmarks').glob('*.json'), reverse=True):
        try:
            report = json.loads(path.read_text()); report['path'] = str(path); reports.append(report)
        except (OSError, ValueError): continue
    return reports


def row_data(manager, model, data, live, reports):
    result = facts(model, data)
    result.update(id=model['id'], name=model['name'])
    p = manager.local(model)
    state = manager.download_state(model)
    result['status'] = 'ACTIVE' if live.get('model') == model['id'] and live.get('container', {}).get('State', {}).get('Running') else ('LOCAL' if p else state.get('phase','REMOTE').upper())
    result['path'] = str(p) if p else None
    matching = [r for r in reports if r.get('model') == model['id'] and r.get('complete')]
    result['benchmark'] = matching[0] if matching else {}
    runs = result['benchmark'].get('runs', [])
    result['tested'] = max((r.get('prompt_n', 0) + r.get('predicted_n', 0) for r in runs), default=None)
    result['generation'] = runs[-1].get('predicted_per_second') if runs else None
    result['prompt'] = runs[-1].get('prompt_per_second') if runs else None
    result['launch_context'] = live.get('context') if live.get('model') == model['id'] else data.get('launch', {}).get('context')
    result['last_start'],result['last_stop']=model_times(model,data,live)
    result['download'] = state
    return result


def ordered(rows, search='', mode='ALL', sort='family'):
    rows = [r for r in rows if search.casefold() in ' '.join(str(v) for v in (r['id'],r['name'],r['quantizer'],r['quantization'],r['family'])).casefold()]
    if mode != 'ALL': rows = [r for r in rows if r['status'] == mode or (mode == 'LOCAL' and r.get('path'))]
    if sort in ('size', 'generation', 'prompt', 'max_context'):
        return sorted(rows, key=lambda r: (-(r.get(sort) or 0), r['id']))
    return sorted(rows, key=lambda r: (str(r.get(sort) or '').casefold(), r['quantizer'].casefold(), r['quantization'], r['id']))


def display(value):
    if value is None or value == '': return '—'
    if isinstance(value, float): return f'{value:.1f}'
    if isinstance(value, (dict, list)): return json.dumps(value, ensure_ascii=False)
    return str(value)


def details(model, data, row):
    md = data.get('local', {}).get('metadata', {})
    pairs = [('Состояние','▶ СЕЙЧАС РАБОТАЕТ' if row['status']=='ACTIVE' else 'Не запущена'),('Последний старт',format_time(row.get('last_start'))),('Последняя остановка',format_time(row.get('last_stop'))),('ID',model['id']),('Полное название',md.get('general.name') or model['name']),('Исходный автор (GGUF)',row['original_author']),
             ('Автор GGUF',row['quantizer']),('Base model (HF)',data.get('artifact',{}).get('base_model')),
             ('Архитектура (GGUF)',row['architecture']),('Тип',row['type']),('Параметры (GGUF/тензоры)',row['parameters']),
             ('Активные параметры (заявлено)',row['active_parameters']),('Слои',row['layers']),('Эксперты / активные',f"{display(row['experts'])} / {display(row['active_experts'])}"),
             ('Embedding / heads / KV',f"{display(row['embedding'])} / {display(row['heads'])} / {display(row['kv_heads'])}"),
             ('Квантизация',row['quantization']),('Размер, байт',row['size']),('Путь',row['path']),('HF','https://huggingface.co/'+model['repo']),
             ('Загрузка (байты, этап, ошибка)',row.get('download')),('Файл',model['file']),('Revision',data.get('artifact',{}).get('revision')),
             ('Макс. контекст (GGUF)',row['max_context']),('Контекст запуска',row['launch_context']),('Проверенный вход+выход',row['tested']),
             ('Последняя генерация ток/с',row['generation']),('Последний prompt ток/с',row['prompt']),
             ('Последний бенчмарк',row['benchmark'].get('created')),('Параметры теста',row['benchmark'].get('environment')),
             ('Reasoning (проверено)',data.get('capabilities',{}).get('reasoning','UNKNOWN')),
             ('Tool calling (проверено)',data.get('capabilities',{}).get('tools','UNKNOWN')),
             ('SYCL (проверено)',data.get('capabilities',{}).get('sycl','UNKNOWN')),
             ('Последняя ошибка запуска',next((e.get('error') for e in reversed(data.get('history',[])) if e.get('error')),None)),('История запусков',data.get('history',[])),('Ошибка HF',data.get('remote_error')),
             ('Типы тензоров (GGML ID)',data.get('local',{}).get('tensor_types')),
             ('Недостающие части',data.get('local',{}).get('missing_shards')),('Описание (GGUF)',md.get('general.description')),
             ('Chat template (не доказательство tool calling)',md.get('tokenizer.chat_template'))]
    return '\n\n'.join(f'{key}: {display(value)}' for key,value in pairs)
