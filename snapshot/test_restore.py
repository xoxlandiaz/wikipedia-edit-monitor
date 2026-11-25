"""Restoring the snapshot: correct order and content, damaged, missing and extra parts, no half-written result."""
import hashlib
import lzma
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import restore

PAYLOAD = bytes(range(256)) * 4000


@pytest.fixture
def folder(tmp_path):
    data = lzma.compress(PAYLOAD)
    size, names = len(data) // 3 + 1, []
    sums = [f"{hashlib.sha256(PAYLOAD).hexdigest()}  wikimon.sqlite"]
    for i in range(3):
        part = tmp_path / f"wikimon.sqlite.xz.part-{i:02d}"
        part.write_bytes(data[i * size:(i + 1) * size])
        sums.append(f"{hashlib.sha256(part.read_bytes()).hexdigest()}  {part.name}")
        names.append(part)
    (tmp_path / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    return tmp_path


def test_restores_the_original_bytes(folder, tmp_path):
    out = restore.restore(folder, tmp_path / "a" / "wikimon.sqlite")
    assert out.read_bytes() == PAYLOAD
    assert list(out.parent.iterdir()) == [out]


@pytest.mark.parametrize("break_it, message", [
    (lambda f: (f / "wikimon.sqlite.xz.part-01").write_bytes(b"x"), "damaged"),
    (lambda f: (f / "wikimon.sqlite.xz.part-01").unlink(), "missing or incomplete"),
    (lambda f: (f / "wikimon.sqlite.xz.part-02").unlink(), "do not match SHA256SUMS"),
    (lambda f: (f / "wikimon.sqlite.xz.part-03").write_bytes(b"x"), "do not match SHA256SUMS"),
    (lambda f: (f / "SHA256SUMS").write_text((f / "SHA256SUMS").read_text().replace(
        hashlib.sha256(PAYLOAD).hexdigest(), "0" * 64)), "does not match SHA256SUMS"),
])
def test_a_bad_snapshot_leaves_nothing(folder, tmp_path, break_it, message):
    break_it(folder)
    out = tmp_path / "out" / "wikimon.sqlite"
    with pytest.raises(SystemExit, match=message):
        restore.restore(folder, out)
    assert not out.exists() and not out.with_name(out.name + ".partial").exists()


def test_main_refuses_to_overwrite(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(restore, "HERE", folder)
    out = tmp_path / "wikimon.sqlite"
    out.write_bytes(b"keep")
    with pytest.raises(SystemExit, match="already exists"):
        restore.main(["--out", str(out)])
    assert out.read_bytes() == b"keep"
