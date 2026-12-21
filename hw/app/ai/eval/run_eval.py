"""Async evaluation runner for VoiceOfCustomer (hidden eval or validation via NGINX)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from metrics import (
    compute_metrics,
    compute_order,
    extract_label_logprobs,
    get_nonce,
    get_system_prompt,
    get_tag,
    parse_label_from_raw,
    recompute_answer_from_raw,
    truncate_text,
    utc_now_iso,
)

DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_KEY_FILE = Path.home() / ".config" / "voc" / "ai_api_key"
DEFAULT_BASELINE_MODEL = "Qwen/Qwen3-4B-Instruct-2507"
DEFAULT_TRAINED_MODEL = "voc"


def resolve_api_key(api_key: str | None = None, api_key_file: str | Path | None = None) -> str:
    """Resolve API key from CLI arg, AI_API_KEY env, or external key file (never hardcoded)."""
    if api_key and api_key.strip():
        return api_key.strip()
    env_key = os.environ.get("AI_API_KEY", "").strip()
    if env_key:
        return env_key
    key_path = Path(api_key_file).expanduser() if api_key_file else DEFAULT_KEY_FILE
    if key_path.is_file():
        key = key_path.read_text(encoding="utf-8").strip()
        if key:
            return key
    raise RuntimeError(
        "Missing API key: pass --api-key, set AI_API_KEY, or provide --api-key-file"
    )


def load_hidden_eval_items(
    input_dir: Path,
    manifest_path: Path | None,
    nonce: str,
) -> list[dict[str, Any]]:
    """Load <id>.txt UTF-8 items from manifest.csv, truncated to 500 chars, sorted by ORDER."""
    mpath = manifest_path or (input_dir / "manifest.csv")
    if not mpath.is_file():
        raise FileNotFoundError(f"Manifest not found: {mpath}")

    ids: list[str] = []
    with open(mpath, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            item_id = str(row["id"]).strip()
            if item_id:
                ids.append(item_id)

    if not ids:
        raise ValueError(f"No items found in manifest: {mpath}")
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate IDs in manifest: {mpath}")

    ordered_ids = compute_order(ids, nonce)
    items: list[dict[str, Any]] = []
    for item_id in ordered_ids:
        txt_path = input_dir / f"{item_id}.txt"
        if not txt_path.is_file():
            raise FileNotFoundError(f"Missing input text file: {txt_path}")
        raw_text = txt_path.read_text(encoding="utf-8")
        items.append({"id": item_id, "text": truncate_text(raw_text), "truth": None})
    return items


def load_validation_items(
    split_path: Path,
    nonce: str,
    val_jsonl: Path | None = None,
) -> list[dict[str, Any]]:
    """Load validation items matching split.json['val'] sorted by ORDER."""
    if not split_path.is_file():
        raise FileNotFoundError(f"split.json not found: {split_path}")
    split_data = json.loads(split_path.read_text(encoding="utf-8"))
    val_entries = split_data.get("val", [])
    if not val_entries:
        raise ValueError(f"No 'val' entries in split.json: {split_path}")

    expected_sha = {str(entry["id"]): entry["sha256"] for entry in val_entries}
    records_by_id: dict[str, dict[str, Any]] = {}

    if val_jsonl is not None:
        if not val_jsonl.is_file():
            raise FileNotFoundError(f"val.jsonl not found: {val_jsonl}")
        with open(val_jsonl, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                item_id = str(rec["id"])
                if item_id in expected_sha:
                    records_by_id[item_id] = {
                        "id": item_id,
                        "text": truncate_text(str(rec["text"])),
                        "truth": {"label": str(rec["label"]).strip().lower()},
                    }
    else:
        from datasets import load_dataset

        hf_token = os.environ.get("HF_TOKEN") or None
        ds_val = load_dataset("pythainlp/wisesight_sentiment", split="validation", token=hf_token)
        cat_map = {0: "pos", 1: "neu", 2: "neg", 3: "q"}
        for item_id in expected_sha:
            row = ds_val[int(item_id)]
            cat = row["category"]
            label = cat_map[cat] if isinstance(cat, int) else str(cat).strip().lower()
            records_by_id[item_id] = {
                "id": item_id,
                "text": truncate_text(str(row["texts"])),
                "truth": {"label": label},
            }

    missing = [item_id for item_id in expected_sha if item_id not in records_by_id]
    if missing:
        raise ValueError(f"Missing {len(missing)} validation IDs from source (e.g. {missing[:3]})")

    ordered_ids = compute_order(list(expected_sha.keys()), nonce)
    return [records_by_id[item_id] for item_id in ordered_ids]


async def evaluate_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    item: dict[str, Any],
    *,
    url: str,
    api_key: str,
    system_prompt: str,
    model_role: str,
    model_name: str,
    tag: str,
    timeout_s: float,
    allow_missing_logprobs: bool,
) -> dict[str, Any]:
    """Send exactly 1 chat completion request for one item (no retries) and parse raw/answer."""
    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": item["text"]},
        ],
        "temperature": 0,
        "max_tokens": 16,
        "logprobs": True,
        "top_logprobs": 1,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    async with sem:
        t_send = utc_now_iso()
        status = 0
        request_id: str | None = None
        x_upstream: str | None = None
        raw_obj: dict[str, Any] = {"text": "", "logprobs": [], "completion_tokens": 0}
        answer_obj: dict[str, Any] | None = None
        error_msg: str | None = None

        try:
            resp = await client.post(url, json=payload, headers=headers, timeout=timeout_s)
            t_recv = utc_now_iso()
            status = resp.status_code
            request_id = resp.headers.get("X-Request-Id") or None
            x_upstream = resp.headers.get("X-Upstream") or None

            if status != 200:
                raw_obj["text"] = resp.text[:500]
                error_msg = f"http_{status}"
            else:
                try:
                    data = resp.json()
                except ValueError as exc:
                    raw_obj["text"] = resp.text[:500]
                    error_msg = f"invalid_response_json: {exc}"
                else:
                    choices = data.get("choices") or []
                    choice0 = choices[0] if choices else {}
                    msg = choice0.get("message") or {}
                    content = msg.get("content")
                    if content is None:
                        content = ""
                    usage = data.get("usage") or {}
                    comp_tokens = int(usage.get("completion_tokens") or 0)

                    lp_container = choice0.get("logprobs")
                    lp_content = lp_container.get("content") if isinstance(lp_container, dict) else None

                    if isinstance(lp_content, list) and len(lp_content) > 0:
                        label_lps = extract_label_logprobs(str(content), lp_content)
                        raw_obj = {
                            "text": str(content),
                            "logprobs": label_lps,
                            "completion_tokens": comp_tokens,
                        }
                        answer_obj = recompute_answer_from_raw(raw_obj)
                        if answer_obj is None:
                            if parse_label_from_raw(str(content)) is None:
                                error_msg = "invalid_model_json"
                            else:
                                error_msg = "missing_label_logprobs"
                    elif allow_missing_logprobs:
                        raw_obj = {
                            "text": str(content),
                            "logprobs": [],
                            "completion_tokens": comp_tokens,
                        }
                        label = parse_label_from_raw(str(content))
                        if label is not None:
                            answer_obj = {"label": label, "conf_pct": None}
                        else:
                            error_msg = "invalid_model_json"
                    else:
                        raw_obj = {
                            "text": str(content),
                            "logprobs": [],
                            "completion_tokens": comp_tokens,
                        }
                        error_msg = "missing_logprobs"
        except httpx.TimeoutException as exc:
            t_recv = utc_now_iso()
            error_msg = f"timeout: {exc}"
        except httpx.HTTPError as exc:
            t_recv = utc_now_iso()
            error_msg = f"http_client_error: {exc}"
        except Exception as exc:  # noqa: BLE001
            t_recv = utc_now_iso()
            error_msg = f"unexpected_error: {exc}"

    if error_msg is not None:
        answer_obj = None

    row: dict[str, Any] = {
        "tag": tag,
        "id": item["id"],
        "model": model_role,
        "request_id": request_id,
        "x_upstream": x_upstream,
        "t_send": t_send,
        "t_recv": t_recv,
        "status": status,
        "raw": raw_obj,
        "answer": answer_obj,
        "error": error_msg,
    }
    if item.get("truth") is not None:
        row["truth"] = item["truth"]
    return row


async def run_evaluation(
    items: list[dict[str, Any]],
    *,
    out_path: Path,
    base_url: str,
    api_key: str,
    system_prompt: str,
    model_role: str,
    model_name: str,
    tag: str,
    concurrency: int = 4,
    timeout_s: float = 60.0,
    allow_missing_logprobs: bool = False,
    append: bool = False,
) -> list[dict[str, Any]]:
    """Run evaluation over all items concurrently and append each record immediately."""
    if out_path.exists():
        if not append:
            raise FileExistsError(f"Refusing to overwrite existing output file: {out_path}")
        check_append_target(out_path, model_role)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    url = base_url.rstrip("/") + "/v1/chat/completions"
    sem = asyncio.Semaphore(concurrency)
    write_lock = asyncio.Lock()
    results: list[dict[str, Any]] = []

    with open(out_path, "a", encoding="utf-8") as fout:
        async with httpx.AsyncClient() as client:
            async def process_item(item: dict[str, Any]) -> None:
                row = await evaluate_one(
                    client,
                    sem,
                    item,
                    url=url,
                    api_key=api_key,
                    system_prompt=system_prompt,
                    model_role=model_role,
                    model_name=model_name,
                    tag=tag,
                    timeout_s=timeout_s,
                    allow_missing_logprobs=allow_missing_logprobs,
                )
                line = json.dumps(row, ensure_ascii=False) + "\n"
                async with write_lock:
                    fout.write(line)
                    fout.flush()
                    os.fsync(fout.fileno())
                    results.append(row)

            tasks = [asyncio.create_task(process_item(item)) for item in items]
            await asyncio.gather(*tasks)

    return results


def check_append_target(out_path: Path, model_role: str) -> None:
    """--append may only add a model that is not in the file yet (no re-sending items)."""
    with open(out_path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip() and json.loads(line).get("model") == model_role:
                raise FileExistsError(f"{out_path} already has model={model_role}; refusing to append it again")


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Run VoiceOfCustomer evaluation through NGINX.")
    ap.add_argument("--out", required=True, help="Output JSONL path (must NOT already exist)")
    ap.add_argument("--model-role", choices=["baseline", "trained"], required=True, help="Model role for JSONL 'model' field")
    ap.add_argument("--model-name", default=None, help="vLLM served model name sent in HTTP payload")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="NGINX base URL (default: http://127.0.0.1:8080)")
    ap.add_argument("--api-key", default=None, help="API key (or set AI_API_KEY env)")
    ap.add_argument("--api-key-file", default=None, help="Path to file containing API key")
    ap.add_argument("--prompt-file", default=None, help="Path to prompt/system.txt (default: app root prompt/system.txt)")
    ap.add_argument("--input-dir", default=None, help="Directory with <id>.txt hidden eval files")
    ap.add_argument("--manifest", default=None, help="Path to manifest.csv (default: <input-dir>/manifest.csv)")
    ap.add_argument("--split", default=None, help="Path to split.json for validation evaluation")
    ap.add_argument("--val-jsonl", default=None, help="Optional prepared val.jsonl corresponding to split.json")
    ap.add_argument("--nonce", default=None, help="NONCE value (default: NONCE env or 2s9utb)")
    ap.add_argument("--tag", default=None, help="Machine tag (default: STUDENT_TAG env or hw-74b-2s9utb)")
    ap.add_argument("--concurrency", type=int, default=4, help="Concurrent requests (default: 4)")
    ap.add_argument("--timeout", type=float, default=60.0, help="Request timeout in seconds (default: 60)")
    ap.add_argument(
        "--allow-missing-logprobs",
        action="store_true",
        help="Allow servers like fake_vllm that omit logprobs (testing only)",
    )
    ap.add_argument("--append", action="store_true", help="Add another model to an existing JSONL (e.g. baseline into val_predictions.jsonl)")
    return ap


def main() -> None:
    ap = build_arg_parser()
    args = ap.parse_args()

    out_path = Path(args.out).expanduser()
    if out_path.exists():
        if not args.append:
            print(f"Error: refusing to overwrite existing output file: {out_path}", file=sys.stderr)
            sys.exit(1)
        try:
            check_append_target(out_path, args.model_role)
        except FileExistsError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

    nonce = get_nonce(args.nonce)
    tag = get_tag(args.tag)
    system_prompt = get_system_prompt(args.prompt_file)
    api_key = resolve_api_key(args.api_key, args.api_key_file)
    model_name = args.model_name or (
        DEFAULT_BASELINE_MODEL if args.model_role == "baseline" else DEFAULT_TRAINED_MODEL
    )

    if args.input_dir:
        input_dir = Path(args.input_dir).expanduser()
        manifest_path = Path(args.manifest).expanduser() if args.manifest else None
        items = load_hidden_eval_items(input_dir, manifest_path, nonce)
    elif args.split:
        split_path = Path(args.split).expanduser()
        val_jsonl = Path(args.val_jsonl).expanduser() if args.val_jsonl else None
        items = load_validation_items(split_path, nonce, val_jsonl=val_jsonl)
    else:
        print("Error: specify either --input-dir or --split", file=sys.stderr)
        sys.exit(2)

    results = asyncio.run(
        run_evaluation(
            items,
            out_path=out_path,
            base_url=args.base_url,
            api_key=api_key,
            system_prompt=system_prompt,
            model_role=args.model_role,
            model_name=model_name,
            tag=tag,
            concurrency=args.concurrency,
            timeout_s=args.timeout,
            allow_missing_logprobs=args.allow_missing_logprobs,
            append=args.append,
        )
    )

    errors = sum(1 for r in results if r["error"] is not None)
    summary: dict[str, Any] = {
        "status": "ok",
        "out": str(out_path),
        "model": args.model_role,
        "model_name": model_name,
        "total": len(results),
        "errors": errors,
    }
    if results and "truth" in results[0]:
        y_true = [r["truth"]["label"] for r in results]
        y_pred = [r["answer"]["label"] if isinstance(r["answer"], dict) else None for r in results]
        summary["metrics"] = compute_metrics(y_true, y_pred)

    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
