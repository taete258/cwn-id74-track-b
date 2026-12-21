"""Prepare VoiceOfCustomer train/validation splits, DATA-CARD.md, split.json, and prompt.md."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from statistics import median

from common import (
    CATEGORY_TO_LABEL,
    LABELS,
    MAX_CHARS,
    TRAIN_EXPECTED_TOTAL,
    TRAIN_SAMPLE_SIZE,
    VAL_EXPECTED_TOTAL,
    VAL_SAMPLE_SIZE,
    compute_seed,
    format_chat_messages,
    get_nonce,
    get_system_prompt,
    get_tag,
    resolve_out_dir,
    select_train_val_indices,
    sha256_text,
    truncate_text,
)

DATASET_ID = "pythainlp/wisesight_sentiment"


def _extract_label(row: dict) -> str:
    cat = row["category"]
    if isinstance(cat, int):
        if cat not in CATEGORY_TO_LABEL:
            raise ValueError(f"Unexpected category id: {cat}")
        return CATEGORY_TO_LABEL[cat]
    label = str(cat).strip().lower()
    if label not in LABELS:
        raise ValueError(f"Unexpected category label: {cat}")
    return label


def _process_split(
    dataset,
    indices: list[int],
    system_prompt: str,
) -> tuple[list[dict], list[dict], dict]:
    """Build split.json entries, JSONL records, and real distribution stats."""
    split_entries: list[dict] = []
    jsonl_records: list[dict] = []
    counts: Counter[str] = Counter()
    lengths: list[int] = []
    truncated_count = 0

    for idx in indices:
        row = dataset[idx]
        raw_text = str(row["texts"])
        stripped = raw_text.strip()
        if len(stripped) > MAX_CHARS:
            truncated_count += 1
        text = truncate_text(raw_text, MAX_CHARS)
        label = _extract_label(row)

        counts[label] += 1
        lengths.append(len(text))

        split_entries.append({"id": int(idx), "sha256": sha256_text(text)})
        jsonl_records.append(
            {
                "id": int(idx),
                "label": label,
                "text": text,
                "messages": format_chat_messages(system_prompt, text, label=label),
            }
        )

    stats = {
        "total": len(indices),
        "counts": {lbl: counts.get(lbl, 0) for lbl in LABELS},
        "truncated": truncated_count,
        "min_len": min(lengths) if lengths else 0,
        "median_len": int(median(lengths)) if lengths else 0,
        "max_len": max(lengths) if lengths else 0,
    }
    return split_entries, jsonl_records, stats


def _write_prompt_md(out_path: Path, system_prompt: str, tag: str) -> None:
    content = (
        f"# Prompt Specification ({tag})\n\n"
        "Source of truth: `prompt/system.txt` (shared across baseline, trained model, and serving).\n\n"
        "## System Prompt\n\n"
        f"```text\n{system_prompt}\n```\n\n"
        "## Chat Message Format\n\n"
        "```json\n"
        "{\n"
        '  "messages": [\n'
        '    {"role": "system", "content": "<contents of prompt/system.txt>"},\n'
        '    {"role": "user", "content": "<customer text (max 500 chars)>"}\n'
        "  ]\n"
        "}\n"
        "```\n\n"
        "Expected assistant output: single JSON object `{\"label\": \"pos|neu|neg|q\"}`.\n"
    )
    out_path.write_text(content, encoding="utf-8")


def _write_data_card(
    out_path: Path,
    tag: str,
    seed: int,
    train_total: int,
    val_total: int,
    train_stats: dict,
    val_stats: dict,
) -> None:
    lines = [
        f"# DATA-CARD ({tag})",
        "",
        f"- **Dataset**: `{DATASET_ID}` (splits `train` and `validation` only; `test` split excluded)",
        f"- **Seed**: `{seed}`",
        f"- **Max characters**: `{MAX_CHARS}` (Unicode code points after `.strip()`)",
        f"- **Source split sizes**: `train={train_total}`, `validation={val_total}`",
        "",
        "## Selected Split Distribution (Actual Counts)",
        "",
        "| Split | Total | `pos` | `neu` | `neg` | `q` | Truncated (>500) | Len (min / median / max) |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for name, st in [("train", train_stats), ("validation", val_stats)]:
        c = st["counts"]
        lines.append(
            f"| {name} | {st['total']} | {c['pos']} | {c['neu']} | {c['neg']} | {c['q']} "
            f"| {st['truncated']} | {st['min_len']} / {st['median_len']} / {st['max_len']} |"
        )
    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepare VoiceOfCustomer dataset splits.")
    ap.add_argument("--out_dir", default=None, help="Output directory (default: ~/hw/results/train)")
    ap.add_argument("--data_dir", default=None, help="Directory for prepared JSONL files (default: <out_dir>/prepared)")
    ap.add_argument("--smoke", action="store_true", help="Smoke mode with small counts and non-~/hw/results output")
    ap.add_argument("--train_n", type=int, default=None, help="Override train sample size (smoke only)")
    ap.add_argument("--val_n", type=int, default=None, help="Override val sample size (smoke only)")
    args = ap.parse_args()

    out_dir = resolve_out_dir(args.out_dir, smoke=args.smoke)
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else (out_dir / "prepared")
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    tag = get_tag()
    nonce = get_nonce()
    seed = compute_seed(nonce)
    system_prompt = get_system_prompt()

    from datasets import load_dataset

    # Never load or access the "test" split; only load "train" and "validation".
    hf_token = os.environ.get("HF_TOKEN") or None
    ds_train = load_dataset(DATASET_ID, split="train", token=hf_token)
    ds_val = load_dataset(DATASET_ID, split="validation", token=hf_token)

    train_total = len(ds_train)
    val_total = len(ds_val)

    if not args.smoke:
        if train_total != TRAIN_EXPECTED_TOTAL or val_total != VAL_EXPECTED_TOTAL:
            raise RuntimeError(
                f"Unexpected dataset sizes: train={train_total} (expected {TRAIN_EXPECTED_TOTAL}), "
                f"validation={val_total} (expected {VAL_EXPECTED_TOTAL})"
            )
        train_count = TRAIN_SAMPLE_SIZE
        val_count = VAL_SAMPLE_SIZE
    else:
        train_count = args.train_n if args.train_n is not None else min(32, train_total)
        val_count = args.val_n if args.val_n is not None else min(16, val_total)

    train_indices, val_indices = select_train_val_indices(
        seed=seed,
        train_total=train_total,
        train_count=train_count,
        val_total=val_total,
        val_count=val_count,
        strict_totals=not args.smoke,
    )

    train_split, train_records, train_stats = _process_split(ds_train, train_indices, system_prompt)
    val_split, val_records, val_stats = _process_split(ds_val, val_indices, system_prompt)

    split_obj = {
        "tag": tag,
        "seed": seed,
        "train": train_split,
        "val": val_split,
    }
    (out_dir / "split.json").write_text(json.dumps(split_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_prompt_md(out_dir / "prompt.md", system_prompt, tag)
    _write_data_card(out_dir / "DATA-CARD.md", tag, seed, train_total, val_total, train_stats, val_stats)

    with open(data_dir / "train.jsonl", "w", encoding="utf-8") as f:
        for rec in train_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(data_dir / "val.jsonl", "w", encoding="utf-8") as f:
        for rec in val_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(
        json.dumps(
            {
                "status": "ok",
                "tag": tag,
                "seed": seed,
                "out_dir": str(out_dir),
                "data_dir": str(data_dir),
                "train_counts": train_stats["counts"],
                "val_counts": val_stats["counts"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
