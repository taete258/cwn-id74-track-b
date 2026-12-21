"""Shared utilities for VoiceOfCustomer data preparation, training, and finishing."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

MODEL_ID = "Qwen/Qwen3-4B-Instruct-2507"
SMOKE_MODEL_ID = "Qwen/Qwen2.5-0.5B-Instruct"
DEFAULT_TAG = "hw-74b-2s9utb"
DEFAULT_NONCE = "2s9utb537zf2"

LABELS = ("pos", "neu", "neg", "q")
VALID_LABELS = set(LABELS)
CATEGORY_TO_LABEL = {0: "pos", 1: "neu", 2: "neg", 3: "q"}

MAX_CHARS = 500
TRAIN_EXPECTED_TOTAL = 21628
VAL_EXPECTED_TOTAL = 2404
TRAIN_SAMPLE_SIZE = 8000
VAL_SAMPLE_SIZE = 800

DEFAULT_OUT_DIR = Path.home() / "hw" / "results" / "train"
SMOKE_OUT_DIR = Path("/tmp/voc_smoke/train")

TRAIN_LOG_FIELDS = ["tag", "ts_utc", "step", "epoch", "train_loss", "lr", "gpu_mem_mb"]
VAL_LOG_FIELDS = ["tag", "ts_utc", "epoch", "step", "val_loss", "val_metric"]


def app_root() -> Path:
    """Return the root directory of the app (/workspace/plans/voc/app)."""
    return Path(__file__).resolve().parents[2]


def get_system_prompt(prompt_path: Path | str | None = None) -> str:
    """Read the single source-of-truth system prompt from prompt/system.txt."""
    path = Path(prompt_path) if prompt_path is not None else app_root() / "prompt" / "system.txt"
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"System prompt file is empty: {path}")
    return text


def get_tag() -> str:
    """Return the student/machine tag from STUDENT_TAG env or default hw-74b-2s9utb."""
    return os.environ.get("STUDENT_TAG", "").strip() or DEFAULT_TAG


def get_nonce() -> str:
    """Return NONCE from environment or default 2s9utb."""
    return os.environ.get("NONCE", "").strip() or DEFAULT_NONCE


def compute_seed(nonce: str | None = None) -> int:
    """Compute deterministic SEED from NONCE using the HW-README formula."""
    n = get_nonce() if nonce is None else nonce
    return int(hashlib.sha256(n.encode("utf-8")).hexdigest()[:8], 16)


def truncate_text(text: str, max_chars: int = MAX_CHARS) -> str:
    """Strip leading/trailing whitespace and truncate to max_chars Unicode code points."""
    return text.strip()[:max_chars]


def sha256_text(text: str) -> str:
    """Compute SHA-256 hex digest of UTF-8 text after stripping leading/trailing whitespace."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def sha256_file(path: Path | str) -> tuple[str, int]:
    """Return (sha256_hex, size_bytes) for a file."""
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def select_indices(total: int, count: int, seed: int) -> list[int]:
    """Select sorted row indices using sorted(random.Random(seed).sample(range(total), count))."""
    if count > total:
        raise ValueError(f"Cannot sample {count} rows from total {total}")
    return sorted(random.Random(seed).sample(range(total), count))


def select_train_val_indices(
    seed: int,
    train_total: int = TRAIN_EXPECTED_TOTAL,
    train_count: int = TRAIN_SAMPLE_SIZE,
    val_total: int = VAL_EXPECTED_TOTAL,
    val_count: int = VAL_SAMPLE_SIZE,
    strict_totals: bool = True,
) -> tuple[list[int], list[int]]:
    """Verify split sizes (when strict_totals=True) and select train/val indices."""
    if strict_totals:
        if train_total != TRAIN_EXPECTED_TOTAL:
            raise ValueError(
                f"Expected train split size {TRAIN_EXPECTED_TOTAL}, got {train_total}"
            )
        if val_total != VAL_EXPECTED_TOTAL:
            raise ValueError(
                f"Expected validation split size {VAL_EXPECTED_TOTAL}, got {val_total}"
            )
    return (
        select_indices(train_total, train_count, seed),
        select_indices(val_total, val_count, seed),
    )


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with millisecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def resolve_out_dir(out_dir: str | Path | None, smoke: bool) -> Path:
    """Resolve output directory, ensuring --smoke never writes into ~/hw/results."""
    hw_results = (Path.home() / "hw" / "results").resolve()
    if out_dir is None:
        target = SMOKE_OUT_DIR if smoke else DEFAULT_OUT_DIR
    else:
        target = Path(out_dir).expanduser()
    resolved = target.resolve()
    if smoke and (resolved == hw_results or hw_results in resolved.parents):
        raise ValueError(f"--smoke must not write into {hw_results} (got {resolved})")
    return resolved


def append_csv_row(path: Path | str, fieldnames: Sequence[str], row: dict) -> None:
    """Append a single row to a CSV file, writing header if needed, and flush immediately."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    need_header = not p.exists() or p.stat().st_size == 0
    with open(p, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if need_header:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in fieldnames})
        f.flush()
        os.fsync(f.fileno())


def parse_label_from_raw(raw_text: str) -> str | None:
    """Extract and normalize label string from model JSON output."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()

    candidates = [cleaned]
    m = re.search(r"\{[^{}]*\}", cleaned)
    if m:
        candidates.append(m.group(0))

    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("label"), str):
            return obj["label"].strip().lower()
    return None


def compute_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str | None],
) -> dict[str, float]:
    """Compute macro_f1 (3 dec), recall_neg (3 dec), accuracy_pct (1 dec) per PROBLEM.md."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have the same length")
    total = len(y_true)
    if total == 0:
        return {"macro_f1": 0.0, "recall_neg": 0.0, "accuracy_pct": 0.0}

    present_classes = [c for c in LABELS if c in y_true]
    f1_values: list[float] = []
    tp_neg = 0
    n_neg = 0
    correct = 0

    for t, p in zip(y_true, y_pred):
        norm_p = p if p in VALID_LABELS else None
        if t == "neg":
            n_neg += 1
            if norm_p == "neg":
                tp_neg += 1
        if norm_p is not None and norm_p == t:
            correct += 1

    for c in present_classes:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == c and p != c)
        denom = 2 * tp + fp + fn
        f1 = (2 * tp / denom) if denom > 0 else 0.0
        f1_values.append(f1)

    macro_f1 = round(sum(f1_values) / len(f1_values), 3) if f1_values else 0.0
    recall_neg = round(tp_neg / n_neg, 3) if n_neg > 0 else 0.0
    accuracy_pct = round(correct / total * 100.0, 1)
    return {
        "macro_f1": macro_f1,
        "recall_neg": recall_neg,
        "accuracy_pct": accuracy_pct,
    }


def format_chat_messages(system_prompt: str, text: str, label: str | None = None) -> list[dict[str, str]]:
    """Build chat messages for training or inference."""
    msgs = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": text},
    ]
    if label is not None:
        msgs.append({"role": "assistant", "content": json.dumps({"label": label}, ensure_ascii=False)})
    return msgs


def iter_jsonl(path: Path | str) -> Iterable[dict]:
    """Yield parsed JSON objects from a JSONL file."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)
