"""Task-owned direct children are the sole target of the cleanup operation."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time

from inspect_mac import children_of, classify, identity, listener_snapshot, process_rows

SCRIPT = Path(__file__).with_name("arm.py")
JOB = re.compile(r"[a-f0-9]{16}")
TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
PLAN_SECONDS = 180
EXIT_SECONDS = 3


def state_path():
    value = os.environ.get("ARM_STATE")
    return Path(value).expanduser() if value else Path.home() / ".local/state/agent-resource-manager"


def private_state(create=False):
    path = state_path()
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists() and not create:
        return None
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("State must be an owned, non-symlink directory with mode 0700")
    return path.resolve()


def socket_path(root, job):
    # macOS sockaddr_un has room for at most 103 path bytes before NUL.
    path = str(root / (job + ".sock"))
    if len(os.fsencode(path)) > 103:
        raise ValueError("State path too long for the local socket; use a shorter private ARM_STATE")
    return path


def write_record(root, record):
    path = root / (record["job"] + ".json")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", prefix="." + record["job"], dir=root, delete=False) as out:
            temporary = Path(out.name)
            json.dump(record, out)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def records():
    root = private_state()
    if root is None:
        return []
    result = []
    for file in root.glob("*.json"):
        if file.is_symlink() or not JOB.fullmatch(file.stem):
            continue
        try:
            record = json.loads(file.read_text())
            if record["job"] == file.stem:
                result.append(record)
        except (OSError, ValueError, KeyError):
            continue
    return result


def send(job, action, token=None):
    if not JOB.fullmatch(job):
        raise ValueError("Invalid job ID")
    root = private_state()
    if root is None:
        raise ValueError("No registered jobs")
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(15)
        connection.connect(socket_path(root, job))
        connection.sendall(json.dumps({"action": action, "token": token}).encode() + b"\n")
        with connection.makefile("rb") as stream:
            return json.loads(stream.readline(8192))


def resolve_program(argv):
    executable = shutil.which(argv[0])
    if not executable:
        raise ValueError("Executable not found")
    family, _ = classify(str(Path(executable).resolve()), "")
    args = argv[1:]
    if family not in {"Node.js", "Python", "Java", "FFmpeg", "Chromium"}:
        raise ValueError("Managed start accepts direct Node, Python, Java, FFmpeg or headless browser executables")
    if family == "Chromium" and not ({"--headless", "--headless=new", "--headless=old"} & set(args)
                                    or "headless" in Path(executable).name):
        raise ValueError("A managed browser must run headlessly")
    return os.path.abspath(executable)


def start(task, argv, cwd):
    if not TASK.fullmatch(task) or not argv:
        raise ValueError("Use a short task label and a direct executable after --")
    executable = resolve_program(argv)
    root = private_state(create=True)
    job = secrets.token_hex(8)
    socket_path(root, job)
    record_path = root / (job + ".json")
    write_record(root, {"job": job, "task": task, "cwd": cwd, "state": "launching"})
    with (root / (job + ".log")).open("xb") as log:
        supervisor = subprocess.Popen(
            [sys.executable, str(SCRIPT), "_supervise", job, task, executable, *argv[1:]],
            cwd=cwd, env={**os.environ, "ARM_STATE": str(root)}, stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, start_new_session=True,
        )
    for _ in range(100):
        state = json.loads(record_path.read_text())["state"]
        if state == "active":
            return {"job": job, "status": "registered"}
        if state in {"launch-failed", "registration-failed", "exited"} or supervisor.poll() is not None:
            break
        time.sleep(.035)
    raise RuntimeError(f"Job {job} did not confirm registration; inspect its private record and log")


def current_target(child, expected):
    if child.poll() is not None:
        return "already-exited"
    if identity(child.pid) != expected:
        return "identity-mismatch"
    if children_of(process_rows(timeout=2), child.pid):
        return "has-descendants"
    if identity(child.pid) != expected:
        return "identity-mismatch"
    return None


def launched_identity(child):
    # System launch stubs can exec the real interpreter just after Popen returns.
    last, stable = None, 0
    for _ in range(40):
        if child.poll() is not None:
            break
        fresh = identity(child.pid)
        stable = stable + 1 if fresh and fresh == last else 0
        if stable == 4:
            return fresh
        last = fresh
        time.sleep(.04)
    return None


def verify_plan(plan, token, listeners, now):
    return bool(plan and isinstance(token, str) and
                secrets.compare_digest(plan[0], token) and
                now <= plan[1] and listeners == plan[2])


def serve(job, task, argv):
    if not JOB.fullmatch(job) or not TASK.fullmatch(task):
        raise ValueError("Invalid internal job")
    root = private_state()
    if root is None:
        raise ValueError("State unavailable")
    # Apply independently even when the internal entry point is invoked directly.
    executable = resolve_program(argv)
    address = socket_path(root, job)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(address)
        os.chmod(address, 0o600)
        server.listen(4)
        server.settimeout(.4)
        child = None
        record = {"job": job, "task": task, "cwd": os.getcwd(), "supervisor_pid": os.getpid(),
                  "state": "launching"}
        try:
            child = subprocess.Popen([executable, *argv[1:]], stdin=subprocess.DEVNULL)
            record["pid"] = child.pid
            expected = launched_identity(child)
            if not expected or expected[1:3] != (os.getpid(), os.getuid()):
                raise RuntimeError("Could not establish the new child's identity")
            record.update(identity=expected, state="active")
            write_record(root, record)
            plan = None
            while child.poll() is None:
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                with conn:
                    conn.settimeout(1)
                    try:
                        command = json.loads(conn.makefile("rb").readline(8192))
                        if not isinstance(command, dict):
                            raise ValueError("Invalid command")
                        action = command.get("action")
                        status = current_target(child, expected) if action in {"preview", "stop"} else None
                        result = {"job": job, "pid": child.pid, "task": task}
                        if action == "finish":
                            record["state"], plan = "finished", None
                            write_record(root, record)
                            result["status"] = "finished"
                        elif status:
                            result["status"] = status
                        elif action in {"preview", "stop"} and record["state"] != "finished":
                            result["status"] = "task-still-active"
                        elif action in {"preview", "stop"}:
                            listeners, visible = listener_snapshot(timeout=3)
                            affected = listeners.get(child.pid, [])
                            result["listeners"] = affected
                            if not visible:
                                result["status"] = "listener-visibility-incomplete"
                            elif action == "preview":
                                token = secrets.token_hex(16)
                                plan = (token, time.monotonic() + PLAN_SECONDS, affected)
                                snapshot = process_rows(timeout=2).get(child.pid, {})
                                result.update(status="dry-run", confirmation=token,
                                              expires_in_s=PLAN_SECONDS, signal="SIGTERM",
                                              cpu_pct=snapshot.get("cpu_pct"), rss_kib=snapshot.get("rss_kib"),
                                              impact="The registered process and its listeners will exit",
                                              evidence=["registered-direct-child", "task-marked-finished",
                                                        "matching-start-identity", "no-visible-descendants"])
                            elif not verify_plan(plan, command.get("token"), affected, time.monotonic()):
                                result["status"] = "confirmation-invalid-or-plan-changed"
                            else:
                                plan = None
                                status = current_target(child, expected)
                                if status:
                                    result["status"] = status
                                else:
                                    # This process is its child's sole reaper. If the child exits here,
                                    # its unreaped PID cannot belong to an unrelated process.
                                    try:
                                        child.terminate()
                                        result.update(status="exited", exit_code=child.wait(EXIT_SECONDS))
                                    except subprocess.TimeoutExpired:
                                        result["status"] = "exit-timeout-no-escalation"
                                    except OSError:
                                        result["status"] = "signal-failed"
                        else:
                            result["status"] = "invalid-request"
                        conn.sendall(json.dumps(result).encode() + b"\n")
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                        try:
                            conn.sendall(b'{"status":"local-check-unavailable"}\n')
                        except OSError:
                            pass
            record["state"] = "exited"
            record["exit_code"] = child.returncode
            write_record(root, record)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            record["state"] = "registration-failed" if child is not None else "launch-failed"
            try:
                write_record(root, record)
            except OSError:
                pass  # The parent already reserved the job ID before the launch.
            print("Managed launch or supervision did not complete", file=sys.stderr)
            if child is not None:
                child.wait()
        finally:
            Path(address).unlink(missing_ok=True)


def registered():
    result = {}
    for entry in records():
        if entry["state"] not in {"active", "finished"}:
            continue
        fingerprint = tuple(entry["identity"])
        if identity(fingerprint[0]) == fingerprint:
            result[fingerprint[0]] = entry
    return result
