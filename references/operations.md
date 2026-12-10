# Operations

Flags and subcommands are available with `python3 scripts/arm.py --help`. Run from the skill folder or use its absolute script path. State defaults to `~/.local/state/agent-resource-manager`; `ARM_STATE` selects a separate private directory. The private log for a registered job is written by the child and can contain sensitive application output. Keep it out of commits, reports and screenshots. Never put passwords or tokens on the command line. Use the same `ARM_STATE` for the lifetime of a managed task. Read-only scan creates no state.

| Action | Meaning |
| --- | --- |
| `scan --json` | Same-user development processes plus listener inventory, PPID and nearest known Agent ancestry |
| `projects --json` | Aggregation by Git common directory, or proven managed launch working directory |
| `ports --check 3000` | Visible TCP listeners and a short IPv4 loopback bind check. The port result is point-in-time |
| `report --json` | Inventory plus sampled CPU, load, physical memory, compression, file-backed memory, Swap and free/pressure values when available |
| `dry-run JOB` | Public-safe workflow step only after a human has marked that job finished. Show affected ports; the token is one-time, valid for up to three minutes |
| `cleanup JOB --confirm TOKEN` | Revalidate live identity, listener list, task state and leaves, then SIGTERM the owning supervisor's direct child |

Summed RSS is not reclaimable system RAM and can double count shared pages. Memory Pressure and page/swap figures describe the whole system. A second service on another loopback port can be a duplicate candidate; confirm purpose and bound address. Port probing does not stop or connect to services. Permissions can hide other users' processes and listeners. Missing data is explicitly unavailable.

Registration is independent of any Agent vendor. Use it from authorized shells or prompts in Codex. The same local CLI can be used from Claude Code when installed and allowed. No automatic hook gets trusted or installed by this skill. Codex Stop means a turn ended. It does not certify that a service has finished or can be closed; use the explicit completion workflow. Agent ancestry signals or registry membership can be stale or missing. Cleanup refuses mismatched identity and records left behind by dead supervisors.

If a child ignores SIGTERM, report the timeout and handle it through the owning application's documented control path. A timed-out child and its supervisor remain running by design. Closing or uninstalling the Skill must not terminate them. Finish the relevant jobs separately first.
