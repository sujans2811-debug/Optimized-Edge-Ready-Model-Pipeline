# Data and scoring (Project 15)

Unzip into the repo root and commit everything, including data/.
Needs: pip install pandas matplotlib

| File | What it is | Who uses it |
|---|---|---|
| config.py | Shared prompt, answer format and scoring code. Import it, never retype it | Everyone |
| data/train.jsonl | 4,000 training examples (first run) | A, B |
| data/train_full.jsonl | 10,003 training examples (final model) | A, B |
| data/eval.jsonl | 300 fixed test examples. LOCKED, do not edit | A, B, D |
| data/eval.sha256 | Checksum that detects changes to eval.jsonl | Everyone |
| data/test_full.jsonl | 3,073 test examples, for error analysis only | C, D |
| data/perplexity.txt | Text for llama-perplexity | D |
| build_data.py | How the data was built. Already run, no need to rerun | Reference |
| lock_eval.py | Run "python lock_eval.py check" to verify eval.jsonl | Everyone |
| test_score.py | 10 tests of the scoring code | Reference |
| error_analysis.py | Finds confused intents and compares model variants | C |

## For D
For each model variant, save predictions/<variant>.jsonl with one
{"prompt": ..., "target": ..., "prediction": ...} per line.
Do this for eval.jsonl and, if time allows, test_full.jsonl (keep in a separate folder).

## Open issue (needs team agreement)
normalize() marks a correct answer wrong if the output starts with a blank line
(for example after an empty <think></think> block). Proposed fix: add .strip()
before .split("\n")[0].
