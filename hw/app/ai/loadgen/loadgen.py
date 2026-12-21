"""Closed-loop streaming load generator for Track B (VoiceOfCustomer via NGINX)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

_EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from metrics import (  # noqa: E402
    epoch_to_utc_iso,
    get_nonce,
    get_system_prompt,
    get_tag,
)
from run_eval import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_TRAINED_MODEL,
    load_hidden_eval_items,
    resolve_api_key,
)
from summarize import (  # noqa: E402
    DEFAULT_MEASURE_S,
    DEFAULT_SLO,
    DEFAULT_WARMUP_S,
    load_raw_jsonl,
    summarize_level_rows,
    summarize_raw_rows,
)

TRACK_B_LEVELS = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512]


def next_run_number(out_path: Path, config_name: str, n: int) -> int:
    """Return max existing run + 1 for (config_name, n) in out_path, or 1 if none."""
    if not out_path.is_file():
        return 1
    max_run = 0
    with open(out_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("config") == config_name and int(row.get("n", -1)) == n:
                max_run = max(max_run, int(row.get("run", 1)))
    return max_run + 1


async def send_streaming_request(
    client: httpx.AsyncClient,
    *,
    url: str,
    api_key: str,
    model_name: str,
    system_prompt: str,
    item: dict[str, Any],
    tag: str,
    config_name: str,
    n: int,
    run_num: int,
    user_idx: int,
    level_start_iso: str,
    timeout_s: float = 60.0,
) -> dict[str, Any]:
    """Send one streaming chat-completion request and measure t_start, t_first, t_end, tokens."""
    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": item["text"]},
        ],
        "temperature": 0,
        "max_tokens": 16,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    wall_t0 = time.time()
    mono_t0 = time.monotonic()

    def wall_now() -> float:
        return wall_t0 + (time.monotonic() - mono_t0)

    t_start = wall_t0
    t_first: float | None = None
    t_end: float | None = None
    status = 0
    request_id: str | None = None
    x_upstream: str | None = None
    completion_tokens = 0
    stream_broken = False
    error_msg: str | None = None
    stream_started = False
    done_seen = False

    async def _do_stream() -> None:
        nonlocal status, request_id, x_upstream, t_first, t_end, completion_tokens
        nonlocal stream_broken, error_msg, stream_started, done_seen

        async with client.stream("POST", url, json=payload, headers=headers, timeout=timeout_s) as resp:
            status = resp.status_code
            request_id = (resp.headers.get("X-Request-Id") or "").strip() or None
            raw_upstream = (resp.headers.get("X-Upstream") or "").strip()
            x_upstream = None if not raw_upstream or raw_upstream == "-" else raw_upstream

            if status != 200:
                await resp.aread()
                t_end = wall_now()
                error_msg = f"http_{status}"
                return

            stream_started = True
            async for raw_line in resp.aiter_lines():
                line = raw_line.rstrip("\r")
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    done_seen = True
                    t_end = wall_now()
                    break
                try:
                    chunk = json.loads(data_str)
                except ValueError:
                    continue
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if t_first is None and isinstance(content, str) and len(content) > 0:
                        t_first = wall_now()
                usage = chunk.get("usage")
                if isinstance(usage, dict) and usage.get("completion_tokens") is not None:
                    completion_tokens = int(usage["completion_tokens"])

            if not done_seen:
                stream_broken = True
                t_end = None
                error_msg = "stream_broken_before_done"
            elif completion_tokens < 2:
                error_msg = f"completion_tokens_lt_2:{completion_tokens}"

    try:
        await asyncio.wait_for(_do_stream(), timeout=timeout_s)
    except asyncio.TimeoutError:
        if stream_started:
            stream_broken = True
        t_end = None
        error_msg = f"timeout_{timeout_s}s"
    except httpx.TimeoutException as exc:
        if stream_started:
            stream_broken = True
        t_end = None
        error_msg = f"timeout: {exc}"
    except httpx.HTTPError as exc:
        if stream_started:
            stream_broken = True
        t_end = None
        error_msg = f"http_client_error: {exc}"
    except Exception as exc:  # noqa: BLE001
        if stream_started:
            stream_broken = True
        t_end = None
        error_msg = f"unexpected_error: {exc}"

    return {
        "tag": tag,
        "request_id": request_id,
        "x_upstream": x_upstream,
        "status": status,
        "error": error_msg,
        "config": config_name,
        "n": n,
        "run": run_num,
        "user": user_idx,
        "item_id": item["id"],
        "level_start": level_start_iso,
        "t_start": epoch_to_utc_iso(t_start),
        "t_first": epoch_to_utc_iso(t_first) if t_first is not None else None,
        "t_end": epoch_to_utc_iso(t_end) if t_end is not None else None,
        "completion_tokens": completion_tokens,
        "stream_broken": stream_broken,
    }


async def run_closed_loop_level(
    *,
    items: list[dict[str, Any]],
    out_path: Path,
    base_url: str,
    api_key: str,
    model_name: str,
    system_prompt: str,
    tag: str,
    config_name: str,
    n: int,
    run_num: int | None = None,
    duration_s: float = DEFAULT_WARMUP_S + DEFAULT_MEASURE_S,
    timeout_s: float = 60.0,
    on_start_hook: Callable[[float], Awaitable[None]] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Run N closed-loop users for duration_s seconds and append rows to out_path."""
    if not items:
        raise ValueError("items must be non-empty")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if run_num is None:
        run_num = next_run_number(out_path, config_name, n)

    url = base_url.rstrip("/") + "/v1/chat/completions"
    level_start_wall = time.time()
    level_start_mono = time.monotonic()
    level_start_iso = epoch_to_utc_iso(level_start_wall)
    stop_mono = level_start_mono + duration_s

    write_lock = asyncio.Lock()
    rows: list[dict[str, Any]] = []
    limits = httpx.Limits(
        max_connections=max(n * 2, 1024),
        max_keepalive_connections=max(n * 2, 1024),
    )

    with open(out_path, "a", encoding="utf-8") as fout:
        async with httpx.AsyncClient(limits=limits) as client:
            async def user_worker(user_idx: int) -> None:
                j = 0
                num_items = len(items)
                while time.monotonic() < stop_mono:
                    # Per HW-README.md ("ค่าที่ได้จาก nonce"): user u (0-based) request j (0-based) uses ORDER[(u + j) % len(ORDER)].
                    item = items[(user_idx + j) % num_items]
                    j += 1
                    row = await send_streaming_request(
                        client,
                        url=url,
                        api_key=api_key,
                        model_name=model_name,
                        system_prompt=system_prompt,
                        item=item,
                        tag=tag,
                        config_name=config_name,
                        n=n,
                        run_num=run_num,
                        user_idx=user_idx,
                        level_start_iso=level_start_iso,
                        timeout_s=timeout_s,
                    )
                    line = json.dumps(row, ensure_ascii=False) + "\n"
                    async with write_lock:
                        fout.write(line)
                        fout.flush()
                        os.fsync(fout.fileno())
                        rows.append(row)

            tasks = [asyncio.create_task(user_worker(u)) for u in range(n)]
            if on_start_hook is not None:
                tasks.append(asyncio.create_task(on_start_hook(level_start_wall)))
            await asyncio.gather(*tasks)

    return rows, level_start_iso


async def run_loadgen(
    *,
    items: list[dict[str, Any]],
    out_path: Path,
    base_url: str,
    api_key: str,
    model_name: str,
    system_prompt: str,
    tag: str,
    config_name: str,
    levels: list[int] | None = None,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    timeout_s: float = 60.0,
    slo: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Run Track B concurrency levels sequentially until 2 consecutive SLO fails or all levels complete."""
    level_list = levels if levels is not None else list(TRACK_B_LEVELS)
    duration_s = warmup_s + measure_s
    consecutive_fails = 0
    level_summaries: list[dict[str, Any]] = []

    for n in level_list:
        run_num = next_run_number(out_path, config_name, n)
        rows, _ = await run_closed_loop_level(
            items=items,
            out_path=out_path,
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            system_prompt=system_prompt,
            tag=tag,
            config_name=config_name,
            n=n,
            run_num=run_num,
            duration_s=duration_s,
            timeout_s=timeout_s,
        )
        summary = summarize_level_rows(
            rows,
            n=n,
            run=run_num,
            warmup_s=warmup_s,
            measure_s=measure_s,
            slo=slo,
        )
        level_summaries.append(summary)
        print(json.dumps({"config": config_name, **summary}, ensure_ascii=False), flush=True)

        if summary["pass"]:
            consecutive_fails = 0
        else:
            consecutive_fails += 1
            if consecutive_fails >= 2:
                break

    return level_summaries


def parse_levels(raw_levels: str | None) -> list[int]:
    """Parse comma-separated concurrency levels or return TRACK_B_LEVELS."""
    if not raw_levels:
        return list(TRACK_B_LEVELS)
    return [int(x.strip()) for x in raw_levels.split(",") if x.strip()]


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Run Track B streaming closed-loop load test via NGINX.")
    ap.add_argument("--config", choices=["c1", "c2", "c3"], required=True, help="Serving config (c1, c2, c3)")
    ap.add_argument("--out", required=True, help="Output loadgen_raw.jsonl path (appends)")
    ap.add_argument("--input-dir", required=True, help="Directory with <id>.txt hidden eval files")
    ap.add_argument("--manifest", default=None, help="Path to manifest.csv (default: <input-dir>/manifest.csv)")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="NGINX base URL (default: http://127.0.0.1:8080)")
    ap.add_argument("--api-key", default=None, help="API key (or set AI_API_KEY env)")
    ap.add_argument("--api-key-file", default=None, help="Path to API key file")
    ap.add_argument("--model-name", default=DEFAULT_TRAINED_MODEL, help="Model name in request payload (default: voc)")
    ap.add_argument("--prompt-file", default=None, help="Path to prompt/system.txt")
    ap.add_argument("--nonce", default=None, help="NONCE value (default: NONCE env or 2s9utb)")
    ap.add_argument("--tag", default=None, help="Machine tag (default: STUDENT_TAG env or hw-74b-2s9utb)")
    ap.add_argument("--levels", default=None, help="Comma-separated N levels (default: 1,2,4,8,16,32,64,128,256,512)")
    ap.add_argument("--warmup-s", type=float, default=DEFAULT_WARMUP_S, help="Warm-up seconds per level (default: 10)")
    ap.add_argument("--measure-s", type=float, default=DEFAULT_MEASURE_S, help="Measurement seconds per level (default: 60)")
    ap.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout in seconds (default: 60)")
    ap.add_argument("--summary-out", default=None, help="Optional summary.json output path to update after run")
    return ap


def main() -> None:
    ap = build_arg_parser()
    args = ap.parse_args()

    out_path = Path(args.out).expanduser()
    input_dir = Path(args.input_dir).expanduser()
    manifest_path = Path(args.manifest).expanduser() if args.manifest else None
    nonce = get_nonce(args.nonce)
    tag = get_tag(args.tag)
    system_prompt = get_system_prompt(args.prompt_file)
    api_key = resolve_api_key(args.api_key, args.api_key_file)
    items = load_hidden_eval_items(input_dir, manifest_path, nonce)
    levels = parse_levels(args.levels)

    summaries = asyncio.run(
        run_loadgen(
            items=items,
            out_path=out_path,
            base_url=args.base_url,
            api_key=api_key,
            model_name=args.model_name,
            system_prompt=system_prompt,
            tag=tag,
            config_name=args.config,
            levels=levels,
            warmup_s=args.warmup_s,
            measure_s=args.measure_s,
            timeout_s=args.timeout,
            slo=DEFAULT_SLO,
        )
    )

    if args.summary_out:
        summary_path = Path(args.summary_out).expanduser()
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        raw_rows = load_raw_jsonl(out_path)
        summary_obj = summarize_raw_rows(
            raw_rows,
            warmup_s=args.warmup_s,
            measure_s=args.measure_s,
            slo=DEFAULT_SLO,
        )
        summary_path.write_text(json.dumps(summary_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    passing = [s["n"] for s in summaries if s["pass"]]
    capacity = max(passing) if passing else 0
    print(json.dumps({"status": "ok", "config": args.config, "capacity": capacity, "levels_run": len(summaries)}), flush=True)


if __name__ == "__main__":
    main()
