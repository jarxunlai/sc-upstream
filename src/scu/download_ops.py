from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError
from .tools import ensure_tool, run_command
from .tsv import read_tsv, write_tsv


@dataclass(slots=True)
class DownloadResult:
    run_accession: str
    skipped: bool
    success: bool
    exit_code: int
    attempts: int
    error_summary: str


def _extract_error(stderr: str, stdout: str) -> str:
    text = (stderr or stdout).strip()
    if not text:
        return "unknown error"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    ignored_patterns = (
        "Current preference is set to retrieve SRA Normalized Format files",
        "Current preference is set to retrieve SRA Lite files",
    )
    meaningful = [line for line in lines if not any(pattern in line for pattern in ignored_patterns)]
    if meaningful:
        return meaningful[-1][:500]
    return lines[-1][:500]


def _download_complete(out_dir: Path, run_accession: str) -> bool:
    candidates = (
        out_dir / run_accession / f"{run_accession}.sra",
        out_dir / f"{run_accession}.sra",
    )
    return any(path.exists() for path in candidates)


def _download_one(
    run_accession: str,
    out_dir: Path,
    log_dir: Path,
    max_size: str | None,
    retries: int,
    proxy: str | None,
    dry_run: bool,
) -> DownloadResult:
    env = {}
    if proxy:
        env = {
            "http_proxy": proxy,
            "https_proxy": proxy,
            "HTTP_PROXY": proxy,
            "HTTPS_PROXY": proxy,
        }

    if _download_complete(out_dir, run_accession):
        logging.info("跳过已完成下载: %s", run_accession)
        return DownloadResult(run_accession, True, True, 0, 0, "")

    last_error = ""
    last_code = 0
    for attempt in range(1, retries + 1):
        log_path = log_dir / f"{run_accession}.attempt{attempt}.log"
        command = ["prefetch", run_accession, "-O", str(out_dir)]
        if max_size:
            command.extend(["--max-size", max_size])
        completed = run_command(command, log_path=log_path, dry_run=dry_run, env=env)
        if completed.returncode == 0:
            return DownloadResult(run_accession, False, True, 0, attempt, "")
        last_code = completed.returncode
        last_error = _extract_error(completed.stderr, completed.stdout)
        logging.warning("下载失败 %s attempt=%s: %s", run_accession, attempt, last_error)
    return DownloadResult(run_accession, False, False, last_code, retries, last_error)


def download_sra(
    metadata_path: Path,
    out_dir: Path,
    log_dir: Path,
    report_path: Path,
    jobs: int,
    retries: int,
    max_size: str | None,
    proxy: str | None,
    dry_run: bool,
) -> list[DownloadResult]:
    ensure_tool("prefetch", dry_run)
    fieldnames, rows = read_tsv(metadata_path)
    if "run_accession" not in fieldnames:
        raise SCUError("metadata 缺少必需字段 run_accession")
    run_ids = [row["run_accession"] for row in rows if row.get("run_accession")]
    if not run_ids:
        raise SCUError("metadata 中没有可下载的 run_accession")

    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[DownloadResult] = []

    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as executor:
        futures = {
            executor.submit(_download_one, run_id, out_dir, log_dir, max_size, retries, proxy, dry_run): run_id
            for run_id in run_ids
        }
        for future in as_completed(futures):
            results.append(future.result())

    failures = [result for result in results if not result.success]
    if failures and not dry_run:
        rows = [
            {
                "run_accession": item.run_accession,
                "exit_code": str(item.exit_code),
                "error_summary": item.error_summary,
                "attempts": str(item.attempts),
            }
            for item in failures
        ]
        write_tsv(report_path, ["run_accession", "exit_code", "error_summary", "attempts"], rows)
    return sorted(results, key=lambda item: item.run_accession)
