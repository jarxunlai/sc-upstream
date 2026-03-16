from __future__ import annotations

from pathlib import Path


RUNTIME_DIRS = ("metadata", "sra", "fastq", "results", "logs", "reports")


def ensure_layout(workdir: Path) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME_DIRS:
        (workdir / name).mkdir(parents=True, exist_ok=True)
