"""Detection pin resolve-or-fetch (`AC-DATA-15`)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from clave.sim.debug_run import _resolve_detection_weights
from clave.storage.checkpoint import CheckpointError


def test_ac_data_15_direct_override_stays_local(tmp_path: Path) -> None:
    """AC-DATA-15: a caller path override is not fetched."""
    weights = tmp_path / "override.pt"
    weights.write_bytes(b"weights")
    found = _resolve_detection_weights(
        tmp_path,
        {"checkpoint": "configs/checkpoints/yolo8n-seg.yml"},
        weights,
    )
    assert found == weights


def test_ac_data_15_pin_uses_verified_local_file(tmp_path: Path) -> None:
    """AC-DATA-15 / AC-DATA-11: a matching local pin cache is used as-is."""
    payload = b"yolo-weights"
    digest = hashlib.sha256(payload).hexdigest()
    local = tmp_path / "runs" / "yolo8n-seg.pt"
    local.parent.mkdir()
    local.write_bytes(payload)
    pin = tmp_path / "pin.yml"
    pin.write_text(
        "checkpoint:\n"
        "  candidate: yolo8n-seg\n"
        "  key: checkpoints/yolo8n-seg/x/yolo8n-seg.pt\n"
        f"  sha256: {digest}\n"
        "  path: runs/yolo8n-seg.pt\n"
    )
    found = _resolve_detection_weights(
        tmp_path,
        {"checkpoint": "pin.yml"},
        None,
    )
    assert found == local


def test_ac_data_15_plain_path_stays_a_local_file(tmp_path: Path) -> None:
    """A non-YAML checkpoint entry remains a local weights path."""
    found = _resolve_detection_weights(
        tmp_path,
        {"checkpoint": "runs/yolo8n-seg.pt"},
        None,
    )
    assert found == tmp_path / "runs" / "yolo8n-seg.pt"


def test_ac_data_15_missing_pin_credentials_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DATA-15 / AC-DATA-13: absent pin cache names the missing R2 keys."""
    pin = tmp_path / "pin.yml"
    pin.write_text(
        "checkpoint:\n"
        "  candidate: yolo8n-seg\n"
        "  key: checkpoints/yolo8n-seg/x/yolo8n-seg.pt\n"
        "  sha256: " + ("ab" * 32) + "\n"
        "  path: runs/yolo8n-seg.pt\n"
    )

    def boom() -> None:
        from clave.storage.config import StorageConfigError

        raise StorageConfigError(
            "missing required Cloudflare R2 configuration: R2_BUCKET_NAME, "
            "R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_ENDPOINT_URL"
        )

    monkeypatch.setattr("clave.storage.checkpoint._load_r2", boom)
    with pytest.raises(CheckpointError, match="R2_BUCKET_NAME"):
        _resolve_detection_weights(tmp_path, {"checkpoint": "pin.yml"}, None)
