"""`shk exec [--timeout DUR] [-- CMD [ARG ...]]`: run a caller's command on the site's control host.

exec is the one command that runs a caller's command, and the one outside the JSON and exit-code
table: the command's stdin, stdout and stderr are those of shk (inherited, streamed), nothing is
captured, parsed or filtered (Sherlock's banner reaches stderr unchanged, site rule 12), and the
exit status is the command's.

- Without CMD (the script form) the command is `bash -l -s`, a login bash that reads its script
  from stdin; a stdin that is a terminal is a usage error (exit 2) before anything runs. With
  `-- CMD ARG...` (the argv form) it is exactly that argv, sent as one shlex-joined remote
  command like every executor run, so nothing is expanded remotely.
- The site: a found configuration of a site other than Sherlock without --site is ShkError
  site_required (hint `shk --site NAME exec ...`), so exec runs off Sherlock only where the
  command line names the site; Context.site refuses a --site that differs from the configuration
  (site_mismatch).
- The executor is the control host's (Context.executor()): ssh runs the master preflight
  (`ssh -O check`) and then the dial of executor.DIAL, so no login ever starts and the data host
  is never used; the local executor (a login node or a job, by detect()) runs the same argv here.
- A site with a Slurm client environment (Marlowe) gets data/remote/site-env.sh in front in both
  executors, ["sh", "-c", <site-env.sh> + 'exec "$@"', "shk-exec", BIN, CONF, *argv], so the
  Slurm clients and SLURM_CONF are there in both forms.
- --timeout DUR (30s, 90m, 2h or H:MM:SS; at least 1 s, no upper bound; default 120 s) wraps the
  command in GNU `timeout --kill-after=10s SECONDS` under a waiting sh, ["sh", "-c",
  'timeout "$@"; exit', "shk-exec", "--kill-after=10s", "SECONDSs", *argv], which ends it
  on the remote side: exit 124, or 137 after the kill, which the waiting sh survives and
  reports as an exit status that ssh passes on. The local backstop: a child still alive
  SECONDS + KILL_AFTER + connect_timeout (ssh only) + MARGIN seconds after its start has its
  whole process group killed, and exec writes `shk: timeout: ...` (the remote side may still be
  running) and exits 124. An interrupt kills that group too.
- Every failure of shk itself before or during the dial (auth_required, unavailable,
  config_invalid, site_mismatch, site_required, executor_invalid, ...) is exit 255, like ssh's own
  failures: stdout stays empty and stderr gets `shk: TOKEN: MESSAGE` and, when there is one,
  `shk: hint: HINT`. A command that itself exits 255 looks the same.

exec has no content policy, no JSON, no retries and no pty, and it writes no state or file.
"""

from __future__ import annotations

import argparse
import functools
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, NoReturn

from sherlock_kit import executor as executors
from sherlock_kit import sites, spec
from sherlock_kit.errors import EXIT_LOCAL, Outcome, ShkError

if TYPE_CHECKING:
    from sherlock_kit.cli import Context
    from sherlock_kit.slurm import Subparsers

SCRIPT = ("bash", "-l", "-s")  # the script form: a login bash that reads its script from stdin
DEFAULT_TIMEOUT = 120  # seconds
KILL_AFTER = 10  # seconds from timeout's TERM to its KILL
MARGIN = 5  # seconds the local backstop waits beyond the remote bound and the connect timeout
FORMS = "30s, 90m, 2h or H:MM:SS"
SECONDS = re.compile(r"([1-9][0-9]*)s")
EXIT_TIMEOUT = 124  # GNU timeout's status when it fired, also the backstop's
EXIT_FAILED = 255  # shk itself failed, as ssh's own failures are


def register(subparsers: Subparsers) -> None:
    """Add the exec command."""
    parser = subparsers.add_parser(
        "exec",
        usage="%(prog)s [-h] [--timeout DUR] [-- CMD [ARG ...]]",
        help="run a command on the cluster; prints the command's own output and exit status, "
        "not JSON",
        description="Without CMD, run a login bash (bash -l -s) that reads its script from "
        "stdin; with -- CMD ARG..., run exactly that argv, nothing expanded remotely. stdin is "
        "forwarded and the output streams unchanged. Exit status: the command's; 124 (137 "
        "after the kill) when the timeout fired; 255 when shk or ssh failed; 2 usage.",
    )
    parser.add_argument(
        "--timeout",
        type=timeout_seconds,
        default=DEFAULT_TIMEOUT,
        metavar="DUR",
        help=f"end the command after this long, at least 1s: {FORMS} (default 120s)",
    )
    parser.add_argument(
        "argv", nargs="*", metavar="CMD", help="after --: the command and its arguments"
    )
    parser.set_defaults(handler=functools.partial(remote_exec, usage=parser.error))


def timeout_seconds(text: str) -> int:
    """--timeout DUR in whole seconds, at least 1; another value is an argparse usage error."""
    match = SECONDS.fullmatch(text)
    seconds = int(match[1]) if match else spec._seconds(text)  # 0 for any other form
    if seconds < 1:
        raise argparse.ArgumentTypeError(f"{text!r}: use {FORMS}, at least 1s")
    return seconds


def remote_argv(site: sites.Site, argv: Sequence[str], seconds: int) -> list[str]:
    """The argv bounded by GNU timeout under a waiting sh, behind the site's Slurm environment.

    timeout's KILL goes to its own process group, timeout included; the sh outside that group
    reports 137 as an exit status, where a shell that exec'd timeout would die with it, which
    sshd sends as exit-signal and OpenSSH turns into 255. `; exit` keeps bash-as-sh from
    exec'ing timeout.
    """
    wait = 'timeout "$@"; exit'
    bounded = ["sh", "-c", wait, "shk-exec", f"--kill-after={KILL_AFTER}s", f"{seconds}s", *argv]
    if site.slurm is None:
        return bounded
    prelude = executors.program_text("site-env") + 'exec "$@"\n'
    return ["sh", "-c", prelude, "shk-exec", site.slurm.bin, site.slurm.conf, *bounded]


def _say(token: str, message: str, hint: str | None = None) -> None:
    """Write an error of shk itself on stderr, as `shk: TOKEN: MESSAGE` and `shk: hint: HINT`."""
    sys.stderr.write(f"shk: {token}: {message}\n")
    if hint:
        sys.stderr.write(f"shk: hint: {hint}\n")
    sys.stderr.flush()


def _site(ctx: Context) -> sites.Site:
    """The site of the command; a found configuration of a site other than Sherlock needs --site."""
    found = ctx.config
    if found is not None and ctx.site_override is None and found.site != sites.SHERLOCK.name:
        site = sites.site(found.site)
        raise ShkError(
            EXIT_LOCAL,
            "site_required",
            f"{found.path} is a configuration of site {found.site}, and exec runs on "
            f"{site.display} only when --site {found.site} names it",
            hint=f"{sites.command(site)} exec ...",
        )
    return ctx.site


def _run(command: Sequence[str], limit: float, ex: executors.Executor) -> int:
    """Run command with inherited streams; kill its process group after limit seconds."""
    try:
        child = subprocess.Popen(command, start_new_session=True)
    except OSError as exc:
        _say("unavailable", f"cannot start {command[0]}: {exc.strerror or exc}")
        return EXIT_FAILED
    with child:
        try:
            code = child.wait(timeout=limit)
        except BaseException as exc:  # the backstop or an interrupt: the whole group goes
            with suppress(ProcessLookupError):  # the group is already gone, which is the goal
                os.killpg(child.pid, signal.SIGKILL)
            if not isinstance(exc, subprocess.TimeoutExpired):
                raise
            if isinstance(ex, executors.SshExecutor):
                _say(
                    "timeout",
                    f"no exit status within {limit:g} s; killed the local ssh and its process "
                    f"group; the remote side may still be running on {ex.host}",
                    hint=f"check for what is left with {sites.command(ex.site)} exec before "
                    "running the command again",
                )
            else:
                _say(
                    "timeout",
                    f"no exit status within {limit:g} s; killed the command's process group; a "
                    "process that left that group may still be running",
                )
            return EXIT_TIMEOUT
    return code if code >= 0 else 128 - code  # killed by signal N: 128 + N, as a shell reports


def remote_exec(
    args: argparse.Namespace, ctx: Context, *, usage: Callable[[str], NoReturn]
) -> Outcome:
    """`shk exec`: the module docstring gives the contract; stdout carries only the command's."""
    if not args.argv and os.isatty(0):
        usage(
            "the script form reads its script from stdin, which is a terminal: pipe or "
            "redirect a script, or pass -- CMD ARG..."
        )
    try:
        _site(ctx)
        ex = ctx.executor()
        command = ex.command(remote_argv(ex.site, args.argv or SCRIPT, args.timeout))
    except ShkError as exc:
        _say(exc.token, exc.message, exc.hint)
        return Outcome.text("", EXIT_FAILED)
    connect = ex.connect_timeout if isinstance(ex, executors.SshExecutor) else 0
    return Outcome.text("", _run(command, args.timeout + KILL_AFTER + connect + MARGIN, ex))
