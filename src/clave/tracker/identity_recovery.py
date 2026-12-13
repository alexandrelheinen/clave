"""Compare a learned associator against the ground-truth baseline.

`AC-TRACK-43` requires the comparison to be published whatever it shows.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from clave.data.examples import Example
from clave.tracker.association import Associator, Cue, SimulatorIdentity, TrackSummary
from clave.training.association_pairs import footprint_from_label


@dataclass(frozen=True)
class IdentityRecovery:
    """How often the learned rule matched the ground-truth associator.

    Attributes:
        cues: Observations scored.
        agreements: Cues where both named the same track or both opened one.
        swaps: Cues where the learned rule joined a different track.
        under_segmented: Observations that opened one track while ground
            truth would have kept two identities available (merge case).
        learned: Name of the learned associator.
        baseline: Name of the ground-truth associator.
    """

    cues: int
    agreements: int
    swaps: int
    under_segmented: int
    learned: str
    baseline: str

    @property
    def agreement_rate(self) -> float:
        """Fraction of cues where both associators agreed."""
        if self.cues == 0:
            return 0.0
        return self.agreements / self.cues

    def as_dict(self) -> dict[str, float | int | str]:
        """Plain data for a run report or measurements table."""
        payload = asdict(self)
        payload["agreement_rate"] = self.agreement_rate
        return payload


def compare_associators(
    learned: Associator,
    examples: tuple[Example, ...],
    *,
    extent: float = 0.08,
) -> IdentityRecovery:
    """Replay cues against both associators and count agreements.

    Builds open-track summaries from the previous frame's visible labels,
    the same way training pairs are built, so the comparison uses the
    physical state the model was trained on.

    Args:
        learned: The candidate under test.
        examples: Ordered frames of one rollout.
        extent: Footprint size for labels without measured extent.

    Returns:
        The comparison record.
    """
    baseline = SimulatorIdentity()
    agreements = 0
    swaps = 0
    under_segmented = 0
    cues = 0
    if len(examples) < 2:
        return IdentityRecovery(
            cues=0,
            agreements=0,
            swaps=0,
            under_segmented=0,
            learned=learned.name,
            baseline=baseline.name,
        )

    for earlier, later in zip(examples, examples[1:], strict=False):
        prior = list(earlier.visible_labels)
        tracks = tuple(
            TrackSummary(
                track_id=label.object_id,
                footprint=footprint_from_label(label, extent),
                height=None,
                digits=(),
                label=label.object_id,
                last_updated_nanos=int(earlier.simulated_time * 1_000_000_000),
            )
            for label in prior
        )
        # Crossing: more than one prior track available for the cue.
        crossing = len(tracks) >= 2
        for cue_label in later.visible_labels:
            cue = Cue(
                observed_at_nanos=int(later.simulated_time * 1_000_000_000),
                footprint=footprint_from_label(cue_label, extent),
                pick_point=cue_label.position,
                label=cue_label.object_id,
            )
            # Cue without identity fields for the learned model.
            learned_cue = Cue(
                observed_at_nanos=cue.observed_at_nanos,
                footprint=cue.footprint,
                pick_point=cue.pick_point,
            )
            truth = baseline.associate(cue, tracks)
            guess = learned.associate(learned_cue, tracks)
            cues += 1
            if guess.track_id == truth.track_id:
                agreements += 1
            elif crossing and guess.track_id is not None and truth.track_id is not None:
                swaps += 1
            # Under-segmentation: one cue while two objects share the frame
            # and the learned rule opens a brand-new track instead of joining.
            if (
                len(later.visible_labels) >= 2
                and guess.track_id is None
                and truth.track_id is not None
            ):
                under_segmented += 1

    return IdentityRecovery(
        cues=cues,
        agreements=agreements,
        swaps=swaps,
        under_segmented=under_segmented,
        learned=learned.name,
        baseline=baseline.name,
    )
