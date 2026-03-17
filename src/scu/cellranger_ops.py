from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError
from .quant_manifest import QuantJob, load_quant_manifest
from .tools import ensure_tool, run_command


CHEMISTRY_MAP = {"v2": "SC3Pv2", "v3": "SC3Pv3"}


@dataclass(slots=True)
class CellRangerResult:
    sample_id: str
    experiment_accession: str
    skipped: bool
    exit_code: int


def _completion_marker(sample_out_dir: Path) -> Path:
    return sample_out_dir / "outs" / "metrics_summary.csv"


def _prepare_staging(job: QuantJob, staging_root: Path) -> Path:
    if len(job.barcode_umi_files) != len(job.cdna_files):
        raise SCUError(f"{job.experiment_accession} 的 barcode/cDNA FASTQ 数量不一致")
    stage_dir = staging_root / job.experiment_accession
    stage_dir.mkdir(parents=True, exist_ok=True)
    sample_name = job.cellranger_sample or job.sample_id
    for idx, (r1, r2) in enumerate(zip(sorted(job.barcode_umi_files), sorted(job.cdna_files)), start=1):
        lane = f"L{idx:03d}"
        ext = ".fastq.gz" if r1.suffix == ".gz" else ".fastq"
        r1_link = stage_dir / f"{sample_name}_S1_{lane}_R1_001{ext}"
        r2_link = stage_dir / f"{sample_name}_S1_{lane}_R2_001{ext}"
        if not r1_link.exists():
            r1_link.symlink_to(r1.resolve())
        if not r2_link.exists():
            r2_link.symlink_to(r2.resolve())
    return stage_dir


def _resolve_cellranger_chemistry(job: QuantJob, chemistry_override: str | None) -> str | None:
    if chemistry_override:
        if chemistry_override == "auto":
            return None
        return CHEMISTRY_MAP.get(chemistry_override, chemistry_override)
    return None


def _run_one(
    job: QuantJob,
    transcriptome: Path,
    out_dir: Path,
    staging_root: Path,
    log_dir: Path,
    localcores: int,
    localmem: int,
    create_bam: bool,
    chemistry_override: str | None,
    dry_run: bool,
) -> CellRangerResult:
    sample_out_dir = out_dir / job.sample_id
    if _completion_marker(sample_out_dir).exists():
        logging.info("跳过已完成 cellranger experiment: %s", job.experiment_accession)
        return CellRangerResult(job.sample_id, job.experiment_accession, True, 0)
    stage_dir = _prepare_staging(job, staging_root)
    command = [
        "cellranger",
        "count",
        "--id",
        job.sample_id,
        "--transcriptome",
        str(transcriptome),
        "--fastqs",
        str(stage_dir),
        "--sample",
        job.cellranger_sample or job.sample_id,
        "--create-bam",
        "true" if create_bam else "false",
        "--localcores",
        str(localcores),
        "--localmem",
        str(localmem),
        "--output-dir",
        str(sample_out_dir),
    ]
    chemistry = _resolve_cellranger_chemistry(job, chemistry_override)
    if chemistry:
        command.extend(["--chemistry", chemistry])
    completed = run_command(command, log_path=log_dir / f"{job.experiment_accession}.log", dry_run=dry_run)
    return CellRangerResult(job.sample_id, job.experiment_accession, False, completed.returncode)


def run_cellranger(
    manifest_path: Path,
    manifest_base_dir: Path,
    transcriptome: Path,
    out_dir: Path,
    staging_root: Path,
    log_dir: Path,
    jobs: int,
    localcores: int,
    localmem: int,
    create_bam: bool,
    chemistry_override: str | None,
    dry_run: bool,
) -> list[CellRangerResult]:
    ensure_tool("cellranger", dry_run)
    job_inputs = load_quant_manifest(manifest_path, manifest_base_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    staging_root.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[CellRangerResult] = []
    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as executor:
        futures = {
            executor.submit(
                _run_one,
                job,
                transcriptome,
                out_dir,
                staging_root,
                log_dir,
                localcores,
                localmem,
                create_bam,
                chemistry_override,
                dry_run,
            ): job.experiment_accession
            for job in job_inputs
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            if result.exit_code != 0:
                raise SCUError(f"cellranger 失败: {result.experiment_accession}")
    return sorted(results, key=lambda item: item.sample_id)
