"""Input: predictions/<variant>.jsonl, one {"prompt","target","prediction"} per line.
Usage: python error_analysis.py predictions/F16.jsonl predictions/Q8_0.jsonl ...
The first file is the reference (use F16)."""
import json, pathlib, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from config import normalize

pathlib.Path("results").mkdir(exist_ok=True)
pathlib.Path("figures").mkdir(exist_ok=True)

def load(path):
    df = pd.DataFrame([json.loads(l) for l in open(path, encoding="utf-8")])
    df["true"] = df.target.map(normalize)
    df["pred"] = df.prediction.map(normalize)
    df["ok"] = df.true == df.pred
    return df

runs = {pathlib.Path(p).stem: load(p) for p in sys.argv[1:]}
ref_name, ref = next(iter(runs.items()))
labels = sorted(set(ref.true))
per_intent, summary = {}, []

for name, df in runs.items():
    assert sorted(df.prompt) == sorted(ref.prompt), f"{name}: different examples from {ref_name}"
    df.loc[~df.pred.isin(labels), "pred"] = "(invalid)"
    per_intent[name] = df.groupby("true").ok.mean()
    merged = ref[["prompt", "ok"]].merge(df[["prompt", "ok"]], on="prompt", suffixes=("_ref", ""))
    summary.append({"variant": name, "n": len(df), "accuracy": df.ok.mean(),
                    "invalid_outputs": int((df.pred == "(invalid)").sum()),
                    "lost_vs_ref": int((merged.ok_ref & ~merged.ok).sum()),
                    "gained_vs_ref": int((~merged.ok_ref & merged.ok).sum())})
    wrong = df[~df.ok]
    pairs = wrong.groupby(["true", "pred"]).size().sort_values(ascending=False)
    pairs.head(10).rename("count").to_csv(f"results/top_confusions_{name}.csv")

    cm = pd.crosstab(df.true, df.pred).reindex(index=labels, columns=labels + ["(invalid)"], fill_value=0)
    cm.to_csv(f"results/confusion_{name}.csv")
    if len(pairs):   # plot only the 10 most-confused intents, so labels stay readable
        worst = wrong.true.value_counts().head(10).index
        cols = list(dict.fromkeys(list(worst) + list(wrong[wrong.true.isin(worst)].pred)))
        sub = cm.loc[worst, cols]
        fig, ax = plt.subplots(figsize=(max(8, .4 * len(cols)), 7))
        ax.imshow(sub.values, cmap="Greys")
        ax.set_xticks(range(len(cols)), cols, rotation=90)
        ax.set_yticks(range(len(worst)), worst)
        ax.set_xlabel("Predicted intent"); ax.set_ylabel("True intent")
        for i in range(sub.shape[0]):
            for j in range(sub.shape[1]):
                v = sub.iat[i, j]
                if v:
                    ax.text(j, i, v, ha="center", va="center", color="white" if v > sub.values.max() / 2 else "black")
        fig.tight_layout(); fig.savefig(f"figures/confusion_{name}.png", dpi=200); plt.close(fig)

table = pd.DataFrame(per_intent)
for name in list(runs)[1:]:
    table[f"delta_{name}"] = table[name] - table[ref_name]
table.to_csv("results/per_intent_accuracy.csv")
pd.DataFrame(summary).to_csv("results/error_summary.csv", index=False)
print(pd.DataFrame(summary).to_string(index=False))
