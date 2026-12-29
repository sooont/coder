"""Verify that a portable wheel has the resources and no prebuilt native code."""

import sys
from pathlib import Path
from zipfile import ZipFile

from freeze import PROJECT

wheel = Path(sys.argv[1]) / f"coder_workbench-{PROJECT['version']}-py3-none-any.whl"
with ZipFile(wheel) as archive:
    names = set(archive.namelist())
    required = {
        "coder/resources/reader.py",
        "coder/resources/coder.ico",
        "coder/resources/coder.svg",
        "coder/kernels/candidates.c",
        "coder/kernels/loops.cpp",
        "coder/gui/window.py",
        "coder/gui/updater.py",
        "coder/updates.py",
        "coder/console.py",
        "coder/terminal.py",
    }
    if not names.issuperset(required):
        raise RuntimeError(f"Missing wheel resources: {required - names}")
    if any(Path(n).suffix.lower() in {".dll", ".dylib", ".so", ".pyd", ".exe"} for n in names):
        raise RuntimeError("Platform-specific binary in the Python wheel")
print("Verified", wheel.name)
