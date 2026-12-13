"""Training-pair and digest-gate tests for association-mlp."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from clave.data.examples import Example, ObjectLabel, Origin
from clave.tracker.learned_association import FEATURE_DIM
from clave.training.association_pairs import pairs_from_rollout


def _label(object_id: int, x: float) -> ObjectLabel:
    return ObjectLabel(
        object_id=object_id,
        material_class="M-06",
        channel="CH-FERROUS",
        position=np.asarray((x, 0.0, 0.93), dtype=np.float64),
        in_reachable_window=True,
        bbox=(1, 1, 8, 8),
    )


def test_feature_rows_never_contain_object_id() -> None:
    """AC-TRACK-49: pair features are physical state only."""
    examples = (
        Example(
            frame=np.zeros((4, 4, 3), dtype=np.uint8),
            labels=(_label(42, -1.0),),
            simulated_time=0.0,
            seed=0,
            config_digest="abc",
            origin=Origin.SIMULATED,
        ),
        Example(
            frame=np.zeros((4, 4, 3), dtype=np.uint8),
            labels=(_label(42, -0.8),),
            simulated_time=0.5,
            seed=0,
            config_digest="abc",
            origin=Origin.SIMULATED,
        ),
    )
    pairs = pairs_from_rollout(examples)
    assert len(pairs) == 1
    assert pairs[0].features.shape == (FEATURE_DIM,)
    assert 42 not in pairs[0].features.tolist()
    assert pairs[0].label == 1.0


def test_train_association_refuses_world_digest_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-TRACK-46: training refuses a dataset recorded against another world."""
    from clave.data.dataset import DatasetDescription, DatasetError
    from clave.training.config import TrainingConfig
    from clave.training.runner import TrainingRun, _train_association

    description = DatasetDescription(
        format_version=1,
        seed=0,
        config_digest="0" * 64,
        digest="1" * 64,
        example_count=0,
        parts={"train": []},
        composition={},
        files=(),
        role=None,
    )
    run = TrainingRun(
        candidate="association-mlp",
        seed=0,
        config_digest="cfg",
        dataset_digest=description.digest,
        machine="test",
        threads=1,
        environment={},
        input_side_pixels=64,
        resident_limit_bytes=1,
    )
    config = TrainingConfig(
        candidate="association-mlp",
        dataset=tmp_path,
        checkpoints=tmp_path,
        epochs=1,
        batch_size=4,
        learning_rate=0.001,
        seed=0,
        samples_per_crossing=1,
        accumulation_steps=1,
        class_balance="none",
        validation_dataset=None,
        patience=None,
        window_exit=1.0,
        act_chunk_size=10,
    )
    monkeypatch.setattr(
        "clave.corpus.artifacts.digest_of", lambda path: "f" * 64
    )
    with pytest.raises(DatasetError, match="recorded against world"):
        _train_association(
            config,
            description,
            run,
            tmp_path / "world.yml",
        )
