"""Playrupee: a payment simulator whose help desk is our fine-tuned model.

    python playrupee/server.py --model path/to/edge_pipeline-Q4_K_M.gguf --llama-server path/to/llama-server

Then open http://127.0.0.1:8000. Runs on Windows, Linux and Android (Termux).
Needs only Python and the `requests` package. Works with no internet.

To serve a copy of the page hosted elsewhere (for example on Vercel), allow its address:
    python playrupee/server.py --allow-origin https://your-site.vercel.app
and expose port 8000 with a tunnel such as ngrok. See START_HERE.md.

How a help message is handled:
  1. The model reads it and returns one of 77 labels (prompt from config.py, forced labels).
  2. bank.py finds the payment the label is about in the SQLite ledger.
  3. The app writes the reply and offers buttons. Nothing changes until one is pressed.
"""
import argparse
import json
import math
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
from collections import defaultdict, deque

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import app as demo  # noqa: E402  the team's demo: starts llama-server, builds the label grammar
from bank import Bank, BankError, FEES, MAX_AMOUNT, MAX_CASH, OUTCOMES, PAYEES  # noqa: E402
from config import build_prompt, normalize  # noqa: E402
from intents import INTENTS, TOPICS  # noqa: E402

STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/config.js": ("config.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/anek.woff2": ("anek.woff2", "font/woff2"),
          "/anek-ext.woff2": ("anek-ext.woff2", "font/woff2")}
MAX_QUESTION = 400
QUESTIONS_PER_MINUTE = 12  # per visitor; each question costs CPU time on this computer
MAX_WAITING = 8  # questions being read or queued, from everyone together
SESSION = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class Reader:
    """Asks the model which of the 77 labels a message matches."""

    def __init__(self, url, labels):
        self.url, self.name = url, demo.served_model(url)
        self.labels = {normalize(x): x for x in labels}
        self.grammar = demo.make_grammar(self.labels)

    def read(self, question):
        body = {"messages": [{"role": "user", "content": build_prompt(question)}],
                "temperature": 0, "max_tokens": 16, "grammar": self.grammar, "logprobs": True,
                "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}}
        start = time.perf_counter()
        try:
            r = requests.post(f"{self.url}/v1/chat/completions", json=body, timeout=90)
            r.raise_for_status()
            choice = r.json()["choices"][0]
            label = self.labels[normalize(choice["message"]["content"])]
        except requests.RequestException:
            raise BankError("The model isn't answering. Check that llama-server is still running, then ask again.")
        except (KeyError, IndexError, TypeError, ValueError):
            raise BankError("The model's answer could not be read. Ask again in different words.")
        try:  # chance the model gave this exact label
            sure = math.exp(sum(min(0.0, t["logprob"]) for t in choice["logprobs"]["content"]))
        except (KeyError, TypeError):
            sure = None
        return label, sure, time.perf_counter() - start


def make_handler(bank, reader, origins):
    recent = defaultdict(deque)  # visitor -> times of their latest questions
    recent_lock = threading.Lock()
    places = threading.BoundedSemaphore(MAX_WAITING)

    def too_fast(session):
        now = time.time()
        with recent_lock:
            q = recent[session]
            while q and q[0] < now - 60:
                q.popleft()
            if len(q) >= QUESTIONS_PER_MINUTE:
                return True
            q.append(now)
            if len(recent) > 2000:  # forget visitors who have gone quiet
                for sid in [s for s, times in recent.items() if not times or times[-1] < now - 60]:
                    del recent[sid]
            return False

    class Handler(BaseHTTPRequestHandler):
        def cors(self):
            """Lets the page hosted at an allowed address call this server."""
            origin = self.headers.get("Origin")
            if origin and ("*" in origins or origin in origins):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def session(self):
            sid = self.headers.get("X-Playrupee-Session", "")
            return sid if SESSION.match(sid) else "local"

        def do_OPTIONS(self):
            self.send_response(204)
            self.cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Playrupee-Session, ngrok-skip-browser-warning")
            self.send_header("Access-Control-Max-Age", "86400")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def send(self, code, body, kind="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.cors()
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in STATIC:
                name, kind = STATIC[path]
                return self.send(200, (HERE / "static" / name).read_bytes(), kind)
            if path == "/api/setup":
                return self.send(200, {"payees": PAYEES, "outcomes": OUTCOMES, "model": reader.name, "fees": FEES,
                                       "limits": {"any": MAX_AMOUNT, "cash": MAX_CASH},
                                       "topics": {t: list(v) for t, v in TOPICS.items()}})
            if path == "/api/state":
                return self.send(200, bank.state(self.session()))
            self.send(404, {"error": "Not found."})

        def do_POST(self):
            try:
                # A JSON body can't be posted by another website without the browser asking first.
                if not self.headers.get("Content-Type", "").startswith("application/json"):
                    return self.send(415, {"error": "Send JSON."})
                size = int(self.headers.get("Content-Length") or 0)
                if size > 10_000:
                    return self.send(413, {"error": "That is too long."})
                data = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
                result = self.route(self.path, data)
            except BankError as e:
                return self.send(400, {"error": str(e)})
            except (ValueError, TypeError):
                return self.send(400, {"error": "That request could not be read."})
            if result is None:
                return self.send(404, {"error": "Not found."})
            self.send(200, {**bank.state(self.session()), **result})

        def route(self, path, d):
            sid = self.session()
            if path == "/api/pay":
                return {"paid": bank.pay(d.get("kind"), d.get("party"), d.get("amount"), d.get("outcome", "ok"), sid)}
            if path == "/api/ask":
                question = re.sub(r"\s+", " ", str(d.get("text") or "")).strip()
                if not question:
                    raise BankError("Type what happened first.")
                if len(question) > MAX_QUESTION:
                    raise BankError(f"Keep it under {MAX_QUESTION} characters.")
                if too_fast(sid):
                    raise BankError("That's a lot of questions at once. Wait a minute, then ask again.")
                if not places.acquire(blocking=False):
                    raise BankError("The help desk is busy right now. Ask again in a few seconds.")
                try:
                    reading = reader.read(question)
                finally:
                    places.release()
                bank.answer(question, *reading, sid)
                return {}
            if path == "/api/action":
                return {"said": bank.act(str(d.get("action")), d.get("payment"), sid, d.get("chat") is not False)}
            if path == "/api/reset":
                bank.reset(sid)
                return {}
            return None

        def log_message(self, *args):
            pass

    return Handler


def first_file(*paths):
    return next((str(p) for p in map(Path, paths) if p.is_file()), None)


def main():
    root = HERE.parent
    model = first_file(root / "models/edge_pipeline-Q4_K_M_imat.gguf", root / "models/edge_pipeline-Q4_K_M.gguf",
                       r"C:\Project15_handover\models\edge_pipeline-Q4_K_M_imat.gguf",
                       r"C:\Project15_handover\models\edge_pipeline-Q4_K_M.gguf",
                       root / "edge_pipeline-Q4_K_M.gguf")
    server = first_file(root / "llama-bin/llama-server.exe", r"C:\quant\llama-bin\llama-server.exe") or "llama-server"
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.getenv("MODEL_PATH", model or "edge_pipeline-Q4_K_M.gguf"))
    ap.add_argument("--llama-server", default=os.getenv("LLAMA_SERVER", server))
    ap.add_argument("--server-url", help="use a llama-server that is already running")
    ap.add_argument("--server-port", type=int, default=8081)
    ap.add_argument("--threads", type=int, default=max(1, min(8, os.cpu_count() or 4)), help="4 is fastest on the phone")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--lan", action="store_true", help="let other devices on the same Wi-Fi open the page")
    ap.add_argument("--db", default=str(HERE / "playrupee.db"))
    ap.add_argument("--allow-origin", action="append", default=[],
                    help="address of a copy of the page hosted elsewhere, such as https://your-site.vercel.app (repeatable)")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    # Take the page's port first, so a second copy stops here instead of loading the model again.
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    try:
        web = ThreadingHTTPServer(("0.0.0.0" if a.lan else "127.0.0.1", a.port), BaseHTTPRequestHandler)
    except OSError:
        sys.exit(f"Port {a.port} is in use. Playrupee may already be open at http://127.0.0.1:{a.port}. "
                 "Close it, or pick another with --port.")
    if a.server_url:
        url = a.server_url.rstrip("/")
        if not demo.server_ready(url):
            sys.exit(f"No ready llama-server at {url}")
    else:
        if demo.server_ready(f"http://127.0.0.1:{a.server_port}"):
            sys.exit(f"A llama-server is already running on port {a.server_port}. Close it, or reuse it with "
                     f"--server-url http://127.0.0.1:{a.server_port}")
        print("Loading the model, this can take a minute...")
        url = demo.start_server(a.llama_server, os.path.expanduser(a.model), a.server_port, a.threads)
    reader = Reader(url, INTENTS)
    origins = {o.rstrip("/") for o in a.allow_origin + os.getenv("PLAYRUPEE_ORIGINS", "").split(",") if o.strip()}
    web.RequestHandlerClass = make_handler(Bank(a.db), reader, origins)
    page = f"http://127.0.0.1:{a.port}"
    print(f"Playrupee is ready with {reader.name}\nOpen {page}   (Ctrl+C to stop)")
    if origins:
        print("Also answering the page at: " + ", ".join(sorted(origins)))
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, [page]).start()
    try:
        web.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
