from __future__ import annotations

from pathlib import Path
import logging
import os

import typer

from .config import SCUError, get_runtime, get_setting, load_config, resolve_path, resolve_workdir
from .cellranger_ops import run_cellranger
from .convert_ops import convert_fasterq
from .download_ops import download_sra
from .kb_ops import run_kb
from .layout import ensure_layout
from .logging_utils import setup_logging
from .metadata_ops import fetch_geo_metadata, normalize_metadata
from .starsolo_ops import prepare_starsolo_manifest, run_starsolo
from .tools import find_tool


app = typer.Typer(help="单细胞上游 CLI")
metadata_app = typer.Typer(help="metadata 处理")
download_app = typer.Typer(help="下载相关命令")
convert_app = typer.Typer(help="格式转换")
run_app = typer.Typer(help="上游处理")

app.add_typer(metadata_app, name="metadata")
app.add_typer(download_app, name="download")
app.add_typer(convert_app, name="convert")
app.add_typer(run_app, name="run")

def _default_kb_binary() -> Path | None:
    resolved = find_tool("kb")
    return Path(resolved) if resolved else None


def _resolve_kb_binary(kb_config: dict, kb_binary: Path | None, workdir: Path, dry_run: bool) -> Path:
    resolved_binary = resolve_path(kb_binary, workdir) if kb_binary is not None else resolve_path(kb_config.get("binary"), workdir)
    if resolved_binary is not None:
        return resolved_binary
    detected = _default_kb_binary()
    if detected is not None:
        return detected
    if dry_run:
        return Path("kb")
    raise SCUError("缺少必需工具: kb")


@app.command("doctor")
def doctor_command() -> None:
    required = ["prefetch", "fasterq-dump", "STAR", "cellranger"]
    optional = ["gzip", "zcat"]
    missing_required: list[str] = []

    for name in required:
        resolved = find_tool(name)
        if resolved:
            typer.echo(f"[ok] {name}: {resolved}")
        else:
            typer.echo(f"[missing] {name}")
            missing_required.append(name)

    for name in optional:
        resolved = find_tool(name)
        if resolved:
            typer.echo(f"[ok] {name}: {resolved}")
        else:
            typer.echo(f"[optional-missing] {name}")
    kb_binary = _default_kb_binary()
    if kb_binary is not None:
        typer.echo(f"[ok] kb: {kb_binary}")
    else:
        typer.echo("[missing] kb")
        missing_required.append("kb")

    typer.echo(f"PATH={os.environ.get('PATH', '')}")
    if missing_required:
        raise SCUError(f"缺少必需工具: {', '.join(missing_required)}。请先安装并确保它们在 PATH 中。")


def _init_runtime(config_path: Path | None, workdir: Path | None, dry_run: bool | None, log_level: str | None) -> tuple[dict, Path, bool]:
    config = load_config(config_path)
    resolved_workdir = resolve_workdir(config, config_path, workdir)
    _, resolved_dry_run, resolved_log_level = get_runtime(config, resolved_workdir, dry_run, log_level)
    setup_logging(resolved_log_level)
    ensure_layout(resolved_workdir)
    logging.debug("workdir=%s dry_run=%s", resolved_workdir, resolved_dry_run)
    return config, resolved_workdir, resolved_dry_run


def _resolve_setting_path(
    loaded: dict,
    section: str,
    key: str,
    cli_value: Path | None,
    default: Path | None,
    workdir: Path,
    required: bool = False,
) -> Path:
    value = get_setting(loaded, section, key, cli_value, default, required=required)
    resolved = resolve_path(value, workdir)
    if resolved is None:
        raise SCUError(f"缺少必需配置: [{section}].{key}")
    return resolved


def _resolve_solo_features(starsolo_config: dict, cli_values: list[str] | None) -> list[str]:
    if cli_values:
        return cli_values
    configured = starsolo_config.get("solo_features", ["Gene"])
    if isinstance(configured, list):
        features = [str(item).strip() for item in configured if str(item).strip()]
    else:
        features = [item for item in str(configured).split() if item]
    if not features:
        raise SCUError("starsolo.solo_features 不能为空")
    return features


def _resolve_manifest_path(section_config: dict, manifest: Path | None, workdir: Path) -> Path:
    manifest_value = resolve_path(manifest, workdir) if manifest is not None else resolve_path(section_config.get("manifest"), workdir)
    if manifest_value is None:
        raise SCUError("缺少 manifest")
    return manifest_value


@metadata_app.command("fetch-geo")
def metadata_fetch_geo(
    geo: str = typer.Option(..., "--geo", help="GEO accession，例如 GSE307675"),
    out: Path | None = typer.Option(None, "--out", help="输出 TSV"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    out_path = resolve_path(out, resolved_workdir) if out is not None else (resolved_workdir / "metadata" / f"{geo}.tsv")
    fetch_geo_metadata(geo, out_path, dry_run=resolved_dry_run)
    typer.echo(str(out_path))


@metadata_app.command("normalize")
def metadata_normalize(
    input_path: Path = typer.Option(..., "--input", help="输入 metadata TSV"),
    out: Path = typer.Option(..., "--out", help="标准化后 TSV"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    _, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    resolved_input = resolve_path(input_path, resolved_workdir) or input_path
    resolved_out = resolve_path(out, resolved_workdir) or out
    if resolved_dry_run:
        typer.echo(str(resolved_out))
        return
    normalized = normalize_metadata(resolved_input, resolved_out)
    typer.echo(str(normalized))


@download_app.command("sra")
def download_sra_command(
    metadata: Path | None = typer.Option(None, "--metadata", help="标准化 metadata TSV"),
    out_dir: Path | None = typer.Option(None, "--out-dir", help="SRA 输出目录"),
    jobs: int | None = typer.Option(None, "--jobs", help="并发下载数"),
    retries: int | None = typer.Option(None, "--retries", help="失败重试次数"),
    max_size: str | None = typer.Option(None, "--max-size", help="prefetch --max-size"),
    proxy: str | None = typer.Option(None, "--proxy", help="下载代理"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    metadata_path = _resolve_setting_path(loaded, "download", "metadata", metadata, Path("metadata/runs.tsv"), resolved_workdir, required=True)
    resolved_out_dir = _resolve_setting_path(loaded, "download", "out_dir", out_dir, Path("sra"), resolved_workdir)
    resolved_jobs = int(get_setting(loaded, "download", "jobs", jobs, 1))
    resolved_retries = int(get_setting(loaded, "download", "retries", retries, 3))
    resolved_max_size = get_setting(loaded, "download", "max_size", max_size, None)
    resolved_proxy = get_setting(loaded, "download", "proxy", proxy, None)

    results = download_sra(
        metadata_path=metadata_path,
        out_dir=resolved_out_dir,
        log_dir=resolved_workdir / "logs" / "download",
        report_path=resolved_workdir / "reports" / "download_failures.tsv",
        jobs=resolved_jobs,
        retries=resolved_retries,
        max_size=resolved_max_size,
        proxy=resolved_proxy,
        dry_run=resolved_dry_run,
    )
    typer.echo(
        f"total={len(results)} skipped={sum(item.skipped for item in results)} failed={sum(not item.success for item in results)}"
    )


@convert_app.command("fasterq")
def convert_fasterq_command(
    sra_dir: Path | None = typer.Option(None, "--sra-dir", help="SRA 根目录"),
    fastq_dir: Path | None = typer.Option(None, "--fastq-dir", help="FASTQ 输出根目录"),
    threads: int | None = typer.Option(None, "--threads", help="fasterq-dump 线程数"),
    include_technical: bool | None = typer.Option(None, "--include-technical/--no-include-technical", help="是否保留 technical reads"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    resolved_sra_dir = _resolve_setting_path(loaded, "convert", "sra_dir", sra_dir, Path("sra"), resolved_workdir)
    resolved_fastq_dir = _resolve_setting_path(loaded, "convert", "fastq_dir", fastq_dir, Path("fastq"), resolved_workdir)
    resolved_threads = int(get_setting(loaded, "convert", "threads", threads, 8))
    resolved_include = bool(get_setting(loaded, "convert", "include_technical", include_technical, True))

    results = convert_fasterq(
        sra_dir=resolved_sra_dir,
        fastq_dir=resolved_fastq_dir,
        log_dir=resolved_workdir / "logs" / "convert",
        threads=resolved_threads,
        include_technical=resolved_include,
        dry_run=resolved_dry_run,
    )
    typer.echo(f"total={len(results)} skipped={sum(item.skipped for item in results)}")


@run_app.command("starsolo")
def run_starsolo_command(
    manifest: Path | None = typer.Option(None, "--manifest", help="experiment 级 STARsolo manifest TSV/TOML"),
    fastq_dir: Path | None = typer.Option(None, "--fastq-dir", help="FASTQ 根目录"),
    chemistry: str | None = typer.Option(None, "--chemistry", help="10x chemistry: v2 或 v3"),
    genome_dir: Path | None = typer.Option(None, "--genome-dir", help="STAR index 目录"),
    whitelist: Path | None = typer.Option(None, "--whitelist", help="barcode whitelist"),
    out_dir: Path | None = typer.Option(None, "--out-dir", help="STARsolo 输出目录"),
    threads: int | None = typer.Option(None, "--threads", help="每个样本的 STAR 线程数"),
    jobs: int | None = typer.Option(None, "--jobs", help="并行样本数"),
    solo_feature: list[str] | None = typer.Option(None, "--solo-feature", help="STAR --soloFeatures，可重复传入"),
    out_sam_type: str | None = typer.Option(None, "--out-sam-type", help="STAR --outSAMtype"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    starsolo_config = loaded.get("starsolo", {})
    if not isinstance(starsolo_config, dict):
        starsolo_config = {}
    manifest_value = resolve_path(manifest, resolved_workdir) if manifest is not None else resolve_path(starsolo_config.get("manifest"), resolved_workdir)
    resolved_manifest = manifest_value
    resolved_fastq_dir = _resolve_setting_path(loaded, "starsolo", "fastq_dir", fastq_dir, Path("fastq"), resolved_workdir) if resolved_manifest is None else (resolve_path(fastq_dir, resolved_workdir) if fastq_dir is not None else None)
    resolved_out_dir = _resolve_setting_path(loaded, "starsolo", "out_dir", out_dir, Path("results/starsolo"), resolved_workdir)
    resolved_chemistry = None if resolved_manifest is not None else str(get_setting(loaded, "starsolo", "chemistry", chemistry, required=True))
    resolved_threads = int(get_setting(loaded, "starsolo", "threads", threads, 8))
    resolved_jobs = int(get_setting(loaded, "starsolo", "jobs", jobs, 1))
    resolved_features = _resolve_solo_features(starsolo_config, solo_feature)
    resolved_out_sam_type = str(get_setting(loaded, "starsolo", "out_sam_type", out_sam_type, "None"))

    references = loaded.get("references", {})
    if not isinstance(references, dict):
        references = {}
    resolved_genome_dir = resolve_path(genome_dir, resolved_workdir) if genome_dir is not None else resolve_path(references.get("genome_dir", ""), resolved_workdir)
    if not str(resolved_genome_dir):
        raise SCUError("缺少 genome_dir")

    whitelist_map: dict[str, Path] = {}
    if whitelist is not None:
        resolved_whitelist = resolve_path(whitelist, resolved_workdir)
        if resolved_whitelist is None:
            raise SCUError("缺少 whitelist")
        whitelist_map["v2"] = resolved_whitelist
        whitelist_map["v3"] = resolved_whitelist
    else:
        for chemistry_key in ("v2", "v3"):
            whitelist_key = f"whitelist_{chemistry_key}"
            whitelist_value = references.get(whitelist_key, "")
            if whitelist_value:
                resolved_whitelist = resolve_path(whitelist_value, resolved_workdir)
                if resolved_whitelist is not None:
                    whitelist_map[chemistry_key] = resolved_whitelist
        if resolved_manifest is None:
            if resolved_chemistry is None or resolved_chemistry not in whitelist_map:
                raise SCUError(f"缺少 whitelist_{resolved_chemistry}")
        elif not whitelist_map:
            raise SCUError("manifest 模式缺少 whitelist_v2/whitelist_v3，或显式 --whitelist")

    results = run_starsolo(
        out_dir=resolved_out_dir,
        log_dir=resolved_workdir / "logs" / "starsolo",
        genome_dir=resolved_genome_dir,
        whitelist_map=whitelist_map,
        threads=resolved_threads,
        jobs=resolved_jobs,
        solo_features=resolved_features,
        out_sam_type=resolved_out_sam_type,
        dry_run=resolved_dry_run,
        manifest_path=resolved_manifest,
        manifest_base_dir=resolved_workdir,
        fastq_dir=resolved_fastq_dir,
        chemistry=resolved_chemistry,
    )
    typer.echo(f"total={len(results)} skipped={sum(item.skipped for item in results)}")


@run_app.command("cellranger")
def run_cellranger_command(
    manifest: Path | None = typer.Option(None, "--manifest", help="experiment 级 quant manifest TSV/TOML"),
    transcriptome: Path | None = typer.Option(None, "--transcriptome", help="cellranger transcriptome"),
    out_dir: Path | None = typer.Option(None, "--out-dir", help="cellranger 输出目录"),
    jobs: int | None = typer.Option(None, "--jobs", help="并行样本数"),
    localcores: int | None = typer.Option(None, "--localcores", help="cellranger --localcores"),
    localmem: int | None = typer.Option(None, "--localmem", help="cellranger --localmem"),
    create_bam: bool | None = typer.Option(None, "--create-bam/--no-create-bam", help="是否生成 BAM"),
    chemistry: str | None = typer.Option(None, "--chemistry", help="cellranger chemistry，默认 auto"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    cellranger_config = loaded.get("cellranger", {})
    if not isinstance(cellranger_config, dict):
        cellranger_config = {}
    resolved_manifest = _resolve_manifest_path(cellranger_config, manifest, resolved_workdir)
    references = loaded.get("references", {})
    if not isinstance(references, dict):
        references = {}
    resolved_transcriptome = resolve_path(transcriptome, resolved_workdir) if transcriptome is not None else resolve_path(references.get("transcriptome", ""), resolved_workdir)
    if resolved_transcriptome is None:
        raise SCUError("缺少 transcriptome")
    resolved_out_dir = _resolve_setting_path(loaded, "cellranger", "out_dir", out_dir, Path("results/cellranger"), resolved_workdir)
    resolved_jobs = int(get_setting(loaded, "cellranger", "jobs", jobs, 1))
    resolved_localcores = int(get_setting(loaded, "cellranger", "localcores", localcores, 8))
    resolved_localmem = int(get_setting(loaded, "cellranger", "localmem", localmem, 32))
    resolved_create_bam = bool(get_setting(loaded, "cellranger", "create_bam", create_bam, True))
    resolved_chemistry = get_setting(loaded, "cellranger", "chemistry", chemistry, None)
    results = run_cellranger(
        manifest_path=resolved_manifest,
        manifest_base_dir=resolved_workdir,
        transcriptome=resolved_transcriptome,
        out_dir=resolved_out_dir,
        staging_root=resolved_workdir / "staging" / "cellranger",
        log_dir=resolved_workdir / "logs" / "cellranger",
        jobs=resolved_jobs,
        localcores=resolved_localcores,
        localmem=resolved_localmem,
        create_bam=resolved_create_bam,
        chemistry_override=resolved_chemistry,
        dry_run=resolved_dry_run,
    )
    typer.echo(f"total={len(results)} skipped={sum(item.skipped for item in results)}")


@run_app.command("kb")
def run_kb_command(
    manifest: Path | None = typer.Option(None, "--manifest", help="experiment 级 quant manifest TSV/TOML"),
    index: Path | None = typer.Option(None, "--index", help="kb index.idx"),
    t2g: Path | None = typer.Option(None, "--t2g", help="kb t2g.txt"),
    out_dir: Path | None = typer.Option(None, "--out-dir", help="kb 输出目录"),
    threads: int | None = typer.Option(None, "--threads", help="kb 线程数"),
    jobs: int | None = typer.Option(None, "--jobs", help="并行样本数"),
    memory: str | None = typer.Option(None, "--memory", help="kb -m 内存"),
    technology: str | None = typer.Option(None, "--technology", help="kb technology，例如 10xv2/10xv3"),
    kb_binary: Path | None = typer.Option(None, "--kb-binary", help="kb 二进制路径"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    kb_config = loaded.get("kb", {})
    if not isinstance(kb_config, dict):
        kb_config = {}
    resolved_manifest = _resolve_manifest_path(kb_config, manifest, resolved_workdir)
    resolved_index = _resolve_setting_path(loaded, "kb", "index", index, None, resolved_workdir, required=True)
    resolved_t2g = _resolve_setting_path(loaded, "kb", "t2g", t2g, None, resolved_workdir, required=True)
    resolved_out_dir = _resolve_setting_path(loaded, "kb", "out_dir", out_dir, Path("results/kb"), resolved_workdir)
    resolved_threads = int(get_setting(loaded, "kb", "threads", threads, 8))
    resolved_jobs = int(get_setting(loaded, "kb", "jobs", jobs, 1))
    resolved_memory = str(get_setting(loaded, "kb", "memory", memory, "48G"))
    resolved_technology = get_setting(loaded, "kb", "technology", technology, None)
    resolved_binary = _resolve_kb_binary(kb_config, kb_binary, resolved_workdir, resolved_dry_run)
    results = run_kb(
        manifest_path=resolved_manifest,
        manifest_base_dir=resolved_workdir,
        kb_binary=resolved_binary,
        index=resolved_index,
        t2g=resolved_t2g,
        out_dir=resolved_out_dir,
        log_dir=resolved_workdir / "logs" / "kb",
        tmp_root=resolved_workdir / "tmp" / "kb",
        threads=resolved_threads,
        jobs=resolved_jobs,
        memory=resolved_memory,
        technology_override=resolved_technology,
        dry_run=resolved_dry_run,
    )
    typer.echo(f"total={len(results)} skipped={sum(item.skipped for item in results)}")


@run_app.command("prepare-starsolo-manifest")
def prepare_starsolo_manifest_command(
    metadata: Path | None = typer.Option(None, "--metadata", help="标准化 metadata TSV"),
    fastq_dir: Path | None = typer.Option(None, "--fastq-dir", help="FASTQ 根目录"),
    out: Path | None = typer.Option(None, "--out", help="输出 manifest TSV"),
    config: Path | None = typer.Option(None, "--config", help="TOML 配置"),
    workdir: Path | None = typer.Option(None, "--workdir", help="工作目录"),
    dry_run: bool | None = typer.Option(None, "--dry-run", help="仅打印计划"),
    log_level: str | None = typer.Option(None, "--log-level", help="日志级别"),
) -> None:
    loaded, resolved_workdir, resolved_dry_run = _init_runtime(config, workdir, dry_run, log_level)
    metadata_path = _resolve_setting_path(loaded, "download", "metadata", metadata, Path("metadata/runs.tsv"), resolved_workdir, required=True)
    resolved_fastq_dir = _resolve_setting_path(loaded, "starsolo", "fastq_dir", fastq_dir, Path("fastq"), resolved_workdir)
    out_path = resolve_path(out, resolved_workdir) if out is not None else (resolved_workdir / "metadata" / "starsolo_manifest.tsv")
    if resolved_dry_run:
        typer.echo(str(out_path))
        return
    prepared = prepare_starsolo_manifest(metadata_path, resolved_fastq_dir, out_path, resolved_workdir)
    typer.echo(str(prepared))


def main() -> None:
    try:
        app()
    except SCUError as exc:
        typer.secho(str(exc), err=True, fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    main()
