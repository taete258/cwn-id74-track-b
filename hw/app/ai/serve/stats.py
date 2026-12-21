#!/usr/bin/env python3
"""Serve per-upstream counters by tailing the NGINX pipe-delimited access log."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def utc_iso(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")


class AccessStats:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self.rows = {}
        try:
            self.inode = os.stat(path).st_ino
            self.offset = os.path.getsize(path)
        except FileNotFoundError:
            self.inode, self.offset = None, 0

    def ingest(self, line: str):
        fields = line.rstrip("\r\n").split("|")
        if len(fields) != 9:
            return
        try:
            timestamp, upstreams, status = float(fields[1]), fields[2].strip(), int(fields[5])
        except ValueError:
            return
        if not upstreams or upstreams == "-":
            return
        addresses = [item.strip() for item in upstreams.split(",") if item.strip() and item.strip() != "-"]
        if not addresses:
            return
        successful = 200 <= status < 300
        for index, address in enumerate(addresses):
            ok = successful and index == len(addresses) - 1
            with self.lock:
                row = self.rows.setdefault(address, {"upstream": address, "count": 0, "last_ok_at": None, "last_fail_at": None})
                row["count"] += 1
                row["last_ok_at" if ok else "last_fail_at"] = utc_iso(timestamp)

    def poll(self):
        try:
            st = os.stat(self.path)
            if self.inode != st.st_ino or st.st_size < self.offset:
                self.inode, self.offset = st.st_ino, 0
            with open(self.path, "r", encoding="utf-8", errors="replace") as stream:
                stream.seek(self.offset)
                for line in stream:
                    self.ingest(line)
                self.offset = stream.tell()
        except FileNotFoundError:
            return

    def snapshot(self):
        self.poll()
        with self.lock:
            return {"upstreams": sorted((dict(row) for row in self.rows.values()), key=lambda row: row["upstream"])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=os.path.expanduser("~/hw/results/serving/nginx_access.log"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()
    stats = AccessStats(args.log)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/", "/stats", "/health"):
                self.send_error(404)
                return
            body = json.dumps(stats.snapshot(), separators=(",", ":")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    print(f"stats serving {args.host}:{args.port} from {args.log}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
