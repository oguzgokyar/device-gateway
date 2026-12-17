from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from gateway.updater import extract_bundle_safely


def _make_tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def test_extract_bundle_replaces_old_version_cleanly(tmp_path: Path):
    target = tmp_path / "app"
    (target / "gateway").mkdir(parents=True)
    (target / "gateway" / "old_file.py").write_text("old", encoding="utf-8")

    bundle = _make_tar_gz(
        {
            "gateway/main.py": b"# new main",
            "web/dist/index.html": b"<html>new</html>",
            "version.json": json.dumps({"commit": "abc1234"}).encode(),
        }
    )

    extract_bundle_safely(bundle, target)
    assert (target / "gateway" / "main.py").read_text() == "# new main"
    assert not (target / "gateway" / "old_file.py").exists()  # eski dosya silinmiş olmalı
    assert json.loads((target / "version.json").read_text())["commit"] == "abc1234"


def test_extract_bundle_rejects_path_traversal(tmp_path: Path):
    target = tmp_path / "app"
    bundle = _make_tar_gz({"../escape.txt": b"evil", "gateway/main.py": b"ok"})
    with pytest.raises(ValueError, match="Güvensiz"):
        extract_bundle_safely(bundle, target)


def test_extract_bundle_rejects_invalid_archive_and_preserves_old(tmp_path: Path):
    target = tmp_path / "app"
    (target / "gateway").mkdir(parents=True)
    (target / "gateway" / "main.py").write_text("stable", encoding="utf-8")

    bad_bundle = _make_tar_gz({"readme.txt": b"no gateway"})
    with pytest.raises(ValueError, match="gateway/main.py"):
        extract_bundle_safely(bad_bundle, target)

    # Eski çalışan sürüm korunmuş olmalı
    assert (target / "gateway" / "main.py").read_text() == "stable"
