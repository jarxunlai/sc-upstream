from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from scu.cli import app


def test_doctor_reports_missing_required_tools(monkeypatch) -> None:
    runner = CliRunner()

    def fake_find_tool(name: str) -> str | None:
        return {"gzip": "/usr/bin/gzip"}.get(name)

    monkeypatch.setattr("scu.cli.find_tool", fake_find_tool)
    monkeypatch.setattr("scu.cli.KB_BINARY", Path("/missing/kb"))
    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "[missing] prefetch" in result.stdout
    assert "[missing] fasterq-dump" in result.stdout
    assert "[missing] STAR" in result.stdout
    assert "[missing] cellranger" in result.stdout
    assert "[ok] gzip: /usr/bin/gzip" in result.stdout


def test_doctor_succeeds_when_required_tools_exist(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()

    def fake_find_tool(name: str) -> str | None:
        return f"/usr/bin/{name}"

    kb_bin = tmp_path / "kb"
    kb_bin.write_text("", encoding="utf-8")
    monkeypatch.setattr("scu.cli.find_tool", fake_find_tool)
    monkeypatch.setattr("scu.cli.KB_BINARY", kb_bin)
    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "[ok] prefetch: /usr/bin/prefetch" in result.stdout
    assert f"[ok] kb: {kb_bin}" in result.stdout
