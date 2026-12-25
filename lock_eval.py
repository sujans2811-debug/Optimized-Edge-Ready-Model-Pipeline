"""python lock_eval.py         create the lock (once)
python lock_eval.py check   verify eval.jsonl is unchanged"""
import hashlib, pathlib, sys

data = pathlib.Path("data/eval.jsonl").read_bytes().replace(b"\r\n", b"\n")
digest = hashlib.sha256(data).hexdigest()
lock = pathlib.Path("data/eval.sha256")

if sys.argv[1:] == ["check"]:
    if lock.read_text().strip() != digest:
        sys.exit("FAIL: eval.jsonl has changed")
    print("OK: eval.jsonl unchanged")
elif lock.exists():
    sys.exit("Already locked.")
else:
    lock.write_text(digest + "\n")
    print("Locked:", digest)
