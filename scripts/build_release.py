from __future__ import annotations

import argparse
import importlib.metadata
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib


REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_project_metadata() -> tuple[str, str]:
    with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    project = data["project"]
    return str(project["name"]), str(project["version"])


def _run(command: list[str], cwd: Path | None = None) -> None:
    completed = subprocess.run(command, cwd=cwd, check=False, text=True)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def _write_wrapper(path: Path) -> None:
    path.write_text(
        """#!/bin/sh
set -eu

SOURCE="$0"
while [ -L "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  LINK="$(readlink "$SOURCE")"
  case "$LINK" in
    /*) SOURCE="$LINK" ;;
    *) SOURCE="$DIR/$LINK" ;;
  esac
done

HERE="$(cd -P "$(dirname "$SOURCE")" && pwd)"
PYTHON_BIN="$HERE/../libexec/venv/bin/python"
exec "$PYTHON_BIN" -c 'import sys; from scu.cli import main; sys.argv[0] = "scu"; raise SystemExit(main())' "$@"
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


def _distribution_roots(distribution: importlib.metadata.Distribution) -> list[str]:
    top_level = distribution.read_text("top_level.txt") or ""
    roots = [line.strip() for line in top_level.splitlines() if line.strip()]
    if roots:
        return roots

    record = distribution.read_text("RECORD") or ""
    found: set[str] = set()
    for line in record.splitlines():
        path = line.split(",", 1)[0].strip()
        if not path or path.startswith(".."):
            continue
        name = path.split("/", 1)[0]
        if name.endswith(".dist-info") or name.endswith(".data"):
            continue
        found.add(name)
    return sorted(found)


def _copy_distribution(dist_name: str, target_site_packages: Path) -> None:
    distribution = importlib.metadata.distribution(dist_name)
    roots = _distribution_roots(distribution)
    if not roots:
        raise SystemExit(f"无法解析依赖安装根路径: {dist_name}")
    for item in roots:
        source = Path(distribution.locate_file(item))
        if not source.exists():
            raise SystemExit(f"依赖文件不存在: {dist_name} -> {source}")
        destination = target_site_packages / source.name
        if destination.exists():
            continue
        if source.is_dir():
            shutil.copytree(source, destination)
        elif source.is_file():
            shutil.copy2(source, destination)
        else:
            raise SystemExit(f"不支持的依赖路径类型: {source}")
    dist_info = Path(distribution._path)  # type: ignore[attr-defined]
    destination = target_site_packages / dist_info.name
    if not destination.exists():
        shutil.copytree(dist_info, destination)


def build_release(output_dir: Path) -> Path:
    _package_name, version = _load_project_metadata()
    release_name = f"scu-{version}-linux-x86_64"
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="scu-release-") as tmp_dir_name:
        tmp_dir = Path(tmp_dir_name)
        wheel_dir = tmp_dir / "wheelhouse"
        wheel_dir.mkdir()
        _run(
            [sys.executable, "-m", "pip", "wheel", ".", "--wheel-dir", str(wheel_dir), "--no-deps", "--no-build-isolation"],
            cwd=REPO_ROOT,
        )

        wheels = sorted(wheel_dir.glob("*.whl"))
        if not wheels:
            raise SystemExit("未生成 wheel 文件")
        wheel_path = wheels[0]

        release_root = tmp_dir / release_name
        bin_dir = release_root / "bin"
        share_dir = release_root / "share" / "examples"
        venv_dir = release_root / "libexec" / "venv"
        bin_dir.mkdir(parents=True)
        share_dir.mkdir(parents=True)
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)

        python_bin = venv_dir / "bin" / "python"
        _run([str(python_bin), "-m", "pip", "install", "--no-deps", str(wheel_path)])
        target_site_packages = next((venv_dir / "lib").glob("python*/site-packages"))
        for dependency in [
            "typer",
            "click",
            "shellingham",
            "rich",
            "markdown-it-py",
            "mdurl",
            "pygments",
            "typing_extensions",
        ]:
            _copy_distribution(dependency, target_site_packages)

        _write_wrapper(bin_dir / "scu")
        shutil.copy2(REPO_ROOT / "README.md", release_root / "README.md")
        shutil.copy2(REPO_ROOT / "examples" / "config.example.toml", share_dir / "config.example.toml")
        install_script = release_root / "install.sh"
        install_script.write_text(
            """#!/bin/sh
set -eu
TARGET_DIR="${1:-$HOME/.local/opt/scu}"
mkdir -p "$TARGET_DIR"
SCRIPT_DIR="$(cd -P "$(dirname "$0")" && pwd)"
cp -a "$SCRIPT_DIR"/. "$TARGET_DIR"/
printf 'Installed to %s\\n' "$TARGET_DIR"
printf 'Add to PATH: export PATH="%s/bin:$PATH"\\n' "$TARGET_DIR"
""",
            encoding="utf-8",
        )
        install_script.chmod(0o755)

        archive_path = output_dir / f"{release_name}.tar.gz"
        with tarfile.open(archive_path, "w:gz") as handle:
            handle.add(release_root, arcname=release_name)
        return archive_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build scu release tarball")
    parser.add_argument("--output-dir", default="dist", help="Output directory for release archives")
    args = parser.parse_args()
    archive = build_release((REPO_ROOT / args.output_dir).resolve())
    print(archive)


if __name__ == "__main__":
    main()
