"""Offline submit checks: grammar, job name, #SBATCH denylist, profile gates, argv, frozen spec."""

import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from fakes import SRC

sys.path.insert(0, str(SRC))
from sherlock_kit import cli, config, slurm, spec
from sherlock_kit.errors import ShkError

NOW = datetime(2026, 10, 10, 12, 0, 5, tzinfo=UTC)
SCRIPT = b"#!/bin/bash -l\n#SBATCH --mail-type=END\necho hi\n"
NAME = "shk.demo.train-a." + hashlib.sha256(b'["demo","default","train-a"]').hexdigest()[:10]
RUN = "/scratch/u/demo/runs/" + NAME
HEAD = ["sbatch", "--parsable", f"--job-name={NAME}"]
TAIL = ["--ntasks=1", "--mem=4096M", "--time=90", f"--chdir={RUN}"]
SINGLE_LOGS = [f"--output={RUN}/slurm-%j.out", f"--error={RUN}/slurm-%j.err"]
ARRAY_LOGS = [f"--output={RUN}/slurm-%A_%a.out", f"--error={RUN}/slurm-%A_%a.err"]
EXPORT = f"--export=ALL,SHK_NAME={NAME}"
DEFAULTS = {
    "task": "train-a",
    "campaign": "default",
    "partition": "normal",
    "cpus": 2,
    "mem": "4G",
    "time": "90m",
    "gpus": 0,
    "tasks": 1,
    "array": None,
    "constraint": None,
    "prefer": None,
    "signal": None,
    "requeue": None,
    "after_ok": [],
    "after_corr": [],
    "cpu_thread_budget": None,
    "run_dir": None,
    "courtesy_ack": False,
    "resubmit": None,
    "dry_run": False,
    "submission_token": None,
    "hold": False,
}


class Case(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name).resolve()
        table = {"project": "demo", "remote_root": "/scratch/u/demo/"}
        self.cfg = config.parse(table, self.tmp / "sherlock-kit.toml")
        (self.tmp / "job.sh").write_bytes(SCRIPT)

    def build(self, body=None, **overrides):
        if body is not None:
            (self.tmp / "job.sh").write_bytes(body)
        args = Namespace(**{**DEFAULTS, "script": str(self.tmp / "job.sh"), **overrides})
        return spec.build(args, self.cfg, NOW)

    def refused(self, code, token, **overrides):
        with self.assertRaises(ShkError) as caught:
            self.build(**overrides)
        error = caught.exception
        self.assertEqual((error.code, error.token), (code, token), error.message)
        return error


class GrammarTests(Case):
    def test_memory_time_and_array(self):
        memory = [spec.memory_mb(t) for t in ("16G", "16000M", "1g", "512m")]
        self.assertEqual(memory, [16384, 16000, 1024, 512])
        walltimes = [spec.minutes(t) for t in ("2h", "90m", "1:30:01", "0:00:30", "25:00:00")]
        self.assertEqual(walltimes, [120, 90, 91, 1, 1500])
        self.assertEqual(spec.array("100%10"), spec.Array(100, 10))
        self.assertEqual(spec.array("2"), spec.Array(2, None))
        self.assertEqual(spec.array("1000%1000"), spec.Array(1000, 1000))
        bad = [(spec.memory_mb, t) for t in ("16", "0G", "16T", "1.5G", "-1M", "")]
        bad += [(spec.minutes, t) for t in ("0m", "0:00:00", "1:60:00", "1:00", "2d", "1.5h", "")]
        bad += [(spec.array, t) for t in ("1", "1001", "4%0", "4%5", "x", "0-3", "4%", "")]
        for parse, text in bad:
            with (
                self.subTest(parse=parse.__name__, text=text),
                self.assertRaises(ShkError) as caught,
            ):
                parse(text)
            self.assertEqual((caught.exception.code, caught.exception.token), (1, "spec_invalid"))

    def test_other_fields_are_checked_offline(self):
        invalid = (
            {"cpus": 0},
            {"tasks": 0},
            {"gpus": -1},
            {"task": ""},
            {"campaign": ""},
            {"after_ok": ["0"]},
            {"after_ok": ["12;x"]},
            {"after_ok": ["11,12"]},
            {"after_ok": ["11?12"]},
            {"after_ok": ["afterany:11"]},
            {"after_ok": ["11", "12_"]},
            {"run_dir": ""},
            {"run_dir": "relative/run"},
            {"run_dir": "/scratch/../etc"},
            {"run_dir": "/scratch/%j"},
            {"run_dir": "/"},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                self.refused(1, "spec_invalid", **overrides)
        self.refused(1, "script_unreadable", script=str(self.tmp / "absent.sh"))
        elsewhere = self.build(run_dir="/scratch/u/elsewhere/").run_dir
        self.assertEqual(elsewhere, "/scratch/u/elsewhere")
        huge = b"#!/bin/sh\n" + b"#" * spec.SCRIPT_LIMIT
        self.assertIn("1 MiB", self.refused(1, "spec_invalid", body=huge).message)

    def test_given_constraint_prefer_and_signal_must_not_be_blank(self):
        # --constraint "$SKU" with SKU unset must not submit the job without its constraint.
        for option in ("constraint", "prefer", "signal"):
            for value in ("", " ", "   ", "\t", " \t\n"):
                with self.subTest(option=option, value=value):
                    error = self.refused(1, "spec_invalid", **{option: value})
                    self.assertEqual(error.message, f"--{option} must not be empty")
        given = self.build(constraint=" a|b ", prefer="a", signal="B:USR1@60").argv
        self.assertEqual(given[-5:-2], ["--constraint= a|b ", "--prefer=a", "--signal=B:USR1@60"])

    def test_omitted_options_keep_the_argv_and_frozen_spec_byte_identical(self):
        built = self.build()
        argv = [
            *HEAD,
            "--partition=normal",
            "--cpus-per-task=2",
            "--no-requeue",
            *TAIL,
            *SINGLE_LOGS,
            EXPORT,
            "--dependency=singleton",
        ]
        self.assertEqual(built.argv, argv)
        resources = (
            '{"after_ok":[],"array":null,"constraint":null,"cpus":2,"gpus":0,"mem_mb":4096,'
            '"minutes":90,"partition":"normal","requeue":false,"signal":null,"tasks":1}'
        )
        digest = hashlib.sha256(SCRIPT).hexdigest()
        self.assertEqual(
            built.text,
            f'{{"argv":{spec.canonical(argv)},"campaign":"default",'
            f'"created_utc":"2026-10-10T12:00:05Z","git":null,"hold":false,"name":"{NAME}",'
            f'"project":"demo","resources":{resources},"resubmit_reason":null,"run_dir":"{RUN}",'
            f'"schema":1,"script":{{"name":"job.sh","sha256":"{digest}"}},'
            f'"shk":{json.dumps(spec.version_line())},"submission_token":null,"task":"train-a"}}',
        )

    def test_job_name_is_stable_hashed_and_bounded(self):
        self.assertEqual(spec.job_name("demo", "default", "train-a"), NAME)
        other = spec.job_name("demo", "pilot", "train-a")
        self.assertNotEqual(other, NAME)
        self.assertEqual(other.rsplit(".", 1)[0], NAME.rsplit(".", 1)[0])
        tasks = ("  Hello, World!! ", "!!!", "a" * 30, "abcdefghijklmnopqrs-tail")
        slugs = [spec.slug(task) for task in tasks]
        self.assertEqual(slugs, ["hello-world", "x", "a" * 20, "abcdefghijklmnopqrs"])
        longest = spec.job_name("p" * 24, "c", "Ünïcode task " * 5)
        self.assertEqual(len(longest), 60)
        for name in (NAME, other, longest):
            self.assertRegex(name, r"\A[a-z0-9.-]+\Z")
            self.assertTrue(spec.NAME.fullmatch(name))
        self.assertFalse(spec.job_name("foo-bar", "default", "t").startswith("shk.foo."))
        self.assertEqual(spec.canonical({"b": 1, "a": [1, 2]}), '{"a":[1,2],"b":1}')


class DirectiveTests(Case):
    DENIED = (
        "-p normal",
        "--partition=gpu",
        "--partition gpu",
        "-pgpu",
        "-A grp",
        "--account=grp",
        "-x sh01",
        "--exclude=sh01",
        "-G 1",
        "--gpus=1",
        "--gpus-per-node=2",
        "--gres=gpu:1",
        "--tres-per-task=gres/gpu:1",
        "--mem-per-cpu=2G",
        "--mem-per-gpu 32G",
        "--cpus-per-gpu=4",
        "-a 0-3",
        "--array=0-3",
        "-d afterok:1",
        "--dependency=singleton",
        "--begin=now+1hour",
        "-b now+1hour",
        "-bnow",
        "-Hb now",
        "--wait",
        "-W",
        "-J other",
        "--job-name=other",
        "-c 2 -p gpu",
        "'--partition=gpu'",
        # getopt_long takes unambiguous prefixes; value-less short flags bundle before others
        "--part=gpu",
        "--beg=now+1hour",
        "--arr=0-3",
        "--accou=x",
        "--exclud=sh01",
        "--depend=afterok:1",
        "--gre=gpu:1",
        "--tres-p=gres/gpu:1",
        "--mem-per-c=2G",
        "--cpus-per-g=4",
        "--job=x",
        "-Hp gpu",
        "-HG 1",
        "-Ha 0-3",
        "-vHx sh01",
        "-QW",
        "--comment='unbalanced -p gpu",
        "hetjob",
        "packjob",
    )
    ALLOWED = (
        "#SBATCH --mail-type=END",
        "#SBATCH -c 2 --mem=8G  # -p gpu is a comment",
        "  #SBATCH -p gpu",
        "# SBATCH -p gpu",
        "#SBATCH --gres-flags=enforce-binding",
        "#SBATCH -o out.log",
        "#SBATCH --exclusive",
        "#SBATCH -",
        "#SBATCH --",
        "#SBATCH --acctg-freq=task=60",
        "#SBATCH --gpu-bind=closest",
        "#SBATCH --cpus-per-task=2 --mem-bind=local --tres-bind=gres/gpu:closest",
        "#SBATCH --ntasks-per-gpu=1",
        "#SBATCH -op.log",
        "#SBATCH --wait-all-nodes=1 --wckey=x -Q",
    )

    def test_denylisted_directives_in_the_leading_block_are_refused(self):
        for directive in self.DENIED:
            with self.subTest(directive=directive):
                body = f"#!/bin/sh\n\n# note\n#SBATCH {directive}\necho\n".encode()
                error = self.refused(3, "sbatch_directive", body=body)
                self.assertIn("command line", error.hint)
                self.assertIn("shk wait replaces --wait", error.hint)
                self.assertNotIn("account", error.hint)

    def test_other_directives_and_lines_sbatch_ignores_are_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertEqual(self.build(body=f"#!/bin/sh\n{line}\necho\n".encode()).name, NAME)
        self.build(body=b"#!/bin/sh\necho start\n#SBATCH -p gpu\n")
        script = b"#!/bin/sh\n#SBATCH --a='b c' -d\n\n#SBATCH -x\nrun\n#SBATCH -J y\n"
        self.assertEqual(spec.directives(script), ["--a=b c", "-d", "-x"])
        unbalanced = spec.directives(b"#SBATCH --comment='unbalanced\n")
        self.assertEqual(unbalanced, ["--comment='unbalanced"])

    def test_a_script_comment_is_refused_only_when_shk_owns_comment(self):
        comments = ("--comment='exp 42'", "--comment=sweep-lr-0.1", "--comm=bookkeeping-42")
        for directive in comments:
            body = f"#!/bin/sh\n#SBATCH {directive}\necho\n".encode()
            with self.subTest(directive=directive):
                self.assertNotIn("--comment", " ".join(self.build(body=body).argv))
                error = self.refused(3, "sbatch_directive", body=body, submission_token="t1")
                self.assertIn("--submission-token", error.hint)


class ProfileAndArgvTests(Case):
    def test_preferred_features_are_separate_and_frozen_without_changing_identity(self):
        allowed = "GPU_SKU:L40S|GPU_SKU:H100_SXM5|GPU_SKU:V100_PCIE"
        preferred = "GPU_SKU:L40S|GPU_SKU:H100_SXM5"
        base = self.build(partition="gpu", gpus=1, constraint=allowed)
        chosen = self.build(partition="gpu", gpus=1, constraint=allowed, prefer=preferred)
        self.assertEqual(chosen.name, base.name)
        self.assertEqual(chosen.run_dir, base.run_dir)
        self.assertIn(f"--prefer={preferred}", chosen.argv)
        self.assertIn(f"--constraint={allowed}", chosen.argv)
        self.assertEqual(chosen.document["resources"]["prefer"], preferred)
        self.assertNotIn("prefer", base.document["resources"])
        self.assertFalse(any(arg.startswith("--prefer=") for arg in base.argv))
        self.assertIn(f"--prefer={preferred}", self.build(prefer=preferred).argv)

    def test_profile_gates(self):
        self.refused(3, "unknown_partition", partition="mystery")
        self.refused(3, "gpus_not_allowed", gpus=1)
        self.refused(3, "requeue_not_allowed", requeue=True)
        interactive = self.refused(3, "batch_not_allowed", partition="dev", dry_run=True)
        self.assertIn("srun --partition=dev --time=", interactive.hint)
        self.assertNotIn("salloc", interactive.hint)
        borrowed = self.refused(3, "courtesy_ack_required", partition="btrippe")
        self.assertIn("--courtesy-ack", borrowed.hint)
        built = self.build(partition="btrippe", courtesy_ack=True, gpus=1)
        self.assertTrue(built.profile.borrowed)

    def test_golden_sbatch_argv(self):
        partition, cpus = "--partition=normal", "--cpus-per-task=2"
        self.assertEqual(
            self.build().argv,
            [
                *HEAD,
                partition,
                cpus,
                "--no-requeue",
                *TAIL,
                *SINGLE_LOGS,
                EXPORT,
                "--dependency=singleton",
            ],
        )
        self.assertEqual(
            self.build(array="4%2").argv,
            [*HEAD, partition, "--array=0-3%2", cpus, "--no-requeue", *TAIL, *ARRAY_LOGS, EXPORT],
        )
        self.assertEqual(self.build(array="3", after_ok=["11"]).argv[-1], "--dependency=afterok:11")
        owners = self.build(
            partition="owners",
            gpus=4,
            tasks=3,
            constraint="GPU_SKU:H100_SXM5|GPU_SKU:A100",
            signal="B:USR1@60",
            after_ok=["11", "12_3"],
        )
        self.assertEqual(
            owners.argv,
            [
                *HEAD,
                "--partition=owners",
                cpus,
                "--requeue",
                "--open-mode=append",
                "--ntasks=3",
                *TAIL[1:],
                *SINGLE_LOGS,
                "-G",
                "4",
                "--constraint=GPU_SKU:H100_SXM5|GPU_SKU:A100",
                "--signal=B:USR1@60",
                EXPORT,
                "--dependency=afterok:11:12_3,singleton",
            ],
        )
        frozen = owners.document["resources"]
        self.assertEqual((frozen["cpus"], frozen["tasks"], frozen["gpus"]), (2, 3, 4))
        self.assertIn("--no-requeue", self.build(partition="owners", requeue=False).argv)
        owners_array = self.build(array="2", partition="owners").argv
        self.assertFalse(any(option.startswith("--dependency") for option in owners_array))

    def test_several_gpus_for_one_task_are_asked_on_one_node(self):
        single = self.build(partition="owners", gpus=1).argv
        several = self.build(partition="owners", gpus=4).argv
        count = single.index("-G") + 1
        self.assertEqual(several, [*single[:count], "4", "--nodes=1", *single[count + 1 :]])

    def test_hold_needs_a_submission_token_that_the_job_sees(self):
        # release compares Slurm Comment with --expect-token: a hold without a token is a dead end
        error = self.refused(1, "spec_invalid", hold=True)
        self.assertIn("--submission-token", error.message)
        held = self.build(hold=True, submission_token="run-7.a:1")
        self.assertEqual(
            held.argv[-4:],
            [
                f"{EXPORT},SHK_SUBMISSION_TOKEN=run-7.a:1",
                "--dependency=singleton",
                "--comment=run-7.a:1",
                "--hold",
            ],
        )
        tagged = self.build(array="2", submission_token="t1").argv
        self.assertEqual(tagged[-2:], [f"{EXPORT},SHK_SUBMISSION_TOKEN=t1", "--comment=t1"])
        self.assertEqual(self.build().argv[-2:], [EXPORT, "--dependency=singleton"])
        for token in ("", "-x", "a b", "a,b", "x" * 129):
            with self.subTest(token=token):
                self.refused(1, "spec_invalid", submission_token=token, hold=True)

    def test_frozen_spec_document(self):
        built = self.build(resubmit="fixed the input path", array="4%2")
        doc = json.loads(built.text)
        self.assertEqual(built.text, spec.canonical(doc))
        self.assertEqual(
            set(doc),
            {
                "schema",
                "hold",
                "submission_token",
                "name",
                "project",
                "campaign",
                "task",
                "run_dir",
                "resources",
                "argv",
                "script",
                "resubmit_reason",
                "shk",
                "git",
                "created_utc",
            },
        )
        self.assertEqual(
            (doc["name"], doc["run_dir"], doc["argv"], doc["created_utc"]),
            (NAME, RUN, built.argv, "2026-10-10T12:00:05Z"),
        )
        digest = hashlib.sha256(SCRIPT).hexdigest()
        self.assertEqual(doc["script"], {"name": "job.sh", "sha256": digest})
        self.assertEqual((built.sha256, built.script), (doc["script"]["sha256"], SCRIPT))
        self.assertEqual(
            doc["resources"],
            {
                "partition": "normal",
                "cpus": 2,
                "tasks": 1,
                "gpus": 0,
                "mem_mb": 4096,
                "minutes": 90,
                "requeue": False,
                "array": {"count": 4, "throttle": 2},
                "constraint": None,
                "signal": None,
                "after_ok": [],
            },
        )
        self.assertEqual((doc["resubmit_reason"], doc["git"]), ("fixed the input path", None))
        self.assertTrue(doc["shk"].startswith("sherlock-kit 0.17.0 ("))

    def test_git_provenance_of_the_project(self):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        git = ["git", "-C", str(self.tmp), "-c", "user.name=t", "-c", "user.email=t@example.test"]
        for argv in (["init", "-q"], ["add", "job.sh"], ["commit", "-qm", "x"]):
            subprocess.run([*git, *argv], check=True, env=env)
        head = subprocess.run(
            [*git, "rev-parse", "HEAD"], check=True, env=env, capture_output=True, text=True
        ).stdout.strip()
        self.assertEqual(json.loads(self.build().text)["git"], {"head": head, "dirty": False})
        (self.tmp / "job.sh").write_bytes(SCRIPT + b"echo changed\n")
        self.assertEqual(json.loads(self.build().text)["git"], {"head": head, "dirty": True})
        # git 1.8.3 has neither -C nor --no-optional-locks; the variable asks the same of a new git.
        tools = self.tmp / "tools"
        tools.mkdir()
        (tools / "git").write_text(
            "#!/bin/sh\n"
            'case "$1" in -*) echo "Unknown option: $1" >&2; exit 129 ;; esac\n'
            '[ "$GIT_OPTIONAL_LOCKS" = 0 ] || exit 1\n'
            f'exec {shlex.quote(shutil.which("git"))} "$@"\n'
        )
        (tools / "git").chmod(0o700)
        with patch.dict(os.environ, {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(self.build().document["git"], {"head": head, "dirty": True})


class CommandLineTests(Case):
    """The real shk submit parser and handler; a refusal comes before any remote call."""

    def setUp(self):
        super().setUp()
        self.remote = self.tmp / "remote"
        (self.tmp / "sherlock-kit.toml").write_text(
            f'project = "demo"\nremote_root = "{self.remote}"\n'
        )

    def submit(self, *extra):
        ctx = cli.Context(
            project_dir=self.tmp, executor="local", env={}, hostname="lab", clock=lambda: NOW
        )
        argv = ["submit", "--task", "train-a", "--script", str(self.tmp / "job.sh")]
        argv += ["--partition", "normal", "--cpus", "2", "--mem", "4G", "--time", "90m", *extra]
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main(argv, modules=[slurm], context=ctx)
        return code, json.loads(out.getvalue())

    def test_blank_options_are_refused_in_every_submit_mode(self):
        for option in ("constraint", "prefer", "signal"):
            forms = ([f"--{option}="], [f"--{option}", ""], [f"--{option}", " \t"])
            for form in forms:
                for mode in ([], ["--dry-run"], ["--preflight"]):
                    with self.subTest(form=form, mode=mode):
                        code, report = self.submit(*form, *mode)
                        self.assertEqual(
                            (code, report["ok"], report["error"], report["message"]),
                            (1, False, "spec_invalid", f"--{option} must not be empty"),
                        )
        self.assertFalse(self.remote.exists())

    def test_dry_run_without_the_options_is_the_direct_build_byte_for_byte(self):
        # The parser leaves an omitted option None, which is what the golden tests build from.
        code, report = self.submit("--dry-run")
        built = self.build(run_dir=f"{self.remote}/runs/{NAME}")
        self.assertEqual((code, report["argv"]), (0, built.argv))
        self.assertEqual(spec.canonical(report["spec"]), built.text)


if __name__ == "__main__":
    unittest.main()
