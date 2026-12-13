"""Torch-backed tests for AssociationScorer and LearnedAssociator."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("torch")

from clave.tracker.association import Cue, TrackSummary
from clave.tracker.belt_frame import Footprint
from clave.tracker.learned_association import AssociationScorer, LearnedAssociator

from .association_contract import check_an_associator


def _footprint(x: float, y: float = 0.0) -> Footprint:
    return Footprint(
        center=np.asarray((x, y, 0.93), dtype=np.float64),
        major_extent=0.10,
        minor_extent=0.06,
        yaw=0.0,
    )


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
