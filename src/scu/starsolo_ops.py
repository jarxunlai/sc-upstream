from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError
from .quant_manifest import CHEMISTRY_CONFIG, QuantJob, load_quant_manifest, prepare_quant_manifest, resolve_chemistry
from .tools import ensure_tool, run_command


@dataclass(slots=True)
class StarSoloResult:
    sample_id: str
    experiment_accession: str
    chemistry: str
    skipped: bool
    exit_code: int


def _collect_fastqs(sample_dir: Path, chemistry: str) -> tuple[list[Path], list[Path]]:
    config = CHEMISTRY_CONFIG[chemistry]
    suffix_map = {"v2": {"cdna_suffix": "_1", "barcode_suffix": "_2"}, "v3": {"cdna_suffix": "_4", "barcode_suffix": "_3"}}
    legacy = suffix_map[chemistry]
    cdna = sorted(sample_dir.glob(f"*{legacy['cdna_suffix']}.fastq*"))
    barcode = sorted(sample_dir.glob(f"*{legacy['barcode_suffix']}.fastq*"))
    return cdna, barcode
def prepare_starsolo_manifest(metadata_path: Path, fastq_dir: Path, out_path: Path, workdir: Path) -> Path:
    return prepare_quant_manifest(metadata_path, fastq_dir, out_path, workdir)


def load_starsolo_manifest(manifest_path: Path, base_dir: Path) -> list[QuantJob]:
    return load_quant_manifest(manifest_path, base_dir)


def _build_star_command(
    job: QuantJob,
    out_dir: Path,
    genome_dir: Path,
    whitelist: Path,
    threads: int,
    solo_features: list[str],
    out_sam_type: str,
) -> list[str]:
    command = [
        "STAR",
        "--genomeDir",
        str(genome_dir),
        "--runThreadN",
        str(threads),
        "--outFileNamePrefix",
        str((out_dir / job.sample_id)) + "/",
        "--readFilesIn",
        ",".join(str(item) for item in job.cdna_files),
        ",".join(str(item) for item in job.barcode_umi_files),
        "--soloType",
        "CB_UMI_Simple",
        "--soloCBwhitelist",
        str(whitelist),
        "--soloCellFilter",
        "EmptyDrops_CR",
        "--soloFeatures",
    ]
    command.extend(solo_features)
    if out_sam_type == "None":
        command.extend(["--outSAMtype", "None"])
    else:
        command.extend(["--outSAMtype", out_sam_type])
    if all(item.suffix == ".gz" for item in job.cdna_files + job.barcode_umi_files):
        command.extend(["--readFilesCommand", "zcat"])
    command.extend(CHEMISTRY_CONFIG[job.chemistry]["barcode_args"])
    return command


def _legacy_jobs(fastq_dir: Path, chemistry: str) -> list[QuantJob]:
    if chemistry not in CHEMISTRY_CONFIG:
        raise SCUError(f"不支持的 chemistry: {chemistry}")
    sample_dirs = sorted(path for path in fastq_dir.iterdir() if path.is_dir())
    if not sample_dirs:
        raise SCUError(f"未在 {fastq_dir} 找到样本目录")

    jobs: list[QuantJob] = []
    for sample_dir in sample_dirs:
        cdna, barcode = _collect_fastqs(sample_dir, chemistry)
        if not cdna or not barcode:
            raise SCUError(f"样本缺少 FASTQ 对: {sample_dir.name}")
        resolve_chemistry(sample_dir.name, chemistry, cdna, barcode)
        jobs.append(
            QuantJob(
                experiment_accession=sample_dir.name,
                sample_id=sample_dir.name,
                cdna_files=cdna,
                barcode_umi_files=barcode,
                chemistry=chemistry,
                whitelist=None,
                sample_alias="",
                run_accessions=[],
                status="ready",
                notes="",
                cellranger_sample=sample_dir.name,
                kb_technology=None,
            )
        )
    return jobs


def _run_sample(
    job: QuantJob,
    out_dir: Path,
    log_dir: Path,
    genome_dir: Path,
    whitelist_map: dict[str, Path],
    threads: int,
    solo_features: list[str],
    out_sam_type: str,
    dry_run: bool,
) -> StarSoloResult:
    summary = out_dir / job.sample_id / "Solo.out" / "Gene" / "Summary.csv"
    if summary.exists():
        logging.info("跳过已完成 experiment: %s", job.experiment_accession)
        return StarSoloResult(job.sample_id, job.experiment_accession, job.chemistry, True, 0)
    resolved_whitelist = job.whitelist or whitelist_map[job.chemistry]
    logging.info(
        "STARsolo experiment=%s sample=%s chemistry=%s cdna=%s barcode=%s",
        job.experiment_accession,
        job.sample_id,
        job.chemistry,
        len(job.cdna_files),
        len(job.barcode_umi_files),
    )
    command = _build_star_command(job, out_dir, genome_dir, resolved_whitelist, threads, solo_features, out_sam_type)
    (out_dir / job.sample_id).mkdir(parents=True, exist_ok=True)
    completed = run_command(command, log_path=log_dir / f"{job.experiment_accession}.log", dry_run=dry_run)
    return StarSoloResult(job.sample_id, job.experiment_accession, job.chemistry, False, completed.returncode)


def run_starsolo(
    out_dir: Path,
    log_dir: Path,
    genome_dir: Path,
    whitelist_map: dict[str, Path],
    threads: int,
    jobs: int,
    solo_features: list[str],
    out_sam_type: str,
    dry_run: bool,
    manifest_path: Path | None,
    manifest_base_dir: Path,
    fastq_dir: Path | None,
    chemistry: str | None,
) -> list[StarSoloResult]:
    ensure_tool("STAR", dry_run)
    if manifest_path is not None:
        job_inputs = load_starsolo_manifest(manifest_path, manifest_base_dir)
    else:
        if fastq_dir is None or chemistry is None:
            raise SCUError("缺少 manifest，且 legacy 模式需要 fastq_dir 和 chemistry")
        job_inputs = _legacy_jobs(fastq_dir, chemistry)

    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[StarSoloResult] = []
    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as executor:
        futures = {
            executor.submit(
                _run_sample,
                job,
                out_dir,
                log_dir,
                genome_dir,
                whitelist_map,
                threads,
                solo_features,
                out_sam_type,
                dry_run,
            ): job.experiment_accession
            for job in job_inputs
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            if result.exit_code != 0:
                raise SCUError(f"STARsolo 失败: {result.experiment_accession}")
    return sorted(results, key=lambda item: item.sample_id)
