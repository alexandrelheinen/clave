"""Downstream pose source (AC-GT-07, AC-GT-08).

`yolo-seg` and `ground-truth` are one choice, named beside the
`ground_truth_tracker` boolean. A disagreement fails. An unknown name fails.
Neither path substitutes MuJoCo masks for a detector. An empty configuration
defaults to ground-truth.
"""

from __future__ import annotations

import pytest

from clave.sim.perception_source import (
    GROUND_TRUTH,
    YOLO_SEG,
    PerceptionSourceError,
    configured,
    resolve_perception_source,
)


def test_ac_gt_07_ground_truth_is_the_default() -> None:
    """AC-GT-07: an empty configuration selects ground-truth."""
    assert resolve_perception_source(None, None) == GROUND_TRUTH
    assert resolve_perception_source(GROUND_TRUTH, None) == GROUND_TRUTH


def test_ac_gt_07_boolean_false_is_yolo_seg() -> None:
    """AC-GT-07: ground_truth_tracker false is the same choice as yolo-seg."""
    assert resolve_perception_source(None, False) == YOLO_SEG
    assert resolve_perception_source(YOLO_SEG, False) == YOLO_SEG


def test_ac_gt_07_boolean_true_is_ground_truth() -> None:
    """AC-GT-07: ground_truth_tracker true is the same choice as ground-truth."""
    assert resolve_perception_source(None, True) == GROUND_TRUTH
    assert resolve_perception_source(GROUND_TRUTH, True) == GROUND_TRUTH


def test_ac_gt_07_file_disagreement_fails() -> None:
    """AC-GT-07: the file may not name both sources at once."""
    with pytest.raises(PerceptionSourceError, match="disagree"):
        resolve_perception_source(YOLO_SEG, True)
    with pytest.raises(PerceptionSourceError, match="disagree"):
        resolve_perception_source(GROUND_TRUTH, False)


def test_ac_gt_07_command_line_disagreement_fails() -> None:
    """AC-GT-07: --perception-source and --gt may not contradict."""
    with pytest.raises(PerceptionSourceError, match="disagree"):
        resolve_perception_source(
            YOLO_SEG,
            False,
            cli_source=YOLO_SEG,
            cli_ground_truth=True,
        )
    with pytest.raises(PerceptionSourceError, match="disagree"):
        resolve_perception_source(
            GROUND_TRUTH,
            True,
            cli_source=GROUND_TRUTH,
            cli_ground_truth=False,
        )


def test_ac_gt_07_command_line_overrides_the_file() -> None:
    """AC-GT-07: an explicit command-line source wins over the file."""
    assert (
        resolve_perception_source(
            GROUND_TRUTH,
            True,
            cli_source=YOLO_SEG,
        )
        == YOLO_SEG
    )
    assert (
        resolve_perception_source(
            YOLO_SEG,
            False,
            cli_ground_truth=True,
        )
        == GROUND_TRUTH
    )
    assert (
        resolve_perception_source(
            GROUND_TRUTH,
            True,
            cli_ground_truth=False,
        )
        == YOLO_SEG
    )


def test_ac_gt_07_unknown_source_fails_closed() -> None:
    """AC-GT-07: mujoco and other names are not a detection fallback."""
    with pytest.raises(PerceptionSourceError, match="yolo-seg"):
        resolve_perception_source("mujoco", None)
    with pytest.raises(PerceptionSourceError, match="yolo-seg"):
        resolve_perception_source("segment_masks", False)
    with pytest.raises(PerceptionSourceError, match="yolo-seg"):
        resolve_perception_source(1, None)


def test_ac_gt_07_non_boolean_flag_fails() -> None:
    """AC-GT-07: a stringly boolean is not silently coerced."""
    with pytest.raises(PerceptionSourceError, match="boolean"):
        resolve_perception_source(YOLO_SEG, "false")


def test_ac_gt_07_null_config_value_fails() -> None:
    """AC-GT-07: a present null is not an absent key and not a source."""
    assert configured({}, "perception_source") is None
    with pytest.raises(PerceptionSourceError, match="null"):
        configured({"perception_source": None}, "perception_source")
