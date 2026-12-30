# Project 15: Optimized Edge-Ready Model Pipeline

> **How to use this file:** paste the whole file into your AI assistant (ChatGPT, Claude, Gemini, Copilot, etc.) at the start of a chat. Then tell it which person you are, e.g. "I am Person D. Help me with step 7." The AI should treat every rule in this file as fixed unless the team changes it.

---

## 1. What we are building (plain words)

We take a small AI model, teach it one job, shrink it so it runs fast on a phone or cheap laptop with no internet, and prove with numbers that shrinking it did not make it worse at the job.

**Pipeline:** Fine-tune → Quantization (INT8) → Speed / Size / Accuracy comparison → Demo

**The question we answer:** how much can you compress a model before it stops being good at its task?

**Main result:** one table comparing each model version on size, CPU speed and accuracy.

| Variant | Size (MB) | CPU tok/s | Accuracy |
|---|---|---|---|
| Base model, no fine-tune | - | - | low |
| Fine-tuned F16 | ~3400 | slowest | high |
| Fine-tuned Q8_0 (INT8) | ~1800 | faster | about the same |
| Fine-tuned Q4_K_M (INT4) | ~1100 | fastest | small drop |

(Numbers are expected ranges, not results. Real numbers come from `results.csv`.)

---

## 2. Fixed technical choices (do not change without team agreement)

| Item | Choice | Why |
|---|---|---|
| Base model | `unsloth/Qwen3-1.7B` | 2B class, text-only, converts cleanly to GGUF, fits 6 GB VRAM |
| Not using | Qwen3.5-2B | It is a vision-language model and its architecture has known llama.cpp conversion problems |
| Fine-tuning method | QLoRA (4-bit base + LoRA adapters) via Unsloth | Trains on a 6 GB GPU |
| Dataset | `PolyAI/banking77` (10k banking queries, 77 intent labels) | Every answer is checkable by exact match |
| Inference / quantization tool | llama.cpp (`llama-quantize`, `llama-bench`, `llama-server`, `llama-perplexity`) | Standard edge runtime |
| llama.cpp build | **CPU-only** (`-DGGML_CUDA=OFF`) | Edge devices have no CUDA; speed numbers must be CPU numbers |
| Speed tests | Always `-ngl 0`, same thread count for every row | Fair comparison |
| INT8 format | GGUF `Q8_0` | 8-bit weights with a scale per block |

### Training settings (sized for an RTX 4050, 6 GB)

```
MAX_SEQ_LEN   = 512
LOAD_IN_4BIT  = True
LORA_R        = 16
LORA_ALPHA    = 16
LORA_DROPOUT  = 0.0
target_modules = q_proj, k_proj, v_proj, o_proj, gate_proj, up_proj, down_proj
BATCH         = 2      # use 1 if out of memory
GRAD_ACCUM    = 4      # use 8 if BATCH = 1
LR            = 2e-4
optim         = adamw_8bit
gradient checkpointing = "unsloth"
```

Expected peak VRAM during training: about 3.5 GB.

---

## 3. The shared contract (most important section)

Training and evaluation **must** use exactly the same prompt and answer format. If they differ by even one space, accuracy reads as zero. Everyone imports these from one file, `config.py`. Nobody retypes them.

```python
TASK_INSTRUCTION = "Classify the intent of this banking customer query. Reply with the intent label only."

def build_prompt(query_text):
    return f"{TASK_INSTRUCTION}\n\nQuery: {query_text}\nIntent:"

def build_target(label_name):
    # banking77 label names use underscores, e.g. "card_arrival" -> "card arrival"
    return label_name.replace("_", " ")

def normalize(s):
    import re
    s = re.sub(r"<think>.*?</think>", " ", s, flags=re.S)  # strip Qwen3 thinking blocks
    s = s.split("\n")[0]
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    return " ".join(s.split())

def score(predictions, targets):
    hits = sum(normalize(p) == normalize(t) for p, t in zip(predictions, targets))
    return hits / len(targets)
```

- Chat template: the model's own (`tokenizer.apply_chat_template`), with `enable_thinking=False` for Qwen3.
- Generation for evaluation: temperature 0, max 12 new tokens.
- Evaluation set: fixed held-out set (seed 42) from the banking77 test split. **It never changes after hour 6.**

---

## 4. Workflow (12 steps)

| # | Step | What happens | Hardware |
|---|---|---|---|
| 1 | Dataset | Load banking77, build train and eval files | CPU |
| 2 | Baseline | Score the untrained model (the "before" number) | GPU |
| 3 | LoRA | Attach LoRA adapters to the 4-bit model | GPU |
| 4 | Train | Fine-tune on the training set | GPU |
| 5 | Merge | Merge adapters into a full FP16 model | CPU / RAM |
| 6 | Convert | Hugging Face model → F16 GGUF (`convert_hf_to_gguf.py`) | CPU |
| 7 | Quantize | F16 → Q8_0, Q4_K_M, and more (`llama-quantize`) | CPU |
| 8 | Benchmark | Size and CPU speed for each file (`llama-bench -ngl 0`) | CPU |
| 9 | Evaluate | Accuracy for each file on the same eval set (`llama-server`) | CPU |
| 10 | Compare | Results table and charts | CPU |
| 11 | Demo | Gradio chat running the Q4_K_M model on CPU only | CPU |
| 12 | Deploy | Run Q4_K_M on a real phone (Termux + llama.cpp) and a laptop CPU | Phone / laptop |

Steps 1–5 = fine-tune. Steps 6–7 = quantization. Steps 8–10 = comparison. Steps 11–12 = demo.

Only steps 2–4 need a GPU.

---

## 5. Team roles

| Person | Hardware | Owns | Hands over |
|---|---|---|---|
| **A** | GPU | Main fine-tuned model (steps 2–5) | `merged_16bit/` folder to D |
| **B** | GPU | Extra training runs (ablations) | `ablations.csv` + 2 charts |
| **C** | CPU | Dataset + scoring code (step 1, contract) | `config.py`, `train.jsonl`, `eval.jsonl` |
| **D** | CPU | Quantization + speed + accuracy tests (steps 6–9) | GGUF files, `results.csv` |
| **E** | CPU | Charts, demo, phone deployment, report and slides (steps 10–12) | Figures, Gradio app, slides |
| **F** | CPU | Error analysis | `results/error_analysis/`, error analysis report |

### Who did what (final, 30 December 2026)

| Work | Done by | Main output |
|---|---|---|
| Main fine-tuned model, seed repeats | Person A | `train_A.py`, `results/training_log.csv` |
| LoRA rank experiment | Sujan (Person B) | `train_B.py`, `results/ablations.csv`, report |
| Dataset, scoring code, locked test set | Person C | `config.py`, `data/` |
| Quantization (F16, Q8_0, Q4_K_M), speed and accuracy tests | Sujan (Person D) | `quant_eval.py`, `results/results.csv`, report |
| Extended quantization: 10 levels, imatrix calibration, perplexity | Sahana | `predictions/laptop2/`, report |
| Error analysis, forced-label test, prompt-caching fix | Sujan (Person F) | `results/error_analysis/`, report |
| Laptop demo, phone demo, phone test (Android) | Sujan (Person E) | `app.py`, `phone_demo.py`, `predictions/phone/`, report |

### Person A — main model
1. Install Unsloth, run a 20-step test training on 200 samples, confirm VRAM stays under 5 GB.
2. Score the original model on the eval set (baseline).
3. Train on 4,000 samples (~20 min), score again.
4. Merge and hand `merged_16bit/` to D by hour 5.
5. Train the final model on the full dataset for 2 epochs (~40–60 min), score, merge, hand to D by hour 9.
6. Retrain twice with different seeds to show results are consistent.
7. Write the fine-tuning section of the report.

### Person B — experiments
1. Run the 20-step test on the second GPU.
2. Write one script that trains several configurations back to back and appends each score to `ablations.csv`.
3. Run about 6 configurations, changing one setting at a time:
   - LoRA rank: 8 / 16 / 64
   - Training data size: 1k / 4k / 10k
4. Plot rank vs accuracy and data size vs accuracy.
5. Write the experiments section of the report.

B's work never blocks anyone. A's work does.

### Person C — data and scoring
1. Write `config.py` (Section 3) and push it by hour 1.
2. Build `train.jsonl` and `eval.jsonl` and give them to A by hour 2.5.
3. Test `score()` on 10 hand-made cases, including extra spaces and capital letters.
4. Lock the eval set.
5. (Moved to Person F.)
6. Prepare the text file D needs for perplexity tests.
7. Write the method, dataset and evaluation sections of the report.

### Person D — quantization and benchmarks
1. Build llama.cpp CPU-only.
2. On day 1, convert and quantize the **original** Qwen3-1.7B, so the full pipeline is tested before A's model exists.
3. Build the speed test (`llama-bench`) and accuracy test (`llama-server` + `score()`).
4. When A's model arrives, run: convert → quantize → speed → accuracy.
5. Final sweep on the final model: F16, Q8_0, Q6_K, Q5_K_M, Q4_K_M, Q3_K_M, Q2_K.
6. Make calibrated versions (`llama-imatrix`) of Q4_K_M and Q3_K_M and compare them with the plain ones.
7. Perplexity table and accuracy vs bits-per-weight chart.
8. Write the quantization section of the report.

### Person E — demo, devices, report
1. Build the Gradio demo on D's original-model GGUF, then switch it to the trained Q4_K_M.
2. Write the chart script that reads `results.csv`.
3. Run Q4_K_M on an Android phone (Termux + llama.cpp) and a laptop CPU; record speed.
4. Screen-record the demo.
5. Put all figures together, build the slides, and combine everyone's sections.

---

## 6. Timeline (36 hours)

| Hours | Phase | Checkpoint at end |
|---|---|---|
| 0–2 | Kickoff: repo, `config.py`, test runs on both GPUs, llama.cpp built | Contract in repo, both GPUs trained 20 steps, original GGUF runs |
| 2–6 | First full pipeline pass | **First real results table (4 rows). This is the minimum viable project.** |
| 6–12 | Final model, full quantization sweep, ablations, phone test | Final model locked, full table, one real-device row |
| 12–17 | Sleep shift 1 (A, D, E sleep). B finishes ablations, C writes report sections | Ablation charts done |
| 17–22 | Sleep shift 2 (B, C sleep). A, D, E write sections, assemble figures | All figures exist |
| 22–26 | Every number regenerated from the CSV files | **No new experiments after hour 26** |
| 26–32 | Report and slides | Draft complete |
| 32–35 | Two full rehearsals + viva question practice | — |
| 35–36 | Buffer, submit | — |

### Fallbacks
- Full training broken at hour 9 → use the 4,000-sample model from hour 6.
- Phone run not working by hour 14 → use the laptop CPU result only.
- An ablation run crashes → drop it.

---

## 7. File and naming conventions

```
config.py                       shared contract (Section 3)
data/train.jsonl                {"prompt": ..., "target": ...}
data/eval.jsonl                 same format, fixed, never edited
models/merged_16bit/            A's merged model
models/edge_pipeline-F16.gguf
models/edge_pipeline-Q8_0.gguf
models/edge_pipeline-Q4_K_M.gguf
results/results.csv             one row per model variant
results/ablations.csv           one row per training configuration
figures/                        all charts
```

`results.csv` columns:
```
variant, size_mb, pp_tok_s, tg_tok_s, accuracy, delta_vs_f16, perplexity, device, threads
```

- `pp_tok_s` = prompt processing speed. `tg_tok_s` = token generation speed (what the user feels).
- `device` = `colab-cpu`, `laptop-cpu`, `phone`, etc.

---

## 8. Rules for any AI helping a team member

1. Do not change the base model, dataset, prompt format or `normalize()` / `score()`. If a change seems needed, say so and stop.
2. Do not suggest Qwen3.5, Gemma or another model as a drop-in replacement.
3. Speed numbers must come from CPU (`-ngl 0`), never GPU.
4. Every reported number must come from code output saved to a CSV, never estimated.
5. Training code must fit in 6 GB VRAM (seq 512, 4-bit, batch 2 or less).
6. Library APIs change often (Unsloth, TRL, llama.cpp). If code fails on an import or argument name, check the current documentation before guessing.
7. Prefer complete, runnable files over fragments.

---

## 9. Likely viva questions

- Why is Q8_0 called INT8 when only the weights are 8-bit?
- Why measure speed on CPU when you have a GPU?
- What did LoRA save compared with full fine-tuning? (Adapter ~40 MB vs model ~3.4 GB.)
- Why does Q3 or Q2 lose accuracy while Q8 does not?
- Would the results change with a different random seed? (A's repeat runs answer this.)
- Why banking77? (Checkable answers, realistic on-device privacy use case.)

---

## 10. Reference

- Colab notebook: `edge_ready_pipeline.ipynb` (full pipeline, top to bottom)
- Unsloth notebooks: https://github.com/unslothai/notebooks
- llama.cpp: https://github.com/ggml-org/llama.cpp
- Dataset: https://huggingface.co/datasets/PolyAI/banking77
