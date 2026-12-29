# Install and build Coder

## Desktop releases

Download from [GitHub Releases](https://github.com/sooont/coder/releases/latest). Compare your file's SHA-256 with the release's `SHA256SUMS.txt`. The desktop packages include Python and Qt. Supply a compatible model endpoint for inference.

| Platform | Start the desktop | Start the CLI |
| --- | --- | --- |
| Windows x64 | Run Setup for the current user or extract the ZIP and open `Coder.exe` | `coder-cli.exe` alongside the app |
| Ubuntu 22.04 x64 or compatible | `sudo apt install ./Coder-Linux-x64.deb`, then use the app launcher | `coder` |
| Linux x64 archive | `tar -xzf Coder-Linux-x64.tar.gz` then `./Coder/Coder` | `./Coder/coder-cli` |
| macOS | Select the DMG for your chip, open it and drag Coder into Applications | `/Applications/Coder.app/Contents/MacOS/Coder --cli` |

The Windows installer defaults to `%LOCALAPPDATA%\Programs\Coder`. Keep the portable directory together. The executables load native libraries from the accompanying folder. The Linux archive targets glibc 2.35 or newer and needs a desktop session, OpenGL, X11/XCB or Wayland libraries and fonts for Chinese text. The Debian package declares its runtime dependencies. Git and OpenSSH are external tools for Git and remote operations.

Windows packages do not have an Authenticode publisher signature. The macOS app uses ad hoc signing without Apple notarization. System policies may block these downloads. If the package cannot be opened, the Python installation below is available.

### Upgrading an existing Windows workspace

The installer creates one Coder shortcut in the Start menu and an optional desktop shortcut. It leaves existing Python environments, browser launchers and shell commands alone. Open PowerShell to check which program will run.

```powershell
Get-Command coder -All -ErrorAction SilentlyContinue
& "$env:LOCALAPPDATA\Programs\Coder\coder-cli.exe" --version
& "$env:LOCALAPPDATA\Programs\Coder\coder-cli.exe" doctor
```

If an old shortcut still opens the browser, check its target against `%LOCALAPPDATA%\Programs\Coder\Coder.exe`. Retire obsolete launchers only after checking that the new version sees the intended connection and project. Keep the [user data directory](architecture.md#local-data) when changing installations. It contains conversations, settings and protected ranges.

## Python package

Python 3.11+ is required. Create and activate a virtual environment. For the wheel, download it from the same release and run `python -m pip install ./coder_workbench-0.10.0-py3-none-any.whl`.

For source development, start at the repository root.

```sh
python -m pip install -e ".[test]"
python -m coder --version
python -m coder gui -p .
python -m coder stats --lines
```

`coder` and `coder-py` start the CLI. `coder-desktop` starts the Qt desktop. On Windows, `.\Install-Python.ps1` is an optional per-user source installer. It installs a separate environment, registers the source folder and can create shortcuts. Use `-PythonOnly` to skip kernel compilation or `-SkipShortcuts` to leave shortcuts unchanged.

## Model setup

Open the settings icon or run `coder setup`. For environment-based configuration, set `CODER_API_URL`, `CODER_MODEL` and, if required, `CODER_API_KEY` in the process that starts Coder. Set `CODER_CONTEXT` to match the model's usable context. The default is 8192. Treat the API key as a secret. Avoid pasting credentials into shell history or committing them.

```sh
coder doctor
coder doctor --probe
coder chat --repo
```

The probe sends a small real request. Inventory and hotspot scans can be used before model setup.

## Native packages

Use a clean checkout on the target OS with Python 3.12. Install a C and C++ compiler on Linux or Xcode Command Line Tools on macOS. Windows builds use the Zig compiler package pinned in `pack/requirements.txt`.

```sh
python -m pip install -e ".[test]" -r pack/requirements.txt
python -m coder.build_native
python -m pytest -q
python pack/freeze.py
python pack/package.py
```

`dist/` contains the application. `release/` receives a tested Windows ZIP, Linux tarball and DEB, or macOS DMG for the current CPU. The Windows installer uses Inno Setup 6. The GitHub-hosted installation test invokes its compiler and checks an installed copy. Test a local bundle directly with `python pack/smoke.py dist/Coder` or `python pack/smoke.py dist/Coder.app` on macOS.

For a pure Python distribution use `python -m build --wheel --outdir release` followed by `python pack/check_wheel.py release`. The wheel includes the C/C++ sources. It can run with Python fallbacks or use `python -m coder.build_native` to compile locally.

[Configuration and data boundaries](architecture.md) · [Contributing](../CONTRIBUTING.md)
