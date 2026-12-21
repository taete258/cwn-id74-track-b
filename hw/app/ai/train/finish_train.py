"""Generate curves.png and model-card.json from real training logs and adapter.tar.gz."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

from common import get_tag, resolve_out_dir, sha256_file


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _compute_train_seconds(train_rows: list[dict], run_state_path: Path) -> float:
    if run_state_path.exists():
        state = json.loads(run_state_path.read_text(encoding="utf-8"))
        if "train_seconds" in state:
            return round(float(state["train_seconds"]), 2)
    if len(train_rows) >= 2:
        t0 = datetime.fromisoformat(train_rows[0]["ts_utc"].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(train_rows[-1]["ts_utc"].replace("Z", "+00:00"))
        return round((t1 - t0).total_seconds(), 2)
    return 0.0


def _plot_curves(train_rows: list[dict], val_rows: list[dict], out_path: Path, best_epoch: int) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    steps = [int(r["step"]) for r in train_rows]
    train_losses = [float(r["train_loss"]) for r in train_rows]

    val_steps = [int(r["step"]) for r in val_rows]
    val_losses = [float(r["val_loss"]) for r in val_rows]
    val_metrics = [float(r["val_metric"]) for r in val_rows]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5))

    ax1.plot(steps, train_losses, color="#6c8ebf", lw=1.2, label="Train loss (per step)")
    if val_steps:
        ax1.plot(val_steps, val_losses, "o-", color="#d1495b", lw=2, label="Val loss (per epoch)")
    ax1.set_xlabel("Optimizer step")
    ax1.set_ylabel("Cross-entropy loss")
    ax1.set_title("Training & Validation Loss")
    ax1.grid(alpha=0.3)
    ax1.legend()

    if val_rows:
        epochs = [int(r["epoch"]) for r in val_rows]
        ax2.plot(epochs, val_metrics, "o-", color="#2b9348", lw=2, label="Val macro_f1")
        for ep, m in zip(epochs, val_metrics):
            if ep == best_epoch:
                ax2.scatter([ep], [m], s=140, facecolors="none", edgecolors="black", lw=2, zorder=5,
                            label=f"Best epoch {ep} ({m:.3f})")
    ax2.set_xlabel("Epoch")
    ax2.set_ylabel("macro_f1")
    ax2.set_title("Validation macro_f1")
    ax2.grid(alpha=0.3)
    ax2.legend()

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description="Finalize training artifacts: curves.png and model-card.json.")
    ap.add_argument("--out_dir", default=None, help="Training results directory (default: ~/hw/results/train)")
    ap.add_argument("--smoke", action="store_true", help="Smoke mode (uses non-~/hw/results directory)")
    args = ap.parse_args()

    out_dir = resolve_out_dir(args.out_dir, smoke=args.smoke)
    train_log_path = out_dir / "train-log.csv"
    val_log_path = out_dir / "val-log.csv"
    config_path = out_dir / "train-config.json"
    tar_path = out_dir / "weights" / "adapter.tar.gz"

    train_rows = _read_csv(train_log_path)
    val_rows = _read_csv(val_log_path)
    if not train_rows or not val_rows:
        raise RuntimeError("train-log.csv and val-log.csv must be non-empty")

    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    best_row = max(val_rows, key=lambda r: float(r["val_metric"]))
    best_epoch = int(best_row["epoch"])

    _plot_curves(train_rows, val_rows, out_dir / "curves.png", best_epoch=best_epoch)

    if not tar_path.exists():
        raise FileNotFoundError(f"Missing adapter archive: {tar_path}")
    digest, size_bytes = sha256_file(tar_path)

    model_card = {
        "tag": cfg.get("tag") or get_tag(),
        "base_model": cfg["base_model"],
        "train_seconds": _compute_train_seconds(train_rows, out_dir / "run_state.json"),
        "best_epoch": best_epoch,
        "files": [
            {
                "name": tar_path.name,
                "sha256": digest,
                "bytes": size_bytes,
            }
        ],
    }
    (out_dir / "model-card.json").write_text(
        json.dumps(model_card, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"status": "ok", "model_card": model_card}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
