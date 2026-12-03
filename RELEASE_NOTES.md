# v0.1.0-alpha

**Your hardware. Your models. Your AI.**

The first ArcHomeLab alpha brings GGUF model downloads, GPU telemetry and local model serving into one terminal interface for Intel Arc Pro B60 home servers.

- `arclab` launches a Textual interface and provides direct commands for downloads, serving, logs and benchmark runs.
- llama.cpp backends support Intel SYCL and Vulkan. Experimental TensorFold support serves the compatible Inkling 2 Mini UD-Q4_K_XL GGUF through Intel Level Zero.
- The manager supports configured context windows up to 128K, subject to model limits and available VRAM. A historical 128K TensorFold test processed 124,491 input tokens at about 21.43 GiB observed VRAM.
- English and Russian Linux installation guides, terminal screenshots and archived B60 measurements are included.

The alpha targets one B60 on an x86-64 Linux host. The inference API listens on loopback. Refer to the documented model and backend restrictions before switching runtimes.

Первая альфа ArcHomeLab — терминальный менеджер GGUF для одной Intel Arc Pro B60. В репозитории есть инструкция на русском, описание адаптации TensorFold, замеры и скриншоты.
