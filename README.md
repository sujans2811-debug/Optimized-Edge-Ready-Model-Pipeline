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

### Quantization (CPU only, laptop 2: Intel 10-core, 8 threads, 5-run averages)

| Variant | File size | Generation speed | Accuracy | Perplexity |
|---|---|---|---|---|
| F16 (16-bit) | 3,447 MB | 11.70 tok/s | 89.67% | 2.181 |
| Q8_0 (8-bit, INT8) | 1,834 MB | 19.44 tok/s | 90.33% | 2.180 |
| Q6_K | 1,418 MB | 22.66 tok/s | 90.00% | 2.191 |
| Q5_K_M | 1,258 MB | 23.20 tok/s | 90.33% | 2.209 |
| Q4_K_M | 1,107 MB | 26.03 tok/s | 87.00% | 2.252 |
| Q4_K_M calibrated (imatrix) | 1,107 MB | 25.85 tok/s | 88.00% | 2.198 |
| Q3_K_M | 940 MB | 25.56 tok/s | 71.00% | 2.498 |
| Q3_K_M calibrated (imatrix) | 940 MB | 25.73 tok/s | 86.67% | 2.244 |
| Q2_K | 778 MB | 29.14 tok/s | 0.00% | 4.515 |
| Q2_K calibrated (imatrix) | 778 MB | 29.12 tok/s | 57.33% | 2.503 |

- No measurable accuracy loss down to 5-bit: Q5_K_M is 2.74x smaller and 1.98x faster than F16.
- Plain 2-bit fails completely: the model rewrites the customer's question instead of giving an intent label.
- Calibration (imatrix, on training text only) rescues low bits: 3-bit 71.00% -> 86.67%, 2-bit 0% -> 57.33%.
- Below 4-bit, files get smaller but not faster.
- F16, Q8_0 and Q4_K_M were also run on laptop 1 (AMD Ryzen 7); accuracy matched to within one question.

Recommended edge model: **Q4_K_M calibrated** (88.00%, 1.1 GB). Smallest usable: **Q3_K_M calibrated** (86.67%, 940 MB). Full details in `reports/Extended quantization report.docx`.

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
| `results/results.csv` | Quantization: size, speed, accuracy and perplexity per variant, device and thread count. For laptop 2, use `laptop2-cpu` rows for accuracy and perplexity and `laptop2-cpu-final` rows (5-run averages) for speed |
| `data/calib.txt` | Calibration text for `llama-imatrix` (3,000 training examples, no test data) |
| `predictions/` | Every model's answer to every test query. `baseline`, `train4k_*` and `full_*` are from fine-tuning (GPU); `F16`, `Q8_0` and `Q4_K_M` are the quantized GGUF files on laptop 1 (CPU); `laptop2/` holds all 10 quantized variants on laptop 2 |
| `notebooks/edge_ready_pipeline.ipynb` | The whole pipeline as one Colab notebook |
| `reports/` | Fine-tuning, LoRA rank experiment, quantization and extended quantization reports |
| `PROJECT_CONTEXT.md` | Project plan, fixed technical choices and team roles |
| `docs/` | Hand-over notes between team members |

## Tools

Unsloth, Hugging Face Transformers, TRL and PEFT for fine-tuning (QLoRA, 4-bit base model with LoRA adapters); llama.cpp for GGUF conversion, quantization and CPU inference; pandas for results. Hardware: RTX 3050 and RTX 4060 laptop GPUs for training; laptop CPUs for every speed test.

## Model files

The model files (0.8 to 3.4 GB each) are too large for GitHub and are shared separately. The calibrated files can be rebuilt from `edge_pipeline-F16.gguf` and `data/calib.txt` with `llama-imatrix -c 512 --chunks 100` and `llama-quantize --imatrix`:

- Google Drive: **https://drive.google.com/file/d/1LV3sH8b2eiJb4wxu4UFoYCo_X9R625jn/view?usp=sharing**

## Dataset

banking77 (PolyAI), from Hugging Face: `PolyAI/banking77`.

## Data and scoring notes

- Run `python lock_eval.py check` before any evaluation to confirm `data/eval.jsonl` is unchanged.
- Accuracy is exact match after `config.normalize()`, greedy decoding, at most 12 new tokens.
- Known open issue: `normalize()` marks a correct answer wrong if the output starts with a blank line. Proposed fix: add `.strip()` before `.split("\n")[0]`. No current result was affected: no answer in `predictions/` starts with a blank line or contains a thinking block.
