# TensorFold на Intel Arc Pro B60

[English version](TENSORFOLD.md) · [Замеры контекста](BENCHMARKS.ru.md)

Экспериментальный движок запускает Inkling 2 Mini через XPU-исполнитель Intel Level Zero. Альфа принимает `Inkling-2-Mini-UD-Q4_K_XL.gguf` из [репозитория Unsloth](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF) с обновлённой раскладкой mainline. Размер проверенного артефакта — 17 629 760 736 байт. Локальный API поддерживает текстовый чат и список моделей.

## Что изменено для B60

- Исполнитель использует PCI ID `8086:e211`. ArcHomeLab обнаруживает render-устройство через Linux sysfs и передаёт его в контейнер.
- Загрузчик распознаёт метаданные `inkling2_loop` и новые имена тензоров. Он проверяет схему циклов и собирает буферы residual query из соответствующих столбцов FP32. Веса остаются в исходном GGUF.
- HTTP-сервер сообщает об остановке исполнителя, показывает занятость единственного слота и ограничивает генерацию оставшимся местом в контексте.
- При запуске выше 16K применяется замер расхода VRAM на 16K, оценка 33 059 байт на дополнительный токен и запас 2 ГиБ. При достаточном объёме свободной VRAM можно задать окно 128K.

Адаптация находится в [adapt.py](../tensorfold/adapt.py). Основа — [форк TensorFold от SergiioB](https://github.com/SergiioB/TensorFold/tree/e47dc7ae8e06c9cdefb846e01cf4671bad6cb3db) и [рецепт B70 от MarcAldrich](https://github.com/MarcAldrich/Inkling-2-Mini-Intel-Arc-Pro-B70/tree/7bc61914fc4038d9d0e42d20d3ecfe37af19c4c5). При сборке Git применяет патчи с сохранением авторства. Уведомления upstream включаются в образ. См. [сведения об авторстве](../THIRD_PARTY_NOTICES.md).

## Сборка и запуск

Подготовьте [Linux-хост](../README.ru.md#установка-на-чистый-linux) x86-64. Нужны Git, curl, Docker, Python 3, GNU coreutils, не менее 8 ГиБ для компиляции плюс запас для хоста и место для контейнерных слоёв и весов.

```sh
sh tensorfold/build.sh
arclab
```

В TUI нажмите **A**, вставьте [ссылку на закреплённый GGUF](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/blob/8078d149286eec7193795413b9e0643da6d11fa1/Inkling-2-Mini-UD-Q4_K_XL.gguf) и скачайте файл. Ожидаемый SHA-256 — `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`. Нажмите **Enter** на модели, выберите TensorFold и запустите на 4K. Для CLI используйте идентификатор `hf-…` из карточки.

```sh
arclab start <model-id> --backend tensorfold --context 4096
curl -fsS http://127.0.0.1:18081/health
curl -fsS http://127.0.0.1:18081/v1/models
```

В клиенте укажите идентификатор из `/v1/models`. Для запуска на 128K освободите B60 от других задач и передайте `--context 131072`. TensorFold сам настраивает KV-кэш. Для замеров TensorFold нужны его чат API и токенизатор. Команда `arclab benchmark` использует API llama.cpp.

Рецепт фиксирует ревизии исходников, digest образа Ubuntu, версии Python-зависимостей и контрольные суммы компилятора и файлов токенизатора. Системные пакеты устанавливаются из актуальных репозиториев Ubuntu, поэтому версии отдельных пакетов могут отличаться при повторной сборке. Веса скачиваются отдельно.
