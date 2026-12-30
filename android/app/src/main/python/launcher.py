"""Runs the same playrupee/server.py as on the laptop, inside the Android app.

MainActivity unpacks the Playrupee files to `root` and calls run(). It returns only
if Playrupee stops, with the reason to show on screen.
"""
import gc
import os
import runpy
import sys

LLAMA = "http://127.0.0.1:8081"


def run(root, model, llama_server, db):
    sys.path[:0] = [os.path.join(root, "playrupee"), root]
    import app as demo

    sys.argv = ["server.py", "--model", model, "--llama-server", llama_server, "--threads", "4",
                "--server-port", "8081", "--db", db, "--no-browser"]
    if demo.server_ready(LLAMA):  # still running from an earlier start in this process
        sys.argv += ["--server-url", LLAMA]
    try:
        runpy.run_path(os.path.join(root, "playrupee", "server.py"), run_name="__main__")
        reason = "Playrupee stopped."
    except SystemExit as e:
        reason = str(e.code) if e.code not in (None, 0) else "Playrupee stopped."
    except Exception as e:  # shown on screen, so keep it readable
        reason = f"{type(e).__name__}: {e}"
    gc.collect()  # closes the page's port, so Try again can use it
    return reason
