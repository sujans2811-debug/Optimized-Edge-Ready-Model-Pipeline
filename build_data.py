"""Build the BANKING77 files. Run ONCE, commit the output, never rebuild eval.jsonl."""
import json, pathlib, sys
import pandas as pd
from config import build_prompt, build_target

SEED, N_TRAIN, N_EVAL = 42, 4000, 300
URL = "https://raw.githubusercontent.com/PolyAI-LDN/task-specific-datasets/master/banking_data/{}.csv"
OUT = pathlib.Path("data")

if (OUT / "eval.jsonl").exists():
    sys.exit("data/eval.jsonl already exists and is locked. Nothing rebuilt.")
OUT.mkdir(exist_ok=True)

train, test = pd.read_csv(URL.format("train")), pd.read_csv(URL.format("test"))
key = lambda s: s.str.lower().str.split().str.join(" ")
test = test[~key(test.text).isin(set(key(train.text)))]   # no leakage

def stratified(df, n):
    """n rows, spread across intents in proportion to their size."""
    exact = df.category.value_counts().sort_index() * n / len(df)
    take = exact.astype(int)
    extra = (exact - take).sample(frac=1, random_state=SEED).sort_values(ascending=False, kind="stable")
    take[extra.index[: n - take.sum()]] += 1
    parts = [df[df.category == c].sample(k, random_state=SEED) for c, k in take.items()]
    return pd.concat(parts).sample(frac=1, random_state=SEED)

def write(df, name):
    with open(OUT / name, "w", encoding="utf-8", newline="\n") as f:
        for text, label in zip(df.text, df.category):
            row = {"prompt": build_prompt(text.strip()), "target": build_target(label)}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(name, len(df), "rows,", df.category.nunique(), "intents")

write(stratified(train, N_TRAIN), "train.jsonl")
write(train.sample(frac=1, random_state=SEED), "train_full.jsonl")
ev = stratified(test, N_EVAL)
write(ev, "eval.jsonl")
write(test, "test_full.jsonl")        # error analysis only

with open(OUT / "perplexity.txt", "w", encoding="utf-8", newline="\n") as f:
    for line in open(OUT / "eval.jsonl", encoding="utf-8"):
        r = json.loads(line)
        f.write(f"{r['prompt']} {r['target']}\n\n")
