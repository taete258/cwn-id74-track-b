"""Offline and fake_vllm+proxy integration tests for loadgen, failover, and summarize."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_LOADGEN_DIR = Path(__file__).resolve().parent
_APP_ROOT = _LOADGEN_DIR.parents[1]
_EVAL_DIR = _APP_ROOT / "ai" / "eval"
_SERVE_DIR = _APP_ROOT / "ai" / "serve"
for _p in (_LOADGEN_DIR, _EVAL_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from failover import compute_n_f, run_failover  # noqa: E402
from loadgen import next_run_number, run_loadgen  # noqa: E402
from metrics import epoch_to_utc_iso, get_system_prompt, parse_utc_iso  # noqa: E402
from run_eval import load_hidden_eval_items  # noqa: E402
from summarize import (  # noqa: E402
    nearest_rank,
    summarize_failover_rows,
    summarize_level_rows,
    summarize_raw_rows,
)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_fake_vllm() -> tuple[subprocess.Popen, int]:
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, str(_SERVE_DIR / "fake_vllm.py"), "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.3) as r:
                if r.status == 200:
                    return proc, port
        except Exception:
            time.sleep(0.05)
    proc.kill()
    raise RuntimeError("fake_vllm failed to start")


def start_streaming_nginx_proxy(
    upstreams: list[tuple[str, int]],
    api_key: str,
    access_log_path: Path,
    tag: str,
) -> tuple[ThreadingHTTPServer, int]:
    """Local NGINX-like streaming proxy with round-robin, retry on connect error, and access log."""
    lock = threading.Lock()
    counter = {"idx": 0}

    class ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            return

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                pass

        def do_POST(self):
            rid = uuid.uuid4().hex
            if self.headers.get("Authorization", "") != f"Bearer {api_key}":
                body = b'{"error": "unauthorized"}'
                self.send_response(401)
                self.send_header("X-Request-Id", rid)
                self.send_header("X-Upstream", "-")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            length = int(self.headers.get("Content-Length", "0"))
            req_bytes = self.rfile.read(length)
            with lock:
                start_idx = counter["idx"] % len(upstreams)
                counter["idx"] += 1

            tried: list[str] = []
            resp_obj = None
            conn = None
            t0 = time.time()

            for offset in range(len(upstreams)):
                host, port = upstreams[(start_idx + offset) % len(upstreams)]
                addr = f"{host}:{port}"
                tried.append(addr)
                try:
                    c = http.client.HTTPConnection(host, port, timeout=10)
                    c.request("POST", self.path, body=req_bytes, headers={"Content-Type": "application/json"})
                    r = c.getresponse()
                    conn = c
                    resp_obj = r
                    break
                except OSError:
                    continue

            upstream_header = ", ".join(tried)
            if resp_obj is None:
                body = b'{"error": "bad gateway"}'
                self.send_response(502)
                self.send_header("X-Request-Id", rid)
                self.send_header("X-Upstream", upstream_header)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            status = resp_obj.status
            ctype = resp_obj.getheader("Content-Type", "application/json")
            is_sse = "text/event-stream" in ctype.lower()

            if is_sse and status == 200:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("X-Request-Id", rid)
                self.send_header("X-Upstream", upstream_header)
                self.end_headers()
                self.wfile.flush()

                try:
                    while True:
                        chunk_line = resp_obj.readline()
                        if not chunk_line:
                            break
                        self.wfile.write(f"{len(chunk_line):x}\r\n".encode("ascii") + chunk_line + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                finally:
                    if conn is not None:
                        conn.close()
            else:
                data = resp_obj.read()
                if conn is not None:
                    conn.close()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("X-Request-Id", rid)
                self.send_header("X-Upstream", upstream_header)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()

            msec = time.time()
            dt = msec - t0
            with lock:
                with open(access_log_path, "a", encoding="utf-8") as logf:
                    logf.write(
                        f"{rid}|{msec:.3f}|{upstream_header}|{dt:.3f}|{dt:.3f}|{status}|POST|{self.path}|{tag}\n"
                    )

    port = free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), ProxyHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


class TestSummarize(unittest.TestCase):
    def test_nearest_rank_20_item_example(self):
        # HW-README.md example: 20 items -> p95 is 19th (index 18), p5 is 1st (index 0)
        xs = [float(i) for i in range(1, 21)]
        self.assertEqual(nearest_rank(xs, 0.95), 19.0)
        self.assertEqual(nearest_rank(xs, 0.05), 1.0)

    def test_warmup_exclusion_boundary_in_flight_and_first_run(self):
        t0 = 1766000000.0
        lvl_iso = epoch_to_utc_iso(t0)

        def mk(rel_start: float, ttft_ms: float, gen_s: float, tokens: int, run: int = 1, err: str | None = None, broken: bool = False):
            ts = t0 + rel_start
            tf = ts + ttft_ms / 1000.0
            te = tf + gen_s
            return {
                "tag": "hw-74b-2s9utb",
                "request_id": uuid.uuid4().hex,
                "x_upstream": "127.0.0.1:8001",
                "status": 200 if err is None else 500,
                "error": err,
                "config": "c1",
                "n": 1,
                "run": run,
                "user": 0,
                "item_id": "x1",
                "level_start": lvl_iso,
                "t_start": epoch_to_utc_iso(ts),
                "t_first": epoch_to_utc_iso(tf),
                "t_end": None if broken else epoch_to_utc_iso(te),
                "completion_tokens": tokens,
                "stream_broken": broken,
            }

        rows = [
            # Warmup (rel=5.0 < 10.0) -> excluded even though high TTFT
            mk(5.0, 9999.0, 0.1, 10, run=1),
            # Measured (rel=10.0 inclusive): ttft=100ms, speed=(5-1)/0.1 = 40 tps
            mk(10.0, 100.0, 0.1, 5, run=1),
            # Started at 69.5 (< 70.0) and finished AFTER 70.0 -> still counted!
            mk(69.5, 200.0, 0.8, 17, run=1),  # speed = 16 / 0.8 = 20 tps
            # Started at 70.0 (>= 70.0) -> excluded
            mk(70.0, 5000.0, 0.1, 5, run=1),
            # Second run (run=2) -> ignored by summarize_raw_rows
            mk(15.0, 9000.0, 1.0, 2, run=2, err="http_500"),
        ]

        summary = summarize_raw_rows(rows)
        c1 = summary["c1"]
        self.assertEqual(c1["capacity"], 1)
        lvl = c1["levels"][0]
        self.assertEqual(lvl["run"], 1)
        self.assertEqual(lvl["requests"], 2)
        self.assertEqual(lvl["error_rate_pct"], 0.0)
        self.assertEqual(lvl["ttft_p95_ms"], 200.0)
        self.assertEqual(lvl["speed_p5_tps"], 20.0)
        self.assertAlmostEqual(lvl["throughput_rps"], 2.0 / 60.0, places=4)
        self.assertAlmostEqual(lvl["tokens_per_s"], 22.0 / 60.0, places=4)
        self.assertTrue(lvl["pass"])

    def test_error_on_tokens_lt_2_and_broken_stream(self):
        t0 = 1766000000.0
        lvl_iso = epoch_to_utc_iso(t0)
        rows = [
            {
                "config": "c2",
                "n": 2,
                "run": 1,
                "level_start": lvl_iso,
                "t_start": epoch_to_utc_iso(t0 + 12.0),
                "t_first": epoch_to_utc_iso(t0 + 12.1),
                "t_end": epoch_to_utc_iso(t0 + 12.2),
                "status": 200,
                "error": None,
                "completion_tokens": 1,  # < 2 -> error!
                "stream_broken": False,
            },
            {
                "config": "c2",
                "n": 2,
                "run": 1,
                "level_start": lvl_iso,
                "t_start": epoch_to_utc_iso(t0 + 15.0),
                "t_first": epoch_to_utc_iso(t0 + 15.1),
                "t_end": None,
                "status": 200,
                "error": None,
                "completion_tokens": 4,
                "stream_broken": True,  # broken -> error!
            },
        ]
        lvl = summarize_level_rows(rows, n=2, run=1)
        self.assertEqual(lvl["requests"], 2)
        self.assertEqual(lvl["error_rate_pct"], 100.0)
        self.assertFalse(lvl["pass"])

    def test_failover_bucketing_including_inflight_at_stop(self):
        t0 = 1766000000.0
        stop_ts = t0 + 30.0
        timeline = {
            "t0_utc": epoch_to_utc_iso(t0),
            "stop_utc": epoch_to_utc_iso(stop_ts),
            "n_users": 4,
        }
        rows = [
            # Started at +10s, ended at +10.2s -> [0, 30)
            {
                "config": "failover",
                "n": 4,
                "run": 1,
                "level_start": epoch_to_utc_iso(t0),
                "t_start": epoch_to_utc_iso(t0 + 10.0),
                "t_first": epoch_to_utc_iso(t0 + 10.1),
                "t_end": epoch_to_utc_iso(t0 + 10.2),
                "status": 200,
                "error": None,
                "completion_tokens": 4,
                "stream_broken": False,
            },
            # Started at +29.8s (before 30s) and stream broke (t_end=None) -> belongs to [30, 40)!
            {
                "config": "failover",
                "n": 4,
                "run": 1,
                "level_start": epoch_to_utc_iso(t0),
                "t_start": epoch_to_utc_iso(t0 + 29.8),
                "t_first": epoch_to_utc_iso(t0 + 29.9),
                "t_end": None,
                "status": 200,
                "error": "stream_broken_before_done",
                "completion_tokens": 0,
                "stream_broken": True,
            },
            # Started at +31.0s, HTTP 502 -> [30, 40)
            {
                "config": "failover",
                "n": 4,
                "run": 1,
                "level_start": epoch_to_utc_iso(t0),
                "t_start": epoch_to_utc_iso(t0 + 31.0),
                "t_first": None,
                "t_end": epoch_to_utc_iso(t0 + 31.1),
                "status": 502,
                "error": "http_502",
                "completion_tokens": 0,
                "stream_broken": False,
            },
            # Started at +45.0s, succeeded -> [40, 90)
            {
                "config": "failover",
                "n": 4,
                "run": 1,
                "level_start": epoch_to_utc_iso(t0),
                "t_start": epoch_to_utc_iso(t0 + 45.0),
                "t_first": epoch_to_utc_iso(t0 + 45.1),
                "t_end": epoch_to_utc_iso(t0 + 45.2),
                "status": 200,
                "error": None,
                "completion_tokens": 4,
                "stream_broken": False,
            },
        ]
        fo = summarize_failover_rows(rows, timeline=timeline)
        self.assertEqual(fo["errors_0_30"], 0)
        self.assertEqual(fo["stream_broken_0_30"], 0)
        self.assertEqual(fo["errors_30_40"], 2)
        self.assertEqual(fo["stream_broken_30_40"], 1)
        self.assertEqual(fo["errors_40_90"], 0)
        self.assertTrue(fo["pass"])


class TestLoadgenAndFailoverIntegration(unittest.TestCase):
    def _create_hidden_dir(self, root: Path) -> Path:
        hdir = root / "hidden"
        hdir.mkdir()
        with open(hdir / "manifest.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "sha256"])
            for idx, txt in [
                ("id1", "[[neg:88]] ส่งของช้ามาก"),
                ("id2", "[[pos:92]] บริการดีมากครับ"),
                ("id3", "[[q:77]] มีสีดำไหมคะ"),
            ]:
                (hdir / f"{idx}.txt").write_text(txt, encoding="utf-8")
                w.writerow([idx, hashlib.sha256(txt.encode("utf-8")).hexdigest()])
        return hdir

    def test_loadgen_end_to_end_with_fake_vllm_and_stopping_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = self._create_hidden_dir(root)
            items = load_hidden_eval_items(hdir, None, "2s9utb")

            p1, port1 = start_fake_vllm()
            p2, port2 = start_fake_vllm()
            access_log = root / "nginx_access.log"
            proxy, proxy_port = start_streaming_nginx_proxy(
                [("127.0.0.1", port1), ("127.0.0.1", port2)],
                api_key="test-loadgen-key",
                access_log_path=access_log,
                tag="hw-74b-2s9utb",
            )
            try:
                raw_path = root / "loadgen_raw.jsonl"
                sys_prompt = get_system_prompt()
                summaries = asyncio.run(
                    run_loadgen(
                        items=items,
                        out_path=raw_path,
                        base_url=f"http://127.0.0.1:{proxy_port}",
                        api_key="test-loadgen-key",
                        model_name="voc",
                        system_prompt=sys_prompt,
                        tag="hw-74b-2s9utb",
                        config_name="c3",
                        levels=[1, 2],
                        warmup_s=0.3,
                        measure_s=0.8,
                    )
                )
                self.assertEqual(len(summaries), 2)
                self.assertTrue(summaries[0]["pass"])
                self.assertTrue(summaries[1]["pass"])

                rows = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()]
                self.assertGreater(len(rows), 4)
                for r in rows:
                    self.assertEqual(r["status"], 200)
                    self.assertIsNone(r["error"])
                    self.assertFalse(r["stream_broken"])
                    self.assertEqual(r["completion_tokens"], 4)
                    self.assertIsNotNone(r["t_first"])
                    self.assertIsNotNone(r["t_end"])
                    self.assertIsNotNone(r["request_id"])
                    self.assertIn(r["x_upstream"], {f"127.0.0.1:{port1}", f"127.0.0.1:{port2}"})

                # Run counter increments to 2 on repeat
                self.assertEqual(next_run_number(raw_path, "c3", 1), 2)

                # Test stopping rule: impossible SLO causes stop after 2 consecutive fails out of 4 levels
                stop_raw = root / "loadgen_stop.jsonl"
                stop_summaries = asyncio.run(
                    run_loadgen(
                        items=items,
                        out_path=stop_raw,
                        base_url=f"http://127.0.0.1:{proxy_port}",
                        api_key="test-loadgen-key",
                        model_name="voc",
                        system_prompt=sys_prompt,
                        tag="hw-74b-2s9utb",
                        config_name="c1",
                        levels=[1, 2, 4, 8],
                        warmup_s=0.2,
                        measure_s=0.4,
                        slo={"ttft_p95_ms": 0.0001, "speed_p5_tps": 1e9, "error_rate_pct": 1.0},
                    )
                )
                self.assertEqual(len(stop_summaries), 2)
                self.assertFalse(stop_summaries[0]["pass"])
                self.assertFalse(stop_summaries[1]["pass"])
            finally:
                proxy.shutdown()
                proxy.server_close()
                for proc in (p1, p2):
                    proc.terminate()
                    proc.wait(timeout=3)
                    if proc.stderr:
                        proc.stderr.close()

    def test_broken_stream_detection(self):
        class BrokenStreamHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("X-Request-Id", uuid.uuid4().hex)
                self.send_header("X-Upstream", "127.0.0.1:8001")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"{\\"label\\": "}}]}\n\n')
                self.wfile.flush()
                # Close without [DONE]!

        bport = free_port()
        srv = ThreadingHTTPServer(("127.0.0.1", bport), BrokenStreamHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                hdir = self._create_hidden_dir(root)
                items = load_hidden_eval_items(hdir, None, "2s9utb")
                raw_path = root / "broken.jsonl"
                asyncio.run(
                    run_loadgen(
                        items=items,
                        out_path=raw_path,
                        base_url=f"http://127.0.0.1:{bport}",
                        api_key="k",
                        model_name="voc",
                        system_prompt=get_system_prompt(),
                        tag="hw-74b-2s9utb",
                        config_name="c1",
                        levels=[1],
                        warmup_s=0.05,
                        measure_s=0.25,
                    )
                )
                rows = [json.loads(l) for l in raw_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertGreater(len(rows), 0)
                self.assertTrue(all(r["stream_broken"] for r in rows))
                self.assertTrue(all(r["error"] == "stream_broken_before_done" for r in rows))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_failover_with_two_fake_vllm_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = self._create_hidden_dir(root)
            items = load_hidden_eval_items(hdir, None, "2s9utb")

            p1, port1 = start_fake_vllm()
            p2, port2 = start_fake_vllm()
            access_log = root / "nginx_access.log"
            proxy, proxy_port = start_streaming_nginx_proxy(
                [("127.0.0.1", port1), ("127.0.0.1", port2)],
                api_key="fo-key",
                access_log_path=access_log,
                tag="hw-74b-2s9utb",
            )
            try:
                self.assertEqual(compute_n_f(0), 1)
                self.assertEqual(compute_n_f(1), 1)
                self.assertEqual(compute_n_f(64), 32)

                raw_path = root / "loadgen_raw.jsonl"
                tl_path = root / "failover_timeline.json"

                async def stop_p2():
                    p2.terminate()
                    p2.wait(timeout=3)
                    await asyncio.sleep(0.5)  # a slow stop must not push stop_utc later

                tl, fo_summary = asyncio.run(
                    run_failover(
                        items=items,
                        out_raw_path=raw_path,
                        timeline_path=tl_path,
                        base_url=f"http://127.0.0.1:{proxy_port}",
                        api_key="fo-key",
                        model_name="voc",
                        system_prompt=get_system_prompt(),
                        tag="hw-74b-2s9utb",
                        n_users=2,
                        duration_s=1.8,
                        stop_at_s=0.6,
                        stopped_upstreams=[f"127.0.0.1:{port2}"],
                        stop_fn=stop_p2,
                    )
                )
                self.assertTrue(tl_path.is_file())
                self.assertIsNotNone(tl["stop_utc"])
                from datetime import datetime
                ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
                self.assertLess(ts(tl["stop_utc"]) - ts(tl["t0_utc"]), 0.6 + 0.3)
                self.assertIsNone(tl["restart_utc"])
                self.assertEqual(fo_summary["n_users"], 2)
                self.assertEqual(fo_summary["errors_40_90"], 0)
                self.assertTrue(fo_summary["pass"])

                rows = [json.loads(l) for l in raw_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertGreater(len(rows), 2)
                self.assertTrue(all(r["config"] == "failover" for r in rows))
            finally:
                proxy.shutdown()
                proxy.server_close()
                for proc in (p1, p2):
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=3)
                    if proc.stderr:
                        proc.stderr.close()

    def test_streaming_proxy_t_first_t_end_and_per_user_order(self):
        class DelayedStreamHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()

                def send_evt(obj: dict):
                    self.wfile.write(b"data: " + json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\n\n")
                    self.wfile.flush()

                base = {"id": "chatcmpl-delayed", "object": "chat.completion.chunk", "created": int(time.time()), "model": "voc"}
                # Opening empty-content chunk must NOT set t_first.
                send_evt({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]})
                time.sleep(0.15)
                # First non-empty content chunk sets t_first.
                send_evt({**base, "choices": [{"index": 0, "delta": {"content": '{"label": '}, "finish_reason": None}]})
                time.sleep(0.20)
                # Final content + usage + [DONE] sets t_end.
                send_evt({**base, "choices": [{"index": 0, "delta": {"content": '"neg"}'}, "finish_reason": None}]})
                send_evt({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                send_evt({**base, "choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}})
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        dport = free_port()
        delayed_srv = ThreadingHTTPServer(("127.0.0.1", dport), DelayedStreamHandler)
        threading.Thread(target=delayed_srv.serve_forever, daemon=True).start()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = self._create_hidden_dir(root)
            items = load_hidden_eval_items(hdir, None, "2s9utb")
            access_log = root / "nginx_access.log"
            proxy, proxy_port = start_streaming_nginx_proxy(
                [("127.0.0.1", dport)],
                api_key="stream-key",
                access_log_path=access_log,
                tag="hw-74b-2s9utb",
            )
            try:
                raw_path = root / "stream_timing.jsonl"
                summaries = asyncio.run(
                    run_loadgen(
                        items=items,
                        out_path=raw_path,
                        base_url=f"http://127.0.0.1:{proxy_port}",
                        api_key="stream-key",
                        model_name="voc",
                        system_prompt=get_system_prompt(),
                        tag="hw-74b-2s9utb",
                        config_name="c1",
                        levels=[2],
                        warmup_s=0.0,
                        measure_s=0.9,
                    )
                )
                self.assertEqual(len(summaries), 1)
                lvl = summaries[0]
                self.assertGreaterEqual(lvl["requests"], 4)
                self.assertEqual(lvl["error_rate_pct"], 0.0)
                # Confirm proxy forwarded SSE chunks incrementally (neither buffered nor triggered on empty delta).
                self.assertGreaterEqual(lvl["ttft_p95_ms"], 120.0)
                self.assertLess(lvl["speed_p5_tps"], 35.0)
                self.assertGreater(lvl["speed_p5_tps"], 5.0)

                rows = [json.loads(l) for l in raw_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                by_user: dict[int, list[dict]] = {0: [], 1: []}
                for r in rows:
                    ts = parse_utc_iso(r["t_start"])
                    tf = parse_utc_iso(r["t_first"])
                    te = parse_utc_iso(r["t_end"])
                    self.assertIsNotNone(ts)
                    self.assertIsNotNone(tf)
                    self.assertIsNotNone(te)
                    self.assertGreaterEqual(tf - ts, 0.12)
                    self.assertGreaterEqual(te - tf, 0.16)
                    by_user[r["user"]].append(r)

                # Verify per-user sequence matches HW-README.md: ORDER[(u + j) % len(ORDER)].
                for u in (0, 1):
                    user_rows = sorted(by_user[u], key=lambda x: parse_utc_iso(x["t_start"]))
                    self.assertGreaterEqual(len(user_rows), 2)
                    expected_ids = [items[(u + j) % len(items)]["id"] for j in range(len(user_rows))]
                    self.assertEqual([r["item_id"] for r in user_rows], expected_ids)
            finally:
                proxy.shutdown()
                proxy.server_close()
                delayed_srv.shutdown()
                delayed_srv.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
