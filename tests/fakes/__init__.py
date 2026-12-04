"""Shared offline test fakes, and the hermetic suite setup that importing them performs.

Every test module imports this package, so both entry points (``tests/run_suite.py`` and
``python3 -m unittest discover -s tests``) run the setup once, before any test:

- inherited SIGCHLD and SIGINT dispositions are reset; inherited scheduler and kit state is removed
  from ``os.environ``: ``SLURM_*``, ``SBATCH_*``, ``SQUEUE_*``, ``SACCT_*``, ``SCANCEL_*``,
  ``SHK_*`` (except the suite knobs ``SHK_BUILD_PYTHON``, ``SHK_TEST_WHEELHOUSE`` and ``SHK_REQUIRE_ALL``),
  ``SHERLOCK_KIT_*`` and exported shell functions (``BASH_FUNC_*``, which bash, Sherlock's
  ``sh``, runs instead of a command on PATH);
- a tripwire of blocking stubs for every Slurm client and for ``ssh`` is put first on PATH, so
  per-test fakes (prepended later) shadow it and it shadows the system clients; rsync stays
  real, and the ssh command shk hands it through ``-e`` meets the stub. A stub records its call
  (``tripwire_hits()``) and exits ``TRIPWIRE_RC``; ``run_suite.py`` fails a run with hits
  (``unittest discover`` cannot, so a test that expects a failure still passes there);
- the tripwire is written under TMPDIR, where the tests write their fakes too, and must run
  there: a fake that cannot execute (a noexec mount) falls through to the next PATH entry, so
  a TMPDIR that cannot execute files is refused with RuntimeError.

``install_fake_ssh(directory)`` writes ``directory/fake-bin/ssh``, a wrapper that
runs ``fake_ssh.py`` with the test interpreter, and returns a ``FakeSsh``:
``.path`` (the wrapper), ``.bin`` (prepend to PATH), ``.env(**knobs)`` (PATH plus
FAKE_SSH_RECORD plus knobs such as FAKE_SSH_MODE / FAKE_SSH_MASTER /
FAKE_SSH_HANG / FAKE_SSH_BANNER, for ``unittest.mock.patch.dict(os.environ, ...)``) and
``.calls()`` (every recorded argv[1:], in order). ``real_ssh()`` finds the system OpenSSH
client behind the tripwire, for the tests that run it with their own ``-F`` configuration
(which keeps the user's configuration and control sockets out). ``SRC`` is the package source
root for tests that import ``sherlock_kit`` without installing it; ``in_git()`` tells
whether ``ROOT`` is the top of a git checkout.

Marlowe: ``marlowe_config(directory, **keys)`` writes ``directory/sherlock-kit.toml`` for site
marlowe with the synthetic project ``demo-mw`` and account ``MARLOWE_ACCOUNT`` (keys add or
replace TOML values, given as TOML text); ``marlowe_site(on_cluster)`` patches the packaged
Marlowe record so that its on-cluster predicate answers ``on_cluster`` instead of looking for
Marlowe's Slurm configuration on this machine. Tests that let shk detect a Marlowe executor
use it, so that they do not depend on the machine they run on.
"""

import atexit
import dataclasses
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FAKE_SSH = Path(__file__).with_name("fake_ssh.py")
SCRUBBED = (
    "SLURM_",
    "SBATCH_",
    "SQUEUE_",
    "SACCT_",
    "SCANCEL_",
    "SHK_",
    "SHERLOCK_KIT_",
    "BASH_FUNC_",
)
SUITE_KNOBS = ("SHK_BUILD_PYTHON", "SHK_TEST_WHEELHOUSE", "SHK_REQUIRE_ALL")
SLURM_CLIENTS = (
    "sacct",
    "sacctmgr",
    "salloc",
    "sattach",
    "sbatch",
    "sbcast",
    "scancel",
    "scontrol",
    "scrontab",
    "sdiag",
    "sinfo",
    "sprio",
    "squeue",
    "sreport",
    "srun",
    "sshare",
    "sstat",
    "strigger",
)
TRIPWIRE_RC = 97
MARLOWE_ACCOUNT = "marlowe-m000000"


def _scrub():
    for name in list(os.environ):
        if name.startswith(SCRUBBED) and name not in SUITE_KNOBS:
            del os.environ[name]
    # An inherited SIGCHLD of SIG_IGN reaps children at once, so every exit status reads as 0.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    # An inherited SIG_IGN for SIGINT (a background job of a script) would also be inherited by
    # the shk children the tests start and interrupt; a handled signal is SIG_DFL after exec.
    signal.signal(signal.SIGINT, signal.default_int_handler)


def _tripwire():
    """Write the blocking clients under TMPDIR, check that they run, put them first on PATH."""
    tripwire = Path(tempfile.mkdtemp(prefix="shk-tests-")) / "tripwire"
    atexit.register(shutil.rmtree, tripwire.parent, True)
    log = tripwire.with_name("tripwire.log")
    tripwire.mkdir()
    for tool in (*SLURM_CLIENTS, "ssh"):
        client = "ssh client" if tool == "ssh" else f"Slurm client {tool}"
        (tripwire / tool).write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "{tool} $*" >>{shlex.quote(str(log))}\n'
            f'echo "sherlock-kit tests: blocked the real {client}; fake it" >&2\n'
            f"exit {TRIPWIRE_RC}\n",
            encoding="utf-8",
        )
        (tripwire / tool).chmod(0o755)
    try:
        code = subprocess.run([tripwire / "sbatch"], capture_output=True, check=False).returncode
    except OSError:
        code = None
    log.write_text("", encoding="utf-8")
    if code != TRIPWIRE_RC:
        raise RuntimeError(
            f"TMPDIR {tripwire.parent.parent} cannot execute files (a noexec mount?): the "
            "tests write fake ssh and Slurm tools there, and a fake that cannot run falls "
            "through to the real client on PATH; set TMPDIR to a directory that allows execution"
        )
    os.environ["PATH"] = f"{tripwire}{os.pathsep}{os.environ.get('PATH', '')}"
    return tripwire


def tripwire_hits() -> list:
    """The Slurm client and ssh calls the tripwire blocked so far, as "tool args" lines."""
    return TRIPWIRE.with_name("tripwire.log").read_text(encoding="utf-8").splitlines()


def real_ssh():
    """The system OpenSSH client behind the tripwire, or None, for tests that pass their own -F."""
    path = os.environ.get("PATH", "").split(os.pathsep)
    return shutil.which("ssh", path=os.pathsep.join(d for d in path if d != str(TRIPWIRE)))


_scrub()
TRIPWIRE = _tripwire()
# Override inherited Hypothesis paths before any test imports Hypothesis.
os.environ["HYPOTHESIS_STORAGE_DIRECTORY"] = str(TRIPWIRE.parent / "hypothesis")


@dataclass(frozen=True)
class FakeSsh:
    bin: Path
    record: Path

    @property
    def path(self) -> Path:
        return self.bin / "ssh"

    def env(self, **knobs) -> dict:
        path = f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}"
        return {"PATH": path, "FAKE_SSH_RECORD": str(self.record), **knobs}

    def calls(self) -> list:
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]


def in_git() -> bool:
    """True when ROOT itself is the top of a git checkout (not, say, an sdist unpacked inside one)."""
    top = (
        subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
        if shutil.which("git")
        else None
    )
    return (
        top is not None
        and top.returncode == 0
        and Path(top.stdout.strip()).resolve() == ROOT.resolve()
    )


def install_fake_ssh(directory) -> FakeSsh:
    bin_dir = Path(directory) / "fake-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrapper = bin_dir / "ssh"
    command = shlex.join([sys.executable, "-B", str(FAKE_SSH)])
    wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    return FakeSsh(bin_dir, Path(directory) / "ssh-calls.jsonl")


def marlowe_config(directory, **keys) -> Path:
    values = {"site": '"marlowe"', "project": '"demo-mw"', "account": f'"{MARLOWE_ACCOUNT}"'}
    values.update(keys)
    path = Path(directory) / "sherlock-kit.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{key} = {value}\n" for key, value in values.items()))
    return path


@contextmanager
def marlowe_site(on_cluster: bool = False):
    from sherlock_kit import sites

    record = dataclasses.replace(sites.MARLOWE, on_cluster=lambda _host, _env: on_cluster)
    with patch.dict(sites.SITES, {record.name: record}):
        yield record
