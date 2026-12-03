"""Install and select one official Intel SYCL image for all models."""
import json
import re
import subprocess
import urllib.request

from arclab.terminal_ui import report_progress

REPOSITORY = 'ghcr.io/ggml-org/llama.cpp'
SYCL_IMAGE = REPOSITORY + '@sha256:c752f6e8d5301a3181f71b3d04e7abd7e6ef177b6936fc7b841967d03107074b'
VULKAN_IMAGE = REPOSITORY + '@sha256:3d21475ecd4383a9649ea21737d07044399d0995490b5ce5c6d89326dc7c7771'
RELEASES = 'https://api.github.com/repos/ggml-org/llama.cpp/releases/latest'


def latest_release():
    request = urllib.request.Request(RELEASES, headers={'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(request, timeout=15) as response:
        tag = json.load(response)['tag_name']
    if not re.fullmatch(r'(?:v\d+\.\d+\.\d+(?:\.\d+)?|b\d+)', tag):
        raise RuntimeError(f'Неожиданный тег стабильного релиза: {tag}')
    return tag


def selected_image(manager, fallback):
    return manager.read(manager.DATA / 'engine.json').get('current', {}).get('image', fallback)


def engine_action(manager, action):
    path = manager.DATA / 'engine.json'
    if action in ('status', 'check'):
        service = manager.read(manager.COMPOSE).get('services', {}).get('arclab-server', {})
        state = manager.read(path)
        running = manager.inspect()
        image = selected_image(manager, SYCL_IMAGE)
        print(f'Образ для следующего запуска: {image}')
        print(f'Версия: {state.get("current", {}).get("version", "см. образ")}')
        print(f'Level Zero в выбранном образе: {state.get("current", {}).get("level_zero", "ещё не проверен")}')
        print(f'Загруженная модель: {running.get("Config", {}).get("Image", "—")}')
        print(f'Ядро: {subprocess.check_output(["uname", "-r"], text=True).strip()}')
        from arclab.gpu_monitor import b60_device
        try:
            gpu = b60_device()
            print(f'Драйвер B60: {(gpu / "driver").resolve().name}')
            journal = subprocess.run(['journalctl','-k','-b','--no-pager','-g','(Using GuC firmware|Using HuC firmware|Finished loading DMC firmware)'],
                                     capture_output=True, text=True, timeout=5)
            firmware = {line.split('[drm] ',1)[-1] for line in journal.stdout.splitlines()
                        if f'xe {gpu.name}:' in line and '[drm] ' in line}
            for line in sorted(firmware):
                print(line)
        except (OSError, subprocess.SubprocessError):
            pass
        print('Предыдущий образ: ' + state.get('previous', {}).get('image', '—'))
        if action == 'check':
            report_progress('Получаю последний стабильный релиз')
            print('Последний стабильный релиз: ' + latest_release())
        return

    with manager.locked('service'):
        state = manager.read(path)
        if action == 'vulkan':
            tag = state.get('current', {}).get('tag') or latest_release()
            ref = f'{REPOSITORY}:server-vulkan-{tag}'
            report_progress(f'Скачиваю Vulkan {tag}')
            subprocess.run(['docker', 'pull', ref], check=True, timeout=1200)
            from arclab.backends import installed_image
            state['vulkan'] = installed_image(manager, ref)
            manager.save(path, state)
            print('Образ доступен в меню запуска модели.')
            return
        if action == 'rollback':
            if not state.get('previous'):
                raise RuntimeError('Предыдущий образ ещё не сохранён')
            state['current'], state['previous'] = state['previous'], state['current']
            manager.save(path, state)
            print('Следующий запуск использует ' + state['current']['image'])
            return
        report_progress('Проверяю стабильный релиз')
        tag = latest_release()
        ref = f'{REPOSITORY}:server-intel-{tag}'
        report_progress(f'Скачиваю Intel SYCL {tag}')
        subprocess.run(['docker', 'pull', ref], check=True, timeout=1200)
        digest = manager.output(['docker', 'image', 'inspect', ref, '--format', '{{index .RepoDigests 0}}'])
        if not digest.startswith(REPOSITORY + '@sha256:'):
            raise RuntimeError('Docker не вернул digest образа')
        report_progress('Проверяю версию и библиотеки Intel внутри образа')
        version = subprocess.check_output(['docker','run','--rm','--network','none','--pull','never',digest,'--version'],
                                          text=True, stderr=subprocess.STDOUT, timeout=30).strip()
        packages = subprocess.check_output(['docker','run','--rm','--network','none','--pull','never','--entrypoint','/bin/sh',
                                             digest,'-c','dpkg-query -W libze-intel-gpu1 libze1 2>/dev/null || true'],
                                            text=True, timeout=30).strip()
        previous = state.get('current') or {'image': SYCL_IMAGE}
        if previous['image'] != digest:
            manager.backup(path)
            state.update({'current': {'image': digest, 'tag': tag, 'version': version.splitlines()[0], 'level_zero': packages},
                     'previous': previous})
            manager.save(path, state)
        print(version)
        print(packages)
        print('Образ выбран для следующих запусков всех моделей.')
