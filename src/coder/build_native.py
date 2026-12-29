"""Build optional C17/C++17 accelerators for this exact installation. No compiler at runtime."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIBRARY = (
    Path(__file__)
    .resolve()
    .with_name(
        "_coder_native"
        + (".dll" if os.name == "nt" else ".dylib" if sys.platform == "darwin" else ".so")
    )
)


def build():
    source = LIBRARY.parent / "kernels"
    try:
        import ziglang

        zig = Path(ziglang.__file__).parent / ("zig.exe" if os.name == "nt" else "zig")
        cc, cpp = [zig, "cc"], [zig, "c++"]
    except ImportError:
        if not (shutil.which("cc") and shutil.which("c++")):
            raise SystemExit("请先安装 ziglang 或 C、C++ 编译器。") from None
        cc, cpp = ["cc"], ["c++"]
    flags = ["-O3", "-Wall", "-Wextra", "-fvisibility=hidden"]
    if os.name != "nt":
        flags.append("-fPIC")
    with tempfile.TemporaryDirectory(dir=LIBRARY.parent) as folder:

        def run(*args):
            subprocess.run(args, check=True, cwd=folder)

        run(*cc, *flags, "-std=c17", "-c", source / "candidates.c", "-o", "candidates.o")
        run(
            *cpp,
            *flags,
            "-std=c++17",
            "-fno-exceptions",
            "-fno-rtti",
            "-c",
            source / "loops.cpp",
            "-o",
            "loops.o",
        )
        link = ["-dynamiclib"] if sys.platform == "darwin" else ["-shared", "-s"]
        run(*cc, *link, "candidates.o", "loops.o", "-o", LIBRARY.name)
        os.replace(Path(folder) / LIBRARY.name, LIBRARY)
    print("Built Coder native library", LIBRARY)


if __name__ == "__main__":
    build()
