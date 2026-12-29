"""Create redistributable packages and test their contents on the build OS."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from freeze import PROJECT, ROOT
from smoke import standalone, verify

OUTPUT = ROOT / "release"
BUNDLE = ROOT / "dist/Coder"
VERSION = PROJECT["version"]
APP_ID = "io.github.sooont.coder"


def run(*args):
    subprocess.run(args, check=True, timeout=600)


def package_cli(tmp: Path):
    name = {
        "win32": "Windows-x64.exe",
        "linux": "Linux-x64",
        "darwin": "macOS-arm64" if platform.machine() == "arm64" else "macOS-x64",
    }[sys.platform]
    source = ROOT / "dist" / ("coder-standalone.exe" if os.name == "nt" else "coder-standalone")
    target = OUTPUT / ("Coder-CLI-" + name)
    shutil.copy2(source, target)
    standalone(target, tmp)


def windows(tmp: Path, install: bool):
    portable = OUTPUT / "Coder-Windows-x64.zip"
    shutil.make_archive(str(portable.with_suffix("")), "zip", BUNDLE.parent, BUNDLE.name)
    with zipfile.ZipFile(portable) as archive:
        archive.extractall(tmp)
    verify(tmp / "Coder")
    if not install:
        return
    compiler = shutil.which("iscc") or Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6/ISCC.exe"
    run(compiler, f"/DAppVersion={VERSION}", ROOT / "pack/windows.iss")
    target = tmp / "installed"
    flags = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    run(OUTPUT / "Coder-Windows-x64-Setup.exe", *flags, f"/DIR={target}", "/NOICONS", "/TASKS=")
    verify(target)


def linux(tmp: Path, install: bool):
    archive = OUTPUT / "Coder-Linux-x64.tar.gz"
    with tarfile.open(archive, "w:gz", compresslevel=6) as package:
        package.add(BUNDLE, "Coder")
    with tarfile.open(archive) as package:
        package.extractall(tmp, filter="data")
    verify(tmp / "Coder")

    tree = tmp / "deb"
    for folder in (
        "opt",
        "DEBIAN",
        "usr/bin",
        "usr/share/applications",
        "usr/share/icons/hicolor/scalable/apps",
    ):
        (tree / folder).mkdir(parents=True)
    shutil.copytree(BUNDLE, tree / "opt/coder", symlinks=True)
    (tree / "usr/bin/coder").symlink_to("../../opt/coder/coder-cli")
    shutil.copyfile(
        ROOT / "src/coder/resources/coder.svg",
        tree / f"usr/share/icons/hicolor/scalable/apps/{APP_ID}.svg",
    )
    (tree / f"usr/share/applications/{APP_ID}.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Coder\n"
        f"Exec=/opt/coder/Coder\nIcon={APP_ID}\nTerminal=false\nCategories=Development;Utility;\n",
        encoding="utf-8",
    )
    (tree / "DEBIAN/control").write_text(
        f"Package: coder-workbench\nVersion: {VERSION}\nArchitecture: amd64\n"
        "Section: devel\nPriority: optional\n"
        "Maintainer: Coder contributors <sooont@users.noreply.github.com>\n"
        "Homepage: https://github.com/sooont/coder\n"
        "Depends: libc6 (>= 2.35), libstdc++6, libgl1, libegl1, libfontconfig1, libdbus-1-3, "
        "libx11-6, libx11-xcb1, libxext6, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, "
        "libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-shape0, libxcb-xkb1\n"
        "Recommends: git, openssh-client, fonts-noto-cjk\n"
        "Description: Native coding assistant with a Qt desktop and command line\n",
        encoding="utf-8",
    )
    deb = OUTPUT / "Coder-Linux-x64.deb"
    run("dpkg-deb", "--root-owner-group", "-Zgzip", "--build", tree, deb)
    if install:
        run("sudo", "apt-get", "install", "-y", "--no-install-recommends", deb)
        verify(Path("/opt/coder"))
        run("/usr/bin/coder", "--version")
    else:
        run("dpkg-deb", "--extract", deb, tmp / "extracted")
        verify(tmp / "extracted/opt/coder")
        run(tmp / "extracted/usr/bin/coder", "--version")


def macos(tmp: Path):
    arch = {"arm64": "arm64", "x86_64": "x64"}[platform.machine()]
    image = OUTPUT / f"Coder-macOS-{arch}.dmg"
    content = tmp / "content"
    content.mkdir()
    run("ditto", BUNDLE.with_suffix(".app"), content / "Coder.app")
    (content / "Applications").symlink_to("/Applications")
    run(
        "hdiutil", "create", "-volname", "Coder", "-srcfolder", content, "-ov", "-format", "UDZO", image
    )
    run("hdiutil", "verify", image)
    mount = tmp / "mounted"
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image)
    try:
        app = mount / "Coder.app"
        run("codesign", "--verify", "--deep", "--strict", app)
        verify(app)
    finally:
        run("hdiutil", "detach", mount)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install", action="store_true", help="Exercise system installers on a disposable CI runner"
    )
    args = parser.parse_args()
    if args.install and os.environ.get("CODER_BUILD_RUNNER") != "github-hosted":
        parser.error("--install is reserved for a disposable GitHub-hosted runner")
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        package_cli(Path(work))
        if sys.platform == "darwin":
            macos(Path(work))
        elif platform.machine().lower() not in {"x86_64", "amd64"}:
            parser.error("This release targets x86-64 on Windows and Linux")
        elif os.name == "nt":
            windows(Path(work), args.install)
        elif sys.platform == "linux":
            linux(Path(work), args.install)
        else:
            parser.error("Unknown target OS")
