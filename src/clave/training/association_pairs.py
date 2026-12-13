"""Build association training pairs from consecutive rollout frames.

`object_id` is the correspondence label only (`AC-TRACK-47`). Feature
rows are built without it (`AC-TRACK-49`).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from clave.data.examples import Example, ObjectLabel, Rollout
from clave.tracker.association import Cue, TrackSummary
from clave.tracker.belt_frame import Footprint
from clave.tracker.learned_association import pair_features

DEFAULT_EXTENT = 0.08
"""Footprint half-width used when a label carries position but no extent."""

NANOS_PER_SECOND = 1_000_000_000
"""Nanoseconds in one second of simulated time."""


@dataclass(frozen=True)
class AssociationPair:
    """One supervised association example.

    Attributes:
        features: Physical-state vector for the (cue, track) pair.
        label: 1.0 when the cue and track share an `object_id`, else 0.0.
    """

    features: NDArray[np.float64]
    label: float


def footprint_from_label(
    label: ObjectLabel, extent: float = DEFAULT_EXTENT
) -> Footprint:
    """Build a footprint from a simulator label's position.

    Args:
        label: Object as the world knew it at capture time.
        extent: Major and minor extent when the label carries no size.

    Returns:
        A square footprint centered on the label position.
    """
    return Footprint(
        center=np.asarray(label.position, dtype=np.float64),
        major_extent=extent,
        minor_extent=extent,
        yaw=0.0,
    )


def _nanos(example: Example) -> int:
    """Capture time as an integer nanosecond clock."""
    return int(example.simulated_time * NANOS_PER_SECOND)


def pairs_from_rollout(
    examples: tuple[Example, ...],
    *,
    extent: float = DEFAULT_EXTENT,
) -> tuple[AssociationPair, ...]:
    """Build positive and negative pairs from consecutive frames.

    For each object visible in both frame t and t+1, one positive pair
    pairs the cue at t+1 with a track summary built from the same
    `object_id` at t. Every other visible object at t becomes a negative.

    Args:
        examples: Ordered frames of one rollout.
        extent: Footprint size for labels without measured extent.

    Returns:
        The pairs. Empty when the rollout has fewer than two frames.
    """
    if len(examples) < 2:
        return ()
    pairs: list[AssociationPair] = []
    for earlier, later in zip(examples, examples[1:], strict=False):
        prior = {label.object_id: label for label in earlier.visible_labels}
        if not prior:
            continue
        for cue_label in later.visible_labels:
            cue = Cue(
                observed_at_nanos=_nanos(later),
                footprint=footprint_from_label(cue_label, extent),
                pick_point=np.asarray(cue_label.position, dtype=np.float64),
            )
            for object_id, track_label in prior.items():
                track = TrackSummary(
                    track_id=object_id,
                    footprint=footprint_from_label(track_label, extent),
                    height=None,
                    digits=(),
                    label=None,
                    last_updated_nanos=_nanos(earlier),
                )
                features = pair_features(cue, track)
                match = 1.0 if object_id == cue_label.object_id else 0.0
                pairs.append(AssociationPair(features=features, label=match))
    return tuple(pairs)


def pairs_from_rollouts(
    rollouts: tuple[Rollout, ...],
    *,
    extent: float = DEFAULT_EXTENT,
) -> tuple[AssociationPair, ...]:
    """Build pairs across every rollout in a dataset split."""
    collected: list[AssociationPair] = []
    for rollout in rollouts:
        collected.extend(pairs_from_rollout(rollout.examples, extent=extent))
    return tuple(collected)
