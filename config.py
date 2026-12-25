"""Shared contract. Import from here. Never retype."""
import re

TASK_INSTRUCTION = "Classify the intent of this banking customer query. Reply with the intent label only."

def build_prompt(query_text):
    return f"{TASK_INSTRUCTION}\n\nQuery: {query_text}\nIntent:"

def build_target(label_name):
    # banking77 label names use underscores, e.g. "card_arrival" -> "card arrival"
    return label_name.replace("_", " ")

def normalize(s):
    s = re.sub(r"<think>.*?</think>", " ", s, flags=re.S)  # strip Qwen3 thinking blocks
    s = s.split("\n")[0]
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    return " ".join(s.split())

def score(predictions, targets):
    hits = sum(normalize(p) == normalize(t) for p, t in zip(predictions, targets))
    return hits / len(targets)
