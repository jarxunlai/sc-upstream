from pathlib import Path

from scu.download_ops import _extract_error, download_sra


class Completed:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_download_retries_and_reports(tmp_path: Path, monkeypatch) -> None:
    metadata = tmp_path / "runs.tsv"
    metadata.write_text("run_accession\nSRR1\n", encoding="utf-8")
    calls = {"count": 0}

    def fake_run(command, log_path=None, dry_run=False, env=None):
        calls["count"] += 1
        if calls["count"] < 3:
            return Completed(3, stderr="prefetch failed")
        return Completed(0)

    monkeypatch.setattr("scu.download_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.download_ops.run_command", fake_run)

    results = download_sra(
        metadata_path=metadata,
        out_dir=tmp_path / "sra",
        log_dir=tmp_path / "logs",
        report_path=tmp_path / "reports" / "download_failures.tsv",
        jobs=1,
        retries=3,
        max_size="100G",
        proxy=None,
        dry_run=False,
    )
    assert len(results) == 1
    assert results[0].success is True
    assert results[0].skipped is False
    assert calls["count"] == 3


def test_download_skips_existing_sra(tmp_path: Path, monkeypatch) -> None:
    metadata = tmp_path / "runs.tsv"
    metadata.write_text("run_accession\nSRR1\n", encoding="utf-8")
    out_dir = tmp_path / "sra"
    existing = out_dir / "SRR1"
    existing.mkdir(parents=True)
    (existing / "SRR1.sra").write_text("", encoding="utf-8")
    calls = {"count": 0}

    def fake_run(command, log_path=None, dry_run=False, env=None):
        calls["count"] += 1
        return Completed(0)

    monkeypatch.setattr("scu.download_ops.ensure_tool", lambda name, dry_run: None)
    monkeypatch.setattr("scu.download_ops.run_command", fake_run)

    results = download_sra(
        metadata_path=metadata,
        out_dir=out_dir,
        log_dir=tmp_path / "logs",
        report_path=tmp_path / "reports" / "download_failures.tsv",
        jobs=1,
        retries=3,
        max_size="100G",
        proxy=None,
        dry_run=False,
    )
    assert len(results) == 1
    assert results[0].success is True
    assert results[0].skipped is True
    assert results[0].attempts == 0
    assert calls["count"] == 0


def test_extract_error_ignores_prefetch_preference_line() -> None:
    stderr = "\n".join(
        [
            "2026-03-19T07:51:30 prefetch.3.0.7: failed to resolve accession",
            "2026-03-19T07:51:32 prefetch.3.0.7: Current preference is set to retrieve SRA Normalized Format files with full base quality scores.",
        ]
    )

    assert _extract_error(stderr, "") == "2026-03-19T07:51:30 prefetch.3.0.7: failed to resolve accession"
