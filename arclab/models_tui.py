"""ArcHomeLab TUI. Service changes are explicit, confirmed subprocess actions only."""
import asyncio
import json
import os
import time
import pathlib
import signal
import sys
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll, Vertical
from textual.screen import ModalScreen
from textual.widgets import Static, Input, DataTable, Footer, Button, SelectionList, ProgressBar, Select
from arclab.backends import BACKENDS
from arclab import model_metadata as metadata
from arclab import terminal_data as views


class Question(ModalScreen):
    BINDINGS = [('escape', 'cancel', 'Отмена')]

    def __init__(self, title, value='', hint='Введите значение'):
        super().__init__()
        self.title_text, self.value, self.hint = title, value, hint

    def compose(self):
        with Vertical(id='dialog'):
            yield Static(self.title_text, markup=False)
            yield Input(value=self.value, placeholder=self.hint, id='answer')
            with Horizontal(classes='actions'):
                yield Button('OK', id='accept', variant='primary')
                yield Button('Отмена', id='cancel')

    def on_mount(self): self.query_one(Input).focus()
    def on_input_submitted(self, event): self.dismiss(event.value.strip())
    def on_button_pressed(self, event):
        self.dismiss(self.query_one(Input).value.strip() if event.button.id == 'accept' else None)
    def action_cancel(self): self.dismiss(None)


class Actions(ModalScreen):
    BINDINGS = [('escape', 'cancel', 'Назад')]

    def __init__(self, title, choices):
        super().__init__()
        self.title_text, self.choices = title, choices

    def compose(self):
        with Vertical(id='dialog'):
            yield Static(self.title_text, markup=False)
            for key, label in self.choices:
                yield Button(label, id=key, variant='primary' if key == 'accept' else 'default')
            yield Button('Назад', id='cancel')

    def on_mount(self): self.query_one('#cancel').focus()
    def on_button_pressed(self, event):
        self.dismiss(event.button.id if event.button.id != 'cancel' else None)
    def action_cancel(self): self.dismiss(None)


class LaunchSettings(ModalScreen):
    BINDINGS = [('escape', 'cancel', 'Назад')]

    def __init__(self, name, ctx, recommended):
        super().__init__()
        self.model_name = name
        self.ctx = ctx
        self.recommended = recommended

    def compose(self):
        descriptions = [
            ('f16', 'f16 · точный, больше памяти'),
            ('q8_0', 'q8_0 · баланс'),
            ('q4_0', 'q4_0 · меньше памяти, ниже точность'),
        ]
        options = [
            (label + (' · по умолчанию' if value == self.recommended else ''), value)
            for value, label in descriptions
        ]
        with Vertical(id='dialog'):
            yield Static(f'{self.model_name} · контекст {self.ctx//1024}K', markup=False)
            yield Static('Кэш хранит расчёты по контексту. Сжатие экономит память видеокарты.', markup=False)
            yield Select(options, value=self.recommended, allow_blank=False, id='launch-cache')
            with Horizontal(classes='actions'):
                yield Button('Запустить модель', id='launch-now', variant='primary')
                yield Button('Отмена', id='cancel')

    def on_mount(self): self.query_one(Select).focus()

    def on_button_pressed(self, event):
        self.dismiss(self.query_one(Select).value if event.button.id == 'launch-now' else None)

    def action_cancel(self): self.dismiss(None)


class Operation(ModalScreen):
    def __init__(self, title, *, cancellable=False):
        super().__init__()
        self.title_text = title
        self.cancellable = cancellable
        self.process = None
        self.label = 'Подготовка'
        self.started = time.monotonic()

    def compose(self):
        with Vertical(id='dialog'):
            yield Static(self.title_text, markup=False, classes='operation-title')
            yield Static(self.label, id='operation-stage', markup=False)
            yield ProgressBar(total=None, show_eta=False, id='operation-progress')
            yield Static('', id='operation-time', markup=False)
            if self.cancellable:
                yield Button('Отменить запуск', id='cancel-operation')

    def on_button_pressed(self, event):
        if event.button.id != 'cancel-operation' or self.process is None or self.process.returncode is not None:
            return
        try:
            self.process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            return
        event.button.disabled = True
        self.update_stage('Отменяю запуск…')

    def on_mount(self):
        self.set_interval(1, self.tick)
        self.tick()

    def tick(self):
        elapsed = int(time.monotonic() - self.started)
        self.query_one('#operation-time', Static).update(f'Прошло {elapsed // 60}:{elapsed % 60:02d}')

    def update_stage(self, label, completed=None, total=None):
        self.label = label
        self.query_one('#operation-stage', Static).update(label)
        self.query_one(ProgressBar).update(total=total, progress=completed or 0)


class DownloadProgress(Operation):
    BINDINGS = [('escape', 'background', 'В фон')]

    def __init__(self, manager, model):
        super().__init__('Скачивание · '+manager.display_name(model))
        self.manager, self.model = manager, model
        self.previous = None

    def on_mount(self):
        self.query_one('#dialog').mount(Button('Продолжить в фоне', id='background'), Button('Пауза', id='pause-download'))
        self.set_interval(1, self.tick)

    def tick(self):
        super().tick()
        state = self.manager.download_state(self.model)
        phase = state.get('phase')
        count = state.get('verified', 0) if phase == 'verify' else state.get('bytes', 0)
        total = state.get('total') or None
        now = time.monotonic()
        text = self.manager.PHASES.get(phase, 'Подготовка')
        if total:
            text += f' · {count/1e9:.2f} / {total/1e9:.2f} ГБ'
        if phase == 'download' and self.previous and self.previous[0] == phase:
            speed = (count - self.previous[1]) / max(.01, now-self.previous[2])
            if speed > 0 and total:
                text += f' · {speed/1e6:.1f} МБ/с · ~{max(0,total-count)/speed/60:.1f} мин'
        if phase == 'error':
            text += ' · '+state.get('error', '')
        self.previous = (phase, count, now)
        self.update_stage(text, count, total)
        if phase in ('complete', 'paused', 'error'):
            self.query_one('#background', Button).label = 'Закрыть'
            self.query_one('#pause-download', Button).disabled = True

    def action_background(self): self.dismiss()

    def on_button_pressed(self, event):
        if event.button.id == 'pause-download':
            self.manager.pause_download(self.model)
            event.button.disabled = True
        else:
            self.dismiss()



class Document(ModalScreen):
    BINDINGS = [('escape','close','Назад'),('q','close','Назад')]
    def __init__(self, title, body): super().__init__(); self.heading=title; self.body=body
    def compose(self):
        with Vertical(id='document'):
            yield Static(self.heading, markup=False)
            with VerticalScroll(): yield Static(self.body, markup=False, id='document-body')
            yield Button('Назад', id='back')
    def on_button_pressed(self): self.dismiss()
    def action_close(self): self.dismiss()


class GPUMonitor(ModalScreen):
    BINDINGS=[('escape','close','Назад'),('q','close','Назад'),('g','close','Назад')]
    def compose(self):
        with Vertical(id='gpu-panel'):
            yield Static('ArcHomeLab  /  B60 HARDWARE MONITOR',id='gpu-title')
            with VerticalScroll():
                yield Static(id='gpu-content')
            yield Static('Обновление 2.5 с • Esc / G — назад',id='gpu-foot')
            yield Button('Назад',id='gpu-back')
    def on_mount(self): self.refresh_readings()
    def on_resize(self): self.call_after_refresh(self.refresh_readings)
    def refresh_readings(self):
        if not self.is_mounted: return
        live=self.app.live; g=live.get('gpu',{}); mem=live.get('memory',{})
        content=Text()
        width=max(10,min(58,self.size.width-20))
        def line(text='',style='#78ef93'): content.append(text+'\n',style)
        def section(text):
            line();line('── '+text+' '+('─'*max(0,width-len(text)-4)),'bold #c4ffd1')
        def gauge(label,value,detail=''):
            line(label,'bold #c4ffd1')
            if value is None:
                line('░'*width+'  —','#285438')
            else:
                value=max(0,min(100,value));filled=round(width*value/100)
                content.append('█'*filled,'bold #78ef93')
                content.append('░'*(width-filled),'#285438')
                line(f'  {value:.1f}%','#c4ffd1')
            if detail: line(detail,'#98bca2')
            line()
        def fmt(value,unit='',scale=1):
            return f'{value/scale:.1f} {unit}'.strip() if value is not None else 'нет данных'
        section('GPU / INTEL ARC PRO B60')
        gauge('АКТИВНОСТЬ GPU',g.get('activity'))
        used,total=g.get('used'),g.get('total')
        percent=100*used/total if total and used is not None else None
        detail=fmt(used,'ГиБ',1024**3)+' / '+fmt(total,'ГиБ',1024**3)
        if total and used is not None: detail+='  •  свободно '+fmt(total-used,'ГиБ',1024**3)
        gauge('ВИДЕОПАМЯТЬ',percent,detail)
        section('ДАТЧИКИ')
        for label,value,unit,scale in [('Температура GPU',g.get('pkg'),'°C',1000),('Температура VRAM',g.get('vram'),'°C',1000),('Потребление',g.get('power'),'Вт',1),('Вентилятор',g.get('fan'),'об/мин',1),('Частота GPU',g.get('freq'),'МГц',1)]:
            content.append(f'{label:<20}','#98bca2');line(fmt(value,unit,scale),'bold #c4ffd1')
        section('СЕРВЕР')
        total,free=mem.get('MemTotal'),mem.get('MemAvailable')
        used=total-free if total and free is not None else None
        gauge('ОПЕРАТИВНАЯ ПАМЯТЬ',100*used/total if used is not None and total else None,fmt(used,'ГиБ',1024**3)+' / '+fmt(total,'ГиБ',1024**3))
        line('Диск: свободно '+fmt(live.get('disk_free'),'ГиБ',1024**3))
        load=live.get('load',[])
        line('CPU load: '+(' / '.join(f'{v:.2f}' for v in load) or 'нет данных'))
        line();line('GPU activity — доля времени вне простоя.','#98bca2')
        self.query_one('#gpu-content',Static).update(content)
    def on_button_pressed(self): self.dismiss()
    def action_close(self): self.dismiss()


class ChooseFiles(ModalScreen):
    BINDINGS = [('escape','cancel','Отмена')]
    def __init__(self, repo, files): super().__init__(); self.repo=repo; self.files=files
    def compose(self):
        with Vertical(id='document'):
            yield Static(self.repo+' — пробел/мышь: выбрать несколько GGUF', markup=False)
            yield SelectionList(*[(f"{f['rfilename']} | {(f.get('size') or f.get('lfs',{}).get('size',0))/1e9:.2f} GB",i,False) for i,f in enumerate(self.files)])
            yield Button('Добавить выбранные',id='add')
            yield Button('Отмена',id='cancel')
    def on_button_pressed(self,event):
        self.dismiss(self.query_one(SelectionList).selected if event.button.id=='add' else None)
    def action_cancel(self): self.dismiss(None)


class ModelTerminal(App):
    TITLE = 'ArcHomeLab • Intel Arc Pro B60'
    CSS = '''
    Screen { background: #030a05; color: #78ef93; scrollbar-color: #328349; scrollbar-background: #07170c; }
    #top { height: 2; border-bottom: solid #328349; color: #a4ffb3; text-style: bold; padding: 0 1; }
    #telemetry { height: 4; padding: 0 1; color: #a4ffb3; }
    #search { height: 3; }
    #main { height: 1fr; }
    #catalog { width: 1fr; height: 1fr; background: #030a05; color: #78ef93; }
    DataTable > .datatable--header { background: #12371c; color: #a4ffb3; }
    DataTable > .datatable--cursor { background: #28643b; color: #ddffe5; }
    #detail-scroll { width: 38%; border-left: solid #328349; padding: 0 1; }
    #status { height: 2; color: #a4ffb3; padding: 0 1; }
    Footer { background: #12371c; }
    ModalScreen { align: center middle; background: #000000 65%; }
    #dialog { width: 80%; max-width: 100; height: auto; max-height: 90%; padding: 1 2; border: solid #78ef93; background: #07170c; overflow-y: auto; }
    .actions { height: auto; }
    .operation-title { text-style: bold; color: #c4ffd1; margin-bottom: 1; }
    #operation-stage { min-height: 2; }
    #operation-time { color: #98bca2; }
    #document { width: 94%; height: 90%; padding: 1 2; border: solid #78ef93; background: #07170c; }
    #document VerticalScroll { height: 1fr; }
    #gpu-panel { width: 94%; max-width: 100; height: 92%; padding: 1 2; border: double #328349; background: #030a05; }
    #gpu-title { height: 2; color: #c4ffd1; text-style: bold; border-bottom: solid #328349; }
    #gpu-panel VerticalScroll { height: 1fr; }
    VerticalScroll { scrollbar-color: #328349; scrollbar-color-hover: #78ef93; scrollbar-color-active: #a4ffb3; scrollbar-background: #07170c; }
    #gpu-foot { height: 1; color: #98bca2; }
    SelectionList { height: 1fr; }
    Button { background: #12371c; color: #a4ffb3; }
    Input { background: #07170c; color: #a4ffb3; border: solid #328349; }
    '''
    BINDINGS = [Binding('q','safe_quit','Выход'),Binding('i','info','Карточка'),Binding('a','add','Добавить'),
                Binding('d','download','Скачать'),Binding('b','benchmarks','Тесты'),Binding('g','gpu','GPU'),
                Binding('f','filter','Фильтр'),Binding('/','search','Поиск'),Binding('m','metadata','Метаданные'),
                Binding('l','logs','Журнал'),
                Binding('s','stop','Стоп'),Binding('e','engine','Движок'),Binding('r','refresh','Обновить'),Binding('o','sort','Сортировка'),
                Binding('escape','focus_table','Каталог',show=False)]
    def __init__(self, manager, *, poll=True):
        super().__init__(); self.manager=manager; self.poll=poll; self.items=[]; self.cache={}; self.rows=[]
        self.live={}; self.reports=[]; self.mode='ALL'; self.sort='family'; self.polling=False; self.busy=False; self.meta_busy=False; self.columns_spec=[]; self.table_signature=None
    def compose(self):
        yield Static(self.TITLE,id='top',markup=False)
        yield Static('Считываю состояние…',id='telemetry',markup=False)
        yield Input(placeholder='/ Поиск: модель, автор, квантизация, ID',id='search')
        with Horizontal(id='main'):
            yield DataTable(id='catalog',cursor_type='row',zebra_stripes=True)
            with VerticalScroll(id='detail-scroll'): yield Static('Выберите модель',id='details',markup=False)
        yield Static('▶ РАБОТАЕТ — активная модель (вверху списка) • Enter: действия • I: карточка',id='status',markup=False)
        yield Footer()
    async def on_mount(self):
        self.theme='textual-dark'
        self.screen_stack[0].query_one(DataTable).focus()
        await self.load_catalog()
        if self.poll:
            self.run_worker(self.poll_snapshot(),group='telemetry')
            self.set_interval(2.5,self.schedule_poll)
    def status(self, text): self.screen_stack[0].query_one('#status',Static).update(text)
    async def load_catalog(self):
        def load():
            items=self.manager.catalog(); cache={}
            for model in items:
                try: cache[model['id']]=metadata.refresh(self.manager,model)
                except Exception as exc:
                    cache[model['id']]={'local':{},'remote_error':str(exc)}
            return items,cache,views.benchmarks(self.manager)
        self.items,self.cache,self.reports=await asyncio.to_thread(load)
        self.rebuild_rows()
    def schedule_poll(self):
        if not self.polling: self.run_worker(self.poll_snapshot(),group='telemetry')
    async def poll_snapshot(self):
        if self.polling: return
        self.polling=True
        try:
            self.live=await asyncio.to_thread(views.snapshot,self.manager,self.live.get('gpu'))
            c=self.live['container']; state=c.get('State',{})
            model=next((m for m in self.items if m['id']==self.live['model']),{})
            self.screen_stack[0].query_one('#top',Static).update(self.TITLE + ' · ' + self.live['backend'])
            g=self.live['gpu']; f=views.display
            gib=lambda x:f(x/1024**3) if x is not None else '—'
            temp=lambda x:f(x/1000) if x is not None else '—'
            mem=self.live['memory']; total=mem.get('MemTotal'); free=mem.get('MemAvailable')
            self.screen_stack[0].query_one('#telemetry',Static).update(f"Intel B60 • GPU {f(g['activity'])}% • VRAM {gib(g.get('used'))}/{gib(g.get('total'))} GiB • свободно {gib(g['total']-g['used']) if g.get('total') and g.get('used') is not None else '—'} GiB\nGPU {temp(g.get('pkg'))}°C • VRAM {temp(g.get('vram'))}°C • {f(g.get('power'))} W • Fan {f(g.get('fan'))} RPM • RAM {gib(total-free) if total and free is not None else '—'}/{gib(total)} GiB\nCPU load {f(self.live['load'][0])} • диск {gib(self.live['disk_free'])} GiB")
            self.rebuild_rows()
            if isinstance(self.screen,GPUMonitor): self.screen.refresh_readings()
        except Exception as exc: self.status('Телеметрия: '+str(exc))
        finally: self.polling=False
    def selected(self):
        table=self.screen_stack[0].query_one(DataTable)
        if not table.row_count: return None
        return self.filtered_rows[table.cursor_row] if table.cursor_row<len(self.filtered_rows) else None
    def rebuild_rows(self):
        self.rows=[views.row_data(self.manager,m,self.cache.get(m['id'],{}),self.live,self.reports) for m in self.items]
        self.render_table()
    def on_resize(self):
        if self.is_mounted and self.screen_stack[0].query('#catalog'): self.call_after_refresh(self.render_table)
    def render_table(self):
        table=self.screen_stack[0].query_one(DataTable)
        old=self.selected() if hasattr(self,'filtered_rows') else None
        wide=self.size.width>=140
        self.screen_stack[0].query_one('#detail-scroll').display=wide
        width=int(self.size.width*.62) if wide else self.size.width
        # Reserve scrollbar and cell padding; never grow beyond the viewport.
        budget=max(8,width-3)
        columns=[('name','Модель',max(4,min(28,budget-28))),('quantization','Quant',14),('status','Статус',8)]
        if budget<38: columns=[('name','Модель',max(4,budget-18)),('status','Статус',8)]
        optional=[('quantizer','GGUF автор',13),('type','Тип',5),('size','GB',6),('parameters','Парам.',7),('max_context','Max ctx',8),('tested','Test ctx',8),('generation','Gen/s',6),('id','ID',20),('active_parameters','Active',7),('prompt','PP/s',7)]
        for column in optional:
            if sum(c[2]+2 for c in columns)+column[2]+2<=budget: columns.append(column)
        self.filtered_rows=views.ordered(self.rows,self.screen_stack[0].query_one('#search',Input).value,self.mode,self.sort)
        self.filtered_rows.sort(key=lambda row: row['status']!='ACTIVE')
        values=[]
        for r in self.filtered_rows:
            cells=[]
            for key,_,limit in columns:
                value=r.get(key)
                if key=='name' and r['status']=='ACTIVE': value='▶ '+str(value)
                if key=='status': value={'ACTIVE':'РАБОТАЕТ','LOCAL':'На диске','REMOTE':'Не скач.'}.get(value,value)
                if key=='size' and value is not None: value=value/1e9
                if key in ('parameters','active_parameters') and value is not None: value=f'{value/1e9:.1f}B'
                value=views.display(value)
                cells.append(value if len(value)<=limit else value[:max(0,limit-1)]+'…')
            values.append(cells)
        signature=(columns,values,[r['id'] for r in self.filtered_rows])
        if signature!=self.table_signature:
            table.clear(columns=True)
            for key,label,width in columns: table.add_column(label,key=key,width=width)
            for r,cells in zip(self.filtered_rows,values): table.add_row(*(Text(v,style='bold #c4ffd1 on #174526' if r['status']=='ACTIVE' else '') for v in cells),key=r['id'])
            if old:
                index=next((i for i,r in enumerate(self.filtered_rows) if r['id']==old['id']),0); table.move_cursor(row=index)
            self.table_signature=signature
        self.update_details()
    def update_details(self):
        row=self.selected()
        if row:
            model=next(m for m in self.items if m['id']==row['id'])
            self.screen_stack[0].query_one('#details',Static).update(views.details(model,self.cache[row['id']],row))
        else: self.screen_stack[0].query_one('#details',Static).update('Нет моделей по этому фильтру')
    def on_data_table_row_highlighted(self): self.update_details()
    def on_data_table_row_selected(self): self.action_model()
    def on_input_changed(self,event):
        if event.input.id=='search': self.render_table()
    def on_input_submitted(self,event):
        if event.input.id=='search': self.action_focus_table()
    def action_focus_table(self): self.screen_stack[0].query_one(DataTable).focus()
    def action_search(self): self.screen_stack[0].query_one('#search',Input).focus()
    def action_safe_quit(self):
        if self.busy: self.notify('Дождитесь завершения операции',severity='warning')
        else: self.exit()
    def action_filter(self):
        self.mode={'ALL':'LOCAL','LOCAL':'ACTIVE','ACTIVE':'REMOTE','REMOTE':'ALL'}[self.mode]
        self.status('Фильтр: '+self.mode); self.render_table()
    def action_sort(self):
        options=['family','name','quantizer','size','generation','prompt','max_context']
        self.sort=options[(options.index(self.sort)+1)%len(options)]
        self.status('Группировка/сортировка: '+self.sort); self.render_table()
    def action_info(self):
        row=self.selected()
        if row:
            model=next(m for m in self.items if m['id']==row['id'])
            self.push_screen(Document('MODEL // DETAILS',views.details(model,self.cache[row['id']],row)))
    def action_gpu(self): self.push_screen(GPUMonitor())
    def action_refresh(self): self.run_worker(self.load_catalog(),group='catalog',exclusive=True); self.schedule_poll()
    def start_operation(self, args):
        if self.busy:
            self.notify('Операция уже выполняется')
            return
        self.run_worker(self.execute(args), group='operation')

    def confirm_command(self, title, args):
        self.push_screen(Actions(title, [('accept','Продолжить')]),
                         lambda answer: self.start_operation(args) if answer == 'accept' else None)

    async def execute(self, args):
        if self.busy:
            return
        self.busy = True
        titles = {'start':'Запуск модели', 'benchmark':'Тест скорости', 'engine':'Движок и обновления',
                  'stop':'Остановка', 'restart':'Перезапуск модели', 'name':'Имя модели', 'logs':'Журнал'}
        title = titles.get(args[0], args[0])
        progress = Operation(title, cancellable=args[0]=='start')
        lines = []
        layers = {}
        self.status(title)
        await self.push_screen(progress)
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, '-u', '-m', 'arclab', *args,
                env={**os.environ, 'ARCLAB_PROGRESS':'1'},
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            progress.process = proc
            async for raw in proc.stdout:
                line = raw.decode(errors='replace').rstrip()
                if line.startswith('ARCLAB_PROGRESS '):
                    event = json.loads(line.removeprefix('ARCLAB_PROGRESS '))
                    progress.update_stage(**event)
                elif line:
                    lines.append(line)
                    if args[0]=='engine' and args[1] in ('update','vulkan') and ': ' in line:
                        layer, state = line.split(': ', 1)
                        if len(layer) == 12 and all(char in '0123456789abcdef' for char in layer):
                            layers[layer] = state
                            done = sum(value in ('Pull complete','Already exists') for value in layers.values())
                            progress.update_stage(f'Скачиваю образ · слои {done}/{len(layers)}',done,len(layers))
            code = await proc.wait()
            progress.dismiss()
            result = lines[-400:]
            if code:
                result.insert(0, 'Последний этап · '+progress.label)
            self.push_screen(Document(title + (' · Готово' if code == 0 else ' · Ошибка'), '\n'.join(result)))
            self.status('Готово' if code == 0 else 'Операция завершилась ошибкой')
            await self.load_catalog()
        except Exception as exc:
            if self.screen is progress:
                progress.dismiss()
            self.status(str(exc))
        finally:
            self.busy = False

    def action_download(self):
        row = self.selected()
        if row:
            self.run_worker(self.download(self.manager.entry(row['id'])), group='download')

    async def download(self, model):
        try:
            if await asyncio.to_thread(self.manager.local, model):
                self.notify('Модель уже скачана')
                return
            await asyncio.to_thread(self.manager.download, model, background=True, announce=False)
            self.push_screen(DownloadProgress(self.manager, model))
            self.schedule_poll()
        except Exception as exc:
            self.notify(str(exc), severity='error')

    def action_stop(self):
        self.confirm_command('Остановить модель? Текущие запросы будут прерваны.', ['stop'])

    def action_logs(self): self.start_operation(['logs'])

    def action_engine(self):
        actions = [('status','Установленные версии'), ('check','Проверить обновления'),
                   ('update','Скачать и выбрать стабильный Intel SYCL'), ('vulkan','Скачать Vulkan той же версии'), ('rollback','Выбрать предыдущий образ')]
        self.push_screen(Actions('Движок и обновления', actions),
                         lambda action: self.start_operation(['engine',action]) if action else None)

    def action_model(self):
        row = self.selected()
        if not row:
            return
        model = self.manager.entry(row['id'])
        mid = model['id']
        choices = [('start','Запустить'), ('settings','Запустить с настройками'),
                   ('download','Скачать / прогресс'), ('pause','Пауза загрузки'),
                   ('name','Имя в клиентах'), ('info','Карточка модели')]
        if self.live.get('model') == mid and self.live.get('container', {}).get('State', {}).get('Running'):
            choices.insert(2, ('restart','Перезапустить активную модель'))

        def chosen(action):
            if action == 'start':
                self.run_worker(self.request_launch(mid, []), group='launch')
            elif action == 'settings':
                self.choose_backend(model)
            elif action == 'restart':
                self.run_worker(self.request_restart(), group='launch')
            elif action == 'download':
                self.run_worker(self.download(model), group='download')
            elif action == 'pause':
                self.start_operation(['pause',mid])
            elif action == 'name':
                self.push_screen(Question('Имя в клиентах', self.manager.display_name(model)),
                                 lambda value: self.start_operation(['name',mid,'--display-name='+value]) if value is not None else None)
            elif action == 'info':
                self.action_info()

        self.push_screen(Actions(self.manager.display_name(model), choices), chosen)

    def choose_backend(self, model):
        saved, _, _ = self.manager.model_profile(model)
        reason = BACKENDS['tensorfold'].incompatibility(model, self.manager.local(model))
        details = 'Выбери движок инференса.'
        if reason:
            details += '\nTensorFold: '+reason
        else:
            details += '\nTensorFold экспериментальный. Только текст, один запрос и одна B60.'
        options = [(key, backend.name + (' · сохранён' if key==saved else ''))
                   for key,backend in BACKENDS.items()]
        def chosen(backend):
            if backend == 'tensorfold' and reason:
                self.notify(reason, severity='warning')
            elif backend:
                self.choose_launch_profile(model, backend)
        self.push_screen(Actions(details, options), chosen)

    def choose_launch_profile(self, model, backend='llama'):
        _, default_ctx, cache = self.manager.model_profile(model, backend)
        runtime = BACKENDS[backend]
        profiles = [
            (4096, 'Короткие вопросы'),
            (8192, 'Обычный чат'),
            (16384, 'Длинный чат и код'),
            (32768, 'Большой текст'),
        ]
        if default_ctx == 65536 or backend == 'tensorfold':
            profiles.append((65536, 'Длинные документы'))
        if model['id'] != 'qwen3-8b-q4':
            profiles.append((131072, 'Очень длинные документы'))
        max_k = runtime.max_context // 1024 if backend == 'tensorfold' else (40 if model['id'] == 'qwen3-8b-q4' else 128)
        labels = []
        for ctx, purpose in profiles:
            if ctx > max_k * 1024:
                continue
            marker = ' · по умолчанию' if ctx == default_ctx else ''
            if default_ctx == 4096 and ctx != default_ctx:
                marker = ' · ещё не проверено'
            labels.append((f'ctx-{ctx}', f'{purpose} · {ctx//1024}K{marker}'))

        labels.append(('custom', 'Свой вариант…'))

        def configure_cache(ctx):
            args = ['--context', str(ctx), '--backend', backend]
            if not runtime.supports_cache:
                def confirm(answer):
                    if answer == 'accept':
                        self.run_worker(self.request_launch(model['id'], args), group='launch')
                self.push_screen(Actions(
                    f'{runtime.name} · контекст {ctx//1024}K · B60 · порт 18081',
                    [('accept','Запустить модель')],
                ), confirm)
                return
            def launch(chosen_cache):
                if chosen_cache is not None:
                    self.run_worker(
                        self.request_launch(model['id'], [*args,'--cache',chosen_cache]),
                        group='launch',
                    )
            self.push_screen(LaunchSettings(self.manager.display_name(model), ctx, cache), launch)

        def custom(value):
            if value is None:
                return
            try:
                size_k = int(value)
            except ValueError:
                size_k = 0
            if not 4 <= size_k <= max_k:
                self.notify(f'Введите целое число от 4 до {max_k}. Например, 16.', severity='error')
                show_custom(value)
                return
            configure_cache(size_k * 1024)

        def show_custom(value):
            self.push_screen(Question(
                f'Свой контекст, от 4K до {max_k}K. Например, 16 означает 16K.\n'
                'Больший контекст требует больше видеопамяти.',
                value,
                hint='Размер в K',
            ), custom)

        def chosen(action):
            if action == 'custom':
                show_custom(str(default_ctx // 1024))
            elif action is not None:
                configure_cache(int(action.removeprefix('ctx-')))

        self.push_screen(Actions(
            'Сколько текста модель сможет держать в памяти за раз?\n'
            'Больше контекст — больше места для истории, кода и ответа, но выше расход памяти видеокарты.\n'
            + ('После выбора контекста можно настроить кэш и запустить модель.'
             if runtime.supports_cache else 'TensorFold использует встроенный кэш.'),
            labels,
        ), chosen)

    async def request_restart(self):
        requests = await asyncio.to_thread(self.manager.busy_requests)
        if requests is None or requests:
            self.confirm_command('Перезапуск может прервать активный запрос.', ['restart','--allow-busy'])
            return
        self.start_operation(['restart'])

    async def request_launch(self, mid, args):
        args = ['start', mid, *args]
        requests = await asyncio.to_thread(self.manager.busy_requests)
        if requests is None or requests:
            details = 'Есть активные запросы или их состояние неизвестно.'
            self.confirm_command(details+' Переключение может прервать работу.', [*args,'--allow-busy'])
            return
        self.start_operation(args)

    def action_benchmarks(self):
        lines=['Результаты показаны отдельно: разные параметры запуска не объединяются.']
        for report in self.reports:
            lines.append(f"{report.get('display_name') or report.get('model')} | {report.get('created')} | ctx={report.get('capacity')} | {'PASS' if report.get('complete') else 'INCOMPLETE'}")
            lines.append('Prompt tokens    Generation tok/s    Prompt tok/s')
            for row in report.get('summary',[]):
                lines.append(f"{row['prompt_tokens']:<16} {row['median_generation_tps']:<19.2f} {row['median_prompt_tps']:.2f}")
            lines.append('Условия: '+views.display(report.get('environment')))
            lines.append('Файл: '+report['path'])
            if report.get('error'): lines.append('Ошибка: '+report['error'])
        def chosen(value):
            if value=='1': self.push_screen(Document('BENCHMARK // HISTORY & COMPARISON','\n\n'.join(lines)))
            elif value=='2': self.start_operation(['benchmark'])
        self.push_screen(Actions('Тесты скорости', [('history','История и сравнение'),('run','Запустить тест')]), lambda action: chosen({'history':'1','run':'2'}.get(action)))
    def action_metadata(self):
        row=self.selected()
        if not row: return
        mid=row['id']
        def chosen(value):
            if value in ('1','2'): self.run_worker(self.refresh_metadata(mid if value=='1' else None),group='metadata')
        self.push_screen(Question('Обновить GGUF + Hugging Face: 1 выбранная модель • 2 весь каталог'),chosen)
    async def refresh_metadata(self,mid):
        if self.meta_busy: return
        self.meta_busy=True
        try:
            for model in self.items:
                if mid and model['id']!=mid: continue
                self.status('Метаданные: '+model['id'])
                self.cache[model['id']]=await asyncio.to_thread(metadata.refresh,self.manager,model,True,True)
            self.rebuild_rows(); self.status('Метаданные обновлены; ошибки сети видны в карточках')
        except Exception as exc: self.status('Метаданные: '+str(exc))
        finally: self.meta_busy=False
    def action_add(self):
        self.push_screen(Question('Hugging Face: owner/repo, URL или hf://'),lambda value:self.run_worker(self.fetch_files(value),group='hf') if value else None)
    async def fetch_files(self,source):
        from arclab.hf_catalog import parse_source,fetch,supported_file
        try:
            repo,revision,filename=parse_source(source); self.status('Получаю список Hugging Face…')
            info=await asyncio.to_thread(fetch,repo,revision)
            files=[f for f in info.get('siblings',[]) if supported_file(f['rfilename']) and (not filename or f['rfilename']==filename)]
            if not files: raise ValueError('Нет поддерживаемых одиночных GGUF')
            self.push_screen(ChooseFiles(repo,files),lambda selected:self.run_worker(self.register_files(repo,info,[files[i] for i in selected]),group='hf-register') if selected else None)
        except Exception as exc: self.status('Hugging Face: '+str(exc))
    async def register_files(self,repo,info,files):
        from arclab.hf_catalog import register
        try:
            for file in files: await asyncio.to_thread(register,self.manager,repo,info,file)
            await self.load_catalog(); self.status('Добавлено файлов: '+str(len(files)))
        except Exception as exc: self.status(str(exc))


def run(manager): ModelTerminal(manager).run()
