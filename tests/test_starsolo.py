from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from scu.config import SCUError
from scu.fastq_inspector import profile_fastq
from scu.starsolo_ops import load_starsolo_manifest, prepare_starsolo_manifest, run_starsolo
from scu.tsv import read_tsv


class Completed:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _write_fastq(path: Path, read_length: int, reads: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if path.suffix == ".gz" else open
    mode = "wt"
    with opener(path, mode, encoding="utf-8") as handle:
        for idx in range(reads):
            seq = "A" * read_length
            handle.write(f"@r{idx}\n{seq}\n+\n{'I' * read_length}\n")


def test_profile_fastq_infers_role_and_chemistry(tmp_path: Path) -> None:
    barcode = tmp_path / "barcode.fastq.gz"
    cdna = tmp_path / "cdna.fastq"
    _write_fastq(barcode, 28)
    _write_fastq(cdna, 91)

    barcode_profile = profile_fastq(barcode)
    cdna_profile = profile_fastq(cdna)

    assert barcode_profile.role == "barcode_umi"
    assert barcode_profile.chemistry == "v3"
    assert cdna_profile.role == "cdna"
    assert cdna_profile.chemistry is None


def test_prepare_starsolo_manifest_groups_runs(tmp_path: Path) -> None:
    metadata = tmp_path / "runs.tsv"
    metadata.write_text(
        "\t".join(["run_accession", "experiment_accession", "sample_alias"]) + "\n"
        + "\t".join(["SRR1", "SRX1", "alias1"]) + "\n"
        + "\t".join(["SRR2", "SRX1", "alias1"]) + "\n",
        encoding="utf-8",
    )
    _write_fastq(tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq.gz", 28)
    _write_fastq(tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq.gz", 90)
    _write_fastq(tmp_path / "fastq" / "SRR2" / "SRR2_barcode.fastq.gz", 28)
    _write_fastq(tmp_path / "fastq" / "SRR2" / "SRR2_cdna.fastq.gz", 95)

    manifest_path = prepare_starsolo_manifest(metadata, tmp_path / "fastq", tmp_path / "manifest.tsv", tmp_path)
    fieldnames, rows = read_tsv(manifest_path)

    assert "status" in fieldnames
    assert len(rows) == 1
    assert rows[0]["experiment_accession"] == "SRX1"
    assert rows[0]["chemistry"] == "v3"
    assert rows[0]["status"] == "ready"
    assert rows[0]["run_accessions"] == "SRR1;SRR2"
    assert len(rows[0]["cdna_files"].split(";")) == 2
    assert len(rows[0]["barcode_umi_files"].split(";")) == 2


def test_run_starsolo_manifest_builds_virtual_merge_command(tmp_path: Path, monkeypatch) -> None:
    manifest = tmp_path / "manifest.tsv"
    cdna1 = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq.gz"
    cdna2 = tmp_path / "fastq" / "SRR2" / "SRR2_cdna.fastq.gz"
    barcode1 = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq.gz"
    barcode2 = tmp_path / "fastq" / "SRR2" / "SRR2_barcode.fastq.gz"
    _write_fastq(cdna1, 90)
    _write_fastq(cdna2, 88)
    _write_fastq(barcode1, 28)
    _write_fastq(barcode2, 28)
    manifest.write_text(
        "\t".join(["experiment_accession", "sample_id", "cdna_files", "barcode_umi_files", "chemistry"]) + "\n"
        + "\t".join(
            [
                "SRX1",
                "sample1",
                f"{cdna1.relative_to(tmp_path)};{cdna2.relative_to(tmp_path)}",
                f"{barcode1.relative_to(tmp_path)};{barcode2.relative_to(tmp_path)}",
                "v3",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    seen: list[list[str]] = []

    def fake_run(command, log_path=None, dry_run=False, env=None):
        seen.append(command)
        return Completed(0)

    monkeypatch.setattr("scu.starsolo_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.starsolo_ops.run_command", fake_run)

    results = run_starsolo(
        out_dir=tmp_path / "results",
        log_dir=tmp_path / "logs",
        genome_dir=tmp_path / "ref",
        whitelist_map={"v2": tmp_path / "wl-v2.txt", "v3": tmp_path / "wl-v3.txt"},
        threads=8,
        jobs=1,
        solo_features=["Gene"],
        out_sam_type="None",
        dry_run=False,
        manifest_path=manifest,
        manifest_base_dir=tmp_path,
        fastq_dir=None,
        chemistry=None,
    )

    assert len(results) == 1
    assert results[0].sample_id == "sample1"
    assert results[0].chemistry == "v3"
    assert "--readFilesCommand" in seen[0]
    assert any("," in token and "cdna" in token for token in seen[0])
    assert any("," in token and "barcode" in token for token in seen[0])


def test_run_starsolo_manifest_fails_on_chemistry_conflict(tmp_path: Path, monkeypatch) -> None:
    manifest = tmp_path / "manifest.tsv"
    cdna = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq"
    barcode = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq"
    _write_fastq(cdna, 90)
    _write_fastq(barcode, 28)
    manifest.write_text(
        "\t".join(["experiment_accession", "sample_id", "cdna_files", "barcode_umi_files", "chemistry"]) + "\n"
        + "\t".join(["SRX1", "sample1", str(cdna.relative_to(tmp_path)), str(barcode.relative_to(tmp_path)), "v2"])
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr("scu.starsolo_ops.ensure_tool", lambda name, dry_run: None)

    with pytest.raises(SCUError):
        run_starsolo(
            out_dir=tmp_path / "results",
            log_dir=tmp_path / "logs",
            genome_dir=tmp_path / "ref",
            whitelist_map={"v2": tmp_path / "wl-v2.txt", "v3": tmp_path / "wl-v3.txt"},
            threads=8,
            jobs=1,
            solo_features=["Gene"],
            out_sam_type="None",
            dry_run=False,
            manifest_path=manifest,
            manifest_base_dir=tmp_path,
            fastq_dir=None,
            chemistry=None,
        )


def test_load_starsolo_manifest_rejects_needs_review(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.tsv"
    cdna = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq"
    barcode = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq"
    _write_fastq(cdna, 90)
    _write_fastq(barcode, 28)
    manifest.write_text(
        "\t".join(
            [
                "experiment_accession",
                "sample_id",
                "cdna_files",
                "barcode_umi_files",
                "chemistry",
                "status",
                "notes",
            ]
        )
        + "\n"
        + "\t".join(
            [
                "SRX1",
                "sample1",
                str(cdna.relative_to(tmp_path)),
                str(barcode.relative_to(tmp_path)),
                "v3",
                "needs_review",
                "chemistry_conflict=v2,v3",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(SCUError):
        load_starsolo_manifest(manifest, tmp_path)


def test_load_starsolo_manifest_supports_toml(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.toml"
    cdna = tmp_path / "fastq" / "SRR1" / "SRR1_cdna.fastq"
    barcode = tmp_path / "fastq" / "SRR1" / "SRR1_barcode.fastq"
    _write_fastq(cdna, 90)
    _write_fastq(barcode, 28)
    manifest.write_text(
        "[[experiments]]\n"
        'experiment_accession = "SRX1"\n'
        'sample_id = "sample1"\n'
        'chemistry = "v3"\n'
        'status = "ready"\n'
        'cdna_files = ["fastq/SRR1/SRR1_cdna.fastq"]\n'
        'barcode_umi_files = ["fastq/SRR1/SRR1_barcode.fastq"]\n',
        encoding="utf-8",
    )

    inputs = load_starsolo_manifest(manifest, tmp_path)

    assert len(inputs) == 1
    assert inputs[0].experiment_accession == "SRX1"
    assert inputs[0].chemistry == "v3"
    assert inputs[0].status == "ready"


def test_run_starsolo_legacy_mode_kept(tmp_path: Path, monkeypatch) -> None:
    sample_dir = tmp_path / "fastq" / "sample1"
    _write_fastq(sample_dir / "sample1_4.fastq.gz", 90)
    _write_fastq(sample_dir / "sample1_3.fastq.gz", 28)
    monkeypatch.setattr("scu.starsolo_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.starsolo_ops.run_command", lambda command, log_path=None, dry_run=False, env=None: Completed(0))

    results = run_starsolo(
        out_dir=tmp_path / "results",
        log_dir=tmp_path / "logs",
        genome_dir=tmp_path / "ref",
        whitelist_map={"v2": tmp_path / "wl-v2.txt", "v3": tmp_path / "wl-v3.txt"},
        threads=4,
        jobs=1,
        solo_features=["Gene"],
        out_sam_type="None",
        dry_run=False,
        manifest_path=None,
        manifest_base_dir=tmp_path,
        fastq_dir=tmp_path / "fastq",
        chemistry="v3",
    )

    assert len(results) == 1
