"""Train and score YOLO-seg from corpus instance maps without a live simulator.

Issue #117: AC-DET-12, AC-DET-13, AC-DET-14. The run record and the export
directory are AC-DET-22 through AC-DET-26.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from numpy.typing import NDArray

from clave.data.examples import Example
from clave.errors import ClaveError
from clave.taxonomy import CLASS_COUNT, MATERIAL_CLASSES
from clave.training.adapters import CLASS_INDEX

CANDIDATE = "yolo8n-seg"
"""Registry name for the Ultralytics YOLOv8n-seg candidate."""

INPUT_SIDE_PIXELS = 640
"""Square side passed to Ultralytics as `imgsz`."""

ULTRALYTICS_BATCH_CAP = 4
"""Largest batch this path gives Ultralytics. Not `training.batch_size`."""

SELECTION_METRIC = "mask_map50_95"
"""Run-record name for `metrics/mAP50-95(M)`."""

_LOSS_COLUMNS = (
    "train/box_loss",
    "train/seg_loss",
    "train/cls_loss",
    "train/dfl_loss",
)
_SELECTION_COLUMN = "metrics/mAP50-95(M)"
_EPOCH_COLUMN = "epoch"
_TIME_COLUMN = "time"
_REQUIRED_COLUMNS = (_EPOCH_COLUMN, *_LOSS_COLUMNS, _SELECTION_COLUMN)


class YoloSegError(ClaveError):
    """YOLO-seg training or scoring cannot proceed."""


@dataclass(frozen=True)
class UltralyticsEpoch:
    """One Ultralytics results row, with the epoch index starting at zero."""

    index: int
    loss: float
    seconds: float
    selection_score: float


def ultralytics_results_path(checkpoints: Path) -> Path:
    """Return the `results.csv` path for the run this package starts.

    Args:
        checkpoints: Directory passed to training as the checkpoint root.

    Returns:
        `checkpoints/.yolo8n-seg-runs/train/results.csv`.
    """
    return checkpoints / f".{CANDIDATE}-runs" / "train" / "results.csv"


def ultralytics_artifacts(results: Path) -> tuple[Path, Path]:
    """Return `results.csv` and `args.yaml` for a file or a run directory.

    Args:
        results: Either `results.csv`, or the directory that contains it.

    Returns:
        The csv path and the args path. Neither file is required to exist yet.
    """
    if results.is_dir():
        return results / "results.csv", results / "args.yaml"
    return results, results.with_name("args.yaml")


def read_ultralytics_results(path: Path) -> tuple[UltralyticsEpoch, ...]:
    """Read one epoch per data row from an Ultralytics `results.csv`.

    Args:
        path: The results file Ultralytics wrote.

    Returns:
        Epochs in file order. The index is the Ultralytics epoch minus one.
        Loss is the sum of the box, segmentation, classification, and
        distribution-focal training losses. `seconds` is the gap in the
        cumulative `time` column, or 0 when that column is absent.

    Raises:
        YoloSegError: If the file is missing, empty, or a required cell
            cannot be read.
    """
    if not path.is_file():
        raise YoloSegError(f"Ultralytics results {path} are missing")
    try:
        text = path.read_text()
    except OSError as error:
        raise YoloSegError(
            f"Ultralytics results {path} cannot be read: {error}"
        ) from error
    if not text.strip():
        raise YoloSegError(f"Ultralytics results {path} are empty")
    reader = csv.DictReader(text.splitlines())
    fieldnames = reader.fieldnames
    if not fieldnames:
        raise YoloSegError(f"Ultralytics results {path} are empty")
    canonical = {name.strip(): name for name in fieldnames if name and name.strip()}
    missing = [column for column in _REQUIRED_COLUMNS if column not in canonical]
    if missing:
        listed = ", ".join(missing)
        raise YoloSegError(f"Ultralytics results {path} are missing {listed}")
    found: list[UltralyticsEpoch] = []
    previous_time = 0.0
    has_time = _TIME_COLUMN in canonical
    for row in reader:
        if _blank_row(row):
            continue
        row_number = len(found) + 1
        index = _epoch_index(_cell(row, canonical, _EPOCH_COLUMN), path, row_number)
        if index != len(found):
            raise YoloSegError(
                f"Ultralytics results {path} row {row_number} epoch is "
                f"{index + 1}, expected {len(found) + 1}"
            )
        loss = sum(
            _number(_cell(row, canonical, column), path, row_number, column)
            for column in _LOSS_COLUMNS
        )
        if has_time:
            current = _number(
                _cell(row, canonical, _TIME_COLUMN), path, row_number, _TIME_COLUMN
            )
            if current < previous_time:
                raise YoloSegError(
                    f"Ultralytics results {path} row {row_number} time went backwards"
                )
            seconds = current - previous_time
            previous_time = current
        else:
            seconds = 0.0
        score = _number(
            _cell(row, canonical, _SELECTION_COLUMN),
            path,
            row_number,
            _SELECTION_COLUMN,
        )
        found.append(
            UltralyticsEpoch(
                index=index,
                loss=loss,
                seconds=seconds,
                selection_score=score,
            )
        )
    if not found:
        raise YoloSegError(f"Ultralytics results {path} are empty")
    return tuple(found)


def image_side_from_args(path: Path) -> int:
    """Read the square image side Ultralytics stored in `args.yaml`.

    Args:
        path: The `args.yaml` beside `results.csv`.

    Returns:
        `imgsz` as one positive integer. A list of equal sides returns that side.

    Raises:
        YoloSegError: If the file or `imgsz` cannot be read.
    """
    if not path.is_file():
        raise YoloSegError(
            f"{path} is missing, so the trained image side cannot be read"
        )
    try:
        loaded = yaml.safe_load(path.read_text())
    except yaml.YAMLError as error:
        raise YoloSegError(f"{path} is not readable YAML: {error}") from error
    if not isinstance(loaded, dict) or "imgsz" not in loaded:
        raise YoloSegError(f"{path} has no imgsz")
    return _image_side(loaded["imgsz"], path)


def ultralytics_train_settings(
    *,
    epochs: int,
    example_count: int,
    seed: int,
) -> dict[str, int | bool | str]:
    """Return the arguments this path passes to Ultralytics `model.train`.

    `training.batch_size` and `training.learning_rate` are not included.
    The batch is capped so the development machine stays inside its resident
    budget. The optimizer is omitted, so Ultralytics keeps `optimizer=auto`
    and does not read `lr0` (AC-DET-26).

    Args:
        epochs: Epochs requested by the training file. Zero becomes one.
        example_count: Examples handed to the exporter.
        seed: Training seed.

    Returns:
        Keyword arguments, without `data`, `project`, or `name`.
    """
    return {
        "epochs": max(1, epochs),
        "imgsz": INPUT_SIDE_PIXELS,
        "batch": min(ULTRALYTICS_BATCH_CAP, max(1, example_count)),
        "seed": seed,
        "exist_ok": True,
        "verbose": False,
        "workers": 0,
        "device": "cpu",
        "plots": False,
    }


def instance_masks(
    example: Example,
) -> tuple[tuple[int, NDArray[np.bool_]], ...]:
    """Return (class_index, mask) pairs from the corpus instance map.

    Args:
        example: A capture that may carry `instance_ids` on its primary frame
            or first camera capture.

    Returns:
        One entry per visible instance with a non-empty mask. Empty when the
        example has no instance map.
    """
    ids = _instance_map(example)
    if ids is None:
        return ()
    by_serial = {label.object_id: label for label in example.visible_labels}
    found: list[tuple[int, NDArray[np.bool_]]] = []
    for serial in np.unique(ids):
        if int(serial) == 0:
            continue
        label = by_serial.get(int(serial))
        if label is None:
            continue
        mask = ids == serial
        if not bool(mask.any()):
            continue
        found.append((CLASS_INDEX[label.material_class], np.asarray(mask, dtype=bool)))
    return tuple(found)


def export_dataset(examples: Sequence[Example], root: Path) -> Path:
    """Write a YOLO-seg dataset from corpus examples.

    Files this exporter owns are removed first: `images/*.jpg`,
    `labels/*.txt`, and `data.yaml`. Every other file under `root` stays
    (AC-DET-25).

    Args:
        examples: Frames with instance maps. Examples without masks are skipped.
        root: Directory that receives `images/`, `labels/`, and `data.yaml`.

    Returns:
        The path to `data.yaml`.

    Raises:
        YoloSegError: If no example carried a usable instance map, or if
            `images/` or `labels/` is not a real directory.
    """
    _clear_owned_export(root)
    images = root / "images"
    labels = root / "labels"
    images.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    written = 0
    for index, example in enumerate(examples):
        masks = instance_masks(example)
        if not masks:
            continue
        name = f"{index:06d}"
        _write_image(example.frame, images / f"{name}.jpg")
        _write_label(masks, labels / f"{name}.txt")
        written += 1
    if written == 0:
        raise YoloSegError(
            "no corpus example carried an instance map YOLO-seg can train on"
        )
    data_yaml = root / "data.yaml"
    names = {index: entry.id for index, entry in enumerate(MATERIAL_CLASSES)}
    data_yaml.write_text(
        "\n".join(
            [
                f"path: {root.resolve()}",
                "train: images",
                "val: images",
                f"nc: {CLASS_COUNT}",
                f"names: {json.dumps(names)}",
                "",
            ]
        )
    )
    return data_yaml


def yolo_seg_batches(
    examples: tuple[Example, ...],
    batch_size: int,
    augment: bool = False,
    input_side: int | None = None,
) -> Iterator[
    tuple[list[NDArray[np.uint8]], list[tuple[tuple[int, NDArray[np.bool_]], ...]]]
]:
    """Yield RGB frames paired with instance masks for scoring and smoke tests.

    Args:
        examples: Corpus examples.
        batch_size: Examples per batch.
        augment: Unused; Ultralytics owns augmentation during its train loop.
        input_side: Unused; kept so the call shape matches other batchers.

    Yields:
        Parallel lists of frames and per-frame instance mask tuples.
    """
    del augment, input_side
    usable = [item for item in examples if instance_masks(item)]
    for start in range(0, len(usable), batch_size):
        chunk = usable[start : start + batch_size]
        yield (
            [item.frame for item in chunk],
            [instance_masks(item) for item in chunk],
        )


def train_from_examples(
    examples: Sequence[Example],
    *,
    epochs: int,
    checkpoints: Path,
    seed: int,
    work: Path | None = None,
) -> Path:
    """Train YOLO-seg on corpus examples and write a CLAVE checkpoint.

    Args:
        examples: Training frames with instance maps.
        epochs: Ultralytics training epochs.
        checkpoints: Directory for `{CANDIDATE}.pt` and `{CANDIDATE}.best.pt`.
        seed: Training seed.
        work: Scratch directory for the exported dataset. Defaults under
            `checkpoints`.

    Returns:
        Path to the written `{CANDIDATE}.pt` checkpoint.

    Raises:
        YoloSegError: If ultralytics is missing or export finds no masks.
    """
    from ultralytics import YOLO

    checkpoints.mkdir(parents=True, exist_ok=True)
    scratch = work or (checkpoints / f".{CANDIDATE}-export")
    data_yaml = export_dataset(examples, scratch)
    model = YOLO("yolov8n-seg.yaml")
    model.model.nc = CLASS_COUNT
    example_count = len(tuple(examples))
    model.train(
        data=str(data_yaml),
        project=str((checkpoints / f".{CANDIDATE}-runs").resolve()),
        name="train",
        **ultralytics_train_settings(
            epochs=epochs,
            example_count=example_count,
            seed=seed,
        ),
    )
    best = Path(model.trainer.best) if model.trainer is not None else None
    if best is None or not best.is_file():
        # Fall back to the last weights Ultralytics left beside the run.
        run_dir = checkpoints / f".{CANDIDATE}-runs" / "train" / "weights"
        best = run_dir / "best.pt"
        if not best.is_file():
            best = run_dir / "last.pt"
    if not best.is_file():
        raise YoloSegError("ultralytics finished without writing weights")
    return write_clave_checkpoint(best, checkpoints)


def write_clave_checkpoint(weights: Path, checkpoints: Path) -> Path:
    """Publish Ultralytics weights under the CLAVE candidate name.

    The `.pt` file stays an Ultralytics checkpoint so `YOLO(path)` loads it.
    A sibling `.meta.json` records the candidate name for fail-closed checks.

    Args:
        weights: A `.pt` file Ultralytics wrote.
        checkpoints: Destination directory.

    Returns:
        Path to `{CANDIDATE}.pt`.
    """
    import shutil

    destination = checkpoints / f"{CANDIDATE}.pt"
    shutil.copy2(weights, destination)
    shutil.copy2(weights, checkpoints / f"{CANDIDATE}.best.pt")
    meta = {
        "candidate": CANDIDATE,
        "input_side_pixels": INPUT_SIDE_PIXELS,
    }
    (checkpoints / f"{CANDIDATE}.meta.json").write_text(json.dumps(meta, indent=2))
    return destination


def load_yolo_from_checkpoint(checkpoint: Path) -> Any:
    """Load a YOLO-seg model from a published checkpoint.

    Args:
        checkpoint: `{CANDIDATE}.pt` written by `write_clave_checkpoint`.

    Returns:
        An Ultralytics YOLO model ready for `predict`.

    Raises:
        YoloSegError: If the file is missing or names another candidate.
    """
    from ultralytics import YOLO

    if not checkpoint.is_file():
        raise YoloSegError(
            f"detection checkpoint {checkpoint} is absent; "
            "train it with `clave train --config configs/training/yolo8n_seg.yml`"
        )
    meta_path = checkpoint.with_name(f"{checkpoint.stem}.meta.json")
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text())
        if meta.get("candidate") != CANDIDATE:
            raise YoloSegError(
                f"{meta_path} holds {meta.get('candidate')!r}, not {CANDIDATE!r}"
            )
    return YOLO(str(checkpoint))


def mean_mask_iou(
    predicted: Sequence[NDArray[np.bool_]],
    truth: Sequence[NDArray[np.bool_]],
) -> float:
    """Mean best mask IoU of each ground-truth instance against predictions.

    Args:
        predicted: Predicted boolean masks for one frame.
        truth: Ground-truth boolean masks for the same frame.

    Returns:
        Mean best overlap, or 0.0 when there is no ground truth.
    """
    if not truth:
        return 0.0
    scores: list[float] = []
    for gold in truth:
        if not predicted:
            scores.append(0.0)
            continue
        scores.append(max(_mask_iou(gold, other) for other in predicted))
    return float(np.mean(scores))


def score_masks(
    model: Any,
    examples: Sequence[Example],
) -> tuple[float, int]:
    """Score YOLO-seg predictions against corpus instance maps.

    Args:
        model: Ultralytics YOLO model.
        examples: Validation examples.

    Returns:
        Mean mask IoU across instances, and the number of ground-truth
        instances scored. AC-DET-14: object ids are never handed to the model.
    """
    overlaps: list[float] = []
    for example in examples:
        truth = [mask for _, mask in instance_masks(example)]
        if not truth:
            continue
        results = model.predict(example.frame, verbose=False)
        predicted: list[NDArray[np.bool_]] = []
        if results and results[0].masks is not None:
            height, width = example.frame.shape[:2]
            for row in results[0].masks.data:
                predicted.append(_as_bool_mask(row, height, width))
        overlaps.append(mean_mask_iou(predicted, truth))
    if not overlaps:
        return 0.0, 0
    return float(np.mean(overlaps)), len(overlaps)


def _clear_owned_export(root: Path) -> None:
    """Delete jpg, txt, and data.yaml files this exporter writes."""
    _unlink_matching(root / "images", "*.jpg")
    _unlink_matching(root / "labels", "*.txt")
    data_yaml = root / "data.yaml"
    if data_yaml.is_symlink() or data_yaml.is_file():
        data_yaml.unlink()


def _unlink_matching(directory: Path, pattern: str) -> None:
    """Unlink files matching `pattern` inside a real directory."""
    if not directory.exists():
        return
    if directory.is_symlink() or not directory.is_dir():
        raise YoloSegError(
            f"{directory} must be a real directory before export can clear it"
        )
    for path in directory.glob(pattern):
        if path.is_dir() and not path.is_symlink():
            raise YoloSegError(
                f"{path} is a directory, and export only clears files it writes"
            )
        path.unlink()


def _blank_row(row: Mapping[str, str | None]) -> bool:
    """Whether a CSV row has no cells."""
    return all(value is None or value.strip() == "" for value in row.values())


def _cell(
    row: Mapping[str, str | None], canonical: Mapping[str, str], column: str
) -> str:
    """Return one stripped cell, or an empty string when it is absent."""
    value = row.get(canonical[column])
    if value is None:
        return ""
    return value.strip()


def _number(text: str, path: Path, row_number: int, column: str) -> float:
    """Parse one results cell as a float."""
    if text == "":
        raise YoloSegError(
            f"Ultralytics results {path} row {row_number} column {column} is empty"
        )
    try:
        return float(text)
    except ValueError as error:
        raise YoloSegError(
            f"Ultralytics results {path} row {row_number} column {column} "
            "is not a number"
        ) from error


def _epoch_index(text: str, path: Path, row_number: int) -> int:
    """Convert a 1-based Ultralytics epoch cell to a 0-based index."""
    number = _number(text, path, row_number, _EPOCH_COLUMN)
    if not number.is_integer() or number < 1:
        raise YoloSegError(
            f"Ultralytics results {path} row {row_number} epoch is {text!r}"
        )
    return int(number) - 1


def _image_side(value: object, path: Path) -> int:
    """Read `imgsz` as one positive integer."""
    if isinstance(value, list):
        if not value:
            raise YoloSegError(f"{path} imgsz is empty")
        sides = [_image_side(item, path) for item in value]
        if any(side != sides[0] for side in sides):
            raise YoloSegError(f"{path} imgsz is {value!r}")
        return sides[0]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise YoloSegError(f"{path} imgsz is {value!r}")
    return value


def _instance_map(example: Example) -> NDArray[np.uint16] | None:
    """Prefer the first camera capture's map, else None."""
    if example.captures:
        return example.captures[0].instance_ids
    return None


def _write_image(frame: NDArray[np.uint8], path: Path) -> None:
    """Write an RGB frame as JPEG without requiring OpenCV at import time."""
    from PIL import Image

    Image.fromarray(frame).save(path, format="JPEG", quality=95)


def _write_label(masks: Sequence[tuple[int, NDArray[np.bool_]]], path: Path) -> None:
    """Write YOLO-seg polygon lines for one image."""
    lines: list[str] = []
    for class_index, mask in masks:
        polygon = _mask_to_polygon(mask)
        if polygon is None:
            continue
        coords = " ".join(f"{value:.6f}" for value in polygon)
        lines.append(f"{class_index} {coords}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""))


def _mask_to_polygon(mask: NDArray[np.bool_]) -> tuple[float, ...] | None:
    """Approximate a boolean mask as a normalized xy polygon for YOLO labels."""
    import cv2

    height, width = mask.shape
    contours, _ = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    if cv2.contourArea(contour) < 4.0:
        return None
    epsilon = 0.002 * cv2.arcLength(contour, True)
    approx = cv2.approxPolyDP(contour, epsilon, True)
    if len(approx) < 3:
        return None
    points: list[float] = []
    for point in approx.reshape(-1, 2):
        points.append(float(point[0]) / float(width))
        points.append(float(point[1]) / float(height))
    return tuple(points)


def _mask_iou(left: NDArray[np.bool_], right: NDArray[np.bool_]) -> float:
    """Intersection over union of two boolean masks."""
    intersection = np.logical_and(left, right).sum()
    union = np.logical_or(left, right).sum()
    if union == 0:
        return 0.0
    return float(intersection) / float(union)


def _as_bool_mask(mask: Any, height: int, width: int) -> NDArray[np.bool_]:
    """Resize a model mask tensor to the frame grid."""
    import torch.nn.functional as functional

    tensor = mask.detach().float().unsqueeze(0).unsqueeze(0)
    if tensor.shape[-2:] != (height, width):
        tensor = functional.interpolate(
            tensor, size=(height, width), mode="bilinear", align_corners=False
        )
    # The Ultralytics mask tensor is untyped. Force a numeric array first.
    values = np.asarray(tensor.squeeze().cpu().numpy(), dtype=np.float32)
    return values > 0.5
