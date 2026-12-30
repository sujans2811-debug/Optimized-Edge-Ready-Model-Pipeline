# Optimized Edge-Ready Model Pipeline (Project 15)

**Fine-tune → Quantization (INT8) → Speed / Size / Accuracy comparison → Demo**

We fine-tuned a small language model, Qwen3-1.7B, to classify banking customer queries into 77 intents, then compressed it to between 8 and 2 bits so it runs on an ordinary CPU with no GPU and no internet, on laptops and on an Android phone. Every model version was measured on size, CPU speed and accuracy against the same locked test set, and its mistakes were analysed.

## Results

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

Recommended edge model: **Q4_K_M calibrated** (88.00%, 1.1 GB), with forced labels. Smallest usable: **Q3_K_M calibrated** (86.67%, 940 MB). Full details in `reports/Extended quantization report.docx`.

### Error analysis

- Almost every error is a mix-up between intents that mean nearly the same thing, mostly transfers (pending, failed and declined transfer are the hardest intents). Quantization adds more of these near misses but no new kinds of error.
- Calibration won back 53 of the 59 answers that plain 3-bit had lost against F16.
- 22 test questions are wrong in every usable version. In 6 of them the dataset label itself looks wrong; correcting them would lift F16 from 89.67% to 91.67%.
- **Forced labels:** a llama.cpp grammar that only lets the model write one of the 77 labels fixes invented labels at no speed cost. Same laptop: F16 89.67% → 90.00%, Q4_K_M 87.00% → 88.00%, Q3_K_M calibrated 86.67% → 87.33%. No correct answer was broken.
- **Measurement fix:** llama-server's prompt caching made answers depend on the previous question, adding about ±1 point of noise. It is now turned off in every script.

Details: `reports/Error analysis report.docx`.

### Real-device test (Android phone)

Phone: CPH2717, MediaTek MT6897, 8 cores, 7.3 GB RAM. llama.cpp in Termux, CPU only, 4 threads, airplane mode. Forced labels on.

| Model | Size | Prompt speed (pp64) | Generation speed (tg32) | Time per question | Accuracy |
|---|---|---|---|---|---|
| Q4_K_M | 1,055 MiB | 76.2 tok/s | 21.1 tok/s | 0.94 s | 88.67% |
| Q3_K_M calibrated | 890 MiB | 28.3 tok/s | 18.0 tok/s | 2.81 s | 86.67% |

- The model runs fully offline on the phone with laptop-level accuracy (within 2 questions of the same file on a laptop; the difference comes from ARM vs x86 arithmetic on close calls).
- On the phone 4 threads is fastest (6 threads: 17.2 tok/s, 8 threads: 11.9 tok/s), because extra threads land on the slow cores.
- On ARM, Q4_K_M beats Q3_K_M on speed and accuracy, so 3-bit only pays off where 1 GB does not fit.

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
| `error_analysis.py` | Early confusion check (Person C) |
| `error_analysis_report.py` | Full error analysis: tables in `results/error_analysis/`, charts in `figures/error_analysis/` |
| `error_analysis_extras.py` | Closest-spelling test and check of the test labels |
| `grammar_eval.py` | Forced-label test (`--no-grammar` for the matching normal run); runs on Windows, Linux and Termux |
| `app.py`, `test_app.py` | Laptop demo (Gradio web page) and its tests |
| `playrupee/`, `playrupee.bat` | Payment simulator with the model as its help desk: `server.py` (web server and model), `bank.py` (ledger), `intents.py` (reply for each label), `static/` (page), `test_bank.py` |
| `android/`, `.github/workflows/android.yml` | Android app: starts llama-server and Playrupee inside the app and shows the page; built into an APK on GitHub Actions |
| `phone_demo.py` | Phone demo in Termux: type a question, get the intent |
| `results/training_log.csv` | Fine-tuning accuracies |
| `results/ablations.csv` | LoRA rank experiment |
| `results/error_analysis/` | Error analysis tables, label check, forced-label results |
| `results/phone_bench.csv`, `results/phone_grammar_results.csv` | Phone speed and accuracy |
| `results/results.csv` | Quantization: size, speed, accuracy and perplexity per variant, device and thread count. For laptop 2, use `laptop2-cpu` rows for accuracy and perplexity and `laptop2-cpu-final` rows (5-run averages) for speed |
| `data/calib.txt` | Calibration text for `llama-imatrix` (3,000 training examples, no test data) |
| `predictions/` | Every model's answer to every test query. `baseline`, `train4k_*` and `full_*` are from fine-tuning (GPU); `F16`, `Q8_0` and `Q4_K_M` are the quantized GGUF files on laptop 1 (CPU); `laptop2/` holds all 10 quantized variants on laptop 2; `plain_local/` and `grammar/` are the forced-label test on laptop 1; `phone/` is the phone |
| `notebooks/edge_ready_pipeline.ipynb` | The whole pipeline as one Colab notebook |
| `reports/` | Fine-tuning, LoRA rank experiment, quantization, extended quantization, error analysis and device test reports |
| `PROJECT_CONTEXT.md` | Project plan, fixed technical choices and team roles |
| `docs/` | Hand-over notes between team members |

## Tools

Unsloth, Hugging Face Transformers, TRL and PEFT for fine-tuning (QLoRA, 4-bit base model with LoRA adapters); llama.cpp for GGUF conversion, quantization and CPU inference; pandas and matplotlib for results; Gradio for the demo; Termux for the phone. Hardware: RTX 3050 and RTX 4060 laptop GPUs for training; laptop CPUs and an Android phone for speed tests.

## Run the demo

Laptop (needs `pip install gradio requests` and the llama.cpp CPU build):
```
python app.py --model path\to\edge_pipeline-Q4_K_M.gguf --llama-server path\to\llama-server.exe
```
Android phone (Termux: `pkg install llama-cpp python`, `pip install requests`), with `config.py`, `app.py`, `phone_demo.py`, `data/eval.jsonl` and the model in one folder:
```
python phone_demo.py --model edge_pipeline-Q4_K_M.gguf --threads 4
```

## Playrupee: the model inside a payments app

![Playrupee](figures/playrupee.png)

A payment simulator with a help desk. Make payments that go through, get stuck, fail or charge twice, then say what went wrong in your own words.

1. The fine-tuned model (Q4_K_M) reads the message and returns one of 77 labels. That is all it does.
2. The app finds the matching payment in its SQLite ledger, writes the reply and offers a button such as Refund or Cancel. Nothing changes until it is pressed.
3. If the model is less than 50% sure, the app asks again instead of answering. On the 300 test questions this holds back 8 wrong answers and 5 right ones (90.6% right on the 287 it answers). The 50% cut-off was chosen on these same questions.

Windows: double-click `playrupee.bat`. Anywhere else, including Termux on Android (needs only `requests`):
```
python playrupee/server.py --model edge_pipeline-Q4_K_M.gguf --threads 4
```
Then open http://127.0.0.1:8000. No real money or bank is involved.

### Android app (APK)

`android/` turns Playrupee into a phone app. The APK carries llama-server (built for arm64 from llama.cpp b13726), Python (Chaquopy) and the same `playrupee/` files, and opens the same page full screen. No Termux needed. The model is not in the APK: on first start the app asks for `edge_pipeline-Q4_K_M.gguf` and copies it in once.

The APK is built by GitHub Actions (`.github/workflows/android.yml`) on every push that changes the app. Download it from the Actions tab, under the latest "Android APK" run, artifact "Playrupee-apk".

## Model files

The model files (0.8 to 3.4 GB each) are too large for GitHub and are shared separately. The calibrated files can be rebuilt from `edge_pipeline-F16.gguf` and `data/calib.txt` with `llama-imatrix -c 512 --chunks 100` and `llama-quantize --imatrix`:

- Google Drive: **https://drive.google.com/file/d/1LV3sH8b2eiJb4wxu4UFoYCo_X9R625jn/view?usp=sharing**

## Dataset

banking77 (PolyAI), from Hugging Face: `PolyAI/banking77`.

## Data and scoring notes

- Run `python lock_eval.py check` before any evaluation to confirm `data/eval.jsonl` is unchanged.
- Accuracy is exact match after `config.normalize()`, greedy decoding, at most 12 new tokens (16 in `grammar_eval.py`). Prompt caching is off in every script.
- Known open issue: `normalize()` marks a correct answer wrong if the output starts with a blank line. Proposed fix: add `.strip()` before `.split("\n")[0]`. No current result was affected: no answer in `predictions/` starts with a blank line or contains a thinking block.
