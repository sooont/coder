# Architecture and review guide

## One turn

```text
coder <project>       -> OpenCode terminal, private server
coder gui <project>   -> loopback GUI -> Coder session controller
                                         -> child process: opencode acp
                             shared project + profile -> same session store
OpenCode -> Chat Completions endpoint -> requested tool -> approval -> result -> next turn
```

The language model suggests the next step. OpenCode owns the tool loop and persists sessions. Coder chooses the active project, prepares the provider environment and adds repository evidence. A model can give a plausible answer even if a tool fails. Inspect the actual tool entry, diff and exit status.

The GUI implements a subset of [ACP v1](https://opencode.ai/docs/cli/acp/) over newline-delimited JSON-RPC. It uses `initialize`, `session/list`, `session/new`, `session/load`, `session/set_mode`, `session/set_config_option`, `session/prompt` and `session/cancel`. The OpenCode process performs reads and edits. The GUI renders text, tool status, diffs, approval requests, context use and plans. It does not display private reasoning streams. Switching from one interface to another works through saved sessions. Avoid simultaneous turns in the same session or concurrent writers to the same file.

## Streaming a long conversation

The first request returns the entire view. The GUI then sends its project generation and last applied revision with `delta: true`. [Bench](../lib/bench.cjs) retains the affected index and optional text offset for the last 256 revisions. It sends new text only when the old prefix is intact. A late tool completion or approval replaces the whole item at its original index. A new conversation invalidates previous cursors.

[The browser](../web/stream.js) validates the base revision, item identities, append offsets and final length before applying any changes. It ignores stale responses and requests a snapshot if validation fails. A lagging client can apply several coalesced revisions in one step. Older clients and clients outside the retained range receive a complete snapshot.

OpenCode reports [context compaction](https://opencode.ai/docs/cli/acp/) separately from assistant text. The GUI keeps these summaries out of replies and reports a failed summary or a tool-only turn. Opening a recovery draft starts a new read-only discussion without sending anything to the model.

## Human editing

[The selection editor](../web/author.js) keeps the unsaved text in the window. Each explicit request opens an isolated OpenCode discussion with tools disabled. [The reviewer](../lib/author.cjs) accepts a single bounded replacement inside the numbered draft. It returns plain feedback when the response cannot be located precisely. Typing cancels outstanding requests. The user can ignore, revise, or undo a suggestion before reviewing the complete change.

Saving takes two requests. The host splices the draft into the selected local file, checks its version and returns a preview. Only a separate confirmation with the current proposal ID writes through the existing journal. The host checks the version again before replacing the file. These controls apply to this workflow. They do not revoke OS write access for other agents or restrict a separately approved Build command.

## Remote file browser

Create `remote.json` in the Coder data directory, by default `~/.local/share/coder`. Use a Linux host with Python 3 and an existing non-interactive SSH login with a verified host key.

```json
[
  {"name":"dev","host":"my-dev-host","root":"projects/sample","aliases":["devbox"],"project":"Sample"},
  {"name":"lab","host":"my-lab-host","choose":true,"drafts":true}
]
```

The original single-object form still works. `coder gui --remote` uses the first fixed root. `coder gui --site lab` selects one named destination. With `choose` the picker lists visible top-level folders in the SSH user's home. The server accepts only a folder offered for that destination in the current workspace. Each choice gets its own local session directory. Choose either `root` or `choose` per entry.

The GUI matches known destination names and aliases locally in user messages. It keeps the task in the composer. Ambiguous matches show options beside the original text. Matching is heuristic. The model cannot initiate connections. With `drafts` enabled a selected range can be edited in a local textarea and submitted for isolated review. The preview offers to copy that range and creates no writable proposal. All remote sessions reject file writes.

Use `coder gui --remote`, the GUI project picker or `/open dev`. The project root is relative to the SSH user's home. [The SSH adapter](../lib/remote.cjs) passes a fixed [reader](../lib/reader.py) to isolated Python over stdin. The project tree stays on the host. Requests list a directory, locate or search names, or read a UTF-8 file up to 2 MiB. The reader opens path components relative to directory descriptors without following symbolic links. It neither installs a service nor edits remote files. Use only trusted SSH configuration and a trusted host.

The GUI uses a separate local session directory for each host alias and root. Remote discussions disable agent tools. Select lines in a preview, attach them and send the question to let the configured model see that selection. The app rechecks the file contents before sending. Quotes and conversations can persist in local OpenCode history. Filters cannot identify all sensitive data, so review every selection before sending it.

The optional directory attachment is built from the top-level listing already loaded in the file panel. It contains the project basename and up to 36 filtered names. No file bodies are read for this feature. The server binds the displayed snapshot to a project and checks its ID before sending. The composer allows inspection and removal. Attaching a line range suppresses the directory attachment. Neither navigation nor source lookup starts an inference request.

The attachment starts off. With an existing OpenCode profile, `"outline":["sample-project"]` enables it by default for the named project in the chooser. A fixed root can use `"outline":true`. Custom API profiles always start with the attachment off. Already sent names can persist in the conversation.

The Windows installer records the original source location separately from the versioned executable. `coder source` and the GUI validate that checkout using the package name and expected files. A source-location question can be answered locally while another project is open.

## Where to start reading

| Question | Source |
| --- | --- |
| Which process does each command launch? | [CLI dispatch](../bin/coder.cjs) |
| Which endpoint, identity and permissions apply? | [Profile selection](../lib/profile.cjs) and [key handling](../lib/vault.cjs) |
| How do ACP events and requests work? | [Transport](../lib/acp.cjs) and [session state](../lib/bench.cjs) |
| What can an approved operation change? | [Workspace checks and undo](../lib/workspace.cjs) |
| How is a sampling weight assigned? | [Profile import](../lib/focus/profiles.cjs), [index](../lib/focus/indexer.cjs), [ranking](../lib/focus/rank.cjs) |
| Why is a source line interesting? | [Evidence](../lib/focus/evidence.cjs) and [paired trials](../lib/focus/trials.cjs) |
| What does the local browser receive? | [Window host](../lib/server.cjs), [GUI](../web/app.js), [rendering](../web/render.js) |

## Data boundaries

* The normal Windows install uses `%USERPROFILE%\.local\share\coder`. `installed.json` selects the installed version. `settings.json` stores connection metadata, encrypted Windows credentials and recent project names. A configured existing profile can use a separate data directory. `CODER_HOME` overrides the data root for a source checkout.
* Custom connections use a separate OpenCode profile keyed by normalized Base URL and model ID. Windows DPAPI ciphertext is bound to that connection and the current user. The credential helper passes the selected key to OpenCode over a pipe. Switching to a different URL or model does not reuse a saved key. When using `CODER_API_KEY` and `CODER_API_URL`, environment variables may be inherited by child processes. Use only trusted projects, providers and commands.
* The window host binds only to `127.0.0.1` on an ephemeral port. Its initial URL fragment bootstraps a random window token. The frontend removes the fragment, stores the token in session storage and attaches it to API calls. API requests check the Host, Origin, token and content type. Never forward this port or publish the link.
* Each open document holds one authenticated `POST /api/window` response. This lets the host distinguish a paused page from a closed one even when JavaScript timers and state polling stop. Once all documents disconnect, an ordinary close allows 45 seconds for a reload, or 90 seconds during a task. An unexpected disconnect allows four minutes for recovery. A long gap in the host clock restarts the grace period. Restoring a cached page reconnects its state poll without repeating a user action. `--no-open` keeps the host running until stopped.
* Project files and profiles can contain secrets. File browsing rejects common private paths and linked targets. A profile analyzer runs locally. Model requests can transmit user text, selected snippets, file paths, tool output, model context and conversation history to the selected service. A filename filter cannot identify arbitrary secrets embedded in code.
* The GUI checks the proposed old content before an edit and offers one-time decisions only. The original terminal uses its own permission dialogs. Approval gives a command the same account privileges as a local program. It can change files, reach the network and affect processes outside the project. No OS-level sandbox is provided.
* GUI undo is an in-memory journal of up to 15 existing-file changes. Restore requires a fresh reverse preview and a matching current digest. It cannot rewind shell commands, newly created files, arbitrary external changes or actions in another application. Use Git or a backup for durable recovery.
* Source verification uses normalized content hashes. A report does not become current merely because its directory name matches. The GUI revalidates before a `/focus` prompt. The terminal loads an evidence snapshot on startup. Reopen the terminal after rebuilding a changed project report.
* Large window counts, partial symbolization and overlapping GPU activity are reported explicitly. A measured share is an observation about the trace. Gate an optimization on correctness and a separate end-to-end measurement.

## Related work

[OpenCode](https://github.com/anomalyco/opencode) supplies an open source agent and terminal. [OpenChamber](https://github.com/openchamber/openchamber) is an alternative graphical client for OpenCode. [InferenceKit](https://github.com/KittenML/inferencekit) offers an OpenCode integration for inference profiling and optimization. [Coz](https://github.com/plasma-umass/coz) uses causal profiling to estimate how speeding up native code could affect progress. Coder's ranking uses observed self weights and explicit review budgets. It does not perform causal profiling.
