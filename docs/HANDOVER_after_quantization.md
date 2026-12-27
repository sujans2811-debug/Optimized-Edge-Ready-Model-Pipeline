# Hand-over after quantization (Project 15)

> Paste this file and `PROJECT_CONTEXT.md` into your AI assistant before asking it for help.

## What is finished
- Fine-tuning (final model 92.00% on GPU) and the LoRA rank experiment (rank 8 / 16 / 64).
- Quantization of the fine-tuned model to 7 plain levels (F16 to Q2_K) and 3 calibrated levels (imatrix), each tested on CPU for size, speed, accuracy and perplexity.
- Reports: `reports/` (fine-tuning, LoRA rank experiment, quantization, extended quantization).

## What is in this update
| Path | What it is |
|---|---|
| `results/results.csv` | All quantization rows from both laptops (45 rows) |
| `predictions/laptop2/` | Answers of all 10 quantized variants to the 300 test queries |
| `data/calib.txt` | Text used to calibrate (training data only) |
| `reports/Extended quantization report.docx` | All 10 levels, calibration, 2-bit failure, edge devices |

## Key results (laptop 2, 8 threads)
| Variant | Size | Accuracy |
|---|---|---|
| F16 | 3,447 MB | 89.67% |
| Q5_K_M | 1,258 MB | 90.33% |
| Q4_K_M | 1,107 MB | 87.00% |
| Q4_K_M calibrated | 1,107 MB | 88.00% |
| Q3_K_M | 940 MB | 71.00% |
| Q3_K_M calibrated | 940 MB | 86.67% |
| Q2_K | 778 MB | 0.00% |
| Q2_K calibrated | 778 MB | 57.33% |

## Person C: error analysis
- Use `predictions/laptop2/*.jsonl` with `error_analysis.py` and `config.py`.
- Useful questions: which intents does each level get wrong first? Which of F16's correct answers does plain Q3_K_M lose, and does calibration recover the same ones? Plain Q2_K gives no labels at all (it rewrites the question), so compare Q2_K calibrated instead.

## Person E: demo, charts, report
- Charts from `results/results.csv`: use `laptop2-cpu` rows for accuracy and perplexity, `laptop2-cpu-final` rows for speed. Do not mix rows from different `device` values in one speed chart.
- Demo model: `edge_pipeline-Q4_K_M.gguf`, or the calibrated `edge_pipeline-Q4_K_M_imat.gguf` (same size, slightly more accurate), shared through Google Drive.
- Optional: run `llama-bench` on a Raspberry Pi or Android phone and add the row with its own `device` name.

## Rules
- Do not change `config.py`, `data/eval.jsonl` or the prompt format.
- Speed is always measured on CPU (`-ngl 0`).
- Every number in a report comes from the CSV files, never typed in by hand.
