# ArcHomeLab

**Your hardware. Your models. Your AI.**

ArcHomeLab — open-source менеджер локальных языковых моделей для домашних Linux-серверов с Intel Arc Pro B60. Команда `arclab` открывает каталог GGUF, запускает локальный API и показывает телеметрию GPU.

[English documentation](README.md) · [Бенчмарки](docs/BENCHMARKS.ru.md) · [Планы](ROADMAP.md) · [Лицензии сторонних компонентов](THIRD_PARTY_NOTICES.md)

![Каталог ArcHomeLab в терминале](docs/screenshots/catalog.svg)

[Карточка модели](docs/screenshots/model-details.svg). Скриншоты сняты с работающего TUI на пустом хранилище, без подключения к движку GPU.

## Движки и контекст

| Движок | Параметр CLI | Назначение |
| --- | --- | --- |
| llama.cpp Intel SYCL | `llama` | Основной движок для совместимых текстовых GGUF. |
| llama.cpp Vulkan | `vulkan` | Тот же каталог и API llama.cpp с отдельным официальным образом. |
| TensorFold Intel Level Zero | `tensorfold` | Экспериментальный запуск Inkling 2 Mini на B60 с конкретной раскладкой GGUF. |

Менеджер принимает окно от 4 096 до 131 072 токенов. В окно входят шаблон, входной текст и ответ. Доступный размер зависит от самой модели, формата KV-кэша и свободной VRAM. Начинайте с 4K или 8K. См. [адаптацию TensorFold](docs/TENSORFOLD.ru.md) и [эксперимент на 128K](docs/BENCHMARKS.ru.md).

## Установка на чистый Linux

Целевая система — Ubuntu 26.04 x86-64, Python 3.12+, драйвер Intel `xe` с актуальными прошивками, Docker Engine 28+ с плагином Compose v2, Git и curl. Инструкция рассчитана на одну B60 и локальный Docker. TUI работает через интерактивный SSH-терминал.

1. Установите системные утилиты и прошивки. Для B60 в выводе `lspci` ожидается строка `Kernel driver in use: xe`. После обновления ядра или прошивки перезагрузите систему.

   ```sh
   sudo apt update
   sudo apt install -y git curl python3 python3-venv pciutils linux-firmware
   lspci -nnk -d 8086:e211
   ls -l /dev/dri/by-path/*-render
   ```

2. Установите [Docker Engine и Compose v2 для Ubuntu](https://docs.docker.com/engine/install/ubuntu/). Настройте доступ пользователя к локальному Docker [по инструкции Docker](https://docs.docker.com/engine/install/linux-postinstall/) и войдите в систему заново. Группа Docker даёт права, эквивалентные root.

   ```sh
   docker version
   docker compose version
   docker info --format '{{.OSType}}/{{.Architecture}}'
   ```

3. Установите ArcHomeLab в отдельное виртуальное окружение. Python-зависимости зафиксированы с хешами, сборщик пакета закреплён в `pyproject.toml`.

   ```sh
   git clone https://github.com/SergeyDevWeb/ArcHomeLab.git
   cd ArcHomeLab
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install --require-hashes -r requirements.lock
   python -m pip install --no-deps .
   arclab --help
   ```

   В новом терминале снова активируйте окружение перед запуском `arclab`.

4. Загрузите официальный образ нужного движка по digest.

   ```sh
   # llama.cpp SYCL
   docker pull ghcr.io/ggml-org/llama.cpp@sha256:c752f6e8d5301a3181f71b3d04e7abd7e6ef177b6936fc7b841967d03107074b
   # llama.cpp Vulkan
   docker pull ghcr.io/ggml-org/llama.cpp@sha256:3d21475ecd4383a9649ea21737d07044399d0995490b5ce5c6d89326dc7c7771
   ```

   Эти digest соответствуют тегам `server-intel-v1.1.0` и `server-vulkan-v1.1.0`. Для установки более свежих образов есть `arclab engine update` и `arclab engine vulkan`. ArcHomeLab сохранит digest выбранного образа.

5. Скачайте небольшую модель и проверьте API. Для запуска через Vulkan после загрузки образа укажите `--backend vulkan`.

   ```sh
   arclab download qwen3-8b-q4
   arclab start qwen3-8b-q4 --backend llama --context 8192 --cache q8_0
   curl -fsS http://127.0.0.1:18081/health
   curl -fsS http://127.0.0.1:18081/v1/models
   arclab
   ```

   TensorFold собирается по [отдельной инструкции](docs/TENSORFOLD.ru.md).

## Работа с моделями

- **A** добавляет модель по ссылке на общедоступный репозиторий или файл Hugging Face. Для загрузки фиксируются ревизия, размер и SHA-256. В альфе поддерживаются одиночные текстовые GGUF из публичного каталога. Закрытые репозитории, gated-модели, разбитые файлы и проекторы изображений находятся вне этой поддержки.
- **Enter** открывает действия модели, **I** — карточку, **G** — телеметрию, **B** — замеры, **Q** закрывает TUI. Запущенная модель продолжает работу.
- `arclab logs` показывает журнал, `arclab stop` выгружает модель, `arclab engine status` показывает выбранный образ SYCL. Смена модели может прервать запрос. Если TUI обнаруживает активный запрос или не может проверить его статус, он запрашивает подтверждение.
- API без аутентификации доступен на `127.0.0.1:18081`. Для удалённого клиента используйте SSH-туннель. Контейнер получает выбранную папку модели только для чтения. Данные и веса хранятся в `${XDG_DATA_HOME:-$HOME/.local/share}/arclab`. Путь можно настроить через `ARCLAB_DATA_DIR` перед началом работы. Альфа использует одно имя контейнера и один порт.
- Запускайте `arclab benchmark --contexts 1024,4096 --repeats 3 --tokens 128` на свободном сервере llama.cpp. Отчёты, в том числе незавершённые, сохраняются в подкаталоге `benchmarks`.

Если модель не запускается, проверьте `arclab logs`, наличие образа в текущем Docker-контексте и свободную память на B60. При ошибке SHA-256 повторите скачивание. Повреждённые данные сохраняются с суффиксом `.bad-…`.

Тесты запускаются командой `python -m unittest discover -s tests -v` из того же виртуального окружения. Тест загрузчика открывает временный HTTP-порт на localhost. Для проверки реального инференса нужна B60.

См. [лицензию проекта](LICENSE) и [уведомления об авторстве](THIRD_PARTY_NOTICES.md). Для весов действуют условия из карточек моделей.
