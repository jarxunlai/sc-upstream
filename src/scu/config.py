from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib


class SCUError(RuntimeError):
    pass


def load_config(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    if not path.exists():
        raise SCUError(f"配置文件不存在: {path}")
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    if not isinstance(data, dict):
        raise SCUError("配置文件必须是 TOML 表结构")
    return data


def get_setting(
    config: dict[str, Any],
    section: str,
    key: str,
    cli_value: Any = None,
    default: Any = None,
    required: bool = False,
) -> Any:
    if cli_value is not None:
        return cli_value
    section_data = config.get(section, {})
    if isinstance(section_data, dict) and key in section_data:
        return section_data[key]
    if required and default is None:
        raise SCUError(f"缺少必需配置: [{section}].{key}")
    return default


def get_runtime(config: dict[str, Any], workdir: Path | None, dry_run: bool | None, log_level: str | None) -> tuple[Path, bool, str]:
    runtime = config.get("runtime", {})
    if not isinstance(runtime, dict):
        runtime = {}
    resolved_workdir = Path(workdir) if workdir is not None else Path(runtime.get("workdir", "."))
    resolved_dry_run = dry_run if dry_run is not None else bool(runtime.get("dry_run", False))
    resolved_log_level = log_level or str(runtime.get("log_level", "INFO"))
    return resolved_workdir, resolved_dry_run, resolved_log_level


def resolve_workdir(config: dict[str, Any], config_path: Path | None, workdir: Path | None) -> Path:
    if workdir is not None:
        return Path(workdir).resolve()
    runtime = config.get("runtime", {})
    if not isinstance(runtime, dict):
        runtime = {}
    configured = Path(runtime.get("workdir", "."))
    if configured.is_absolute():
        return configured.resolve()
    if config_path is not None:
        return (config_path.parent / configured).resolve()
    return configured.resolve()


def resolve_path(value: str | Path | None, workdir: Path) -> Path | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    path = Path(value)
    if path.is_absolute():
        return path
    return workdir / path
