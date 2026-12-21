"""QLoRA/LoRA fine-tuning of Qwen3-4B-Instruct-2507 for VoiceOfCustomer."""

from __future__ import annotations

import argparse
import json
import os
import random
import tarfile
import time
from pathlib import Path

import torch
from torch.utils.data import DataLoader, Dataset
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    Trainer,
    TrainerCallback,
    TrainingArguments,
    set_seed,
)
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

from common import (
    MODEL_ID,
    SMOKE_MODEL_ID,
    TRAIN_LOG_FIELDS,
    VAL_LOG_FIELDS,
    append_csv_row,
    compute_metrics,
    compute_seed,
    get_tag,
    iter_jsonl,
    parse_label_from_raw,
    resolve_out_dir,
    utc_now_iso,
)


def build_example(tok, messages: list[dict[str, str]], max_length: int = 1024) -> dict:
    """Tokenize one conversation; labels = -100 everywhere except assistant replies."""
    full = tok.apply_chat_template(messages, tokenize=False)
    spans: list[tuple[int, int]] = []
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        start = len(tok.apply_chat_template(messages[:i], tokenize=False, add_generation_prompt=True))
        end = len(tok.apply_chat_template(messages[: i + 1], tokenize=False))
        spans.append((start, end))

    enc = tok(
        full,
        return_offsets_mapping=True,
        add_special_tokens=False,
        truncation=True,
        max_length=max_length,
    )
    labels = []
    for tid, (s, _e) in zip(enc["input_ids"], enc["offset_mapping"]):
        inside = any(a <= s < b for a, b in spans)
        labels.append(tid if inside else -100)
    return {"input_ids": enc["input_ids"], "labels": labels}


class ChatDataset(Dataset):
    """Dataset of chat examples with assistant-only loss masking."""

    def __init__(self, path: Path, tok):
        rows = list(iter_jsonl(path))
        self.rows = rows
        self.items = [build_example(tok, r["messages"]) for r in rows]

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i: int) -> dict:
        return self.items[i]


def collate_fn(batch: list[dict], pad_id: int) -> dict:
    """Pad variable-length sequences to batch max length."""
    max_len = max(len(b["input_ids"]) for b in batch)
    ids = torch.full((len(batch), max_len), pad_id, dtype=torch.long)
    lab = torch.full((len(batch), max_len), -100, dtype=torch.long)
    att = torch.zeros((len(batch), max_len), dtype=torch.long)
    for k, b in enumerate(batch):
        length = len(b["input_ids"])
        ids[k, :length] = torch.tensor(b["input_ids"], dtype=torch.long)
        lab[k, :length] = torch.tensor(b["labels"], dtype=torch.long)
        att[k, :length] = 1
    return {"input_ids": ids, "labels": lab, "attention_mask": att}


@torch.no_grad()
def evaluate_validation(
    model,
    tok,
    val_ds: ChatDataset,
    eval_batch_size: int = 16,
    max_new_tokens: int = 16,
) -> tuple[float, float]:
    """Compute validation cross-entropy loss and greedy macro_f1 (max_new_tokens=16)."""
    was_training = model.training
    model.eval()
    device = next(model.parameters()).device

    # 1. Validation loss
    val_loader = DataLoader(
        val_ds,
        batch_size=eval_batch_size,
        shuffle=False,
        collate_fn=lambda b: collate_fn(b, tok.pad_token_id),
    )
    total_loss = 0.0
    total_batches = 0
    for batch in val_loader:
        batch = {k: v.to(device) for k, v in batch.items()}
        out = model(**batch)
        total_loss += float(out.loss.detach().cpu())
        total_batches += 1
    val_loss = total_loss / max(1, total_batches)

    # 2. Greedy generation for macro_f1
    prompts = [
        tok.apply_chat_template(r["messages"][:2], tokenize=False, add_generation_prompt=True)
        for r in val_ds.rows
    ]
    y_true = [r["label"] for r in val_ds.rows]
    y_pred: list[str | None] = []

    orig_padding_side = tok.padding_side
    tok.padding_side = "left"
    try:
        for start in range(0, len(prompts), eval_batch_size):
            chunk = prompts[start : start + eval_batch_size]
            enc = tok(
                chunk,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=1024,
            ).to(device)
            gen_ids = model.generate(
                **enc,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tok.pad_token_id,
                eos_token_id=tok.eos_token_id,
            )
            prompt_len = enc["input_ids"].shape[1]
            for row_ids in gen_ids:
                raw = tok.decode(row_ids[prompt_len:], skip_special_tokens=True)
                y_pred.append(parse_label_from_raw(raw))
    finally:
        tok.padding_side = orig_padding_side

    metrics = compute_metrics(y_true, y_pred)
    if was_training:
        model.train()
    return round(val_loss, 6), metrics["macro_f1"]


class VocTrainerCallback(TrainerCallback):
    """Logs every optimizer step, evaluates macro_f1 per epoch, and enforces time limit."""

    def __init__(
        self,
        tag: str,
        out_dir: Path,
        tok,
        val_ds: ChatDataset,
        eval_batch_size: int,
        max_minutes: float,
        start_time: float,
    ):
        self.tag = tag
        self.out_dir = out_dir
        self.train_log_path = out_dir / "train-log.csv"
        self.val_log_path = out_dir / "val-log.csv"
        self.adapter_dir = out_dir / "adapter"
        self.tok = tok
        self.val_ds = val_ds
        self.eval_batch_size = eval_batch_size
        self.max_seconds = max_minutes * 60.0
        self.start_time = start_time
        self.best_val_metric = -1.0
        self.best_epoch = 0
        self.evaluated_epochs: set[int] = set()
        self.timed_out = False

    def on_log(self, args, state, control, logs=None, **kwargs):
        if not logs or "loss" not in logs:
            return
        gpu_mem_mb = (
            round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
            if torch.cuda.is_available()
            else 0.0
        )
        row = {
            "tag": self.tag,
            "ts_utc": utc_now_iso(),
            "step": state.global_step,
            "epoch": round(float(logs.get("epoch", state.epoch or 0.0)), 4),
            "train_loss": round(float(logs["loss"]), 6),
            "lr": logs.get("learning_rate", ""),
            "gpu_mem_mb": gpu_mem_mb,
        }
        append_csv_row(self.train_log_path, TRAIN_LOG_FIELDS, row)

    def on_step_end(self, args, state, control, **kwargs):
        if (time.time() - self.start_time) >= self.max_seconds:
            self.timed_out = True
            control.should_training_stop = True

    def run_epoch_eval(self, model, epoch_num: int, step: int) -> None:
        val_loss, val_metric = evaluate_validation(
            model, self.tok, self.val_ds, eval_batch_size=self.eval_batch_size, max_new_tokens=16
        )
        row = {
            "tag": self.tag,
            "ts_utc": utc_now_iso(),
            "epoch": epoch_num,
            "step": step,
            "val_loss": val_loss,
            "val_metric": val_metric,
        }
        append_csv_row(self.val_log_path, VAL_LOG_FIELDS, row)
        self.evaluated_epochs.add(epoch_num)
        if val_metric >= self.best_val_metric:
            self.best_val_metric = val_metric
            self.best_epoch = epoch_num
            self.adapter_dir.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(self.adapter_dir)
            self.tok.save_pretrained(self.adapter_dir)

    def on_epoch_end(self, args, state, control, model=None, **kwargs):
        if model is None:
            return
        epoch_num = max(1, int(round(state.epoch or len(self.evaluated_epochs) + 1)))
        self.run_epoch_eval(model, epoch_num=epoch_num, step=state.global_step)


def package_adapter(adapter_dir: Path, tar_path: Path) -> None:
    """Create adapter.tar.gz from adapter_dir contents."""
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "w:gz") as tar:
        for item in sorted(adapter_dir.iterdir()):
            tar.add(item, arcname=item.name)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train QLoRA/LoRA adapter for VoiceOfCustomer.")
    ap.add_argument("--out_dir", default=None, help="Output directory (default: ~/hw/results/train)")
    ap.add_argument("--data_dir", default=None, help="Prepared data directory (default: <out_dir>/prepared)")
    ap.add_argument("--model_id", default=None, help="Base model ID")
    ap.add_argument("--method", choices=["qlora", "lora"], default="qlora")
    ap.add_argument("--lora_rank", type=int, default=16)
    ap.add_argument("--epochs", type=int, default=None)
    ap.add_argument("--batch_size", type=int, default=4, help="Per-device train batch size")
    ap.add_argument("--grad_accum", type=int, default=4, help="Gradient accumulation steps")
    ap.add_argument("--eval_batch_size", type=int, default=16)
    ap.add_argument("--learning_rate", type=float, default=2e-4)
    ap.add_argument("--warmup_steps", type=int, default=20)
    ap.add_argument(
        "--max_minutes",
        type=float,
        default=float(os.environ.get("TRAIN_MAX_MINUTES", "45")),
        help="Auto-stop before this many minutes (default: 45 or TRAIN_MAX_MINUTES env)",
    )
    ap.add_argument("--smoke", action="store_true", help="Smoke mode with small model and non-~/hw/results output")
    args = ap.parse_args()

    out_dir = resolve_out_dir(args.out_dir, smoke=args.smoke)
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else (out_dir / "prepared")
    out_dir.mkdir(parents=True, exist_ok=True)

    model_id = args.model_id or (SMOKE_MODEL_ID if args.smoke else MODEL_ID)
    epochs = args.epochs if args.epochs is not None else (1 if args.smoke else 2)
    effective_batch_size = args.batch_size * args.grad_accum

    tag = get_tag()
    seed = compute_seed()
    random.seed(seed)
    set_seed(seed)

    # Reset logs for a clean run
    for fname in ("train-log.csv", "val-log.csv"):
        p = out_dir / fname
        if p.exists():
            p.unlink()

    config_path = out_dir / "train-config.json"
    train_config = {
        "tag": tag,
        "base_model": model_id,
        "method": args.method,
        "seed": seed,
        "epochs": epochs,
        "batch_size": effective_batch_size,
        "per_device_batch_size": args.batch_size,
        "gradient_accumulation_steps": args.grad_accum,
        "learning_rate": args.learning_rate,
        "lora_rank": args.lora_rank,
        "warmup_steps": args.warmup_steps,
        "max_tokens": 16,
        "gpus": 1,
        "selected_checkpoint": None,
    }
    config_path.write_text(json.dumps(train_config, ensure_ascii=False, indent=2), encoding="utf-8")

    hf_token = os.environ.get("HF_TOKEN") or None
    tok = AutoTokenizer.from_pretrained(model_id, token=hf_token)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    train_ds = ChatDataset(data_dir / "train.jsonl", tok)
    val_ds = ChatDataset(data_dir / "val.jsonl", tok)

    has_cuda = torch.cuda.is_available()
    use_bf16 = has_cuda and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if use_bf16 else (torch.float16 if has_cuda else torch.float32)

    model_kwargs: dict = {"token": hf_token, "torch_dtype": dtype}
    if args.method == "qlora" and has_cuda:
        model_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=dtype,
        )
        model_kwargs["device_map"] = {"": 0}
    elif has_cuda:
        model_kwargs["device_map"] = {"": 0}

    model = AutoModelForCausalLM.from_pretrained(model_id, **model_kwargs)
    if args.method == "qlora" and has_cuda:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)

    lora_cfg = LoraConfig(
        r=args.lora_rank,
        lora_alpha=args.lora_rank * 2,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    ckpt_dir = out_dir / "checkpoints"
    train_args = TrainingArguments(
        output_dir=str(ckpt_dir),
        seed=seed,
        data_seed=seed,
        num_train_epochs=epochs,
        learning_rate=args.learning_rate,
        warmup_steps=args.warmup_steps,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        bf16=use_bf16,
        fp16=(has_cuda and not use_bf16),
        gradient_checkpointing=has_cuda,
        gradient_checkpointing_kwargs={"use_reentrant": False} if has_cuda else None,
        logging_steps=1,
        eval_strategy="no",
        save_strategy="no",
        report_to="none",
        remove_unused_columns=False,
        dataloader_num_workers=0,
    )

    start_time = time.time()
    cb = VocTrainerCallback(
        tag=tag,
        out_dir=out_dir,
        tok=tok,
        val_ds=val_ds,
        eval_batch_size=args.eval_batch_size,
        max_minutes=args.max_minutes,
        start_time=start_time,
    )

    trainer = Trainer(
        model=model,
        args=train_args,
        train_dataset=train_ds,
        data_collator=lambda b: collate_fn(b, tok.pad_token_id),
        callbacks=[cb],
    )

    if has_cuda:
        torch.cuda.reset_peak_memory_stats()

    trainer.train()
    train_seconds = round(time.time() - start_time, 2)

    # If stopped mid-epoch before any epoch evaluation ran, evaluate once now.
    if not cb.evaluated_epochs:
        epoch_num = max(1, int(round(trainer.state.epoch or 1)))
        cb.run_epoch_eval(trainer.model, epoch_num=epoch_num, step=trainer.state.global_step)

    adapter_dir = out_dir / "adapter"
    if not adapter_dir.exists():
        adapter_dir.mkdir(parents=True, exist_ok=True)
        trainer.model.save_pretrained(adapter_dir)
        tok.save_pretrained(adapter_dir)

    tar_path = out_dir / "weights" / "adapter.tar.gz"
    package_adapter(adapter_dir, tar_path)

    train_config["selected_checkpoint"] = f"epoch-{cb.best_epoch}"
    config_path.write_text(json.dumps(train_config, ensure_ascii=False, indent=2), encoding="utf-8")

    run_state = {
        "tag": tag,
        "train_seconds": train_seconds,
        "best_epoch": cb.best_epoch,
        "best_val_metric": cb.best_val_metric,
        "global_step": trainer.state.global_step,
        "timed_out": cb.timed_out,
    }
    (out_dir / "run_state.json").write_text(json.dumps(run_state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "ok", **run_state, "adapter_tar": str(tar_path)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
