"""Run real desktop and CLI binaries in a clean project without a model."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from freeze import PROJECT


def verify(folder: Path):
    if sys.platform == "darwin":
        gui = folder / "Contents/MacOS/Coder"
        cli = [gui, "--cli"]
    elif os.name == "nt":
        gui, cli = folder / "Coder.exe", [folder / "coder-cli.exe"]
    else:
        gui, cli = folder / "Coder", [folder / "coder-cli"]
    for item in folder.rglob("*"):
        if item.suffix.lower() in {".js", ".mjs", ".cjs", ".html", ".htm", ".css", ".jar", ".java"}:
            raise RuntimeError(f"Unexpected web or Java file: {item}")
        if "webengine" in item.name.casefold():
            raise RuntimeError(f"Unexpected browser runtime: {item}")

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        project = root / "项目 example"
        project.mkdir()
        (project / "示例.py").write_text("print(1)\n", encoding="utf-8")
        env = {
            k: v for k, v in os.environ.items() if not k.startswith(("CODER_", "PYTHON", "VIRTUAL_ENV"))
        }
        env.update(CODER_HOME=str(root / "settings"), PYTHONUTF8="1")
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

        def check(command):
            print("Checking", command, flush=True)
            result = subprocess.run(
                command, cwd=project, env=env, timeout=90, stdout=subprocess.PIPE, check=True
            )
            return result.stdout

        check([gui, "--self-test"])
        if check([*cli, "--version"]).strip() != PROJECT["version"].encode():
            raise RuntimeError("Wrong CLI version")
        if "示例.py" not in check([*cli, "ls"]).decode("utf-8"):
            raise RuntimeError("Cannot browse a project")
        if "Python" not in check([*cli, "stats"]).decode("utf-8"):
            raise RuntimeError("Missing recursive source inventory")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
