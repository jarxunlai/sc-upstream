from pathlib import Path

from scu.config import get_setting, load_config, resolve_path, resolve_workdir


def test_load_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text("[download]\njobs = 3\n", encoding="utf-8")
    config = load_config(config_path)
    assert config["download"]["jobs"] == 3


def test_cli_value_overrides_config() -> None:
    config = {"download": {"jobs": 2}}
    assert get_setting(config, "download", "jobs", cli_value=4, default=1) == 4


def test_resolve_workdir_uses_config_location(tmp_path: Path) -> None:
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    config_path = config_dir / "pipeline.toml"
    config_path.write_text("[runtime]\nworkdir = \"../workspace\"\n", encoding="utf-8")
    config = load_config(config_path)

    resolved = resolve_workdir(config, config_path, None)

    assert resolved == tmp_path / "workspace"


def test_resolve_path_uses_workdir() -> None:
    workdir = Path("/tmp/project")

    assert resolve_path("fastq", workdir) == workdir / "fastq"
