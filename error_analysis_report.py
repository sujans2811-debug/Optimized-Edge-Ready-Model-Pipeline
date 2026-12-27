"""Error analysis across all quantized variants (Project 15).

Run from the repo root:
    python error_analysis_report.py

Reads  predictions/laptop2/*.jsonl, results/results.csv, data/eval.jsonl (read only)
Writes results/error_analysis/ (CSV tables, summary.md) and figures/error_analysis/
Scoring comes from config.normalize(), the same as the rest of the project.
"""
import argparse
import json
import re
import sys
from collections import Counter
from itertools import combinations
from math import comb
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from config import normalize  # noqa: E402

ORDER = ["F16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q4_K_M_imat",
         "Q3_K_M", "Q3_K_M_imat", "Q2_K", "Q2_K_imat"]
CALIB_PAIRS = [("Q4_K_M", "Q4_K_M_imat"), ("Q3_K_M", "Q3_K_M_imat"), ("Q2_K", "Q2_K_imat")]
NOT_LABEL = "(not a label)"

INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e6e6e6"
BLUE, ORANGE = "#257de0", "#f47230"
BLUES = LinearSegmentedColormap.from_list(
    "blues", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def query_of(prompt):
    m = re.search(r"Query: (.*)\nIntent:\s*$", prompt, re.S)
    return m.group(1) if m else prompt


def mcnemar_p(b, c):
    """Exact two-sided McNemar test on the two discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def load(pred_dir, eval_path, calib_path):
    preds = {v: read_jsonl(pred_dir / f"{v}.jsonl") for v in ORDER if (pred_dir / f"{v}.jsonl").exists()}
    missing = [v for v in ORDER if v not in preds]
    if "F16" not in preds:
        sys.exit(f"Need {pred_dir / 'F16.jsonl'} (one JSON per line: prompt, target, prediction).")
    if missing:
        print("WARNING: no predictions for", ", ".join(missing), "- they are left out.")

    ref = [(r["prompt"], r["target"]) for r in preds["F16"]]
    for v, rows in preds.items():
        if [(r["prompt"], r["target"]) for r in rows] != ref:
            sys.exit(f"{v}.jsonl does not list the same queries in the same order as F16.jsonl")
    if eval_path.exists():
        if [(r["prompt"], r["target"]) for r in read_jsonl(eval_path)] != ref:
            sys.exit(f"Predictions do not match {eval_path}")
        print(f"Checked: predictions match {eval_path.name} ({len(ref)} queries)")
    else:
        print(f"WARNING: {eval_path} not found - predictions not checked against the locked set.")

    labels = {normalize(t) for _, t in ref}
    if calib_path.exists():
        text = calib_path.read_text(encoding="utf-8")
        labels |= {normalize(x) for x in re.findall(r"^Intent: (.*)$", text, re.M)}
    if len(labels) != 77:
        print(f"WARNING: found {len(labels)} labels, expected 77. "
              "Some valid answers may be counted as 'not a label'.")

    df = pd.DataFrame({
        "id": range(1, len(ref) + 1),
        "query": [query_of(p) for p, _ in ref],
        "true": [normalize(t) for _, t in ref],
    })
    raw = {}
    for v, rows in preds.items():
        raw[v] = [r["prediction"] for r in rows]
        norm = [normalize(p) for p in raw[v]]
        df[v] = [p if p in labels else NOT_LABEL for p in norm]
        df[v + "_ok"] = [p == t for p, t in zip(norm, df["true"])]
    return df, list(preds), sorted(labels), raw


def check_against_results(df, variants, results_csv):
    if not results_csv.exists():
        print("WARNING: results.csv not found - accuracies not cross-checked.")
        return
    res = pd.read_csv(results_csv)
    res = res[(res.device == "laptop2-cpu") & res.accuracy.notna()]
    bad = []
    for v in variants:
        row = res[res.variant == v]
        if len(row) and abs(row.accuracy.iloc[-1] - df[v + "_ok"].mean()) > 0.0001:
            bad.append(f"{v}: results.csv {row.accuracy.iloc[-1]:.4f}, predictions {df[v + '_ok'].mean():.4f}")
    checked = sum((res.variant == v).any() for v in variants)
    print("MISMATCH with results.csv:\n  " + "\n  ".join(bad) if bad
          else f"Checked: accuracy of {checked} variants matches results.csv")


def md_table(frame):
    cols = list(frame.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(x) for x in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines)


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)


def save(fig, path):
    fig.savefig(path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def heatmap(matrix, xlabels, ylabels, path, title, size, annotate=True, font=8):
    fig, ax = plt.subplots(figsize=size)
    vmax = max(matrix.max(), 1)
    ax.imshow(matrix, cmap=BLUES, vmin=0, vmax=vmax, aspect="auto")
    ax.set_xticks(range(len(xlabels)), xlabels, rotation=90, fontsize=font)
    ax.set_yticks(range(len(ylabels)), ylabels, fontsize=font)
    ax.set_title(title, color=INK, loc="left", fontsize=11, pad=10)
    if annotate:
        for i, j in zip(*np.nonzero(matrix)):
            ax.text(j, i, f"{int(matrix[i, j])}", ha="center", va="center", fontsize=font,
                    color="white" if matrix[i, j] > 0.55 * vmax else INK)
    style(ax)
    save(fig, path)


def confusion(df, v, labels):
    m = pd.crosstab(df["true"], df[v])
    return m.reindex(index=labels, columns=labels + [NOT_LABEL], fill_value=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred-dir", type=Path, default=ROOT / "predictions" / "laptop2")
    ap.add_argument("--eval", type=Path, default=ROOT / "data" / "eval.jsonl")
    ap.add_argument("--calib", type=Path, default=ROOT / "data" / "calib.txt")
    ap.add_argument("--results", type=Path, default=ROOT / "results" / "results.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "error_analysis")
    ap.add_argument("--figs", type=Path, default=ROOT / "figures" / "error_analysis")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "confusion").mkdir(exist_ok=True)
    a.figs.mkdir(parents=True, exist_ok=True)

    df, variants, labels, raw = load(a.pred_dir, a.eval, a.calib)
    check_against_results(df, variants, a.results)
    n = len(df)

    def write(frame, name, index=False):
        frame.to_csv(a.out / name, index=index, encoding="utf-8-sig")

    # ---- 1. Overview per variant
    rows = []
    for v in variants:
        ok = df[v + "_ok"]
        lost = int((df.F16_ok & ~ok).sum())
        gained = int((~df.F16_ok & ok).sum())
        rows.append({"variant": v, "correct": int(ok.sum()), "accuracy_%": round(100 * ok.mean(), 2),
                     "wrong_label": int((~ok & (df[v] != NOT_LABEL)).sum()),
                     "not_a_label": int((df[v] == NOT_LABEL).sum()),
                     "lost_vs_F16": lost, "gained_vs_F16": gained,
                     "mcnemar_p": float(f"{mcnemar_p(lost, gained):.3g}")})
    overview = pd.DataFrame(rows)
    write(overview, "overview.csv")

    # Every query with every answer (raw text), for manual inspection
    wide = df[["id", "query", "true"]].copy()
    for v in variants:
        wide[v] = raw[v]
        wide[v + "_ok"] = df[v + "_ok"]
    write(wide, "all_predictions.csv")

    # ---- 2. Per-intent accuracy
    per = df.groupby("true")[[v + "_ok" for v in variants]].mean().mul(100).round(1)
    per.columns = variants
    per.insert(0, "n_queries", df.groupby("true").size())
    write(per.rename_axis("intent").reset_index(), "per_intent_accuracy.csv")

    # ---- 3. Confusion matrices and confused pairs
    pair_rows = []
    for v in variants:
        write(confusion(df, v, labels), f"confusion/confusion_{v}.csv", index=True)
        wrong = df[~df[v + "_ok"]]
        for (t, p), c in Counter(zip(wrong["true"], wrong[v])).most_common():
            pair_rows.append({"variant": v, "true_intent": t, "predicted": p, "count": c,
                              "share_of_true_intent_%": round(100 * c / (df["true"] == t).sum(), 1)})
    pairs = pd.DataFrame(pair_rows)
    write(pairs, "confused_pairs_by_variant.csv")

    # Variants that still do the task reasonably well (used to judge which intents are hard)
    usable = [v for v in variants if df[v + "_ok"].mean() >= 0.80]

    # Unordered pairs pooled over the usable variants
    pooled = Counter()
    where = {}
    for v in usable:
        for t, p in zip(df.loc[~df[v + "_ok"], "true"], df.loc[~df[v + "_ok"], v]):
            if p != NOT_LABEL:
                key = tuple(sorted((t, p)))
                pooled[key] += 1
                where.setdefault(key, set()).add(v)

    def words(s):
        return set(s.replace("?", "").split()) - {"my", "a", "the", "by", "or", "of", "not", "for"}

    hard_pairs = pd.DataFrame([
        {"intent_a": x, "intent_b": y, "errors_pooled": c, "variants_affected": len(where[(x, y)]),
         "errors_per_variant": round(c / len(usable), 2),
         "shared_words": " ".join(sorted(words(x) & words(y))),
         "name_similarity": round(len(words(x) & words(y)) / len(words(x) | words(y)), 2)}
        for (x, y), c in pooled.most_common()])
    write(hard_pairs, "confused_pairs_pooled.csv")

    similar = [(x, y) for x, y in combinations(labels, 2)
               if len(words(x) & words(y)) / len(words(x) | words(y)) >= 0.5]
    write(pd.DataFrame([{"intent_a": x, "intent_b": y, "errors_pooled": pooled[tuple(sorted((x, y)))]}
                        for x, y in similar]).sort_values("errors_pooled", ascending=False),
          "similar_sounding_pairs.csv")

    difficult = df.groupby("true").size().to_frame("n_queries")
    difficult["accuracy_%_usable_variants"] = (
        df.assign(x=df[[v + "_ok" for v in usable]].mean(axis=1)).groupby("true").x.mean() * 100).round(1)
    difficult["most_confused_with"] = [
        Counter(p for v in usable for p in df.loc[(df["true"] == t) & ~df[v + "_ok"], v]).most_common(1)
        for t in difficult.index]
    difficult["most_confused_with"] = [c[0][0] if c else "" for c in difficult.most_confused_with]
    difficult = difficult.sort_values(["accuracy_%_usable_variants", "n_queries"], ascending=[True, False])
    write(difficult.rename_axis("intent").reset_index(), "difficult_intents.csv")

    # ---- 4. F16 vs Q4_K_M
    base_cols = ["id", "query", "true"]

    def answers(mask, x, y):
        out = df.loc[mask, base_cols].copy()
        for v in (x, y):
            out[v + "_answer"] = [raw[v][i] for i in out.index]
        return out

    if "Q4_K_M" in variants:
        write(answers(df.F16_ok & ~df.Q4_K_M_ok, "F16", "Q4_K_M"), "f16_right_q4_wrong.csv")
        write(answers(~df.F16_ok & df.Q4_K_M_ok, "F16", "Q4_K_M"), "q4_right_f16_wrong.csv")

    # ---- 5. Calibration
    cal_rows = []
    for plain, imat in CALIB_PAIRS:
        if plain not in variants or imat not in variants:
            continue
        fixed = ~df[plain + "_ok"] & df[imat + "_ok"]
        broke = df[plain + "_ok"] & ~df[imat + "_ok"]
        lost = df.F16_ok & ~df[plain + "_ok"]
        cal_rows.append({"level": plain,
                         "plain_%": round(100 * df[plain + "_ok"].mean(), 2),
                         "calibrated_%": round(100 * df[imat + "_ok"].mean(), 2),
                         "fixed": int(fixed.sum()), "broken": int(broke.sum()),
                         "net": int(fixed.sum() - broke.sum()),
                         "F16_answers_lost_by_plain": int(lost.sum()),
                         "of_those_recovered": int((lost & df[imat + "_ok"]).sum()),
                         "mcnemar_p": float(f"{mcnemar_p(int(broke.sum()), int(fixed.sum())):.3g}")})
        out = answers(fixed | broke, plain, imat)
        out["effect"] = np.where(fixed[out.index], "fixed", "broken")
        write(out, f"calibration_changes_{plain}.csv")
    calib = pd.DataFrame(cal_rows)
    write(calib, "calibration_effect.csv")

    # ---- 6. Queries that every usable variant gets wrong (model limits or doubtful labels)
    all_wrong = ~df[[v + "_ok" for v in usable]].any(axis=1)
    out = df.loc[all_wrong, base_cols].copy()
    out["F16_answer"] = [raw["F16"][i] for i in out.index]
    write(out, "wrong_in_all_usable_variants.csv")

    # ---- Figures
    # Accuracy and error type per variant (stacked bar)
    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    y = np.arange(len(variants))
    left = np.zeros(len(variants))
    for col, color, name in [("correct", BLUE, "Correct"), ("wrong_label", ORANGE, "Wrong intent"),
                             ("not_a_label", "#b4b4b4", "Not a label")]:
        vals = overview[col].to_numpy()
        ax.barh(y, vals, left=left, color=color, height=0.65, edgecolor="white", linewidth=1.5, label=name)
        left += vals
    for i, r in overview.iterrows():
        ax.text(n + 4, i, f"{r['accuracy_%']:.1f}%", va="center", fontsize=9, color=INK)
    ax.set_yticks(y, variants)
    ax.invert_yaxis()
    ax.set_xlim(0, n + 30)
    ax.set_xlabel(f"Queries (of {n})", color=MUTED)
    ax.set_title("What each variant answered (% = accuracy)", loc="left", color=INK)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.45, -0.13))
    style(ax)
    save(fig, a.figs / "answers_by_variant.png")

    # Calibration, plain vs calibrated
    if len(calib):
        fig, ax = plt.subplots(figsize=(7, 4))
        x = np.arange(len(calib))
        for off, col, color, name in [(-0.2, "plain_%", BLUE, "Plain"), (0.2, "calibrated_%", ORANGE, "Calibrated")]:
            bars = ax.bar(x + off, calib[col], width=0.38, color=color, label=name)
            ax.bar_label(bars, fmt="%.1f%%", fontsize=9, color=INK, padding=2)
        ax.set_xticks(x, calib.level)
        ax.set_ylim(0, 105)
        ax.set_ylabel("Accuracy (%)", color=MUTED)
        ax.set_title("Effect of calibration (imatrix)", loc="left", color=INK)
        ax.legend(frameon=False, ncols=2, loc="upper right")
        style(ax)
        save(fig, a.figs / "calibration_effect.png")

    # Top confused pairs
    top = hard_pairs.head(12)
    if len(top):
        fig, ax = plt.subplots(figsize=(9, 5.5))
        names = [f"{r.intent_a}  ↔  {r.intent_b}" for r in top.itertuples()]
        bars = ax.barh(range(len(top)), top.errors_per_variant, color=BLUE, height=0.65)
        ax.bar_label(bars, fmt="%.1f", padding=3, fontsize=9, color=INK)
        ax.set_yticks(range(len(top)), names, fontsize=9)
        ax.invert_yaxis()
        ax.set_xlabel(f"Average errors per variant ({len(usable)} variants with ≥80% accuracy)", color=MUTED)
        ax.set_title("Most confused intent pairs", loc="left", color=INK)
        style(ax)
        save(fig, a.figs / "top_confused_pairs.png")

    # Focused and full confusion matrices
    for v in ["F16", "Q4_K_M", "Q4_K_M_imat", "Q3_K_M", "Q3_K_M_imat"]:
        if v not in variants:
            continue
        m = confusion(df, v, labels)
        errs = pairs[(pairs.variant == v) & (pairs.predicted != NOT_LABEL)].head(12)
        focus = sorted(set(errs.true_intent) | set(errs.predicted))
        if focus:
            sub = m.loc[focus, focus]
            heatmap(sub.to_numpy(), focus, focus, a.figs / f"confusion_focus_{v}.png",
                    f"{v}: most confused intents (rows = true, columns = predicted)", (10, 9))
        heatmap(m.to_numpy(), labels + [NOT_LABEL], labels, a.figs / f"confusion_full_{v}.png",
                f"{v}: all 77 intents (rows = true, columns = predicted)", (17, 16),
                annotate=False, font=6)

    # Errors per intent across variants (intents most hurt first)
    errors = df.groupby("true")[[v + "_ok" for v in variants]].agg(lambda s: int((~s).sum()))
    errors.columns = variants
    shown = [v for v in variants if v != "Q2_K"]
    worst = errors[shown].sum(axis=1).sort_values(ascending=False).head(20).index
    sizes = df.groupby("true").size()
    heatmap(errors.loc[worst, shown].to_numpy(), shown, [f"{t} (n={sizes[t]})" for t in worst],
            a.figs / "errors_per_intent_by_variant.png",
            "Wrong answers per intent: 20 worst (plain Q2_K left out)", (8, 8))

    # First plain level at which an intent that F16 gets fully right starts failing
    plain = [v for v in ["Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q3_K_M"] if v in variants]
    first = [{"intent": t, "n_queries": int(sizes[t]),
              "first_failing_level": next((v for v in plain if errors.loc[t, v] > 0), "none down to Q3_K_M")}
             for t in errors.index[errors.F16 == 0]]
    write(pd.DataFrame(first), "first_failing_level.csv")

    # ---- Summary
    parts = ["# Error analysis summary", "",
             f"{n} test queries, {len(labels)} intents, {int(sizes.min())}-{int(sizes.max())} queries per intent. "
             "A single query moves one intent's accuracy a lot, so read per-intent figures as pointers, "
             "not measurements.", "",
             "## Variants", "", md_table(overview), "",
             "## Calibration", "", md_table(calib), "",
             "## Most confused pairs (variants with at least 80% accuracy)", "",
             md_table(hard_pairs.head(10)[["intent_a", "intent_b", "errors_per_variant", "variants_affected"]]), "",
             "## Hardest intents", "",
             md_table(difficult.head(10).rename_axis("intent").reset_index()), "",
             f"{int(all_wrong.sum())} queries are wrong in all of: {', '.join(usable)}. "
             "See wrong_in_all_usable_variants.csv; check whether their labels are reasonable."]
    (a.out / "summary.md").write_text("\n".join(parts) + "\n", encoding="utf-8")

    print(overview.to_string(index=False))
    print()
    print(calib.to_string(index=False))
    print(f"\nTables: {a.out}\nFigures: {a.figs}")


if __name__ == "__main__":
    main()
