"""Repeatable llama.cpp prompt/decode benchmarks using actual token IDs."""
import datetime
import statistics
import os
import time
from arclab.terminal_ui import panel, notice, report_progress


def benchmark(manager, contexts=(1024, 4096, 16384, 32768), repeats=3, tokens=256):
 contexts=list(contexts)
 if not contexts or min(contexts)<1 or repeats<1 or tokens<1:
  raise ValueError('Контексты, повторы и длина ответа должны быть положительными')
 with manager.locked('service'):
  state,model,capacity,ready=manager.status()
  if not ready:raise RuntimeError('Сначала запустите текстовую модель и дождитесь готовности')
  if hasattr(manager, 'active_backend') and manager.active_backend(manager.inspect()).id == 'tensorfold':
   raise RuntimeError('Этот бенчмарк использует API /completion и /tokenize llama.cpp. TensorFold поддерживает чат API.')
  base=manager.live_base()
  props=manager.api('/props',base=base)
  capacity=int(props.get('default_generation_settings',{}).get('n_ctx',capacity))
  if os.environ.get('ARCLAB_PROGRESS')=='1':
   contexts=[size for size in contexts if size+tokens+8<=capacity] or [capacity-tokens-8]
   if min(contexts)<1:raise RuntimeError('Контекст слишком мал для теста')
  if hasattr(manager,'busy_requests') and manager.busy_requests():
   raise RuntimeError('Дождитесь завершения активного запроса')
  if max(contexts)+tokens+8>capacity:
   raise ValueError(f'Вход + ответ превышают контекст модели {capacity}. Уменьшите --contexts или запустите модель с большим контекстом.')
  unit='The experiment records temperature, pressure and elapsed time. Explain the observations and continue the detailed analysis.\n'
  seed=manager.api('/tokenize',{'content':unit,'add_special':False},base=base)['tokens']
  if not seed:raise RuntimeError('Токенизатор вернул пустой результат')
  prompt=(seed*((max(contexts)+len(seed)-1)//len(seed)))[:max(contexts)]
  report={'model':model,'capacity':capacity,'contexts':contexts,'repeats':repeats,'output_tokens':tokens,
          'created':datetime.datetime.now(datetime.timezone.utc).isoformat(),'runs':[],
          'method':'raw token prompts; cache_prompt=false; ignore_eos=true; temperature=0; warmup excluded'}
  try:
   name=manager.display_name(manager.entry(model))
  except (AttributeError, ValueError):
   name=model
  report['display_name']=name
  report['environment']=benchmark_environment(manager,model,props)
  path=manager.DATA/'benchmarks'/('benchmark-'+str(time.time_ns())+'.json')
  panel('BENCHMARK // WARMUP',[f'Модель: {name} | Контекст: {capacity}',f'Прогрев, затем {len(contexts)*repeats} замеров.', 'Не отправляйте модели другие задачи.', 'Ctrl+C — прервать; результаты сохраняются.'])
  manager.save(path,report)
  sampler=VRAMSampler();sampler.start()
  try:
   total=len(contexts)*repeats
   report_progress('Прогрев модели',0,total)
   manager.api('/completion',{'prompt':prompt[:32],'n_predict':16,'cache_prompt':False,'ignore_eos':True,'temperature':0},timeout=3600,base=base)
   notice('Прогрев завершён. Начинаю замеры.','BENCHMARK // RUNNING')
   for size in contexts:
    for repeat in range(1,repeats+1):
     report_progress(f'Замер {len(report["runs"])+1}/{total} · вход {size} токенов · повтор {repeat}/{repeats}',len(report['runs']),total)
     started=time.monotonic()
     result=manager.api('/completion',{'prompt':prompt[:size],'n_predict':tokens,'cache_prompt':False,
       'ignore_eos':True,'temperature':0,'seed':42},timeout=3600,base=base)
     timings=result['timings']
     row={'requested_prompt_tokens':size,'repeat':repeat,'wall_seconds':time.monotonic()-started,**timings}
     report['runs'].append(row);manager.save(path,report)
     panel(f'BENCHMARK // {len(report["runs"])}/{len(contexts)*repeats}', [f'Вход: {size} токенов | Повтор: {repeat}/{repeats}', f"Обработка: {timings['prompt_per_second']:.2f} ток/с", f"Генерация: {timings['predicted_per_second']:.2f} ток/с", f"Выход: {timings['predicted_n']} токенов | Время: {row['wall_seconds']:.1f} с"])
     report_progress(f'Готово {len(report["runs"])}/{total} · {timings["predicted_per_second"]:.2f} ток/с',len(report['runs']),total)
     if result.get('truncated') or timings['predicted_n']!=tokens or abs(timings['prompt_n']-size)>1:
      raise RuntimeError('Сервер изменил длину входа/выхода; проверьте сохранённые результаты')
   report['summary']=[{'prompt_tokens':size,'median_generation_tps':statistics.median(r['predicted_per_second'] for r in report['runs'] if r['requested_prompt_tokens']==size),
      'median_prompt_tps':statistics.median(r['prompt_per_second'] for r in report['runs'] if r['requested_prompt_tokens']==size)} for size in contexts]
   report['complete']=True
   panel('BENCHMARK // RESULTS',['Медианная скорость генерации:']+[f"{row['prompt_tokens']} входных токенов: {row['median_generation_tps']:.2f} ток/с" for row in report['summary']])
  except BaseException as exc:
   report['complete']=False;report['error']=type(exc).__name__+': '+str(exc)
   raise
  finally:
   sampler.stop()
   report['environment']['peak_vram_bytes']=sampler.peak
   report['environment']['vram_sampling']='driver total used; sampled every 0.5s; includes other processes'
   manager.save(path,report);notice('Результаты: '+str(path),'BENCHMARK // SAVED')


def benchmark_environment(manager, model, props):
 """Read-only provenance. Never execute a second model or restart a service."""
 environment={'backend':'llama.cpp / SYCL','gpu':'Intel Arc Pro B60',
              'llama_version':props.get('build_info'), 'peak_vram_bytes':None}
 try:
  container=manager.inspect()
  if hasattr(manager,'active_backend'):environment['backend']=manager.active_backend(container).name
  environment.update(image=container.get('Image'),launch_args=container.get('Config',{}).get('Cmd'))
 except Exception:pass
 try:
  m=manager.entry(model)
  environment.update(quantization=m['quant'],repository=m['repo'],revision=m.get('revision'),filename=m['file'])
 except Exception:pass
 return environment


class VRAMSampler:
 def __init__(self):
  import threading
  self.event=threading.Event();self.peak=None
  self.thread=threading.Thread(target=self.run,daemon=True)
 def start(self):self.thread.start()
 def run(self):
  from arclab.gpu_monitor import memory
  while not self.event.is_set():
   try:
    _,used=memory();self.peak=max(self.peak or 0,used)
   except (OSError,ValueError):pass
   self.event.wait(0.5)
 def stop(self):self.event.set();self.thread.join(timeout=2)
