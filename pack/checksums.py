"""Fail closed if a platform is absent or files from a different build appear."""

import hashlib
import sys
from pathlib import Path

from freeze import PROJECT

folder = Path(sys.argv[1])
expected = {
    "Coder-Windows-x64-Setup.exe",
    "Coder-Windows-x64.zip",
    "Coder-Linux-x64.deb",
    "Coder-Linux-x64.tar.gz",
    "Coder-macOS-arm64.dmg",
    "Coder-macOS-x64.dmg",
    "Coder-CLI-Windows-x64.exe",
    "Coder-CLI-Linux-x64",
    "Coder-CLI-macOS-x64",
    "Coder-CLI-macOS-arm64",
    f"coder_workbench-{PROJECT['version']}-py3-none-any.whl",
}
found = {path.name for path in folder.iterdir()}
if found != expected:
    raise SystemExit(f"Missing: {expected - found}. Unexpected: {found - expected}")
with (folder / "SHA256SUMS.txt").open("x", encoding="ascii", newline="\n") as output:
    for name in sorted(expected):
        path = folder / name
        minimum = 50_000 if name.endswith(".whl") else 10_000_000
        if not path.is_file() or path.is_symlink() or path.stat().st_size < minimum:
            raise SystemExit(f"Invalid asset: {name}")
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        print(f"{checksum}  {name}", file=output)
