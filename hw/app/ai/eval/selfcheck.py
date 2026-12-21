"""Read-only evidence self-checker for Track B VoiceOfCustomer (K1, K2, K5-K11, K15)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_EVAL_DIR = Path(__file__).resolve().parent
_LOADGEN_DIR = _EVAL_DIR.parent / "loadgen"
for _d in (_EVAL_DIR, _LOADGEN_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from metrics import (  # noqa: E402
    app_root,
    compute_seed,
    get_nonce,
    get_tag,
    parse_utc_iso,
    recompute_answer_from_raw,
)
from summarize import summarize_raw_rows  # noqa: E402

RECORDER_SHA256 = "954d3c36115e00a9f0d90f5f1024283e3d6addc6126e3ac0ead50517545d4f3a"
ALLOWED_UPSTREAMS = {"127.0.0.1:8001", "127.0.0.1:8002"}
TRAIN_SOURCE_TOTAL = 21628
VAL_SOURCE_TOTAL = 2404
TRAIN_EXPECTED_SPLIT_N = 8000
VAL_EXPECTED_SPLIT_N = 800

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_MISSING = "ยังไม่มีไฟล์"

_NGINX_ERR_TS_RE = re.compile(r"^(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+")
_FRAME_NAME_RE = re.compile(r"^(train|eval)_(\d{4})\.jpg$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _read_heartbeat(hb_path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    raw_lines = [line for line in hb_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    recs = [json.loads(line) for line in raw_lines]
    return raw_lines, recs


def _parse_nginx_access_line(line: str) -> dict[str, Any] | None:
    parts = line.rstrip("\r\n").split("|")
    if len(parts) != 9:
        return None
    rid, msec_s, upstream_addr, upstream_rt, req_t, status_s, method, uri, tag = parts
    try:
        msec = float(msec_s)
        status = int(status_s)
    except ValueError:
        return None
    return {
        "request_id": rid.strip(),
        "msec": msec,
        "upstream_addr": upstream_addr.strip(),
        "upstream_response_time": upstream_rt.strip(),
        "request_time": req_t.strip(),
        "status": status,
        "method": method.strip(),
        "uri": uri.strip(),
        "tag": tag.strip(),
    }


def _norm_upstreams(val: str | None) -> list[str]:
    if not val:
        return []
    return [p.strip() for p in val.split(",") if p.strip() and p.strip() != "-"]


def _result(code: str, status: str, detail: str) -> dict[str, str]:
    return {"code": code, "status": status, "detail": detail}


def check_k1(live_dir: Path, expected_recorder_sha256: str) -> dict[str, str]:
    hb_path = live_dir / "heartbeat.jsonl"
    if not hb_path.is_file():
        return _result("K1", STATUS_MISSING, f"missing {hb_path}")
    try:
        raw_lines, recs = _read_heartbeat(hb_path)
    except Exception as exc:  # noqa: BLE001
        return _result("K1", STATUS_FAIL, f"invalid heartbeat.jsonl: {exc}")
    if not recs:
        return _result("K1", STATUS_FAIL, "heartbeat.jsonl is empty")

    expected_prev = "0" * 64
    seen_recorder_hashes: set[str] = set()
    prev_ts = -1.0

    for idx, (raw_line, rec) in enumerate(zip(raw_lines, recs)):
        if rec.get("seq") != idx:
            return _result("K1", STATUS_FAIL, f"seq mismatch at line {idx + 1}: got {rec.get('seq')}")
        if rec.get("prev_hash") != expected_prev:
            return _result("K1", STATUS_FAIL, f"broken hash chain at seq={idx}")
        ts = parse_utc_iso(rec.get("ts_utc"))
        if ts is None or ts < prev_ts:
            return _result("K1", STATUS_FAIL, f"non-monotonic ts_utc at seq={idx}")
        prev_ts = ts

        static = rec.get("static")
        if isinstance(static, dict) and "recorder_sha256" in static:
            rsha = static["recorder_sha256"]
            seen_recorder_hashes.add(str(rsha))
            if rsha != expected_recorder_sha256:
                return _result(
                    "K1",
                    STATUS_FAIL,
                    f"recorder_sha256 mismatch at seq={idx}: {rsha} != {expected_recorder_sha256}",
                )
        expected_prev = hashlib.sha256(raw_line.encode("utf-8")).hexdigest()

    if not seen_recorder_hashes:
        return _result("K1", STATUS_FAIL, "no static.recorder_sha256 recorded in heartbeat.jsonl")
    return _result("K1", STATUS_PASS, f"verified {len(recs)} heartbeat lines and recorder sha256")


def check_k2(
    results_dir: Path,
    live_dir: Path,
    app_dir: Path,
    tag: str,
    nonce: str,
) -> dict[str, str]:
    if nonce and nonce[:6] not in tag:
        return _result("K2", STATUS_FAIL, f"nonce prefix {nonce[:6]!r} not found in tag {tag!r}")
    expected_seed = compute_seed(nonce)

    checked_files: list[str] = []
    hb_path = live_dir / "heartbeat.jsonl"
    if hb_path.is_file():
        checked_files.append("heartbeat.jsonl")
        try:
            _, recs = _read_heartbeat(hb_path)
        except Exception as exc:  # noqa: BLE001
            return _result("K2", STATUS_FAIL, f"heartbeat.jsonl parse error: {exc}")
        for idx, rec in enumerate(recs):
            if rec.get("tag") != tag:
                return _result("K2", STATUS_FAIL, f"heartbeat seq={idx} tag={rec.get('tag')!r} != {tag!r}")
            if nonce and rec.get("nonce") != nonce:
                return _result("K2", STATUS_FAIL, f"heartbeat seq={idx} nonce={rec.get('nonce')!r} != {nonce!r}")

    tag_file = live_dir / "TAG"
    if tag_file.is_file():
        checked_files.append("TAG")
        val = tag_file.read_text(encoding="utf-8").strip()
        if val != tag:
            return _result("K2", STATUS_FAIL, f"evidence/live/TAG={val!r} != {tag!r}")

    train_cfg_path = results_dir / "train" / "train-config.json"
    if train_cfg_path.is_file():
        checked_files.append("train-config.json")
        cfg = json.loads(train_cfg_path.read_text(encoding="utf-8"))
        if cfg.get("tag") != tag:
            return _result("K2", STATUS_FAIL, f"train-config.json tag={cfg.get('tag')!r} != {tag!r}")
        if cfg.get("seed") != expected_seed:
            return _result("K2", STATUS_FAIL, f"train-config.json seed={cfg.get('seed')} != {expected_seed}")

    for csv_rel in ("train/train-log.csv", "train/val-log.csv"):
        p = results_dir / csv_rel
        if p.is_file():
            checked_files.append(csv_rel)
            with open(p, encoding="utf-8", newline="") as f:
                for row_i, row in enumerate(csv.DictReader(f), start=1):
                    if row.get("tag") != tag:
                        return _result("K2", STATUS_FAIL, f"{csv_rel} row {row_i} tag={row.get('tag')!r} != {tag!r}")

    for json_rel in ("train/model-card.json", "serving/failover_timeline.json"):
        p = results_dir / json_rel
        if p.is_file():
            checked_files.append(json_rel)
            obj = json.loads(p.read_text(encoding="utf-8"))
            if obj.get("tag") != tag:
                return _result("K2", STATUS_FAIL, f"{json_rel} tag={obj.get('tag')!r} != {tag!r}")

    for jsonl_rel in (
        "train/val_predictions.jsonl",
        "quality/baseline_predictions.jsonl",
        "quality/predictions.jsonl",
        "serving/loadgen_raw.jsonl",
    ):
        p = results_dir / jsonl_rel
        if p.is_file():
            checked_files.append(jsonl_rel)
            for row_i, row in enumerate(_read_jsonl(p), start=1):
                if row.get("tag") != tag:
                    return _result("K2", STATUS_FAIL, f"{jsonl_rel} line {row_i} tag={row.get('tag')!r} != {tag!r}")

    access_log = results_dir / "serving" / "nginx_access.log"
    if access_log.is_file():
        checked_files.append("serving/nginx_access.log")
        for row_i, line in enumerate(access_log.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            parsed = _parse_nginx_access_line(line)
            if parsed is None or parsed["tag"] != tag:
                got = parsed["tag"] if parsed else "malformed"
                return _result("K2", STATUS_FAIL, f"nginx_access.log line {row_i} tag={got!r} != {tag!r}")

    env_example = app_dir / ".env.example"
    if env_example.is_file():
        for line in env_example.read_text(encoding="utf-8").splitlines():
            if line.startswith("STUDENT_TAG="):
                val = line.split("=", 1)[1].strip()
                if val != tag:
                    return _result("K2", STATUS_FAIL, f".env.example STUDENT_TAG={val!r} != {tag!r}")

    if not checked_files:
        return _result("K2", STATUS_MISSING, "no result/heartbeat files present yet")
    return _result("K2", STATUS_PASS, f"tag={tag} seed={expected_seed} verified across {len(checked_files)} file(s)")


def check_k5(results_dir: Path, live_dir: Path) -> dict[str, str]:
    hb_path = live_dir / "heartbeat.jsonl"
    train_log_path = results_dir / "train" / "train-log.csv"
    model_card_path = results_dir / "train" / "model-card.json"
    missing = [str(p) for p in (hb_path, train_log_path, model_card_path) if not p.is_file()]
    if missing:
        return _result("K5", STATUS_MISSING, f"missing {', '.join(missing)}")

    _, recs = _read_heartbeat(hb_path)
    train_indices = [i for i, r in enumerate(recs) if r.get("phase") == "train"]
    if not train_indices:
        return _result("K5", STATUS_FAIL, "no phase=='train' lines in heartbeat.jsonl")

    first_train_ts = parse_utc_iso(recs[train_indices[0]].get("ts_utc"))
    last_train_idx = train_indices[-1]
    last_train_ts = parse_utc_iso(recs[last_train_idx].get("ts_utc"))
    if first_train_ts is None or last_train_ts is None:
        return _result("K5", STATUS_FAIL, "invalid ts_utc in train heartbeats")

    train_duration = last_train_ts - first_train_ts
    if train_duration > 3600.0:
        return _result("K5", STATUS_FAIL, f"train phase exceeded 60 minutes: {train_duration:.1f}s")

    # Allow log entries up until the heartbeat that exits 'train' phase.
    window_end_ts = last_train_ts
    if last_train_idx + 1 < len(recs):
        next_ts = parse_utc_iso(recs[last_train_idx + 1].get("ts_utc"))
        if next_ts is not None:
            window_end_ts = next_ts

    with open(train_log_path, encoding="utf-8", newline="") as f:
        train_rows = list(csv.DictReader(f))
    if not train_rows:
        return _result("K5", STATUS_FAIL, "train-log.csv is empty")

    for idx, row in enumerate(train_rows, start=1):
        ts = parse_utc_iso(row.get("ts_utc"))
        if ts is None:
            return _result("K5", STATUS_FAIL, f"train-log.csv row {idx} invalid ts_utc")
        if ts < first_train_ts or ts > window_end_ts:
            return _result(
                "K5",
                STATUS_FAIL,
                f"train-log.csv row {idx} ts_utc={row.get('ts_utc')} outside train phase",
            )

    # Collect file hashes seen in heartbeat before teardown.
    pre_teardown_hashes: set[str] = set()
    for rec in recs:
        if rec.get("phase") == "teardown":
            break
        files_map = rec.get("files") or {}
        if isinstance(files_map, dict):
            for meta in files_map.values():
                if isinstance(meta, dict) and meta.get("sha256"):
                    pre_teardown_hashes.add(str(meta["sha256"]))

    model_card = json.loads(model_card_path.read_text(encoding="utf-8"))
    assets = model_card.get("files") or []
    if not assets:
        return _result("K5", STATUS_FAIL, "model-card.json has no release asset entries")
    for asset in assets:
        digest = asset.get("sha256")
        if not digest or digest not in pre_teardown_hashes:
            return _result("K5", STATUS_FAIL, f"asset {asset.get('name')} sha256 not found in pre-teardown heartbeats")

    return _result("K5", STATUS_PASS, f"{len(train_rows)} steps in train phase ({train_duration:.1f}s) + weights hashed")


def _parse_int_id(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def check_k6(
    results_dir: Path,
    hidden_dir: Path | None = None,
    manifest_path: Path | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    split_path = results_dir / "train" / "split.json"
    mpath = manifest_path or ((hidden_dir / "manifest.csv") if hidden_dir and (hidden_dir / "manifest.csv").is_file() else (results_dir / "quality" / "manifest.csv"))
    missing = [str(p) for p in (split_path, mpath) if not p.is_file()]
    if missing:
        return _result("K6", STATUS_MISSING, f"missing {', '.join(missing)}")

    split_obj = json.loads(split_path.read_text(encoding="utf-8"))
    expected_seed = compute_seed(nonce)
    if "seed" in split_obj and split_obj.get("seed") != expected_seed:
        return _result("K6", STATUS_FAIL, f"split.json seed={split_obj.get('seed')} != expected {expected_seed}")

    train_list = split_obj.get("train") or []
    val_list = split_obj.get("val") or []
    if len(train_list) != TRAIN_EXPECTED_SPLIT_N or len(val_list) != VAL_EXPECTED_SPLIT_N:
        return _result(
            "K6",
            STATUS_FAIL,
            f"unexpected split sizes: train={len(train_list)} (expected {TRAIN_EXPECTED_SPLIT_N}), val={len(val_list)} (expected {VAL_EXPECTED_SPLIT_N})",
        )

    train_ids: list[int] = []
    val_ids: list[int] = []
    split_hashes: set[str] = set()
    for split_name, entries, target_ids in (
        ("train", train_list, train_ids),
        ("val", val_list, val_ids),
    ):
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                return _result("K6", STATUS_FAIL, f"split.json {split_name}[{idx}] is not an object")
            parsed_id = _parse_int_id(entry.get("id"))
            if parsed_id is None:
                return _result("K6", STATUS_FAIL, f"split.json {split_name}[{idx}] invalid id={entry.get('id')!r}")
            digest = str(entry.get("sha256") or "").strip()
            if not digest:
                return _result("K6", STATUS_FAIL, f"split.json {split_name}[{idx}] missing sha256")
            target_ids.append(parsed_id)
            split_hashes.add(digest)

    if len(train_ids) != len(set(train_ids)) or len(val_ids) != len(set(val_ids)):
        return _result("K6", STATUS_FAIL, "duplicate row IDs inside split.json")

    expected_train_ids = sorted(random.Random(expected_seed).sample(range(TRAIN_SOURCE_TOTAL), TRAIN_EXPECTED_SPLIT_N))
    expected_val_ids = sorted(random.Random(expected_seed).sample(range(VAL_SOURCE_TOTAL), VAL_EXPECTED_SPLIT_N))
    if sorted(train_ids) != expected_train_ids:
        return _result("K6", STATUS_FAIL, f"split.json train IDs do not match SEED={expected_seed} sample")
    if sorted(val_ids) != expected_val_ids:
        return _result("K6", STATUS_FAIL, f"split.json val IDs do not match SEED={expected_seed} sample")

    hidden_hashes: set[str] = set()
    with open(mpath, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("sha256"):
                hidden_hashes.add(row["sha256"].strip())

    if hidden_dir and hidden_dir.is_dir():
        for txt_file in hidden_dir.glob("*.txt"):
            norm = txt_file.read_text(encoding="utf-8").strip()[:500]
            hidden_hashes.add(hashlib.sha256(norm.encode("utf-8")).hexdigest())

    overlap = split_hashes & hidden_hashes
    if overlap:
        return _result("K6", STATUS_FAIL, f"detected {len(overlap)} overlapping sha256 hash(es) with hidden eval")

    return _result(
        "K6",
        STATUS_PASS,
        f"train={len(train_list)}, val={len(val_list)} match SEED={expected_seed}, 0 overlap with {len(hidden_hashes)} hidden hashes",
    )


def check_k7(results_dir: Path) -> dict[str, str]:
    access_log = results_dir / "serving" / "nginx_access.log"
    client_files = [
        ("baseline_predictions.jsonl", results_dir / "quality" / "baseline_predictions.jsonl", "t_recv"),
        ("predictions.jsonl", results_dir / "quality" / "predictions.jsonl", "t_recv"),
        ("loadgen_raw.jsonl", results_dir / "serving" / "loadgen_raw.jsonl", "t_end"),
    ]
    existing_client = [(name, p, ts_key) for name, p, ts_key in client_files if p.is_file()]
    if not access_log.is_file() or not existing_client:
        return _result("K7", STATUS_MISSING, "missing nginx_access.log or client prediction/loadgen logs")

    nginx_by_rid: dict[str, dict[str, Any]] = {}
    for line_no, line in enumerate(access_log.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        parsed = _parse_nginx_access_line(line)
        if parsed is None:
            return _result("K7", STATUS_FAIL, f"malformed line {line_no} in nginx_access.log")
        rid = parsed["request_id"]
        if rid in nginx_by_rid:
            return _result("K7", STATUS_FAIL, f"duplicate request_id {rid} in nginx_access.log")
        nginx_by_rid[rid] = parsed

    seen_client_rids: set[str] = set()
    total_matched = 0

    for name, path, ts_key in existing_client:
        for row_i, row in enumerate(_read_jsonl(path), start=1):
            rid = row.get("request_id")
            status = row.get("status")
            if rid is None:
                if status not in (0, 401):
                    return _result("K7", STATUS_FAIL, f"{name} line {row_i} has status={status} with null request_id")
                continue
            if rid in seen_client_rids:
                return _result("K7", STATUS_FAIL, f"duplicate request_id {rid} across client logs")
            seen_client_rids.add(rid)

            nrec = nginx_by_rid.get(rid)
            if nrec is None:
                return _result("K7", STATUS_FAIL, f"{name} line {row_i} request_id={rid} missing from nginx_access.log")

            if _norm_upstreams(row.get("x_upstream")) != _norm_upstreams(nrec["upstream_addr"]):
                return _result(
                    "K7",
                    STATUS_FAIL,
                    f"{name} line {row_i} x_upstream={row.get('x_upstream')!r} != nginx {nrec['upstream_addr']!r}",
                )

            end_val = row.get(ts_key)
            if end_val is not None:
                end_ts = parse_utc_iso(end_val)
                if end_ts is None or abs(end_ts - nrec["msec"]) > 2.0:
                    diff = abs(end_ts - nrec["msec"]) if end_ts is not None else float("inf")
                    return _result("K7", STATUS_FAIL, f"{name} line {row_i} |{ts_key} - $msec| = {diff:.3f}s > 2.0s")

            total_matched += 1

    return _result("K7", STATUS_PASS, f"matched {total_matched} request_ids 1:1 with nginx_access.log")


def check_k8(results_dir: Path) -> dict[str, str]:
    access_log = results_dir / "serving" / "nginx_access.log"
    if not access_log.is_file():
        return _result("K8", STATUS_MISSING, f"missing {access_log}")

    lines = [line for line in access_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return _result("K8", STATUS_FAIL, "nginx_access.log is empty")

    for line_no, line in enumerate(lines, start=1):
        parsed = _parse_nginx_access_line(line)
        if parsed is None:
            return _result("K8", STATUS_FAIL, f"malformed line {line_no} in nginx_access.log")
        addrs = _norm_upstreams(parsed["upstream_addr"])
        if not addrs:
            return _result("K8", STATUS_FAIL, f"line {line_no} has no upstream_addr")
        for addr in addrs:
            if addr not in ALLOWED_UPSTREAMS:
                return _result("K8", STATUS_FAIL, f"line {line_no} disallowed upstream {addr!r}")

    def _check_balance(label: str, rows: list[dict[str, Any]]) -> str | None:
        counts = {"127.0.0.1:8001": 0, "127.0.0.1:8002": 0}
        total = 0
        for r in rows:
            addrs = _norm_upstreams(r.get("x_upstream"))
            if not addrs:
                continue
            final_addr = addrs[-1]
            if final_addr in counts:
                counts[final_addr] += 1
                total += 1
        if total == 0:
            return None
        for addr, cnt in counts.items():
            share = cnt / total
            if share < 0.20:
                return f"{label} upstream {addr} received {cnt}/{total} ({share * 100:.1f}%) < 20%"
        return None

    eval_rows: list[dict[str, Any]] = []
    for rel in ("quality/baseline_predictions.jsonl", "quality/predictions.jsonl"):
        p = results_dir / rel
        if p.is_file():
            eval_rows.extend(_read_jsonl(p))
    if eval_rows:
        err = _check_balance("eval", eval_rows)
        if err:
            return _result("K8", STATUS_FAIL, err)

    loadgen_path = results_dir / "serving" / "loadgen_raw.jsonl"
    if loadgen_path.is_file():
        c3_rows = [r for r in _read_jsonl(loadgen_path) if r.get("config") == "c3"]
        if c3_rows:
            err = _check_balance("c3", c3_rows)
            if err:
                return _result("K8", STATUS_FAIL, err)

    return _result("K8", STATUS_PASS, f"verified {len(lines)} nginx_access.log entries and 2-GPU distribution")


def _validate_prediction_file(path: Path, expected_ids: set[str], expected_model: str) -> str | None:
    rows = _read_jsonl(path)
    if len(rows) != len(expected_ids):
        return f"{path.name}: expected {len(expected_ids)} rows, got {len(rows)}"

    seen_ids: set[str] = set()
    conf_values: set[int] = set()
    lp_sums: set[float] = set()
    valid_count = 0

    required_keys = {"tag", "id", "model", "request_id", "x_upstream", "t_send", "t_recv", "status", "raw", "answer", "error"}

    for idx, row in enumerate(rows, start=1):
        missing_keys = required_keys - set(row.keys())
        if missing_keys:
            return f"{path.name} line {idx}: missing keys {sorted(missing_keys)}"
        item_id = str(row["id"])
        if item_id not in expected_ids:
            return f"{path.name} line {idx}: unknown id {item_id!r}"
        if item_id in seen_ids:
            return f"{path.name} line {idx}: duplicate id {item_id!r}"
        seen_ids.add(item_id)

        if row.get("model") != expected_model:
            return f"{path.name} line {idx}: model={row.get('model')!r} != {expected_model!r}"

        is_err = row.get("error") is not None or row.get("status") != 200
        if is_err:
            if row.get("answer") is not None:
                return f"{path.name} line {idx}: error/non-200 row must have answer=null"
            continue

        raw = row.get("raw")
        ans = row.get("answer")
        if not isinstance(raw, dict) or not isinstance(raw.get("logprobs"), list) or not raw["logprobs"]:
            return f"{path.name} line {idx}: missing raw.logprobs on non-error row"
        recomputed = recompute_answer_from_raw(raw)
        if recomputed is None or ans != recomputed:
            return f"{path.name} line {idx}: answer={ans} != recomputed {recomputed}"

        valid_count += 1
        conf_values.add(int(recomputed["conf_pct"]))
        lp_sums.add(round(sum(float(x["logprob"]) for x in raw["logprobs"]), 6))

    if valid_count >= 5 and len(conf_values) <= 1 and len(lp_sums) <= 1:
        return f"{path.name}: logprobs and conf_pct appear constant across all {valid_count} valid rows"
    return None


def check_k9(results_dir: Path, hidden_dir: Path | None = None, manifest_path: Path | None = None) -> dict[str, str]:
    mpath = manifest_path or ((hidden_dir / "manifest.csv") if hidden_dir and (hidden_dir / "manifest.csv").is_file() else (results_dir / "quality" / "manifest.csv"))
    base_path = results_dir / "quality" / "baseline_predictions.jsonl"
    pred_path = results_dir / "quality" / "predictions.jsonl"
    missing = [str(p) for p in (mpath, base_path, pred_path) if not p.is_file()]
    if missing:
        return _result("K9", STATUS_MISSING, f"missing {', '.join(missing)}")

    with open(mpath, encoding="utf-8", newline="") as f:
        expected_ids = {str(r["id"]).strip() for r in csv.DictReader(f) if str(r.get("id", "")).strip()}

    for path, role in ((base_path, "baseline"), (pred_path, "trained")):
        err = _validate_prediction_file(path, expected_ids, role)
        if err:
            return _result("K9", STATUS_FAIL, err)

    return _result("K9", STATUS_PASS, f"verified {len(expected_ids)} items in baseline and trained predictions")


def _within_1pct(actual: Any, expected: Any) -> bool:
    if actual is None or expected is None:
        return actual is expected
    a = float(actual)
    e = float(expected)
    if e == 0.0:
        return abs(a) <= 1e-6
    return abs(a - e) / abs(e) <= 0.01


def check_k10(results_dir: Path) -> dict[str, str]:
    raw_path = results_dir / "serving" / "loadgen_raw.jsonl"
    summary_path = results_dir / "serving" / "summary.json"
    timeline_path = results_dir / "serving" / "failover_timeline.json"
    missing = [str(p) for p in (raw_path, summary_path) if not p.is_file()]
    if missing:
        return _result("K10", STATUS_MISSING, f"missing {', '.join(missing)}")

    raw_rows = _read_jsonl(raw_path)
    timeline = json.loads(timeline_path.read_text(encoding="utf-8")) if timeline_path.is_file() else None
    expected = summarize_raw_rows(raw_rows, timeline=timeline)
    actual = json.loads(summary_path.read_text(encoding="utf-8"))

    for cfg in ("c1", "c2", "c3"):
        a_cfg = actual.get(cfg)
        e_cfg = expected.get(cfg)
        if not isinstance(a_cfg, dict):
            return _result("K10", STATUS_FAIL, f"summary.json missing '{cfg}'")
        if a_cfg.get("capacity") != e_cfg.get("capacity"):
            return _result("K10", STATUS_FAIL, f"{cfg}.capacity={a_cfg.get('capacity')} != {e_cfg.get('capacity')}")
        a_lvls = a_cfg.get("levels") or []
        e_lvls = e_cfg.get("levels") or []
        if len(a_lvls) != len(e_lvls):
            return _result("K10", STATUS_FAIL, f"{cfg}.levels count {len(a_lvls)} != {len(e_lvls)}")
        for a_l, e_l in zip(a_lvls, e_lvls):
            for exact_k in ("n", "run", "requests", "pass"):
                if a_l.get(exact_k) != e_l.get(exact_k):
                    return _result("K10", STATUS_FAIL, f"{cfg} n={e_l.get('n')} {exact_k}={a_l.get(exact_k)} != {e_l.get(exact_k)}")
            for approx_k in ("error_rate_pct", "throughput_rps", "ttft_p95_ms", "speed_p5_tps", "tokens_per_s"):
                if not _within_1pct(a_l.get(approx_k), e_l.get(approx_k)):
                    return _result(
                        "K10",
                        STATUS_FAIL,
                        f"{cfg} n={e_l.get('n')} {approx_k}={a_l.get(approx_k)} deviates >1% from {e_l.get(approx_k)}",
                    )

    a_fo = actual.get("failover") or {}
    e_fo = expected.get("failover") or {}
    for k in (
        "n_users",
        "errors_0_30",
        "errors_30_40",
        "errors_40_90",
        "stream_broken_0_30",
        "stream_broken_30_40",
        "stream_broken_40_90",
        "pass",
    ):
        if a_fo.get(k) != e_fo.get(k):
            return _result("K10", STATUS_FAIL, f"failover.{k}={a_fo.get(k)} != {e_fo.get(k)}")

    return _result("K10", STATUS_PASS, "summary.json matches recomputed metrics within tolerance")


def check_k11(results_dir: Path, live_dir: Path) -> dict[str, str]:
    timeline_path = results_dir / "serving" / "failover_timeline.json"
    err_log_path = results_dir / "serving" / "nginx_error.log"
    hb_path = live_dir / "heartbeat.jsonl"
    missing = [str(p) for p in (timeline_path, err_log_path, hb_path) if not p.is_file()]
    if missing:
        return _result("K11", STATUS_MISSING, f"missing {', '.join(missing)}")

    tl = json.loads(timeline_path.read_text(encoding="utf-8"))
    t0 = parse_utc_iso(tl.get("t0_utc"))
    stop_ts = parse_utc_iso(tl.get("stop_utc"))
    restart_ts = parse_utc_iso(tl.get("restart_utc"))
    if t0 is None or stop_ts is None:
        return _result("K11", STATUS_FAIL, "failover_timeline.json missing valid t0_utc or stop_utc")
    stop_offset = stop_ts - t0
    if not (28.0 <= stop_offset <= 32.0):
        return _result("K11", STATUS_FAIL, f"stop_utc offset {stop_offset:.2f}s outside 30±2s")
    if restart_ts is not None and restart_ts < t0 + 90.0:
        return _result("K11", STATUS_FAIL, "GPU 1 restarted before 90s failover window completed")
    if "127.0.0.1:8002" not in (tl.get("stopped_upstreams") or []):
        return _result("K11", STATUS_FAIL, "stopped_upstreams does not include 127.0.0.1:8002")

    # Check nginx_error.log for connection error on 127.0.0.1:8002 within 10s (+1s tolerance) after stop_ts.
    err_matched = False
    for line in err_log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "127.0.0.1:8002" not in line:
            continue
        m = _NGINX_ERR_TS_RE.match(line)
        if not m:
            continue
        err_ts = datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        if (stop_ts - 1.5) <= err_ts <= (stop_ts + 11.5):
            err_matched = True
            break
    if not err_matched:
        return _result("K11", STATUS_FAIL, "no 127.0.0.1:8002 error in nginx_error.log within 10s of stop_utc")

    # Check heartbeat.jsonl for GPU 1 memory drop within 15s after stop_ts.
    _, recs = _read_heartbeat(hb_path)
    before_mem: list[float] = []
    after_mem: list[float] = []
    for rec in recs:
        ts = parse_utc_iso(rec.get("ts_utc"))
        if ts is None:
            continue
        gpu1 = next((g for g in (rec.get("gpus") or []) if g.get("index") == 1), None)
        if not gpu1 or gpu1.get("mem_used_mb") is None:
            continue
        mem = float(gpu1["mem_used_mb"])
        if (stop_ts - 60.0) <= ts <= stop_ts:
            before_mem.append(mem)
        elif stop_ts < ts <= (stop_ts + 15.0):
            after_mem.append(mem)

    if not before_mem or not after_mem:
        return _result("K11", STATUS_FAIL, "missing GPU 1 heartbeat samples before/within 15s after stop_utc")
    if min(after_mem) >= max(before_mem):
        return _result(
            "K11",
            STATUS_FAIL,
            f"GPU 1 memory did not drop within 15s after stop (before max={max(before_mem)}, after min={min(after_mem)})",
        )

    return _result("K11", STATUS_PASS, f"stop at +{stop_offset:.1f}s verified in timeline, nginx_error.log, and GPU 1 heartbeat")


def check_k15(live_dir: Path) -> dict[str, str]:
    hb_path = live_dir / "heartbeat.jsonl"
    frames_dir = live_dir / "timelapse" / "frames"
    if not hb_path.is_file() or not frames_dir.is_dir():
        return _result("K15", STATUS_MISSING, "missing heartbeat.jsonl or timelapse/frames/")

    frame_files = sorted(frames_dir.glob("*.jpg"))
    if not frame_files:
        return _result("K15", STATUS_MISSING, "no .jpg frames in timelapse/frames/")

    _, recs = _read_heartbeat(hb_path)
    if not recs:
        return _result("K15", STATUS_FAIL, "heartbeat.jsonl is empty")

    hb_ts: list[float] = []
    hb_phases: list[str] = []
    hb_reasons: list[str] = []
    # Map sha256 -> earliest heartbeat index in heartbeat.jsonl.
    hash_seen: dict[str, int] = {}
    for hb_idx, rec in enumerate(recs):
        ts = parse_utc_iso(rec.get("ts_utc"))
        if ts is None:
            return _result("K15", STATUS_FAIL, f"heartbeat line {hb_idx + 1} has invalid ts_utc")
        hb_ts.append(ts)
        hb_phases.append(str(rec.get("phase", "")))
        hb_reasons.append(str(rec.get("reason", "")))
        for meta in (rec.get("files") or {}).values():
            if isinstance(meta, dict) and meta.get("sha256"):
                digest = str(meta["sha256"])
                if digest not in hash_seen:
                    hash_seen[digest] = hb_idx

    by_prefix: dict[str, list[tuple[int, Path]]] = {"train": [], "eval": []}
    for fp in frame_files:
        if fp.stat().st_size > 150 * 1024:
            return _result("K15", STATUS_FAIL, f"frame {fp.name} exceeds 150 KB ({fp.stat().st_size} bytes)")
        m = _FRAME_NAME_RE.match(fp.name)
        if not m:
            return _result("K15", STATUS_FAIL, f"unexpected frame filename {fp.name}")
        by_prefix[m.group(1)].append((int(m.group(2)), fp))

    for prefix, items in by_prefix.items():
        if not items:
            continue
        items.sort(key=lambda x: x[0])
        expected_nums = list(range(1, len(items) + 1))
        actual_nums = [num for num, _ in items]
        if actual_nums != expected_nums:
            return _result("K15", STATUS_FAIL, f"{prefix} frames non-consecutive: {actual_nums[:10]}")

        mp4 = live_dir / "timelapse" / f"{prefix}.mp4"
        if not mp4.is_file():
            return _result("K15", STATUS_FAIL, f"missing timelapse/{prefix}.mp4")
        if mp4.stat().st_size > 10 * 1024 * 1024:
            return _result("K15", STATUS_FAIL, f"{prefix}.mp4 exceeds 10 MB")

        phase_indices = [i for i, ph in enumerate(hb_phases) if ph == prefix]
        if not phase_indices:
            return _result("K15", STATUS_FAIL, f"no phase=='{prefix}' lines in heartbeat.jsonl for {prefix} frames")
        allowed_indices = set(phase_indices)
        exit_idx = phase_indices[-1] + 1
        if exit_idx < len(recs) and hb_reasons[exit_idx] == "phase-change":
            allowed_indices.add(exit_idx)

        last_hb_idx = -1
        frame_hb_indices: list[int] = []
        for _, fp in items:
            digest = _sha256_file(fp)
            if digest not in hash_seen:
                return _result("K15", STATUS_FAIL, f"frame {fp.name} sha256 missing from heartbeat.jsonl")
            hb_idx = hash_seen[digest]
            if hb_idx not in allowed_indices:
                return _result(
                    "K15",
                    STATUS_FAIL,
                    f"frame {fp.name} appeared in phase={hb_phases[hb_idx]!r} outside {prefix!r}",
                )
            if hb_idx < last_hb_idx:
                return _result("K15", STATUS_FAIL, f"frame {fp.name} appeared out of order in heartbeat.jsonl")
            last_hb_idx = hb_idx
            frame_hb_indices.append(hb_idx)

        # Verify capture timestamps are feasible under 20s ± 5s ([15s, 25s]) cadence.
        if len(frame_hb_indices) >= 2:
            first_idx = frame_hb_indices[0]
            hi = hb_ts[first_idx]
            lo = hb_ts[first_idx - 1] if first_idx > 0 else (hi - 1.0)
            for k in range(1, len(frame_hb_indices)):
                idx = frame_hb_indices[k]
                ub = hb_ts[idx]
                lb = hb_ts[idx - 1] if idx > 0 else (ub - 1.0)
                lo = max(lo + 15.0, lb)
                hi = min(hi + 25.0, ub)
                if lo > hi:
                    return _result(
                        "K15",
                        STATUS_FAIL,
                        f"{prefix} frame {items[k][1].name} violates 20±5s capture interval in heartbeat.jsonl",
                    )

    return _result("K15", STATUS_PASS, f"verified {len(frame_files)} timelapse frames and videos in heartbeat chain")


def run_selfcheck(
    *,
    results_dir: Path,
    live_dir: Path,
    app_dir: Path,
    tag: str,
    nonce: str,
    hidden_dir: Path | None = None,
    manifest_path: Path | None = None,
    recorder_sha256: str = RECORDER_SHA256,
) -> list[dict[str, str]]:
    """Run read-only self-checks K1, K2, K5, K6, K7, K8, K9, K10, K11, K15."""
    return [
        check_k1(live_dir, recorder_sha256),
        check_k2(results_dir, live_dir, app_dir, tag, nonce),
        check_k5(results_dir, live_dir),
        check_k6(results_dir, hidden_dir=hidden_dir, manifest_path=manifest_path, nonce=nonce),
        check_k7(results_dir),
        check_k8(results_dir),
        check_k9(results_dir, hidden_dir=hidden_dir, manifest_path=manifest_path),
        check_k10(results_dir),
        check_k11(results_dir, live_dir),
        check_k15(live_dir),
    ]


def main() -> None:
    ap = argparse.ArgumentParser(description="Read-only selfcheck for K1, K2, K5-K11, K15.")
    ap.add_argument("--results-dir", default=str(Path.home() / "hw" / "results"), help="Path to results/ directory")
    ap.add_argument("--live-dir", default=str(Path.home() / "evidence" / "evidence" / "live"), help="Path to evidence/live/ directory")
    ap.add_argument("--app-dir", default=str(app_root()), help="Path to app/ root")
    ap.add_argument("--hidden-dir", default=None, help="Optional hidden_eval/ directory")
    ap.add_argument("--manifest", default=None, help="Optional manifest.csv path")
    ap.add_argument("--tag", default=None, help="Machine tag (default: STUDENT_TAG env or hw-74b-2s9utb)")
    ap.add_argument("--nonce", default=None, help="NONCE value (default: NONCE env or 2s9utb)")
    ap.add_argument("--recorder-sha256", default=RECORDER_SHA256, help="Expected recorder.py sha256")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero on missing files as well as FAIL")
    args = ap.parse_args()

    results_dir = Path(args.results_dir).expanduser()
    live_dir = Path(args.live_dir).expanduser()
    app_dir = Path(args.app_dir).expanduser()
    hidden_dir = Path(args.hidden_dir).expanduser() if args.hidden_dir else None
    manifest_path = Path(args.manifest).expanduser() if args.manifest else None

    rows = run_selfcheck(
        results_dir=results_dir,
        live_dir=live_dir,
        app_dir=app_dir,
        tag=get_tag(args.tag),
        nonce=get_nonce(args.nonce),
        hidden_dir=hidden_dir,
        manifest_path=manifest_path,
        recorder_sha256=args.recorder_sha256,
    )

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['code']:<4} | {r['status']:<12} | {r['detail']}")

    has_fail = any(r["status"] == STATUS_FAIL for r in rows)
    has_missing = any(r["status"] == STATUS_MISSING for r in rows)
    if has_fail or (args.strict and has_missing):
        sys.exit(1)


if __name__ == "__main__":
    main()
