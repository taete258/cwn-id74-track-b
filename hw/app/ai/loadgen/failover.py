"""90-second Track B failover test runner stopping GPU 1 (port 8002) at t=30s via cluster.sh."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import shlex
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

_EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from metrics import (  # noqa: E402
    app_root,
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
from loadgen import next_run_number, run_closed_loop_level  # noqa: E402
from summarize import (  # noqa: E402
    DEFAULT_MEASURE_S,
    DEFAULT_SLO,
    DEFAULT_WARMUP_S,
    load_raw_jsonl,
    summarize_failover_rows,
    summarize_raw_rows,
)


def compute_n_f(c3_capacity: int) -> int:
    """Compute failover concurrency N_f = max(1, floor(c3_capacity * 0.5))."""
    return max(1, math.floor(c3_capacity * 0.5))


def resolve_n_users(
    *,
    n_users: int | None,
    summary_path: Path | None,
    raw_path: Path,
) -> int:
    """Determine N_f from --n-users, summary.json c3.capacity, or loadgen_raw.jsonl."""
    if n_users is not None:
        return max(1, int(n_users))
    if summary_path and summary_path.is_file():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        c3_cap = int(summary.get("c3", {}).get("capacity", 0))
        return compute_n_f(c3_cap)
    if raw_path.is_file():
        summary = summarize_raw_rows(load_raw_jsonl(raw_path))
        c3_cap = int(summary.get("c3", {}).get("capacity", 0))
        return compute_n_f(c3_cap)
    return 1


async def default_stop_gpu1(cluster_sh: Path) -> None:
    """Invoke cluster.sh stop-gpu1 asynchronously and raise on non-zero exit."""
    proc = await asyncio.create_subprocess_exec(
        "bash",
        str(cluster_sh),
        "stop-gpu1",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(
            f"cluster.sh stop-gpu1 failed (rc={proc.returncode}): "
            f"{stderr.decode(errors='replace')} {stdout.decode(errors='replace')}"
        )


async def run_cmd_stop(stop_cmd: str) -> None:
    """Run a custom shell stop command (used for testing or custom cluster controllers)."""
    args = shlex.split(stop_cmd)
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(
            f"stop command failed (rc={proc.returncode}): "
            f"{stderr.decode(errors='replace')} {stdout.decode(errors='replace')}"
        )


async def run_failover(
    *,
    items: list[dict[str, Any]],
    out_raw_path: Path,
    timeline_path: Path,
    base_url: str,
    api_key: str,
    model_name: str,
    system_prompt: str,
    tag: str,
    n_users: int,
    duration_s: float = 90.0,
    stop_at_s: float = 30.0,
    timeout_s: float = 60.0,
    cluster_sh: Path | None = None,
    stopped_upstreams: list[str] | None = None,
    stop_fn: Callable[[], Awaitable[None]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run 90s failover load test, stop GPU 1 at stop_at_s, and write failover_timeline.json."""
    cluster_script = cluster_sh or (app_root() / "ai" / "serve" / "cluster.sh")
    stop_callback = stop_fn or (lambda: default_stop_gpu1(cluster_script))
    upstreams = stopped_upstreams or ["127.0.0.1:8002"]

    stop_state: dict[str, Any] = {"stop_utc": None, "error": None}
    run_num = next_run_number(out_raw_path, "failover", n_users)

    async def on_start_hook(level_start_wall: float) -> None:
        t0_mono = time.monotonic()
        # Wait until stop_at_s after level start, then execute stop_gpu1.
        await asyncio.sleep(max(0.0, stop_at_s))
        # stop_utc = when the stop is issued; stop-gpu1 then waits for vLLM to exit, which can take seconds
        stop_state["stop_utc"] = epoch_to_utc_iso(level_start_wall + (time.monotonic() - t0_mono))
        try:
            await stop_callback()
        except Exception as exc:  # noqa: BLE001
            stop_state["error"] = str(exc)
            raise

    rows, level_start_iso = await run_closed_loop_level(
        items=items,
        out_path=out_raw_path,
        base_url=base_url,
        api_key=api_key,
        model_name=model_name,
        system_prompt=system_prompt,
        tag=tag,
        config_name="failover",
        n=n_users,
        run_num=run_num,
        duration_s=duration_s,
        timeout_s=timeout_s,
        on_start_hook=on_start_hook,
    )

    timeline = {
        "tag": tag,
        "t0_utc": level_start_iso,
        "stop_utc": stop_state["stop_utc"],
        "restart_utc": None,
        "stopped_upstreams": upstreams,
        "n_users": n_users,
    }
    timeline_path.parent.mkdir(parents=True, exist_ok=True)
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    failover_summary = summarize_failover_rows(rows, timeline=timeline)
    return timeline, failover_summary


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Run 90s failover test stopping GPU 1 at t=30s.")
    ap.add_argument("--raw", required=True, help="Output loadgen_raw.jsonl path (appends)")
    ap.add_argument("--timeline", required=True, help="Output failover_timeline.json path")
    ap.add_argument("--input-dir", required=True, help="Directory with <id>.txt hidden eval files")
    ap.add_argument("--manifest", default=None, help="Path to manifest.csv (default: <input-dir>/manifest.csv)")
    ap.add_argument("--summary", default=None, help="Optional existing summary.json to read c3.capacity")
    ap.add_argument("--summary-out", default=None, help="Optional summary.json path to write/update after failover")
    ap.add_argument("--n-users", type=int, default=None, help="Override N_f concurrency (default: max(1, floor(c3_capacity*0.5)))")
    ap.add_argument("--duration", type=float, default=90.0, help="Total failover test duration in seconds (default: 90)")
    ap.add_argument("--stop-at", type=float, default=30.0, help="Seconds after t0 to stop GPU 1 (default: 30)")
    ap.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout in seconds (default: 60)")
    ap.add_argument("--cluster-sh", default=None, help="Path to cluster.sh (default: ai/serve/cluster.sh)")
    ap.add_argument("--stop-cmd", default=None, help="Custom shell command to stop GPU 1 (overrides cluster.sh)")
    ap.add_argument("--stopped-upstream", action="append", default=None, help="Stopped upstream address (default: 127.0.0.1:8002)")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="NGINX base URL (default: http://127.0.0.1:8080)")
    ap.add_argument("--api-key", default=None, help="API key (or set AI_API_KEY env)")
    ap.add_argument("--api-key-file", default=None, help="Path to API key file")
    ap.add_argument("--model-name", default=DEFAULT_TRAINED_MODEL, help="Model name in request payload (default: voc)")
    ap.add_argument("--prompt-file", default=None, help="Path to prompt/system.txt")
    ap.add_argument("--nonce", default=None, help="NONCE value (default: NONCE env or 2s9utb)")
    ap.add_argument("--tag", default=None, help="Machine tag (default: STUDENT_TAG env or hw-74b-2s9utb)")
    ap.add_argument("--warmup-s", type=float, default=DEFAULT_WARMUP_S, help="Warmup seconds for summary-out (default: 10)")
    ap.add_argument("--measure-s", type=float, default=DEFAULT_MEASURE_S, help="Measure seconds for summary-out (default: 60)")
    return ap


def main() -> None:
    ap = build_arg_parser()
    args = ap.parse_args()

    out_raw_path = Path(args.raw).expanduser()
    timeline_path = Path(args.timeline).expanduser()
    summary_in_path = Path(args.summary).expanduser() if args.summary else None
    input_dir = Path(args.input_dir).expanduser()
    manifest_path = Path(args.manifest).expanduser() if args.manifest else None

    nonce = get_nonce(args.nonce)
    tag = get_tag(args.tag)
    system_prompt = get_system_prompt(args.prompt_file)
    api_key = resolve_api_key(args.api_key, args.api_key_file)
    items = load_hidden_eval_items(input_dir, manifest_path, nonce)
    n_users = resolve_n_users(n_users=args.n_users, summary_path=summary_in_path, raw_path=out_raw_path)

    cluster_sh = Path(args.cluster_sh).expanduser() if args.cluster_sh else None
    stop_fn = (lambda: run_cmd_stop(args.stop_cmd)) if args.stop_cmd else None

    timeline, failover_summary = asyncio.run(
        run_failover(
            items=items,
            out_raw_path=out_raw_path,
            timeline_path=timeline_path,
            base_url=args.base_url,
            api_key=api_key,
            model_name=args.model_name,
            system_prompt=system_prompt,
            tag=tag,
            n_users=n_users,
            duration_s=args.duration,
            stop_at_s=args.stop_at,
            timeout_s=args.timeout,
            cluster_sh=cluster_sh,
            stopped_upstreams=args.stopped_upstream,
            stop_fn=stop_fn,
        )
    )

    if args.summary_out:
        summary_out_path = Path(args.summary_out).expanduser()
        summary_out_path.parent.mkdir(parents=True, exist_ok=True)
        raw_rows = load_raw_jsonl(out_raw_path)
        summary_obj = summarize_raw_rows(
            raw_rows,
            timeline=timeline,
            warmup_s=args.warmup_s,
            measure_s=args.measure_s,
            slo=DEFAULT_SLO,
        )
        summary_out_path.write_text(json.dumps(summary_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"status": "ok", "timeline": timeline, "failover": failover_summary}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
