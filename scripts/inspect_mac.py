"""Read process metadata without retaining command lines or environment variables."""
import ctypes as C
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import subprocess


def run(args, timeout=12):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace", timeout=timeout)


class BSDInfo(C.Structure):
    _fields_ = [
        ("fields", C.c_uint32 * 12), ("comm", C.c_char * 16), ("name", C.c_char * 32),
        ("tail", C.c_uint32 * 6), ("seconds", C.c_uint64), ("micros", C.c_uint64),
    ]


def identity(pid):
    libc = C.CDLL("/usr/lib/libSystem.B.dylib")
    info = BSDInfo()
    if libc.proc_pidinfo(pid, 3, 0, C.byref(info), C.sizeof(info)) != C.sizeof(info):
        return None
    executable = C.create_string_buffer(4096)
    if libc.proc_pidpath(pid, executable, len(executable)) <= 0:
        return None
    return (pid, info.fields[4], info.fields[5], info.seconds, info.micros,
            os.fsdecode(executable.value))


KINDS = (
    ("Agent", r"^(codex(?:-cli)?|claude(?:-code)?|opencode|aider|gemini|cursor-agent)(?:$|[ .-])"),
    ("Chromium", r"chrome|chromium|headless_shell|msedge|firefox|webkitwebprocess"),
    ("Docker", r"(^|[./ ])(?:docker|com\.docker)(?:[./ -]|$)"),
    ("FFmpeg", r"^ff(?:mpeg|probe|play)(?:$|[ .-])"),
    ("Java", r"^java(?:$|[ .-])"),
    ("Python", r"^pythonw?(?:[0-9.]+)?(?:$|[ .-])"),
    ("npm", r"^npm(?:$|[ .-])|^npx(?:$|[ .-])"),
    ("Node.js", r"^node(?:$|[ .-])"),
    ("Development", r"^(vite|next-server|webpack|playwright|remotion|vitest|pytest|jest|xcodebuild|swift-frontend)(?:$|[ .-])"),
)
TOOLS = (
    ("Playwright", r"playwright"), ("Remotion", r"remotion"),
    ("Next.js", r"next-server|[/ ]next(?:[/ ]|$)"), ("Vite", r"[/ ]vite(?:[/ .]|$)|^vite"),
    ("Webpack", r"webpack"), ("Test runner", r"vitest|pytest|jest|xctest|unittest"),
    ("Dev server", r"http\.server|uvicorn|webpack-dev-server|live-server|parcel"),
)


def classify(command, arguments):
    # Arguments influence recognized framework labels only; never include them in output.
    name = Path(command).name.lower()
    for family, pattern in KINDS:
        if re.search(pattern, name):
            if family in {"Node.js", "npm", "Python", "Development"}:
                for label, marker in TOOLS:
                    if re.search(marker, arguments.lower()):
                        return family, label
            return family, family
    return None, None


def process_rows(timeout=10):
    result = run(["/bin/ps", "-ww", "-axo",
                  "pid=,ppid=,uid=,pcpu=,rss=,etime=,lstart=,ucomm="],
                 timeout=timeout)
    if result.returncode:
        raise RuntimeError("Process listing unavailable with current permissions")
    rows = {}
    for line in result.stdout.splitlines():
        cols = line.split(maxsplit=11)
        if len(cols) != 12:
            continue
        pid, parent, uid = map(int, cols[:3])
        family, tool = classify(cols[11], "")
        rows[pid] = {
            "pid": pid, "ppid": parent, "uid": uid, "cpu_pct": float(cols[3]),
            "rss_kib": int(cols[4]), "elapsed": cols[5], "started": " ".join(cols[6:11]),
            "family": family, "tool": tool,
        }
    return rows


def enrich_tools(rows):
    ids = [str(row["pid"]) for row in rows.values()
           if row["family"] in {"Node.js", "Python", "npm", "Development"}]
    if not ids:
        return
    result = run(["/bin/ps", "-ww", "-p", ",".join(ids), "-o", "pid=,command="])
    for line in result.stdout.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and parts[0].isdigit():
            row = rows.get(int(parts[0]))
            if row:
                for label, pattern in TOOLS:
                    if re.search(pattern, parts[1].lower()):
                        row["tool"] = label
                        break


def lsof_fields(args, timeout=15):
    try:
        result = run(["/usr/sbin/lsof", "-nP", *args, "-F0pfn"], timeout=timeout)
    except subprocess.TimeoutExpired:
        return {}, False
    records, pid = {}, None
    for field in result.stdout.split("\0"):
        field = field.lstrip("\n")
        if field.startswith("p") and field[1:].isdigit():
            pid = int(field[1:])
        elif field.startswith("n") and pid:
            records.setdefault(pid, []).append(field[1:])
    available = result.returncode in {0, 1} and not result.stderr
    return records, available


def endpoints(names):
    listeners = set()
    for address in names:
        match = re.fullmatch(r"(\*|(?:[0-9.]+)|(?:\[[0-9a-fA-F:%a-zA-Z0-9._-]+\])):(\d{1,5})", address)
        if match and 1 <= int(match[2]) <= 65535:
            host = match[1]
            loopback = host.startswith("127.") or host == "[::1]"
            listeners.add((int(match[2]), "loopback" if loopback else "wildcard" if host == "*" else "interface"))
    return [{"port": port, "bind": bind} for port, bind in sorted(listeners)]


def listener_snapshot(timeout=15):
    found, available = lsof_fields(["-a", "-iTCP", "-sTCP:LISTEN"], timeout)
    return {pid: endpoints(names) for pid, names in found.items()}, available


def cwd_snapshot(ids):
    if not ids:
        return {}, True
    found, available = lsof_fields(["-a", "-p", ",".join(map(str, ids)), "-d", "cwd"])
    return {pid: paths[0] for pid, paths in found.items() if paths
            and paths[0].startswith("/")}, available


def git_project(cwd, cache):
    if not cwd or not Path(cwd).is_dir():
        return None
    if cwd not in cache:
        try:
            proc = subprocess.run(
                ["/usr/bin/git", "-C", cwd, "rev-parse", "--path-format=absolute",
                 "--show-toplevel", "--git-common-dir"], timeout=2, capture_output=True,
                text=True, errors="replace",
                env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
            )
            lines = proc.stdout.splitlines()
            cache[cwd] = tuple(lines) if proc.returncode == 0 and len(lines) == 2 else None
        except subprocess.TimeoutExpired:
            cache[cwd] = None
    return cache[cwd]


def children_of(rows, pid):
    relatives, frontier = set(), {pid}
    while frontier:
        frontier = {row["pid"] for row in rows.values() if row["ppid"] in frontier}
        frontier -= relatives | {pid}
        relatives.update(frontier)
    return relatives


def ancestor_chain(rows, row):
    seen = {row["pid"]}
    current = row["ppid"]
    while current in rows and current not in seen:
        ancestor = rows[current]
        yield ancestor
        seen.add(current)
        current = ancestor["ppid"]


def port_probe(port, listeners, visibility):
    import socket
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as error:
            import errno
            if error.errno != errno.EADDRINUSE:
                return {"port": port, "status": "probe-unavailable"}
            return {"port": port, "status": "ipv4-loopback-bind-conflict",
                    "visible_listener_pids": sorted(pid for pid, entries in listeners.items()
                                                    if any(item["port"] == port for item in entries))}
    return {"port": port, "status": "ipv4-loopback-bindable-at-sample",
            "listener_visibility": visibility}


def system_stats():
    def sysctl(key):
        value = run(["/usr/sbin/sysctl", "-n", key], timeout=2)
        return value.stdout.strip() if not value.returncode else ""
    physical = sysctl("hw.memsize")
    mem = run(["/usr/bin/vm_stat"], timeout=3).stdout
    page_size = re.search(r"page size of (\d+)", mem)
    pages = {name.lower(): int(amount) for name, amount in
             re.findall(r"^([\w -]+):\s*(\d+)\.", mem, re.M)}
    page = int(page_size[1]) if page_size else 0
    pressure = run(["/usr/bin/memory_pressure", "-Q"], timeout=3)
    free = re.search(r"free percentage:\s*(\d+)%", pressure.stdout)
    swap = sysctl("vm.swapusage")
    state = sysctl("kern.memorystatus_vm_pressure_level")
    cpu = run(["/usr/bin/top", "-l", "2", "-s", "1", "-n", "0", "-stats", "pid"], timeout=5)
    measurement = re.findall(r"CPU usage: ([\d.]+)% user, ([\d.]+)% sys, ([\d.]+)% idle", cpu.stdout)
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "physical_bytes": int(physical) if physical.isdigit() else None,
        "system_free_pct": int(free[1]) if free else None,
        "pressure_level_raw": int(state) if state.isdigit() else None,
        "swap": swap or None,
        "compressed_bytes": page * pages["pages occupied by compressor"]
        if page and "pages occupied by compressor" in pages else None,
        "file_backed_bytes": page * pages["file-backed pages"]
        if page and "file-backed pages" in pages else None,
        "load_1_5_15": list(os.getloadavg()),
        "sampled_cpu_pct": dict(zip(("user", "system", "idle"), map(float, measurement[-1])))
        if len(measurement) > 1 else None,
    }
