"""Learned association: physical-state scoring without simulator identity.

The model sees the cue footprint, an optional pick point, an optional
decoded code, and each open track's propagated state. `object_id` and
`Cue.label` / `TrackSummary.label` never enter the feature vector
(`AC-TRACK-48`, `AC-TRACK-49`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from clave.errors import ClaveError
from clave.tracker.association import Association, Cue, TrackSummary
from clave.tracker.belt_frame import Footprint

FEATURE_DIM = 17
"""Cue geometry (5) + track geometry (5) + deltas (3) + pick (3) + code (1)."""

DEFAULT_JOIN_THRESHOLD = 0.5
"""Minimum sigmoid score to join an existing track rather than open one."""

HIDDEN_WIDTH = 64
"""Width of the two hidden layers in the association MLP."""


class AssociationError(ClaveError):
    """A tracking checkpoint is missing or names the wrong candidate."""


def pair_features(
    cue: Cue,
    track: TrackSummary,
    *,
    observed_at_nanos: int | None = None,
) -> NDArray[np.float64]:
    """Encode one (cue, track) pair without identity fields.

    Args:
        cue: The observation.
        track: One open track, already propagated to the cue's instant.
        observed_at_nanos: Instant used for the time delta. Defaults to the
            cue's observation time.

    Returns:
        A length-`FEATURE_DIM` vector. `cue.label` and `track.label` are
        never read.
    """
    at = cue.observed_at_nanos if observed_at_nanos is None else observed_at_nanos
    cue_foot = cue.footprint
    if cue_foot is None:
        cue_geom = np.zeros(5, dtype=np.float64)
    else:
        cue_geom = _geometry(cue_foot)
    track_geom = _geometry(track.footprint)
    if cue_foot is None:
        delta = np.zeros(3, dtype=np.float64)
    else:
        offset = cue_foot.center[:2] - track.footprint.center[:2]
        delta = np.asarray(
            (float(offset[0]), float(offset[1]), float(np.linalg.norm(offset))),
            dtype=np.float64,
        )
    if cue.pick_point is None:
        pick = np.zeros(3, dtype=np.float64)
    else:
        relative = cue.pick_point[:2] - track.footprint.center[:2]
        pick = np.asarray(
            (1.0, float(relative[0]), float(relative[1])), dtype=np.float64
        )
    code_match = 0.0
    if cue.digits is not None and cue.digits in track.digits:
        code_match = 1.0
    dt = max(0.0, (at - track.last_updated_nanos) / 1_000_000_000.0)
    # dt replaces the last pick relative slot when no pick is set? No: keep
    # pick as three slots and fold dt into the code channel's neighbor by
    # appending after code. FEATURE_DIM is 17 = 5+5+3+3+1; fold dt into
    # delta by extending? Current budget is full. Replace unused pick
    # relative with dt when has_pick is zero so latency still informs the
    # score without growing the vector.
    if cue.pick_point is None:
        pick = np.asarray((0.0, dt, 0.0), dtype=np.float64)
    return np.concatenate(
        (cue_geom, track_geom, delta, pick, np.asarray((code_match,), dtype=np.float64))
    )


def _geometry(footprint: Footprint) -> NDArray[np.float64]:
    """Five scalars describing one footprint."""
    center = footprint.center
    return np.asarray(
        (
            float(center[0]),
            float(center[1]),
            float(footprint.major_extent),
            float(footprint.minor_extent),
            float(footprint.yaw),
        ),
        dtype=np.float64,
    )


class AssociationScorer:
    """Small MLP that scores whether a cue belongs to a track.

    Built without importing torch at module import time: the constructor
    pulls torch only when an instance is created.
    """

    def __init__(self) -> None:
        import torch
        from torch import nn

        self._torch = torch
        self.net = nn.Sequential(
            nn.Linear(FEATURE_DIM, HIDDEN_WIDTH),
            nn.ReLU(),
            nn.Linear(HIDDEN_WIDTH, HIDDEN_WIDTH),
            nn.ReLU(),
            nn.Linear(HIDDEN_WIDTH, 1),
        )

    def parameters(self) -> Any:
        """Expose parameters for an optimizer."""
        return self.net.parameters()

    def train(self, mode: bool = True) -> AssociationScorer:
        """Switch training mode."""
        self.net.train(mode)
        return self

    def eval(self) -> AssociationScorer:
        """Switch evaluation mode."""
        self.net.eval()
        return self

    def state_dict(self) -> dict[str, Any]:
        """Weights for checkpointing."""
        return self.net.state_dict()

    def load_state_dict(self, state: dict[str, Any]) -> None:
        """Restore weights from a checkpoint."""
        self.net.load_state_dict(state)

    def __call__(self, features: Any) -> Any:
        """Score a batch of feature rows. Returns logits shaped (N, 1)."""
        return self.net(features)

    def score_pair(self, cue: Cue, track: TrackSummary) -> float:
        """Return the join probability for one pair."""
        torch = self._torch
        row = pair_features(cue, track)
        tensor = torch.from_numpy(row.astype(np.float32)).unsqueeze(0)
        with torch.no_grad():
            logit = self.net(tensor)[0, 0]
            return float(torch.sigmoid(logit).item())


@dataclass
class LearnedAssociator:
    """Associator backed by a trained association scorer.

    Attributes:
        model: The scorer.
        join_threshold: Minimum probability to join rather than open a track.
    """

    model: AssociationScorer
    join_threshold: float = DEFAULT_JOIN_THRESHOLD

    @property
    def name(self) -> str:
        """What decided the association."""
        return "association-mlp"

    def associate(self, cue: Cue, tracks: tuple[TrackSummary, ...]) -> Association:
        """Place one observation by scoring every open track.

        Args:
            cue: Everything the implementation may look at.
            tracks: Every open track, already propagated to the cue's instant.

        Returns:
            The highest-scoring track above the join threshold, or none.
        """
        if not tracks or cue.footprint is None:
            return Association(track_id=None)
        best_id: int | None = None
        best_score = self.join_threshold
        for track in tracks:
            score = self.model.score_pair(cue, track)
            if score > best_score:
                best_score = score
                best_id = track.track_id
        return Association(track_id=best_id)


def load_associator(checkpoint: Path) -> LearnedAssociator:
    """Load a tracking checkpoint and return a ready associator.

    Args:
        checkpoint: Path to `{candidate}.best.pt` or `{candidate}.pt`.

    Returns:
        The associator.

    Raises:
        AssociationError: If the file is missing or names another candidate.
    """
    if not checkpoint.is_file():
        raise AssociationError(f"tracking checkpoint {checkpoint} is absent")
    import torch

    payload = torch.load(checkpoint, map_location="cpu", weights_only=False)
    candidate = payload.get("candidate")
    if candidate != "association-mlp":
        raise AssociationError(
            f"tracking checkpoint {checkpoint} names {candidate!r}, "
            "expected 'association-mlp'"
        )
    model = AssociationScorer()
    model.load_state_dict(payload["model"])
    model.eval()
    threshold = float(payload.get("join_threshold", DEFAULT_JOIN_THRESHOLD))
    return LearnedAssociator(model=model, join_threshold=threshold)


def save_associator(
    model: AssociationScorer,
    path: Path,
    *,
    join_threshold: float = DEFAULT_JOIN_THRESHOLD,
    meta: dict[str, Any] | None = None,
) -> None:
    """Write a tracking checkpoint the runtime can load.

    Args:
        model: Trained scorer.
        path: Destination file.
        join_threshold: Threshold stored beside the weights.
        meta: Extra fields recorded in the payload (digests, seed).
    """
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "candidate": "association-mlp",
        "model": model.state_dict(),
        "join_threshold": join_threshold,
        "feature_dim": FEATURE_DIM,
    }
    if meta:
        payload.update(meta)
    torch.save(payload, path)
