"""Batch iterator for the association-mlp objective."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import numpy as np

from clave.data.examples import Example, Rollout
from clave.training.association_pairs import pairs_from_rollout, pairs_from_rollouts


def association_batches(
    examples: Any,
    batch_size: int,
) -> Iterator[tuple[Any, Any]]:
    """Yield (features, targets) batches for association training.

    Args:
        examples: A sequence of `Example`, or of `Rollout`.
        batch_size: Pairs per batch.

    Yields:
        Feature tensor and target tensor for one optimizer step.
    """
    pairs = _pairs(examples)
    if not pairs:
        return
    import torch

    features = np.stack([pair.features for pair in pairs]).astype(np.float32)
    targets = np.asarray([pair.label for pair in pairs], dtype=np.float32)
    for start in range(0, len(pairs), batch_size):
        end = start + batch_size
        yield (
            torch.from_numpy(features[start:end]),
            torch.from_numpy(targets[start:end]),
        )


def _pairs(examples: Any) -> tuple[Any, ...]:
    """Accept flat examples or rollouts."""
    sequence = tuple(examples)
    if not sequence:
        return ()
    if isinstance(sequence[0], Rollout):
        rollouts = tuple(item for item in sequence if isinstance(item, Rollout))
        return pairs_from_rollouts(rollouts)
    if isinstance(sequence[0], Example):
        examples = tuple(item for item in sequence if isinstance(item, Example))
        return pairs_from_rollout(examples)
    raise TypeError(
        f"association batches expect Example or Rollout rows, got {type(sequence[0])}"
    )
