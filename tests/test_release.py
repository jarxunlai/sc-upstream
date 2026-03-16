from __future__ import annotations

import importlib.util
from pathlib import Path
import tarfile


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "build_release.py"
SPEC = importlib.util.spec_from_file_location("build_release", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
build_release = MODULE.build_release


def test_build_release_creates_archive(tmp_path: Path) -> None:
    archive = build_release(tmp_path)

    assert archive.exists()
    with tarfile.open(archive, "r:gz") as handle:
        names = handle.getnames()
    assert any(name.endswith("/bin/scu") for name in names)
    assert any(name.endswith("/libexec/venv/bin/scu") for name in names)
    assert any(name.endswith("/share/examples/config.example.toml") for name in names)
