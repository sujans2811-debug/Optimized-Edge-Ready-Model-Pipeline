from config import score

CASES = [  # (model output, target, should count as correct)
    ("card arrival", "card arrival", True),
    ("  card   arrival  ", "card arrival", True),
    ("Card Arrival", "card arrival", True),
    ("card_arrival.", "card arrival", True),
    ("<think>\nhmm\n</think> card arrival", "card arrival", True),
    ("card arrival\nThe customer is asking...", "card arrival", True),
    ("Refund not showing up", "Refund not showing up", True),
    ("card delivery estimate", "card arrival", False),
    ("card", "card arrival", False),
    ("", "card arrival", False),
]
bad = 0
for i, (out, target, want) in enumerate(CASES, 1):
    got = score([out], [target]) == 1.0
    bad += got != want
    print(f"{i:2} {'PASS' if got == want else 'FAIL'} {out!r}")
print(f"{len(CASES) - bad}/{len(CASES)} passed")

risk = score(["<think>\n\n</think>\n\ncard arrival"], ["card arrival"])
print("Extra check, answer on a new line after a think block, score =", risk)
