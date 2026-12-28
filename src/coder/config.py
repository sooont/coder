"""User settings and assets. No configuration or hooks are loaded from an open project."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path


class CoderError(Exception):
    """A message suitable for displaying to the operator."""


class Cancelled(CoderError):
    def __init__(self):
        super().__init__("已取消。")


def require(ok, message: str) -> None:
    if not ok:
        raise CoderError(message)


def digest(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def home() -> Path:
    return (
        Path(os.environ.get("CODER_HOME") or Path.home() / ".local/share/coder").expanduser().absolute()
    )


def state() -> Path:
    folder = home() / "native"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, UnicodeError, ValueError) as exc:
        raise CoderError(f"无法读取 {path.name}，请检查设置。") from exc


def settings(native: bool = False) -> dict:
    data = read_json((state() if native else home()) / "settings.json", {})
    require(isinstance(data, dict), "Coder 设置格式异常。")
    return data


def save_settings(**updates) -> None:
    target = state() / "settings.json"
    data = settings(True) | updates
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".settings-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def source_root() -> Path | None:
    for raw in (
        os.environ.get("CODER_SOURCE"),
        settings(True).get("source"),
        Path(__file__).resolve().parents[2],
        settings().get("sourceRoot"),
    ):
        if not raw:
            continue
        path = Path(raw).expanduser()
        if (path / "src/coder/__main__.py").is_file() and (path / "pyproject.toml").is_file():
            return path.resolve()
    return None


def asset(name: str) -> Path:
    packaged = Path(__file__).parent / "resources" / name
    if packaged.is_file():
        return packaged
    # Editable installs and the source distribution share the original read-only helper.
    folder = {"reader.py": "lib", "coder.svg": "web", "coder.ico": "assets"}[name]
    return Path(__file__).resolve().parents[2] / folder / name


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_local(argv, *, payload=None, timeout=15, message="本机命令未能完成。") -> bytes:
    """Run a preconfigured helper with no shell and no inherited project directory."""
    try:
        result = subprocess.run(
            argv,
            input=payload,
            stdin=None if payload is not None else subprocess.DEVNULL,
            capture_output=True,
            cwd=state(),
            timeout=timeout,
            creationflags=NO_WINDOW,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        raise CoderError(message) from None
    require(result.returncode == 0, message)
    return result.stdout
