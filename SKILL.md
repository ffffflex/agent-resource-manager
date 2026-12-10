---
name: agent-resource-manager
description: Inspect macOS development processes, project ownership, TCP ports and resource pressure. Use for Codex or Claude Code background-process inventory, duplicate local servers or safe cleanup of a completed task's registered children.
---

# Agent Resource Manager

Run `scripts/arm.py` with Python 3.9+ on macOS. Start with `scan` (default), `projects`, `ports --check PORT` or `report`. Use `--json` for structured data. Use `--show-paths` only for local diagnosis. Report filenames, logs and process data privately. A listener or unknown parent is an observation. Low CPU, long uptime and missing parents are insufficient evidence for cleanup.

To manage a new task-owned service, run `start --task LABEL --cwd DIRECTORY -- EXECUTABLE ARG...`. This launches a direct child and returns a job ID. After testing and confirming that the work is complete, run `finish JOB` and then `dry-run JOB`. Show project/task scope, PID, RAM, CPU, listeners, evidence and impact. Wait for explicit authorization for the exact candidate. Use `cleanup JOB --confirm TOKEN` from the current dry run. If it expired or the endpoint changed, get a new plan and authorization. Never infer authority to stop another process from the scan.

The supervisor only handles its own direct child. It validates PID, parent, UID, microsecond start time and executable, refuses visible descendants and stops at SIGTERM timeout. Keep any service the user is using running. For browser or server processes with children, choose the owning tool's reviewed graceful shutdown instead of signaling a tree. Existing jobs remain report-only. Recovery and system assessment are in [operations](references/operations.md).
