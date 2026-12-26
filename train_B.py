r"""
Person B - LoRA rank experiment.

Trains one model per LoRA rank on the same data, scores each on the locked
eval set with the team's config.score(), and appends one row per run to
<repo>/results/ablations.csv.

Same settings as the fine-tuning report, except the rank (alpha = rank, as in
the report's 16/16). Rank 16 is rerun here as the control, so all three runs
come from the same script and are directly comparable.

Includes the fixes from the first run's nan crash: Unsloth compilation off,
packing off, bf16, gradient clipping, and a stop-on-nan check.

Usage (PowerShell, in the Unsloth environment):
  python train_B.py --repo C:\team-repo --ranks 8 --max-steps 20           # quick test, ~3 min
  python train_B.py --repo C:\team-repo --ranks 8,16,64                    # the experiment, ~1-1.5 h

Only the small LoRA adapters are saved (no merged models), to save disk.
"""
import os
os.environ.setdefault("UNSLOTH_COMPILE_DISABLE", "1")

import argparse, csv, gc, json, math, sys, time
from pathlib import Path

import torch
from unsloth import FastLanguageModel           # must be imported before transformers / trl
from datasets import Dataset
from transformers import TrainerCallback
from trl import SFTTrainer, SFTConfig

BASE_MODEL = "unsloth/Qwen3-1.7B"
MAX_SEQ_LEN = 512
MAX_NEW_TOK = 12
CSV_COLS = ["experiment", "lora_rank", "lora_alpha", "train_examples", "epochs", "seed",
            "trainable_params", "final_loss", "train_minutes", "peak_vram_gb",
            "correct", "n_eval", "accuracy", "status", "timestamp"]


def read_jsonl(path):
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not rows or "prompt" not in rows[0] or "target" not in rows[0]:
        sys.exit(f"{path} must have 'prompt' and 'target' on every line")
    return rows


def chat(tokenizer, messages, **kw):
    try:
        return tokenizer.apply_chat_template(messages, tokenize=False, enable_thinking=False, **kw)
    except TypeError:
        return tokenizer.apply_chat_template(messages, tokenize=False, **kw)


class StopOnNan(TrainerCallback):
    def __init__(self):
        self.hit = False
        self.last_loss = None

    def on_log(self, args, state, control, logs=None, **kw):
        loss = (logs or {}).get("loss")
        if loss is None:
            return
        if not math.isfinite(loss):
            self.hit = True
            control.should_training_stop = True
            print(f"\n  loss became {loss} at step {state.global_step} - stopping this run")
        else:
            self.last_loss = loss


def make_trainer(model, tokenizer, ds, args_kw):
    for len_key in ("max_length", "max_seq_length"):
        try:
            cfg = SFTConfig(dataset_text_field="text", packing=False, **{len_key: MAX_SEQ_LEN}, **args_kw)
            break
        except TypeError:
            continue
    else:
        sys.exit("Could not build SFTConfig with this trl version")
    try:
        return SFTTrainer(model=model, processing_class=tokenizer, train_dataset=ds, args=cfg)
    except TypeError:
        return SFTTrainer(model=model, tokenizer=tokenizer, train_dataset=ds, args=cfg)


def evaluate(model, tokenizer, rows, bs=8):
    FastLanguageModel.for_inference(model)
    tokenizer.padding_side = "left"
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    preds = []
    for i in range(0, len(rows), bs):
        chunk = rows[i:i + bs]
        texts = [chat(tokenizer, [{"role": "user", "content": r["prompt"]}], add_generation_prompt=True)
                 for r in chunk]
        enc = tokenizer(texts, return_tensors="pt", padding=True).to(model.device)
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=MAX_NEW_TOK, do_sample=False,
                                 pad_token_id=tokenizer.pad_token_id)
        n = enc["input_ids"].shape[1]
        preds += [tokenizer.decode(o[n:], skip_special_tokens=True) for o in out]
        print(f"    eval {min(i + bs, len(rows))}/{len(rows)}", end="\r")
    print()
    return preds


def run_one(rank, a, cfg, train_rows, eval_rows):
    print(f"\n========== LoRA rank {rank} ==========")
    torch.cuda.reset_peak_memory_stats()

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=BASE_MODEL, max_seq_length=MAX_SEQ_LEN, load_in_4bit=True, dtype=None)
    model = FastLanguageModel.get_peft_model(
        model, r=rank, lora_alpha=rank, lora_dropout=0.0,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        bias="none", use_gradient_checkpointing="unsloth", random_state=a.seed)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"  trainable parameters: {trainable:,}")

    texts = [chat(tokenizer, [{"role": "user", "content": r["prompt"]},
                              {"role": "assistant", "content": r["target"]}]) for r in train_rows]
    ds = Dataset.from_dict({"text": texts})

    bf16 = torch.cuda.is_bf16_supported()
    nan = StopOnNan()
    trainer = make_trainer(model, tokenizer, ds, dict(
        output_dir=str(a.out / f"rank_{rank}_ckpt"),
        per_device_train_batch_size=2, gradient_accumulation_steps=4,
        num_train_epochs=a.epochs, max_steps=a.max_steps,
        learning_rate=2e-4, warmup_ratio=0.03, lr_scheduler_type="linear",
        optim="adamw_8bit", weight_decay=0.01, max_grad_norm=1.0,
        bf16=bf16, fp16=not bf16, logging_steps=10, save_strategy="no",
        seed=a.seed, report_to="none", dataset_num_proc=1))   # 1 = safe on Windows
    trainer.add_callback(nan)

    t0 = time.time()
    trainer.train()
    minutes = (time.time() - t0) / 60
    peak = torch.cuda.max_memory_reserved() / 1e9
    print(f"  trained in {minutes:.1f} min, peak VRAM {peak:.2f} GB, last loss {nan.last_loss}")

    row = dict(experiment="lora_rank", lora_rank=rank, lora_alpha=rank,
               train_examples=len(train_rows), epochs=a.epochs, seed=a.seed,
               trainable_params=trainable,
               final_loss=None if nan.last_loss is None else round(nan.last_loss, 4),
               train_minutes=round(minutes, 1), peak_vram_gb=round(peak, 2),
               n_eval=len(eval_rows), timestamp=time.strftime("%Y-%m-%d %H:%M"))

    if nan.hit:
        row.update(correct=None, accuracy=None, status="nan")
    else:
        preds = evaluate(model, tokenizer, eval_rows)
        targets = [r["target"] for r in eval_rows]
        acc = cfg.score(preds, targets)
        correct = round(acc * len(targets))
        print(f"  accuracy: {correct}/{len(targets)} = {acc:.4f}")
        for r, p in list(zip(eval_rows, preds))[:3]:
            print(f"    pred={cfg.normalize(p)!r:35} gold={cfg.normalize(r['target'])!r}")
        row.update(correct=correct, accuracy=round(acc, 4), status="ok" if not a.max_steps > 0 else "test")
        model.save_pretrained(str(a.out / f"lora_rank_{rank}"))
        tokenizer.save_pretrained(str(a.out / f"lora_rank_{rank}"))

    del trainer, model, tokenizer
    gc.collect()
    torch.cuda.empty_cache()
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--ranks", default="8,16,64")
    ap.add_argument("--train-file", default="train.jsonl")
    ap.add_argument("--epochs", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=-1, help="set e.g. 20 for a quick test")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=Path(r"C:\experiments"))
    a = ap.parse_args()

    if not torch.cuda.is_available():
        sys.exit("No CUDA GPU visible - run this in the Unsloth environment on the GPU laptop")
    print(torch.cuda.get_device_name(0))

    sys.path.insert(0, str(a.repo))
    import config as cfg
    data = a.repo / "data"
    train_rows = read_jsonl(data / a.train_file)
    eval_rows = read_jsonl(data / "eval.jsonl")
    print(f"train {len(train_rows)} | eval {len(eval_rows)}")
    a.out.mkdir(parents=True, exist_ok=True)

    out_csv = a.repo / "results" / "ablations.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for rank in [int(x) for x in a.ranks.split(",")]:
        row = run_one(rank, a, cfg, train_rows, eval_rows)
        rows.append(row)
        if a.max_steps > 0:
            print("  quick test - not written to ablations.csv")
            continue
        new = not out_csv.exists()
        with open(out_csv, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLS)
            if new:
                w.writeheader()
            w.writerow({k: ("" if row.get(k) is None else row[k]) for k in CSV_COLS})
        print(f"  appended to {out_csv}")

    print(f"\n{'rank':>5} {'params':>12} {'minutes':>8} {'VRAM GB':>8} {'accuracy':>9} {'status':>7}")
    for r in rows:
        acc = "" if r["accuracy"] is None else f"{r['accuracy']:.4f}"
        print(f"{r['lora_rank']:>5} {r['trainable_params']:>12,} {r['train_minutes']:>8} "
              f"{r['peak_vram_gb']:>8} {acc:>9} {r['status']:>7}")


if __name__ == "__main__":
    main()
