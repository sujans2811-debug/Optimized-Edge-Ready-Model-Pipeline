"""Person A: main model. Run from the repo root (next to config.py).

  python train_A.py smoke              step 1: 20-step test on 200 samples
  python train_A.py baseline           step 2: score the untrained model
  python train_A.py train4k            steps 3-4: train on 4,000, score, merge
  python train_A.py full               step 5: full data, 2 epochs, score, merge
  python train_A.py full --seed 1      step 6: repeat run (then --seed 2)
"""
import argparse, csv, json, math, os, pathlib, sys, time

# Turn off Unsloth's speed tricks, which gave nan loss on this Windows laptop.
# These must be set before unsloth is imported.
os.environ["UNSLOTH_COMPILE_DISABLE"] = "1"
os.environ["TORCHDYNAMO_DISABLE"] = "1"
os.environ["UNSLOTH_DEFAULT_PACKING"] = "0"

from unsloth import FastLanguageModel          # must be imported before trl
import torch
from datasets import Dataset
from transformers import TrainerCallback, set_seed
from trl import SFTConfig, SFTTrainer

from config import score                        # shared contract, never retyped

MODEL_NAME = "unsloth/Qwen3-1.7B"
MAX_SEQ_LEN, LORA_R, LORA_ALPHA = 512, 16, 16
BATCH, GRAD_ACCUM, LR = 2, 4, 2e-4              # out of memory? BATCH=1, GRAD_ACCUM=8


class StopOnNaN(TrainerCallback):
    """Stop at the first broken loss value instead of wasting the whole run."""
    failed = False

    def on_log(self, args, state, control, logs=None, **kwargs):
        if logs and "loss" in logs and not math.isfinite(float(logs["loss"])):
            self.failed = True
            control.should_training_stop = True


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def chat_prompt(tok, prompt):
    return tok.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=False, add_generation_prompt=True, enable_thinking=False)


def evaluate(model, tok, name):
    FastLanguageModel.for_inference(model)
    rows, out = read_jsonl("data/eval.jsonl"), []
    for r in rows:
        x = tok(chat_prompt(tok, r["prompt"]), return_tensors="pt",
                add_special_tokens=False).to("cuda")
        with torch.inference_mode():
            y = model.generate(**x, max_new_tokens=12, do_sample=False,
                               pad_token_id=tok.eos_token_id)
        text = tok.decode(y[0, x["input_ids"].shape[1]:], skip_special_tokens=True)
        out.append({**r, "prediction": text})

    pathlib.Path("predictions").mkdir(exist_ok=True)
    with open(f"predictions/{name}.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in out)

    acc = score([r["prediction"] for r in out], [r["target"] for r in out])
    log = pathlib.Path("results/training_log.csv")
    log.parent.mkdir(exist_ok=True)
    new = not log.exists()
    with open(log, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["run", "accuracy", "time"])
        w.writerow([name, round(acc, 4), time.strftime("%Y-%m-%d %H:%M")])
    print(f"\n{name}: accuracy = {acc:.2%}")
    print("Sample outputs:", [r["prediction"] for r in out[:3]])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["smoke", "baseline", "train4k", "full"])
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    set_seed(a.seed)

    model, tok = FastLanguageModel.from_pretrained(
        model_name=MODEL_NAME, max_seq_length=MAX_SEQ_LEN, load_in_4bit=True)

    if a.mode == "baseline":
        evaluate(model, tok, "baseline")
        return

    model = FastLanguageModel.get_peft_model(
        model, r=LORA_R, lora_alpha=LORA_ALPHA, lora_dropout=0.0,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth", random_state=a.seed)

    path = "data/train_full.jsonl" if a.mode == "full" else "data/train.jsonl"
    rows = read_jsonl(path)
    if a.mode == "smoke":
        rows = rows[:200]
    ds = Dataset.from_list([
        {"text": chat_prompt(tok, r["prompt"]) + r["target"] + tok.eos_token + "\n"}
        for r in rows])

    name = f"{a.mode}_seed{a.seed}"
    args = SFTConfig(
        output_dir=f"checkpoints/{name}",
        dataset_text_field="text", max_length=MAX_SEQ_LEN, dataset_num_proc=1,
        per_device_train_batch_size=BATCH, gradient_accumulation_steps=GRAD_ACCUM,
        learning_rate=LR, optim="adamw_8bit",
        num_train_epochs=2 if a.mode == "full" else 1,
        max_steps=20 if a.mode == "smoke" else -1,
        logging_steps=5 if a.mode == "smoke" else 25,
        save_strategy="no", report_to="none", seed=a.seed,
        packing=False, logging_nan_inf_filter=False)

    guard = StopOnNaN()
    trainer = SFTTrainer(model=model, processing_class=tok, train_dataset=ds, args=args,
                         callbacks=[guard])
    start = time.time()
    trainer.train()
    secs = time.time() - start
    if guard.failed:
        sys.exit("STOPPED: loss became nan. Nothing was saved or scored.")
    print(f"\nTraining time: {secs / 60:.1f} min")
    print(f"Peak VRAM: {torch.cuda.max_memory_reserved() / 1e9:.2f} GB")

    if a.mode == "smoke":
        per_step = secs / 20
        for label, n, epochs in [("train4k", 4000, 1), ("full", 10003, 2)]:
            steps = n * epochs / (BATCH * GRAD_ACCUM)
            print(f"Rough estimate for {label}: {steps * per_step / 60:.0f} min")
        return

    model.save_pretrained(f"models/adapter_{name}")
    tok.save_pretrained(f"models/adapter_{name}")
    evaluate(model, tok, name)

    if a.seed == 42:                             # seed repeats are not handed to D
        out = "models/merged_16bit" if a.mode == "full" else "models/merged_16bit_4k"
        model.save_pretrained_merged(out, tok, save_method="merged_16bit")
        print("Merged model for D saved in", out)


if __name__ == "__main__":                       # required on Windows
    main()
