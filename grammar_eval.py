"""Constrained-output test (Project 15, Person F).

Runs the locked 300-query test with a llama.cpp grammar that only lets the
model write one of the 77 intent labels, so "not a label" answers become
impossible. Compares with the normal (unconstrained) answers from
predictions/laptop2/.

Run from the repo root, one or more models at a time:
    python grammar_eval.py --bin C:\\quant\\llama-bin --threads 8 ^
        --models C:\\Project15_handover\\models\\edge_pipeline-Q4_K_M_imat.gguf ^
                 C:\\Project15_handover\\models\\edge_pipeline-Q3_K_M_imat.gguf ^
                 C:\\Project15_handover\\models\\edge_pipeline-Q2_K_imat.gguf
Add --limit 10 for a quick check first.

Add --no-grammar to run the same test without the grammar on this computer
(answers can differ slightly between computers, so compare like with like).

Writes predictions/grammar/ (or predictions/plain_local/)<variant>.jsonl and appends results/error_analysis/grammar_results.csv
"""
import argparse
import csv
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from config import normalize, score  # noqa: E402


def variant_name(path):
    return Path(path).stem.replace("edge_pipeline-", "")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def exe(bin_dir, name):
    p = Path(bin_dir) / (name + (".exe" if os.name == "nt" else ""))
    if not p.exists():
        sys.exit(f"Cannot find {p}")
    return str(p)


def start_server(bin_dir, model, threads, port):
    p = subprocess.Popen(
        [exe(bin_dir, "llama-server"), "-m", str(model), "-c", "1024", "-ngl", "0",
         "-t", str(threads), "--host", "127.0.0.1", "--port", str(port), "--jinja"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        if p.poll() is not None:
            sys.exit(f"llama-server exited early on {model}")
        try:
            if requests.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                return p
        except requests.RequestException:
            pass
        time.sleep(1)
    p.terminate()
    sys.exit(f"llama-server did not start for {model}")


def ask(port, prompt, grammar):
    body = {"messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0, "max_tokens": 16,
            "chat_template_kwargs": {"enable_thinking": False},
            "cache_prompt": False}
    if grammar:
        body["grammar"] = grammar
    r = requests.post(f"http://127.0.0.1:{port}/v1/chat/completions", json=body, timeout=600)
    r.raise_for_status()
    return r.json()["choices"][0]["message"].get("content") or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--bin", required=True, help="folder with llama-server")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-grammar", action="store_true",
                    help="plain run on this computer (same settings, no grammar), for a fair comparison")
    args = ap.parse_args()

    rows = [json.loads(l) for l in (ROOT / "data" / "eval.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    labels = sorted({r["target"] for r in rows})
    if len(labels) != 77:
        sys.exit(f"Expected 77 labels in eval.jsonl, found {len(labels)}")
    grammar = "root ::= " + " | ".join(json.dumps(l) for l in labels) + "\n"
    if args.no_grammar:
        grammar = None
    mode = "plain_local" if args.no_grammar else "grammar"
    if args.limit:
        rows = rows[:args.limit]
    targets = [r["target"] for r in rows]

    out_csv = ROOT / "results" / "error_analysis" / "grammar_results.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    new_file = not out_csv.exists()
    pred_dir = ROOT / "predictions" / mode
    pred_dir.mkdir(parents=True, exist_ok=True)

    for model in args.models:
        v = variant_name(model)
        print(f"\n== {v}")
        port = free_port()
        srv = start_server(args.bin, model, args.threads, port)
        preds, t0 = [], time.perf_counter()
        try:
            for i, r in enumerate(rows, 1):
                preds.append(ask(port, r["prompt"], grammar))
                if i == 1 and grammar and normalize(preds[0]) not in {normalize(l) for l in labels}:
                    sys.exit(f"First answer {preds[0]!r} is not a label: the grammar was not applied. "
                             "Update llama.cpp and try again.")
                if i % 25 == 0 or i == len(rows):
                    print(f"  {i}/{len(rows)}")
        finally:
            srv.terminate()
            try:
                srv.wait(timeout=10)
            except subprocess.TimeoutExpired:
                srv.kill()
        secs = (time.perf_counter() - t0) / len(rows)
        acc = score(preds, targets)

        plain_acc, plain_bad = None, None
        plain_path = ROOT / "predictions" / "laptop2" / f"{v}.jsonl"
        if plain_path.exists() and not args.limit:
            plain = [json.loads(l)["prediction"] for l in plain_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            plain_acc = score(plain, targets)
            plain_bad = sum(normalize(p) not in {normalize(l) for l in labels} for p in plain)

        with open(pred_dir / f"{v}.jsonl", "w", encoding="utf-8") as f:
            for r, p in zip(rows, preds):
                f.write(json.dumps({"prompt": r["prompt"], "target": r["target"], "prediction": p},
                                   ensure_ascii=False) + "\n")
        with open(out_csv, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(["variant", "mode", "n_eval", "plain_accuracy", "plain_not_a_label",
                            "accuracy", "seconds_per_query", "threads", "timestamp"])
                new_file = False
            w.writerow([v, mode, len(rows), "" if plain_acc is None else round(plain_acc, 4),
                        "" if plain_bad is None else plain_bad, round(acc, 4), round(secs, 3),
                        args.threads, datetime.now().isoformat(timespec="seconds")])
        msg = f"  {mode} accuracy {acc*100:.2f}%"
        if plain_acc is not None:
            msg += f"  (plain {plain_acc*100:.2f}%, {plain_bad} not-a-label answers)"
        print(msg + f", {secs:.2f} s per query")


if __name__ == "__main__":
    main()
