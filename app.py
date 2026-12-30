"""Gradio demo: banking intent classifier on CPU (Project 15).

    python app.py --model C:\\quant\\models\\edge_pipeline-Q4_K_M.gguf --llama-server C:\\quant\\llama-bin\\llama-server.exe

The prompt comes from config.build_prompt() and inference goes through llama-server
with the model's own chat template, thinking off, temperature 0 and 12 new tokens,
the same settings used to measure accuracy.

By default the reply is forced to be one of the 77 intent labels (a llama.cpp grammar),
as recommended by the error analysis. Add --no-grammar to see the model's free reply.
"""
import argparse
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from config import build_prompt, normalize  # noqa: E402

MAX_CHARS = 800  # keeps the prompt well inside the context window
EXAMPLES = [
    "My card still hasn't arrived after 2 weeks. Is it lost?",
    "How do I unblock my pin after entering it wrong too many times?",
    "Why was I charged a fee for withdrawing cash?",
    "Can I top up using Apple Pay?",
]


def load_labels():
    """Map normalized label -> label as written in the dataset."""
    labels = []
    eval_file, calib_file = ROOT / "data" / "eval.jsonl", ROOT / "data" / "calib.txt"
    if eval_file.exists():
        with open(eval_file, encoding="utf-8") as f:
            labels += [json.loads(line)["target"] for line in f if line.strip()]
    if calib_file.exists():
        labels += re.findall(r"^Intent: (.*)$", calib_file.read_text(encoding="utf-8"), re.M)
    return {normalize(x): x.strip() for x in labels}


def make_grammar(labels):
    """llama.cpp grammar that only allows one of the intent labels, as written in the dataset."""
    return "root ::= " + " | ".join(json.dumps(x) for x in sorted(set(labels.values()))) + "\n"


def server_ready(url):
    try:
        return requests.get(f"{url}/health", timeout=2).status_code == 200
    except requests.RequestException:
        return False


def served_model(url):
    try:
        return Path(requests.get(f"{url}/v1/models", timeout=5).json()["data"][0]["id"]).name
    except (requests.RequestException, KeyError, IndexError, ValueError):
        return "unknown"


def start_server(binary, model, port, threads, timeout=180):
    if not Path(model).is_file():
        sys.exit(f"Model file not found: {model}\nPass --model or set MODEL_PATH.")
    exe = shutil.which(binary) or (binary if Path(binary).is_file() else None)
    if not exe:
        sys.exit(f"llama-server not found: {binary}\nPass --llama-server or set LLAMA_SERVER.")
    log_path = ROOT / "llama-server.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [exe, "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
         "-t", str(threads), "-c", "2048", "-ngl", "0", "--jinja"],
        stdout=log, stderr=subprocess.STDOUT)
    atexit.register(proc.terminate)
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            sys.exit(f"llama-server stopped while loading. See {log_path}")
        if server_ready(url):
            return url
        time.sleep(1)
    sys.exit(f"llama-server was not ready after {timeout} s. See {log_path}")


def classify(query, url, labels, grammar=None):
    """Return (intent, raw model response, status message)."""
    query = " ".join((query or "").split())  # dataset queries are single-line
    if not query:
        return "", "", "Please type a banking question first."
    if len(query) > MAX_CHARS:
        return "", "", f"That is too long. Please keep it under {MAX_CHARS} characters."
    payload = {
        "messages": [{"role": "user", "content": build_prompt(query)}],
        "temperature": 0,
        "max_tokens": 12,
        "chat_template_kwargs": {"enable_thinking": False},
        "cache_prompt": False,  # caching made answers depend on the previous question
    }
    if grammar:
        payload["grammar"] = grammar
    start = time.perf_counter()
    try:
        r = requests.post(f"{url}/v1/chat/completions", json=payload, timeout=60)
        r.raise_for_status()
        raw = r.json()["choices"][0]["message"]["content"] or ""
    except requests.ConnectionError:
        return "", "", "Cannot reach the model server. Is llama-server still running?"
    except requests.Timeout:
        return "", "", "The model took too long to answer. Close other heavy programs and try again."
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
        return "", "", f"Inference failed: {type(e).__name__}: {e}"
    seconds = time.perf_counter() - start
    raw = raw.strip()
    key = normalize(raw)
    if key in labels:
        return labels[key], raw, f"Answered in {seconds:.2f} s on CPU."
    return ("No matching intent", raw,
            f"The model's reply is not one of the known intent labels ({seconds:.2f} s).")


def build_ui(url, labels, model_name, grammar=None):
    import gradio as gr

    with gr.Blocks(title="Edge-Ready Banking Intent Classifier") as demo:
        gr.Markdown(
            "# Optimized Edge-Ready Model Pipeline\n"
            "A fine-tuned Qwen3-1.7B, quantized with llama.cpp, sorts a banking question into "
            f"one of {len(labels)} intents. It runs on this computer's CPU, with no cloud service.\n\n"
            f"**Model file:** `{model_name}`  \n"
            f"**Output:** {'forced to one of the intent labels' if grammar else 'free text (no grammar)'}")
        query = gr.Textbox(label="Your banking question", lines=2, max_lines=5,
                           placeholder="e.g. My card was swallowed by the ATM")
        button = gr.Button("Classify", variant="primary")
        intent = gr.Textbox(label="Predicted intent", interactive=False)
        raw = gr.Textbox(label="Raw model response", interactive=False)
        status = gr.Markdown()

        def run(text):
            return classify(text, url, labels, grammar)

        button.click(run, query, [intent, raw, status])
        query.submit(run, query, [intent, raw, status])
        gr.Examples(EXAMPLES, inputs=query)
    return demo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.getenv("MODEL_PATH", str(ROOT / "models" / "edge_pipeline-Q4_K_M.gguf")))
    ap.add_argument("--llama-server", default=os.getenv("LLAMA_SERVER", "llama-server"))
    ap.add_argument("--server-url", help="use a llama-server that is already running")
    ap.add_argument("--server-port", type=int, default=8080)
    ap.add_argument("--threads", type=int, default=max(1, min(8, os.cpu_count() or 4)))
    ap.add_argument("--port", type=int, default=7860, help="port for the web page")
    ap.add_argument("--no-grammar", action="store_true", help="let the model reply freely")
    a = ap.parse_args()

    labels = load_labels()
    if not labels:
        sys.exit("No intent labels found. Run from the repo, which has data/eval.jsonl and data/calib.txt.")
    if a.server_url:
        url = a.server_url.rstrip("/")
        if not server_ready(url):
            sys.exit(f"No ready llama-server at {url}")
    else:
        url = f"http://127.0.0.1:{a.server_port}"
        if server_ready(url):
            sys.exit(f"Something is already running at {url}. Stop it, pick --server-port, "
                     f"or reuse it with --server-url {url}")
        print("Loading the model, this can take a minute...")
        url = start_server(a.llama_server, a.model, a.server_port, a.threads)
    name = served_model(url)
    print("Serving model:", name)
    grammar = None if a.no_grammar else make_grammar(labels)
    build_ui(url, labels, name, grammar).launch(server_name="127.0.0.1", server_port=a.port, inbrowser=True)


if __name__ == "__main__":
    main()
