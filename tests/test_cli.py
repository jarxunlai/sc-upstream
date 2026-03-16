from pathlib import Path
import gzip

from typer.testing import CliRunner

from scu.cli import app


def _write_fastq(path: Path, read_length: int) -> None:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "wt", encoding="utf-8") as handle:
        handle.write(f"@r1\n{'A' * read_length}\n+\n{'I' * read_length}\n")


def test_convert_command_skips_existing_fastq(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    sra_dir = tmp_path / "sra"
    sra_dir.mkdir()
    (sra_dir / "SRR1.sra").write_text("", encoding="utf-8")
    fastq_dir = tmp_path / "fastq" / "SRR1"
    fastq_dir.mkdir(parents=True)
    (fastq_dir / "SRR1_1.fastq").write_text("", encoding="utf-8")
    (fastq_dir / "SRR1_2.fastq").write_text("", encoding="utf-8")

    monkeypatch.setattr("scu.convert_ops.ensure_tool", lambda name, dry_run: None)
    result = runner.invoke(app, ["convert", "fasterq", "--sra-dir", str(sra_dir), "--fastq-dir", str(tmp_path / "fastq")])
    assert result.exit_code == 0
    assert "skipped=1" in result.stdout


def test_starsolo_dry_run_builds_command(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    sample_dir = tmp_path / "fastq" / "sample1"
    sample_dir.mkdir(parents=True)
    _write_fastq(sample_dir / "sample1_4.fastq.gz", 90)
    _write_fastq(sample_dir / "sample1_3.fastq.gz", 28)

    monkeypatch.setattr("scu.starsolo_ops.ensure_tool", lambda name, dry_run: None)
    result = runner.invoke(
        app,
        [
            "run",
            "starsolo",
            "--fastq-dir",
            str(tmp_path / "fastq"),
            "--chemistry",
            "v3",
            "--genome-dir",
            str(tmp_path / "ref"),
            "--whitelist",
            str(tmp_path / "wl.txt"),
            "--dry-run",
        ],
    )
    assert result.exit_code == 0
    assert "total=1" in result.stdout


def test_starsolo_cli_expands_multiple_solo_features(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    sample_dir = tmp_path / "fastq" / "sample1"
    sample_dir.mkdir(parents=True)
    _write_fastq(sample_dir / "sample1_4.fastq.gz", 90)
    _write_fastq(sample_dir / "sample1_3.fastq.gz", 28)
    seen: list[list[str]] = []

    def fake_run(command, log_path=None, dry_run=False, env=None):
        seen.append(command)
        return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr("scu.starsolo_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.starsolo_ops.run_command", fake_run)
    result = runner.invoke(
        app,
        [
            "run",
            "starsolo",
            "--fastq-dir",
            str(tmp_path / "fastq"),
            "--chemistry",
            "v3",
            "--genome-dir",
            str(tmp_path / "ref"),
            "--whitelist",
            str(tmp_path / "wl.txt"),
            "--solo-feature",
            "Gene",
            "--solo-feature",
            "Velocyto",
        ],
    )

    assert result.exit_code == 0
    features_index = seen[0].index("--soloFeatures")
    assert seen[0][features_index + 1 : features_index + 3] == ["Gene", "Velocyto"]


def test_prepare_manifest_resolves_config_paths_from_workdir(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    workspace = tmp_path / "workspace"
    (workspace / "metadata").mkdir(parents=True)
    (workspace / "fastq").mkdir(parents=True)
    config_path = config_dir / "pipeline.toml"
    config_path.write_text(
        "[runtime]\nworkdir = \"../workspace\"\n\n[download]\nmetadata = \"metadata/runs.tsv\"\n\n[starsolo]\nfastq_dir = \"fastq\"\n",
        encoding="utf-8",
    )
    seen: dict[str, Path] = {}

    def fake_prepare(metadata_path, fastq_dir, out_path, workdir):
        seen["metadata"] = metadata_path
        seen["fastq_dir"] = fastq_dir
        seen["out"] = out_path
        seen["workdir"] = workdir
        return out_path

    monkeypatch.setattr("scu.cli.prepare_starsolo_manifest", fake_prepare)
    result = runner.invoke(app, ["run", "prepare-starsolo-manifest", "--config", str(config_path)])

    assert result.exit_code == 0
    assert seen["workdir"] == workspace
    assert seen["metadata"] == workspace / "metadata" / "runs.tsv"
    assert seen["fastq_dir"] == workspace / "fastq"
    assert seen["out"] == workspace / "metadata" / "starsolo_manifest.tsv"
