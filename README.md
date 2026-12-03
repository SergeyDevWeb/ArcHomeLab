# ArcHomeLab

**Your hardware. Your models. Your AI.**

ArcHomeLab is an open-source local language model manager for Linux home servers with an Intel Arc Pro B60. Use `arclab` to browse and download GGUF models, launch a local inference API, and monitor the GPU in the terminal.

[Документация на русском](README.ru.md) · [Benchmarks](docs/BENCHMARKS.md) · [Roadmap](ROADMAP.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

![ArcHomeLab catalog in the terminal](docs/screenshots/catalog.svg)

[Model details screenshot](docs/screenshots/model-details.svg). Both screenshots show the running TUI with an empty local model store and no GPU runtime attached. The alpha interface is in Russian.

## Backends

| Backend | CLI value | Scope |
| --- | --- | --- |
| llama.cpp with Intel SYCL | `llama` | Default backend for compatible text GGUF models. |
| llama.cpp with Vulkan | `vulkan` | Uses the same catalog and llama.cpp API with a separate official image. |
| TensorFold with Intel Level Zero | `tensorfold` | Experimental Inkling 2 Mini runner adapted to Arc Pro B60 and one compatible mainline GGUF layout. |

The manager accepts context capacities from 4,096 to 131,072 tokens. Capacity includes prompt, template and generated tokens. Model-native limits, KV cache type and available VRAM determine what fits. Start at 4K or 8K for an unfamiliar model. See the [TensorFold adaptation](docs/TENSORFOLD.md) and [128K experiment](docs/BENCHMARKS.md).

## Install on a clean Linux host

Target host: Ubuntu 26.04 x86-64, Python 3.12 or later, a working Intel `xe` driver and current firmware, Docker Engine 28 or later with the Compose v2 plugin, Git and curl. These instructions assume one B60 and the local Docker daemon. An SSH session with an interactive terminal is sufficient for the TUI.

1. Install the system utilities and current distribution firmware from your configured package sources.

   ```sh
   sudo apt update
   sudo apt install -y git curl python3 python3-venv pciutils linux-firmware
   lspci -nnk -d 8086:e211
   ls -l /dev/dri/by-path/*-render
   ```

   The B60 entry should show `Kernel driver in use: xe`. Apply distribution updates and reboot if a new kernel or firmware was installed. If the device is absent, confirm it is visible to the host before continuing.

2. Install [Docker Engine and Compose v2](https://docs.docker.com/engine/install/ubuntu/) using Docker’s Ubuntu instructions. Grant your operator account local Docker access using the [Docker post-install instructions](https://docs.docker.com/engine/install/linux-postinstall/), then start a fresh login session. Membership in the Docker group grants root-equivalent access.

   ```sh
   docker version
   docker compose version
   docker info --format '{{.OSType}}/{{.Architecture}}'
   ```

3. Clone the source and install into a dedicated virtual environment.

   ```sh
   git clone https://github.com/SergeyDevWeb/ArcHomeLab.git
   cd ArcHomeLab
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install --require-hashes -r requirements.lock
   python -m pip install --no-deps .
   arclab --help
   ```

   Activate the virtual environment before running `arclab` in a new shell. The lock contains exact Python package versions and hashes. The project pins its build backend in `pyproject.toml`.

4. Pull the official images by digest. Pull only the backend you plan to use.

   ```sh
   # llama.cpp SYCL
   docker pull ghcr.io/ggml-org/llama.cpp@sha256:c752f6e8d5301a3181f71b3d04e7abd7e6ef177b6936fc7b841967d03107074b
   # llama.cpp Vulkan
   docker pull ghcr.io/ggml-org/llama.cpp@sha256:3d21475ecd4383a9649ea21737d07044399d0995490b5ce5c6d89326dc7c7771
   ```

   These digests were resolved from the upstream `server-intel-v1.1.0` and `server-vulkan-v1.1.0` tags. To opt into newer images, use `arclab engine update` for SYCL and `arclab engine vulkan` for Vulkan. The selected digest is recorded locally. See [llama.cpp Docker documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md).

5. Download and start a small model. The same model can be launched with `--backend vulkan` after pulling the Vulkan image.

   ```sh
   arclab download qwen3-8b-q4
   arclab start qwen3-8b-q4 --backend llama --context 8192 --cache q8_0
   curl -fsS http://127.0.0.1:18081/health
   curl -fsS http://127.0.0.1:18081/v1/models
   arclab
   ```

   For TensorFold, follow the [build and launch guide](docs/TENSORFOLD.md).

## Daily use

- In the TUI, press **A** to add a model from a public Hugging Face repository or GGUF file URL. The download checks its pinned revision, file size and SHA-256. Split files, vision projectors, private repositories and gated models are outside the alpha catalog workflow.
- Press **Enter** on a model for launch settings, **I** for metadata, **G** for GPU telemetry, **B** for benchmarks and **Q** to close the terminal interface. The server continues running when the TUI closes.
- Use `arclab logs` to diagnose startup, `arclab stop` to unload the model, and `arclab engine status` to check the selected SYCL image. A model change can interrupt requests. The TUI prompts when it detects work or cannot determine request status.
- ArcHomeLab binds its unauthenticated API to `127.0.0.1:18081` and mounts the selected model directory read-only in its container. Use an SSH port forward if you need to call the API remotely. State and weights live in `${XDG_DATA_HOME:-$HOME/.local/share}/arclab`; set `ARCLAB_DATA_DIR` before first use to choose another directory. This alpha uses a single container name and port.
- Use `arclab benchmark --contexts 1024,4096 --repeats 3 --tokens 128` on an idle llama.cpp server. Results, including incomplete runs, are stored in the `benchmarks` subdirectory of the ArcHomeLab data directory.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| B60 or render node missing | Confirm PCI ID `8086:e211`, the `xe` driver and `/dev/dri/by-path` on the Linux host. |
| Image inspection fails | Pull the exact digest for the selected backend under the same Docker account and context. |
| Model fails to load | Check `arclab logs`, release unrelated GPU workloads manually, or try a smaller model or a shorter context. |
| API unavailable | Inspect the ArcHomeLab container and check whether local port 18081 is already occupied. |
| Download checksum fails | Re-download the file. The manager stores mismatched data with a `.bad-…` suffix for diagnosis. |

## Development

From the same virtual environment run `python -m unittest discover -s tests -v`. The suite uses temporary state; the download integrity test binds a temporary localhost port. GPU integration tests require a B60.

See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md). Model weights remain subject to the terms in their model cards.
