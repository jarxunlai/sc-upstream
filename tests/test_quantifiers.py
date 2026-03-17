from __future__ import annotations

import gzip
from pathlib import Path

from scu.cellranger_ops import run_cellranger
from scu.kb_ops import run_kb


class Completed:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _write_fastq(path: Path, read_length: int, reads: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "wt", encoding="utf-8") as handle:
        for idx in range(reads):
            seq = "A" * read_length
            handle.write(f"@r{idx}\n{seq}\n+\n{'I' * read_length}\n")


def test_run_cellranger_builds_staging_and_command(tmp_path: Path, monkeypatch) -> None:
    manifest = tmp_path / "manifest.tsv"
    cdna = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq.gz"
    barcode = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq.gz"
    _write_fastq(cdna, 90)
    _write_fastq(barcode, 28)
    manifest.write_text(
        "\t".join(
            ["experiment_accession", "sample_id", "cdna_files", "barcode_umi_files", "chemistry", "cellranger_sample", "status"]
        )
        + "\n"
        + "\t".join(["SRX1", "sample1", str(cdna.relative_to(tmp_path)), str(barcode.relative_to(tmp_path)), "v3", "sampleA", "ready"])
        + "\n",
        encoding="utf-8",
    )
    seen: list[list[str]] = []

    monkeypatch.setattr("scu.cellranger_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.cellranger_ops.run_command", lambda command, log_path=None, dry_run=False, env=None: seen.append(command) or Completed(0))

    results = run_cellranger(
        manifest_path=manifest,
        manifest_base_dir=tmp_path,
        transcriptome=tmp_path / "ref",
        out_dir=tmp_path / "outs",
        staging_root=tmp_path / "staging",
        log_dir=tmp_path / "logs",
        jobs=1,
        localcores=8,
        localmem=32,
        create_bam=False,
        chemistry_override=None,
        dry_run=False,
    )

    assert len(results) == 1
    assert "--sample" in seen[0]
    stage_dir = tmp_path / "staging" / "SRX1"
    assert any(path.name.endswith("_R1_001.fastq.gz") for path in stage_dir.iterdir())


def test_run_kb_builds_command_with_fixed_binary(tmp_path: Path, monkeypatch) -> None:
    manifest = tmp_path / "manifest.tsv"
    cdna = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq.gz"
    barcode = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq.gz"
    _write_fastq(cdna, 90)
    _write_fastq(barcode, 28)
    manifest.write_text(
        "\t".join(["experiment_accession", "sample_id", "cdna_files", "barcode_umi_files", "chemistry", "status"])
        + "\n"
        + "\t".join(["SRX1", "sample1", str(cdna.relative_to(tmp_path)), str(barcode.relative_to(tmp_path)), "v3", "ready"])
        + "\n",
        encoding="utf-8",
    )
    seen: list[list[str]] = []
    kb_bin = tmp_path / "kb"
    kb_bin.write_text("", encoding="utf-8")
    kb_bin.chmod(0o755)

    monkeypatch.setattr("scu.kb_ops.run_command", lambda command, log_path=None, dry_run=False, env=None: seen.append(command) or Completed(0))

    results = run_kb(
        manifest_path=manifest,
        manifest_base_dir=tmp_path,
        kb_binary=kb_bin,
        index=tmp_path / "index.idx",
        t2g=tmp_path / "t2g.txt",
        out_dir=tmp_path / "outs",
        log_dir=tmp_path / "logs",
        tmp_root=tmp_path / "tmp",
        threads=8,
        jobs=1,
        memory="48G",
        technology_override=None,
        dry_run=False,
    )

    assert len(results) == 1
    assert seen[0][0] == str(kb_bin)
    assert "10xv3" in seen[0]
