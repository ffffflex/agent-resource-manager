#!/usr/bin/env python3
"""Agent Resource Manager for macOS. The default command is read-only."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

import inspect_mac as mac
import managed


def inventory(show_paths=False):
    all_rows = mac.process_rows()
    scanner_pids = {os.getpid()} | mac.children_of(all_rows, os.getpid())
    own = {pid: row for pid, row in all_rows.items()
           if row["uid"] == os.getuid() and pid not in scanner_pids}
    registered = managed.registered()
    dev = {}
    for pid, row in own.items():
        ancestors = list(mac.ancestor_chain(own, row))
        launcher = next((item["tool"] for item in ancestors if item["family"] == "Agent"), None)
        parent_job = next((registered[item["pid"]] for item in ancestors if item["pid"] in registered), None)
        if row["family"] or launcher or pid in registered or parent_job:
            row["family"] = row["family"] or "Child process"
            row["tool"] = row["tool"] or row["family"]
            row["launcher"] = launcher or ("managed task" if parent_job or pid in registered else "unknown")
            row["ancestor_pids"] = [item["pid"] for item in ancestors]
            dev[pid] = row
    mac.enrich_tools(dev)
    listener_map, listener_visible = mac.listener_snapshot()
    own_listeners = [pid for pid in listener_map if pid in own]
    cwd_map, cwd_visible = mac.cwd_snapshot(sorted(set(dev) | set(own_listeners)))
    git_cache, keys, projects = {}, {}, {}
    ordered = sorted(set(dev) | set(own_listeners))
    for pid in ordered:
        current = own[pid]
        job = registered.get(pid)
        cwd = cwd_map.get(pid)
        git_root = mac.git_project(cwd, git_cache)
        scope = git_root[0] if git_root else job["cwd"] if job and cwd == job["cwd"] else None
        evidence = "git-worktree-cwd" if git_root else "managed-launch-cwd" if scope else "unconfirmed"
        key = git_root[1] if git_root else scope
        if key not in keys and key is not None:
            keys[key] = f"Project {len(keys)+1:02d}"
        label = keys.get(key, "Unknown")
        current.update(project=label, attribution=evidence, cwd_visibility="available" if cwd else "unavailable",
                       listeners=listener_map.get(pid, []))
        if show_paths:
            current.update(cwd=cwd, worktree=scope, git_common_dir=git_root[1] if git_root else None)
        if pid not in dev:
            continue
        current.update(job=job["job"] if job else None,
                       lifecycle=job["state"] if job else "unmanaged",
                       status="finished-review" if job and job["state"] == "finished" else
                       "active-protected" if job else "observe-only",
                       cleanup_eligibility="requires-live-preview" if job and job["state"] == "finished" else "protected")
        project = projects.setdefault(label, {"project": label, "processes": 0, "confirmed": label != "Unknown",
                                              "rss_kib_sum": 0, "cpu_pct_sum": 0, "listener_ports": set()})
        project["processes"] += 1
        project["rss_kib_sum"] += current["rss_kib"]
        project["cpu_pct_sum"] += current["cpu_pct"]
        project["listener_ports"].update(item["port"] for item in current["listeners"])
    for project in projects.values():
        project["cpu_pct_sum"] = round(project["cpu_pct_sum"], 1)
        project["listener_ports"] = sorted(project["listener_ports"])
    groups = defaultdict(list)
    for pid, row in dev.items():
        for item in row["listeners"]:
            if row["project"] != "Unknown" and item["bind"] == "loopback":
                groups[(row["project"], row["tool"])].append((pid, item["port"]))
    duplicate = [{"project": project, "tool": tool, "pids": sorted({a for a, _ in values}),
                  "ports": sorted({b for _, b in values}), "status": "compare-purpose-and-configuration"}
                 for (project, tool), values in groups.items()
                 if len({a for a, _ in values}) > 1 and len({b for _, b in values}) > 1]
    port_rows = [{"pid": pid, "project": own.get(pid, {}).get("project", "Unknown"),
                  "tool": dev.get(pid, {}).get("tool", "unclassified"),
                  "listeners": items}
                 for pid, items in sorted(listener_map.items()) if items]
    return {"processes": list(dev.values()), "projects": list(projects.values()), "listeners": port_rows,
            "possible_duplicates": duplicate, "development_count": len(dev),
            "confirmed_project_count": sum(row["confirmed"] for row in projects.values()),
            "finished_review_count": sum(row["status"] == "finished-review" for row in dev.values()),
            "visibility": {"cwd_query_complete": cwd_visible, "listener_query_complete": listener_visible,
                           "scope": "same-user process inventory; listeners visible to current account"}}


def fmt(row):
    ports = ",".join(str(entry["port"]) for entry in row["listeners"]) or "—"
    return (f'{row["pid"]:>6}  {row["ppid"]:>6}  {row["tool"]:<14} '
            f'{row["cpu_pct"]:>5.1f}  {row["rss_kib"]/1024:>7.1f}  {ports:<11} '
            f'{row["project"]:<11} {row["status"]}  {row["elapsed"]}')


def display(data, mode):
    if mode == "ports":
        for row in data["listeners"]:
            print(f'PID {row["pid"]:>6}  {row["project"]:<12} {row["tool"]:<14} ' +
                  ", ".join(f'{entry["port"]}/{entry["bind"]}' for entry in row["listeners"]))
        for result in data.get("port_checks", []):
            print(f'PORT {result["port"]}  {result["status"]}')
        print("Check listener owner before sharing a service or choosing another port.")
    else:
        print(f'{data["development_count"]} development processes | '
              f'{data["confirmed_project_count"]} projects | {data["finished_review_count"]} finished to review')
        if mode != "projects":
            print("   PID    PPID  PROCESS           CPU%  RSS MiB  TCP PORT     PROJECT     STATE  ELAPSED")
            for row in data["processes"]:
                print(fmt(row))
                if row.get("cwd"):
                    print(f'        cwd {row["cwd"]}')
        for row in data["projects"]:
            print(f'{row["project"]:<12} {row["processes"]:>3} processes  '
                  f'{row["rss_kib_sum"]/1024:>8.1f} MiB summed RSS')
        for row in data["possible_duplicates"]:
            print(f'{row["project"]} has multiple {row["tool"]} listeners. Compare purpose before reusing or stopping.')
        if "system" in data:
            print(json.dumps(data["system"], ensure_ascii=False))
    if not data["visibility"]["listener_query_complete"]:
        print("Listener visibility is partial for this account.", file=sys.stderr)


def port_number(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("Expected TCP port 1–65535")
    return number


def main():
    os.umask(0o077)
    if sys.platform != "darwin":
        raise RuntimeError("This release is verified on macOS only")
    if os.getuid() == 0:
        raise RuntimeError("Run as your normal macOS user")
    if len(sys.argv) > 1 and sys.argv[1] == "_supervise":
        managed.serve(sys.argv[2], sys.argv[3], sys.argv[4:])
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode")
    for name in ("scan", "report", "ports", "projects"):
        command = sub.add_parser(name)
        command.add_argument("--json", action="store_true")
        command.add_argument("--show-paths", action="store_true", help="local-only CWD and Git paths")
        if name == "ports":
            command.add_argument("--check", type=port_number, action="append", default=[])
    start = sub.add_parser("start")
    start.add_argument("--task", required=True, help="short label for the task")
    start.add_argument("--cwd", default=".")
    start.add_argument("argv", nargs=argparse.REMAINDER)
    sub.add_parser("finish").add_argument("job")
    sub.add_parser("dry-run").add_argument("job")
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("job")
    cleanup.add_argument("--confirm", required=True)
    args = parser.parse_args()
    mode = args.mode or "scan"
    if mode == "start":
        argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        result = managed.start(args.task, argv, str(Path(args.cwd).resolve(strict=True)))
        print(json.dumps(result))
        return 0
    if mode in {"finish", "dry-run", "cleanup"}:
        result = managed.send(args.job, {"finish": "finish", "dry-run": "preview", "cleanup": "stop"}[mode],
                              getattr(args, "confirm", None))
        print(json.dumps(result))
        return 0 if result["status"] in {"finished", "dry-run", "exited"} else 1
    data = inventory(getattr(args, "show_paths", False))
    if mode == "ports":
        snapshot = {row["pid"]: row["listeners"] for row in data["listeners"]}
        data["port_checks"] = [mac.port_probe(port, snapshot, data["visibility"]["listener_query_complete"])
                               for port in args.check]
    if mode == "report":
        data["system"] = mac.system_stats()
        data["platform"] = {"version": platform.mac_ver()[0], "arch": platform.machine()}
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        display(data, mode)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        # System exception text can contain a private path or command argument.
        detail = str(error) if type(error) in {RuntimeError, ValueError} else "Local operation unavailable"
        print(f"Agent Resource Manager: {detail}", file=sys.stderr)
        sys.exit(2)
