# Optimized Edge-Ready Model Pipeline (Project 15)

**Fine-tune → Quantization (INT8) → Speed / Size / Accuracy comparison → Demo**

We fine-tuned a small language model, Qwen3-1.7B, to classify banking customer queries into 77 intents, then compressed it to 8-bit and 4-bit so it runs on an ordinary CPU with no GPU and no internet. Every model version was measured on size, CPU speed and accuracy against the same locked test set.

## Results so far

### Fine-tuning (GPU, accuracy on 300 held-out queries)

| Model | Training data | Accuracy |
|---|---|---|
| Base model, no fine-tuning | none | 1.00% |
| Fine-tuned, first run | 4,000 examples, 1 epoch | 84.67% |
| Fine-tuned, final model | 10,003 examples, 2 epochs | 92.00% |
| Final model, 3 seeds | 10,003 examples, 2 epochs | 92.44% mean |

### LoRA rank experiment (4,000 examples, 1 epoch)

| LoRA rank | Trainable parameters | Accuracy |
|---|---|---|
| 8 | 8.7 M | 81.33% |
| 16 | 17.4 M | 84.67% |
| 64 | 69.7 M | 87.67% |

### Quantization (CPU only, Ryzen 7 laptop, 8 threads)

| Variant | File size | Generation speed | Accuracy |
|---|---|---|---|
| F16 (16-bit) | 3,447 MB | 16.13 tok/s | 89.67% |
| Q8_0 (8-bit, INT8) | 1,834 MB | 29.46 tok/s | 90.00% |
| Q4_K_M (4-bit) | 1,107 MB | 46.89 tok/s | 87.33% |

8-bit gave the same answer as 16-bit on 298 of 300 queries. 4-bit is 3.1 times smaller and about 2.9 times faster; its 2.3-point accuracy drop is not statistically significant on 300 queries (p = 0.143). Full details, 2-thread speeds and limitations are in the reports.

All numbers come from `results/` and were produced by the scripts in this repo.

## Repository contents

| Path | What it is |
|---|---|
| `config.py` | Shared prompt, answer format and scoring code. Every script imports it |
| `data/` | Training, evaluation and perplexity data built from banking77. `eval.jsonl` is locked; `eval.sha256` detects changes |
| `build_data.py` | How the data files were built |
| `lock_eval.py`, `test_score.py` | Checks for the locked test set and the scoring code |
| `train_A.py` | Fine-tuning script (main model and seed repeats) |
| `train_B.py` | LoRA rank experiment |
| `quant_eval.py` | Size, CPU speed, accuracy and perplexity for each quantized GGUF file |
| `error_analysis.py` | Confused intents and differences between model variants |
| `results/training_log.csv` | Fine-tuning accuracies |
| `results/ablations.csv` | LoRA rank experiment |
| `results/results.csv` | Quantization: size, speed and accuracy per variant, device and thread count |
| `predictions/` | Every model's answer to every test query. `baseline`, `train4k_*` and `full_*` are from fine-tuning (GPU); `F16`, `Q8_0` and `Q4_K_M` are the quantized GGUF files (CPU) |
| `notebooks/edge_ready_pipeline.ipynb` | The whole pipeline as one Colab notebook |
| `reports/` | Fine-tuning, LoRA rank experiment and quantization reports |
| `PROJECT_CONTEXT.md` | Project plan, fixed technical choices and team roles |
| `docs/` | Hand-over notes between team members |

## Tools

Unsloth, Hugging Face Transformers, TRL and PEFT for fine-tuning (QLoRA, 4-bit base model with LoRA adapters); llama.cpp for GGUF conversion, quantization and CPU inference; pandas for results. Hardware: RTX 3050 and RTX 4060 laptop GPUs for training; laptop CPUs for every speed test.

## Model files

The model files (1.1 to 3.4 GB each) are too large for GitHub and are shared separately:

- Google Drive: **https://drive.google.com/file/d/1LV3sH8b2eiJb4wxu4UFoYCo_X9R625jn/view?usp=sharing**

## Dataset

banking77 (PolyAI), from Hugging Face: `PolyAI/banking77`.

## Data and scoring notes

- Run `python lock_eval.py check` before any evaluation to confirm `data/eval.jsonl` is unchanged.
- Accuracy is exact match after `config.normalize()`, greedy decoding, at most 12 new tokens.
- Known open issue: `normalize()` marks a correct answer wrong if the output starts with a blank line. Proposed fix: add `.strip()` before `.split("\n")[0]`. No current result was affected: no answer in `predictions/` starts with a blank line or contains a thinking block.
