from pathlib import Path

import pytest

from fraudguard.config import Settings


def test_defaults() -> None:
    s = Settings()
    assert s.blur_threshold == 100.0
    assert s.phash_duplicate_distance == 8
    assert s.archive_path == Path("data/archive.json")
    assert s.artifacts_dir == Path("artifacts")
    assert s.max_image_pixels == 50_000_000


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "42.5")
    monkeypatch.setenv("FRAUDGUARD_ARCHIVE_PATH", "tmp/custom-archive.json")
    monkeypatch.setenv("FRAUDGUARD_ARTIFACTS_DIR", "tmp/custom-artifacts")

    s = Settings()

    assert s.blur_threshold == 42.5
    assert s.archive_path == Path("tmp/custom-archive.json")
    assert s.artifacts_dir == Path("tmp/custom-artifacts")


def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "not-a-number")

    with pytest.raises(ValueError):
        Settings()
