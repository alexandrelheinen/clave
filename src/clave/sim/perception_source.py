"""Downstream pose source: YOLO-seg beliefs or ground-truth markers.

`perception_source` and `ground_truth_tracker` are one choice. `yolo-seg`
matches the boolean false. `ground-truth` matches the boolean true and the
`--gt` flag. A command-line choice overrides the file. Two answers in the
same layer that disagree fail the run. An empty configuration defaults to
`ground-truth` so a checkout without YOLO weights still simulates
(`AC-GT-07`, `AC-GT-08`). YOLO-seg still fails closed when selected and the
checkpoint is missing (`AC-DET-04`).
"""

from __future__ import annotations

from typing import Any

from clave.errors import ClaveError

YOLO_SEG = "yolo-seg"
GROUND_TRUTH = "ground-truth"
_ALLOWED = frozenset({YOLO_SEG, GROUND_TRUTH})


class PerceptionSourceError(ClaveError):
    """The downstream pose source is unknown or contradicts itself."""


def configured(mapping: dict[str, Any], key: str) -> object:
    """Return one debug-file value, or None when the key is absent.

    Args:
        mapping: The debug configuration.
        key: `perception_source` or `ground_truth_tracker`.

    Returns:
        The stored value, or None when `key` is not in `mapping`.

    Raises:
        PerceptionSourceError: If the key is present and null. Null is not
            an absent key, and it is not a source.
    """
    if key not in mapping:
        return None
    value = mapping[key]
    if value is None:
        raise PerceptionSourceError(f"debug configuration {key} is null")
    return value


def resolve_perception_source(
    configured_source: object,
    configured_ground_truth: object,
    *,
    cli_source: object = None,
    cli_ground_truth: object = None,
) -> str:
    """Resolve which poses reach selection and planning.

    Pass None for a key the file or the command line did not set. A set
    command-line value overrides the file. Within one layer the name and
    the boolean are the same choice, and a disagreement fails.

    Args:
        configured_source: `perception_source` from the debug file.
        configured_ground_truth: `ground_truth_tracker` from the debug file.
        cli_source: `--perception-source`, or None when the flag is absent.
        cli_ground_truth: `--gt`. True or False when the caller set it,
            None when the flag is absent.

    Returns:
        `yolo-seg` or `ground-truth`.

    Raises:
        PerceptionSourceError: The name is unknown, a boolean is not a
            boolean, or the name and the boolean disagree.
    """
    chosen = _layer(cli_source, cli_ground_truth, where="command line")
    if chosen is not None:
        return chosen
    chosen = _layer(
        configured_source,
        configured_ground_truth,
        where="debug configuration",
    )
    if chosen is not None:
        return chosen
    return GROUND_TRUTH


def _layer(named: object, ground_truth: object, *, where: str) -> str | None:
    """Resolve one layer, or None when that layer sets neither value."""
    from_name = _named(named, where=where)
    from_flag = _flag(ground_truth, where=where)
    if from_name is not None and from_flag is not None and from_name != from_flag:
        raise PerceptionSourceError(
            f"{where} sets perception_source to {from_name!r} and "
            f"ground_truth_tracker to {ground_truth!r}; the two are one "
            "choice and they disagree"
        )
    if from_name is not None:
        return from_name
    return from_flag


def _named(value: object, *, where: str) -> str | None:
    """Accept `yolo-seg` or `ground-truth`, and reject every other name."""
    if value is None:
        return None
    if not isinstance(value, str) or value not in _ALLOWED:
        raise PerceptionSourceError(
            f"{where} perception_source {value!r} is not one of "
            f"{YOLO_SEG!r} or {GROUND_TRUTH!r}"
        )
    return value


def _flag(value: object, *, where: str) -> str | None:
    """Map the boolean form of the choice, rejecting other types."""
    if value is None:
        return None
    if isinstance(value, bool):
        return GROUND_TRUTH if value else YOLO_SEG
    raise PerceptionSourceError(
        f"{where} ground_truth_tracker must be a boolean, got {value!r}"
    )
