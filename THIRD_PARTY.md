# Components

Coder Workbench is independent of the OpenCode team and of [Coder Technologies](https://github.com/coder/coder). The local executable name `coder` can conflict with other software. Check `Get-Command coder -All` or `command -v coder` before installing globally.

| Component | Use | License and source |
| --- | --- | --- |
| OpenCode 2.6.7 | Terminal UI, tool execution and ACP sessions in a separate process | [OpenCode](https://github.com/anomalyco/opencode) · MIT |
| @vscode/tree-sitter-wasm 0.3.1 | Tree-sitter runtime and precompiled language grammars | [Microsoft](https://github.com/microsoft/vscode-tree-sitter-wasm) · MIT for the package, see upstream notices for individual grammars |
| diff 10.0.1 | Unified patch rendering | [jsdiff](https://github.com/kpdecker/jsdiff) · BSD-3-Clause |
| playwright-core | Optional browser test driver | [Playwright](https://github.com/microsoft/playwright) · Apache-2.0 |

The source archive excludes these dependencies, OpenCode executables, model weights, user profiles, session databases and third-party repositories. The Windows installer can fetch the official x64 package from npm. Its expected SHA-512 is pinned in [Install.ps1](Install.ps1). The npm dependency versions and integrity values are in [package-lock.json](package-lock.json).

The pprof reader interprets the [profile.proto format](https://github.com/google/pprof/blob/main/proto/profile.proto). The GUI speaks [ACP](https://agentclientprotocol.com/protocol/v1/initialization) using OpenCode's [stdio integration](https://opencode.ai/docs/cli/acp/).
