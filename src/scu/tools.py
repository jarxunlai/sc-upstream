from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from .config import SCUError


def ensure_tool(name: str, dry_run: bool) -> None:
    if dry_run:
        return
    if shutil.which(name) is None:
        raise SCUError(f"缺少必需工具: {name}")


def find_tool(name: str) -> str | None:
    return shutil.which(name)


def format_command(command: list[str]) -> str:
    return subprocess.list2cmdline(command)


def run_command(
    command: list[str],
    log_path: Path | None = None,
    dry_run: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    logging.info("执行命令: %s", format_command(command))
    if dry_run:
        if log_path is not None:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(f"[dry-run] {format_command(command)}\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        check=False,
    )
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            f"$ {format_command(command)}\n\n{completed.stdout}\n{completed.stderr}",
            encoding="utf-8",
        )
    return completed
