#!/usr/bin/env python3
"""Offline checks for fake vLLM protocol, access-log stats, and NGINX config syntax."""
from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ServingChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, str(HERE / "fake_vllm.py"), "--port", str(cls.port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/health", timeout=0.3) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.05)
        else:
            raise RuntimeError("fake vLLM failed to start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
            cls.proc.wait()

    def post(self, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        return urllib.request.urlopen(request, timeout=2)

    def test_health_and_non_streaming_completion(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(json.load(response), {"status": "ok"})
        with self.post({"model": "voc", "messages": [{"role": "user", "content": "[[neg:85]] ส่งช้า"}]}) as response:
            obj = json.load(response)
        self.assertEqual(obj["choices"][0]["message"]["content"], '{"label": "neg"}')
        self.assertGreaterEqual(obj["usage"]["completion_tokens"], 2)

    def test_streaming_has_usage_and_done(self):
        payload = {"model": "voc", "stream": True, "stream_options": {"include_usage": True},
                   "messages": [{"role": "user", "content": "สินค้าถึงแล้ว"}]}
        with self.post(payload) as response:
            chunks = response.read().decode().splitlines()
        events = [line[6:] for line in chunks if line.startswith("data: ")]
        self.assertEqual(events[-1], "[DONE]")
        decoded = [json.loads(item) for item in events[:-1]]
        self.assertTrue(any("usage" in item for item in decoded))
        self.assertTrue(any(item.get("choices", [{}])[0].get("delta", {}).get("content") for item in decoded if item.get("choices")))

    def test_stats_counts_addresses_on_retry(self):
        sys.path.insert(0, str(HERE))
        from stats import AccessStats

        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "access.log"
            path.write_text("", encoding="utf-8")
            stats = AccessStats(str(path))
            path.write_text("req-1|1766000000.25|127.0.0.1:8002, 127.0.0.1:8001|0.1, 0.2|0.3|200|POST|/v1/chat/completions|hw-74b-2s9utb\n", encoding="utf-8")
            snapshot = stats.snapshot()["upstreams"]
            by_name = {row["upstream"]: row for row in snapshot}
            self.assertEqual(by_name["127.0.0.1:8002"]["count"], 1)
            self.assertEqual(by_name["127.0.0.1:8001"]["count"], 1)
            self.assertIsNotNone(by_name["127.0.0.1:8002"]["last_fail_at"])
            self.assertIsNotNone(by_name["127.0.0.1:8001"]["last_ok_at"])

    def test_three_nginx_configs_have_required_shape_and_syntax(self):
        configs = [HERE / "nginx_c1.conf", HERE / "nginx_c2.conf", HERE / "nginx.conf"]
        for path in configs:
            content = path.read_text(encoding="utf-8")
            self.assertIn("least_conn", content)
            self.assertIn("proxy_buffering off", content)
            self.assertIn("proxy_next_upstream error timeout non_idempotent", content)
            self.assertIn("max_fails=1 fail_timeout=30s", content)
            self.assertIn("proxy_hide_header X-Request-Id", content)
            self.assertIn("proxy_hide_header X-Upstream", content)
            self.assertIn("nginx_access.log", content)
            self.assertIn("nginx_rejected.log", content)
        self.assertIn("127.0.0.1:8001 max_fails=1 fail_timeout=30s", configs[0].read_text())
        self.assertNotIn("127.0.0.1:8002", configs[0].read_text())
        self.assertIn("127.0.0.1:8001 max_fails=1 fail_timeout=30s", configs[1].read_text())
        self.assertNotIn("127.0.0.1:8002", configs[1].read_text())
        self.assertIn("127.0.0.1:8001 max_fails=1 fail_timeout=30s", configs[2].read_text())
        self.assertIn("127.0.0.1:8002 max_fails=1 fail_timeout=30s", configs[2].read_text())
        nginx_cmd = ["nginx"] if shutil_which("nginx") else None
        if nginx_cmd is None and shutil_which("docker"):
            image = subprocess.run(["docker", "image", "inspect", "nginx:1.27.5-alpine"], capture_output=True)
            if image.returncode == 0:
                nginx_cmd = ["docker", "run", "--rm", "-v"]
        if nginx_cmd is None:
            self.skipTest("nginx executable and nginx:1.27.5-alpine image are unavailable")
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            key = root / "ai_key.conf"
            # full-length (64 hex) key: a short one hides the map_hash_bucket_size limit
            key.write_text('"Bearer ' + "0" * 64 + '" 1;\n', encoding="utf-8")
            (root / "serving").mkdir()
            mount_root = "/test" if nginx_cmd[0] == "docker" else str(root)
            for i, source in enumerate(configs):
                config = source.read_text(encoding="utf-8")
                config = config.replace("/etc/nginx/ai_key.conf", f"{mount_root}/ai_key.conf")
                config = config.replace("/root/hw/results/serving", f"{mount_root}/serving")
                config = config.replace("/run/nginx.pid", f"{mount_root}/nginx-{i}.pid")
                target = root / f"nginx-{i}.conf"
                target.write_text(config, encoding="utf-8")
                if nginx_cmd[0] == "docker":
                    result = subprocess.run([*nginx_cmd, f"{root}:/test", "nginx:1.27.5-alpine", "nginx", "-t", "-c", f"/test/{target.name}"], text=True, capture_output=True)
                else:
                    result = subprocess.run(["nginx", "-t", "-c", str(target)], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)


def shutil_which(binary):
    from shutil import which
    return which(binary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
