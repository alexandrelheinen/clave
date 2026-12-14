"""Pinned checkpoint fetch (`AC-DATA-11` through `AC-DATA-14`)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from clave.storage.checkpoint import (
    CheckpointError,
    PinnedCheckpoint,
    ensure_checkpoint,
)
from clave.storage.config import R2Config, StorageConfigError

ROOT = Path(__file__).resolve().parents[2]
PIN = ROOT / "configs" / "checkpoints" / "association-mlp.yml"
PUBLISHED_SHA = "3bd751ce5b60fc2155077521a0e08e7a122de48ad3ddc35e0dbadfbbb9b9527b"
PUBLISHED_KEY = (
    "checkpoints/association-mlp/"
    "a1f804d0eb991a10c0f7c12fae00c582d8d6dbdd6053f53c84fd9116017d67a6_"
    "3f1cfa270cdebf264e14ad15e2adf76cd99262288361a872e702e1ab7e1a3458/"
    "association-mlp.pt"
)


def _pin(
    tmp_path: Path,
    *,
    sha256: str,
    key: str = "checkpoints/association-mlp/x/association-mlp.pt",
) -> PinnedCheckpoint:
    path = tmp_path / "pin.yml"
    path.write_text(
        "checkpoint:\n"
        "  candidate: association-mlp\n"
        f"  key: {key}\n"
        f"  sha256: {sha256}\n"
        "  path: runs/association-mlp.pt\n"
    )
    return PinnedCheckpoint.load(path)


def test_the_shipped_pin_names_the_published_object() -> None:
    """The launch pin is the R2 key and the SHA-256 of the trained `.pt`."""
    pin = PinnedCheckpoint.load(PIN)
    assert pin.candidate == "association-mlp"
    assert pin.key == PUBLISHED_KEY
    assert pin.sha256 == PUBLISHED_SHA
    assert pin.path == Path("runs/association-mlp.pt")


def test_a_matching_local_file_does_not_fetch(tmp_path: Path) -> None:
    """AC-DATA-11: a verified local file is used and remote storage is not called."""
    payload = b"weights"
    digest = hashlib.sha256(payload).hexdigest()
    pin = _pin(tmp_path, sha256=digest)
    local = tmp_path / pin.path
    local.parent.mkdir()
    local.write_bytes(payload)

    def fetch(key: str) -> bytes:
        raise AssertionError(f"fetched {key}")

    found = ensure_checkpoint(tmp_path, pin, fetch=fetch)
    assert found == local
    assert found.read_bytes() == payload


def test_an_absent_file_is_downloaded_and_verified_before_it_is_written(
    tmp_path: Path,
) -> None:
    """AC-DATA-12: bytes are hashed before they land in the cache."""
    payload = b"from-r2"
    digest = hashlib.sha256(payload).hexdigest()
    pin = _pin(tmp_path, sha256=digest)
    calls: list[str] = []

    def fetch(key: str) -> bytes:
        calls.append(key)
        return payload

    found = ensure_checkpoint(tmp_path, pin, fetch=fetch)
    assert calls == [pin.key]
    assert found.read_bytes() == payload


def test_a_bad_download_is_not_cached(tmp_path: Path) -> None:
    """AC-DATA-13: a digest mismatch names the key and writes nothing."""
    pin = _pin(tmp_path, sha256="ab" * 32)

    def fetch(key: str) -> bytes:
        del key
        return b"not-the-object"

    with pytest.raises(CheckpointError, match="checkpoints/association-mlp"):
        ensure_checkpoint(tmp_path, pin, fetch=fetch)
    assert not (tmp_path / pin.path).exists()


def test_missing_credentials_name_the_keys(tmp_path: Path) -> None:
    """AC-DATA-13: no local file and no credentials names every missing key."""
    pin = _pin(tmp_path, sha256="cd" * 32)

    def load_credentials() -> R2Config:
        raise StorageConfigError(
            "missing required Cloudflare R2 configuration: "
            "R2_BUCKET_NAME, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, "
            "R2_ENDPOINT_URL"
        )

    with pytest.raises(CheckpointError, match="R2_BUCKET_NAME") as caught:
        ensure_checkpoint(tmp_path, pin, load_credentials=load_credentials)
    message = str(caught.value)
    assert "R2_ACCESS_KEY_ID" in message
    assert "R2_SECRET_ACCESS_KEY" in message
    assert "R2_ENDPOINT_URL" in message
    assert not (tmp_path / pin.path).exists()


def test_a_local_mismatch_is_left_in_place(tmp_path: Path) -> None:
    """AC-DATA-14: a present file with the wrong digest is not replaced."""
    pin = _pin(tmp_path, sha256="ef" * 32)
    local = tmp_path / pin.path
    local.parent.mkdir()
    local.write_bytes(b"other")

    def fetch(key: str) -> bytes:
        raise AssertionError(f"fetched {key}")

    with pytest.raises(CheckpointError, match="association-mlp.pt"):
        ensure_checkpoint(tmp_path, pin, fetch=fetch)
    assert local.read_bytes() == b"other"


def test_credentials_download_through_the_r2_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DATA-12: a configured client is what fetches the object."""
    payload = b"from-the-client"
    digest = hashlib.sha256(payload).hexdigest()
    pin = _pin(tmp_path, sha256=digest)

    class _Client:
        def __init__(self, config: R2Config) -> None:
            assert config.bucket == "clave-data"

        def get_object(self, key: str) -> bytes:
            assert key == pin.key
            return payload

    monkeypatch.setattr("clave.storage.r2.R2Client", _Client)

    def load_credentials() -> R2Config:
        return R2Config(
            bucket="clave-data",
            access_key_id="key",
            secret_access_key="secret",
            endpoint_url="https://example.invalid",
        )

    found = ensure_checkpoint(tmp_path, pin, load_credentials=load_credentials)
    assert found.read_bytes() == payload


def test_an_r2_error_names_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DATA-13: an R2 error is reported with the object key."""
    from clave.storage.r2 import R2Error

    pin = _pin(tmp_path, sha256="22" * 32)

    class _Client:
        def __init__(self, config: R2Config) -> None:
            del config

        def get_object(self, key: str) -> bytes:
            raise R2Error(f"GET failed for {key}: HTTP 503")

    monkeypatch.setattr("clave.storage.r2.R2Client", _Client)

    def load_credentials() -> R2Config:
        return R2Config(
            bucket="clave-data",
            access_key_id="key",
            secret_access_key="secret",
            endpoint_url="https://example.invalid",
        )

    with pytest.raises(CheckpointError, match="HTTP 503"):
        ensure_checkpoint(tmp_path, pin, load_credentials=load_credentials)
    assert not (tmp_path / pin.path).exists()


def test_a_download_failure_names_the_key(tmp_path: Path) -> None:
    """AC-DATA-13: a transport failure names the object key."""
    pin = _pin(tmp_path, sha256="11" * 32)

    def fetch(key: str) -> bytes:
        raise CheckpointError(f"GET failed for {key}: HTTP 503")

    with pytest.raises(CheckpointError, match="HTTP 503"):
        ensure_checkpoint(tmp_path, pin, fetch=fetch)
    assert not (tmp_path / pin.path).exists()
