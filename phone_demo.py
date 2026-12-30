"""Phone demo (Termux on Android): type a banking question, get the intent.

    python phone_demo.py --model ~/p15/edge_pipeline-Q4_K_M.gguf --threads 4

Starts llama-server on the phone, then asks for questions until you type q.
Uses the same prompt, settings and forced labels as app.py.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402  (app.py only needs Gradio for the web page, not here)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--llama-server", default="llama-server")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--server-port", type=int, default=8080)
    ap.add_argument("--no-grammar", action="store_true")
    a = ap.parse_args()

    labels = app.load_labels()
    if not labels:
        sys.exit("No intent labels found. Copy data/eval.jsonl next to this script.")
    print("Loading the model, this can take a minute...")
    url = app.start_server(a.llama_server, os.path.expanduser(a.model), a.server_port, a.threads)
    grammar = None if a.no_grammar else app.make_grammar(labels)
    print(f"Ready: {Path(a.model).name}, {len(labels)} intents, "
          f"{'forced labels' if grammar else 'free reply'}. Type q to quit.\n")
    while True:
        try:
            q = input("Question: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in {"q", "quit", "exit"}:
            break
        intent, raw, status = app.classify(q, url, labels, grammar)
        print(f"  Intent: {intent or '-'}\n  {status}\n")


if __name__ == "__main__":
    main()
