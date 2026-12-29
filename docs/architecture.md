# How Coder works

The desktop and CLI share the Python package in `src/coder`. The desktop constructs native Qt Widgets inside the process. No local HTTP service is needed. The input can hold a question, incomplete code or a draft. The file viewer stays read-only.

| Responsibility | Main implementation |
| --- | --- |
| Desktop, keyboard and draft state | `gui/window.py`, `gui/editor.py`, `gui/draft.py` |
| Shell arguments, conversation loop and interactive prompt | `cli.py`, `console.py`, `terminal.py` |
| Release checks, digest verification and installer handoff | `updates.py`, `gui/updater.py` |
| Conversation, model transport and context | `chat.py`, `model.py`, `profiles.py`, `agent.py` |
| Project reads and source inventory | `workspace.py`, `repository.py`, `remote.py` |
| Source edits and protected ranges | `editing.py`, `guards.py` |
| Document, web and system tools | `documents.py`, `web.py`, `actions.py` |
| Symbol extraction and ranking | `symbols.py`, `focus.py`, `accelerator.py`, `kernels/` |

## What leaves the computer

When the user checks for updates, Coder contacts the public GitHub release API using a separate client. Download requests are restricted to the matching release URL and GitHub release asset hosts. These requests include the running version and omit model credentials, conversations and project paths.

The model endpoint receives the conversation and any context enabled for the request. The scope control distinguishes plain chat, a reference, a directory summary, repository retrieval and full tool access. An outline supplies names, while repository retrieval can read source inside nested directories. Terminal output, selected document content and retrieved text can reach the model during a tool-enabled conversation. Network tools may contact other services.

Project files, web pages and model responses are untrusted. Review the destination, command and scope of each action. An approved command runs as the current OS user and can affect files outside the project. A protected range stops Coder's own edit path. It cannot constrain another process, a shell command or an unrelated agent.

## Local data

The default base directory is `~/.local/share/coder`. Set `CODER_HOME` before starting the program to isolate a test profile. Native settings, chat history, range protection and the function index live under the user's data directory. Treat it as private. Use a separate test folder when experimenting with writes.

Custom model settings accept HTTPS and loopback HTTP Chat Completions endpoints. On Windows the desktop uses current-user DPAPI bound to the endpoint and model. Other platforms keep manually entered keys in process memory. Environment variables can configure all three systems. A compatible older local profile can be imported without installing a JavaScript runtime.

## Remote browsing

With an existing SSH alias and known host key, put a file named `remote.json` under `CODER_HOME` or its default directory. The root is relative to the remote user's home.

```json
[{"name":"lab","host":"lab-ssh","root":"projects/demo","project":"demo"}]
```

Run `coder sites` and `coder ls --site lab`. The client uses the system SSH client in batch mode. The remote reader runs under Python 3 and exposes read-only operations. Coder does not modify remote source through this reader. A connection does not automatically authorize model access to the entire remote project.

## Native acceleration

Tree-sitter supplies syntax trees for Python, C, C++, JavaScript, TypeScript, TSX, Go and Rust. These are languages a developer can inspect. C17 and C++17 routines accelerate candidate selection and loop summaries through a small C ABI. Python fallbacks are available for source installations and for comparison via `CODER_PY_ONLY=1`.

[Source builds](python.md) · [Profiler input](profiles.md)
