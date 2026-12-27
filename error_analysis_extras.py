"""Extra error analysis (Project 15, Person F).

Run from the repo root, after error_analysis_report.py:
    python error_analysis_extras.py

Reads  results/error_analysis/all_predictions.csv
Writes results/error_analysis/snap_to_label.csv
       results/error_analysis/label_audit_always_wrong.csv

1. Snap test: when a model's answer is not one of the 77 labels, replace it with
   the closest label by spelling (difflib) and score again. Shows how much a
   simple clean-up after the model would recover. No model needed.
2. Label audit: the 22 test queries that every usable model gets wrong, each
   with a reviewer's verdict on whether the dataset's label looks right.
   The verdicts are a first pass and should be checked by the team.
"""
import difflib
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from config import normalize  # noqa: E402

OUT = ROOT / "results" / "error_analysis"
ORDER = ["F16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q4_K_M_imat",
         "Q3_K_M", "Q3_K_M_imat", "Q2_K", "Q2_K_imat"]

# A = dataset label looks wrong, the model's answer is reasonable
# B = the query honestly fits both labels
# C = the model is wrong
AUDIT = {
    20: ("B", "'missing my card' can mean lost, or never arrived"),
    24: ("A", "an online card purchase fee is a card payment fee, not a transfer fee"),
    38: ("B", "freezing a card fits both compromised and lost/stolen"),
    59: ("B", "money sent yesterday and not there: pending, or not received"),
    74: ("A", "'my payment is still pending' reads as a card payment, as the model said"),
    78: ("A", "charges I didn't make are card payments; nothing says cash withdrawal"),
    83: ("C", "not running out of money while travelling is automatic top up"),
    107: ("B", "'transfer hasn't been made' fits failed and not received"),
    109: ("B", "a pending second charge fits pending payment and charged twice"),
    116: ("C", "the model invented a label, 'card limits'"),
    125: ("C", "'transfer will not go through' is a failed transfer"),
    152: ("B", "'unable to do a transfer' fits declined and failed"),
    197: ("A", "the query asks about ATM fees abroad, not the exchange rate"),
    203: ("C", "the model invented a label, 'transfer failed'"),
    207: ("B", "'can I use any card' fits both card-type labels"),
    233: ("B", "fits why-verify and unable-to-verify"),
    238: ("A", "asks about the charge for a new card; nothing about contactless"),
    241: ("C", "'funds verified' is verify source of funds"),
    267: ("B", "a partly declined withdrawal fits both labels"),
    270: ("C", "someone else adding money is closest to receiving money; label and answer both doubtful"),
    274: ("B", "a top up that won't load fits pending and failed"),
    298: ("A", "buying something with a card that gets declined is a declined card payment"),
}


def main():
    d = pd.read_csv(OUT / "all_predictions.csv")
    truth = d["true"].map(normalize)
    labels = sorted(set(truth))

    def snap(p):
        p = normalize(str(p))
        return p if p in labels else difflib.get_close_matches(p, labels, n=1, cutoff=0.0)[0]

    rows = []
    for v in [v for v in ORDER if v in d.columns]:
        pred = d[v].astype(str).map(normalize)
        invalid = ~pred.isin(labels)
        snapped = d[v].map(snap)
        rows.append({
            "variant": v,
            "accuracy_%": round((pred == truth).mean() * 100, 2),
            "not_a_label": int(invalid.sum()),
            "fixed_by_snap": int(((snapped == truth) & invalid).sum()),
            "accuracy_after_snap_%": round((snapped == truth).mean() * 100, 2),
        })
    snap_df = pd.DataFrame(rows)
    snap_df.to_csv(OUT / "snap_to_label.csv", index=False)
    print(snap_df.to_string(index=False))

    usable = ["F16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q4_K_M_imat", "Q3_K_M_imat"]
    wrong_all = d[~d[[f"{v}_ok" for v in usable]].any(axis=1)]
    audit = wrong_all[["id", "query", "true", "F16"]].copy()
    audit["verdict"] = audit["id"].map(lambda i: AUDIT.get(i, ("?", "not reviewed"))[0])
    audit["reason"] = audit["id"].map(lambda i: AUDIT.get(i, ("?", "not reviewed"))[1])
    audit.to_csv(OUT / "label_audit_always_wrong.csv", index=False)
    counts = audit["verdict"].value_counts().to_dict()
    print(f"\n{len(audit)} queries wrong in every usable variant:", counts)
    a = counts.get("A", 0)
    f16 = d["F16_ok"].sum()
    print(f"If the {a} 'A' labels were corrected, F16 would score "
          f"{f16}/{len(d)} -> {f16 + a}/{len(d)} ({(f16 + a) / len(d) * 100:.2f}%)")


if __name__ == "__main__":
    main()
