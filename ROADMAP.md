# Roadmap / Планы

- **InferZero research** — establish compatibility with B60, compare prefill, decode and VRAM use on identical checkpoints, and evaluate integration cost. / Исследовать совместимость с B60, сравнить обработку входа, генерацию и расход VRAM на одинаковых моделях, оценить интеграцию.
- **Multiple Intel GPUs** — discover and select cards individually, then test workload placement, isolation and memory reporting. / Добавить обнаружение и выбор нескольких Intel GPU, проверить размещение моделей, изоляцию и учёт памяти.
- **Distributed Inkling inference** — evaluate splitting Inkling across GPUs and across hosts, including communication overhead, failure recovery and end-to-end throughput. / Исследовать распределение Inkling по GPU и узлам, измерить сетевые накладные расходы и пропускную способность, проверить восстановление после сбоев.
