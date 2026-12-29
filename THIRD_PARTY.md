# Third-party software

Coder's own code is under the [MIT license](LICENSE). Desktop and standalone CLI distributions include separately licensed software. Installed package versions and notices are collected from the build environment under `licenses/dependencies` inside the package resources. The Python runtime's terms are included in `Python-LICENSE.txt`.

## Qt

Coder uses unmodified shared Qt libraries, PySide6 Essentials and Shiboken from [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) under the LGPL v3 option. See [LGPL v3](pack/licenses/LGPL-3.txt) and [GPL v3](pack/licenses/GPL-3.txt) included with the packages. The Qt libraries remain separate and may be replaced with compatible builds. You may modify them and reverse engineer the application to debug modifications to these libraries.

Corresponding upstream sources are available from the [Qt source archive](https://download.qt.io/archive/qt/), [Qt for Python source archive](https://download.qt.io/official_releases/QtForPython/) and [PySide source repository](https://code.qt.io/cgit/pyside/pyside-setup.git/). Match the version shown in the bundled dependency notices. Coder's [build guide](docs/python.md) describes how to assemble the package in an environment containing the selected libraries.

## Runtime and distribution

- [CPython](https://www.python.org/downloads/source/) provides the runtime and standard library.
- [Tree-sitter](https://github.com/tree-sitter/tree-sitter) and its Python, C, C++, JavaScript, TypeScript, Go and Rust grammars provide syntax parsing.
- [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) and [wcwidth](https://github.com/jquast/wcwidth) provide terminal editing, completion menus and character widths.
- [Pygments](https://pygments.org/) supplies source highlighting.
- [HTTPX](https://www.python-httpx.org/) and its dependencies handle model and network requests.
- [psutil](https://github.com/giampaolo/psutil), [defusedxml](https://github.com/tiran/defusedxml) and [pypdf](https://github.com/py-pdf/pypdf) support system reporting and document reading.
- [PyInstaller](https://pyinstaller.org/) produces the app directories and bootloader. [Inno Setup](https://jrsoftware.org/isinfo.php) builds the Windows installer.

Git, OpenSSH, model servers and model weights are supplied by the user. No user profiles, chat records or API credentials are included.
