# Coder CLI

[Download and install](python.md#standalone-terminal) · [简体中文](../README.zh-CN.md#在终端工作)

Start `coder` in the working directory or use `coder -C path/to/project`. Enter a question, a short piece of code or an instruction. For example, `coder --repo "Where does this project read its configuration?"` opens the conversation with that question. The CLI and the desktop share the same local settings and conversation database.

## Session controls

| Action | Input |
| --- | --- |
| Show commands and complete a selection | `/`, then `Tab` |
| Insert a newline | `Alt+Enter` or `Ctrl+J` |
| Recall recent input | Up and Down |
| Interrupt the current input or response | `Ctrl+C` |
| Start fresh | `/new` |
| List previous conversations or restore the most recent one | `/resume` or `/resume last` |
| Inspect the working directory, model and scope | `/status` |
| Set up a connection | `/model setup` |
| Check for a stable release | `/update` |
| Exit | `Ctrl+D` or `/exit` |

Use `coder resume --last`, `coder resume` or `coder resume SESSION_ID` from the shell. Resuming loads the transcript for this project and model. Unsaved drafts remain in their original process.

## Scope and edits

Choose `/permissions plain` to send just the question and history. `/permissions repo` enables local repository search. `/permissions full` adds tools such as terminal requests. These changes apply to the current terminal session. `--plain`, `--repo` and `--full` select the same scopes at startup. Without a flag the CLI follows your saved project and model permissions. A shell command you approve runs with your account's privileges. Review its actual effects before approving it.

`@src/reader.py:12-20` quotes specific lines. Use `@"folder with spaces/main.py":1-8` for a path with spaces. Without line numbers Coder uses up to the first 120 lines. You can include up to four local selections per message. In plain or outline mode use `/ref path:1-5` to explicitly attach a selection for the next turn. Configured SSH projects are read-only and require explicit references.

A precise local edit can start with a selection. Try this in a file containing `result`.

```text
/edit src/reader.py:1-3 把 result 改成 pending
还是叫 ready_ids
/diff
/apply
```

The second line revises the draft. `/undo` undoes the last draft step and `/discard` discards the draft. `/diff` shows the pending change, or tracked changes against Git HEAD if there is no draft. `Ctrl+S` on an empty prompt previews the draft like `/apply`. Enter `y` to write it. A decline keeps it in memory. The writer checks the file version and protected ranges. See [trust boundaries](architecture.md).

## Scripting

```sh
coder exec --repo "Count the Python files"
coder exec --ref src/reader.py:1-3 "What does clean return?"
printf '%s\n' 'print（ab)' | coder exec -
coder update --check
```

`exec` returns one answer with progress on stderr. Piped input cannot approve an edit, a tool action or an update. `coder stats --lines` and `coder focus` work offline, as do `/stats` and `/focus`. Use `coder --help` for other commands.
