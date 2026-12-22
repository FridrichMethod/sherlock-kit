"""shk exec in a subprocess: the two forms, streams, exit statuses, timeouts, sites, executors."""

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fakes import SRC, install_fake_ssh, marlowe_config
from fakes.fake_ssh import BANNER

sys.path.insert(0, str(SRC))
from sherlock_kit import executor, remote_exec, sites

# Runs shk's main() after pinning the packaged site this machine belongs to (argv[1]: a site name,
# or "none" for a workstation) and setting remote_exec constants (argv[2]: NAME=INT,...), so that
# no test depends on the machine it runs on and the backstop tests take seconds.
LAUNCHER = """\
import dataclasses, sys
from sherlock_kit import remote_exec, sites
here, constants = sys.argv.pop(1), sys.argv.pop(1)
for name, record in list(sites.SITES.items()):
    sites.SITES[name] = dataclasses.replace(record, on_cluster=lambda _h, _e, on=name == here: on)
for setting in filter(None, constants.split(",")):
    key, value = setting.split("=")
    setattr(remote_exec, key, int(value))
from sherlock_kit.cli import main
sys.exit(main())
"""
PRINT_ARGV = "import json, sys; print(json.dumps(sys.argv[1:]))"
ARGS = [
    "",
    "a b",
    "'single'",
    '"double"',
    "$HOME",
    "${X:-y}",
    "$(id)",
    "`id`",
    "a;b|c&",
    "new\nline",
    "*",
    "--flag",
    "-",
]
WRAPPER = ["sh", "-c", 'timeout "$@"; exit', "shk-exec", "--kill-after=10s", "120s"]  # over ssh
LOCAL_WRAPPER = ["timeout", "--kill-after=10s", "120s"]  # the local executor's bare timeout
PREFIX = [option.format(1) for option in executor.DIAL]  # connect_timeout = 1
CHECK = ["-O", "check", "-oBatchMode=yes", "-oProxyCommand=false"]
SLURM = sites.MARLOWE.slurm
PRELUDE = executor.program_text("site-env") + 'exec "$@"\n'


def gone(pid):
    """True once pid has exited (a zombie counts: it runs nothing)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()
    return not state or state.startswith("Z")


class ExecCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name).resolve()
        self.fake = install_fake_ssh(self.tmp)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "sherlock-kit.toml").write_text('project = "demo"\nconnect_timeout = 1\n')
        self.marlowe = self.tmp / "marlowe"
        marlowe_config(self.marlowe, connect_timeout="1")
        keep = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("PYTHON", "SHK_", "SHERLOCK_KIT_"))
        }
        self.env = {**keep, **self.fake.env(), "HOME": str(self.home), "PYTHONPATH": str(SRC)}

    def command(self, argv, here="none", constants=""):
        return [sys.executable, "-B", "-c", LAUNCHER, here, constants, *map(str, argv)]

    def shk(self, *argv, text="", stdin=None, here="none", constants="", env=None, **knobs):
        """Run shk; its streams are files, so a process it leaves behind cannot hold them open."""
        stream = {"stdin": stdin} if stdin is not None else {"input": text}
        with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
            done = subprocess.run(
                self.command(argv, here, constants),
                env={**self.env, **(env or {}), **knobs},
                cwd=self.tmp,
                stdout=out,
                stderr=err,
                text=True,
                timeout=60,
                check=False,
                **stream,
            )
            out.seek(0)
            err.seek(0)
            return subprocess.CompletedProcess(done.args, done.returncode, out.read(), err.read())

    def ssh(self, *argv, **options):
        """shk --project-dir PROJECT --executor ssh exec ARGV."""
        return self.shk(
            "--project-dir", self.project, "--executor", "ssh", "exec", *argv, **options
        )

    def dials(self):
        return [call for call in self.fake.calls() if "-O" not in call]

    def remote(self, call):
        """The remote argv of a dial, as the remote shell splits its one command."""
        return shlex.split(call[-1])

    def fake_timeout(self):
        """A `timeout` that never ends its command: it logs its pid and its sleep's, then waits.

        The sleep holds none of shk's streams, so a sleep left alive cannot delay the test's
        read of them; assert_group_gone() finds it instead.
        """
        tools, pids = self.tmp / "fake-timeout", self.tmp / "pids"
        tools.mkdir()
        log = shlex.quote(str(pids))
        (tools / "timeout").write_text(
            f"#!/bin/sh\necho $$ >>{log}\nsleep 30 </dev/null >/dev/null 2>&1 &\n"
            f"echo $! >>{log}\nwait\n",
            encoding="utf-8",
        )
        (tools / "timeout").chmod(0o755)
        return {"PATH": f"{tools}{os.pathsep}{self.env['PATH']}"}, pids

    def logged(self, pids):
        """The pids logged so far, in order."""
        text = pids.read_text(encoding="utf-8") if pids.exists() else ""
        return [int(pid) for pid in text.split()]

    def assert_group_gone(self, pids, count=2):
        found = self.logged(pids)
        self.assertEqual(len(found), count)
        deadline = time.monotonic() + 10
        while not all(gone(pid) for pid in found) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(all(gone(pid) for pid in found), found)

    def interrupt(self, argv, pids, count, env=None):
        """Start shk, send it SIGINT once count pids are logged; it fails with an empty stdout."""
        with (
            tempfile.TemporaryFile() as out,
            subprocess.Popen(
                self.command(argv),
                env={**self.env, **(env or {})},
                cwd=self.tmp,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.DEVNULL,
            ) as shk,
        ):
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and len(self.logged(pids)) < count:
                time.sleep(0.05)
            shk.send_signal(signal.SIGINT)
            self.assertNotEqual(shk.wait(timeout=30), 0)
            out.seek(0)
            self.assertEqual(out.read(), b"")


class FormTests(ExecCase):
    def test_script_form_runs_a_login_bash_on_stdin_and_returns_its_status(self):
        script = "shopt -q login_shell && echo login\necho out\necho err >&2\nexit 7\n"
        done = self.ssh(text=script)
        self.assertEqual((done.returncode, done.stdout), (7, "login\nout\n"), done.stderr)
        self.assertEqual(done.stderr, f"{BANNER}\nerr\n")
        check, dial = self.fake.calls()
        self.assertEqual(check, [*CHECK, "sherlock-plain"])
        self.assertEqual(dial[:-1], [*PREFIX, "sherlock-plain"])
        self.assertEqual(self.remote(dial), [*WRAPPER, "bash", "-l", "-s"])

    def test_a_bare_double_dash_is_the_script_form(self):
        done = self.ssh("--", text="echo hi\n")
        self.assertEqual((done.returncode, done.stdout), (0, "hi\n"), done.stderr)
        self.assertEqual(self.remote(self.dials()[0]), [*WRAPPER, "bash", "-l", "-s"])

    def test_argv_form_sends_exactly_that_argv_unexpanded(self):
        done = self.ssh("--", sys.executable, "-c", PRINT_ARGV, *ARGS)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), ARGS)
        (dial,) = self.dials()
        self.assertEqual(self.remote(dial), [*WRAPPER, sys.executable, "-c", PRINT_ARGV, *ARGS])

    def test_argv_form_forwards_stdin_and_returns_the_status(self):
        done = self.ssh("--", "bash", "-s", text="echo hi\nexit 5\n")
        self.assertEqual((done.returncode, done.stdout), (5, "hi\n"), done.stderr)
        done = self.ssh("--", "sh", "-c", "wc -c; exit 3", text="abc\ndef")
        self.assertEqual((done.returncode, done.stdout.strip()), (3, "7"), done.stderr)

    def test_a_terminal_stdin_refuses_the_script_form_before_anything_runs(self):
        leader, terminal = os.openpty()
        self.addCleanup(os.close, leader)
        self.addCleanup(os.close, terminal)
        for argv in ((), ("--",), ("--timeout", "5s")):
            with self.subTest(argv=argv):
                done = self.ssh(*argv, stdin=terminal)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertTrue(done.stderr.startswith("usage: shk exec "), done.stderr)
                self.assertIn("terminal", done.stderr)
        self.assertEqual(self.fake.calls(), [])
        done = self.ssh("--", "true", stdin=terminal)  # the argv form takes any stdin
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_banner_and_the_command_stderr_reach_stderr_unchanged(self):
        done = self.ssh("--", "sh", "-c", 'echo "$1" >&2; echo "$1" >&2', "sh", BANNER)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        self.assertEqual(done.stderr, f"{BANNER}\n" * 3)


class FailureTests(ExecCase):
    def test_shk_failures_are_255_with_an_empty_stdout_and_no_dial(self):
        broken = self.tmp / "broken"
        broken.mkdir()
        (broken / "sherlock-kit.toml").write_text("unknown = 1\n")
        cases = (
            ("auth_required", ("--project-dir", self.project), {"FAKE_SSH_MASTER": "none"}),
            ("unavailable", ("--project-dir", self.project), {"FAKE_SSH_MASTER": "unconfigured"}),
            ("site_required", ("--project-dir", self.marlowe), {}),
            ("site_mismatch", ("--site", "sherlock", "--project-dir", self.marlowe), {}),
            ("config_invalid", ("--project-dir", broken), {}),
            ("executor_invalid", ("--project-dir", self.project), {"SHK_EXECUTOR": "bogus"}),
        )
        for token, options, knobs in cases:
            for argv in ((), ("--", "hostname")):
                with self.subTest(token=token, argv=argv):
                    before = len(self.fake.calls())
                    done = self.shk(*options, "exec", *argv, text="hostname\n", **knobs)
                    self.assertEqual((done.returncode, done.stdout), (255, ""), done.stderr)
                    lines = done.stderr.splitlines()
                    self.assertTrue(lines[0].startswith(f"shk: {token}: "), done.stderr)
                    self.assertTrue(all(line.startswith("shk: ") for line in lines), lines)
                    calls = self.fake.calls()[before:]
                    self.assertTrue(all(call[:2] == ["-O", "check"] for call in calls), calls)
                    if token.startswith("site") or token.endswith("invalid"):
                        self.assertEqual(calls, [])
                    if token == "auth_required":
                        self.assertEqual(lines[1:], ["shk: hint: ssh sherlock-plain"])
                    if token == "site_required":
                        self.assertEqual(lines[1:], ["shk: hint: shk --site marlowe exec ..."])
        self.assertEqual(self.dials(), [])

    def test_an_ssh_failure_is_its_own_255(self):
        done = self.ssh("--", "true", FAKE_SSH_MODE="disconnect")
        self.assertEqual((done.returncode, done.stdout), (255, ""), done.stderr)
        self.assertIn("Connection closed", done.stderr)


class TimeoutTests(ExecCase):
    def test_timeout_forms_set_the_remote_bound(self):
        forms = {"1s": "1s", "30s": "30s", "90m": "5400s", "2h": "7200s", "1:00:01": "3601s"}
        for value, seconds in forms.items():
            with self.subTest(value=value):
                done = self.ssh("--timeout", value, "--", "true", FAKE_SSH_MODE="echo")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), [*WRAPPER[:-1], seconds, "true"])

    def test_a_waiting_sh_holds_timeout_over_ssh_only(self):
        environment = ["sh", "-c", PRELUDE, "shk-exec", SLURM.bin, SLURM.conf]
        for site, front in ((sites.SHERLOCK, []), (sites.MARLOWE, environment)):
            for ssh, wrapper in ((True, WRAPPER), (False, LOCAL_WRAPPER)):
                with self.subTest(site=site.name, ssh=ssh):
                    bounded = remote_exec.remote_argv(site, ["true", "a b"], 120, ssh=ssh)
                    self.assertEqual(bounded, [*front, *wrapper, "true", "a b"])

    def test_a_bad_timeout_is_a_usage_error(self):
        for value in ("0s", "30", "1m30s", "5x", "", "0:00:00", "-1s", "1.5s", "2d"):
            with self.subTest(value=value):
                done = self.ssh(f"--timeout={value}", "--", "true")
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertIn("usage: shk exec", done.stderr)
                self.assertIn("argument --timeout", done.stderr)
        self.assertEqual(self.fake.calls(), [])

    def test_the_remote_timeout_ends_the_command_with_124(self):
        started = time.monotonic()
        done = self.ssh("--timeout", "1s", "--", "sleep", "30")
        self.assertEqual((done.returncode, done.stdout), (124, ""), done.stderr)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(self.remote(self.dials()[0]), [*WRAPPER[:-1], "1s", "sleep", "30"])

    def test_a_command_that_ignores_term_is_killed_with_137(self):
        stubborn = 'trap "" TERM; sleep 30'
        for kind in ("ssh", "local"):
            with self.subTest(executor=kind):
                done = self.shk(
                    *("--project-dir", self.project, "--executor", kind, "exec"),
                    *("--timeout", "1s", "--", "sh", "-c", stubborn),
                    constants="KILL_AFTER=1",
                )
                self.assertEqual((done.returncode, done.stdout), (137, ""), done.stderr)

    def test_the_local_backstop_kills_the_process_group_with_124(self):
        path, pids = self.fake_timeout()
        for kind in ("ssh", "local"):
            with self.subTest(executor=kind):
                pids.unlink(missing_ok=True)
                started = time.monotonic()
                done = self.shk(
                    *("--project-dir", self.project, "--executor", kind, "exec"),
                    *("--timeout", "1s", "--", "sleep", "30"),
                    constants="KILL_AFTER=0,MARGIN=0",
                    env=path,
                )
                self.assertLess(time.monotonic() - started, 15)
                self.assertEqual((done.returncode, done.stdout), (124, ""), done.stderr)
                line = done.stderr.splitlines()[-2 if kind == "ssh" else -1]
                self.assertTrue(line.startswith("shk: timeout: no exit status within "), line)
                self.assertIn("killed", line)
                self.assertIn("may still be running", line)
                self.assert_group_gone(pids)

    def test_an_interrupt_kills_the_process_group(self):
        path, pids = self.fake_timeout()
        argv = ("--project-dir", self.project, "--executor", "ssh", "exec", "--", "sleep", "30")
        self.interrupt(argv, pids, 2, env=path)
        self.assert_group_gone(pids)

    def test_an_interrupt_kills_the_real_timeout_and_its_command_with_the_local_executor(self):
        # GNU timeout itself, no fake: the command logs timeout's pid ($PPID), its own and its
        # sleep's. Under a waiting sh, timeout's setpgid would take it and the command out of
        # the group that the interrupt kills, and they would run on until the 60 s bound.
        pids = self.tmp / "command-pids"
        log = shlex.quote(str(pids))
        record = (
            f"echo $PPID $$ >>{log}; sleep 30 </dev/null >/dev/null 2>&1 & echo $! >>{log}; wait"
        )
        argv = (
            *("--project-dir", self.project, "--executor", "local", "exec", "--timeout", "60s"),
            *("--", "sh", "-c", record),
        )
        self.interrupt(argv, pids, 3)
        self.assert_group_gone(pids, 3)


class SiteAndExecutorTests(ExecCase):
    def test_marlowe_runs_behind_its_slurm_environment_with_the_site_flag(self):
        show = 'printf "%s\\n" "$SLURM_CONF" "$PATH"'
        options = ("--site", "marlowe", "--project-dir", self.marlowe, "--executor", "ssh")
        done = self.shk(*options, "exec", "--", "sh", "-c", show, FAKE_SSH_BANNER="none")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        conf, path = done.stdout.splitlines()
        self.assertEqual(conf, SLURM.conf)
        self.assertTrue(path.endswith(f"{os.pathsep}{SLURM.bin}"), path)
        script = self.shk(*options, "exec", text='echo "$SLURM_CONF"\n', FAKE_SSH_BANNER="none")
        self.assertEqual((script.returncode, script.stdout), (0, f"{SLURM.conf}\n"))
        check, dial, _, again = self.fake.calls()
        self.assertEqual(check, [*CHECK, "marlowe-plain"])
        self.assertEqual(dial[:-1], [*PREFIX, "marlowe-plain"])
        environment = ["sh", "-c", PRELUDE, "shk-exec", SLURM.bin, SLURM.conf, *WRAPPER]
        self.assertEqual(self.remote(dial), [*environment, "sh", "-c", show])
        self.assertEqual(self.remote(again), [*environment, "bash", "-l", "-s"])

    def test_the_site_flag_alone_selects_marlowe(self):
        done = self.shk(
            "--site", "marlowe", "--executor", "ssh", "exec", "--", "true", FAKE_SSH_MODE="echo"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.fake.calls()[0], [*CHECK, "marlowe-plain"])

    def test_the_local_executor_runs_the_same_argv_here(self):
        argv = ("--", sys.executable, "-c", PRINT_ARGV, *ARGS)
        for here, options in (
            ("sherlock", ("--project-dir", self.project)),  # detected on the cluster
            ("none", ("--project-dir", self.project, "--executor", "local")),
        ):
            with self.subTest(here=here):
                done = self.shk(*options, "exec", *argv, here=here)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertEqual(json.loads(done.stdout), ARGS)
                done = self.shk(*options, "exec", here=here, text="echo hi >&2\nexit 6\n")
                self.assertEqual((done.returncode, done.stdout, done.stderr), (6, "", "hi\n"))
        self.assertEqual(self.fake.calls(), [])

    def test_the_local_executor_makes_timeout_the_session_leader(self):
        # The command's parent is GNU timeout; as the session leader it is in the process group
        # that the backstop and an interrupt kill. On Marlowe the site environment's sh execs it.
        show = "import os; print(os.getppid(), os.getsid(0))"
        for here, options in (
            ("none", ("--project-dir", self.project, "--executor", "local")),
            ("marlowe", ("--site", "marlowe", "--project-dir", self.marlowe)),
        ):
            with self.subTest(here=here):
                done = self.shk(*options, "exec", "--", sys.executable, "-c", show, here=here)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                parent, session = done.stdout.split()
                self.assertEqual(parent, session)
        self.assertEqual(self.fake.calls(), [])

    def test_marlowe_local_executor_has_the_slurm_environment(self):
        show = 'printf "%s\\n" "$SLURM_CONF" "$PATH"'
        options = ("--site", "marlowe", "--project-dir", self.marlowe)
        done = self.shk(*options, "exec", "--", "sh", "-c", show, here="marlowe")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        conf, path = done.stdout.splitlines()
        self.assertEqual(conf, SLURM.conf)
        self.assertTrue(path.endswith(f"{os.pathsep}{SLURM.bin}"), path)
        done = self.shk(*options, "exec", here="marlowe", text='echo "$SLURM_CONF"\n')
        self.assertEqual((done.returncode, done.stdout), (0, f"{SLURM.conf}\n"))
        self.assertEqual(self.fake.calls(), [])


if __name__ == "__main__":
    unittest.main()
