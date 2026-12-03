# Intel Arc Pro B60 benchmarks

[Русская версия](BENCHMARKS.ru.md)

These are archived measurements on a single Intel Arc Pro B60, collected on 23 November and 3 December 2026 UTC. They were taken before packaging ArcHomeLab. Speeds are specific to the checkpoint, backend, prompt length and context settings.

## llama.cpp

| Checkpoint | Configured context | Measured prompt | Prefill, tok/s | Decode, tok/s |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-Coder 30B-A3B Q4_K_M | 92,160 | 1,024 | 1,357.42 | 73.18 |
| Qwen3-Coder 30B-A3B Q4_K_M | 92,160 | 4,096 | 2,159.20 | 72.21 |
| Qwen3-Coder 30B-A3B Q4_K_M | 92,160 | 16,384 | 1,410.31 | 47.10 |
| Inkling 2 Mini UD-IQ4_XS, SYCL | 4,096 | 128 | 47.91 | 16.04 |

The Qwen results are medians of two measured runs with 64 generated tokens. The old Qwen report did not record an exact image or engine build. The Inkling SYCL row is a single run. Both used raw token prompts, prompt caching disabled and warm-up excluded. The [sanitized records](benchmark-data.json) retain per-run timings and include an incomplete GLM-4.7-Flash session from 2 December. No matched Vulkan measurement is available in these records.

## Qwen3.8 27B Q4_K_M on SYCL

Measured on B60 with a 122,880-token configured window and q8_0 KV cache. Each row is the median of two runs with 64 generated tokens. Prefill varied between repeats at 1K and 4K. [Per-run timings](qwen27b-q4-benchmark.json).

| Prompt tokens | Prefill, tok/s | Decode, tok/s |
| ---: | ---: | ---: |
| 1024 | 341.43 | 19.57 |
| 4096 | 547.76 | 19.22 |
| 16384 | 732.50 | 18.41 |

## Qwen3.8 27B Q5_K_M on SYCL

Measured on B60 with a 122,880-token configured window and q8_0 KV cache. Each row is the median of two runs with 64 generated tokens. Prefill varied between repeats at 1K and 4K. [Per-run timings](qwen27b-q5-benchmark.json).

| Prompt tokens | Prefill, tok/s | Decode, tok/s |
| ---: | ---: | ---: |
| 1024 | 328.94 | 18.67 |
| 4096 | 528.27 | 18.35 |
| 16384 | 702.43 | 17.60 |

## TensorFold context and retrieval

Inkling 2 Mini UD-Q4_K_XL, mainline GGUF layout, adapted Level Zero runner. The test inserted three distributed markers in a synthetic long prompt and checked the response for all three markers.

| Configured window | Actual prompt | Generated | Prefill, tok/s | Decode, tok/s | Peak observed VRAM | All three markers found |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 32K | 31,111 | 175 | 530.48 | 37.53 | 18.40 GiB | Yes |
| 64K, first attempt | 62,247 | 192 | 494.50 | 27.96 | 19.41 GiB | No |
| 64K, higher generation budget | 62,247 | 438 | 494.57 | 27.85 | 19.41 GiB | Yes |
| 128K | 124,491 | 153 | 434.86 | 18.31 | 21.43 GiB | Yes |

At 128K the engine configured 131,072 tokens and processed a 124,491-token prompt. The request took about 295 seconds. These are individual runs with varying output lengths. They establish that this fixture was retrieved with this configuration. Further testing is needed to characterize recall and quality over a range of long prompts. See the [archived measurements](tensorfold-context-data.json).

To repeat llama.cpp measurements, launch the same checkpoint and use the same context and output budget. Run the command on an idle server.

```sh
arclab benchmark --contexts 1024,4096,16384 --repeats 2 --tokens 64
```

TensorFold testing uses its OpenAI-compatible chat endpoint. Measure actual prompt tokens from the response, record both prefill and decode time, and budget adequate completion tokens for reasoning and the final answer. The bundled results record timings from the backend and driver VRAM samples. The GPU measurements include memory used by other processes on the card.

To reproduce the three-marker fixture, launch TensorFold with the desired context, then run its installed tokenizer and HTTP client inside the ArcHomeLab container. The example uses the larger output budget used in the retry session.

```sh
docker exec -i arclab-server /opt/venv/bin/python - 131072 --max-tokens 1024 < scripts/tensorfold_context.py
```
