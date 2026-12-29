# -*- mode: python ; coding: utf-8 -*-
"""Native Qt application. Keep Qt libraries replaceable in a directory bundle."""

import sys
from pathlib import Path
import tomllib

root = Path(SPECPATH).parent
package = root / "src" / "coder"
version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
mac = sys.platform == "darwin"
win = sys.platform == "win32"
icon = str(package / "resources" / "coder.ico")
library = package / ("_coder_native" + (".dll" if win else ".dylib" if mac else ".so"))
if not library.is_file():
    raise RuntimeError("Run python -m coder.build_native first")

analysis = Analysis(
    [str(root / "pack/launcher.py")],
    pathex=[str(root / "src")],
    binaries=[(str(library), "coder")],
    datas=[
        (str(package / "resources"), "coder/resources"),
        (str(root / "LICENSE"), "licenses/Coder"),
        (str(root / "THIRD_PARTY.md"), "licenses"),
        (str(root / "build/notices"), "licenses/dependencies"),
        (str(root / "pack/licenses"), "licenses/Qt"),
    ],
    hiddenimports=[
        "tree_sitter_" + grammar
        for grammar in ("python", "c", "cpp", "javascript", "typescript", "go", "rust")
    ],
    excludes=[
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtWebChannel",
        "PySide6.QtQuickWidgets", "ziglang", "pytest", "tkinter", "PIL",
    ],
    noarchive=False,
)
pyz = PYZ(analysis.pure)

# The standalone terminal carries its own interpreter and deliberately excludes Qt.
cli = Analysis(
    [str(root / "pack/standalone.py")],
    pathex=[str(root / "src")],
    binaries=[(str(library), "coder")],
    datas=[
        (str(package / "resources/reader.py"), "coder/resources"),
        (str(root / "LICENSE"), "licenses/Coder"),
        (str(root / "THIRD_PARTY.md"), "licenses"),
        (str(root / "build/notices"), "licenses/dependencies"),
    ],
    hiddenimports=["tree_sitter_" + g for g in ("python", "c", "cpp", "javascript", "typescript", "go", "rust")],
    excludes=["coder.gui", "PySide6", "shiboken6", "ziglang", "pytest", "tkinter", "PIL"],
)
if any("pyside6" in entry[0].lower() or "qt6" in entry[0].lower() for entry in cli.binaries):
    raise RuntimeError("Unexpected Qt library in the standalone command")
standalone = EXE(
    PYZ(cli.pure), cli.scripts, cli.binaries, cli.datas,
    [("X utf8", None, "OPTION")], name="coder-standalone", console=True,
    icon=icon if win else None, strip=False, upx=False,
)

def executable(name, console):
    return EXE(
        pyz, analysis.scripts, [("X utf8", None, "OPTION")],
        exclude_binaries=True, name=name, console=console,
        icon=icon if win else None, strip=False, upx=False,
    )

desktop = executable("Coder", False)
companions = [executable("coder-cli", True)] if not mac else []
files = COLLECT(
    desktop, *companions, analysis.binaries, analysis.datas,
    strip=False, upx=False, name="Coder",
)
if mac:
    app = BUNDLE(
        files, name="Coder.app", icon=icon,
        bundle_identifier="io.github.sooont.coder",
        version=version,
        info_plist={
            "CFBundleDisplayName": "Coder",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHighResolutionCapable": True,
            "NSPrincipalClass": "NSApplication",
            "LSApplicationCategoryType": "public.app-category.developer-tools",
        },
    )
