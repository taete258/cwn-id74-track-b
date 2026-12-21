#!/usr/bin/env python3
"""Local HTTP server for the Live Training Dashboard (Python stdlib only)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from agent import collect_state  # noqa: E402

DEFAULT_TAG = "hw-74b-2s9utb"
DEFAULT_NONCE = "2s9utb537zf2"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_remote_agent(agent_url: str, timeout_sec: float = 3.0) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch JSON state from agent.py running on the rented GPU machine."""
    try:
        req = urllib.request.Request(agent_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw), None
    except urllib.error.URLError as exc:
        return None, f"agent unreachable: {exc.reason}"
    except Exception as exc:
        return None, f"agent error: {exc}"


def resolve_local_paths(cfg: argparse.Namespace) -> tuple[Path, Path, Path, Path | None]:
    """Resolve results_dir, phase_file, evidence_dir, and optional nvidia_json from --data-dir or flags."""
    if cfg.data_dir is not None:
        base = cfg.data_dir
        results_dir = base / "results" if (base / "results").is_dir() else base
        phase_file = cfg.phase_file or (base / "PHASE")
        evidence_dir = cfg.evidence_dir or (base / "evidence")
        nvidia_json = cfg.nvidia_json or (base / "nvidia.json" if (base / "nvidia.json").is_file() else None)
        return results_dir, phase_file, evidence_dir, nvidia_json

    home = Path.home()
    results_dir = Path(os.environ.get("VOC_RESULTS_DIR", str(home / "hw" / "results")))
    phase_file = cfg.phase_file or Path(os.environ.get("VOC_PHASE_FILE", str(home / "hw" / "PHASE")))
    evidence_dir = cfg.evidence_dir or Path(os.environ.get("VOC_EVIDENCE_DIR", str(home / "evidence")))
    return results_dir, phase_file, evidence_dir, cfg.nvidia_json


def build_dashboard_state(cfg: argparse.Namespace) -> dict[str, Any]:
    """Assemble combined state JSON for /api/state."""
    agent_data: dict[str, Any] | None = None
    agent_error: str | None = None

    if cfg.agent_url:
        agent_data, agent_error = fetch_remote_agent(cfg.agent_url)
    else:
        results_dir, phase_file, evidence_dir, nvidia_json = resolve_local_paths(cfg)
        agent_data = collect_state(
            results_dir=results_dir,
            phase_file=phase_file,
            evidence_dir=evidence_dir,
            tail_lines=cfg.tail_lines,
            nvidia_json_path=nvidia_json,
        )

    vast_exists = cfg.vast_image.is_file()
    vast_mtime_utc = None
    if vast_exists:
        mtime = cfg.vast_image.stat().st_mtime
        vast_mtime_utc = datetime.fromtimestamp(mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "server_ts_utc": utc_now_iso(),
        "nonce": cfg.nonce,
        "tag": cfg.tag,
        "vast_shot": {
            "exists": vast_exists,
            "mtime_utc": vast_mtime_utc,
            "url": "/api/vast-shot",
        },
        "agent": agent_data,
        "agent_error": agent_error,
    }


def make_handler(cfg: argparse.Namespace):
    index_path = HERE / "index.html"

    class DashboardHandler(BaseHTTPRequestHandler):
        def _send_bytes(self, code: int, content_type: str, data: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                if not index_path.is_file():
                    self._send_bytes(500, "text/plain; charset=utf-8", b"index.html not found")
                    return
                self._send_bytes(200, "text/html; charset=utf-8", index_path.read_bytes())
                return

            if path == "/api/health":
                self._send_bytes(200, "application/json; charset=utf-8", b'{"status":"ok"}\n')
                return

            if path == "/api/state":
                payload = build_dashboard_state(cfg)
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, "application/json; charset=utf-8", body)
                return

            if path == "/api/vast-shot":
                if not cfg.vast_image.is_file():
                    self._send_bytes(404, "application/json; charset=utf-8", b'{"error":"vast shot not found"}\n')
                    return
                ctype, _ = mimetypes.guess_type(str(cfg.vast_image))
                self._send_bytes(200, ctype or "image/jpeg", cfg.vast_image.read_bytes())
                return

            self._send_bytes(404, "application/json; charset=utf-8", b'{"error":"not found"}\n')

        def log_message(self, format: str, *args: Any) -> None:
            return

    return DashboardHandler


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Live Training Dashboard server")
    p.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_PORT", "8501")), help="Bind port")
    p.add_argument(
        "--agent-url",
        default=os.environ.get("DASHBOARD_AGENT_URL", ""),
        help="Remote agent.py URL (e.g. http://127.0.0.1:9100/api/agent via SSH tunnel)",
    )
    p.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ["DASHBOARD_DATA_DIR"]) if os.environ.get("DASHBOARD_DATA_DIR") else None,
        help="Local or temp directory containing results/, PHASE, evidence/ for local mode",
    )
    p.add_argument("--phase-file", type=Path, default=None, help="Override PHASE file path")
    p.add_argument("--evidence-dir", type=Path, default=None, help="Override ~/evidence directory path")
    p.add_argument("--nvidia-json", type=Path, default=None, help="Optional JSON file for testing nvidia-smi")
    p.add_argument("--tail-lines", type=int, default=200, help="Max CSV tail rows")
    p.add_argument(
        "--vast-image",
        type=Path,
        default=Path(os.environ.get("VAST_SHOT_PATH", str(HERE / ".runtime" / "vast_latest.jpg"))),
        help="Path to latest blurred Vast.ai screenshot",
    )
    p.add_argument("--nonce", default=os.environ.get("NONCE", "").strip() or DEFAULT_NONCE, help="Exam nonce")
    p.add_argument("--tag", default=os.environ.get("STUDENT_TAG", "").strip() or DEFAULT_TAG, help="Machine tag")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(args))
    print(f"Dashboard listening on http://{args.host}:{args.port}/", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
