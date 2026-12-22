"""The suite stays offline inside a Sherlock job and next to open control masters: importing
fakes (both entry points do) scrubs the inherited scheduler environment, puts blocking Slurm
clients and ssh on PATH behind the per-test fakes, and refuses a TMPDIR that cannot execute the
fakes written there; run_suite.py fails a run in which a test reached the tripwire."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fakes import ROOT, SRC, TRIPWIRE, install_fake_ssh, real_ssh
from fakes.fakeslurm import BIN, FakeSlurm

TESTS = Path(__file__).resolve().parent
# A Sherlock array element's environment (synthetic values), plus what users export.
JOB_ENV = {
    "SLURM_JOB_ID": "900002",
    "SLURM_JOBID": "900002",
    "SLURM_ARRAY_JOB_ID": "900001",
    "SLURM_ARRAY_TASK_ID": "0",
    "SLURM_CLUSTER_NAME": "sherlock",
    "SLURM_CONF": "/synthetic/slurm.conf",
    "SLURM_JOB_NAME": "shk.demo.probe.0123456789",
    "SBATCH_ACCOUNT": "leaky",
    "SQUEUE_FORMAT": "%.18i %.9P",
    "SACCT_FORMAT": "JobID,State",
    "SCANCEL_INTERACTIVE": "1",
    "SHK_EXECUTOR": "local",
    "SHK_NAME": "shk.demo.probe.0123456789",
    "SHERLOCK_KIT_STATE_ROOT": "/synthetic/state",
}
# The probe fails as execve does on a noexec mount (EACCES).
NOEXEC = (
    "import subprocess\n"
    "def denied(argv, *args, **kwargs):\n"
    "    raise PermissionError(13, 'Permission denied', argv[0])\n"
    "subprocess.run = denied\n"
    "import fakes\n"
)


def child(code, **env):
    """Run code in a new interpreter that imports fakes from tests/, as the suite does."""
    path = os.pathsep.join([str(TESTS), str(SRC)])
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PYTHONPATH": path, **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def noexec_directory():
    """A writable directory on a noexec mount, if this machine has one (never mounts one)."""
    for name in ("/dev/shm", "/run/lock", os.environ.get("XDG_RUNTIME_DIR")):
        writable = name and os.path.isdir(name) and os.access(name, os.W_OK | os.X_OK)
        if writable and os.statvfs(name).f_flag & os.ST_NOEXEC:
            return name
    return None


class HermeticSuite(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)

    def real_slurm(self, *tools):
        """System-looking clients that record each call; only the tripwire may answer instead."""
        real = self.tmp / "real-slurm"
        real.mkdir()
        for tool in tools:
            (real / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >>"{real}/calls"\n')
            (real / tool).chmod(0o755)
        return real

    def test_inherited_scheduler_kit_and_function_environment_is_scrubbed(self):
        injected = {**JOB_ENV, "BASH_FUNC_squeue%%": "() { :; }"}
        result = child(
            "import json, os, fakes; print(json.dumps(sorted(os.environ)))",
            **injected,
            SHK_REQUIRE_ALL="1",
            SHK_BUILD_PYTHON="/synthetic/python",
            SHK_TEST_WHEELHOUSE="/synthetic/wheelhouse",
            SHK_UNRECOGNIZED="leaky",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        names = set(json.loads(result.stdout))
        self.assertEqual(names & set(injected), set())
        self.assertEqual(
            {name for name in names if name.startswith("SHK_")},
            {"SHK_REQUIRE_ALL", "SHK_BUILD_PYTHON", "SHK_TEST_WHEELHOUSE"},
        )

    def test_run_suite_rejects_invalid_supplied_packaging_paths(self):
        noexec = self.tmp / "not-executable"
        noexec.write_text("not a Python executable")
        for knob, values in {
            "SHK_BUILD_PYTHON": ("", "relative/python", str(self.tmp), str(noexec)),
            "SHK_TEST_WHEELHOUSE": ("", "relative/wheels", str(noexec), str(self.tmp)),
        }.items():
            for value in values:
                with self.subTest(knob=knob, value=value):
                    result = child(
                        "import run_suite, unittest; "
                        "unittest.defaultTestLoader.discover = lambda *a, **kw: "
                        "unittest.TestSuite(); raise SystemExit(run_suite.main())",
                        **{knob: value},
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(knob, result.stderr)
                    self.assertNotIn("Ran ", result.stderr)

    def test_hypothesis_storage_is_private_and_removed_at_exit(self):
        for inherited in (self.tmp / "home" / ".hypothesis", ROOT / ".hypothesis"):
            with self.subTest(inherited=inherited):
                result = child(
                    "import json, os, fakes\n"
                    "from hypothesis.configuration import storage_directory\n"
                    "from pathlib import Path\n"
                    "storage = storage_directory('examples')\n"
                    "path = Path(getattr(storage, 'path', storage))\n"
                    "path.mkdir(parents=True, exist_ok=True)\n"
                    "(path / 'probe').write_text('private')\n"
                    "print(json.dumps([str(path), str(fakes.TRIPWIRE.parent)]))\n",
                    HYPOTHESIS_STORAGE_DIRECTORY=str(inherited),
                    HOME=str(self.tmp / "home"),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                storage, temporary = map(Path, json.loads(result.stdout))
                self.assertEqual(storage, temporary / "hypothesis" / "examples")
                self.assertFalse(temporary.exists())
                self.assertFalse(inherited.exists())

    def test_run_suite_fails_skips_when_required(self):
        code = (
            "import unittest, run_suite\n"
            "class Skipped(unittest.TestCase):\n"
            "    @unittest.skip('missing prerequisite')\n"
            "    def test_skip(self): pass\n"
            "suite = unittest.TestSuite([Skipped('test_skip')])\n"
            "unittest.defaultTestLoader.discover = lambda *a, **kw: suite\n"
            "raise SystemExit(run_suite.main())\n"
        )
        for knob in ("CI", "SHK_REQUIRE_ALL"):
            with self.subTest(knob=knob):
                result = child(code, **{knob: "1"})
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("skipped tests are failures", result.stderr)

    def test_real_clients_are_blocked_through_exported_functions_and_path_fallthrough(self):
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("needs bash")
        shim = self.tmp / "bash-as-sh"  # Sherlock's sh is bash, which imports functions
        shim.mkdir()
        (shim / "sh").symlink_to(bash)
        real = self.real_slurm("squeue", "scancel", "scontrol")
        code = (
            "import json, fakes\n"
            "from sherlock_kit import executor\n"
            "local = executor.LocalExecutor()\n"
            "cancel = executor.run_program(local, 'cancel', ['shk.demo.t.0123456789'])\n"
            "job = executor.run_program(local, 'allocation', ['job', '44'])\n"
            "print(json.dumps([cancel.stdout, job.stdout, job.stderr, fakes.tripwire_hits()]))\n"
        )
        result = child(
            code,
            **JOB_ENV,
            PATH=f"{shim}{os.pathsep}{os.environ['PATH']}{os.pathsep}{real}",
            **{"BASH_FUNC_squeue%%": f'() {{ "{real}/squeue" "$@"; }}'},
        )
        calls = real / "calls"
        self.assertEqual(calls.read_text() if calls.exists() else "", "")
        self.assertEqual(result.returncode, 0, result.stderr)
        cancel, job, error, hits = json.loads(result.stdout)
        self.assertEqual(cancel, "SHK_REFUSED squeue\n")
        self.assertIn("SHK_RC 97\n", job)
        self.assertIn("blocked the real Slurm client scontrol", error)
        self.assertEqual(
            [hit.split()[:2] for hit in hits], [["squeue", "-h"], ["scontrol", "show"]]
        )

    def test_per_test_fakes_stay_ahead_of_the_tripwire(self):
        path = FakeSlurm(self.tmp).env()["PATH"]
        self.assertEqual(shutil.which("squeue", path=path), str(BIN / "squeue"))
        self.assertEqual(shutil.which("scontrol", path=path), str(TRIPWIRE / "scontrol"))
        self.assertEqual(shutil.which("ssh", path=path), str(TRIPWIRE / "ssh"))
        fake = install_fake_ssh(self.tmp)
        self.assertEqual(shutil.which("ssh", path=fake.env()["PATH"]), str(fake.path))

    def test_a_kit_call_over_ssh_without_a_fake_ssh_is_blocked(self):
        # Hosts that are no one's alias, in case the stub ever failed; doctor only checks masters.
        (self.tmp / "sherlock-kit.toml").write_text(
            'control_host = "shk-test.invalid"\ndata_host = "shk-test-dtn.invalid"\n'
        )
        argv = ["--project-dir", str(self.tmp), "--executor", "ssh", "doctor"]
        result = child(
            "import contextlib, io, json, fakes\n"
            "from sherlock_kit import cli\n"
            "with contextlib.redirect_stdout(io.StringIO()) as out:\n"
            f"    code = cli.main({argv!r})\n"
            "print(json.dumps([code, json.loads(out.getvalue()), fakes.tripwire_hits()]))\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        code, report, hits = json.loads(result.stdout)
        self.assertEqual(code, 4)
        self.assertEqual(report["masters"], {"control": "unavailable", "data": "unavailable"})
        self.assertIn("blocked the real ssh client", json.dumps(report["problems"]))
        self.assertEqual(
            hits,
            [
                "ssh -O check -oBatchMode=yes -oProxyCommand=false shk-test.invalid",
                "ssh -O check -oBatchMode=yes -oProxyCommand=false shk-test-dtn.invalid",
            ],
        )

    def test_the_real_ssh_helper_looks_only_behind_the_tripwire(self):
        system = self.tmp / "system-bin"  # a stand-in for the system client; never run
        system.mkdir()
        (system / "ssh").write_text("#!/bin/sh\nexit 0\n")
        (system / "ssh").chmod(0o755)
        for path, found in (
            (f"{TRIPWIRE}{os.pathsep}{system}", str(system / "ssh")),
            (str(TRIPWIRE), None),
        ):
            with self.subTest(path=path), patch.dict(os.environ, {"PATH": path}):
                self.assertEqual(shutil.which("ssh"), str(TRIPWIRE / "ssh"))
                self.assertEqual(real_ssh(), found)
        found = real_ssh()
        self.assertTrue(found is None or Path(found).parent != TRIPWIRE, found)

    def test_run_suite_fails_a_run_that_reached_the_tripwire(self):
        # A fail-closed test passes on the stub's nonzero exit; only run_suite's hit check fails it.
        for command in ("scancel -u someone --name=x", "ssh -O check -oBatchMode=yes x.invalid"):
            code = (
                "import subprocess, sys, unittest\n"
                "import run_suite\n"
                "class Leak(unittest.TestCase):\n"
                "    def test_fail_closed(self):\n"
                f"        argv = ['sh', '-c', {command!r}]\n"
                "        self.assertNotEqual(subprocess.run(argv, check=False).returncode, 0)\n"
                "suite = unittest.TestSuite([Leak('test_fail_closed')])\n"
                "unittest.defaultTestLoader.discover = lambda *args, **kwargs: suite\n"
                "sys.exit(run_suite.main())\n"
            )
            with self.subTest(command=command):
                result = child(code)
                self.assertIn("OK", result.stderr)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("reached the Slurm tripwire instead of a fake:\n", result.stderr)
                self.assertIn(f"  {command}\n", result.stderr)

    def test_a_tmpdir_that_cannot_execute_is_refused(self):
        cases = [("simulated", NOEXEC, {})]
        mount = noexec_directory()
        if mount:
            cases.append((mount, "import fakes", {"TMPDIR": mount}))
        for label, code, env in cases:
            with self.subTest(label):
                result = child(code, **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("cannot execute files", result.stderr)


if __name__ == "__main__":
    unittest.main()
