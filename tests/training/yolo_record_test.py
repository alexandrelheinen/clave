"""YOLO-seg run records from Ultralytics results (AC-DET-22 through AC-DET-24)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from clave.cli import main
from clave.training.config import TrainingConfig
from clave.training.runner import TrainingRun, _train_yolo_seg, rebuild_yolo_run_record
from clave.training.sample import FrameSample
from clave.training.yolo_seg import YoloSegError, read_ultralytics_results

ROOT = Path(__file__).resolve().parents[2]

_HEADER = (
    "epoch, time, train/box_loss, train/seg_loss, train/cls_loss, train/dfl_loss, "
    "metrics/mAP50-95(M)\n"
)
_ROWS = (
    "1, 10, 1.0, 0.5, 0.25, 0.25, 0.25\n"
    "2, 25, 0.5, 0.25, 0.125, 0.125, 0.5\n"
    "3, 40, 0.25, 0.125, 0.0625, 0.0625, 0.125\n"
)
_RESULTS = _HEADER + _ROWS


def _write_results(directory: Path, text: str = _RESULTS, imgsz: int = 640) -> Path:
    """Write a fake Ultralytics run directory and return it."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.csv").write_text(text)
    (directory / "args.yaml").write_text(f"imgsz: {imgsz}\n")
    return directory


def _record() -> TrainingRun:
    """A run record whose epoch list is the placeholder this bug wrote."""
    return TrainingRun(
        candidate="yolo8n-seg",
        seed=0,
        config_digest="c" * 64,
        dataset_digest="d" * 64,
        machine="test-machine",
        threads=2,
        environment={"python": "3.12"},
        input_side_pixels=224,
        resident_limit_bytes=123,
        sample_digest="sample-digest",
        epochs=[],
    )


def test_ac_det_22_a_results_file_fills_one_epoch_per_row(tmp_path: Path) -> None:
    """AC-DET-22: each results row becomes one epoch with loss, time, and mAP."""
    csv_path = _write_results(tmp_path / "train") / "results.csv"
    epochs = read_ultralytics_results(csv_path)
    assert [epoch.index for epoch in epochs] == [0, 1, 2]
    assert epochs[0].loss == 2.0
    assert epochs[1].loss == 1.0
    assert epochs[2].loss == 0.5
    assert epochs[0].seconds == 10.0
    assert epochs[1].seconds == 15.0
    assert epochs[2].seconds == 15.0
    assert [epoch.selection_score for epoch in epochs] == [0.25, 0.5, 0.125]


def test_ac_det_22_an_equal_score_keeps_the_earlier_epoch(tmp_path: Path) -> None:
    """AC-DET-22: a tied mask mAP does not move best_epoch forward."""
    text = (
        "epoch,time,train/box_loss,train/seg_loss,train/cls_loss,train/dfl_loss,"
        "metrics/mAP50-95(M)\n"
        "1,10,1,0,0,0,0.5\n"
        "2,20,1,0,0,0,0.5\n"
    )
    run_dir = _write_results(tmp_path, text)
    record_path = tmp_path / "yolo8n-seg.run.json"
    _record().write(record_path)
    rebuilt = rebuild_yolo_run_record(run_dir / "results.csv", record_path)
    assert rebuilt.epochs[0].selection_score == rebuilt.epochs[1].selection_score
    assert rebuilt.epochs[1].seconds == 10.0
    assert rebuilt.best_score == 0.5
    assert rebuilt.best_epoch == 0
    assert rebuilt.epochs_without_improvement == 1


def test_ac_det_22_seconds_are_zero_when_time_is_absent(tmp_path: Path) -> None:
    """AC-DET-22: a results file without a time column still records the losses."""
    text = (
        "epoch,train/box_loss,train/seg_loss,train/cls_loss,train/dfl_loss,"
        "metrics/mAP50-95(M)\n"
        "1,1,0,0,0,0.25\n"
    )
    epochs = read_ultralytics_results(_write_results(tmp_path, text) / "results.csv")
    assert epochs[0].seconds == 0.0
    assert epochs[0].loss == 1.0
    assert epochs[0].selection_score == 0.25


def test_ac_det_23_a_missing_or_unreadable_results_file_is_an_error(
    tmp_path: Path,
) -> None:
    """AC-DET-23: missing, empty, and non-numeric results fail by name."""
    missing = tmp_path / "results.csv"
    with pytest.raises(YoloSegError, match="missing"):
        read_ultralytics_results(missing)

    empty = tmp_path / "empty.csv"
    empty.write_text("")
    with pytest.raises(YoloSegError, match="empty"):
        read_ultralytics_results(empty)

    header_only = tmp_path / "header.csv"
    header_only.write_text(_HEADER)
    with pytest.raises(YoloSegError, match="empty"):
        read_ultralytics_results(header_only)

    short = tmp_path / "short.csv"
    short.write_text("epoch,train/box_loss\n1,0.1\n")
    with pytest.raises(YoloSegError, match="train/seg_loss"):
        read_ultralytics_results(short)

    broken = tmp_path / "broken.csv"
    broken.write_text(_HEADER + "1, 10, no, 0.5, 0.25, 0.25, 0.25\n")
    with pytest.raises(YoloSegError, match="not a number"):
        read_ultralytics_results(broken)


def test_ac_det_23_training_does_not_store_a_zero_loss_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DET-23: a finished train with no results file does not record loss 0."""
    config = replace(
        TrainingConfig.load(ROOT / "configs/training/yolo8n_seg.yml"),
        dataset=tmp_path,
        checkpoints=tmp_path / "runs",
    )
    run = _record()

    def _draw(*_args: object, **_kwargs: object) -> FrameSample:
        return FrameSample(
            samples_per_crossing=3,
            dataset_digest="d" * 64,
            along_travel=1.0,
            capture_interval_seconds=0.5,
            seed=0,
            picks={},
        )

    def _examples(*_args: object, **_kwargs: object) -> tuple[object, ...]:
        return ()

    def _train(*_args: object, **_kwargs: object) -> Path:
        return config.checkpoints / "yolo8n-seg.pt"

    monkeypatch.setattr("clave.training.runner._draw_sample", _draw)
    monkeypatch.setattr("clave.training.runner._examples_for_sample", _examples)
    monkeypatch.setattr("clave.training.yolo_seg.train_from_examples", _train)

    finished = _train_yolo_seg(config, None, run, tmp_path / "world.yml")
    assert finished.completed is False
    assert finished.epochs == []
    assert finished.unavailable_reason is not None
    assert "results.csv" in finished.unavailable_reason
    written = json.loads((config.checkpoints / "yolo8n-seg.run.json").read_text())
    assert written["epochs"] == []
    assert written["completed"] is False


def test_ac_det_22_training_records_the_ultralytics_epochs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DET-22: the training path stores the results file, at the trained side."""
    config = replace(
        TrainingConfig.load(ROOT / "configs/training/yolo8n_seg.yml"),
        dataset=tmp_path,
        checkpoints=tmp_path / "runs",
    )
    run = _record()

    def _draw(*_args: object, **_kwargs: object) -> FrameSample:
        return FrameSample(
            samples_per_crossing=3,
            dataset_digest="d" * 64,
            along_travel=1.0,
            capture_interval_seconds=0.5,
            seed=0,
            picks={},
        )

    def _train(*_args: object, **kwargs: object) -> Path:
        checkpoints = kwargs["checkpoints"]
        assert isinstance(checkpoints, Path)
        _write_results(checkpoints / ".yolo8n-seg-runs" / "train")
        return checkpoints / "yolo8n-seg.pt"

    monkeypatch.setattr("clave.training.runner._draw_sample", _draw)
    monkeypatch.setattr(
        "clave.training.runner._examples_for_sample",
        lambda *_args, **_kwargs: (),
    )
    monkeypatch.setattr("clave.training.yolo_seg.train_from_examples", _train)

    finished = _train_yolo_seg(config, None, run, tmp_path / "world.yml")
    assert finished.completed is True
    assert finished.unavailable_reason is None
    assert [epoch.index for epoch in finished.epochs] == [0, 1, 2]
    assert finished.epochs[0].loss == 2.0
    assert finished.epochs[1].selection_score == 0.5
    assert finished.best_score == 0.5
    assert finished.best_epoch == 1
    assert finished.epochs_without_improvement == 1
    assert finished.selection_metric == "mask_map50_95"
    assert finished.input_side_pixels == 640
    assert finished.dataset_digest == "d" * 64
    written = json.loads((config.checkpoints / "yolo8n-seg.run.json").read_text())
    assert written["input_side_pixels"] == 640
    assert written["selection_metric"] == "mask_map50_95"
    assert len(written["epochs"]) == 3


def test_ac_det_24_an_existing_run_record_is_rebuilt_without_training(
    tmp_path: Path,
) -> None:
    """AC-DET-24: the command rewrites epochs and keeps the run identity."""
    run_dir = _write_results(tmp_path / "train", imgsz=512)
    record_path = tmp_path / "yolo8n-seg.run.json"
    original = _record()
    original.input_side_pixels = 224
    original.write(record_path)
    before = record_path.read_text()
    checkpoint = tmp_path / "yolo8n-seg.pt"
    checkpoint.write_bytes(b"checkpoint-bytes")

    assert (
        main(
            [
                "yolo-run-record",
                "--results",
                str(run_dir),
                "--record",
                str(record_path),
            ]
        )
        == 0
    )

    written = json.loads(record_path.read_text())
    assert written["candidate"] == "yolo8n-seg"
    assert written["seed"] == 0
    assert written["config_digest"] == "c" * 64
    assert written["dataset_digest"] == "d" * 64
    assert written["machine"] == "test-machine"
    assert written["environment"] == {"python": "3.12"}
    assert written["sample_digest"] == "sample-digest"
    assert written["input_side_pixels"] == 512
    assert written["best_score"] == 0.5
    assert written["best_epoch"] == 1
    assert written["selection_metric"] == "mask_map50_95"
    assert written["completed"] is True
    assert [epoch["loss"] for epoch in written["epochs"]] == [2.0, 1.0, 0.5]
    assert checkpoint.read_bytes() == b"checkpoint-bytes"
    assert record_path.read_text() != before

    untouched = tmp_path / "kept.run.json"
    original.write(untouched)
    kept = untouched.read_text()
    assert (
        main(
            [
                "yolo-run-record",
                "--results",
                str(tmp_path / "absent"),
                "--record",
                str(untouched),
            ]
        )
        == 1
    )
    assert untouched.read_text() == kept
