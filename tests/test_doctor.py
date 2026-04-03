from __future__ import annotations

from typer.testing import CliRunner

from scu.cli import app


def test_doctor_reports_missing_required_tools(monkeypatch) -> None:
    runner = CliRunner()

    def fake_find_tool(name: str) -> str | None:
        return {"gzip": "/usr/bin/gzip"}.get(name)

    monkeypatch.setattr("scu.cli.find_tool", fake_find_tool)
    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "[missing] prefetch" in result.stdout
    assert "[missing] fasterq-dump" in result.stdout
    assert "[missing] STAR" in result.stdout
    assert "[missing] cellranger" in result.stdout
    assert "[missing] kb" in result.stdout
    assert "[ok] gzip: /usr/bin/gzip" in result.stdout


def test_doctor_succeeds_when_required_tools_exist(monkeypatch) -> None:
    runner = CliRunner()

    def fake_find_tool(name: str) -> str | None:
        return f"/usr/bin/{name}"

    monkeypatch.setattr("scu.cli.find_tool", fake_find_tool)
    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "[ok] prefetch: /usr/bin/prefetch" in result.stdout
    assert "[ok] kb: /usr/bin/kb" in result.stdout
