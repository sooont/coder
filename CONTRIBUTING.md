# Contributing

Start from a clean checkout with Node.js 22+ and Git. The application uses CommonJS, native browser modules loaded through script tags, Tree-sitter WASM and a separate OpenCode process. No frontend build step is required.

```powershell
npm ci --ignore-scripts
npm test
npm run bench:stream
```

The transport test is skipped unless `CODER_ENGINE` identifies a native OpenCode executable. The tested release is 2.6.7. To run the full suite with Chrome on Windows use

```powershell
$env:CODER_ENGINE = 'D:\tools\opencode.exe'
npm test
npm install --no-save --package-lock=false --ignore-scripts playwright-core
npm run test:ui
```

Set `CODER_BROWSER=msedge` for Edge. `CODER_PLAYWRIGHT` can point to a separately installed playwright-core package. `CODER_SCREENSHOTS` opts in to browser test screenshots. Review them before sharing because a command preview can show absolute temporary paths.

## What a passing run establishes

`npm run bench:stream` replays 64 text updates against four synthetic history sizes. It checks the reconstructed conversation against a full response after every update, including a late tool result in the middle of the list. The counts cover the UTF-8 JSON response body. Initial loading, HTTP headers, browser rendering and model inference are outside this measurement. Absolute byte counts vary with the checkout path.

The integration fixture starts an isolated temporary project, an isolated profile and a loopback server that emits predetermined streaming Chat Completions. The agent process, ACP transport, permissions, file operations, Git and Node test runner are real. It uses no production credentials. The browser suite exercises user interactions including rejected edits, approved edits, shell approval, Git diff, undo, manual previews, static scans, session recovery and cancellation.

These tests cover orchestration. To evaluate model quality, use a trusted throwaway project with an objectively verifiable task. Compare tool requests, raw changes, exit status and test results. Keep measured model behavior separate from scripted fixture results.

## Review expectations

* Preserve one-time approvals, source digest validation and local profile isolation. Add regression tests for new permission or state transitions.
* For profiling changes, check unmapped weight, ambiguous symbols, nested ranges and held-out windows. Distinguish static clues and measured activity.
* Keep prompts, session databases, raw traces, provider settings, local project paths and third-party repositories outside the source tree.
* Keep changes focused. Separate behavior changes from formatting. Use the checked-in Prettier configuration for JS and CSS. Preserve the report placeholder in `lib/focus/viewer.html`.
* Verify the Windows installer in a temporary prefix before shipping. Use `-Prefix PATH -NoPath -NoShortcuts -EnginePath PATH_TO_OPENCODE`. Run `Uninstall.ps1` with the same prefix and `-WhatIf` to inspect launcher removal.
