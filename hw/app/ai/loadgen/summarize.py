"""Summarize loadgen_raw.jsonl and failover_timeline.json into summary.json (Track B)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Allow importing timestamp helpers from ai/eval/metrics.py without duplicating code.
_EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from metrics import parse_utc_iso  # noqa: E402

DEFAULT_SLO = {
    "ttft_p95_ms": 2000,
    "speed_p5_tps": 15.0,
    "error_rate_pct": 1.0,
}

DEFAULT_WARMUP_S = 10.0
DEFAULT_MEASURE_S = 60.0


def nearest_rank(values: list[float], q: float) -> float:
    """Compute nearest-rank percentile: xs[ceil(q * len(xs)) - 1]."""
    if not values:
        raise ValueError("Cannot compute percentile of empty list")
    xs = sorted(values)
    idx = math.ceil(q * len(xs)) - 1
    idx = max(0, min(len(xs) - 1, idx))
    return float(xs[idx])


def is_row_error(row: dict[str, Any]) -> bool:
    """Return True if a Track B loadgen request counts as an error per HW-README.md."""
    if row.get("error") is not None:
        return True
    if row.get("status") != 200:
        return True
    if bool(row.get("stream_broken")):
        return True
    comp_tokens = row.get("completion_tokens")
    if not isinstance(comp_tokens, int) or comp_tokens < 2:
        return True
    if row.get("t_start") is None or row.get("t_first") is None or row.get("t_end") is None:
        return True
    return False


def summarize_level_rows(
    rows: list[dict[str, Any]],
    *,
    n: int,
    run: int,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    slo: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute Track B summary metrics for one (config, n, run) level."""
    slo_cfg = {**DEFAULT_SLO, **(slo or {})}
    if not rows:
        return {
            "n": n,
            "run": run,
            "requests": 0,
            "error_rate_pct": 100.0,
            "throughput_rps": 0.0,
            "ttft_p95_ms": None,
            "speed_p5_tps": None,
            "tokens_per_s": 0.0,
            "pass": False,
        }

    level_starts = [parse_utc_iso(r.get("level_start")) for r in rows]
    valid_starts = [t for t in level_starts if t is not None]
    if not valid_starts:
        raise ValueError(f"Level n={n} run={run} has no valid level_start")
    level_start = min(valid_starts)
    win_start = level_start + warmup_s
    win_end = win_start + measure_s

    measured: list[dict[str, Any]] = []
    for r in rows:
        t_start = parse_utc_iso(r.get("t_start"))
        if t_start is None:
            continue
        if win_start <= t_start < win_end:
            measured.append(r)

    req_count = len(measured)
    if req_count == 0:
        return {
            "n": n,
            "run": run,
            "requests": 0,
            "error_rate_pct": 100.0,
            "throughput_rps": 0.0,
            "ttft_p95_ms": None,
            "speed_p5_tps": None,
            "tokens_per_s": 0.0,
            "pass": False,
        }

    errors = 0
    ttfts_ms: list[float] = []
    speeds_tps: list[float] = []
    total_tokens = 0

    for r in measured:
        if is_row_error(r):
            errors += 1
            continue
        t_start = parse_utc_iso(r["t_start"])
        t_first = parse_utc_iso(r["t_first"])
        t_end = parse_utc_iso(r["t_end"])
        assert t_start is not None and t_first is not None and t_end is not None
        comp_tokens = int(r["completion_tokens"])

        ttft_ms = max(0.0, (t_first - t_start) * 1000.0)
        gen_s = max(t_end - t_first, 0.001)
        speed_tps = (comp_tokens - 1) / gen_s

        ttfts_ms.append(ttft_ms)
        speeds_tps.append(speed_tps)
        total_tokens += comp_tokens

    error_rate_pct = round(errors / req_count * 100.0, 4)
    success_count = len(ttfts_ms)
    throughput_rps = round(success_count / measure_s, 4)
    tokens_per_s = round(total_tokens / measure_s, 4)

    if success_count == 0:
        return {
            "n": n,
            "run": run,
            "requests": req_count,
            "error_rate_pct": error_rate_pct,
            "throughput_rps": 0.0,
            "ttft_p95_ms": None,
            "speed_p5_tps": None,
            "tokens_per_s": 0.0,
            "pass": False,
        }

    ttft_p95_ms = round(nearest_rank(ttfts_ms, 0.95), 2)
    speed_p5_tps = round(nearest_rank(speeds_tps, 0.05), 2)
    passed = (
        ttft_p95_ms <= float(slo_cfg["ttft_p95_ms"])
        and speed_p5_tps >= float(slo_cfg["speed_p5_tps"])
        and error_rate_pct < float(slo_cfg["error_rate_pct"])
    )

    return {
        "n": n,
        "run": run,
        "requests": req_count,
        "error_rate_pct": error_rate_pct,
        "throughput_rps": throughput_rps,
        "ttft_p95_ms": ttft_p95_ms,
        "speed_p5_tps": speed_p5_tps,
        "tokens_per_s": tokens_per_s,
        "pass": passed,
    }


def summarize_failover_rows(
    rows: list[dict[str, Any]],
    timeline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute Track B failover counts in [0, 30), [30, 40), [40, 90) windows."""
    if not rows:
        n_users = int(timeline["n_users"]) if timeline and timeline.get("n_users") is not None else 0
        return {
            "n_users": n_users,
            "errors_0_30": 0,
            "errors_30_40": 0,
            "errors_40_90": 0,
            "stream_broken_0_30": 0,
            "stream_broken_30_40": 0,
            "stream_broken_40_90": 0,
            "pass": False,
        }

    min_run = min(int(r.get("run", 1)) for r in rows)
    run_rows = [r for r in rows if int(r.get("run", 1)) == min_run]

    t0 = parse_utc_iso(timeline.get("t0_utc")) if timeline else None
    if t0 is None:
        starts = [parse_utc_iso(r.get("level_start")) for r in run_rows]
        valid = [s for s in starts if s is not None]
        if not valid:
            raise ValueError("Failover rows missing level_start and timeline missing t0_utc")
        t0 = min(valid)

    stop_ts = parse_utc_iso(timeline.get("stop_utc")) if timeline else None
    if stop_ts is None:
        stop_ts = t0 + 30.0

    counts = {
        "errors_0_30": 0,
        "errors_30_40": 0,
        "errors_40_90": 0,
        "stream_broken_0_30": 0,
        "stream_broken_30_40": 0,
        "stream_broken_40_90": 0,
    }

    for r in run_rows:
        t_start = parse_utc_iso(r.get("t_start"))
        if t_start is None:
            continue
        t_end = parse_utc_iso(r.get("t_end"))
        rel = t_start - t0
        if rel < -0.05 or rel >= 90.0:
            continue

        if rel < 30.0:
            # Requests started before 30s that were still unfinished when upstream stopped belong to [30, 40).
            if t_start < stop_ts and (t_end is None or t_end >= stop_ts):
                bucket = "30_40"
            else:
                bucket = "0_30"
        elif rel < 40.0:
            bucket = "30_40"
        else:
            bucket = "40_90"

        if is_row_error(r):
            counts[f"errors_{bucket}"] += 1
        if bool(r.get("stream_broken")):
            counts[f"stream_broken_{bucket}"] += 1

    n_users = (
        int(timeline["n_users"])
        if timeline and timeline.get("n_users") is not None
        else int(run_rows[0]["n"])
    )
    return {
        "n_users": n_users,
        **counts,
        "pass": counts["errors_40_90"] == 0,
    }


def load_raw_jsonl(path: Path | str) -> list[dict[str, Any]]:
    """Load all rows from loadgen_raw.jsonl."""
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def summarize_raw_rows(
    rows: list[dict[str, Any]],
    *,
    timeline: dict[str, Any] | None = None,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    slo: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Produce full summary.json structure from parsed loadgen_raw rows (first run per level)."""
    slo_cfg = {**DEFAULT_SLO, **(slo or {})}
    grouped: dict[str, dict[int, dict[int, list[dict[str, Any]]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    failover_rows: list[dict[str, Any]] = []

    for row in rows:
        cfg = str(row.get("config", ""))
        if cfg == "failover":
            failover_rows.append(row)
        elif cfg in ("c1", "c2", "c3"):
            n = int(row["n"])
            run = int(row.get("run", 1))
            grouped[cfg][n][run].append(row)

    summary: dict[str, Any] = {"slo": slo_cfg}
    for cfg in ("c1", "c2", "c3"):
        levels: list[dict[str, Any]] = []
        for n in sorted(grouped[cfg].keys()):
            first_run = min(grouped[cfg][n].keys())
            lvl = summarize_level_rows(
                grouped[cfg][n][first_run],
                n=n,
                run=first_run,
                warmup_s=warmup_s,
                measure_s=measure_s,
                slo=slo_cfg,
            )
            levels.append(lvl)
        passing_ns = [lvl["n"] for lvl in levels if lvl["pass"]]
        summary[cfg] = {
            "capacity": max(passing_ns) if passing_ns else 0,
            "levels": levels,
        }

    summary["failover"] = summarize_failover_rows(failover_rows, timeline=timeline)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Summarize loadgen_raw.jsonl into summary.json.")
    ap.add_argument("--raw", required=True, help="Path to loadgen_raw.jsonl")
    ap.add_argument("--timeline", default=None, help="Optional path to failover_timeline.json")
    ap.add_argument("--out", default=None, help="Output summary.json path (prints to stdout if omitted)")
    ap.add_argument("--warmup-s", type=float, default=DEFAULT_WARMUP_S, help="Warmup duration in seconds (default: 10)")
    ap.add_argument("--measure-s", type=float, default=DEFAULT_MEASURE_S, help="Measurement duration in seconds (default: 60)")
    args = ap.parse_args()

    raw_rows = load_raw_jsonl(args.raw)
    timeline = None
    if args.timeline:
        tpath = Path(args.timeline).expanduser()
        if tpath.is_file():
            timeline = json.loads(tpath.read_text(encoding="utf-8"))

    summary = summarize_raw_rows(
        raw_rows,
        timeline=timeline,
        warmup_s=args.warmup_s,
        measure_s=args.measure_s,
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
