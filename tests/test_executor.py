"""Transport: literal argv, master-only preflight, status mapping, detection."""

import errno
import io
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, suppress
from pathlib import Path
from unittest.mock import patch

from fakes import SRC, install_fake_ssh, marlowe_site, real_ssh
from fakes.fake_ssh import BANNER

sys.path.insert(0, str(SRC))
from sherlock_kit import config, executor, sites
from sherlock_kit.errors import ShkError

PREFIX = [
    "-T",
    "-oBatchMode=yes",
    "-oRemoteCommand=none",
    "-oConnectTimeout=15",
    "-oConnectionAttempts=1",
    "-oStrictHostKeyChecking=yes",
    "-oUpdateHostKeys=no",
    "-oControlMaster=no",
    "-oPermitLocalCommand=no",
    "-oClearAllForwardings=yes",
    "-oForwardAgent=no",
    "-oProxyCommand=false",
]
CHECK = ["-O", "check", "-oBatchMode=yes", "-oProxyCommand=false"]
ARGV = ["printf", "", "a b", "'quote'", "$(id)", "a;b", "new\nline", "*", "--flag"]
SSH = real_ssh()


class SshExecutorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.fake = install_fake_ssh(temporary.name)
        self.ssh = executor.SshExecutor(
            "sherlock-plain", ssh=str(self.fake.path), command_timeout=10
        )
        self.dtn = executor.SshExecutor("sherlock-dtn", data=True, ssh=str(self.fake.path))

    def knobs(self, **values):
        environment = patch.dict(os.environ, self.fake.env(**values))
        environment.start()
        self.addCleanup(environment.stop)

    def test_literal_argv_exact_prefix_and_banner_moved_to_stderr_once(self):
        self.knobs(FAKE_SSH_MODE="echo")
        err = io.StringIO()
        with patch.object(executor, "_reminded", set()), redirect_stderr(err):
            result, again = self.ssh.run(ARGV), self.ssh.run(ARGV)
        self.assertEqual((result.status, result.returncode, result.stderr), ("complete", 0, ""))
        self.assertEqual(again.stderr, "")
        self.assertEqual(err.getvalue(), BANNER + "\n")
        self.assertEqual(json.loads(result.stdout), ARGV)
        check, dial = self.fake.calls()[:2]
        self.assertEqual(check, [*CHECK, "sherlock-plain"])
        self.assertEqual(dial[:-1], [*PREFIX, "sherlock-plain"])
        self.assertEqual(shlex.split(dial[-1]), ARGV)

    def test_no_master_never_dials(self):
        self.knobs(FAKE_SSH_MASTER="none")
        for ex, hint in ((self.ssh, "ssh sherlock-plain"), (self.dtn, "ssh -fN sherlock-dtn")):
            with self.subTest(host=ex.host), self.assertRaises(ShkError) as caught:
                ex.run(["hostname"], mutation=True)
            self.assertEqual((caught.exception.code, caught.exception.token), (4, "auth_required"))
            self.assertEqual(caught.exception.hint, hint)
            self.assertIn("Ask the user", caught.exception.message)
        with self.assertRaises(ShkError):
            self.dtn.rsync_args("/scratch/x")
        self.assertTrue(self.fake.calls())
        self.assertTrue(all(call[:2] == ["-O", "check"] for call in self.fake.calls()))

    def test_unconfigured_master_does_not_ask_for_a_login(self):
        self.knobs(FAKE_SSH_MASTER="unconfigured")
        self.assertEqual(
            executor.master_status("sherlock-plain", str(self.fake.path))[0], "not_configured"
        )
        with self.assertRaises(ShkError) as caught:
            self.ssh.run(["hostname"])
        self.assertEqual((caught.exception.code, caught.exception.token), (4, "unavailable"))
        self.assertIn("ControlPath", caught.exception.hint)
        self.assertIn("No ControlPath specified", caught.exception.message)
        self.assertTrue(all(call[:2] == ["-O", "check"] for call in self.fake.calls()))

    def test_missing_ssh_is_unreachable(self):
        ex = executor.SshExecutor("sherlock-plain", ssh=str(Path(self.fake.bin) / "absent"))
        with self.assertRaises(ShkError) as caught:
            ex.run(["hostname"])
        self.assertEqual((caught.exception.code, caught.exception.token), (4, "unavailable"))

    def test_local_master_denial_never_requests_login_or_dials(self):
        for mode in ("denied", "blocked"):
            with self.subTest(mode=mode):
                self.knobs(FAKE_SSH_MASTER=mode)
                for ex in (self.ssh, self.dtn):
                    with self.assertRaises(ShkError) as caught:
                        ex.run(["hostname"], mutation=True)
                    self.assertEqual(
                        (caught.exception.code, caught.exception.token), (4, "unavailable")
                    )
                    self.assertIn("inaccessible", caught.exception.message)
                    self.assertIn("per-command approval", caught.exception.hint)
                    self.assertNotIn(f"ssh {ex.host}", caught.exception.hint)
                with self.assertRaises(ShkError):
                    self.dtn.rsync_args("/scratch/x")
        self.assertTrue(all(call[:2] == ["-O", "check"] for call in self.fake.calls()))

    def test_check_timeout_and_other_failures_do_not_claim_master_absent(self):
        cases = (
            (subprocess.TimeoutExpired("ssh", 10), "timeout"),
            (PermissionError(13, "Permission denied"), "inaccessible"),
            (OSError(24, "Too many open files"), "unavailable"),
        )
        for failure, state in cases:
            with self.subTest(state=state), patch("subprocess.run", side_effect=failure):
                self.assertEqual(executor.master_status("sherlock-plain")[0], state)
                with self.assertRaises(ShkError) as caught:
                    self.ssh.preflight()
                self.assertEqual(caught.exception.token, "unavailable")
        for stderr in (
            b"mux_client_hello_exchange: read failed",
            b"/home/u/.ssh/config: line 4: Bad configuration option: usekeychain",
        ):
            result = subprocess.CompletedProcess([], 255, b"", stderr)
            with self.subTest(stderr=stderr), patch("subprocess.run", return_value=result):
                self.assertEqual(executor.master_status("sherlock-plain")[0], "unavailable")

    def test_status_mapping(self):
        cases = [
            ("disconnect", False, "unavailable"),
            ("disconnect", True, "unknown"),
            ("hang", False, "timeout"),
            ("hang", True, "unknown"),
        ]
        for mode, mutation, status in cases:
            with self.subTest(mode=mode, mutation=mutation):
                self.knobs(FAKE_SSH_MODE=mode, FAKE_SSH_HANG="5")
                timeout = 0.5 if mode == "hang" else None  # else the executor's 10 s
                result = self.ssh.run(["true"], mutation=mutation, timeout=timeout)
                self.assertEqual(result.status, status)
        self.knobs(FAKE_SSH_MODE="exec")
        failed = self.ssh.run(["sh", "-c", "echo boom >&2; exit 3"])
        self.assertEqual((failed.status, failed.returncode, failed.stderr), ("failed", 3, "boom\n"))
        denied = "echo 'find: x: Permission denied' >&2; exit 255"  # the remote program's own text
        self.assertEqual(self.ssh.run(["sh", "-c", denied]).status, "unavailable")
        dials = [call for call in self.fake.calls() if "-O" not in call]
        # No run dials twice; a hanging fake killed while it starts records no dial.
        self.assertLessEqual(len(dials), len(cases) + 2)

    def test_stdin_and_run_program(self):
        self.knobs(FAKE_SSH_MODE="exec")
        self.assertEqual(self.ssh.run(["wc", "-c"], stdin=b"abc\ndef").stdout.strip(), "7")
        self.assertEqual(self.ssh.run(["cat"], stdin=b"text").stdout, "text")
        result = executor.run_program(self.ssh, "doctor", [])
        self.assertEqual(result.status, "complete")
        self.assertIn("SHK_END", result.stdout.splitlines())
        words = shlex.split(self.fake.calls()[-1][-1])
        self.assertEqual((words[:2], words[3]), (["sh", "-c"], "shk-doctor"))
        self.assertEqual(words[2], executor.program_text("doctor"))

    def test_rsync_args(self):
        self.knobs()
        options, target = self.dtn.rsync_args("/scratch/users/u/a b")
        self.assertEqual(options, ["-e", shlex.join([str(self.fake.path), *PREFIX])])
        self.assertEqual(target, "sherlock-dtn:/scratch/users/u/a b")


@unittest.skipUnless(SSH, "OpenSSH client not installed")
class RealOpenSshTests(unittest.TestCase):
    """Real OpenSSH, no network: -F points at a temporary config whose ProxyCommand only leaves a marker."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.marker = self.tmp / "cold-dial"
        (self.tmp / "config").write_text(
            "Host sherlock-plain\n  HostName shk-test.invalid\n  ControlPath /nonexistent-shk-test/%C\n"
            f"  ProxyCommand /bin/sh -c 'echo cold > {self.marker}; exit 1'\n"
            "Host no-control-path\n  HostName shk-test.invalid\n",
            encoding="utf-8",
        )

    def wrapper(self, name, claim_master):
        path = self.tmp / name
        check = 'case " $* " in *" -O check "*) exit 0;; esac\n' if claim_master else ""
        path.write_text(
            f"#!/bin/sh\n{check}exec {shlex.quote(SSH)} -F "
            f'{shlex.quote(str(self.tmp / "config"))} "$@"\n',
            encoding="utf-8",
        )
        path.chmod(0o755)
        return str(path)

    def test_master_gone_after_check_never_cold_dials(self):
        ex = executor.SshExecutor(
            "sherlock-plain", ssh=self.wrapper("stale", True), command_timeout=20
        )
        for mutation, status in ((False, "unavailable"), (True, "unknown")):
            with self.subTest(mutation=mutation):
                self.assertEqual(ex.run(["true"], mutation=mutation).status, status)
                self.assertFalse(self.marker.exists(), "ssh fell back to a fresh connection")

    def test_master_states_from_the_real_client(self):
        ssh = self.wrapper("plain", False)
        self.assertEqual(executor.master_status("sherlock-plain", ssh)[0], "none")
        state, detail = executor.master_status("no-control-path", ssh)
        self.assertEqual(state, "not_configured")
        self.assertIn("ControlPath", detail)
        self.assertFalse(self.marker.exists())

    def test_a_master_that_closes_the_check_never_makes_it_dial(self):
        with (self.tmp / "config").open("a") as stream:
            stream.write(
                f"Host closing-master\n  HostName shk-test.invalid\n  ControlPath {self.tmp}/socket\n"
                f"  ProxyCommand /bin/sh -c 'echo cold > {self.marker}; exit 1'\n"
            )

        def hang_up():
            master.accept()[0].close()

        with socket.socket(socket.AF_UNIX) as master:
            master.bind(str(self.tmp / "socket"))
            master.listen()
            threading.Thread(target=hang_up, daemon=True).start()
            state, detail = executor.master_status("closing-master", self.wrapper("plain", False))
        self.assertEqual(state, "unavailable", detail)
        self.assertFalse(self.marker.exists(), "ssh -O check went on to a fresh connection")

    @unittest.skipIf(os.geteuid() == 0, "root can traverse a mode-000 directory")
    def test_inaccessible_control_path_is_local_denial(self):
        denied = self.tmp / "denied"
        denied.mkdir()
        with (self.tmp / "config").open("a") as stream:
            stream.write(
                f"Host blocked-socket\n  ControlPath {denied}/socket\n  ProxyCommand false\n"
            )
        denied.chmod(0)
        self.addCleanup(denied.chmod, 0o700)
        ssh = self.wrapper("denied-ssh", False)
        state, detail = executor.master_status("blocked-socket", ssh)
        self.assertEqual(state, "inaccessible")
        self.assertIn("Permission denied", detail)
        self.assertFalse(self.marker.exists())


def _alive(pid: int) -> bool:
    """True while pid runs; a zombie (killed, not yet reaped) or a vanished pid is not alive.

    /proc alone decides: kill(pid, 0) also succeeds for a zombie, which systemd may reap
    between two checks. Without procfs a zombie counts as alive until it is reaped.
    """
    try:
        if not Path("/proc/self").is_dir():
            return os.kill(pid, 0) is None
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (FileNotFoundError, ProcessLookupError):
        return False


def _describe(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/stat").read_text().strip()
    except OSError as exc:
        return f"no /proc entry ({exc})"


def _kill(pid: int) -> None:
    with suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


class LocalExecutorTests(unittest.TestCase):
    def test_local_runs_argv_directly(self):
        ex = executor.LocalExecutor(command_timeout=10)
        self.assertEqual(ex.kind, "local")
        self.assertEqual(ex.run(["sh", "-c", 'printf %s "$1"', "x", "a b"]).stdout, "a b")
        self.assertEqual(ex.run(["sh", "-c", "exit 255"]).status, "failed")
        self.assertEqual(ex.run(["sh", "-c", "exit 1"], mutation=True).status, "unknown")
        self.assertEqual(ex.run(["sleep", "5"], timeout=0.3).status, "timeout")
        self.assertEqual(ex.run(["sleep", "5"], timeout=0.3, mutation=True).status, "unknown")
        self.assertEqual(ex.run(["definitely-not-a-command-shk"]).status, "unavailable")
        self.assertIn("SHK_END", executor.run_program(ex, "doctor").stdout)
        with self.assertRaises(ShkError) as caught:
            ex.rsync_args("/scratch/x")
        self.assertEqual(caught.exception.code, 3)

    def test_timeout_kills_the_whole_process_group(self):
        ex = executor.LocalExecutor(command_timeout=10)
        started = time.monotonic()
        stubborn = 'trap "" TERM; sleep 30 & echo $!; wait; echo late'
        result = ex.run(["sh", "-c", stubborn], timeout=0.5)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result.status, "timeout")
        grandchild = int(result.stdout)
        self.addCleanup(_kill, grandchild)
        deadline = time.monotonic() + 5
        while _alive(grandchild) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(
            _alive(grandchild), f"sleep outlived the timed-out sh -c: {_describe(grandchild)}"
        )

    def test_a_group_of_zombies_on_macos_keeps_the_outcome_of_a_timeout(self):
        def killpg(group, number, real=os.killpg):
            if number == signal.SIGKILL:  # SIGTERM has ended every member
                raise PermissionError(errno.EPERM, "Operation not permitted")
            real(group, number)

        ex = executor.LocalExecutor()
        for mutation, status in ((False, "timeout"), (True, "unknown")):
            with self.subTest(mutation=mutation), patch.object(executor.os, "killpg", killpg):
                result = ex.run(["sleep", "5"], timeout=0.3, mutation=mutation)
                self.assertEqual((result.status, result.stderr), (status, ""))

    def test_an_interrupt_kills_the_process_group_and_stdin_stays_the_callers(self):
        # A caller's `while read task; do shk status ...; done` keeps the rest of its list.
        # The sh gets its line only after Popen has returned, so the pid file means "running".
        script = (
            "import sys; from sherlock_kit.executor import LocalExecutor; ex = LocalExecutor(); "
            "ex.run(['cat']); print(sys.stdin.readline(), end='', flush=True); "
            "ex.run(['sh', '-c', 'read go; sleep 30 & echo $! >\"$1\"; wait', 'sh', sys.argv[1]], "
            "stdin=b'go\\n')"
        )
        with tempfile.TemporaryDirectory() as tmp:
            pid = Path(tmp) / "pid"
            with subprocess.Popen(
                [sys.executable, "-B", "-c", script, str(pid)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={**os.environ, "PYTHONPATH": str(SRC)},
                text=True,
            ) as shk:
                shk.stdin.write("task-2\n")
                shk.stdin.close()
                self.assertEqual(shk.stdout.readline(), "task-2\n")
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and not (pid.exists() and pid.read_text()):
                    time.sleep(0.05)
                shk.send_signal(signal.SIGINT)
                self.assertNotEqual(shk.wait(timeout=30), 0)
            grandchild = int(pid.read_text())
        self.addCleanup(_kill, grandchild)
        deadline = time.monotonic() + 5
        while _alive(grandchild) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(
            _alive(grandchild), f"sleep outlived the interrupt: {_describe(grandchild)}"
        )

    def test_check(self):
        result = executor.Result
        self.assertEqual(executor.check(result("complete", "x"), "read").stdout, "x")
        for status, code in (("unavailable", 4), ("timeout", 4), ("failed", 1)):
            with self.subTest(status=status), self.assertRaises(ShkError) as caught:
                executor.check(result(status, "", "tail\n", 9), "status")
            self.assertEqual(caught.exception.code, code)


class SherlockTextTests(unittest.TestCase):
    """Sherlock's texts of the messages that name the site or an shk command, byte for byte."""

    def test_check_texts(self):
        cases = {
            "unavailable": (4, "query: Sherlock unreachable. tail", "run shk doctor"),
            "timeout": (
                4,
                "query: no complete reply within the timeout. tail",
                "run shk doctor --remote; if that times out too, the connection behind the master is "
                "dead: ask the user to close it with ssh -O exit HOST and to open it again; if "
                "doctor --remote answers, retry once after a minute, then raise command_timeout in "
                "the project config",
            ),
            "failed": (1, "query: exit 9. tail", None),
        }
        for status, (code, message, hint) in cases.items():
            with self.subTest(status=status), self.assertRaises(ShkError) as caught:
                executor.check(executor.Result(status, "", "tail\n", 9), "query")
            error = caught.exception
            self.assertEqual((error.code, error.message, error.hint), (code, message, hint))

    def test_master_hints(self):
        login = "ssh sherlock-plain"
        self.assertEqual(executor.master_hint("none", "sherlock-plain"), login)
        self.assertEqual(
            executor.master_hint("none", "sherlock-dtn", data=True), "ssh -fN sherlock-dtn"
        )
        self.assertEqual(executor.master_hint("ssh_missing", "sherlock-plain"), "install OpenSSH")
        for state in ("timeout", "unavailable"):
            self.assertEqual(
                executor.master_hint(state, "sherlock-plain"),
                "run shk doctor; inspect the local SSH check failure before requesting a new login",
            )
        self.assertEqual(
            executor.master_hint("not_configured", "sherlock-plain"),
            "set ControlMaster auto, ControlPersist yes and ControlPath ~/.ssh/%C for "
            "sherlock-plain in ~/.ssh/config, then run: ssh sherlock-plain",
        )

    def test_transfer_refusal_on_sherlock(self):
        with self.assertRaises(ShkError) as caught:
            executor.LocalExecutor().rsync_args("/scratch/x")
        self.assertEqual(
            (caught.exception.code, caught.exception.payload()),
            (
                3,
                {
                    "ok": False,
                    "error": "transfer_on_sherlock",
                    "message": "push and pull of /scratch/x start from the workstation; never "
                    "ssh to a DTN from Sherlock",
                    "hint": "the data is already here; copy large trees in a Slurm job",
                },
            ),
        )


class SiteTransportTests(unittest.TestCase):
    """The site an executor knows decides the argv, the texts and the transfer refusal."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.fake = install_fake_ssh(temporary.name)
        environment = patch.dict(os.environ, self.fake.env(FAKE_SSH_MODE="echo"))
        environment.start()
        self.addCleanup(environment.stop)

    def dialled(self, site, *args):
        ex = executor.SshExecutor(site.control_host, ssh=str(self.fake.path), site=site)
        with redirect_stderr(io.StringIO()):
            result = executor.run_program(ex, "doctor", list(args))
        self.assertEqual((result.status, result.site), ("complete", site))
        check, dial = self.fake.calls()[-2:]
        self.assertEqual(check, [*CHECK, site.control_host])
        self.assertEqual(dial[:-1], [*PREFIX, site.control_host])
        self.assertEqual(json.loads(result.stdout), shlex.split(dial[-1]))
        return json.loads(result.stdout)

    def test_sherlock_argv_is_the_program_and_its_arguments_only(self):
        doctor = executor.program_text("doctor")
        self.assertEqual(self.dialled(sites.SHERLOCK), ["sh", "-c", doctor, "shk-doctor"])
        self.assertEqual(
            self.dialled(sites.SHERLOCK, "a b", ""), ["sh", "-c", doctor, "shk-doctor", "a b", ""]
        )

    def test_marlowe_argv_carries_the_prelude_and_its_slurm_environment(self):
        text = executor.program_text("site-env") + executor.program_text("doctor")
        slurm = [sites.MARLOWE.slurm.bin, sites.MARLOWE.slurm.conf]
        self.assertEqual(
            self.dialled(sites.MARLOWE, "a b"), ["sh", "-c", text, "shk-doctor", *slurm, "a b"]
        )

    def test_marlowe_texts(self):
        cases = {
            "unavailable": (4, "query: Marlowe unreachable. tail", "run shk --site marlowe doctor"),
            "timeout": (
                4,
                "query: no complete reply within the timeout. tail",
                "run shk --site marlowe doctor --remote; if that times out too, the connection "
                "behind the master is dead: ask the user to close it with ssh -O exit HOST and to "
                "open it again; if doctor --remote answers, retry once after a minute, then raise "
                "command_timeout in the project config",
            ),
        }
        for status, (code, message, hint) in cases.items():
            with self.subTest(status=status), self.assertRaises(ShkError) as caught:
                result = executor.Result(status, "", "tail\n", 9, site=sites.MARLOWE)
                executor.check(result, "query")
            error = caught.exception
            self.assertEqual((error.code, error.message, error.hint), (code, message, hint))
        self.assertEqual(
            executor.master_hint("timeout", "marlowe-plain", site=sites.MARLOWE),
            "run shk --site marlowe doctor; inspect the local SSH check failure before "
            "requesting a new login",
        )
        self.assertEqual(
            executor.master_hint("none", "marlowe-plain", site=sites.MARLOWE), "ssh marlowe-plain"
        )
        self.assertEqual(  # no ControlPersist value: the site suggests a finite one
            executor.master_hint("not_configured", "marlowe-plain", site=sites.MARLOWE),
            "set ControlMaster auto, ControlPersist and ControlPath ~/.ssh/%C for "
            "marlowe-plain in ~/.ssh/config, then run: ssh marlowe-plain",
        )
        with self.assertRaises(ShkError) as caught:
            executor.LocalExecutor(site=sites.MARLOWE).rsync_args("/scratch/m000000/x")
        self.assertEqual(
            (caught.exception.code, caught.exception.payload()),
            (
                3,
                {
                    "ok": False,
                    "error": "transfer_on_marlowe",
                    "message": "push and pull of /scratch/m000000/x: shk transfers to and from "
                    "Marlowe start outside Marlowe (a toolkit choice)",
                    "hint": "the data is already on Marlowe: copy it there with cp or rsync, "
                    "without shk",
                },
            ),
        )

    def test_a_failed_master_check_names_the_site_selector_only_off_sherlock(self):
        with patch.object(executor, "master_status", return_value=("timeout", "slow")):
            for site, shk in ((sites.SHERLOCK, "shk"), (sites.MARLOWE, "shk --site marlowe")):
                ex = executor.SshExecutor(site.control_host, ssh=str(self.fake.path), site=site)
                with self.subTest(site=site.name), self.assertRaises(ShkError) as caught:
                    ex.preflight()
                self.assertTrue(caught.exception.hint.startswith(f"run {shk} doctor; "))


class DetectionTests(unittest.TestCase):
    def kind(self, hostname, override=None, **env):
        return executor.detect(None, override, env, hostname).kind

    def test_detection_order(self):
        self.assertEqual(self.kind("sh02-ln04.stanford.edu"), "local")
        self.assertEqual(self.kind("SH03-LN01"), "local")
        self.assertEqual(self.kind("sh02-ln04", "ssh"), "ssh")
        self.assertEqual(self.kind("lab-ubuntu", "local"), "local")
        self.assertEqual(self.kind("lab-ubuntu", "auto", SHK_EXECUTOR="local"), "local")
        self.assertEqual(self.kind("sh02-ln04", None, SHK_EXECUTOR="ssh"), "ssh")
        self.assertEqual(self.kind("sh02-12n05.int", SLURM_JOB_ID="1"), "local")
        self.assertEqual(self.kind("sh02-12n05.int"), "ssh")
        self.assertEqual(self.kind("anything", SLURM_CLUSTER_NAME="sherlock"), "local")
        self.assertEqual(
            self.kind("marlowe-n01", SLURM_JOB_ID="1", SLURM_CLUSTER_NAME="marlowe"), "ssh"
        )
        self.assertEqual(self.kind("sh02-ln04x"), "ssh")
        self.assertEqual(self.kind("lab-ubuntu"), "ssh")
        self.assertEqual(self.kind("lab-ubuntu", SHK_EXECUTOR=" Local "), "local")
        self.assertEqual(self.kind("sh02-ln04", SHK_EXECUTOR=""), "local")
        with self.assertRaises(ShkError):
            self.kind("lab-ubuntu", SHK_EXECUTOR="remote")

    def test_transfers_never_ssh_from_sherlock(self):
        for override, env, hostname in (
            ("ssh", {}, "sh03-ln01.stanford.edu"),
            (None, {"SHK_EXECUTOR": "ssh", "SLURM_CLUSTER_NAME": "sherlock"}, "x"),
            ("ssh", {"SLURM_JOB_ID": "7"}, "sh02-12n05"),
        ):
            with self.subTest(override=override, env=env, hostname=hostname):
                self.assertEqual(executor.detect(None, override, env, hostname).kind, "ssh")
                data = executor.detect(None, override, env, hostname, data=True)
                self.assertEqual(data.kind, "local")
                with self.assertRaises(ShkError) as caught:
                    data.rsync_args("/scratch/x")
                self.assertEqual(
                    (caught.exception.code, caught.exception.token), (3, "transfer_on_sherlock")
                )

    def test_hosts_and_timeouts_come_from_config(self):
        cfg = config.parse(
            {"control_host": "c", "data_host": "d", "connect_timeout": 7, "command_timeout": 9},
            None,
        )
        control = executor.detect(cfg, "ssh", {}, "x")
        data = executor.detect(cfg, "ssh", {}, "x", data=True)
        self.assertEqual(
            (control.host, control.data, control.connect_timeout, control.command_timeout),
            ("c", False, 7, 9),
        )
        self.assertEqual((data.host, data.data), ("d", True))
        self.assertEqual(executor.detect(None, "ssh", {}, "x").host, "sherlock-plain")

    def test_sherlock_executors_know_their_site(self):
        for override, hostname in ((None, "lab-ubuntu"), (None, "sh02-ln04"), ("local", "x")):
            for data in (False, True):
                found = executor.detect(None, override, {}, hostname, data=data)
                self.assertEqual(found.site, sites.SHERLOCK)


class MarloweDetectionTests(unittest.TestCase):
    """The Marlowe predicate picks the local executor only for an already selected Marlowe."""

    def detect(self, settings, override=None, hostname="login-01", **env):
        return (
            executor.detect(settings, override, env, hostname),
            executor.detect(settings, override, env, hostname, data=True),
        )

    def test_on_marlowe_the_local_executor_serves_marlowe_only(self):
        with marlowe_site(on_cluster=True):
            marlowe = config.defaults(sites.site("marlowe"))
            control, data = self.detect(marlowe)
            self.assertEqual((control.kind, data.kind), ("local", "local"))
            self.assertEqual((control.site.name, data.site.name), ("marlowe", "marlowe"))
            with self.assertRaises(ShkError) as caught:
                data.rsync_args("/scratch/m000000/x")
            self.assertEqual(caught.exception.token, "transfer_on_marlowe")
            forced, data = self.detect(marlowe, "ssh")  # the data role never dials from here
            self.assertEqual(
                (forced.kind, forced.host, data.kind), ("ssh", "marlowe-plain", "local")
            )
            # The same machine with site Sherlock (no configuration) still dials Sherlock.
            for settings in (None, config.DEFAULTS):
                control, data = self.detect(settings, SLURM_CLUSTER_NAME="slurm", SLURM_JOB_ID="1")
                self.assertEqual((control.kind, control.host), ("ssh", "sherlock-plain"))
                self.assertEqual((data.kind, data.host), ("ssh", "sherlock-dtn"))
                self.assertEqual(control.site, sites.SHERLOCK)

    def test_off_marlowe_both_roles_dial_the_login_node_alias(self):
        with marlowe_site(on_cluster=False):
            control, data = self.detect(config.defaults(sites.site("marlowe")), hostname="lab")
            self.assertEqual(  # one alias for both roles: no ssh -fN hint for the data role
                (control.kind, control.host, control.data, data.kind, data.host, data.data),
                ("ssh", "marlowe-plain", False, "ssh", "marlowe-plain", False),
            )
            self.assertEqual(control.site.name, "marlowe")
            # Sherlock's detection facts identify nothing for Marlowe.
            for hostname, env in (
                ("sh02-ln04", {}),
                ("x", {"SLURM_CLUSTER_NAME": "sherlock"}),
                ("sh02-12n05", {"SLURM_JOB_ID": "1"}),
            ):
                control, _ = self.detect(
                    config.defaults(sites.site("marlowe")), hostname=hostname, **env
                )
                self.assertEqual(control.kind, "ssh")
            local, _ = self.detect(config.defaults(sites.site("marlowe")), "local")
            self.assertEqual((local.kind, local.site.name), ("local", "marlowe"))

    def test_a_forced_local_executor_on_another_sites_machine_is_a_mismatch(self):
        marlowe = config.defaults(sites.site("marlowe"))
        with marlowe_site(on_cluster=True):
            for settings in (None, config.DEFAULTS):
                for override, env in (("local", {}), (None, {"SHK_EXECUTOR": "local"})):
                    for data in (False, True):
                        with (
                            self.subTest(settings=settings, override=override, data=data),
                            self.assertRaises(ShkError) as caught,
                        ):
                            executor.detect(settings, override, env, "login-01", data=data)
                        error = caught.exception
                        self.assertEqual((error.code, error.token), (1, "site_mismatch"))
                        self.assertEqual(
                            error.message,
                            "this machine belongs to Marlowe, but the site is Sherlock: "
                            "--executor local (or SHK_EXECUTOR=local) would treat Marlowe's "
                            "Slurm as Sherlock's",
                        )
                        self.assertEqual(
                            error.hint,
                            "pass --site marlowe, or --project-dir DIR where DIR holds the "
                            "Marlowe configuration",
                        )
            control, data = self.detect(marlowe, "local")
            self.assertEqual((control.kind, data.kind), ("local", "local"))
            self.assertEqual((control.site.name, data.site.name), ("marlowe", "marlowe"))
        with marlowe_site(on_cluster=False):
            for hostname in ("lab-ubuntu", "sh02-ln04"):  # a workstation, a Sherlock login node
                control, data = self.detect(None, "local", hostname=hostname)
                self.assertEqual((control.kind, data.kind), ("local", "local"))
                self.assertEqual((control.site, data.site), (sites.SHERLOCK, sites.SHERLOCK))
            with self.assertRaises(ShkError) as caught:
                executor.detect(marlowe, "local", {}, "sh02-ln04")
            self.assertEqual(caught.exception.token, "site_mismatch")
            self.assertTrue(caught.exception.message.startswith("this machine belongs to Sherlock"))
            self.assertTrue(caught.exception.hint.startswith("pass --site sherlock, "))


if __name__ == "__main__":
    unittest.main()
