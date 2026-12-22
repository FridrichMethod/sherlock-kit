"""Offline submit checks, the job name, the sbatch argv and the frozen job spec.

Nothing here touches the network. build() looks partitions up in the table of the site it gets
(Sherlock by default), and raises ShkError with exit 3 for an unlisted
partition or one without batch jobs (dev), a partition set with a borrowed member
(partitions_incompatible), GPUs or requeue its profile forbids, a denylisted
option (--comment only with a token) or a hetjob separator in the leading #SBATCH block, or a
borrowed partition without --courtesy-ack; exit 1 (spec_invalid, script_unreadable) for bad
memory, time, array, dependency or --submission-token grammar, a partition named twice in a set,
--hold without a token, an unreadable script or one over 1 MiB, an empty --task or --campaign,
or an empty or whitespace-only --constraint, --prefer or --signal (the usual cause is an unset
shell variable). --partition P,P is a set of compatible partitions (listed, taking batch jobs,
none borrowed), passed to sbatch as given; it requeues by default when a member allows requeue.
A given --constraint, --prefer or --signal goes to sbatch unchanged (Slurm checks it); an omitted
one adds nothing to the argv. Each dependency value must be one job id, since shk joins them into
its own --dependency string, where a ',' or '?' would add clauses.

A site with an account rule (Marlowe) needs the configuration's account, which is never guessed:
without it build() is exit 1 config_required, dry run included. Its argv names the account as
--account directly after --partition; a Sherlock argv has no --account.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sherlock_kit import cpu_threads, partitions, sites, version_line
from sherlock_kit.config import ProjectConfig
from sherlock_kit.errors import EXIT_LOCAL, EXIT_REFUSED, ShkError

SCRIPT_LIMIT = 1 << 20  # bytes
ARRAY_MAX_TASKS = 1000  # Sherlock max_array_tasks (2026-10-10); indices are 0..count-1
NAME = re.compile(r"shk\.[a-z0-9][a-z0-9-]{0,23}\.[a-z0-9-]{1,20}\.[0-9a-f]{10}")
RUN_DIR = re.compile(r"/[A-Za-z0-9_./-]+")
MEMORY = re.compile(r"([1-9][0-9]*)([MG])", re.IGNORECASE)
DURATION = re.compile(r"([1-9][0-9]*)([hm])")
CLOCK_TIME = re.compile(r"([0-9]+):([0-5][0-9]):([0-5][0-9])")
ARRAY = re.compile(r"([0-9]+)(?:%([0-9]+))?")
JOB_ID = re.compile(r"[1-9][0-9]*(?:_[0-9]+)?")  # one --after-ok value: N or N_TASK
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")  # no ",": it rides in --export
# #SBATCH options that shk sets on the command line, that sbatch refuses beside those, that would
# bypass the profile, or that keep sbatch from returning before the job ends (--wait).
DENIED_LONG = (
    "account",
    "exclude",
    "gres",
    "gpus",
    "cpus-per-gpu",
    "tres-per-task",
    "partition",
    "array",
    "dependency",
    "begin",
    "job-name",
    "hold",
    "wait",
)
COMMENT = "comment"  # shk owns Slurm Comment only when --submission-token sets it
DENIED_SHORT = "AxGpadbJHW"  # -b is --begin
FLAGS_WITHOUT_VALUE = "hOQsuvV"  # sbatch short flags that may be bundled before another one
HETJOB_SEPARATORS = ("hetjob", "packjob")  # Slurm reports components as N+k: one name, many jobs


@dataclass(frozen=True)
class Array:
    """--array N%M: count tasks (indices 0..count-1), at most throttle at a time."""

    count: int
    throttle: int | None


@dataclass(frozen=True)
class Resources:
    """The checked resources of one submission."""

    partition: str
    cpus: int
    tasks: int
    gpus: int
    mem_mb: int
    minutes: int
    requeue: bool
    array: Array | None
    constraint: str | None
    signal: str | None
    after_ok: tuple[str, ...]
    prefer: str | None = None
    partitions: tuple[str, ...] | None = None  # the members of a set; None for one partition
    after_corr: tuple[str, ...] = ()


@dataclass(frozen=True)
class Spec:
    """What submit sends: name, run directory, sbatch argv, script and the frozen document."""

    name: str
    run_dir: str
    argv: list[str]
    script: bytes
    sha256: str
    profile: partitions.Profile  # of a set: its combined profile, named by the value as given
    document: dict[str, Any]

    @property
    def text(self) -> str:
        """The frozen spec as one canonical JSON line, staged beside the script."""
        return canonical(self.document)


def canonical(value: Any) -> str:
    """Compact JSON with sorted keys: the job-name hash input and the staged spec."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _invalid(message: str) -> ShkError:
    return ShkError(EXIT_LOCAL, "spec_invalid", message)


def checked_text(label: str, value: str) -> str:
    """A --task or --campaign value, which must not be empty (an unset shell variable)."""
    if not value:
        raise _invalid(f"--{label} must not be empty")
    return value


def optional_text(label: str, value: str | None) -> str | None:
    """A --constraint, --prefer or --signal value: omitted (None), or given and not blank."""
    if value is not None and not value.strip():
        raise _invalid(f"--{label} must not be empty")
    return value


def slug(text: str) -> str:
    """Lowercase [a-z0-9-] form of a task, at most 20 characters; "x" when nothing is left."""
    dashed = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return dashed[:20].rstrip("-") or "x"


def job_name(project: str, campaign: str, task: str) -> str:
    """shk.<project>.<slug(task)>.<10 hex of sha256([project, campaign, task])>, <= 60 chars."""
    digest = hashlib.sha256(canonical([project, campaign, task]).encode()).hexdigest()
    return f"shk.{project}.{slug(task)}.{digest[:10]}"


def memory_mb(text: str) -> int:
    """--mem 16G or 16000M in megabytes (G = 1024 M)."""
    match = MEMORY.fullmatch(text)
    if match is None:
        raise _invalid(f"--mem {text!r}: use 16G or 16000M")
    return int(match[1]) * (1024 if match[2].upper() == "G" else 1)


def _seconds(text: str) -> int:
    if duration := DURATION.fullmatch(text):
        return int(duration[1]) * (3600 if duration[2] == "h" else 60)
    if clock := CLOCK_TIME.fullmatch(text):
        hours, mins, secs = (int(part) for part in clock.groups())
        return hours * 3600 + mins * 60 + secs
    return 0


def minutes(text: str) -> int:
    """--time 2h, 90m or H:MM:SS, rounded up to whole minutes."""
    seconds = _seconds(text)
    if seconds == 0:
        raise _invalid(f"--time {text!r}: use 2h, 90m or H:MM:SS (above zero)")
    return -(-seconds // 60)


def array(text: str) -> Array:
    """--array N[%M] with 2 <= N <= 1000 tasks and a throttle 1 <= M <= N."""
    match = ARRAY.fullmatch(text)
    count = int(match[1]) if match else 0
    throttle = int(match[2]) if match and match[2] else None
    if not 2 <= count <= ARRAY_MAX_TASKS or (throttle is not None and not 1 <= throttle <= count):
        raise _invalid(f"--array {text!r}: N[%M] with 2 <= N <= {ARRAY_MAX_TASKS} and 1 <= M <= N")
    return Array(count, throttle)


def run_directory(value: str | None, config: ProjectConfig, name: str) -> str:
    """--run-dir, else <remote_root>/runs/<name>: absolute, [A-Za-z0-9_./-] only, no '..'."""
    run = (f"{config.remote_root}/runs/{name}" if value is None else value).rstrip("/")
    if not RUN_DIR.fullmatch(run) or ".." in run.split("/"):
        raise _invalid(f"--run-dir {run!r} must be absolute, [A-Za-z0-9_./-] only, without '..'")
    return run


def _directive_words(text: str) -> list[str]:
    try:
        return shlex.split(text, comments=True)
    except ValueError:  # an unbalanced quote: plain words can only refuse more, never less
        return text.split()


def directives(script: bytes) -> list[str]:
    """Words of the leading #SBATCH block; like sbatch, stop at the first non-comment line."""
    words: list[str] = []
    for line in script.decode("utf-8", "replace").splitlines():
        if line.startswith("#SBATCH"):
            words += _directive_words(line[len("#SBATCH") :])
        elif line.strip() and not line.lstrip().startswith("#"):
            break
    return words


def denied(word: str, owned: tuple[str, ...] = DENIED_LONG) -> bool:
    """Whether one #SBATCH word sets an option shk owns (long names in owned) or starts a hetjob.

    sbatch parses #SBATCH words with getopt_long, so this follows it: -p, -pgpu, -Hp (value-less
    flags bundle before another), --partition=gpu, --part=gpu (an unambiguous prefix) and
    --gpus-per-node=1 are all denied.
    """
    if word in HETJOB_SEPARATORS:
        return True
    if word.startswith("--"):
        option = word[2:].partition("=")[0]
        if not option:
            return False
        # --mem-per-* conflicts with shk's --mem; as a name in owned it would also deny --mem.
        return option.startswith(("gpus", "mem-per-")) or any(
            name.startswith(option) for name in owned
        )
    if word.startswith("-"):
        flags = word[1:].lstrip(FLAGS_WITHOUT_VALUE)
        return bool(flags) and flags[0] in DENIED_SHORT
    return False


def read_script(path: str, owns_comment: bool = False, site: sites.Site = sites.SHERLOCK) -> bytes:
    """The job script bytes: at most 1 MiB, without a denylisted #SBATCH option."""
    try:
        with open(path, "rb") as stream:
            data = stream.read(SCRIPT_LIMIT + 1)
    except OSError as exc:
        raise ShkError(EXIT_LOCAL, "script_unreadable", f"{path}: {exc.strerror or exc}") from None
    if len(data) > SCRIPT_LIMIT:
        raise _invalid(f"{path} is larger than 1 MiB")
    owned = (*DENIED_LONG, COMMENT) if owns_comment else DENIED_LONG
    refused = [word for word in directives(data) if denied(word, owned)]
    if refused:
        shk = sites.command(site)
        account = "the account comes from the project configuration; " if site.account else ""
        raise ShkError(
            EXIT_REFUSED,
            "sbatch_directive",
            f"{path}: #SBATCH {' '.join(refused)} is reserved to shk",
            hint=f"remove it from the script; the {shk} submit command line has "
            "options for partition, CPUs, memory, GPUs (--gpus), array, dependencies (--after-ok, "
            f"--after-corr) and hold, and shk sets the job name; {account}exclude and begin are "
            f"not supported; {shk} wait replaces --wait (--submission-token sets Comment; "
            "heterogeneous jobs are not supported)",
        )
    return data


def after_ok(values: list[str]) -> tuple[str, ...]:
    """--after-ok job ids, each one N or N_TASK; shk joins them into afterok:A:B itself."""
    for value in values:
        if not JOB_ID.fullmatch(value):
            raise _invalid(
                f"--after-ok {value!r}: give one job id (N or N_TASK) per value; "
                "repeat --after-ok or list several ids after it"
            )
    return tuple(values)


def after_corr(values: list[str]) -> tuple[str, ...]:
    """Whole predecessor IDs. Slurm chooses each corresponding element at scheduling time."""
    for value in values:
        if not re.fullmatch(r"[1-9][0-9]*", value):
            raise _invalid(f"--after-corr {value!r}: give one whole job id per value")
    return tuple(values)


def _batch(profile: partitions.Profile) -> partitions.Profile:
    """The profile of a partition that accepts batch jobs; exit 3 batch_not_allowed otherwise."""
    if not profile.batch:
        raise ShkError(
            EXIT_REFUSED,
            "batch_not_allowed",
            f"partition {profile.name} does not accept batch jobs: {profile.courtesy}",
            hint="run one command there with srun --partition=dev --time=MIN CMD "
            "(sh_dev opens an interactive shell), or use a batch partition such as normal",
        )
    return profile


def _incompatible(message: str) -> ShkError:
    return ShkError(
        EXIT_REFUSED,
        "partitions_incompatible",
        message,
        hint="submit incompatible partitions separately, as different work: "
        "never queue the same work twice",
    )


def partition_request(
    value: str, site: sites.Site = sites.SHERLOCK
) -> tuple[partitions.Profile, tuple[partitions.Profile, ...] | None]:
    """The profile of --partition and, for a set P,P, its member profiles in the order given.

    Partitions are looked up in the site's table. A value without a comma is one listed
    partition that accepts batch jobs. A set is checked in this order: every member listed (the
    empty one included), none repeated, each accepting batch jobs, then compatible: no borrowed
    member. Its combined profile is named by the value as given, is preemptible and allows
    requeue when any member does, allows GPUs only when every member does, and has no courtesy
    text.
    """
    if "," not in value:
        return _batch(partitions.profile(value, site)), None
    names = value.split(",")
    members = tuple(partitions.profile(name, site) for name in names)
    repeated = [name for index, name in enumerate(names) if name in names[:index]]
    if repeated:
        raise _invalid(f"--partition {value!r} names {repeated[0]} twice: give each member once")
    for member in members:
        _batch(member)
    borrowed = [member.name for member in members if member.borrowed]
    if borrowed:
        raise _incompatible(
            f"partitions {value} include the borrowed {', '.join(borrowed)}: a borrowed "
            "partition is submitted alone, after shk occupancy and with --courtesy-ack"
        )
    combined = partitions.Profile(
        name=value,
        preemptible=any(member.preemptible for member in members),
        requeue=any(member.requeue for member in members),
        borrowed=False,
        gpus_allowed=all(member.gpus_allowed for member in members),
        batch=True,
        courtesy="",
    )
    return combined, members


def resources(
    args: argparse.Namespace,
    profile: partitions.Profile,
    members: tuple[partitions.Profile, ...] | None,
) -> Resources:
    """Checked resources; GPUs and requeue follow the profile (requeue defaults to it).

    For a set, profile is its combined profile and members are its partitions: GPUs need every
    member to allow them, and the members are frozen as partitions.
    """
    if args.cpus < 1 or args.tasks < 1 or args.gpus < 0:
        raise _invalid("--cpus and --tasks must be at least 1 and --gpus at least 0")
    without = [found.name for found in members or (profile,) if not found.gpus_allowed]
    if args.gpus and without:
        named = ", ".join(without)
        message = (
            f"partition {named} does not allow GPUs"
            if len(without) == 1
            else f"partitions {named} do not allow GPUs"
        )
        raise ShkError(EXIT_REFUSED, "gpus_not_allowed", message)
    requeue = profile.requeue if args.requeue is None else args.requeue
    if requeue and not profile.requeue:
        raise ShkError(
            EXIT_REFUSED, "requeue_not_allowed", f"partition {profile.name} does not allow requeue"
        )
    return Resources(
        partition=profile.name,
        cpus=args.cpus,
        tasks=args.tasks,
        gpus=args.gpus,
        mem_mb=memory_mb(args.mem),
        minutes=minutes(args.time),
        requeue=requeue,
        array=None if args.array is None else array(args.array),
        constraint=optional_text("constraint", args.constraint),
        prefer=optional_text("prefer", args.prefer),
        signal=optional_text("signal", args.signal),
        after_ok=after_ok(args.after_ok),
        after_corr=after_corr(args.after_corr),
        partitions=None if members is None else tuple(member.name for member in members),
    )


def sbatch_argv(
    name: str,
    run: str,
    wanted: Resources,
    token: str | None = None,
    hold: bool = False,
    account: str | None = None,
) -> list[str]:
    """Sbatch options in the fixed 0.4.0 order; submit.sh appends the staged script path.

    A submission token reaches the job as SHK_SUBMISSION_TOKEN and Slurm Comment; both it and
    --hold come last, so the argv without them is the 0.4.0 one, with one exception: several
    GPUs for one task add --nodes=1 after -G, since Slurm could otherwise spread them over nodes
    that the task does not run on. An account (a site with an account rule) follows --partition;
    without one the argv is that of a kit without sites.
    """
    log = f"{run}/slurm-{'%A_%a' if wanted.array else '%j'}"
    argv = ["sbatch", "--parsable", f"--job-name={name}", f"--partition={wanted.partition}"]
    if account is not None:
        argv.append(f"--account={account}")
    if wanted.array:
        throttle = f"%{wanted.array.throttle}" if wanted.array.throttle else ""
        argv.append(f"--array=0-{wanted.array.count - 1}{throttle}")
    argv.append(f"--cpus-per-task={wanted.cpus}")
    argv += ["--requeue", "--open-mode=append"] if wanted.requeue else ["--no-requeue"]
    argv += [
        f"--ntasks={wanted.tasks}",
        f"--mem={wanted.mem_mb}M",
        f"--time={wanted.minutes}",
        f"--chdir={run}",
        f"--output={log}.out",
        f"--error={log}.err",
    ]
    if wanted.gpus:
        argv += ["-G", str(wanted.gpus)]
    argv += ["--nodes=1"] if wanted.gpus > 1 and wanted.tasks == 1 else []
    if wanted.constraint:
        argv.append(f"--constraint={wanted.constraint}")
    if wanted.prefer:
        argv.append(f"--prefer={wanted.prefer}")
    if wanted.signal:
        argv.append(f"--signal={wanted.signal}")
    exported = f",SHK_SUBMISSION_TOKEN={token}" if token is not None else ""
    argv.append(f"--export=ALL,SHK_NAME={name}{exported}")
    dependency = [f"afterok:{':'.join(wanted.after_ok)}"] if wanted.after_ok else []
    if wanted.after_corr:
        dependency.append(f"aftercorr:{':'.join(wanted.after_corr)}")
    if wanted.array is None:  # singleton is for single jobs only; arrays have no backstop
        dependency.append("singleton")
    if dependency:
        argv.append(f"--dependency={','.join(dependency)}")
    if token is not None:
        argv.append(f"--comment={token}")
    if hold:
        argv.append("--hold")
    return argv


def _git(root: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *argv],
        cwd=root,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},  # git before 2.15 has no option for it
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def git_state(root: Path | None) -> dict[str, Any] | None:
    """HEAD and a dirty flag (tracked files) of the project checkout; None outside git."""
    if root is None:
        return None
    try:
        head = _git(root, "rev-parse", "--verify", "HEAD")
        if head.returncode != 0:
            return None
        status = _git(root, "status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.TimeoutExpired):  # no git binary, or a very slow checkout
        return None
    return {
        "head": head.stdout.strip(),
        "dirty": status.returncode != 0 or bool(status.stdout.strip()),
    }


def account(config: ProjectConfig, site: sites.Site) -> str | None:
    """The configured account of a site with an account rule, None for a site without one.

    config parsing has checked a set account against the rule; a missing one is exit 1
    config_required, with a hint to ask the user which account to charge instead of guessing it.
    """
    if site.account is None:
        return None
    if not config.account:
        raise ShkError(
            EXIT_LOCAL,
            "config_required",
            f"{config.path}: missing account: every {site.display} job names its project "
            "account, and shk never guesses it",
            hint="ask the user which base project account to charge (on "
            f"{site.display}, sacctmgr show assoc user=$USER format=Account%30,QOS lists "
            f'their accounts), then add account = "..." to {config.path}',
        )
    return config.account


def build(
    args: argparse.Namespace,
    config: ProjectConfig,
    now: datetime,
    site: sites.Site = sites.SHERLOCK,
) -> Spec:
    """All offline checks of shk submit on site, then the sbatch argv and the frozen spec."""
    project = config.project
    charged = account(config, site)
    campaign, task = checked_text("campaign", args.campaign), checked_text("task", args.task)
    name = job_name(project, campaign, task)
    profile, members = partition_request(args.partition, site)
    wanted = resources(args, profile, members)
    thread_budget = args.cpu_thread_budget
    thread_policy = cpu_threads.policy(
        config.cpu_thread_budget if thread_budget is None else thread_budget, wanted.cpus
    )
    run = run_directory(args.run_dir, config, name)
    script = read_script(args.script, owns_comment=args.submission_token is not None, site=site)
    if profile.borrowed and not args.courtesy_ack:
        raise ShkError(
            EXIT_REFUSED,
            "courtesy_ack_required",
            f"{profile.name} is borrowed: {profile.courtesy}",
            hint=f"run shk occupancy --partition {profile.name}, then add --courtesy-ack",
        )
    token, hold = args.submission_token, args.hold
    if token is not None and not TOKEN.fullmatch(token):
        raise _invalid("--submission-token must be 1-128 public characters: A-Z a-z 0-9 _ . : -")
    if hold and token is None:
        raise _invalid("--hold needs --submission-token, which shk release checks")
    argv = sbatch_argv(name, run, wanted, token, hold, charged)
    digest = hashlib.sha256(script).hexdigest()
    argv = cpu_threads.command(argv, thread_policy)
    document = {
        "schema": 1,
        "submission_token": token,
        "hold": hold,
        "name": name,
        "project": project,
        "campaign": campaign,
        "task": task,
        "run_dir": run,
        "resources": asdict(wanted),
        "argv": argv,
        "script": {"name": Path(args.script).name, "sha256": digest},
        "resubmit_reason": args.resubmit,
        "shk": version_line(),
        "git": git_state(config.root),
        "created_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if not wanted.after_corr:
        del document["resources"]["after_corr"]
    if wanted.prefer is None:
        del document["resources"]["prefer"]
    if wanted.partitions is None:
        del document["resources"]["partitions"]
    if thread_policy is not None:
        document["cpu_thread_policy"] = thread_policy
    return Spec(name, run, argv, script, digest, profile, document)
