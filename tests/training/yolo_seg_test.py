"""YOLO-seg corpus helpers (issue #117 AC-DET-12, AC-DET-13, AC-DET-14)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from clave.data.examples import CameraCapture, Example, ObjectLabel, Origin
from clave.training.yolo_seg import (
    export_dataset,
    instance_masks,
    mean_mask_iou,
    ultralytics_train_settings,
    yolo_seg_batches,
)


def _example_with_map() -> Example:
    frame = np.zeros((32, 40, 3), dtype=np.uint8)
    ids = np.zeros((32, 40), dtype=np.uint16)
    ids[8:20, 10:26] = 7
    label = ObjectLabel(
        object_id=7,
        material_class="M-01",
        channel="CH-PET",
        position=np.asarray((0.0, 0.0, 0.9), dtype=np.float64),
        in_reachable_window=True,
        bbox=(10, 8, 25, 19),
    )
    capture = CameraCapture(
        camera_id="gate_wide", frame=frame, labels=(label,), instance_ids=ids
    )
    return Example(
        frame=frame,
        labels=(label,),
        simulated_time=1.0,
        seed=0,
        config_digest="deadbeef",
        origin=Origin.SIMULATED,
        captures=(capture,),
    )


def test_ac_det_12_instance_masks_come_from_corpus_without_simulator() -> None:
    """AC-DET-12: masks are derived from stored instance maps only."""
    pairs = instance_masks(_example_with_map())
    assert len(pairs) == 1
    class_index, mask = pairs[0]
    assert class_index == 0
    assert int(mask.sum()) == 12 * 16


def test_ac_det_12_export_writes_yolo_dataset(tmp_path: Path) -> None:
    """AC-DET-12: export builds images/labels/data.yaml from corpus examples."""
    data_yaml = export_dataset((_example_with_map(),), tmp_path / "yolo")
    assert data_yaml.is_file()
    assert (tmp_path / "yolo" / "images" / "000000.jpg").is_file()
    assert (tmp_path / "yolo" / "labels" / "000000.txt").is_file()
    text = (tmp_path / "yolo" / "labels" / "000000.txt").read_text().strip()
    assert text.startswith("0 ")


def test_ac_det_13_mean_mask_iou_scores_overlap() -> None:
    """AC-DET-13: identical masks score 1.0; disjoint score 0.0."""
    mask = np.zeros((10, 10), dtype=bool)
    mask[2:5, 2:5] = True
    assert mean_mask_iou([mask], [mask]) == 1.0
    other = np.zeros((10, 10), dtype=bool)
    other[7:9, 7:9] = True
    assert mean_mask_iou([other], [mask]) == 0.0


def test_ac_det_25_export_drops_stale_pairs_and_keeps_other_files(
    tmp_path: Path,
) -> None:
    """AC-DET-25: a new export removes owned jpg and txt files only."""
    root = tmp_path / "yolo"
    images = root / "images"
    labels = root / "labels"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    (images / "000000.jpg").write_bytes(b"stale-image")
    (images / "000001.jpg").write_bytes(b"stale-image")
    (images / "keep.png").write_bytes(b"keep-png")
    (labels / "000000.txt").write_text("stale label\n")
    (labels / "000001.txt").write_text("9 0.1 0.1 0.2 0.2 0.3 0.3\n")
    (labels / "notes.md").write_text("keep this label note\n")
    (root / "data.yaml").write_text("stale: true\n")
    (root / "README.txt").write_text("keep this note\n")
    (root / "cache").mkdir()
    (root / "cache" / "weights.bin").write_bytes(b"keep")

    data_yaml = export_dataset((_example_with_map(),), root)

    assert data_yaml.is_file()
    assert "stale" not in data_yaml.read_text()
    assert (images / "000000.jpg").is_file()
    assert (images / "000000.jpg").read_bytes() != b"stale-image"
    assert not (images / "000001.jpg").exists()
    assert (images / "keep.png").read_bytes() == b"keep-png"
    label = (labels / "000000.txt").read_text()
    assert label.startswith("0 ")
    assert not (labels / "000001.txt").exists()
    assert (labels / "notes.md").read_text() == "keep this label note\n"
    assert (root / "README.txt").read_text() == "keep this note\n"
    assert (root / "cache" / "weights.bin").read_bytes() == b"keep"


def test_ac_det_26_ultralytics_does_not_receive_batch_size_or_learning_rate() -> None:
    """AC-DET-26: the Ultralytics call caps batch and omits the learning rate."""
    settings = ultralytics_train_settings(epochs=5, example_count=10, seed=0)
    assert settings["batch"] == 4
    assert settings["imgsz"] == 640
    assert settings["epochs"] == 5
    assert "lr0" not in settings
    assert "learning_rate" not in settings
    assert "optimizer" not in settings
    assert "batch_size" not in settings
    small = ultralytics_train_settings(epochs=5, example_count=2, seed=0)
    assert small["batch"] == 2
    floor = ultralytics_train_settings(epochs=0, example_count=0, seed=1)
    assert floor["epochs"] == 1
    assert floor["batch"] == 1


def test_ac_det_14_batches_expose_pixels_not_object_ids() -> None:
    """AC-DET-14: batch contents are frames and masks, never object ids."""
    batches = list(yolo_seg_batches((_example_with_map(),), batch_size=1))
    assert len(batches) == 1
    frames, targets = batches[0]
    assert frames[0].shape == (32, 40, 3)
    class_index, mask = targets[0][0]
    assert isinstance(class_index, int)
    assert mask.dtype == bool
