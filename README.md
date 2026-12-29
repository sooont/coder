# Coder

[简体中文](README.zh-CN.md) · [Downloads](https://github.com/sooont/coder/releases/latest) · [Build from source](docs/python.md) · [Contributing](CONTRIBUTING.md)

[![Desktop builds](https://github.com/sooont/coder/actions/workflows/desktop.yml/badge.svg)](https://github.com/sooont/coder/actions/workflows/desktop.yml)
[![Release](https://img.shields.io/github/v/release/sooont/coder)](https://github.com/sooont/coder/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-3c9178)](LICENSE)

Coder is a native desktop and terminal assistant for developers who want to drive the edit. Open a project, describe a small change, paste rough code or write it yourself. Follow up in the same input. Review the diff before anything in the draft reaches disk.

![Renaming a variable twice in the same conversation, with the unsaved source highlighted on the right](docs/desktop.png)

## Download

| System | Installer | Portable | Standalone CLI |
| --- | --- | --- | --- |
| Windows x64 | [Setup.exe](https://github.com/sooont/coder/releases/latest/download/Coder-Windows-x64-Setup.exe) | [ZIP](https://github.com/sooont/coder/releases/latest/download/Coder-Windows-x64.zip) | [CLI](https://github.com/sooont/coder/releases/latest/download/Coder-CLI-Windows-x64.exe) |
| Linux x64 | [Debian package](https://github.com/sooont/coder/releases/latest/download/Coder-Linux-x64.deb) | [tar.gz](https://github.com/sooont/coder/releases/latest/download/Coder-Linux-x64.tar.gz) | [CLI](https://github.com/sooont/coder/releases/latest/download/Coder-CLI-Linux-x64) |
| macOS on Apple silicon | [DMG · arm64](https://github.com/sooont/coder/releases/latest/download/Coder-macOS-arm64.dmg) | | [CLI](https://github.com/sooont/coder/releases/latest/download/Coder-CLI-macOS-arm64) |
| macOS on Intel | [DMG · x64](https://github.com/sooont/coder/releases/latest/download/Coder-macOS-x64.dmg) | | [CLI](https://github.com/sooont/coder/releases/latest/download/Coder-CLI-macOS-x64) |

[SHA-256 checksums](https://github.com/sooont/coder/releases/latest/download/SHA256SUMS.txt) · [All releases and Python wheels](https://github.com/sooont/coder/releases)

Desktop downloads bundle Python, Qt Widgets and the C/C++ accelerators. No JVM, Node.js, web server or browser engine is required. The current UI is in Simplified Chinese. Windows packages are unsigned. macOS packages use an ad hoc signature and are not notarized. See [installation details](docs/python.md) for platform requirements.

## First run

1. Open a project with `Ctrl+O`. Toggle the file tree with `Ctrl+Alt+B` or find a file with `Ctrl+P`.
2. Open the slider icon or press `Ctrl+,`. Enter your OpenAI-compatible Chat Completions base URL, model ID and optional API key. Use HTTPS or a loopback HTTP endpoint. Model weights and credentials are supplied separately.
3. Choose the context under the input. `按需检索仓库` retrieves relevant source. `完整访问` also enables tools including terminal requests, document reading and web access. Relevant context can be sent to your model. Review commands before approving them.
4. Type normally. For example, ask to rename `result` in `reader.py`, then change your mind and say `还是叫 ready_ids`. The highlighted draft follows the conversation. `Ctrl+S` previews the diff. Only `确认写入` saves the draft.

Use Command for Ctrl shortcuts on macOS. On Windows, custom API keys are encrypted for the current user. On Linux and macOS, a key entered in the desktop is kept only for that process. For environment-based setup use `CODER_API_URL`, `CODER_MODEL` and `CODER_API_KEY`. Keep keys out of the repository.

## Terminal

The desktop includes a CLI. For terminal-only use, download a standalone CLI above, rename it to `coder` (`coder.exe` on Windows) and put it on your PATH. On Linux and macOS, run `chmod +x coder`. It includes Python and native acceleration and runs without Qt. Run `coder setup` to connect a model.

```sh
coder
coder -C ./project --repo
coder "Where is the command parser?"
coder resume --last
coder exec --repo "How many Python files are there?"
```

Type normally or use `/` to see commands. `@` finds files, `Tab` completes a selection and `Alt+Enter` inserts a newline. Try `/edit src/reader.py:1-3 rename result to pending`, then refine the same draft. `Ctrl+S` or `/apply` shows the diff and asks before saving. `/undo` steps back within the draft. `/discard` drops it. See [terminal usage](docs/cli.md) for permissions, file references and scripting.

## Built-in updates

Use `Ctrl+Alt+U` on the desktop, `/update` in the terminal conversation or `coder update` from your shell. `coder update --check` checks the stable version without downloading. Coder verifies each download against the SHA-256 from the GitHub release. The Windows installer can reopen the app and the standalone CLI can replace itself. See [other installation methods](docs/python.md#updates).

## Work locally

```sh
coder stats --lines
coder focus
coder focus --profile samples.csv
coder chat --repo
coder write src/reader.py:12-19
```

The CLI is `coder-cli.exe` on Windows, `./coder-cli` in the Linux archive, `coder` in the Debian package or Python environment, and `/Applications/Coder.app/Contents/MacOS/Coder --cli` on macOS.

Inventory and hotspot analysis work offline. Coder ranks whole functions within **0.1% and 1%** source-line budgets. Import weights from a profiler to distinguish measured cost from static clues. See [profiling format](docs/profiles.md) and [architecture and trust boundaries](docs/architecture.md).

## Development

Use Python 3.11 or newer in a virtual environment. Release builds use Python 3.12.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python -m coder gui -p .
```

[Packaging and native builds](docs/python.md) · [Third-party notices](THIRD_PARTY.md) · [MIT license](LICENSE)
