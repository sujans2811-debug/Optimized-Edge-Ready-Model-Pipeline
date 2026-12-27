r"""
Person D - speed, size and accuracy for every GGUF variant.

For each .gguf in --models it measures:
  size      file size in MB
  speed     llama-bench on CPU (-ngl 0): pp = prompt tok/s, tg = generation tok/s
  accuracy  llama-server + the team's config.score() on data/eval.jsonl
  ppl       (optional, --ppl) llama-perplexity on data/perplexity.txt

Writes:
  <repo>/results/results.csv                one row per variant per run (appended)
  <repo>/predictions/<variant>.jsonl        {"prompt","target","prediction"} per line, for C

Usage (PowerShell):
  python quant_eval.py --repo D:\team-repo --models D:\quant\models --bin D:\quant\llama-bin --threads 8 --device laptop-cpu --limit 5
  python quant_eval.py --repo D:\team-repo --models D:\quant\models --bin D:\quant\llama-bin --threads 8 --device laptop-cpu
  python quant_eval.py --repo D:\team-repo --models D:\quant\models --bin D:\quant\llama-bin --threads 2 --device laptop-cpu --skip-accuracy

Needs: pip install requests
"""
import argparse, csv, hashlib, json, os, re, socket, subprocess, sys, time
from pathlib import Path

import requests

MAX_NEW_TOK = 12          # same as training-side evaluation
PP_TOKENS, TG_TOKENS = 128, 64
CSV_COLS = ["variant", "size_mb", "pp_tok_s", "tg_tok_s", "accuracy", "delta_vs_f16",
            "perplexity", "device", "threads", "n_eval", "timestamp"]


def exe(bin_dir, name):
    for cand in (bin_dir / f"{name}.exe", bin_dir / name):
        if cand.exists():
            return str(cand)
    sys.exit(f"Cannot find {name} in {bin_dir}")


def variant_name(path):
    stem = path.stem                       # edge_pipeline-Q4_K_M -> Q4_K_M
    return stem.split("-", 1)[1] if "-" in stem else stem


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- checks
def check_eval_lock(data_dir):
    eval_path, sha_path = data_dir / "eval.jsonl", data_dir / "eval.sha256"
    if not eval_path.exists():
        sys.exit(f"Missing {eval_path}")
    if sha_path.exists():
        want = sha_path.read_text().split()[0].strip().lower()
        got = hashlib.sha256(eval_path.read_bytes()).hexdigest()
        if want != got:
            sys.exit("eval.jsonl does not match eval.sha256. Someone edited the locked test set - stop and tell C.")
        print("eval.jsonl checksum OK")
    else:
        print("warning: no eval.sha256 found, cannot verify the test set is unchanged")


def load_eval(data_dir, limit):
    rows = [json.loads(l) for l in (data_dir / "eval.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows[:limit] if limit else rows


# ---------------------------------------------------------------- speed
def bench(bin_dir, gguf, threads, reps):
    out = subprocess.run(
        [exe(bin_dir, "llama-bench"), "-m", str(gguf), "-p", str(PP_TOKENS), "-n", str(TG_TOKENS),
         "-ngl", "0", "-t", str(threads), "-r", str(reps), "-o", "json"],
        capture_output=True, text=True)
    if out.returncode != 0:
        print(out.stderr[-2000:])
        sys.exit(f"llama-bench failed on {gguf.name}")
    pp = tg = None
    for r in json.loads(out.stdout):
        if r.get("n_gen", 0) > 0:
            tg = float(r["avg_ts"])
        else:
            pp = float(r["avg_ts"])
    return pp, tg


# ---------------------------------------------------------------- accuracy
def start_server(bin_dir, gguf, threads, port):
    p = subprocess.Popen(
        [exe(bin_dir, "llama-server"), "-m", str(gguf), "-c", "1024", "-ngl", "0",
         "-t", str(threads), "--host", "127.0.0.1", "--port", str(port), "--jinja"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        if p.poll() is not None:
            sys.exit(f"llama-server exited early on {gguf.name}")
        try:
            if requests.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                return p
        except requests.RequestException:
            pass
        time.sleep(1)
    p.terminate()
    sys.exit(f"llama-server did not start for {gguf.name}")


def ask(port, prompt):
    r = requests.post(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        json={"messages": [{"role": "user", "content": prompt}],
              "temperature": 0.0, "max_tokens": MAX_NEW_TOK,
              "chat_template_kwargs": {"enable_thinking": False},
            "cache_prompt": False},
        timeout=600)
    r.raise_for_status()
    return r.json()["choices"][0]["message"].get("content") or ""


def accuracy(cfg, bin_dir, gguf, threads, rows, pred_dir):
    port = free_port()
    srv = start_server(bin_dir, gguf, threads, port)
    preds = []
    try:
        for i, row in enumerate(rows, 1):
            preds.append(ask(port, row["prompt"]))
            if i % 25 == 0 or i == len(rows):
                print(f"    {i}/{len(rows)}")
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except subprocess.TimeoutExpired:
            srv.kill()
    targets = [r["target"] for r in rows]
    acc = cfg.score(preds, targets)
    pred_dir.mkdir(parents=True, exist_ok=True)
    with open(pred_dir / f"{variant_name(gguf)}.jsonl", "w", encoding="utf-8") as f:
        for r, p in zip(rows, preds):
            f.write(json.dumps({"prompt": r["prompt"], "target": r["target"], "prediction": p},
                               ensure_ascii=False) + "\n")
    for r, p in list(zip(rows, preds))[:3]:
        print(f"    pred={cfg.normalize(p)!r:35} gold={cfg.normalize(r['target'])!r}")
    return acc


# ---------------------------------------------------------------- perplexity
def perplexity(bin_dir, gguf, threads, text_file):
    out = subprocess.run(
        [exe(bin_dir, "llama-perplexity"), "-m", str(gguf), "-f", str(text_file),
         "-c", "512", "-ngl", "0", "-t", str(threads)],
        capture_output=True, text=True)
    m = re.findall(r"Final estimate: PPL = ([\d.]+)", out.stdout + out.stderr)
    return float(m[-1]) if m else None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path, help="team repo with config.py and data/")
    ap.add_argument("--models", required=True, type=Path, help="folder with edge_pipeline-*.gguf")
    ap.add_argument("--bin", required=True, type=Path, help="folder with llama-bench/llama-server")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--device", default="laptop-cpu")
    ap.add_argument("--only", default="", help="comma list, e.g. F16,Q8_0,Q4_K_M")
    ap.add_argument("--limit", type=int, default=0, help="score only the first N eval rows (sanity check)")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--skip-accuracy", action="store_true", help="speed only (accuracy does not depend on threads)")
    ap.add_argument("--ppl", action="store_true", help="also run llama-perplexity")
    a = ap.parse_args()

    sys.path.insert(0, str(a.repo))
    import config as cfg                     # the team's shared contract
    data = a.repo / "data"

    ggufs = sorted(a.models.glob("*.gguf"), key=lambda p: -p.stat().st_size)
    if a.only:
        keep = {x.strip() for x in a.only.split(",")}
        ggufs = [g for g in ggufs if variant_name(g) in keep]
    if not ggufs:
        sys.exit(f"No matching .gguf files in {a.models}")
    print("variants:", [variant_name(g) for g in ggufs])

    rows = []
    if not a.skip_accuracy:
        check_eval_lock(data)
        rows = load_eval(data, a.limit)
        print(f"eval rows: {len(rows)}")

    pred_dir = a.repo / ("predictions_sanity" if a.limit else "predictions")
    results = []
    for g in ggufs:
        v = variant_name(g)
        print(f"\n=== {v} ({g.stat().st_size / 1e6:.0f} MB) ===")
        pp, tg = bench(a.bin, g, a.threads, a.reps)
        print(f"  speed: pp {pp:.1f} tok/s   tg {tg:.2f} tok/s   ({a.threads} threads)")
        acc = None
        if rows:
            print("  accuracy:")
            acc = accuracy(cfg, a.bin, g, a.threads, rows, pred_dir)
            print(f"  accuracy: {acc:.4f}")
        ppl = None
        if a.ppl:
            ppl_file = data / "perplexity.txt"
            ppl = perplexity(a.bin, g, a.threads, ppl_file) if ppl_file.exists() else None
            print(f"  perplexity: {ppl}")
        results.append(dict(variant=v, size_mb=round(g.stat().st_size / 1e6, 1),
                            pp_tok_s=round(pp, 1), tg_tok_s=round(tg, 2),
                            accuracy=None if acc is None else round(acc, 4),
                            perplexity=None if ppl is None else round(ppl, 3),
                            device=a.device, threads=a.threads, n_eval=len(rows),
                            timestamp=time.strftime("%Y-%m-%d %H:%M")))

    f16 = next((r["accuracy"] for r in results if r["variant"] == "F16" and r["accuracy"] is not None), None)
    for r in results:
        r["delta_vs_f16"] = None if (f16 is None or r["accuracy"] is None) else round(r["accuracy"] - f16, 4)

    if a.limit:
        print("\nSanity run (--limit): nothing written to results.csv.")
    else:
        out = a.repo / "results" / "results.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        new = not out.exists()
        with open(out, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLS)
            if new:
                w.writeheader()
            for r in results:
                w.writerow({k: ("" if r.get(k) is None else r[k]) for k in CSV_COLS})
        print(f"\nappended {len(results)} rows to {out}")

    print(f"\n{'variant':10} {'MB':>8} {'pp t/s':>8} {'tg t/s':>8} {'acc':>7} {'vs F16':>7}")
    for r in results:
        acc = "" if r["accuracy"] is None else f"{r['accuracy']:.3f}"
        d = "" if r["delta_vs_f16"] is None else f"{r['delta_vs_f16']:+.3f}"
        print(f"{r['variant']:10} {r['size_mb']:8.0f} {r['pp_tok_s']:8.1f} {r['tg_tok_s']:8.2f} {acc:>7} {d:>7}")


if __name__ == "__main__":
    main()
