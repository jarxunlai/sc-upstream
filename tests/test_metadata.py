from pathlib import Path

from scu.metadata_ops import normalize_metadata


def test_normalize_metadata_requires_run_accession(tmp_path: Path) -> None:
    input_path = tmp_path / "bad.tsv"
    input_path.write_text("sample_accession\nSAM1\n", encoding="utf-8")
    output_path = tmp_path / "out.tsv"
    try:
        normalize_metadata(input_path, output_path)
    except RuntimeError as exc:
        assert "run_accession" in str(exc)
    else:
        raise AssertionError("expected normalize_metadata to fail")


def test_normalize_metadata_preserves_extra_columns(tmp_path: Path) -> None:
    input_path = tmp_path / "in.tsv"
    input_path.write_text(
        "run_accession\tsample_accession\tlibrary_layout\textra\nSRR1\tSAM1\tPAIRED\tX\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "out.tsv"
    normalize_metadata(input_path, output_path)
    content = output_path.read_text(encoding="utf-8")
    assert "run_accession" in content
    assert "extra" in content
