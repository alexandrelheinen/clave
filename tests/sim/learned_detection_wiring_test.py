"""Runtime wiring for learned detection (issue #117 AC-DET-03, 04, 16)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from clave.sim.debug_run import run
from clave.sim.report import DebugRunError
from clave.tracker.adapters.learned_detection import StubSegmenter

ROOT = Path(__file__).resolve().parents[2]


def test_ac_det_03_debug_config_names_detection_checkpoint() -> None:
    """AC-DET-03: debug configuration names the detection checkpoint key."""
    text = (ROOT / "configs" / "debug" / "tracker.yml").read_text()
    assert "detection:" in text
    assert "checkpoint:" in text
    assert "yolo8n-seg" in text


def test_ac_det_04_missing_checkpoint_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DET-04: absent weights fail naming the train command; no MuJoCo fallback."""
    from clave.tracker.adapters.learned_detection import load_segmenter as real_load

    monkeypatch.setattr("clave.sim.debug_run.load_segmenter", real_load)
    with pytest.raises(DebugRunError, match="yolo8n_seg"):
        run(
            root=ROOT,
            out=tmp_path,
            seconds=0.2,
            seed=0,
            window=False,
            video=False,
            frames=False,
            progress=False,
            segmenter=None,
            detection_checkpoint=tmp_path / "missing-yolo8n-seg.pt",
            perception_source="yolo-seg",
            ground_truth_tracker=False,
        )


def test_ac_det_16_debug_run_does_not_call_segment_masks() -> None:
    """AC-DET-16: detection path does not import or call MuJoCo segment_masks."""
    source = (ROOT / "src" / "clave" / "sim" / "debug_run.py").read_text()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module != "clave.tracker.adapters.render"
            if node.names:
                assert all(alias.name != "segment_masks" for alias in node.names)
                assert all(
                    alias.name != "detections_from_masks" for alias in node.names
                )
    assert "segment_masks" not in source
    assert "detections_from_masks" not in source


def test_ac_det_19_sim_tests_have_no_second_conftest() -> None:
    """AC-DET-19: mypy sees one conftest module, the suite root."""
    assert (ROOT / "tests" / "conftest.py").is_file()
    assert not (ROOT / "tests" / "sim" / "conftest.py").exists()


def test_ac_det_20_runtime_docs_name_yolo_detection() -> None:
    """AC-DET-20: camera and vision docs do not present segment_masks as detection."""
    for relative in (
        "docs/requirements/camera-video.md",
        "docs/vision/vision-pipeline.md",
    ):
        text = (ROOT / relative).read_text()
        assert "segment_masks" not in text
        assert "YOLO-seg" in text


def test_ac_gt_07_missing_checkpoint_fails_for_yolo_seg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-GT-07 / AC-DET-04: yolo-seg fails closed without weights."""
    from clave.tracker.adapters.learned_detection import load_segmenter as real_load

    monkeypatch.setattr("clave.sim.debug_run.load_segmenter", real_load)
    missing = tmp_path / "missing-yolo8n-seg.pt"
    with pytest.raises(DebugRunError, match="yolo8n_seg"):
        run(
            root=ROOT,
            out=tmp_path / "yolo-seg",
            seconds=0.2,
            seed=0,
            window=False,
            video=False,
            frames=False,
            progress=False,
            segmenter=None,
            detection_checkpoint=missing,
            perception_source="yolo-seg",
            ground_truth_tracker=False,
        )


def test_ac_gt_08_ground_truth_runs_without_yolo_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-GT-08: ground-truth mode does not load or require YOLO-seg weights."""

    def boom(path: Path) -> object:
        raise AssertionError(f"load_segmenter must not run in ground-truth: {path}")

    monkeypatch.setattr("clave.sim.debug_run.load_segmenter", boom)
    report = run(
        root=ROOT,
        out=tmp_path,
        seconds=0.6,
        seed=0,
        window=False,
        video=False,
        frames=False,
        progress=False,
        segmenter=None,
        detection_checkpoint=tmp_path / "missing-yolo8n-seg.pt",
        perception_source="ground-truth",
        ground_truth_tracker=True,
    )
    assert report.captures > 0


def test_ac_gt_07_file_disagreement_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-GT-07: a debug file that names both sources fails before a rollout."""
    from clave.world import config as world_config

    real_load = world_config.load

    def load_disagreeing(path: Path) -> dict[str, object]:
        loaded = real_load(path)
        if path.name == "tracker.yml":
            loaded = dict(loaded)
            loaded["perception_source"] = "yolo-seg"
            loaded["ground_truth_tracker"] = True
        return loaded

    monkeypatch.setattr("clave.sim.debug_run.config.load", load_disagreeing)
    with pytest.raises(DebugRunError, match="disagree"):
        run(
            root=ROOT,
            out=tmp_path,
            seconds=0.2,
            seed=0,
            window=False,
            video=False,
            frames=False,
            progress=False,
            segmenter=StubSegmenter(()),
        )


def test_ac_det_16_capture_runs_with_injected_segmenter(tmp_path: Path) -> None:
    """AC-DET-16: a capture loop observes through the injected segmenter."""
    report = run(
        root=ROOT,
        out=tmp_path,
        seconds=0.6,
        seed=0,
        window=False,
        video=False,
        frames=False,
        progress=False,
        ground_truth_tracker=True,
        segmenter=StubSegmenter(()),
    )
    assert report.captures > 0
