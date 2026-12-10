import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "arm.py"
sys.path.insert(0, str(SCRIPT.parent))
import inspect_mac as mac
import managed


class Boundaries(unittest.TestCase):
    def test_pid_reuse_and_exec_identity_mismatch(self):
        child = Mock(pid=123)
        child.poll.return_value = None
        first = (123, 42, 501, 12345, 500, "/test/node")
        for different in ((123, 42, 501, 12345, 501, "/test/node"),
                          (123, 42, 501, 12345, 500, "/test/other")):
            with patch.object(managed, "identity", return_value=different):
                self.assertEqual(managed.current_target(child, first), "identity-mismatch")
        child.terminate.assert_not_called()

    def test_plan_checks_time_token_and_port_changes(self):
        plan = ("approved", 9, [{"port": 40000}])
        for token, ports, now in (("different", plan[2], 8), ("approved", [], 8),
                                  ("approved", plan[2], 10), (None, plan[2], 8)):
            self.assertFalse(managed.verify_plan(plan, token, ports, now))
        self.assertTrue(managed.verify_plan(plan, "approved", plan[2], 8))

    def test_endpoint_parser_hides_addresses_and_rejects_garbage(self):
        self.assertEqual(mac.endpoints(["127.0.0.1:32451", "[::1]:32451", "*:31000",
                                       "10.1.2.3:8090", "anything:12", "*:70000"]),
                         [{"port": 8090, "bind": "interface"}, {"port": 31000, "bind": "wildcard"},
                          {"port": 32451, "bind": "loopback"}])

    def test_resolve_program_before_working_directory_changes(self):
        with patch.object(managed.shutil, "which", return_value="bin/node"):
            expected = os.path.abspath("bin/node")
            self.assertEqual(managed.resolve_program(["bin/node"]), expected)


NODE = """
const {createServer} = require('node:net');
const {Buffer} = require('node:buffer');
const fixtureMemory = Buffer.alloc(12 * 1024 * 1024, 13);
createServer(socket => socket.end('isolated-test'))
  .listen(0, '127.0.0.1', function() {
    require('fs').writeFileSync(process.argv[2], String(this.address().port));
  });
setTimeout(() => process.exit(fixtureMemory[0] === 13 ? 0 : 1), 75000);
"""
IDLE = "import time; time.sleep(75)"
IGNORE = """
import signal, sys, time
from pathlib import Path
def ignore(*_):
    Path(sys.argv[2]).touch()
signal.signal(signal.SIGTERM, ignore)
Path(sys.argv[1]).touch()
for i in range(130):
    if Path(sys.argv[3]).exists():
        break
    time.sleep(.1)
"""


def snapshot_delta(rows, ids):
    by_pid = {row["pid"]: row for row in rows}
    chosen = [by_pid[pid] for pid in ids if pid in by_pid]
    return {"count": len(chosen), "rss_kib": sum(row["rss_kib"] for row in chosen)}


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.08)
    raise AssertionError("Timed out waiting for fixture")


@unittest.skipUnless(sys.platform == "darwin", "macOS integration")
class InstalledWorkflow(unittest.TestCase):
    def test_isolated_mac_workflow(self):
        with tempfile.TemporaryDirectory(prefix="arm-fixture-", dir="/tmp") as temp:
            home = Path(temp)
            alpha, beta, detached = [home / name for name in ("Study-A", "Study-B", "Outside")]
            for project in (alpha, beta, detached):
                project.mkdir()
            for project in (alpha, beta):
                subprocess.run(["/usr/bin/git", "init", "-q", str(project)], check=True)
            worktree = home / "Study-A-Worktree"
            subprocess.run(["/usr/bin/git","-C",str(alpha),"-c","user.name=Flex",
                            "-c","user.email=flex@example.invalid","commit","--allow-empty",
                            "-qm","Synthetic project baseline"], check=True, capture_output=True)
            subprocess.run(["/usr/bin/git","-C",str(alpha),"worktree","add","-q","--detach",
                            str(worktree)], check=True, capture_output=True)
            env = {**os.environ, "ARM_STATE": str(home / "run"), "PYTHONDONTWRITEBYTECODE": "1"}
            node_script = alpha / "server.js"
            node_script.write_text(NODE)
            secret = "SYNTHETIC_PRIVATE_ARGUMENT_" + "45731"
            executable = os.environ.get("ARM_NODE", "node")
            jobs = []

            def arm(*args, status=0, relative_state=False, parse=True):
                cmd = [sys.executable, str(SCRIPT), *map(str, args)]
                snapshot_env = {**env, "ARM_STATE": "run"} if relative_state else env
                proc = subprocess.run(cmd, cwd=home, env=snapshot_env, capture_output=True,
                                      text=True, timeout=35)
                self.assertEqual(proc.returncode, status, proc.stderr)
                self.assertNotIn(secret, proc.stdout + proc.stderr)
                self.assertNotIn(str(home.resolve()), proc.stdout)
                return json.loads(proc.stdout) if parse else proc.stdout

            def start(project, task, *args, relative_state=False):
                value = arm("start", "--task", task, "--cwd", project, "--", *args,
                            relative_state=relative_state)
                record = json.loads((home / "run" / (value["job"] + ".json")).read_text())
                jobs.append((value["job"], record["identity"][0]))
                return jobs[-1]

            unmanaged = subprocess.Popen([sys.executable, "-c", IDLE, secret], cwd=detached)
            browser = None
            browser_checked = False
            try:
                first = start(alpha, "sample-server-a", executable, node_script, home / "a.port", secret)
                second = start(alpha, "sample-server-b", executable, node_script, home / "b.port")
                protected = start(beta, "sample-active", sys.executable, "-c", IDLE)
                idle = start(worktree, "sample-idle", sys.executable, "-c", IDLE, relative_state=True)
                alpha_ids = [first[1], second[1], idle[1]]
                pids = alpha_ids + [protected[1], unmanaged.pid]
                ports = [int(wait_until(lambda: path.read_text() if path.exists() else None))
                         for path in (home/"a.port", home/"b.port")]
                browser_bin = os.environ.get("ARM_CHROMIUM")
                if browser_bin:
                    # The test runner owns this direct child. Use a fresh profile and loopback only.
                    browser = subprocess.Popen([browser_bin, "--headless", "--disable-gpu",
                                                "--disable-background-networking", "--no-first-run",
                                                "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                                                "--user-data-dir=" + str(home/"browser"), "about:blank"],
                                               cwd=beta, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    wait_until(lambda: (home/"browser/DevToolsActivePort").exists())
                    pids.append(browser.pid)
                baseline = arm("report", "--json")
                by_pid = {row["pid"]: row for row in baseline["processes"]}
                self.assertTrue(set(pids).issubset(by_pid))
                self.assertEqual(by_pid[first[1]]["project"], by_pid[idle[1]]["project"])
                self.assertNotEqual(by_pid[first[1]]["project"], by_pid[protected[1]]["project"])
                self.assertEqual(by_pid[unmanaged.pid]["project"], "Unknown")
                self.assertEqual(by_pid[unmanaged.pid]["status"], "observe-only")
                self.assertEqual(arm("start", "--task", "disallowed", "--", "/usr/bin/true",
                                     status=2, parse=False), "")
                if browser:
                    self.assertEqual(by_pid[browser.pid]["family"], "Chromium")
                    self.assertEqual(by_pid[browser.pid]["status"], "observe-only")
                    browser_checked = True
                self.assertTrue(any(set(item["pids"]) == {first[1],second[1]}
                                    for item in baseline["possible_duplicates"]))
                also = arm("ports", "--json", "--check", ports[0])
                self.assertEqual(also["port_checks"][0]["status"], "ipv4-loopback-bind-conflict")
                self.assertIn(first[1], also["port_checks"][0]["visible_listener_pids"])
                self.assertEqual(arm("dry-run", protected[0], status=1)["status"], "task-still-active")
                arm("finish", first[0])
                arm("finish", idle[0])
                preview = [arm("dry-run", job) for job in (first[0], idle[0])]
                self.assertEqual(preview[0]["listeners"], [{"port": ports[0], "bind": "loopback"}])
                self.assertEqual(arm("cleanup", first[0], "--confirm", "invalid", status=1)["status"],
                                 "confirmation-invalid-or-plan-changed")
                samples_before = [snapshot_delta(arm("scan", "--json")["processes"], pids) for _ in range(3)]
                self.assertTrue(all(sample["count"] == len(pids) for sample in samples_before))
                for plan in preview:
                    self.assertEqual(arm("cleanup", plan["job"], "--confirm", plan["confirmation"])["status"], "exited")
                samples_after = [snapshot_delta(arm("scan", "--json")["processes"], pids) for _ in range(3)]
                self.assertTrue(all(sample["count"] == len(pids)-2 for sample in samples_after))
                second_stats = arm("report", "--json")
                also = arm("ports", "--json", "--check", ports[0], "--check", ports[1])
                self.assertEqual([x["status"] for x in also["port_checks"]],
                                 ["ipv4-loopback-bindable-at-sample", "ipv4-loopback-bind-conflict"])

                hung = start(alpha, "sample-timeout", sys.executable, "-c", IGNORE,
                             home/"ready", home/"term", home/"exit")
                wait_until(lambda: (home/"ready").exists())
                arm("finish", hung[0])
                plan = arm("dry-run", hung[0])
                result = arm("cleanup", hung[0], "--confirm", plan["confirmation"], status=1)
                self.assertEqual(result["status"], "exit-timeout-no-escalation")
                self.assertTrue((home/"term").exists())
                self.assertIsNotNone(mac.identity(hung[1]))
                (home/"exit").touch()
                wait_until(lambda: mac.identity(hung[1]) is None)
                fallback = start(alpha, "sample-tree", sys.executable, "-c",
                                 "import subprocess,sys; subprocess.call([sys.executable,'-c','import time; time.sleep(4)'])")
                arm("finish", fallback[0])
                self.assertEqual(arm("dry-run", fallback[0], status=1)["status"], "has-descendants")
                wait_until(lambda: mac.identity(fallback[1]) is None)
                self.assertIsNotNone(mac.identity(protected[1]))
                self.assertIsNone(unmanaged.poll())
                if browser:
                    self.assertIsNone(browser.poll())

                fixture_rows = []
                names = [(first[1], "Sample A", "待清理"), (second[1], "Sample A", "保留"),
                         (idle[1], "Sample A", "待清理"), (protected[1], "Sample B", "保留"),
                         (unmanaged.pid, "未知", "仅观察")]
                if browser:
                    names.append((browser.pid, "Sample B", "保留"))
                arm_export = {
                    "scope": "isolated macOS test",
                    "before": samples_before, "after": samples_after, "closed_count": 2,
                    "sampled_rss_before_kib": median(x["rss_kib"] for x in samples_before),
                    "sampled_rss_after_kib": median(x["rss_kib"] for x in samples_after),
                    "pressure_free_before_pct": baseline["system"]["system_free_pct"],
                    "pressure_free_after_pct": second_stats["system"]["system_free_pct"],
                    "port_released": ports[0], "port_preserved": ports[1],
                    "browser_observed_and_protected": browser_checked,
                    "review_candidates": 2, "confirmed_projects": 2,
                }
                for pid, project, state in names:
                    row = by_pid[pid]
                    fixture_rows.append({"pid": pid, "ppid": row["ppid"], "cpu_pct": row["cpu_pct"],
                                         "rss_kib": row["rss_kib"], "tool": row["tool"],
                                         "project": project, "state": state})
                arm_export["rows"] = fixture_rows
                arm_export["dry_run"] = {k: preview[0][k] for k in
                                       ("pid", "status", "cpu_pct", "rss_kib", "signal", "evidence", "listeners")}
                if os.getenv("ARM_TEST_EVIDENCE"):
                    Path(os.environ["ARM_TEST_EVIDENCE"]).write_text(
                        json.dumps(arm_export, ensure_ascii=False, indent=2) + "\n")
            finally:
                for proc in (browser, unmanaged):
                    if proc and proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=7)
                # Only managed synthetic jobs created and authorized by this fixture.
                for job, pid in jobs:
                    if mac.identity(pid) is None:
                        continue
                    try:
                        arm("finish", job)
                        plan = arm("dry-run", job)
                        arm("cleanup", job, "--confirm", plan["confirmation"])
                    except (AssertionError, KeyError):
                        pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
