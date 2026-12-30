"""Checks the demo's logic against a stand-in server (no model or Gradio needed).

    python test_app.py
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import app

reply = {"content": "card arrival", "status": 200, "last": None}


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        reply["last"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps({"choices": [{"message": {"content": reply["content"]}}]}).encode()
        self.send_response(reply["status"])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.labels = app.load_labels()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        reply.update(content="card arrival", status=200, last=None)

    def run_query(self, text):
        return app.classify(text, self.url, self.labels)

    def test_labels(self):
        self.assertEqual(len(self.labels), 77)

    def test_valid_answer_and_request_settings(self):
        self.assertEqual(self.run_query("Where is\nmy card?")[0], "card arrival")
        sent = reply["last"]
        self.assertEqual(sent["messages"][0]["content"], app.build_prompt("Where is my card?"))
        self.assertEqual((sent["temperature"], sent["max_tokens"]), (0, 12))
        self.assertFalse(sent["chat_template_kwargs"]["enable_thinking"])

    def test_capitals_and_blank_line(self):
        reply["content"] = "\n\nCard Arrival."
        self.assertEqual(self.run_query("x")[0], "card arrival")

    def test_not_a_label(self):
        reply["content"] = "Why is my card late?"
        self.assertEqual(self.run_query("x")[0], "No matching intent")

    def test_empty_and_too_long(self):
        for text in ("", "   ", None, "a" * (app.MAX_CHARS + 1)):
            self.assertEqual(self.run_query(text)[0], "")
        self.assertIsNone(reply["last"])

    def test_server_error_and_server_down(self):
        reply["status"] = 500
        self.assertIn("Inference failed", self.run_query("x")[2])
        self.assertIn("Cannot reach", app.classify("x", "http://127.0.0.1:1", self.labels)[2])


if __name__ == "__main__":
    unittest.main()
