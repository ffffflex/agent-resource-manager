# Agent Resource Manager

[简体中文](README.zh-CN.md) · [Release v0.1.0](https://github.com/ffffflex/agent-resource-manager/releases/tag/v0.1.0) · [MIT license](LICENSE)

Default-read-only process, project, and local TCP inventory for agent-assisted development. Register a task's disposable services at launch so you can preview and explicitly stop them after the task ends.

**Verified platform** — Apple Silicon macOS, Python 3.9+, system `ps`, `lsof`, `git`, and libproc. No Python packages, account, elevated daemon, or network service. Run from Codex or your approved terminal. The shell interface is agent-independent; Claude Code integration, Linux, Windows, and automatic lifecycle event delivery are unverified. No automatic cleanup is installed.

## Install

Download the release ZIP and checksum from GitHub, verify the archive and install the Skill:

```sh
(
  set -eu
  temp=$(mktemp -d)
  trap 'rm -rf -- "$temp"' EXIT
  cd "$temp"
  base=https://github.com/ffffflex/agent-resource-manager/releases/download/v0.1.0
  curl -fsSLO "$base/agent-resource-manager-0.1.0.zip"
  curl -fsSLO "$base/SHA256SUMS.txt"
  shasum -a 256 -c SHA256SUMS.txt
  unzip -q agent-resource-manager-0.1.0.zip
  cd agent-resource-manager-0.1.0
  sh scripts/install.sh
)
```

Open a new Codex session and invoke `$agent-resource-manager`. The install script copies only the runtime to `~/.agents/skills/agent-resource-manager` and refuses to overwrite an existing installation. The distribution includes tests and fixtures separately.

## Inspect

```sh
ARM=~/.agents/skills/agent-resource-manager/scripts/arm.py
python3 "$ARM" scan
python3 "$ARM" projects --json
python3 "$ARM" ports --check 3000
python3 "$ARM" report --json
```

Process and Git labels are pseudonymous by default. You can show exact local paths with `--show-paths`. Never share that output without redaction. Unknown and active processes stay protected.

| Command | What it shows |
| --- | --- |
| `scan` | Development processes, CPU, RSS, parent chain and known launcher |
| `projects` | Attribution and totals grouped by Git repository and worktree |
| `ports --check PORT` | Visible TCP listeners and an IPv4 loopback bind check |
| `report` | Process inventory and macOS CPU, memory pressure, compression and Swap measurements when available |

## Manage an isolated task

```sh
python3 "$ARM" start --task demo --cwd . -- python3 -m http.server 0 --bind 127.0.0.1
python3 "$ARM" finish JOB_ID
python3 "$ARM" dry-run JOB_ID
python3 "$ARM" cleanup JOB_ID --confirm PLAN_TOKEN
```

Use the returned job ID and one-time token, and authorize the exact candidate before cleanup. Only start the server from a directory safe to serve over loopback. If a product already offers a graceful shutdown command, use that supported command first. A managed job is an independently started local direct child with a short-lived approval token. The supervisor refuses changed identity, newly changed ports, visible descendants or a missing completion marker. It uses SIGTERM and waits, with no forced escalation.

## Limits and removal

Listener inventory sees TCP sockets available to the account. The bind probe checks an IPv4 loopback address only. Project attribution is based on CWD and Git worktrees or a registered launch. Matching names, low CPU and process age cannot prove obsolescence. Summed RSS may count shared pages multiple times and differs from system memory reclaimed.

Stop eligible test jobs through the workflow or use the owning tool's shutdown path. Then move the installed Skill folder out of the user skills directory. State and private logs live under `~/.local/state/agent-resource-manager` or the chosen `ARM_STATE`. Removing the Skill does not terminate jobs; keep their state until they have exited.

Run tests with `python3 tests/test_arm.py` from the source package on macOS. The integration fixture needs Node.js. Set `ARM_CHROMIUM` to an existing headless Chromium executable for the optional live-browser case.

## Actual example

This screenshot formats the output of a local synthetic fixture. Its PIDs and RSS values are test observations.

![Redacted isolated scan excerpt](docs/terminal-example.png)

The test closed two of six sampled processes. The median of the summed process RSS across three samples fell from 220.1 MiB to 153.3 MiB, about **30.4% within the isolated fixture**. The system free-memory indicator stayed at 36% during that run.
