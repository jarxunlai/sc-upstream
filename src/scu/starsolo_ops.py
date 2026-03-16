from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
from pathlib import Path

from .config import SCUError, load_config
from .fastq_inspector import profile_fastq
from .tools import ensure_tool, run_command
from .tsv import read_tsv, write_tsv


CHEMISTRY_CONFIG = {
    "v2": {
        "cdna_suffix": "_1",
        "barcode_suffix": "_2",
        "barcode_args": ["--soloCBstart", "1", "--soloCBlen", "16", "--soloUMIstart", "17", "--soloUMIlen", "10"],
    },
    "v3": {
        "cdna_suffix": "_4",
        "barcode_suffix": "_3",
        "barcode_args": [
            "--soloCBstart",
            "1",
            "--soloCBlen",
            "16",
            "--soloUMIstart",
            "17",
            "--soloUMIlen",
            "12",
            "--soloBarcodeReadLength",
            "0",
        ],
    },
}


@dataclass(slots=True)
class StarSoloResult:
    sample_id: str
    experiment_accession: str
    chemistry: str
    skipped: bool
    exit_code: int


@dataclass(slots=True)
class StarSoloInput:
    experiment_accession: str
    sample_id: str
    cdna_files: list[Path]
    barcode_umi_files: list[Path]
    chemistry: str
    whitelist: Path | None
    sample_alias: str
    run_accessions: list[str]
    status: str
    notes: str


def _collect_fastqs(sample_dir: Path, chemistry: str) -> tuple[list[Path], list[Path]]:
    config = CHEMISTRY_CONFIG[chemistry]
    cdna = sorted(sample_dir.glob(f"*{config['cdna_suffix']}.fastq*"))
    barcode = sorted(sample_dir.glob(f"*{config['barcode_suffix']}.fastq*"))
    return cdna, barcode


def _split_paths(value: str, base_dir: Path) -> list[Path]:
    paths = [item.strip() for item in value.split(";") if item.strip()]
    return [Path(item) if Path(item).is_absolute() else base_dir / item for item in paths]


def _join_relative(paths: list[Path], base_dir: Path) -> str:
    return ";".join(str(path.relative_to(base_dir)) if path.is_relative_to(base_dir) else str(path) for path in paths)


def _resolve_chemistry(
    experiment_accession: str,
    declared_chemistry: str | None,
    cdna_files: list[Path],
    barcode_umi_files: list[Path],
) -> str:
    if not cdna_files or not barcode_umi_files:
        raise SCUError(f"{experiment_accession} 缺少 cDNA 或 barcode+UMI FASTQ")

    cdna_profiles = [profile_fastq(path) for path in cdna_files]
    barcode_profiles = [profile_fastq(path) for path in barcode_umi_files]

    invalid_cdna = [item.path for item in cdna_profiles if item.role != "cdna"]
    invalid_barcode = [item.path for item in barcode_profiles if item.role != "barcode_umi"]
    if invalid_cdna:
        joined = ", ".join(str(path) for path in invalid_cdna)
        raise SCUError(f"{experiment_accession} 的 cDNA FASTQ 检测失败: {joined}")
    if invalid_barcode:
        joined = ", ".join(str(path) for path in invalid_barcode)
        raise SCUError(f"{experiment_accession} 的 barcode+UMI FASTQ 检测失败: {joined}")

    inferred = {item.chemistry for item in barcode_profiles if item.chemistry}
    if len(inferred) > 1:
        raise SCUError(f"{experiment_accession} 的 barcode+UMI FASTQ chemistry 不一致: {sorted(inferred)}")
    inferred_chemistry = next(iter(inferred), None)
    if declared_chemistry:
        if declared_chemistry not in CHEMISTRY_CONFIG:
            raise SCUError(f"不支持的 chemistry: {declared_chemistry}")
        if inferred_chemistry and inferred_chemistry != declared_chemistry:
            raise SCUError(
                f"{experiment_accession} chemistry 冲突: manifest={declared_chemistry} inferred={inferred_chemistry}"
            )
        return declared_chemistry
    if inferred_chemistry is None:
        raise SCUError(f"{experiment_accession} 无法从 barcode+UMI FASTQ 推断 chemistry")
    return inferred_chemistry


def prepare_starsolo_manifest(metadata_path: Path, fastq_dir: Path, out_path: Path, workdir: Path) -> Path:
    fieldnames, rows = read_tsv(metadata_path)
    if "run_accession" not in fieldnames or "experiment_accession" not in fieldnames:
        raise SCUError("metadata 缺少必需字段 run_accession 或 experiment_accession")

    grouped: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        experiment_accession = row.get("experiment_accession", "").strip()
        run_accession = row.get("run_accession", "").strip()
        if not experiment_accession or not run_accession:
            raise SCUError("metadata 中存在空的 experiment_accession 或 run_accession")
        grouped.setdefault(experiment_accession, []).append(row)

    output_rows: list[dict[str, str]] = []
    for experiment_accession, experiment_rows in sorted(grouped.items()):
        cdna_files: list[Path] = []
        barcode_files: list[Path] = []
        chemistry_values: set[str] = set()
        unresolved: list[Path] = []
        run_accessions: list[str] = []
        for row in experiment_rows:
            run_accession = row["run_accession"]
            run_accessions.append(run_accession)
            run_fastqs = sorted((fastq_dir / run_accession).glob("*.fastq*"))
            if not run_fastqs:
                raise SCUError(f"未在 {fastq_dir / run_accession} 找到 FASTQ 文件")
            for fastq_path in run_fastqs:
                profile = profile_fastq(fastq_path)
                if profile.role == "cdna":
                    cdna_files.append(fastq_path)
                elif profile.role == "barcode_umi":
                    barcode_files.append(fastq_path)
                    if profile.chemistry:
                        chemistry_values.add(profile.chemistry)
                else:
                    unresolved.append(fastq_path)

        status = "ready"
        notes: list[str] = []
        chemistry = ""
        if unresolved:
            status = "needs_review"
            notes.append("unresolved_files=" + ",".join(str(path.relative_to(workdir)) if path.is_relative_to(workdir) else str(path) for path in unresolved))
        if len(chemistry_values) > 1:
            status = "needs_review"
            notes.append("chemistry_conflict=" + ",".join(sorted(chemistry_values)))
        if chemistry_values and len(chemistry_values) == 1:
            chemistry = next(iter(chemistry_values))
        sample_alias = experiment_rows[0].get("sample_alias", "")
        sample_id = sample_alias or experiment_accession
        output_rows.append(
            {
                "experiment_accession": experiment_accession,
                "sample_id": sample_id,
                "sample_alias": sample_alias,
                "run_accessions": ";".join(run_accessions),
                "cdna_files": _join_relative(cdna_files, workdir),
                "barcode_umi_files": _join_relative(barcode_files, workdir),
                "chemistry": chemistry,
                "whitelist": "",
                "status": status,
                "notes": "; ".join(notes),
            }
        )

    output_fields = [
        "experiment_accession",
        "sample_id",
        "sample_alias",
        "run_accessions",
        "cdna_files",
        "barcode_umi_files",
        "chemistry",
        "whitelist",
        "status",
        "notes",
    ]
    write_tsv(out_path, output_fields, output_rows)
    return out_path


def load_starsolo_manifest(manifest_path: Path, base_dir: Path) -> list[StarSoloInput]:
    if manifest_path.suffix == ".toml":
        data = load_config(manifest_path)
        experiments = data.get("experiments", [])
        if not isinstance(experiments, list):
            raise SCUError("manifest TOML 必须包含 [[experiments]] 列表")
        rows = []
        for item in experiments:
            if not isinstance(item, dict):
                raise SCUError("manifest TOML 的 experiments 项必须是表")
            normalized: dict[str, str] = {}
            for key, value in item.items():
                if isinstance(value, list):
                    normalized[str(key)] = ";".join(str(part) for part in value)
                elif value is None:
                    normalized[str(key)] = ""
                else:
                    normalized[str(key)] = str(value)
            rows.append(normalized)
    else:
        _, rows = read_tsv(manifest_path)

    inputs: list[StarSoloInput] = []
    for row in rows:
        experiment_accession = row.get("experiment_accession", "").strip()
        sample_id = row.get("sample_id", "").strip()
        if not experiment_accession or not sample_id:
            raise SCUError(f"manifest 缺少必需字段 experiment_accession 或 sample_id: {manifest_path}")
        status = row.get("status", "").strip() or "ready"
        notes = row.get("notes", "").strip()
        if status != "ready":
            extra = f" notes={notes}" if notes else ""
            raise SCUError(f"{experiment_accession} manifest 状态不是 ready: {status}.{extra}")
        cdna_files = _split_paths(row.get("cdna_files", ""), base_dir)
        barcode_umi_files = _split_paths(row.get("barcode_umi_files", ""), base_dir)
        if not cdna_files or not barcode_umi_files:
            raise SCUError(f"{experiment_accession} 缺少 cdna_files 或 barcode_umi_files")
        chemistry = _resolve_chemistry(experiment_accession, row.get("chemistry", "").strip() or None, cdna_files, barcode_umi_files)
        whitelist_value = row.get("whitelist", "").strip()
        whitelist = Path(whitelist_value) if whitelist_value else None
        run_accessions = [item.strip() for item in row.get("run_accessions", "").split(";") if item.strip()]
        inputs.append(
            StarSoloInput(
                experiment_accession=experiment_accession,
                sample_id=sample_id,
                cdna_files=cdna_files,
                barcode_umi_files=barcode_umi_files,
                chemistry=chemistry,
                whitelist=whitelist,
                sample_alias=row.get("sample_alias", "").strip(),
                run_accessions=run_accessions,
                status=status,
                notes=notes,
            )
        )
    return inputs


def _build_star_command(
    job: StarSoloInput,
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


def _legacy_jobs(fastq_dir: Path, chemistry: str) -> list[StarSoloInput]:
    if chemistry not in CHEMISTRY_CONFIG:
        raise SCUError(f"不支持的 chemistry: {chemistry}")
    sample_dirs = sorted(path for path in fastq_dir.iterdir() if path.is_dir())
    if not sample_dirs:
        raise SCUError(f"未在 {fastq_dir} 找到样本目录")

    jobs: list[StarSoloInput] = []
    for sample_dir in sample_dirs:
        cdna, barcode = _collect_fastqs(sample_dir, chemistry)
        if not cdna or not barcode:
            raise SCUError(f"样本缺少 FASTQ 对: {sample_dir.name}")
        _resolve_chemistry(sample_dir.name, chemistry, cdna, barcode)
        jobs.append(
            StarSoloInput(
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
            )
        )
    return jobs


def _run_sample(
    job: StarSoloInput,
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
