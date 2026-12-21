"""Evaluation metrics, NONCE ordering, and logprob-based answer parsing for VoiceOfCustomer."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

LABELS = ("pos", "neu", "neg", "q")
VALID_LABELS = set(LABELS)
DEFAULT_TAG = "hw-74b-2s9utb"
DEFAULT_NONCE = "2s9utb537zf2"
MAX_CHARS = 500

_LABEL_SPAN_RE = re.compile(r'"label"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"')


def app_root() -> Path:
    """Return the VoiceOfCustomer app root directory."""
    return Path(__file__).resolve().parents[2]


def get_system_prompt(prompt_path: Path | str | None = None) -> str:
    """Read the single source-of-truth system prompt from prompt/system.txt."""
    path = Path(prompt_path) if prompt_path is not None else app_root() / "prompt" / "system.txt"
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"System prompt file is empty: {path}")
    return text


def get_tag(tag: str | None = None) -> str:
    """Resolve machine/student tag from argument, STUDENT_TAG env, or hw-74b-2s9utb."""
    if tag and tag.strip():
        return tag.strip()
    return os.environ.get("STUDENT_TAG", "").strip() or DEFAULT_TAG


def get_nonce(nonce: str | None = None) -> str:
    """Resolve NONCE from argument, NONCE env, or 2s9utb."""
    if nonce and nonce.strip():
        return nonce.strip()
    return os.environ.get("NONCE", "").strip() or DEFAULT_NONCE


def compute_seed(nonce: str | None = None) -> int:
    """Compute deterministic SEED from NONCE per HW-README.md."""
    n = get_nonce(nonce)
    return int(hashlib.sha256(n.encode("utf-8")).hexdigest()[:8], 16)


def compute_order(ids: Sequence[str | int], nonce: str | None = None) -> list[str]:
    """Sort item IDs deterministically using sha256(f'{NONCE}:{id}').hexdigest()."""
    n = get_nonce(nonce)
    str_ids = [str(item_id) for item_id in ids]
    return sorted(str_ids, key=lambda i: hashlib.sha256(f"{n}:{i}".encode("utf-8")).hexdigest())


def truncate_text(text: str, max_chars: int = MAX_CHARS) -> str:
    """Strip leading/trailing whitespace and truncate to max_chars Unicode code points."""
    return text.strip()[:max_chars]


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 millisecond format."""
    return epoch_to_utc_iso(datetime.now(timezone.utc).timestamp())


def epoch_to_utc_iso(ts: float) -> str:
    """Format a UTC epoch timestamp (seconds) as YYYY-MM-DDTHH:MM:SS.mmmZ."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_utc_iso(value: str | int | float | None) -> float | None:
    """Parse an ISO-8601 UTC timestamp (or numeric epoch seconds/ms) to UTC epoch seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num / 1000.0 if num > 1e12 else num
    text = str(value).strip()
    if not text:
        return None
    try:
        num = float(text)
        return num / 1000.0 if num > 1e12 else num
    except ValueError:
        pass
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def parse_label_from_raw(raw_text: str) -> str | None:
    """Parse strict JSON object {'label': '...'} and return stripped lower-case label."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    try:
        obj = json.loads(raw_text.strip())
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("label"), str):
        return None
    return obj["label"].strip().lower()


def _token_logprob_value(entry: dict[str, Any]) -> float | None:
    """Extract logprob float from an OpenAI/vLLM token logprob entry."""
    if not isinstance(entry, dict):
        return None
    val = entry.get("logprob")
    if val is None and isinstance(entry.get("top_logprobs"), list) and entry["top_logprobs"]:
        val = entry["top_logprobs"][0].get("logprob")
    if val is None or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        return None
    return float(val)


def extract_label_logprobs(content: str, token_entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select the ordered token logprob entries overlapping the JSON 'label' value span."""
    if not isinstance(content, str) or not isinstance(token_entries, Sequence):
        return []
    match = _LABEL_SPAN_RE.search(content)
    if not match:
        return []
    label_start, label_end = match.span(1)
    if label_end <= label_start:
        return []

    selected: list[dict[str, Any]] = []
    offset = 0
    for entry in token_entries:
        if not isinstance(entry, dict):
            return []
        token = entry.get("token")
        lp = _token_logprob_value(entry)
        if not isinstance(token, str) or lp is None:
            return []
        start = offset
        offset += len(token)
        if start < label_end and offset > label_start:
            selected.append({"token": token, "logprob": lp})
    return selected


def conf_pct_from_logprobs(content: str, token_entries: Sequence[dict[str, Any]]) -> int | None:
    """Compute floor(exp(sum(label-token logprobs)) * 100) clamped to [0, 100]."""
    selected = extract_label_logprobs(content, token_entries)
    if not selected:
        return None
    total_lp = sum(item["logprob"] for item in selected)
    if not math.isfinite(total_lp):
        return None
    pct = math.floor(math.exp(total_lp) * 100.0)
    return max(0, min(100, int(pct)))


def recompute_answer_from_raw(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Recompute {'label', 'conf_pct'} from a predictions.jsonl 'raw' object."""
    if not isinstance(raw, dict):
        return None
    raw_text = raw.get("text")
    label = parse_label_from_raw(raw_text)
    if label is None:
        return None

    lp_entries = raw.get("logprobs")
    if not isinstance(lp_entries, list) or len(lp_entries) == 0:
        return None

    # Validate entry shapes and handle both full-text logprobs and label-only logprobs.
    cleaned: list[dict[str, Any]] = []
    for entry in lp_entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("token"), str):
            return None
        lp = _token_logprob_value(entry)
        if lp is None:
            return None
        cleaned.append({"token": entry["token"], "logprob": lp})

    joined = "".join(item["token"] for item in cleaned)
    if _LABEL_SPAN_RE.search(joined):
        conf_pct = conf_pct_from_logprobs(joined, cleaned)
        if conf_pct is None:
            return None
    else:
        total_lp = sum(item["logprob"] for item in cleaned)
        if not math.isfinite(total_lp):
            return None
        conf_pct = max(0, min(100, int(math.floor(math.exp(total_lp) * 100.0))))

    return {"label": label, "conf_pct": conf_pct}


def compute_detailed_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str | None],
) -> dict[str, Any]:
    """Compute macro_f1 (3 dec), recall_neg (3 dec), accuracy_pct (1 dec), and per-class stats."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have the same length")
    total = len(y_true)
    if total == 0:
        return {
            "total": 0,
            "macro_f1": 0.0,
            "recall_neg": 0.0,
            "accuracy_pct": 0.0,
            "per_class": {},
        }

    norm_preds = [p.strip().lower() if isinstance(p, str) and p.strip().lower() in VALID_LABELS else None for p in y_pred]
    present_classes = [c for c in LABELS if c in y_true]

    per_class: dict[str, dict[str, Any]] = {}
    f1_values: list[float] = []
    for c in present_classes:
        tp = sum(1 for t, p in zip(y_true, norm_preds) if t == c and p == c)
        fp = sum(1 for t, p in zip(y_true, norm_preds) if t != c and p == c)
        fn = sum(1 for t, p in zip(y_true, norm_preds) if t == c and p != c)
        denom = 2 * tp + fp + fn
        f1 = (2 * tp / denom) if denom > 0 else 0.0
        f1_values.append(f1)
        per_class[c] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "support": tp + fn,
            "f1": round(f1, 3),
        }

    n_neg = sum(1 for t in y_true if t == "neg")
    tp_neg = sum(1 for t, p in zip(y_true, norm_preds) if t == "neg" and p == "neg")
    correct = sum(1 for t, p in zip(y_true, norm_preds) if p is not None and p == t)

    macro_f1 = round(sum(f1_values) / len(f1_values), 3) if f1_values else 0.0
    recall_neg = round(tp_neg / n_neg, 3) if n_neg > 0 else 0.0
    accuracy_pct = round(correct / total * 100.0, 1)

    return {
        "total": total,
        "macro_f1": macro_f1,
        "recall_neg": recall_neg,
        "accuracy_pct": accuracy_pct,
        "per_class": per_class,
    }


def compute_metrics(y_true: Sequence[str], y_pred: Sequence[str | None]) -> dict[str, float]:
    """Compute macro_f1, recall_neg, and accuracy_pct matching PROBLEM.md section 6."""
    d = compute_detailed_metrics(y_true, y_pred)
    return {
        "macro_f1": d["macro_f1"],
        "recall_neg": d["recall_neg"],
        "accuracy_pct": d["accuracy_pct"],
    }


def evaluate_predictions_file(
    predictions_path: Path | str,
    truth_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compute metrics from a predictions JSONL file (using embedded 'truth' or truth_map)."""
    y_true: list[str] = []
    y_pred: list[str | None] = []
    with open(predictions_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            item_id = str(row["id"])
            if truth_map is not None:
                if item_id not in truth_map:
                    raise KeyError(f"Missing truth label for id={item_id}")
                t_label = truth_map[item_id]
            else:
                truth_obj = row.get("truth")
                if not isinstance(truth_obj, dict) or not isinstance(truth_obj.get("label"), str):
                    raise ValueError(f"Row id={item_id} has no truth.label and no truth_map provided")
                t_label = truth_obj["label"].strip().lower()
            ans = row.get("answer")
            p_label = ans.get("label") if isinstance(ans, dict) else None
            y_true.append(t_label)
            y_pred.append(p_label)
    return compute_detailed_metrics(y_true, y_pred)


def main() -> None:
    ap = argparse.ArgumentParser(description="Compute VoiceOfCustomer evaluation metrics.")
    ap.add_argument("--predictions", required=True, help="Path to predictions/val_predictions JSONL")
    ap.add_argument("--truth-json", default=None, help="Optional JSON mapping {id: label} or {id: {label}}")
    args = ap.parse_args()

    truth_map = None
    if args.truth_json:
        raw_map = json.loads(Path(args.truth_json).read_text(encoding="utf-8"))
        truth_map = {
            str(k): (v["label"] if isinstance(v, dict) else str(v)).strip().lower()
            for k, v in raw_map.items()
        }
    result = evaluate_predictions_file(args.predictions, truth_map=truth_map)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
