# Handover: quantization extras (Project 15)

> Paste this whole file, plus `PROJECT_CONTEXT.md`, into your AI assistant before asking it for help.

## Your job in one line

Shrink the fine-tuned model to more levels than the 3 already done, measure each one, and find where accuracy starts to fall.

**No GPU needed.** Everything here runs on CPU.

## What is already done (don't redo)

The fine-tuned Qwen3-1.7B was converted to GGUF and quantized to 8-bit and 4-bit. Results on the first laptop (Ryzen 7, 8 threads):

| Variant | Size | Generation speed | Accuracy |
|---|---|---|---|
| F16 | 3,447 MB | 16.13 tok/s | 89.67% |
| Q8_0 | 1,834 MB | 29.46 tok/s | 90.00% |
| Q4_K_M | 1,107 MB | 46.89 tok/s | 87.33% |

## Your three tasks (in this order)

1. **Lower bit levels:** make and test Q6_K, Q5_K_M, Q3_K_M and Q2_K.
2. **Perplexity:** measure it for every level, the 3 old ones included.
3. **Calibrated quantization (imatrix):** make calibrated Q4_K_M and Q3_K_M and compare them with the plain ones. Do this only if tasks 1–2 are finished.

Expected total: about 1.5–2 hours, most of it waiting.

## What you need from the team

| File | From | Size |
|---|---|---|
| `edge_pipeline-F16.gguf` | Previous quantization person, via Google Drive | 3.4 GB |
| Team repo with `config.py` and `data\` | GitHub / shared folder | small |
| `quant_eval.py` | Previous quantization person | small |

You start from the **F16 GGUF**, not the merged model, so you skip the conversion step and its tokenizer bug.

Free disk space needed: about 15 GB.

## Setup (Windows, about 10 minutes)

Download the newest Windows **CPU** build of llama.cpp from https://github.com/ggml-org/llama.cpp/releases: the file ending in `-bin-win-cpu-x64.zip`. Use the CPU build, not CUDA, so every speed figure is a CPU number.

```powershell
mkdir C:\quant, C:\quant\models
# unzip the llama.cpp zip into C:\quant\llama-bin
# put edge_pipeline-F16.gguf in C:\quant\models
# put quant_eval.py in C:\quant
C:\quant\llama-bin\llama-quantize.exe --help

python -m venv C:\quant\venv
Set-ExecutionPolicy -Scope Process Bypass
C:\quant\venv\Scripts\Activate.ps1
pip install requests

cd C:\team-repo
python lock_eval.py check
```

Replace `C:\team-repo` everywhere below with the real path of your team repo.

## Task 1: Make the other levels (about 10 minutes)

```powershell
cd C:\quant\models
foreach ($q in "Q8_0","Q6_K","Q5_K_M","Q4_K_M","Q3_K_M","Q2_K") { C:\quant\llama-bin\llama-quantize.exe edge_pipeline-F16.gguf "edge_pipeline-$q.gguf" $q }
```

Q8_0 and Q4_K_M are made again here on purpose. Every row in your table then comes from your own files and your own machine.

## Task 1 + 2: Test everything (about 30–60 minutes)

**Important: speed depends on the machine.** Your laptop is not the one the first results came from, so you must test **all 7 levels**, the old three included, on your machine. Otherwise the speed rows can't be compared. Use a `--device` name that says which laptop it is.

Close Chrome and other heavy apps first, and keep the laptop plugged in.

```powershell
# speed + accuracy + perplexity, 8 threads
python C:\quant\quant_eval.py --repo C:\team-repo --models C:\quant\models --bin C:\quant\llama-bin --threads 8 --device laptop2-cpu --ppl

# speed only, 2 threads (phone-class stand-in)
python C:\quant\quant_eval.py --repo C:\team-repo --models C:\quant\models --bin C:\quant\llama-bin --threads 2 --device laptop2-cpu --skip-accuracy
```

If your laptop has fewer than 8 CPU cores, use its core count instead of 8, and note the thread count in the report.

What to check: F16, Q8_0 and Q4_K_M accuracy should land close to 89.67%, 90.00% and 87.33%. Accuracy doesn't depend on the machine, so if yours is far off, stop and tell the team.

## Task 3: Calibrated versions (only if time is left, about 30–45 minutes)

Calibration lets the quantizer see real example text, so it can protect the weights that matter most. **Use training text only, never `eval.jsonl`.** Calibrating on the test questions would be cheating.

```powershell
cd C:\quant
python -c "import json; rows=[json.loads(l) for l in open(r'C:\team-repo\data\train_full.jsonl',encoding='utf-8')][:3000]; open(r'C:\quant\calib.txt','w',encoding='utf-8').write('\n\n'.join(r['prompt']+' '+r['target'] for r in rows))"

C:\quant\llama-bin\llama-imatrix.exe -m C:\quant\models\edge_pipeline-F16.gguf -f C:\quant\calib.txt -o C:\quant\imatrix.gguf -t 8 -c 512

cd C:\quant\models
foreach ($q in "Q4_K_M","Q3_K_M") { C:\quant\llama-bin\llama-quantize.exe --imatrix C:\quant\imatrix.gguf edge_pipeline-F16.gguf "edge_pipeline-${q}_imat.gguf" $q }

python C:\quant\quant_eval.py --repo C:\team-repo --models C:\quant\models --bin C:\quant\llama-bin --threads 8 --device laptop2-cpu --ppl --only Q4_K_M_imat,Q3_K_M_imat
python C:\quant\quant_eval.py --repo C:\team-repo --models C:\quant\models --bin C:\quant\llama-bin --threads 2 --device laptop2-cpu --skip-accuracy --only Q4_K_M_imat,Q3_K_M_imat
```

If `llama-imatrix` complains about the `-o` file name, try `-o C:\quant\imatrix.dat` and use that path in `--imatrix`.

## What you hand over

| What | To |
|---|---|
| New rows in `results\results.csv` (the script appends them) | E, for the charts |
| New files in `predictions\` | C, for error analysis |
| The final printed table from each run | Whoever writes the quantization report |

Push the repo when you're done. Don't delete or edit the old rows in `results.csv`; the `device` column tells them apart.

## Rules (also for any AI helping you)

- Never change `config.py`, `eval.jsonl` or the prompt format.
- Speed tests always run on CPU (`-ngl 0`, which the script does).
- Every number in the report comes from `results.csv`, never typed in by hand.
- With 300 test questions, differences of 2–3 points are within random noise. Don't call those an improvement or a loss without saying so.
