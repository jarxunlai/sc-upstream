from __future__ import annotations

import logging
import os
import selectors
import shutil
import subprocess
from datetime import datetime, timezone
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


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_chunk(log_handle, stream_name: str, chunk: str) -> None:
    for line in chunk.splitlines(keepends=True):
        if line.endswith("\n"):
            log_handle.write(f"[{stream_name}] {line}")
        else:
            log_handle.write(f"[{stream_name}] {line}\n")
    log_handle.flush()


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
            log_path.write_text(f"# dry-run\n# command: {format_command(command)}\n# started_at: {_utc_now()}\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env={**os.environ, **(env or {})},
    )

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    log_handle = None
    selector = selectors.DefaultSelector()
    if process.stdout is None or process.stderr is None:
        raise SCUError(f"无法启动命令输出管道: {format_command(command)}")

    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_path.open("w", encoding="utf-8")
        log_handle.write(f"# command: {format_command(command)}\n")
        log_handle.write(f"# started_at: {_utc_now()}\n")
        log_handle.write(f"# pid: {process.pid}\n\n")
        log_handle.flush()

    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    try:
        while selector.get_map():
            for key, _ in selector.select():
                stream = key.fileobj
                chunk = stream.readline()
                if chunk == "":
                    selector.unregister(stream)
                    continue
                if key.data == "stdout":
                    stdout_chunks.append(chunk)
                else:
                    stderr_chunks.append(chunk)
                if log_handle is not None:
                    _write_chunk(log_handle, key.data, chunk)
        returncode = process.wait()
    finally:
        selector.close()
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
        if log_handle is not None:
            log_handle.write(f"\n# finished_at: {_utc_now()}\n")
            log_handle.write(f"# returncode: {process.returncode if process.returncode is not None else returncode}\n")
            log_handle.close()

    return subprocess.CompletedProcess(command, returncode, "".join(stdout_chunks), "".join(stderr_chunks))
