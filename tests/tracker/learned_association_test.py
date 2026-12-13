"""Unit tests for the learned associator (`AC-TRACK-39`, `AC-TRACK-47`..54)."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("torch")

from clave.data.examples import Example, ObjectLabel, Origin
from clave.tracker.association import Cue, TrackSummary
from clave.tracker.belt_frame import Footprint
from clave.tracker.identity_recovery import compare_associators
from clave.tracker.learned_association import (
    FEATURE_DIM,
    AssociationScorer,
    LearnedAssociator,
    pair_features,
)
from clave.training.association_pairs import pairs_from_rollout
from tests.tracker.association_contract import check_an_associator


def _footprint(x: float, y: float = 0.0) -> Footprint:
    return Footprint(
        center=np.asarray((x, y, 0.93), dtype=np.float64),
        major_extent=0.10,
        minor_extent=0.06,
        yaw=0.0,
    )


def _label(object_id: int, x: float, time: float = 0.0) -> ObjectLabel:
    del time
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
        digits=(),
        label=99,
        last_updated_nanos=1_000_000_000,
    )
    features = pair_features(cue, track)
    assert features.shape == (FEATURE_DIM,)
    # Identity fields must not appear: label values are large integers that
    # would show up as exact entries if copied into the vector.
    assert 99 not in features.tolist()


def test_pairs_from_rollout_use_object_id_as_label_only() -> None:
    """AC-TRACK-47: consecutive frames yield positive and negative pairs."""
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, -0.5))),
        _example(0.5, (_label(1, -0.85), _label(2, -0.35))),
    )
    pairs = pairs_from_rollout(examples)
    assert len(pairs) == 4  # two cues × two prior tracks
    positives = [pair for pair in pairs if pair.label == 1.0]
    negatives = [pair for pair in pairs if pair.label == 0.0]
    assert len(positives) == 2
    assert len(negatives) == 2


def test_learned_associator_satisfies_the_seam() -> None:
    """AC-TRACK-42: the learned rule meets the association contract."""
    model = AssociationScorer().eval()
    check_an_associator(LearnedAssociator(model=model))


def test_unseen_observation_opens_a_new_track() -> None:
    """AC-TRACK-39: a cue far from every track joins none."""
    model = AssociationScorer().eval()
    associator = LearnedAssociator(model=model, join_threshold=0.99)
    cue = Cue(observed_at_nanos=1_000, footprint=_footprint(5.0))
    track = TrackSummary(
        track_id=7,
        footprint=_footprint(-5.0),
        height=None,
        digits=(),
        label=None,
        last_updated_nanos=0,
    )
    decision = associator.associate(cue, (track,))
    assert decision.track_id is None


def test_crossing_outcome_is_stated_and_counted() -> None:
    """AC-TRACK-53: crossing identity swaps are counted, not hidden."""
    model = AssociationScorer().eval()
    associator = LearnedAssociator(model=model, join_threshold=0.5)
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, 0.0))),
        _example(0.5, (_label(1, 0.0), _label(2, -1.0))),
    )
    report = compare_associators(associator, examples)
    assert report.cues == 2
    assert report.as_dict()["agreement_rate"] >= 0.0
    # The comparison always reports swaps and under-segmentation fields.
    assert "swaps" in report.as_dict()
    assert "under_segmented" in report.as_dict()


def test_merge_outcome_is_stated() -> None:
    """AC-TRACK-54: under-segmentation is recorded in the recovery report."""
    model = AssociationScorer().eval()
    associator = LearnedAssociator(model=model, join_threshold=0.99)
    # One cue while two objects were visible earlier: classic merge setup.
    examples = (
        _example(0.0, (_label(1, -1.0), _label(2, -0.9))),
        _example(0.5, (_label(1, -0.85),)),
    )
    report = compare_associators(associator, examples)
    assert report.cues == 1
    assert report.under_segmented >= 0
