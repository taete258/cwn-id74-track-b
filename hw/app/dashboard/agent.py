#!/usr/bin/env python3
"""Remote GPU agent for Live Training Dashboard.

Runs on the rented GPU machine (or locally in test mode) and outputs JSON
containing:
- nvidia-smi GPU metrics
- tail of train-log.csv and val-log.csv
- line counts, error counts, and per-upstream counts of predictions files
- current PHASE
- short git commit sha of ~/evidence
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def read_nvidia_smi(nvidia_json_path: Path | None = None) -> dict[str, Any]:
    """Query /usr/bin/nvidia-smi (or PATH fallback) for GPU utilization and memory."""
    if nvidia_json_path is not None:
        if not nvidia_json_path.is_file():
            return {"available": False, "error": f"missing nvidia json: {nvidia_json_path}", "gpus": []}
        try:
            data = json.loads(nvidia_json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {"available": True, "error": None, "gpus": data}
            if isinstance(data, dict) and "gpus" in data:
                return {
                    "available": bool(data.get("available", True)),
                    "error": data.get("error"),
                    "gpus": data.get("gpus", []),
                }
        except Exception as exc:
            return {"available": False, "error": str(exc), "gpus": []}

    exe = "/usr/bin/nvidia-smi" if Path("/usr/bin/nvidia-smi").exists() else "nvidia-smi"
    cmd = [
        exe,
        "--query-gpu=index,uuid,name,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
    except FileNotFoundError:
        return {"available": False, "error": "nvidia-smi not found", "gpus": []}
    except Exception as exc:
        return {"available": False, "error": str(exc), "gpus": []}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return {"available": False, "error": err, "gpus": []}

    gpus = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 8:
            continue
        gpus.append(
            {
                "index": _safe_int(parts[0]),
                "uuid": parts[1],
                "name": parts[2],
                "util_gpu_pct": _safe_float(parts[3]),
                "mem_used_mb": _safe_float(parts[4]),
                "mem_total_mb": _safe_float(parts[5]),
                "power_w": _safe_float(parts[6]),
                "temp_c": _safe_float(parts[7]),
            }
        )
    return {"available": len(gpus) > 0, "error": None if gpus else "no GPUs reported", "gpus": gpus}


def read_csv_tail(path: Path, tail_lines: int, numeric_fields: tuple[str, ...]) -> dict[str, Any]:
    """Read the last `tail_lines` rows of a CSV file as a list of dicts."""
    if not path.is_file():
        return {"exists": False, "total_rows": 0, "rows": []}
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            all_rows = list(reader)
    except Exception as exc:
        return {"exists": True, "total_rows": 0, "rows": [], "error": str(exc)}

    total = len(all_rows)
    sliced = all_rows[-tail_lines:] if tail_lines > 0 else all_rows
    parsed: list[dict[str, Any]] = []
    for row in sliced:
        item: dict[str, Any] = dict(row)
        for key in numeric_fields:
            if key in item:
                item[key] = _safe_float(item[key])
        parsed.append(item)
    return {"exists": True, "total_rows": total, "rows": parsed}


def read_manifest_total(path: Path) -> int | None:
    """Return number of items in manifest.csv if present."""
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            return sum(1 for _ in reader)
    except Exception:
        return None


def summarize_predictions(path: Path) -> dict[str, Any]:
    """Count total lines, error lines, and per-upstream responses in a JSONL file."""
    if not path.is_file():
        return {"exists": False, "total": 0, "errors": 0, "upstreams": {}}

    total = 0
    errors = 0
    upstreams: Counter[str] = Counter()
    try:
        with path.open("r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line:
                    continue
                total += 1
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    errors += 1
                    continue
                is_err = bool(rec.get("error")) or rec.get("answer") is None
                if "status" in rec and rec["status"] not in (None, 200):
                    is_err = True
                if is_err:
                    errors += 1
                up = rec.get("x_upstream") or rec.get("upstream")
                if up:
                    for part in str(up).split(","):
                        part = part.strip()
                        if part:
                            upstreams[part] += 1
    except Exception as exc:
        return {"exists": True, "total": total, "errors": errors, "upstreams": dict(upstreams), "error": str(exc)}

    return {
        "exists": True,
        "total": total,
        "errors": errors,
        "upstreams": dict(sorted(upstreams.items())),
    }


def read_phase(phase_file: Path) -> str | None:
    """Read current PHASE string from file."""
    if not phase_file.is_file():
        return None
    try:
        val = phase_file.read_text(encoding="utf-8").strip()
        return val or None
    except Exception:
        return None


def read_evidence_sha(evidence_dir: Path) -> str | None:
    """Return short git HEAD sha of evidence repository."""
    if not evidence_dir.exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(evidence_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            sha = proc.stdout.strip()
            return sha or None
    except Exception:
        pass
    return None


def collect_state(
    results_dir: Path,
    phase_file: Path,
    evidence_dir: Path,
    tail_lines: int = 200,
    nvidia_json_path: Path | None = None,
) -> dict[str, Any]:
    """Collect full telemetry payload for the Live Training Dashboard."""
    train_log = read_csv_tail(
        results_dir / "train" / "train-log.csv",
        tail_lines,
        ("step", "epoch", "train_loss", "lr", "gpu_mem_mb"),
    )
    val_log = read_csv_tail(
        results_dir / "train" / "val-log.csv",
        tail_lines,
        ("epoch", "step", "val_loss", "val_metric"),
    )
    manifest_total = read_manifest_total(results_dir / "quality" / "manifest.csv")
    baseline_pred = summarize_predictions(results_dir / "quality" / "baseline_predictions.jsonl")
    trained_pred = summarize_predictions(results_dir / "quality" / "predictions.jsonl")

    return {
        "ts_utc": utc_now_iso(),
        "phase": read_phase(phase_file),
        "evidence_sha": read_evidence_sha(evidence_dir),
        "nvidia_smi": read_nvidia_smi(nvidia_json_path=nvidia_json_path),
        "train_log": train_log,
        "val_log": val_log,
        "predictions": {
            "manifest_total": manifest_total,
            "baseline": baseline_pred,
            "trained": trained_pred,
        },
    }


def make_handler(cfg: argparse.Namespace):
    class AgentHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/api/agent", "/health", "/"):
                self.send_response(404)
                self.end_headers()
                return
            if self.path == "/health":
                body = b'{"status":"ok"}\n'
            else:
                payload = collect_state(
                    results_dir=cfg.results_dir,
                    phase_file=cfg.phase_file,
                    evidence_dir=cfg.evidence_dir,
                    tail_lines=cfg.tail_lines,
                    nvidia_json_path=cfg.nvidia_json,
                )
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return AgentHandler


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    home = Path.home()
    p = argparse.ArgumentParser(description="Live Training Dashboard remote agent")
    p.add_argument(
        "--results-dir",
        type=Path,
        default=Path(os.environ.get("VOC_RESULTS_DIR", str(home / "hw" / "results"))),
        help="Path to ~/hw/results",
    )
    p.add_argument(
        "--phase-file",
        type=Path,
        default=Path(os.environ.get("VOC_PHASE_FILE", str(home / "hw" / "PHASE"))),
        help="Path to ~/hw/PHASE",
    )
    p.add_argument(
        "--evidence-dir",
        type=Path,
        default=Path(os.environ.get("VOC_EVIDENCE_DIR", str(home / "evidence"))),
        help="Path to ~/evidence git checkout",
    )
    p.add_argument("--tail-lines", type=int, default=200, help="Max tail rows from CSV logs")
    p.add_argument("--nvidia-json", type=Path, default=None, help="Optional JSON file for testing nvidia-smi")
    p.add_argument("--serve", action="store_true", help="Run as HTTP server instead of one-shot JSON output")
    p.add_argument("--host", default="127.0.0.1", help="Bind host when --serve is set")
    p.add_argument("--port", type=int, default=9100, help="Bind port when --serve is set")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.serve:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(args))
        print(f"agent.py listening on http://{args.host}:{args.port}/api/agent", file=sys.stderr)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    payload = collect_state(
        results_dir=args.results_dir,
        phase_file=args.phase_file,
        evidence_dir=args.evidence_dir,
        tail_lines=args.tail_lines,
        nvidia_json_path=args.nvidia_json,
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
