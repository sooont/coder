"""Run real desktop and CLI binaries in a clean project without a model."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from freeze import PROJECT


def verify_cli(cli, project, env):
    def invoke(*args, stdin=b""):
        print("Checking", [*cli, *args], flush=True)
        return subprocess.run(
            [*cli, *args],
            cwd=project,
            env=env,
            timeout=90,
            input=stdin,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8")

    if invoke("--version").strip() != PROJECT["version"]:
        raise RuntimeError("Wrong CLI version")
    if "0.1% 和 1%" not in invoke("--help"):
        raise RuntimeError("Missing CLI help")
    if "示例.py" not in invoke("ls"):
        raise RuntimeError("Cannot browse a project")
    if "Python" not in invoke("stats"):
        raise RuntimeError("Missing recursive source inventory")
    if "Python" not in invoke("chat", stdin=b"/status\n/stats\n/exit\n"):
        raise RuntimeError("Conversation commands unavailable")
    if invoke("exec", "-", stdin="print（ab)\n".encode()).strip() != "print(ab)":
        raise RuntimeError("Unexpected piped output")


def standalone(executable: Path, tmp: Path):
    folder = tmp / "CLI 用户"
    folder.mkdir()
    (folder / "示例.py").write_text("print(42)\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CODER_", "PYTHON", "VIRTUAL_ENV"))}
    env["CODER_HOME"] = str(tmp / "cli-state")
    verify_cli([executable], folder, env)
    if "Python + C + C++" not in subprocess.run(
        [executable, "doctor"],
        env=env | {"CODER_API_URL": "http://127.0.0.1:1/v1", "CODER_MODEL": "offline"},
        capture_output=True,
        cwd=folder,
        check=True,
        timeout=60,
    ).stdout.decode("utf-8"):
        raise RuntimeError("CLI acceleration unavailable")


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

        subprocess.run([gui, "--self-test"], cwd=project, env=env, timeout=90, check=True)
        verify_cli(cli, project, env)


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
