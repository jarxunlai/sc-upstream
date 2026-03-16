from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError
from .tools import ensure_tool, run_command


@dataclass(slots=True)
class ConvertResult:
    run_accession: str
    skipped: bool
    exit_code: int


def _fastq_pair_exists(out_dir: Path, run_accession: str) -> bool:
    r1 = out_dir / f"{run_accession}_1.fastq"
    r2 = out_dir / f"{run_accession}_2.fastq"
    gz_r1 = out_dir / f"{run_accession}_1.fastq.gz"
    gz_r2 = out_dir / f"{run_accession}_2.fastq.gz"
    return (r1.exists() and r2.exists()) or (gz_r1.exists() and gz_r2.exists())


def convert_fasterq(
    sra_dir: Path,
    fastq_dir: Path,
    log_dir: Path,
    threads: int,
    include_technical: bool,
    dry_run: bool,
) -> list[ConvertResult]:
    ensure_tool("fasterq-dump", dry_run)
    sra_files = sorted(sra_dir.rglob("*.sra"))
    if not sra_files:
        raise SCUError(f"未在 {sra_dir} 找到 .sra 文件")

    results: list[ConvertResult] = []
    for sra_file in sra_files:
        run_accession = sra_file.stem
        sample_fastq_dir = fastq_dir / run_accession
        sample_fastq_dir.mkdir(parents=True, exist_ok=True)
        if _fastq_pair_exists(sample_fastq_dir, run_accession):
            logging.info("跳过已完成 FASTQ: %s", run_accession)
            results.append(ConvertResult(run_accession, True, 0))
            continue

        command = [
            "fasterq-dump",
            str(sra_file),
            "--split-files",
            "-e",
            str(threads),
            "-O",
            str(sample_fastq_dir),
            "-p",
        ]
        if include_technical:
            command.append("--include-technical")
        log_path = log_dir / f"{run_accession}.log"
        completed = run_command(command, log_path=log_path, dry_run=dry_run)
        results.append(ConvertResult(run_accession, False, completed.returncode))
        if completed.returncode != 0:
            raise SCUError(f"fasterq-dump 失败: {run_accession}")
    return results
