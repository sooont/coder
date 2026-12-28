# Coder

[中文指南](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Profile formats](docs/profiles.md) · [Testing](CONTRIBUTING.md)

Coder is a local coding workbench for engineers who want to decide **where to spend their own review time**. Bring a Chat Completions endpoint, open a repository and move between a terminal and a desktop-style window. Use measured samples to narrow the review to a small set of whole functions, discuss the evidence and approve edits and test runs.

**0.1% and 1% are reading budgets.** Coder reports the measured weight that fits in each budget. A static scan produces hypotheses. Only a controlled experiment can establish an improvement on a workload.

![Review of a one-line change using the local test fixture](docs/review.png)

The screenshot comes from the isolated integration test. A scripted model requests the edit. OpenCode generates the file operation and waits for confirmation.

## Windows quick start

Use Node.js 22 or newer with npm, Git and a browser. Windows x64 is the tested installation target. In a new PowerShell window at the extracted source directory run

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
coder setup
```

The installer reuses a native `opencode.exe` when available. Otherwise it downloads the pinned Windows x64 engine. It creates per-user launchers and desktop and Start Menu shortcuts. It refuses to replace an unrelated `coder` command. If needed, open a new terminal for the updated PATH.

Enter a Base URL such as `http://127.0.0.1:8000/v1`, the exact model ID, the actual context length and an optional API key. The model server must support streaming Chat Completions and tool calls. The GUI is in Chinese. Chat replies follow the model and prompt.

```powershell
cd D:\projects\my-repo
coder doctor
coder gui
coder
coder sessions
coder resume
```

To reopen a conversation in the GUI, run `coder gui --session ID` in the same project. Replace `ID` with an entry from `coder sessions`. The window starts in Discuss mode. If the model runs out of steps or fails to summarize a long conversation, **带问题新聊** opens an unsent draft in a fresh discussion. Check the prompt and references before you send it.

In the GUI, type `open web/stream.js:9` to reveal a file and line. A named file takes priority over later tool reads. With no named target, the tree follows successful reads until you manually navigate. Choose a path when several files have the same name.

Choose **我来写** in a local file preview or run `coder write web/stream.js:5-19` to write a draft in a selected range. Press Ctrl+Enter to request one suggestion. The reviewer sees the draft, relative path and question and has no file or command tools. Press Tab in the code editor to accept up to six lines into the draft, Esc to dismiss, or Ctrl+Z to undo acceptance. Press Ctrl+S to preview the diff, then click **确认写入** to save. Changing the draft invalidates pending suggestions. Run `coder suggest web/stream.js:5-19 "Check the revision guard"` for text-only advice in a terminal.

The [remote browser](docs/architecture.md#remote-file-browser) supports multiple trusted SSH aliases. Mention a configured destination in a message, use the project picker or run `coder gui --site dev`. Browsing is read-only. Preview the optional directory outline before sending a question, or share a specific selection. For changes to Coder itself, run `coder source` to locate the source directory.

For an existing native engine and a project-local launch without installing global commands, use

```powershell
npm ci --ignore-scripts
$env:CODER_ENGINE = 'D:\tools\opencode.exe'
node bin/coder.cjs setup
node bin/coder.cjs gui D:\projects\my-repo
```

## A first profiling session

```powershell
coder sample
coder focus demo show 1
coder focus demo chat
```

`coder sample` runs three independent CPU profiles of the bundled catalog example. On a fresh setup the first sample becomes the demo. The command also prints the exact GUI command for its new folder. Enter `/focus 1` in Discuss to inspect the selected function. No model is required to run the sample or read a report.

For a real project import a representative profile, or use `coder focus --static` to collect unmeasured leads. `--lines` gives a practical budget for small repositories.

```powershell
coder focus --profile .\cpu.cpuprofile --lines 200
coder focus show 1
coder focus ask 1 "Which invariant needs a test before changing this?"
coder focus open
```

## How it works

* [OpenCode](https://github.com/anomalyco/opencode) provides the terminal, agent loop, tool execution and durable sessions. The custom GUI talks directly to a private `opencode acp` child over [ACP](https://opencode.ai/docs/cli/acp/). Tested with **2.6.7**.
* Coder adds a project browser, selected line references, change review, one-time approvals, guarded undo for existing files and a profile-guided shortlist. The same project and connection share session history across interfaces.
* Discuss is read-only. Build requests approval to edit and run commands. The GUI offers allow-once and reject. Review each command as carefully as a command you type yourself. It runs with your account's privileges.
* The graphical host binds to loopback. The model receives prompts, selected code and tool output. Use a trusted endpoint. Source, prompts and paths may persist in local reports and session history. See [data boundaries](docs/architecture.md).

This project is independent of OpenCode and the [Coder cloud development platform](https://github.com/coder/coder). The package name is `coder-workbench`. See [MIT](LICENSE) and [third-party notices](THIRD_PARTY.md).
