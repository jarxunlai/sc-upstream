from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError
from .quant_manifest import QuantJob, load_quant_manifest
from .tools import run_command


KB_TECH_MAP = {"v2": "10xv2", "v3": "10xv3"}


@dataclass(slots=True)
class KBResult:
    sample_id: str
    experiment_accession: str
    skipped: bool
    exit_code: int


def _completion_marker(sample_out_dir: Path) -> bool:
    return (sample_out_dir / "counts_unfiltered").exists() or (sample_out_dir / "counts_filtered").exists()


def _resolve_technology(job: QuantJob, technology_override: str | None) -> str:
    if technology_override:
        return technology_override
    if job.kb_technology:
        return job.kb_technology
    mapped = KB_TECH_MAP.get(job.chemistry)
    if mapped is None:
        raise SCUError(f"{job.experiment_accession} 无法映射到 kb technology")
    return mapped


def _run_one(
    kb_binary: Path,
    job: QuantJob,
    index: Path,
    t2g: Path,
    out_dir: Path,
    log_dir: Path,
    tmp_root: Path,
    threads: int,
    memory: str,
    technology_override: str | None,
    dry_run: bool,
) -> KBResult:
    sample_out_dir = out_dir / job.sample_id
    if _completion_marker(sample_out_dir):
        logging.info("跳过已完成 kb experiment: %s", job.experiment_accession)
        return KBResult(job.sample_id, job.experiment_accession, True, 0)
    if len(job.barcode_umi_files) != len(job.cdna_files):
        raise SCUError(f"{job.experiment_accession} 的 barcode/cDNA FASTQ 数量不一致")
    technology = _resolve_technology(job, technology_override)
    command = [
        str(kb_binary),
        "count",
        "-i",
        str(index),
        "-g",
        str(t2g),
        "-t",
        str(threads),
        "-m",
        memory,
        "-x",
        technology,
        "--tmp",
        str(tmp_root / job.experiment_accession),
        "--filter",
        "bustools",
        "--cellranger",
        "-o",
        str(sample_out_dir),
    ]
    for r1, r2 in zip(sorted(job.barcode_umi_files), sorted(job.cdna_files)):
        command.extend([str(r1), str(r2)])
    completed = run_command(command, log_path=log_dir / f"{job.experiment_accession}.log", dry_run=dry_run)
    return KBResult(job.sample_id, job.experiment_accession, False, completed.returncode)


def run_kb(
    manifest_path: Path,
    manifest_base_dir: Path,
    kb_binary: Path,
    index: Path,
    t2g: Path,
    out_dir: Path,
    log_dir: Path,
    tmp_root: Path,
    threads: int,
    jobs: int,
    memory: str,
    technology_override: str | None,
    dry_run: bool,
) -> list[KBResult]:
    if not dry_run and not kb_binary.exists():
        raise SCUError(f"kb 二进制不存在: {kb_binary}")
    job_inputs = load_quant_manifest(manifest_path, manifest_base_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    tmp_root.mkdir(parents=True, exist_ok=True)
    results: list[KBResult] = []
    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as executor:
        futures = {
            executor.submit(
                _run_one,
                kb_binary,
                job,
                index,
                t2g,
                out_dir,
                log_dir,
                tmp_root,
                threads,
                memory,
                technology_override,
                dry_run,
            ): job.experiment_accession
            for job in job_inputs
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            if result.exit_code != 0:
                raise SCUError(f"kb 失败: {result.experiment_accession}")
    return sorted(results, key=lambda item: item.sample_id)
