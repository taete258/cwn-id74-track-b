"""CPU-only unit tests for VoiceOfCustomer training utilities (no GPU required)."""

from __future__ import annotations

import csv
import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from common import (
    MAX_CHARS,
    TRAIN_EXPECTED_TOTAL,
    TRAIN_LOG_FIELDS,
    TRAIN_SAMPLE_SIZE,
    VAL_EXPECTED_TOTAL,
    VAL_LOG_FIELDS,
    VAL_SAMPLE_SIZE,
    append_csv_row,
    compute_metrics,
    compute_seed,
    get_system_prompt,
    parse_label_from_raw,
    resolve_out_dir,
    select_indices,
    select_train_val_indices,
    truncate_text,
)


class TestCommon(unittest.TestCase):
    def test_seed_formula(self) -> None:
        nonce = "k7m2qx9d4tza"
        expected = int(hashlib.sha256(nonce.encode()).hexdigest()[:8], 16)
        self.assertEqual(compute_seed(nonce), expected)

        old = os.environ.get("NONCE")
        try:
            os.environ["NONCE"] = "abc123"
            self.assertEqual(
                compute_seed(),
                int(hashlib.sha256(b"abc123").hexdigest()[:8], 16),
            )
        finally:
            if old is None:
                os.environ.pop("NONCE", None)
            else:
                os.environ["NONCE"] = old

    def test_row_selection_formula(self) -> None:
        seed = compute_seed("2s9utb")
        tr1, va1 = select_train_val_indices(seed)
        tr2, va2 = select_train_val_indices(seed)

        self.assertEqual(tr1, tr2)
        self.assertEqual(va1, va2)
        self.assertEqual(len(tr1), TRAIN_SAMPLE_SIZE)
        self.assertEqual(len(va1), VAL_SAMPLE_SIZE)
        self.assertEqual(len(set(tr1)), TRAIN_SAMPLE_SIZE)
        self.assertEqual(len(set(va1)), VAL_SAMPLE_SIZE)
        self.assertEqual(tr1, sorted(tr1))
        self.assertEqual(va1, sorted(va1))
        self.assertTrue(0 <= tr1[0] and tr1[-1] < TRAIN_EXPECTED_TOTAL)
        self.assertTrue(0 <= va1[0] and va1[-1] < VAL_EXPECTED_TOTAL)

        with self.assertRaises(ValueError):
            select_train_val_indices(seed, train_total=100, val_total=2404, strict_totals=True)
        with self.assertRaises(ValueError):
            select_indices(10, 20, seed)

    def test_truncate_500_chars_thai_unicode(self) -> None:
        long_thai = "  " + ("ก็" * 300) + "  "  # "ก็" = 2 code points -> 600 code points
        out = truncate_text(long_thai)
        self.assertEqual(len(out), MAX_CHARS)
        self.assertFalse(out.startswith(" "))

        short = "  ดีมากเลย  "
        self.assertEqual(truncate_text(short), "ดีมากเลย")

    def test_csv_log_writing_and_flush(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            train_csv = Path(tmp) / "train-log.csv"
            val_csv = Path(tmp) / "val-log.csv"

            append_csv_row(
                train_csv,
                TRAIN_LOG_FIELDS,
                {
                    "tag": "hw-74b-2s9utb",
                    "ts_utc": "2026-12-18T01:00:00.000Z",
                    "step": 1,
                    "epoch": 0.1,
                    "train_loss": 1.234,
                    "lr": 0.0002,
                    "gpu_mem_mb": 0.0,
                },
            )
            append_csv_row(
                train_csv,
                TRAIN_LOG_FIELDS,
                {
                    "tag": "hw-74b-2s9utb",
                    "ts_utc": "2026-12-18T01:00:05.000Z",
                    "step": 2,
                    "epoch": 0.2,
                    "train_loss": 1.111,
                    "lr": 0.0002,
                    "gpu_mem_mb": 0.0,
                },
            )
            append_csv_row(
                val_csv,
                VAL_LOG_FIELDS,
                {
                    "tag": "hw-74b-2s9utb",
                    "ts_utc": "2026-12-18T01:01:00.000Z",
                    "epoch": 1,
                    "step": 10,
                    "val_loss": 0.95,
                    "val_metric": 0.683,
                },
            )

            with open(train_csv, encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)
            self.assertEqual(list(rows[0].keys()), TRAIN_LOG_FIELDS)
            self.assertEqual(rows[1]["step"], "2")

            with open(val_csv, encoding="utf-8", newline="") as f:
                vrows = list(csv.DictReader(f))
            self.assertEqual(len(vrows), 1)
            self.assertEqual(list(vrows[0].keys()), VAL_LOG_FIELDS)
            self.assertEqual(vrows[0]["val_metric"], "0.683")

    def test_system_prompt_file(self) -> None:
        prompt = get_system_prompt()
        self.assertIn("pos", prompt)
        self.assertIn("neu", prompt)
        self.assertIn("neg", prompt)
        self.assertIn("q", prompt)

    def test_metrics_match_problem_md_example(self) -> None:
        y_true = ["neg", "neg", "neg", "neu", "neu", "pos", "pos", "q"]
        y_pred = ["neg", "neg", "neu", "neu", "neg", "pos", "neu", "q"]
        m = compute_metrics(y_true, y_pred)
        self.assertEqual(m["macro_f1"], 0.683)
        self.assertEqual(m["recall_neg"], 0.667)
        self.assertEqual(m["accuracy_pct"], 62.5)

    def test_parse_label_and_smoke_dir_guard(self) -> None:
        self.assertEqual(parse_label_from_raw('{"label": "NEG"}'), "neg")
        self.assertEqual(parse_label_from_raw('```json\n{"label": "pos"}\n```'), "pos")
        self.assertIsNone(parse_label_from_raw("not json"))

        with self.assertRaises(ValueError):
            resolve_out_dir("~/hw/results/train", smoke=True)


if __name__ == "__main__":
    unittest.main()
