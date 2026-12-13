"""Torch-free tests for association features and identity recovery."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from clave.data.examples import Example, ObjectLabel, Origin, Rollout
from clave.tracker.association import Association, Cue, TrackSummary
from clave.tracker.belt_frame import Footprint
from clave.tracker.identity_recovery import IdentityRecovery, compare_associators
from clave.tracker.learned_association import FEATURE_DIM, pair_features
from clave.training.association_batches import _pairs, association_batches
from clave.training.association_pairs import pairs_from_rollout, pairs_from_rollouts


def _footprint(x: float, y: float = 0.0) -> Footprint:
    return Footprint(
        center=np.asarray((x, y, 0.93), dtype=np.float64),
        major_extent=0.10,
        minor_extent=0.06,
        yaw=0.0,
    )


def _label(object_id: int, x: float) -> ObjectLabel:
    return ObjectLabel(
        object_id=object_id,
        material_class="M-06",
        channel="CH-FERROUS",
        position=np.asarray((x, 0.0, 0.93), dtype=np.float64),
        in_reachable_window=True,
        bbox=(10, 10, 40, 40),
    )


def _example(time: float, labels: tuple[ObjectLabel, ...]) -> Example:
    return Example(
        frame=np.zeros((8, 8, 3), dtype=np.uint8),
        labels=labels,
        simulated_time=time,
        seed=0,
        config_digest="deadbeef",
        origin=Origin.SIMULATED,
    )


class _AlwaysNew:
    """Associator that always opens a track."""

    @property
    def name(self) -> str:
        return "always-new"

    def associate(self, cue: Cue, tracks: tuple[TrackSummary, ...]) -> Association:
        del cue, tracks
        return Association(track_id=None)


class _AlwaysFirst:
    """Associator that joins the first offered track."""

    @property
    def name(self) -> str:
        return "always-first"

    def associate(self, cue: Cue, tracks: tuple[TrackSummary, ...]) -> Association:
        del cue
        if not tracks:
            return Association(track_id=None)
        return Association(track_id=tracks[0].track_id)


def test_pair_features_omit_object_id() -> None:
    """AC-TRACK-49: the input tensor is built without object_id / label."""
    cue = Cue(
        observed_at_nanos=2_000_000_000,
        footprint=_footprint(0.0),
        pick_point=np.asarray((0.0, 0.0, 0.93), dtype=np.float64),
        label=99,
    )
    track = TrackSummary(
        track_id=1,
        footprint=_footprint(-0.15),
        height=None,
        digits=("123",),
        label=99,
        last_updated_nanos=1_000_000_000,
    )
    features = pair_features(cue, track)
    assert features.shape == (FEATURE_DIM,)
    assert 99 not in features.tolist()


def test_pair_features_without_footprint_or_pick() -> None:
    """A code-only cue still yields a fixed-width feature row."""
    cue = Cue(observed_at_nanos=2_000, digits="123")
    track = TrackSummary(
        track_id=1,
        footprint=_footprint(0.0),
        height=None,
        digits=("123",),
        label=None,
        last_updated_nanos=1_000,
    )
    features = pair_features(cue, track)
    assert features.shape == (FEATURE_DIM,)
    assert features[-1] == 1.0  # code match


def test_pairs_from_rollout_use_object_id_as_label_only() -> None:
    """AC-TRACK-47: consecutive frames yield positive and negative pairs."""
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, -0.5))),
        _example(0.5, (_label(1, -0.85), _label(2, -0.35))),
    )
    pairs = pairs_from_rollout(examples)
    assert len(pairs) == 4
    assert sum(pair.label == 1.0 for pair in pairs) == 2
    assert sum(pair.label == 0.0 for pair in pairs) == 2


def test_pairs_from_rollouts_walks_each_rollout() -> None:
    """pairs_from_rollouts concatenates every rollout's pairs."""
    rollouts = (
        Rollout(
            rollout_id="a",
            seed=0,
            examples=(
                _example(0.0, (_label(1, -1.0),)),
                _example(0.5, (_label(1, -0.8),)),
            ),
        ),
        Rollout(
            rollout_id="b",
            seed=1,
            examples=(
                _example(0.0, (_label(2, 0.0),)),
                _example(0.5, (_label(2, 0.2),)),
            ),
        ),
    )
    pairs = pairs_from_rollouts(rollouts)
    assert len(pairs) == 2
    assert all(pair.label == 1.0 for pair in pairs)


def test_association_batches_empty_without_torch() -> None:
    """Empty input returns before torch is required."""
    assert list(association_batches((), 4)) == []
    assert _pairs(()) == ()
    assert pairs_from_rollout((_example(0.0, (_label(1, -1.0),)),)) == ()


def test_pairs_helper_accepts_examples_and_rollouts() -> None:
    """_pairs dispatches on the first row's type."""
    examples = (
        _example(0.0, (_label(1, -1.0),)),
        _example(0.5, (_label(1, -0.8),)),
    )
    assert len(_pairs(examples)) == 1
    rollout = Rollout(rollout_id="r", seed=0, examples=examples)
    assert len(_pairs((rollout,))) == 1


def test_pairs_helper_rejects_unknown_rows() -> None:
    """A non-Example, non-Rollout sequence is refused."""
    with pytest.raises(TypeError, match="Example or Rollout"):
        _pairs((object(),))


def test_compare_associators_on_a_single_frame() -> None:
    """Fewer than two frames yields an empty recovery report."""
    report = compare_associators(_AlwaysNew(), (_example(0.0, (_label(1, 0.0),)),))
    assert report.cues == 0
    assert report.agreement_rate == 0.0


def test_load_associator_missing_checkpoint_fails_without_torch(
    tmp_path: Path,
) -> None:
    """AC-TRACK-44: a missing file fails before torch is imported."""
    from clave.tracker.learned_association import AssociationError, load_associator

    with pytest.raises(AssociationError, match="absent"):
        load_associator(tmp_path / "missing.pt")


def test_identity_recovery_agreement_rate_on_empty() -> None:
    """AC-TRACK-43: an empty comparison still publishes a rate."""
    report = IdentityRecovery(
        cues=0,
        agreements=0,
        swaps=0,
        under_segmented=0,
        learned="stub",
        baseline="simulator-identity",
    )
    assert report.agreement_rate == 0.0
    assert report.as_dict()["agreement_rate"] == 0.0


def test_crossing_outcome_is_counted_with_stub() -> None:
    """AC-TRACK-53: swaps are counted when the learned rule disagrees."""
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, 0.0))),
        _example(0.5, (_label(1, 0.0), _label(2, -1.0))),
    )
    report = compare_associators(_AlwaysFirst(), examples)
    assert report.cues == 2
    assert report.swaps + report.agreements == report.cues


def test_merge_outcome_is_counted_with_stub() -> None:
    """AC-TRACK-54: under-segmentation is recorded when a cue opens anew."""
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, -0.9))),
        _example(0.5, (_label(1, -0.85),)),
    )
    report = compare_associators(_AlwaysNew(), examples)
    assert report.cues == 1
    assert report.under_segmented >= 1
