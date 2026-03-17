from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import SCUError, load_config
from .fastq_inspector import profile_fastq
from .tsv import read_tsv, write_tsv


CHEMISTRY_CONFIG = {
    "v2": {
        "barcode_args": ["--soloCBstart", "1", "--soloCBlen", "16", "--soloUMIstart", "17", "--soloUMIlen", "10"],
    },
    "v3": {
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
class QuantJob:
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
    cellranger_sample: str
    kb_technology: str | None


def split_paths(value: str, base_dir: Path) -> list[Path]:
    paths = [item.strip() for item in value.split(";") if item.strip()]
    return [Path(item) if Path(item).is_absolute() else base_dir / item for item in paths]


def join_relative(paths: list[Path], base_dir: Path) -> str:
    return ";".join(str(path.relative_to(base_dir)) if path.is_relative_to(base_dir) else str(path) for path in paths)


def resolve_chemistry(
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
            raise SCUError(f"{experiment_accession} chemistry 冲突: manifest={declared_chemistry} inferred={inferred_chemistry}")
        return declared_chemistry
    if inferred_chemistry is None:
        raise SCUError(f"{experiment_accession} 无法从 barcode+UMI FASTQ 推断 chemistry")
    return inferred_chemistry


def prepare_quant_manifest(metadata_path: Path, fastq_dir: Path, out_path: Path, workdir: Path) -> Path:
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
            notes.append(
                "unresolved_files="
                + ",".join(str(path.relative_to(workdir)) if path.is_relative_to(workdir) else str(path) for path in unresolved)
            )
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
                "cdna_files": join_relative(cdna_files, workdir),
                "barcode_umi_files": join_relative(barcode_files, workdir),
                "chemistry": chemistry,
                "whitelist": "",
                "status": status,
                "notes": "; ".join(notes),
                "cellranger_sample": sample_id,
                "kb_technology": "",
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
        "cellranger_sample",
        "kb_technology",
    ]
    write_tsv(out_path, output_fields, output_rows)
    return out_path


def load_quant_manifest(manifest_path: Path, base_dir: Path) -> list[QuantJob]:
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

    inputs: list[QuantJob] = []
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
        cdna_files = split_paths(row.get("cdna_files", ""), base_dir)
        barcode_umi_files = split_paths(row.get("barcode_umi_files", ""), base_dir)
        if not cdna_files or not barcode_umi_files:
            raise SCUError(f"{experiment_accession} 缺少 cdna_files 或 barcode_umi_files")
        chemistry = resolve_chemistry(experiment_accession, row.get("chemistry", "").strip() or None, cdna_files, barcode_umi_files)
        whitelist_value = row.get("whitelist", "").strip()
        whitelist = Path(whitelist_value) if whitelist_value else None
        run_accessions = [item.strip() for item in row.get("run_accessions", "").split(";") if item.strip()]
        kb_technology = row.get("kb_technology", "").strip() or None
        inputs.append(
            QuantJob(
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
                cellranger_sample=row.get("cellranger_sample", "").strip() or sample_id,
                kb_technology=kb_technology,
            )
        )
    return inputs
