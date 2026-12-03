# Third-party notices / Сторонние компоненты

ArcHomeLab changes the upstream B70 integration for B60, adds a mainline GGUF loader adaptation and connects the runner to the model manager. The TensorFold contributors, SergiioB and MarcAldrich retain authorship of their respective work. Сведения об авторах и условиях их компонентов сохраняются при сборке.

| Component | Origin and license |
| --- | --- |
| llama.cpp | [ggml-org and contributors, MIT](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE). The SYCL and Vulkan images are fetched directly from GHCR. |
| TensorFold | [TensorFold contributors, Apache-2.0 at the pinned fork revision](https://github.com/SergiioB/TensorFold/tree/e47dc7ae8e06c9cdefb846e01cf4671bad6cb3db). Upstream also preserves MIT notices for earlier code and notices for bundled dependencies. The [license](LICENSES/TensorFold-Apache-2.0.txt) and [NOTICE](LICENSES/TensorFold-NOTICE.txt) are included. |
| Arc Pro B70 recipe and patches | [MarcAldrich and patch authors, Apache-2.0 at the pinned revision](https://github.com/MarcAldrich/Inkling-2-Mini-Intel-Arc-Pro-B70/tree/7bc61914fc4038d9d0e42d20d3ecfe37af19c4c5). The original [license](LICENSES/B70-recipe-Apache-2.0.txt) is included. The build applies the original commits using `git am` and adds the ArcHomeLab adaptation afterwards. |
| Textual and runtime Python packages | Textual, Rich, platformdirs, linkify-it-py, markdown-it-py, mdit-py-plugins and mdurl use MIT. Pygments uses BSD-2-Clause and typing_extensions uses PSF-2.0. Distributions are installed separately from PyPI, with their original notices. |
| Zig, Ubuntu and Intel runtime libraries | Fetched separately by the TensorFold recipe. These components retain the licenses and notices included in their own distributions. |

Model checkpoints have their own terms. See the [original Inkling model card](https://huggingface.co/thinkingmachines/Inkling-2-Mini) and the [GGUF publisher’s card](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF) for Inkling. ArcHomeLab’s project license covers its source and documentation. No model weights, downloaded upstream source trees, container images or private service configuration are included in this repository. Before distributing a prebuilt TensorFold image, review the redistribution terms for tokenizer metadata and all bundled packages and preserve their notices.
