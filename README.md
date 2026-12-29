# Sandbox Todo Factory

A Blackout Engine lifecycle with a development skill, two evaluators and a delivery policy. The Engine is unchanged.

## Flow

An intent starts a Codex development attempt in a detached Git worktree of the Todo app. The post hook runs the existing Node tests and PR-Agent on the staged diff, then applies the delivery policy. Failed tests request another attempt, review findings request human approval, and clean reports allow the terminal state. The terminal state records completion only. It does not deploy or merge code.

## Prerequisites

- Blackout Engine built with Go 1.24.4 or newer
- Python 3, Git, Node.js, Codex CLI authenticated for your environment
- PR-Agent CLI with `--diff-file` and `--json-output` support, configured with a model provider and credentials
- A local clone of `blackout-factory/sandbox-todo-app` with a clean, committed HEAD

The extension scripts execute locally with your permissions. Codex and PR-Agent may send source code to their configured model providers. Check your organization's data policy before running them. No credentials belong in this repository.

## Run

From this repository's root, set absolute paths. The working directory matters because the Engine runs extension commands relative to it.

```sh
export BLACKOUT_TODO_APP_DIR=/absolute/path/to/sandbox-todo-app
export BLACKOUT_TODO_RUN_DIR=/absolute/path/to/todo-runs
# Optional paths to installed executables
export BLACKOUT_CODEX=codex
export BLACKOUT_PR_AGENT=pr-agent
ENGINE=/absolute/path/to/factory-engine
"$ENGINE" --workspace "$PWD" lifecycle validate
"$ENGINE" --workspace "$PWD" intent create /absolute/path/to/INT-002.md
"$ENGINE" --workspace "$PWD" run --once
"$ENGINE" --workspace "$PWD" intent list
```

A retry may require another `run --once` after the backoff. For interactive use, run `serve` and inspect the intent in the web interface. When an intent waits for review, use `human list` and `human respond REQUEST_ID AUTHOR approve` (or `retry` / `stop`). The Engine reevaluates the hook after a response. The adapters reuse reports for the same unchanged patch so the human sees the same findings.

Worktrees and reports are retained under the run directory for inspection. Remove them with `git worktree remove` from the app clone when no longer needed. No automatic push or merge is performed. A new attempt starts from the app clone's HEAD and receives earlier evaluation reports as feedback.

## Limitations

This is a local prototype. PR-Agent's structured response schema is checked, and tool failures are surfaced to the Engine. An empty review is not proof of correctness. The policy escalates any finding and skipped tests; it does not certify review coverage or security. Chrome-dependent tests may be skipped if Chrome is unavailable. The adapter requires a PR-Agent version supporting plain-diff JSON output. Verify the installed version and provider configuration before use.

Run the adapter unit tests with `python3 -m unittest discover -s tests`. A full end-to-end run requires the external tools and credentials above.
