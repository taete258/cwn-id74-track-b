"""Offline and proxy-based integration tests for metrics, run_eval, and selfcheck."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import os
import random
import re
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

_EVAL_DIR = Path(__file__).resolve().parent
_APP_ROOT = _EVAL_DIR.parents[1]
_SERVE_DIR = _APP_ROOT / "ai" / "serve"
for _p in (_EVAL_DIR, _APP_ROOT / "ai" / "loadgen"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from metrics import (  # noqa: E402
    compute_metrics,
    compute_order,
    compute_seed,
    epoch_to_utc_iso,
    get_system_prompt,
    recompute_answer_from_raw,
    truncate_text,
)
from run_eval import (  # noqa: E402
    load_hidden_eval_items,
    load_validation_items,
    run_evaluation,
)
from selfcheck import (  # noqa: E402
    RECORDER_SHA256,
    STATUS_FAIL,
    STATUS_MISSING,
    STATUS_PASS,
    run_selfcheck,
)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LogprobsVllmHandler(BaseHTTPRequestHandler):
    """OpenAI-compatible handler returning logprobs (and error on 'poison' / 'badjson')."""

    captured_requests: list[dict] = []

    def log_message(self, *_args):
        return

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        self.__class__.captured_requests.append(body)

        user_msg = " ".join(m["content"] for m in body.get("messages", []) if m.get("role") == "user")
        if "HTTP500" in user_msg:
            raw = b'{"error": "simulated backend 500"}'
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if "BADJSON" in user_msg:
            content = "not valid json"
            tokens = [{"token": content, "logprob": -0.2}]
        else:
            m = re.search(r"\[\[(pos|neu|neg|q):(\d{1,3})\]\]", user_msg)
            label = m.group(1) if m else "neu"
            pct = int(m.group(2)) if m else 90
            import math

            lp = math.log((min(99, max(1, pct)) + 0.5) / 100.0)
            content = json.dumps({"label": label}, ensure_ascii=False)
            tokens = [
                {"token": '{"label": "', "logprob": -0.0001},
                {"token": label, "logprob": lp},
                {"token": '"}', "logprob": -0.0001},
            ]

        resp = {
            "id": f"chatcmpl-{uuid.uuid4().hex[:8]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "voc"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "logprobs": {"content": tokens},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": len(tokens), "total_tokens": 10 + len(tokens)},
        }
        raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def start_nginx_mock_proxy(
    upstreams: list[tuple[str, int]],
    api_key: str,
    access_log_path: Path,
    tag: str,
) -> tuple[ThreadingHTTPServer, int, threading.Thread]:
    """Start a local HTTP proxy emulating NGINX auth, X-Request-Id, X-Upstream, and access log."""
    lock = threading.Lock()
    counter = {"idx": 0}

    class ProxyHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            rid = uuid.uuid4().hex
            auth = self.headers.get("Authorization", "")
            if auth != f"Bearer {api_key}":
                raw = b'{"error": "unauthorized"}'
                self.send_response(401)
                self.send_header("X-Request-Id", rid)
                self.send_header("X-Upstream", "-")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            length = int(self.headers.get("Content-Length", "0"))
            body_bytes = self.rfile.read(length)
            with lock:
                idx = counter["idx"] % len(upstreams)
                counter["idx"] += 1
            host, port = upstreams[idx]
            upstream_addr = f"{host}:{port}"

            t0 = time.time()
            req = urllib.request.Request(
                f"http://{upstream_addr}{self.path}",
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    status = resp.status
                    resp_body = resp.read()
                    ctype = resp.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as he:
                status = he.code
                resp_body = he.read()
                ctype = he.headers.get("Content-Type", "application/json")
            dt = time.time() - t0
            msec = time.time()

            with lock:
                with open(access_log_path, "a", encoding="utf-8") as logf:
                    logf.write(
                        f"{rid}|{msec:.3f}|{upstream_addr}|{dt:.3f}|{dt:.3f}|{status}|POST|{self.path}|{tag}\n"
                    )

            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Request-Id", rid)
            self.send_header("X-Upstream", upstream_addr)
            self.send_header("Content-Length", str(len(resp_body)))
            self.end_headers()
            self.wfile.write(resp_body)

    port = free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), ProxyHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, port, th


class TestMetrics(unittest.TestCase):
    def test_problem_md_8_item_example(self):
        y_true = ["neg", "neg", "neg", "neu", "neu", "pos", "pos", "q"]
        y_pred = ["neg", "neg", "neu", "neu", "neg", "pos", "neu", "q"]
        m = compute_metrics(y_true, y_pred)
        self.assertEqual(m["macro_f1"], 0.683)
        self.assertEqual(m["recall_neg"], 0.667)
        self.assertEqual(m["accuracy_pct"], 62.5)

    def test_null_and_invalid_predictions_are_fn_not_fp(self):
        y_true = ["neg", "pos"]
        y_pred = [None, "unknown_label"]
        m = compute_metrics(y_true, y_pred)
        self.assertEqual(m["macro_f1"], 0.0)
        self.assertEqual(m["recall_neg"], 0.0)
        self.assertEqual(m["accuracy_pct"], 0.0)

    def test_recompute_answer_from_raw(self):
        import math

        raw = {
            "text": '{"label": "neg"}',
            "logprobs": [{"token": "neg", "logprob": math.log(0.935)}],
            "completion_tokens": 5,
        }
        self.assertEqual(recompute_answer_from_raw(raw), {"label": "neg", "conf_pct": 93})

        # Boundary 80.5% -> 80
        raw80 = {
            "text": '{"label": "neg"}',
            "logprobs": [{"token": "neg", "logprob": math.log(0.805)}],
            "completion_tokens": 5,
        }
        self.assertEqual(recompute_answer_from_raw(raw80), {"label": "neg", "conf_pct": 80})

        # Full token list format also supported
        raw_full = {
            "text": '{"label": "pos"}',
            "logprobs": [
                {"token": '{"label": "', "logprob": -0.001},
                {"token": "pos", "logprob": math.log(0.505)},
                {"token": '"}', "logprob": -0.001},
            ],
        }
        self.assertEqual(recompute_answer_from_raw(raw_full), {"label": "pos", "conf_pct": 50})

        # Invalid JSON returns None
        self.assertIsNone(recompute_answer_from_raw({"text": "oops", "logprobs": [{"token": "oops", "logprob": -0.1}]}))


class TestRunEval(unittest.TestCase):
    def test_order_truncation_prompt_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = root / "hidden"
            hdir.mkdir()
            ids = ["a1", "b2", "c3", "d4", "e5", "f6"]
            with open(hdir / "manifest.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["id", "sha256"])
                for idx, item_id in enumerate(ids):
                    if idx == 0:
                        txt = "  " + ("ก" * 600) + "  "
                    elif idx == 1:
                        txt = "[[neg:85]] HTTP500"
                    elif idx == 2:
                        txt = "[[pos:62]] BADJSON"
                    else:
                        lbl = ["neg", "pos", "q"][idx % 3]
                        txt = f"[[{lbl}:{70 + idx * 3}]] ข้อความทดสอบ {item_id}"
                    (hdir / f"{item_id}.txt").write_text(txt, encoding="utf-8")
                    norm = truncate_text(txt)
                    w.writerow([item_id, hashlib.sha256(norm.encode("utf-8")).hexdigest()])

            nonce = "k7m2qx9d4tza"
            expected_order = compute_order(ids, nonce)
            items = load_hidden_eval_items(hdir, None, nonce)
            self.assertEqual([it["id"] for it in items], expected_order)
            a1_item = next(it for it in items if it["id"] == "a1")
            self.assertEqual(len(a1_item["text"]), 500)

            # Start two backend mock vLLM servers (port 8001/8002 style) and proxy
            _LogprobsVllmHandler.captured_requests = []
            b1_port = free_port()
            b2_port = free_port()
            b1 = ThreadingHTTPServer(("127.0.0.1", b1_port), _LogprobsVllmHandler)
            b2 = ThreadingHTTPServer(("127.0.0.1", b2_port), _LogprobsVllmHandler)
            threading.Thread(target=b1.serve_forever, daemon=True).start()
            threading.Thread(target=b2.serve_forever, daemon=True).start()

            access_log = root / "nginx_access.log"
            proxy, pport, _ = start_nginx_mock_proxy(
                [("127.0.0.1", b1_port), ("127.0.0.1", b2_port)],
                api_key="test-secret-only",
                access_log_path=access_log,
                tag="hw-74b-2s9utb",
            )
            try:
                out_path = root / "predictions.jsonl"
                sys_prompt = get_system_prompt()
                results = asyncio.run(
                    run_evaluation(
                        items,
                        out_path=out_path,
                        base_url=f"http://127.0.0.1:{pport}",
                        api_key="test-secret-only",
                        system_prompt=sys_prompt,
                        model_role="trained",
                        model_name="voc",
                        tag="hw-74b-2s9utb",
                        concurrency=4,
                    )
                )
                self.assertEqual(len(results), len(ids))
                # Verify system prompt came from prompt/system.txt, temp=0, max_tokens=16, logprobs=True
                self.assertEqual(len(_LogprobsVllmHandler.captured_requests), len(ids))  # no retries
                for req in _LogprobsVllmHandler.captured_requests:
                    self.assertEqual(req["messages"][0]["content"], sys_prompt)
                    self.assertEqual(req["temperature"], 0)
                    self.assertEqual(req["max_tokens"], 16)
                    self.assertTrue(req["logprobs"])
                    self.assertEqual(req["model"], "voc")

                by_id = {r["id"]: r for r in results}
                # HTTP500 -> answer is null, status 500
                self.assertIsNone(by_id["b2"]["answer"])
                self.assertEqual(by_id["b2"]["status"], 500)
                self.assertIsNotNone(by_id["b2"]["error"])
                # BADJSON -> answer is null, status 200
                self.assertIsNone(by_id["c3"]["answer"])
                self.assertEqual(by_id["c3"]["status"], 200)
                # Valid rows -> recompute_answer_from_raw matches answer
                self.assertEqual(
                    by_id["a1"]["answer"],
                    recompute_answer_from_raw(by_id["a1"]["raw"]),
                )
                self.assertIsNotNone(by_id["a1"]["request_id"])
                self.assertIn(by_id["a1"]["x_upstream"], {f"127.0.0.1:{b1_port}", f"127.0.0.1:{b2_port}"})

                # Refuse to overwrite existing file
                with self.assertRaises(FileExistsError):
                    asyncio.run(
                        run_evaluation(
                            items,
                            out_path=out_path,
                            base_url=f"http://127.0.0.1:{pport}",
                            api_key="test-secret-only",
                            system_prompt=sys_prompt,
                            model_role="baseline",
                            model_name="Qwen/Qwen3-4B-Instruct-2507",
                            tag="hw-74b-2s9utb",
                        )
                    )

                # Validation mode via split.json + val.jsonl
                split_path = root / "split.json"
                val_jsonl = root / "val.jsonl"
                val_entries = [
                    {"id": 10, "sha256": hashlib.sha256("[[neg:88]] ส่งช้า".encode()).hexdigest()},
                    {"id": 25, "sha256": hashlib.sha256("[[pos:91]] ดีมาก".encode()).hexdigest()},
                ]
                split_path.write_text(json.dumps({"train": [], "val": val_entries}), encoding="utf-8")
                val_jsonl.write_text(
                    json.dumps({"id": 10, "label": "neg", "text": "[[neg:88]] ส่งช้า"}) + "\n"
                    + json.dumps({"id": 25, "label": "pos", "text": "[[pos:91]] ดีมาก"}) + "\n",
                    encoding="utf-8",
                )
                val_items = load_validation_items(split_path, nonce, val_jsonl=val_jsonl)
                val_out = root / "val_predictions.jsonl"
                val_results = asyncio.run(
                    run_evaluation(
                        val_items,
                        out_path=val_out,
                        base_url=f"http://127.0.0.1:{pport}",
                        api_key="test-secret-only",
                        system_prompt=sys_prompt,
                        model_role="baseline",
                        model_name="Qwen/Qwen3-4B-Instruct-2507",
                        tag="hw-74b-2s9utb",
                    )
                )
                self.assertEqual(len(val_results), 2)
                self.assertIn("truth", val_results[0])

                # --append adds the other model to the same file, but never the same model twice
                def run_val(role, append):
                    return asyncio.run(run_evaluation(
                        val_items, out_path=val_out, base_url=f"http://127.0.0.1:{pport}",
                        api_key="test-secret-only", system_prompt=sys_prompt, model_role=role,
                        model_name="voc", tag="hw-74b-2s9utb", append=append))
                run_val("trained", True)
                models = [json.loads(l)["model"] for l in val_out.read_text(encoding="utf-8").splitlines()]
                self.assertEqual(sorted(models), ["baseline", "baseline", "trained", "trained"])
                with self.assertRaises(FileExistsError):
                    run_val("trained", True)
            finally:
                proxy.shutdown()
                proxy.server_close()
                b1.shutdown()
                b1.server_close()
                b2.shutdown()
                b2.server_close()

    def test_run_eval_with_real_fake_vllm_through_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = root / "hidden"
            hdir.mkdir()
            with open(hdir / "manifest.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["id", "sha256"])
                for idx, txt in [("x1", "[[neg:82]] ช้ามาก"), ("x2", "[[pos:90]] ดีมาก")]:
                    (hdir / f"{idx}.txt").write_text(txt, encoding="utf-8")
                    w.writerow([idx, hashlib.sha256(txt.encode("utf-8")).hexdigest()])

            fport = free_port()
            proc = subprocess.Popen(
                [sys.executable, str(_SERVE_DIR / "fake_vllm.py"), "--port", str(fport)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            try:
                for _ in range(40):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{fport}/health", timeout=0.3) as r:
                            if r.status == 200:
                                break
                    except Exception:
                        time.sleep(0.05)

                access_log = root / "nginx_access.log"
                proxy, pport, _ = start_nginx_mock_proxy(
                    [("127.0.0.1", fport)],
                    api_key="fake-key",
                    access_log_path=access_log,
                    tag="hw-74b-2s9utb",
                )
                try:
                    items = load_hidden_eval_items(hdir, None, "2s9utb")
                    out_allow = root / "pred_fake_allow.jsonl"
                    res = asyncio.run(
                        run_evaluation(
                            items,
                            out_path=out_allow,
                            base_url=f"http://127.0.0.1:{pport}",
                            api_key="fake-key",
                            system_prompt=get_system_prompt(),
                            model_role="trained",
                            model_name="voc",
                            tag="hw-74b-2s9utb",
                            allow_missing_logprobs=True,
                        )
                    )
                    by_id = {r["id"]: r for r in res}
                    self.assertEqual(by_id["x1"]["answer"]["label"], "neg")
                    self.assertEqual(by_id["x2"]["answer"]["label"], "pos")
                finally:
                    proxy.shutdown()
                    proxy.server_close()
            finally:
                proc.terminate()
                proc.wait(timeout=3)
                if proc.stderr:
                    proc.stderr.close()


class TestSelfcheck(unittest.TestCase):
    def _build_valid_fixture(self, root: Path) -> tuple[Path, Path, Path, Path]:
        nonce = "k7m2qx9d4tza"
        tag = "hw-74b-k7m2qx"
        seed = compute_seed(nonce)
        results_dir = root / "results"
        live_dir = root / "live"
        app_dir = root / "app"
        hidden_dir = root / "hidden"
        for d in (
            results_dir / "train" / "weights",
            results_dir / "quality",
            results_dir / "serving",
            live_dir / "timelapse" / "frames",
            app_dir,
            hidden_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

        (app_dir / ".env.example").write_text(f"STUDENT_TAG={tag}\n", encoding="utf-8")
        (live_dir / "TAG").write_text(tag + "\n", encoding="utf-8")

        # K6: split.json (8000 train, 800 val sampled from SEED) + 6 hidden items with no overlap
        train_indices = sorted(random.Random(seed).sample(range(21628), 8000))
        val_indices = sorted(random.Random(seed).sample(range(2404), 800))
        train_split = [{"id": i, "sha256": hashlib.sha256(f"tr-{i}".encode()).hexdigest()} for i in train_indices]
        val_split = [{"id": i, "sha256": hashlib.sha256(f"va-{i}".encode()).hexdigest()} for i in val_indices]
        (results_dir / "train" / "split.json").write_text(
            json.dumps({"tag": tag, "seed": seed, "train": train_split, "val": val_split}),
            encoding="utf-8",
        )

        hidden_ids = [f"h{i}" for i in range(1, 7)]
        with open(results_dir / "quality" / "manifest.csv", "w", encoding="utf-8", newline="") as mf:
            mw = csv.writer(mf)
            mw.writerow(["id", "sha256"])
            for hid in hidden_ids:
                txt = f"ข้อความลับ {hid}"
                (hidden_dir / f"{hid}.txt").write_text(txt, encoding="utf-8")
                mw.writerow([hid, hashlib.sha256(txt.encode()).hexdigest()])

        # Train config & log & weights
        t_base = 1766000000.0
        (results_dir / "train" / "train-config.json").write_text(
            json.dumps({"tag": tag, "seed": seed, "base_model": "Qwen/Qwen3-4B-Instruct-2507"}),
            encoding="utf-8",
        )
        with open(results_dir / "train" / "train-log.csv", "w", encoding="utf-8", newline="") as tf:
            tw = csv.writer(tf)
            tw.writerow(["tag", "ts_utc", "step", "epoch", "train_loss", "lr", "gpu_mem_mb"])
            tw.writerow([tag, epoch_to_utc_iso(t_base + 15.0), 1, 0.5, 1.1, 0.0002, 12000])
        with open(results_dir / "train" / "val-log.csv", "w", encoding="utf-8", newline="") as vf:
            vw = csv.writer(vf)
            vw.writerow(["tag", "ts_utc", "epoch", "step", "val_loss", "val_metric"])
            vw.writerow([tag, epoch_to_utc_iso(t_base + 25.0), 1, 1, 0.9, 0.72])

        weights_file = results_dir / "train" / "weights" / "adapter.tar.gz"
        weights_file.write_bytes(b"fake-weights-tar-bytes")
        weights_sha = hashlib.sha256(weights_file.read_bytes()).hexdigest()
        (results_dir / "train" / "model-card.json").write_text(
            json.dumps(
                {
                    "tag": tag,
                    "base_model": "Qwen/Qwen3-4B-Instruct-2507",
                    "train_seconds": 30.0,
                    "best_epoch": 1,
                    "files": [{"name": "adapter.tar.gz", "sha256": weights_sha, "bytes": weights_file.stat().st_size}],
                }
            ),
            encoding="utf-8",
        )

        # Timelapse frames + mp4
        f_train1 = live_dir / "timelapse" / "frames" / "train_0001.jpg"
        f_train2 = live_dir / "timelapse" / "frames" / "train_0002.jpg"
        f_eval1 = live_dir / "timelapse" / "frames" / "eval_0001.jpg"
        f_eval2 = live_dir / "timelapse" / "frames" / "eval_0002.jpg"
        f_train1.write_bytes(b"jpg-train-1")
        f_train2.write_bytes(b"jpg-train-2")
        f_eval1.write_bytes(b"jpg-eval-1")
        f_eval2.write_bytes(b"jpg-eval-2")
        (live_dir / "timelapse" / "train.mp4").write_bytes(b"mp4-train")
        (live_dir / "timelapse" / "eval.mp4").write_bytes(b"mp4-eval")

        # Predictions + loadgen + nginx logs + failover timeline
        import math

        access_lines: list[str] = []

        def make_pred_rows(role: str) -> list[dict]:
            rows = []
            for idx, hid in enumerate(hidden_ids):
                rid = uuid.uuid4().hex
                upstream = "127.0.0.1:8001" if idx % 2 == 0 else "127.0.0.1:8002"
                t_recv = t_base + 120.0 + idx * 0.2
                lp = math.log((70 + idx * 4 + 0.5) / 100.0)
                raw = {"text": '{"label": "neg"}', "logprobs": [{"token": "neg", "logprob": lp}], "completion_tokens": 5}
                ans = recompute_answer_from_raw(raw)
                rows.append(
                    {
                        "tag": tag,
                        "id": hid,
                        "model": role,
                        "request_id": rid,
                        "x_upstream": upstream,
                        "t_send": epoch_to_utc_iso(t_recv - 0.05),
                        "t_recv": epoch_to_utc_iso(t_recv),
                        "status": 200,
                        "raw": raw,
                        "answer": ans,
                        "error": None,
                    }
                )
                access_lines.append(
                    f"{rid}|{t_recv:.3f}|{upstream}|0.050|0.051|200|POST|/v1/chat/completions|{tag}"
                )
            return rows

        (results_dir / "quality" / "baseline_predictions.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in make_pred_rows("baseline")),
            encoding="utf-8",
        )
        (results_dir / "quality" / "predictions.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in make_pred_rows("trained")),
            encoding="utf-8",
        )

        # Loadgen c1/c2/c3 + failover
        loadgen_rows: list[dict] = []
        fo_t0 = t_base + 300.0
        fo_stop = fo_t0 + 30.0
        for cfg_idx, cfg in enumerate(["c1", "c2", "c3"]):
            lvl_start = t_base + 150.0 + cfg_idx * 40.0
            for j in range(4):
                rid = uuid.uuid4().hex
                upstream = "127.0.0.1:8001" if (cfg != "c3" or j % 2 == 0) else "127.0.0.1:8002"
                t_s = lvl_start + 12.0 + j * 1.0
                t_f = t_s + 0.05
                t_e = t_f + 0.10
                loadgen_rows.append(
                    {
                        "tag": tag,
                        "request_id": rid,
                        "x_upstream": upstream,
                        "status": 200,
                        "error": None,
                        "config": cfg,
                        "n": 1,
                        "run": 1,
                        "user": 0,
                        "item_id": hidden_ids[j % len(hidden_ids)],
                        "level_start": epoch_to_utc_iso(lvl_start),
                        "t_start": epoch_to_utc_iso(t_s),
                        "t_first": epoch_to_utc_iso(t_f),
                        "t_end": epoch_to_utc_iso(t_e),
                        "completion_tokens": 5,
                        "stream_broken": False,
                    }
                )
                access_lines.append(
                    f"{rid}|{t_e:.3f}|{upstream}|0.150|0.151|200|POST|/v1/chat/completions|{tag}"
                )

        # Failover rows: one in [0,30), one in [40,90)
        for j, offset in enumerate([5.0, 45.0]):
            rid = uuid.uuid4().hex
            upstream = "127.0.0.1:8002" if offset < 30.0 else "127.0.0.1:8001"
            t_s = fo_t0 + offset
            t_f = t_s + 0.05
            t_e = t_f + 0.10
            loadgen_rows.append(
                {
                    "tag": tag,
                    "request_id": rid,
                    "x_upstream": upstream,
                    "status": 200,
                    "error": None,
                    "config": "failover",
                    "n": 1,
                    "run": 1,
                    "user": 0,
                    "item_id": hidden_ids[j],
                    "level_start": epoch_to_utc_iso(fo_t0),
                    "t_start": epoch_to_utc_iso(t_s),
                    "t_first": epoch_to_utc_iso(t_f),
                    "t_end": epoch_to_utc_iso(t_e),
                    "completion_tokens": 5,
                    "stream_broken": False,
                }
            )
            access_lines.append(f"{rid}|{t_e:.3f}|{upstream}|0.150|0.151|200|POST|/v1/chat/completions|{tag}")

        (results_dir / "serving" / "loadgen_raw.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in loadgen_rows),
            encoding="utf-8",
        )
        (results_dir / "serving" / "nginx_access.log").write_text("\n".join(access_lines) + "\n", encoding="utf-8")

        timeline = {
            "tag": tag,
            "t0_utc": epoch_to_utc_iso(fo_t0),
            "stop_utc": epoch_to_utc_iso(fo_stop),
            "restart_utc": None,
            "stopped_upstreams": ["127.0.0.1:8002"],
            "n_users": 1,
        }
        (results_dir / "serving" / "failover_timeline.json").write_text(json.dumps(timeline), encoding="utf-8")

        from summarize import summarize_raw_rows

        summary = summarize_raw_rows(loadgen_rows, timeline=timeline)
        (results_dir / "serving" / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

        # nginx_error.log within 10s after fo_stop
        from datetime import datetime, timezone

        err_ts_str = datetime.fromtimestamp(fo_stop + 2.0, tz=timezone.utc).strftime("%Y/%m/%d %H:%M:%S")
        (results_dir / "serving" / "nginx_error.log").write_text(
            f"{err_ts_str} [error] 123#0: *1 connect() failed (111: Connection refused) while connecting to upstream, upstream: \"http://127.0.0.1:8002/v1/chat/completions\"\n",
            encoding="utf-8",
        )

        # Build hash-chained heartbeat.jsonl covering train, eval (5s interval), failover, teardown
        hb_events = [
            (
                "train",
                t_base,
                16000.0,
                {
                    "live/timelapse/frames/train_0001.jpg": {"sha256": hashlib.sha256(f_train1.read_bytes()).hexdigest(), "bytes": 11},
                },
                True,
                "start",
            ),
            (
                "train",
                t_base + 20.0,
                16000.0,
                {
                    "live/timelapse/frames/train_0002.jpg": {"sha256": hashlib.sha256(f_train2.read_bytes()).hexdigest(), "bytes": 11},
                    "results/train/weights/adapter.tar.gz": {"sha256": weights_sha, "bytes": weights_file.stat().st_size},
                },
                False,
                "interval",
            ),
            ("eval", t_base + 90.0, 16000.0, {}, False, "phase-change"),
            (
                "eval",
                t_base + 95.0,
                16000.0,
                {
                    "live/timelapse/frames/eval_0001.jpg": {"sha256": hashlib.sha256(f_eval1.read_bytes()).hexdigest(), "bytes": 10},
                },
                False,
                "interval",
            ),
            ("eval", t_base + 100.0, 16000.0, {}, False, "interval"),
            ("eval", t_base + 105.0, 16000.0, {}, False, "interval"),
            ("eval", t_base + 110.0, 16000.0, {}, False, "interval"),
            (
                "eval",
                t_base + 115.0,
                16000.0,
                {
                    "live/timelapse/frames/eval_0002.jpg": {"sha256": hashlib.sha256(f_eval2.read_bytes()).hexdigest(), "bytes": 10},
                },
                False,
                "interval",
            ),
            ("failover", fo_stop - 2.0, 18000.0, {}, False, "interval"),
            ("failover", fo_stop + 5.0, 100.0, {}, False, "interval"),
            ("teardown", fo_t0 + 95.0, 100.0, {}, False, "phase-change"),
        ]
        prev_hash = "0" * 64
        hb_lines: list[str] = []
        for seq, (phase, ts, gpu1_mem, files_map, include_static, reason) in enumerate(hb_events):
            rec = {
                "seq": seq,
                "ts_utc": epoch_to_utc_iso(ts),
                "nonce": nonce,
                "tag": tag,
                "instance_id": "12345",
                "phase": phase,
                "reason": reason,
                "gpus": [
                    {"index": 0, "uuid": "GPU-0", "mem_used_mb": 18000.0, "util_pct": 50.0},
                    {"index": 1, "uuid": "GPU-1", "mem_used_mb": gpu1_mem, "util_pct": 50.0 if gpu1_mem > 1000 else 0.0},
                ],
                "files": files_map,
                "prev_hash": prev_hash,
            }
            if include_static:
                rec["static"] = {"recorder_sha256": RECORDER_SHA256}
            raw_line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
            hb_lines.append(raw_line)
            prev_hash = hashlib.sha256(raw_line.encode("utf-8")).hexdigest()

        (live_dir / "heartbeat.jsonl").write_text("\n".join(hb_lines) + "\n", encoding="utf-8")
        return results_dir, live_dir, app_dir, hidden_dir

    def test_missing_files_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = run_selfcheck(
                results_dir=root / "results",
                live_dir=root / "live",
                app_dir=root / "app",
                tag="hw-74b-2s9utb",
                nonce="2s9utb",
            )
            by_code = {r["code"]: r for r in rows}
            for code in ("K1", "K2", "K5", "K6", "K7", "K8", "K9", "K10", "K11", "K15"):
                self.assertEqual(by_code[code]["status"], STATUS_MISSING, f"{code} was {by_code[code]}")

    def test_all_k_checks_pass_and_do_not_modify_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results_dir, live_dir, app_dir, hidden_dir = self._build_valid_fixture(root)

            # Snapshot hashes before selfcheck
            before = {
                str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*")
                if p.is_file()
            }
            rows = run_selfcheck(
                results_dir=results_dir,
                live_dir=live_dir,
                app_dir=app_dir,
                tag="hw-74b-k7m2qx",
                nonce="k7m2qx9d4tza",
                hidden_dir=hidden_dir,
            )
            after = {
                str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*")
                if p.is_file()
            }
            self.assertEqual(before, after, "selfcheck must never modify or create files")
            for r in rows:
                self.assertEqual(r["status"], STATUS_PASS, f"{r['code']} failed: {r['detail']}")

    def test_selfcheck_catches_faults_across_all_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results_dir, live_dir, app_dir, hidden_dir = self._build_valid_fixture(root)

            # 1. Corrupt summary.json -> K10 FAIL
            s_path = results_dir / "serving" / "summary.json"
            s_orig = s_path.read_text(encoding="utf-8")
            s_bad = json.loads(s_orig)
            s_bad["c3"]["capacity"] = 999
            s_path.write_text(json.dumps(s_bad), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K10"]["status"], STATUS_FAIL)
            s_path.write_text(s_orig, encoding="utf-8")

            # 2. Tamper answer in predictions.jsonl -> K9 FAIL
            p_path = results_dir / "quality" / "predictions.jsonl"
            p_orig = p_path.read_text(encoding="utf-8")
            p_lines = [json.loads(l) for l in p_orig.splitlines() if l.strip()]
            p_lines[0]["answer"]["conf_pct"] = 12
            p_path.write_text("".join(json.dumps(x) + "\n" for x in p_lines), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K9"]["status"], STATUS_FAIL)
            p_path.write_text(p_orig, encoding="utf-8")

            # 3. Leakage in split.json -> K6 FAIL
            sp_path = results_dir / "train" / "split.json"
            sp_orig = sp_path.read_text(encoding="utf-8")
            sp_bad = json.loads(sp_orig)
            hidden_sha = hashlib.sha256("ข้อความลับ h1".encode()).hexdigest()
            sp_bad["train"][0]["sha256"] = hidden_sha
            sp_path.write_text(json.dumps(sp_bad), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K6"]["status"], STATUS_FAIL)
            sp_path.write_text(sp_orig, encoding="utf-8")

            # 4. External upstream in nginx_access.log -> K7/K8 FAIL
            acc_path = results_dir / "serving" / "nginx_access.log"
            acc_orig = acc_path.read_text(encoding="utf-8")
            acc_lines = acc_orig.splitlines()
            acc_lines[0] = acc_lines[0].replace("127.0.0.1:8001", "8.8.8.8:8001")
            acc_path.write_text("\n".join(acc_lines) + "\n", encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K8"]["status"], STATUS_FAIL)
            self.assertEqual(res["K7"]["status"], STATUS_FAIL)
            acc_path.write_text(acc_orig, encoding="utf-8")

            # 5. Break heartbeat hash chain -> K1 FAIL
            hb_path = live_dir / "heartbeat.jsonl"
            hb_orig = hb_path.read_text(encoding="utf-8")
            hb_lines = [json.loads(l) for l in hb_orig.splitlines() if l.strip()]
            hb_lines[1]["prev_hash"] = "f" * 64
            hb_path.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in hb_lines), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K1"]["status"], STATUS_FAIL)
            hb_path.write_text(hb_orig, encoding="utf-8")

            # 6. Wrong tag in train-config.json -> K2 FAIL
            tc_path = results_dir / "train" / "train-config.json"
            tc_orig = tc_path.read_text(encoding="utf-8")
            tc_bad = json.loads(tc_orig)
            tc_bad["tag"] = "hw-99b-other1"
            tc_path.write_text(json.dumps(tc_bad), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K2"]["status"], STATUS_FAIL)
            tc_path.write_text(tc_orig, encoding="utf-8")

            # 7. Frame missing from heartbeat -> K15 FAIL
            extra_frame = live_dir / "timelapse" / "frames" / "eval_0003.jpg"
            extra_frame.write_bytes(b"unhashed-frame")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K15"]["status"], STATUS_FAIL)
            extra_frame.unlink()

            # 7b. K6: IDs not matching SEED (even with 8000/800 counts and no sha overlap) -> K6 FAIL
            sp_bad_ids = json.loads(sp_orig)
            sp_bad_ids["train"] = [{"id": i, "sha256": hashlib.sha256(f"fake-{i}".encode()).hexdigest()} for i in range(8000)]
            sp_path.write_text(json.dumps(sp_bad_ids), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K6"]["status"], STATUS_FAIL)
            sp_path.write_text(sp_orig, encoding="utf-8")

            # 7c. K15: frame appearing in wrong phase (teardown instead of eval) -> K15 FAIL
            hb_orig_k15 = hb_path.read_text(encoding="utf-8")
            hb_recs_k15 = [json.loads(l) for l in hb_orig_k15.splitlines() if l.strip()]
            eval2_sha = hashlib.sha256((live_dir / "timelapse" / "frames" / "eval_0002.jpg").read_bytes()).hexdigest()
            hb_recs_k15[7]["files"] = {}
            hb_recs_k15[-1]["files"]["live/timelapse/frames/eval_0002.jpg"] = {"sha256": eval2_sha, "bytes": 10}
            prev_h = "0" * 64
            new_hb_lines = []
            for r in hb_recs_k15:
                r["prev_hash"] = prev_h
                line_s = json.dumps(r, separators=(",", ":"))
                new_hb_lines.append(line_s)
                prev_h = hashlib.sha256(line_s.encode("utf-8")).hexdigest()
            hb_path.write_text("\n".join(new_hb_lines) + "\n", encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K15"]["status"], STATUS_FAIL)

            # 7d. K15: frame cadence violates 20±5s (eval_0002 only 5s after eval_0001) -> K15 FAIL
            hb_recs_cad = [json.loads(l) for l in hb_orig_k15.splitlines() if l.strip()]
            hb_recs_cad[7]["files"] = {}
            hb_recs_cad[4]["files"]["live/timelapse/frames/eval_0002.jpg"] = {"sha256": eval2_sha, "bytes": 10}
            prev_h = "0" * 64
            new_hb_lines = []
            for r in hb_recs_cad:
                r["prev_hash"] = prev_h
                line_s = json.dumps(r, separators=(",", ":"))
                new_hb_lines.append(line_s)
                prev_h = hashlib.sha256(line_s.encode("utf-8")).hexdigest()
            hb_path.write_text("\n".join(new_hb_lines) + "\n", encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K15"]["status"], STATUS_FAIL)
            hb_path.write_text(hb_orig_k15, encoding="utf-8")

            # 8. Wrong failover stop offset -> K11 FAIL
            tl_path = results_dir / "serving" / "failover_timeline.json"
            tl_orig = tl_path.read_text(encoding="utf-8")
            tl_bad = json.loads(tl_orig)
            tl_bad["stop_utc"] = tl_bad["t0_utc"]
            tl_path.write_text(json.dumps(tl_bad), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K11"]["status"], STATUS_FAIL)
            tl_path.write_text(tl_orig, encoding="utf-8")

            # 9. Train log outside train phase -> K5 FAIL
            tlog_path = results_dir / "train" / "train-log.csv"
            tlog_orig = tlog_path.read_text(encoding="utf-8")
            tlog_path.write_text(
                "tag,ts_utc,step,epoch,train_loss,lr,gpu_mem_mb\n"
                "hw-74b-k7m2qx,2026-12-18T00:00:00.000Z,1,0.5,1.1,0.0002,12000\n",
                encoding="utf-8",
            )
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K5"]["status"], STATUS_FAIL)
            tlog_path.write_text(tlog_orig, encoding="utf-8")

    def test_k6_val_ids_and_k15_train_batching_and_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results_dir, live_dir, app_dir, hidden_dir = self._build_valid_fixture(root)

            # K6: val IDs not matching SEED -> FAIL
            sp_path = results_dir / "train" / "split.json"
            sp_orig = sp_path.read_text(encoding="utf-8")
            sp_bad_val = json.loads(sp_orig)
            sp_bad_val["val"] = [{"id": i, "sha256": hashlib.sha256(f"badval-{i}".encode()).hexdigest()} for i in range(800)]
            sp_path.write_text(json.dumps(sp_bad_val), encoding="utf-8")
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K6"]["status"], STATUS_FAIL)
            sp_path.write_text(sp_orig, encoding="utf-8")

            # K15: valid 60s train heartbeat batching (3 frames in one 60s interval) -> PASS
            frames_dir = live_dir / "timelapse" / "frames"
            f_t1 = frames_dir / "train_0001.jpg"
            f_t2 = frames_dir / "train_0002.jpg"
            f_t3 = frames_dir / "train_0003.jpg"
            f_t3.write_bytes(b"jpg-train-3")
            t0 = 1766000000.0
            hb_path = live_dir / "heartbeat.jsonl"

            def write_hb(events):
                prev_h = "0" * 64
                lines = []
                for seq, (ph, ts, files_m, reason, inc_static) in enumerate(events):
                    rec = {
                        "seq": seq,
                        "ts_utc": epoch_to_utc_iso(ts),
                        "nonce": "k7m2qx9d4tza",
                        "tag": "hw-74b-k7m2qx",
                        "phase": ph,
                        "reason": reason,
                        "gpus": [{"index": 0, "uuid": "GPU-0", "mem_used_mb": 18000.0, "util_pct": 50.0}],
                        "files": files_m,
                        "prev_hash": prev_h,
                    }
                    if inc_static:
                        rec["static"] = {"recorder_sha256": RECORDER_SHA256}
                    ls = json.dumps(rec, separators=(",", ":"))
                    lines.append(ls)
                    prev_h = hashlib.sha256(ls.encode("utf-8")).hexdigest()
                hb_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            f_e1 = frames_dir / "eval_0001.jpg"
            f_e2 = frames_dir / "eval_0002.jpg"
            hb_good = [
                ("train", t0, {}, "start", True),
                (
                    "train",
                    t0 + 60.0,
                    {
                        "live/timelapse/frames/train_0001.jpg": {"sha256": hashlib.sha256(f_t1.read_bytes()).hexdigest()},
                        "live/timelapse/frames/train_0002.jpg": {"sha256": hashlib.sha256(f_t2.read_bytes()).hexdigest()},
                        "live/timelapse/frames/train_0003.jpg": {"sha256": hashlib.sha256(f_t3.read_bytes()).hexdigest()},
                    },
                    "interval",
                    False,
                ),
                ("eval", t0 + 90.0, {}, "phase-change", False),
                ("eval", t0 + 95.0, {"live/timelapse/frames/eval_0001.jpg": {"sha256": hashlib.sha256(f_e1.read_bytes()).hexdigest()}}, "interval", False),
                ("eval", t0 + 100.0, {}, "interval", False),
                ("eval", t0 + 105.0, {}, "interval", False),
                ("eval", t0 + 110.0, {}, "interval", False),
                ("eval", t0 + 115.0, {"live/timelapse/frames/eval_0002.jpg": {"sha256": hashlib.sha256(f_e2.read_bytes()).hexdigest()}}, "interval", False),
            ]
            write_hb(hb_good)
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K15"]["status"], STATUS_PASS, res["K15"]["detail"])

            # K15: gap > 25s in eval (40s between eval_0001 and eval_0002) -> FAIL
            hb_gap = list(hb_good) + [
                ("eval", t0 + 120.0, {}, "interval", False),
                ("eval", t0 + 125.0, {}, "interval", False),
                ("eval", t0 + 130.0, {}, "interval", False),
                ("eval", t0 + 135.0, {"live/timelapse/frames/eval_0002.jpg": {"sha256": hashlib.sha256(f_e2.read_bytes()).hexdigest()}}, "interval", False),
            ]
            hb_gap[7] = ("eval", t0 + 115.0, {}, "interval", False)
            write_hb(hb_gap)
            res = {r["code"]: r for r in run_selfcheck(results_dir=results_dir, live_dir=live_dir, app_dir=app_dir, tag="hw-74b-k7m2qx", nonce="k7m2qx9d4tza", hidden_dir=hidden_dir)}
            self.assertEqual(res["K15"]["status"], STATUS_FAIL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
