"""Backend-specific launch configuration over the existing shared Compose service."""
import time

from arclab.engine import selected_image
from arclab.terminal_ui import report_progress


def installed_image(manager, ref):
    digest = manager.output(['docker', 'image', 'inspect', ref, '--format',
                             '{{index .RepoDigests 0}}'])
    if '@sha256:' not in digest:
        raise RuntimeError(f'No repository digest for {ref}. Pull the official image first.')
    return digest


class DockerBackend:
    service = 'arclab-server'

    def up(self, manager):
        manager.run(['docker', 'compose', '-f', str(manager.COMPOSE), 'up', '-d', '--no-deps', self.service],
                    timeout=45)

    def create(self, manager):
        manager.run(['docker', 'compose', '-f', str(manager.COMPOSE), 'create', '--no-deps', self.service],
                    timeout=45)

    def stop(self, manager):
        manager.run(['docker', 'stop', '-t', '12', manager.CONTAINER], timeout=30)

    def restart(self, manager):
        manager.run(['docker', 'restart', '-t', '12', manager.CONTAINER], timeout=35)

    def ready(self, manager):
        return manager.api('/health', timeout=3).get('status') == 'ok'

    def status(self, manager):
        return manager.inspect()

    def logs(self, manager, lines=60):
        return ['docker', 'logs', '--tail', str(lines), manager.CONTAINER]


class LlamaCppSyclBackend(DockerBackend):
    id = 'llama'
    name = 'llama.cpp · Intel SYCL'
    supports_cache = True

    def incompatibility(self, model, path):
        return None

    def configure(self, manager, service, model, path, ctx, cache):
        labels = service.setdefault('labels', {})
        fallback = labels.pop('arclab.llama-image', service['image'])
        service['image'] = selected_image(manager, fallback)
        if self.id == 'llama':
            service['image'] = installed_image(manager, service['image'])
        env = service.setdefault('environment', {})
        env.pop('ZE_AFFINITY_MASK', None)
        env['GGML_SYCL_BMG_VRAM_CHECK'] = '1'
        service['command'] = [
            '-m', '/models/'+path.name, '--host', '0.0.0.0', '--port', '8080',
            '-ngl', '99', '-c', str(ctx), '-np', '1', '-fa', 'on', '-ctk', cache, '-ctv', cache,
            '--alias', manager.api_model_name(model)+','+model['id'], '--metrics', '--slots', '-lv', '4',
        ]
        if 'inkling-2-mini' in model['file'].lower():
            service['command'] += ['-b', '128', '-ub', '32', '--fit', 'off', '--cache-ram', '0', '--jinja']
        if labels.get('arclab.backend') == 'tensorfold':
            previous_limit = labels.pop('arclab.llama-mem-limit', '')
            if previous_limit:
                service['mem_limit'] = previous_limit
            else:
                service.pop('mem_limit', None)
            service['restart'] = labels.pop('arclab.llama-restart', 'unless-stopped')


class LlamaCppVulkanBackend(LlamaCppSyclBackend):
    id = 'vulkan'
    name = 'llama.cpp · Vulkan'

    def configure(self, manager, service, model, path, ctx, cache):
        super().configure(manager, service, model, path, ctx, cache)
        from arclab.engine import VULKAN_IMAGE
        ref = manager.read(manager.DATA / 'engine.json').get('vulkan', VULKAN_IMAGE)
        service['labels']['arclab.llama-image'] = service['image']
        service['image'] = installed_image(manager, ref)
        service['environment'].pop('GGML_SYCL_BMG_VRAM_CHECK', None)


class TensorFoldBackend(DockerBackend):
    id = 'tensorfold'
    name = 'TensorFold · Intel Level Zero (экспериментальный)'
    supports_cache = False
    image = 'arclab-tensorfold:inkling-xe2-b60-7bc6191-r1'
    # This is the exact mainline Q4_K_XL file validated for this runner.
    checkpoint_size = 17629760736
    max_context = 131072

    def check_context_budget(self, ctx):
        # Driver measurement at 16K includes the fixed prefix checkpoints and runtime overhead.
        from arclab.gpu_monitor import memory
        baseline = 19_209_875_456
        # Eight full-attention visits plus the runner's attention scratch and partial sums.
        bytes_per_token = 33_059
        reserve = 2 * 1024**3
        estimated = baseline + (ctx - 16384) * bytes_per_token
        total, used = memory()
        free = total - used
        if free < estimated + reserve:
            raise RuntimeError(
                f'TensorFold {ctx//1024}K: доступно {free/1024**3:.2f} ГиБ VRAM, '
                f'нужно около {estimated/1024**3:.2f} ГиБ плюс 2 ГиБ запаса'
            )

    def incompatibility(self, model, path):
        if not path:
            return 'Сначала скачайте модель'
        if path.name != 'Inkling-2-Mini-UD-Q4_K_XL.gguf' or path.stat().st_size != self.checkpoint_size:
            return 'Эта сборка проверяется только с Inkling 2 Mini UD-Q4_K_XL в раскладке mainline'
        with path.open('rb') as gguf:
            if b'inkling2_loop' not in gguf.read(4096):
                return 'Файл не содержит ожидаемую раскладку inkling2_loop'
        return None

    def configure(self, manager, service, model, path, ctx, cache):
        if not 4096 <= ctx <= self.max_context:
            raise ValueError(f'TensorFold: диапазон на B60 от 4K до {self.max_context//1024}K')
        image = manager.output(['docker', 'image', 'inspect', self.image, '--format', '{{.Id}}'])
        if not image.startswith('sha256:'):
            raise RuntimeError('Сначала соберите образ TensorFold для B60')
        labels = service.setdefault('labels', {})
        labels.setdefault('arclab.llama-image', service['image'])
        labels.setdefault('arclab.llama-restart', service.get('restart', 'unless-stopped'))
        labels.setdefault('arclab.llama-mem-limit', str(service.get('mem_limit', '')))
        service['image'] = self.image
        service['restart'] = 'no'
        service['mem_limit'] = '9g'
        service.setdefault('environment', {})['ZE_AFFINITY_MASK'] = '0'
        service['command'] = [
            '--model', '/models/'+path.name, '--host', '0.0.0.0', '--port', '8080',
            '--ctx', str(ctx), '--name', manager.api_model_name(model),
        ]


BACKENDS = {backend.id: backend for backend in (LlamaCppSyclBackend(), TensorFoldBackend(), LlamaCppVulkanBackend())}


def active_backend(container):
    labels = container.get('Config', {}).get('Labels') or {}
    return BACKENDS.get(labels.get('arclab.backend'), BACKENDS['llama'])


def wait_for_gpu():
    """Run only across a backend boundary, after Docker has stopped the process."""
    from arclab.gpu_monitor import memory
    deadline = time.monotonic() + 20
    report_progress('Жду освобождения видеопамяти')
    while time.monotonic() < deadline:
        total, used = memory()
        if total and used < 2 * 1024**3:
            return
        time.sleep(1)
    raise RuntimeError('B60 ещё занята после остановки предыдущего движка')
