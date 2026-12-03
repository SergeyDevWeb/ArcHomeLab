# TensorFold on Intel Arc Pro B60

[Русская версия](TENSORFOLD.ru.md) · [Measured context results](BENCHMARKS.md)

The experimental backend serves Inkling 2 Mini through the Intel Level Zero XPU runner. The alpha accepts the mainline `Inkling-2-Mini-UD-Q4_K_XL.gguf` from [Unsloth’s GGUF repository](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF), with the expected layout and artifact size of 17,629,760,736 bytes. It provides text chat and model discovery via the local API.

## What the adaptation changes

- The runner selects the Arc Pro B60 PCI device ID `8086:e211`. The host discovers the render node from Linux sysfs and passes that device into the container.
- The GGUF loader can read the mainline `inkling2_loop` metadata and tensor names. It verifies the loop topology and reconstructs the runner’s residual query buffers from the corresponding FP32 columns. It does not convert or requantize the checkpoint.
- The HTTP layer reports when the runner exits, exposes whether its single slot is busy, and caps generation to the remaining text context.
- Above 16K the launcher checks a driver-measured 16K VRAM baseline, an estimated 33,059 bytes per additional token and a 2 GiB reserve. A single B60 with sufficient free VRAM can be configured for 128K. See the measured memory and retrieval results before sizing a workload.

The compatibility implementation is in [adapt.py](../tensorfold/adapt.py). The starting point is the [SergiioB TensorFold fork](https://github.com/SergiioB/TensorFold/tree/e47dc7ae8e06c9cdefb846e01cf4671bad6cb3db) and the [MarcAldrich B70 recipe](https://github.com/MarcAldrich/Inkling-2-Mini-Intel-Arc-Pro-B70/tree/7bc61914fc4038d9d0e42d20d3ecfe37af19c4c5). The build uses Git patches with original authorship and includes upstream notices. See [third-party notices](../THIRD_PARTY_NOTICES.md).

## Build and launch

Follow the [Linux setup](../README.md#install-on-a-clean-linux-host). Build on x86-64 Linux with Git, curl, Docker, Python 3 and GNU coreutils. Allow at least 8 GiB for compilation plus host overhead, and enough disk for Docker layers and the GGUF.

```sh
sh tensorfold/build.sh
arclab
```

In the TUI, press **A**, paste the [pinned GGUF URL](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/blob/8078d149286eec7193795413b9e0643da6d11fa1/Inkling-2-Mini-UD-Q4_K_XL.gguf), and download it. The expected SHA-256 is `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`. Select the model, press **Enter**, choose TensorFold and launch at 4K initially. For CLI launch, copy the `hf-…` identifier from its card.

```sh
arclab start <model-id> --backend tensorfold --context 4096
curl -fsS http://127.0.0.1:18081/health
curl -fsS http://127.0.0.1:18081/v1/models
```

Use the model ID printed by `/v1/models` in your client. For a 128K run, release other GPU workloads and request `--context 131072`. The compatible runner uses its own KV cache configuration. Benchmarking this backend requires its chat API and tokenizer. The built-in raw-token benchmarking command is for llama.cpp.

The recipe pins both source revisions, the Ubuntu image digest, Python versions, and hashes for the compiler and tokenizer metadata. Ubuntu packages are resolved at build time from the distribution repositories, so rebuilt images can differ at the package level. The alpha distributes the recipe and adaptation, with the model downloaded separately.
