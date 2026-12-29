"""Build Coder on the target OS. Run after compiling coder.build_native."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
import tomllib
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]


def notices():
    """Include installed distribution notices for the runtime dependency closure."""
    from packaging.requirements import Requirement

    dest = ROOT / "build/notices"
    todo = [*PROJECT["dependencies"], *PROJECT["optional-dependencies"]["desktop"], "pyinstaller"]
    seen = set()
    while todo:
        dep = Requirement(todo.pop())
        if dep.marker and not dep.marker.evaluate():
            continue
        dist = metadata.distribution(dep.name)
        if dist.name in seen:
            continue
        seen.add(dist.name)
        if dep.name != "pyinstaller":
            todo.extend(dist.requires or ())
        output = dest / f"{dist.name}-{dist.version}"
        output.mkdir(parents=True, exist_ok=True)
        for path in dist.files or ():
            name = path.name.lower()
            if name.startswith(("license", "licence", "copying", "notice", "copyright")):
                shutil.copyfile(path.locate(), output / path.name)
        (output / "version.txt").write_text(
            f"{dist.name} {dist.version}\n{dist.metadata.get('License-Expression') or dist.metadata.get('License', '')}\n",
            encoding="utf-8",
        )
    for directory in (Path(sys.base_prefix), Path(sysconfig.get_path("stdlib"))):
        license_file = directory / "LICENSE.txt"
        if license_file.is_file():
            shutil.copyfile(license_file, dest / "Python-LICENSE.txt")
            break
    else:
        raise FileNotFoundError("Python LICENSE.txt")


def build():
    os.chdir(ROOT)
    notices()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--workpath",
            "build/pyinstaller",
            "pack/Coder.spec",
        ],
        check=True,
    )


if __name__ == "__main__":
    build()
