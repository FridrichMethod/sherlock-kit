"""CLI frame, version provenance, bin/shk entry point and the read-only doctor."""

import io
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fakes import ROOT, SRC, install_fake_ssh

sys.path.insert(0, str(SRC))
import sherlock_kit
from sherlock_kit import cli, executor
from sherlock_kit.errors import Outcome, ShkError

CHECK = ["-O", "check", "-oBatchMode=yes", "-oProxyCommand=false"]
VERSION = (
    r"sherlock-kit 0\.17\.0 \((git [0-9a-f]+|editable .+|submodule .+|source .+|unknown)\)\n\Z"
)


def command(name, handler):
    def register(subparsers):
        subparsers.add_parser(name).set_defaults(handler=handler)

    return SimpleNamespace(register=register)


def run(argv, modules=cli.MODULES, context=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, modules=modules, context=context)
    return code, out.getvalue(), err.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name).resolve()


class VersionTests(TempCase):
    def test_module_entry_point(self):
        env = {**os.environ, "PYTHONPATH": str(SRC)}
        out = subprocess.run(
            [sys.executable, "-B", "-m", "sherlock_kit", "--version"],
            env=env,
            cwd=self.tmp,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertRegex(out, VERSION)
        self.assertEqual(sherlock_kit.__version__, "0.17.0")

    def test_a_reader_that_closed_the_pipe_is_no_error(self):
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed:
            done = subprocess.run(
                [sys.executable, "-B", "-m", "sherlock_kit", "--version"],
                env={**os.environ, "PYTHONPATH": str(SRC)},
                cwd=self.tmp,
                stdout=closed,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_provenance_forms(self):
        tree = self.tmp / "tree"
        tree.mkdir()
        p = sherlock_kit.provenance
        self.assertEqual(
            p({"url": "git+https://x", "vcs_info": {"vcs": "git", "commit_id": "ab12"}}, None),
            "git ab12",
        )
        self.assertEqual(
            p({"url": tree.as_uri(), "dir_info": {"editable": True}}, tree), f"editable {tree}"
        )
        self.assertEqual(
            p({"url": "file:///elsewhere", "dir_info": {"editable": True}}, tree), f"source {tree}"
        )
        self.assertEqual(p({}, None), "unknown")
        (tree / ".git").write_text("gitdir: ../../.git/modules/common/sherlock-kit/sherlock-kit\n")
        self.assertEqual(p({}, tree), f"submodule {tree}")
        (tree / ".git").write_text("gitdir: /repo/.git/worktrees/sk-a\n")
        self.assertEqual(p({}, tree), f"source {tree}")

    def test_bin_shk_two_hop_symlink_writes_nothing(self):
        repo = self.tmp / "repo"
        shutil.copytree(
            SRC / "sherlock_kit",
            repo / "src/sherlock_kit",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copy2(ROOT / "pyproject.toml", repo)
        (repo / "bin").mkdir()
        shutil.copy2(ROOT / "bin/shk", repo / "bin/shk")
        self.assertTrue(os.access(ROOT / "bin/shk", os.X_OK))
        (self.tmp / "hop1").symlink_to(repo / "bin/shk")
        (self.tmp / "hop2").symlink_to(self.tmp / "hop1")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        # The shebang is `env python3`: the first python3 on PATH is the interpreter under test.
        interpreter = self.tmp / "interpreter"
        interpreter.mkdir()
        (interpreter / "python3").symlink_to(sys.executable)
        env["PATH"] = f"{interpreter}{os.pathsep}{env['PATH']}"
        out = subprocess.run(
            [str(self.tmp / "hop2"), "--version"],
            env=env,
            cwd=self.tmp,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertEqual(out, f"sherlock-kit 0.17.0 (source {repo})\n")
        self.assertEqual(list(repo.rglob("__pycache__")), [])

    def test_bin_shk_refuses_old_python(self):
        code = (
            "import runpy, sys; sys.version_info = (3, 10, 4, 'final', 0); "
            "runpy.run_path(sys.argv[1], run_name='__main__')"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", code, str(ROOT / "bin/shk")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Python 3.11", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class FrameTests(TempCase):
    def context(self, **kw):
        return cli.Context(project_dir=self.tmp, env={}, hostname="lab-ubuntu", **kw)

    def test_outcomes_errors_and_text(self):
        modules = [
            command("good", lambda a, c: Outcome({"value": 1})),
            command("anomaly", lambda a, c: Outcome({"value": 2}, 6)),
            command("text", lambda a, c: Outcome.text("raw\n")),
            command(
                "refuse", lambda a, c: (_ for _ in ()).throw(ShkError(3, "live", "busy", "wait"))
            ),
            command("crash", lambda a, c: 1 / 0),
        ]
        code, out, _ = run(["good"], modules, self.context())
        self.assertEqual(
            (code, json.loads(out)), (0, {"schema_version": 1, "ok": True, "value": 1})
        )
        self.assertEqual(json.loads(run(["anomaly"], modules, self.context())[1])["ok"], True)
        self.assertEqual(run(["text"], modules, self.context())[:2], (0, "raw\n"))
        code, out, _ = run(["refuse"], modules, self.context())
        expected = {
            "schema_version": 1,
            "ok": False,
            "error": "live",
            "message": "busy",
            "hint": "wait",
        }
        self.assertEqual((code, json.loads(out)), (3, expected))
        code, out, err = run(["crash"], modules, self.context())
        self.assertEqual((code, json.loads(out)["error"]), (1, "internal_error"))
        self.assertIn("ZeroDivisionError", err)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main([], modules=[])
        self.assertEqual(caught.exception.code, 2)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["--executor", "remote", "doctor"], modules=[])

    def test_loading_and_rendering_failures_are_json(self):
        broken = SimpleNamespace(register=lambda subparsers: 1 / 0)
        unrenderable = command("bad_key", lambda a, c: Outcome({"rows": {(1, 2): 3}}))
        for argv, modules in ((["bad_key"], [unrenderable]), (["doctor"], [broken])):
            with self.subTest(argv=argv):
                code, out, err = run(argv, modules, self.context())
                self.assertEqual((code, json.loads(out)["error"]), (1, "internal_error"))
                self.assertIn("Traceback", err)

    def test_context(self):
        now = datetime(2026, 10, 10, tzinfo=UTC)
        ctx = self.context(clock=lambda: now)
        self.assertEqual(ctx.clock(), now)
        self.assertIsNotNone(cli.Context().clock().tzinfo)
        self.assertIs(cli.Context().sleep, time.sleep)
        self.assertIsNone(ctx.config)
        with self.assertRaises(ShkError) as caught:
            ctx.require("project")
        self.assertEqual((caught.exception.code, caught.exception.token), (1, "config_required"))
        self.assertIn(f"sherlock-kit.toml in {self.tmp}: missing", caught.exception.message)
        (self.tmp / "sherlock-kit.toml").write_text('project = "p"\n')
        ctx = self.context()
        self.assertEqual(ctx.require("project").project, "p")
        with self.assertRaises(ShkError) as caught:
            ctx.require("project", "remote_root")
        self.assertIn("remote_root", caught.exception.message)
        self.assertIn("the top level of sherlock-kit.toml", caught.exception.hint)
        self.assertIs(ctx.executor(), ctx.executor())
        self.assertEqual(
            (ctx.executor().host, ctx.data_executor().host), ("sherlock-plain", "sherlock-dtn")
        )
        self.assertEqual(
            cli.Context(executor="local", env={}, hostname="x").data_executor().kind, "local"
        )

    def test_every_command_is_registered(self):
        parser = cli.build_parser()
        commands = next(a for a in parser._actions if a.dest == "command").choices
        self.assertEqual(
            sorted(commands),
            [
                "allocation",
                "cancel",
                "doctor",
                "exec",
                "install-skill",
                "manifest",
                "occupancy",
                "pull",
                "push",
                "release",
                "requeue",
                "resources",
                "rules",
                "status",
                "submit",
                "update",
                "wait",
            ],
        )

    def test_removed_commands_and_options_are_usage_errors(self):
        for argv in (
            ["--site", "marlowe", "usage", "--start", "2026-11-01"],
            ["cancel", "--job-id", "4711", "--expect-name", "n", "--indices", "1", "--pending"],
            ["cancel", "--name", "shk.p.t.0123456789", "--indices", "1"],
        ):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                    cli.main(argv)
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("usage: shk", err.getvalue())

    def usage_error(self, argv):
        """The stderr of argv, which the parser itself must refuse with exit 2: nothing runs."""
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            cli.build_parser().parse_args(argv)
        self.assertEqual(caught.exception.code, 2)
        return err.getvalue()

    def test_an_empty_directory_argument_is_a_usage_error(self):
        for name, *argv in (
            ("LOCAL", "push", "", "/scratch/x"),
            ("LOCAL", "pull", "/scratch/x", ""),
            ("DIR", "manifest", ""),
            ("--project-dir", "--project-dir", "", "doctor"),
            ("--project", "install-skill", "--project", ""),
        ):
            with self.subTest(argv=argv):
                self.assertIn(f"argument {name}: must not be empty", self.usage_error(argv))
        self.assertEqual(cli.build_parser().parse_args(["manifest", "."]).directory, ".")

    def test_a_repeated_target_option_is_a_usage_error(self):
        script = ("--script", "x", "--partition", "normal", "--cpus", "1", "--mem", "1G")
        identity = ("--expect-name", "n", "--expect-token", "t")
        for option, *argv in (
            ("--task", "cancel"),
            ("--name", "cancel"),
            ("--task", "submit", *script, "--time", "1h"),
            ("--job-id", "release", *identity),
            ("--job-id", "update", *identity, "--time", "1h"),
            ("--validate", "pull", "/scratch/x", "out"),
        ):
            with self.subTest(command=argv[0], option=option):
                cli.build_parser().parse_args([*argv, option, "1"])
                error = self.usage_error([*argv, option, "1", option, "2"])
                self.assertIn(f"argument {option}: given more than once", error)

    def test_repeatable_flags_say_so_in_help(self):
        for name in ("allocation", "resources"):
            with self.subTest(command=name):
                out = io.StringIO()
                with redirect_stdout(out), self.assertRaises(SystemExit) as caught:
                    cli.main([name, "--help"])
                self.assertEqual(caught.exception.code, 0)
                self.assertIn("repeatable", out.getvalue())


class DoctorTests(TempCase):
    def doctor(self, *args, **knobs):
        self.fake = install_fake_ssh(self.tmp)
        self.fake.record.unlink(missing_ok=True)
        for tool in ("sbatch", "squeue", "sacct"):
            (self.fake.bin / tool).write_text("#!/bin/sh\nexit 0\n")
            (self.fake.bin / tool).chmod(0o755)
        with patch.dict(os.environ, self.fake.env(**knobs)):
            code, out, _ = run(["--project-dir", str(self.tmp), *args])
        return code, json.loads(out)

    def test_local_doctor_only_queries_master_sockets(self):
        checks = [[*CHECK, "sherlock-plain"], [*CHECK, "sherlock-dtn"]]
        code, report = self.doctor("--executor", "ssh", "doctor")
        self.assertEqual((code, report["ok"], report["problems"]), (0, True, []))
        self.assertEqual(report["masters"], {"control": "running", "data": "running"})
        self.assertEqual(self.fake.calls(), checks)
        self.assertRegex(report["version"] + "\n", VERSION)
        code, report = self.doctor("--executor", "ssh", "doctor", FAKE_SSH_MASTER="none")
        self.assertEqual((code, report["ok"]), (4, False))
        self.assertEqual(report["masters"], {"control": "none", "data": "none"})
        self.assertTrue(any("ask the user to: ssh sherlock-plain" in p for p in report["problems"]))
        self.assertTrue(any("ssh -fN sherlock-dtn" in w for w in report["warnings"]))
        self.assertEqual(self.fake.calls(), checks)

    def test_doctor_master_states(self):
        code, report = self.doctor(
            "--executor",
            "ssh",
            "doctor",
            FAKE_SSH_MASTER="none",
            FAKE_SSH_MASTER_HOSTS="sherlock-dtn",
        )
        self.assertEqual((code, report["masters"]), (0, {"control": "running", "data": "none"}))
        self.assertTrue(any("ssh -fN sherlock-dtn" in w for w in report["warnings"]))
        code, report = self.doctor("--executor", "ssh", "doctor", FAKE_SSH_MASTER="unconfigured")
        self.assertEqual((code, report["masters"]["control"]), (4, "not_configured"))
        self.assertTrue(
            any(
                "No ControlPath specified" in p
                and "ControlPath ~/.ssh/%C for sherlock-plain in ~/.ssh/config" in p
                for p in report["problems"]
            )
        )

    def test_doctor_warns_about_an_rsync_that_push_and_pull_cannot_use(self):
        warning = (
            "push and pull need rsync 3.1 or newer (--protect-args) first on PATH; "
            "the rsync that ships with macOS lacks it"
        )
        tools = install_fake_ssh(self.tmp).bin
        code, report = self.doctor("--executor", "ssh", "doctor", PATH=str(tools))
        self.assertEqual((code, report["ok"], report["warnings"]), (0, True, [warning]))
        self.assertIsNone(report["tools"]["rsync"])
        (tools / "rsync").write_text('#!/bin/sh\n[ "$1" != --protect-args ]\n')
        (tools / "rsync").chmod(0o755)
        code, report = self.doctor("--executor", "ssh", "doctor")
        self.assertEqual((code, report["ok"], report["warnings"]), (0, True, [warning]))
        self.assertEqual(self.doctor("--executor", "local", "doctor")[1]["warnings"], [])

    def test_remote_doctor(self):
        code, report = self.doctor("--executor", "ssh", "doctor", "--remote")
        self.assertEqual((code, report["remote"]["status"]), (0, "complete"))
        self.assertEqual(set(report["remote"]["tools"]), {"sbatch", "squeue", "sacct", "sha256sum"})
        self.assertEqual(len([c for c in self.fake.calls() if "-O" not in c]), 1)
        code, report = self.doctor(
            "--executor", "ssh", "doctor", "--remote", FAKE_SSH_MASTER="none"
        )
        self.assertEqual((code, report["remote"]["status"]), (4, "auth_required"))
        self.assertTrue(all("-O" in c for c in self.fake.calls()))
        code, report = self.doctor(
            "--executor", "ssh", "doctor", "--remote", FAKE_SSH_MODE="disconnect"
        )
        self.assertEqual(
            (code, report["ok"], report["remote"]["status"]), (4, False, "unavailable")
        )

    def test_remote_doctor_missing_tool_and_failed_program(self):
        reply = "SHK_TOOL sbatch -\n" + "".join(
            f"SHK_TOOL {tool} /usr/bin/{tool}\n" for tool in ("squeue", "sacct", "sha256sum")
        )
        for result, problems in (
            (
                executor.Result("complete", reply + "SHK_END\n"),
                ["sbatch is not on the remote PATH"],
            ),
            (executor.Result("failed", returncode=1), []),
        ):
            with (
                self.subTest(status=result.status),
                patch.object(executor, "run_program", return_value=result),
            ):
                code, report = self.doctor("--executor", "ssh", "doctor", "--remote")
                self.assertEqual((code, report["ok"], report["problems"]), (1, False, problems))
                self.assertEqual(report["remote"]["status"], result.status)

    def test_doctor_local_permission_denial(self):
        code, report = self.doctor(
            "--executor", "ssh", "doctor", "--remote", FAKE_SSH_MASTER="blocked"
        )
        self.assertEqual((code, report["masters"]["control"]), (4, "inaccessible"))
        self.assertEqual(report["remote"]["status"], "unavailable")
        self.assertTrue(any("per-command approval" in p for p in report["problems"]))
        self.assertNotIn("ssh sherlock-plain", report["remote"]["hint"])
        self.assertTrue(all("-O" in c for c in self.fake.calls()))

    def test_local_executor_doctor_never_uses_ssh(self):
        code, report = self.doctor("--executor", "local", "doctor", "--remote")
        self.assertEqual((code, report["executor"], report["masters"]), (0, "local", {}))
        self.assertEqual(report["remote"]["user"], pwd.getpwuid(os.getuid()).pw_name)
        self.assertEqual(self.fake.calls(), [])

    def test_site_instructions_check(self):
        code, report = self.doctor("--executor", "local", "doctor", "--remote")
        self.assertEqual(code, 0)
        readable = os.access("/etc/agents/AGENTS.md", os.R_OK)
        self.assertEqual(
            report["remote"]["site_instructions"], "readable" if readable else "missing"
        )
        warning = "/etc/agents/AGENTS.md is not readable where shk runs"
        self.assertEqual(report["warnings"], [] if readable else [warning])


if __name__ == "__main__":
    unittest.main()
