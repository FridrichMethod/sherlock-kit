"""shk cancel --job-id: cancel chosen PENDING elements of one own array, matched by slurmctld.

Read (data/remote/array.sh: scontrol, then sacct), plan each index, dispatch one scancel --ctld of
N_[LIST] (data/remote/cancel-pending.sh), read again and settle each index. The controller matches
element, owner, name and the base state PENDING under one lock, so an element that starts after
the first read is left alone, and clears only the listed indices of a record that several unsplit
indices share. It has no filter for the Comment or for an earlier start: the token is checked in
the first read, and a history stays its own question (see _history). scancel exits 0 whatever it
cancelled, so only its line for an index and the second read settle that index. An index cancelled
out of the array record leaves no record in the controller and no row in accounting: its line
"Terminating job N_[...]" together with its absence afterwards is the only proof.
"""

from __future__ import annotations

import argparse
import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sherlock_kit import control, details, executor, sites, spec
from sherlock_kit.errors import EXIT_LOCAL, EXIT_REFUSED, Outcome, ShkError

if TYPE_CHECKING:
    from sherlock_kit.cli import Context
    from sherlock_kit.slurm import Reply

# The scancel series whose --ctld path was read at source, each with its first release read.
VERSIONS = {(25, 5): 2, (25, 11): 0}
VERSION = re.compile(r"slurm ([0-9]+)\.([0-9]+)\.([0-9]+)(?:-[0-9]+)?")
MAX_JOB_ID = 0x03FFFFFF  # for a larger (federated) id scancel silently leaves the --ctld path
REQUIRED = ("--expect-name", "--expect-token", "--indices", "--pending")  # with --job-id
OPTIONS = (*REQUIRED, "--never-started", "--dry-run")  # only with --job-id
NO_INDEX = "4294967294"  # ArrayTaskId of an array record that has no unsplit index left
INDICES = re.compile(r"[0-9]{1,7}(?:-[0-9]{1,7})?(?:,[0-9]{1,7}(?:-[0-9]{1,7})?)*")
# ArrayTaskId: a, a-b and a-b:step parts, with the throttle of the array record. A list that
# Slurm cut ("...") does not match.
EXPRESSION = re.compile(
    r"([0-9]+(?:-[0-9]+(?::[0-9]+)?)?(?:,[0-9]+(?:-[0-9]+(?::[0-9]+)?)?)*)(?:%[0-9]+)?"
)
# In the dependency text of squeue an element, as in afterok:N_k(unfulfilled) or after:N_k+5, or
# a whole array, as in aftercorr:N_*(unfulfilled).
DEPENDENCY = re.compile(r"(after[a-z]*):([0-9]+)_([0-9]+|\*)")
OWNER = re.compile(r"[^()]*\(([0-9]+)\)")
ACCEPTED = re.compile(r"scancel: Terminating job (\S+)")
DECLINED = re.compile(r"scancel: error: Kill job error on job id ([0-9]+\S*): (.*)")
ROW = ("JobID", "Cluster", "State", "Restarts", "Submit", "Start", "End", "NodeList", "UID")
ATTEMPT = ("state", "restarts", "submitted_at", "started_at", "ended_at", "nodes")
# States that are no evidence of a start by themselves.
UNSTARTED = {"PENDING", "CANCELLED", "DEADLINE"}
HISTORIES = ("requeued", "started", "unknown", "never_started")  # the earlier one outweighs
# The result of an index that was not dispatched, by the reason of its plan ("unknown" otherwise).
UNDISPATCHED = {
    "identity_mismatch": "identity_mismatch",
    "running": "started",
    "ended": "ended",
    "not_pending": "skipped",
    "dependents": "skipped",
    **{f"history_{history}": "skipped" for history in HISTORIES},
}


@dataclass(frozen=True)
class Record:
    """One record of the array in the controller; state and restarts only when it is verified."""

    job_id: str
    indices: frozenset[int] | None  # None: an ArrayTaskId that cannot be read
    identity: str  # "verified", or the first field that differs: "name", "uid" or "token"
    state: str | None
    restarts: int | None
    nodes: bool


@dataclass(frozen=True)
class Read:
    """One complete array.sh reply."""

    user: str
    uid: int
    host: str
    version: str
    records: list[Record]
    rows: dict[int, list[dict[str, str]]]  # own accounting rows of the elements N_k
    clusters: set[str]  # of every own accounting row of the array
    accounted: bool  # sacct exited 0 and every row could be read
    dependents: dict[int, list[str]] | None  # own pending jobs by element; None: not read


@dataclass(frozen=True)
class Seen:
    """What one read says about one index."""

    job_id_raw: str | None
    state: str | None
    restarts: int | None
    identity: str | None  # None without a controller record
    history: str
    attempts: list[dict[str, Any]]
    held: int  # controller records that hold the index

    def document(self) -> dict[str, Any]:
        """The public part."""
        return {
            "job_id_raw": self.job_id_raw,
            "state": self.state,
            "restarts": self.restarts,
            "identity": self.identity,
            "history": self.history,
            "attempts": self.attempts,
        }


@dataclass
class Replies:
    """What the one scancel said per index."""

    array_record: set[int] = field(default_factory=set)  # taken out of the unsplit array record
    own_record: set[int] = field(default_factory=set)  # an element with a record of its own
    declined: dict[int, str] = field(default_factory=dict)
    lost: str | None = None  # why the reply is incomplete, None when scancel exited 0
    messages: str | None = None  # its text, as evidence

    def text(self, index: int) -> str | None:
        """The public part: which record scancel's success line named, or its message."""
        if index in self.array_record:
            return "terminating_array_record"
        if index in self.own_record:
            return "terminating_own_record"
        return self.declined.get(index)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of cancel --job-id, which misuse() ties to it."""
    options = parser.add_argument_group("with --job-id (the first four are required)")
    options.add_argument("--expect-name")
    options.add_argument("--expect-token", help="Slurm Comment to match")
    options.add_argument("--indices", metavar="LIST", help="array indices: 3 or 3,5-7")
    options.add_argument(
        "--pending", action="store_true", help="only elements that are still PENDING"
    )
    options.add_argument(
        "--never-started",
        action="store_true",
        help="skip elements that started, were requeued or have an unknown history",
    )
    options.add_argument("--dry-run", action="store_true", help="read and plan, cancel nothing")


def misuse(args: argparse.Namespace) -> str | None:
    """What argparse cannot say of cancel: the options that its two forms do not share.

    An option of the other form is never ignored: cancel --name NAME --indices 3 would cancel
    every live job of NAME.
    """
    options = {option: getattr(args, option[2:].replace("-", "_")) for option in OPTIONS}
    given = [
        option for option, value in options.items() if value is not None and value is not False
    ]
    if args.job_id is None:
        return f"{', '.join(given)}: only with --job-id" if given else None
    if args.campaign is not None:
        return "--campaign: only with --task"
    missing = [option for option in REQUIRED if option not in given]
    return f"--job-id also requires {', '.join(missing)}" if missing else None


# ---------------------------------------------------------------- indices


def _expand(expression: str) -> frozenset[int] | None:
    """The indices of an ArrayTaskId, or None when it cannot be read."""
    if expression == NO_INDEX:
        return frozenset()
    match = EXPRESSION.fullmatch(expression)
    if match is None:
        return None
    found: set[int] = set()
    for part in match[1].split(","):
        span, _, step = part.partition(":")
        first, _, last = span.partition("-")
        if int(last or first) > MAX_JOB_ID or (step and int(step) == 0):
            return None
        found.update(range(int(first), int(last or first) + 1, int(step or 1)))
    return frozenset(found)


def compact(indices: Iterable[int]) -> str:
    """The sorted list as a,b-c: what --indices reads and N_[...] carries."""
    parts: list[list[int]] = []
    for index in sorted(indices):
        if parts and index == parts[-1][1] + 1:
            parts[-1][1] = index
        else:
            parts.append([index, index])
    return ",".join(str(low) if low == high else f"{low}-{high}" for low, high in parts)


def _requested(text: str) -> list[int]:
    found: set[int] = set()
    if INDICES.fullmatch(text):
        for part in text.split(","):
            first, _, last = part.partition("-")
            span = range(int(first), int(last or first) + 1)
            found.update(span if 0 < len(span) <= spec.ARRAY_MAX_TASKS else (-1,))
    if not found or -1 in found or len(found) > spec.ARRAY_MAX_TASKS:
        raise ShkError(
            EXIT_LOCAL,
            "spec_invalid",
            f"--indices {text[:200]!r}: use N and N-M parts separated by commas, with at most "
            f"{spec.ARRAY_MAX_TASKS} indices",
        )
    return sorted(found)


# ---------------------------------------------------------------- one read


def _record(line: str, name: str, token: str, uid: int) -> tuple[str | None, Record]:
    """(ArrayJobId, record) of one scontrol show job --oneliner line.

    The leading fields are read up to the first JobName, the others only between the expected
    JobName and Command, and Comment only behind WorkDir and where it occurs once there: free
    text (Command, SubmitLine, WorkDir, Comment, paths) cannot stand for a field.
    """
    lead = line.partition(" JobName=")[0]
    ids = details.fields(lead)
    prefix = f"{lead} JobName={name} "
    identity, head = "name", {}
    if line.startswith(f"{prefix}UserId="):
        rest = " " + line.removeprefix(prefix)
        head = details.fields(rest.partition(" Command=")[0])
        owner = OWNER.fullmatch(head.get("UserId", ""))
        if owner is None or int(owner[1]) != uid:
            identity = "uid"
        elif re.findall(r" Comment=(\S*)", rest.partition(" WorkDir=")[2]) != [token]:
            identity = "token"
        else:
            identity = "verified"
    if identity != "verified":
        head = {}
    restarts = head.get("Restarts", "")
    return ids.get("ArrayJobId"), Record(
        job_id=ids.get("JobId", ""),
        indices=_expand(ids.get("ArrayTaskId", "")),
        identity=identity,
        state=head.get("JobState"),
        restarts=int(restarts) if restarts.isdecimal() else None,
        nodes=any(head.get(key, "") not in details.MISSING for key in ("NodeList", "BatchHost")),
    )


def _after(lines: list[str], prefix: str) -> list[str]:
    """What follows prefix on each line that starts with it."""
    return [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]


def _one(lines: list[str], prefix: str) -> str:
    """The value of the one line that starts with prefix, else an empty string."""
    found = _after(lines, prefix)
    return found[0] if len(found) == 1 else ""


def _controller(lines: list[str], job: str, name: str, token: str, uid: int) -> list[Record]:
    """The records of the array, none when the controller does not know the id."""
    answers, code = _after(lines, "SHK_J|"), _one(lines, "SHK_RC scontrol ")
    if code != "0" and not any("Invalid job id specified" in line for line in answers):
        text = " ".join(answers)[-2000:]
        raise control.transient("array", text) or ShkError(
            EXIT_LOCAL, "malformed_read", f"array: scontrol exit {code}: {text}"
        )
    records = []
    for line in answers:
        if not line.startswith("JobId="):
            continue
        array, record = _record(line, name, token, uid)
        if array != job:
            what = "not an array" if array is None else f"an element of array {array}"
            raise ShkError(
                EXIT_REFUSED,
                "not_an_array",
                f"--job-id {job} is {what}",
                hint="give the ArrayJobId of the array; nothing ran",
            )
        records.append(record)
    return records


def _accounting(
    lines: list[str], job: str, uid: int
) -> tuple[dict[int, list[dict[str, str]]], set[str], bool]:
    """(own rows of each element N_k, clusters of all own rows, whether everything was read).

    An accounting read without any own row of the array is not complete.
    """
    rows: dict[int, list[dict[str, str]]] = {}
    clusters, complete = set(), _one(lines, "SHK_RC sacct ") == "0"
    for line in _after(lines, "SHK_A|"):
        values = line.split(details.SEPARATOR)
        if len(values) != len(ROW) or not values[-1].isdecimal():
            complete = False
            continue
        row = dict(zip(ROW, values, strict=True))
        if int(row["UID"]) != uid:
            continue
        if not row["Restarts"].isdecimal() and row["Restarts"] not in details.MISSING:
            complete = False
            continue
        clusters.add(row["Cluster"])
        element = re.fullmatch(rf"{job}_([0-9]+)", row["JobID"])
        if element:
            rows.setdefault(int(element[1]), []).append(row)
    return rows, clusters, complete and bool(clusters)


def _dependents(lines: list[str], job: str) -> dict[int, list[str]] | None:
    """The own pending jobs that depend on an element, None when squeue failed.

    The dependency names the element, or is aftercorr on the array: element k of the waiting array
    then depends on element k of this one.
    """
    if _one(lines, "SHK_RC squeue ") != "0":
        return None
    found: dict[int, list[str]] = {}
    for line in _after(lines, "SHK_D|"):
        waiting, _, dependency = line.partition(details.SEPARATOR)
        for kind, array, task in DEPENDENCY.findall(dependency):
            index = waiting.partition("_")[2] if (kind, task) == ("aftercorr", "*") else task
            if array != job or not index.isdecimal():
                continue
            jobs = found.setdefault(int(index), [])
            if waiting not in jobs:
                jobs.append(waiting)
    return found


def _read(ctx: Context, job: str, name: str, token: str) -> Read:
    """Run array.sh once. No answer about the array raises; the other tools only mark the read."""
    result = executor.check(executor.run_program(ctx.executor(), "array", [job]), "array")
    lines = executor.records(result.stdout)
    uid = _one(lines, "SHK_UID ")
    if lines[-1:] != ["SHK_END"] or not uid.isdecimal():
        raise ShkError(EXIT_LOCAL, "malformed_read", "incomplete array reply")
    rows, clusters, accounted = _accounting(lines, job, int(uid))
    return Read(
        user=_one(lines, "SHK_USER "),
        uid=int(uid),
        host=_one(lines, "SHK_HOST "),
        version=_one(lines, "SHK_VERSION "),
        records=_controller(lines, job, name, token, int(uid)),
        rows=rows,
        clusters=clusters,
        accounted=accounted,
        dependents=_dependents(lines, job),
    )


def _history(record: Record | None, rows: list[dict[str, str]], accounted: bool) -> str:
    """never_started, started, requeued or unknown, from the controller and accounting together.

    Any evidence of a start or of a requeue wins. never_started needs a verified record that
    PENDING or CANCELLED left without nodes and with Restarts 0, and a complete accounting read
    whose rows of the element, if any, show neither a node nor a state that only a start reaches.
    Start and End are no evidence: Slurm also sets them on an element cancelled before it started.
    """
    states = [row["State"].partition(" ")[0] for row in rows]
    if record is not None and record.state is not None:
        states.append(record.state)
    counts = [row["Restarts"] for row in rows]
    if (
        (record is not None and record.restarts)
        or len(rows) > 1
        or any(count.isdecimal() and int(count) for count in counts)
    ):
        return "requeued"
    if (
        (record is not None and record.nodes)
        or any(state not in UNSTARTED for state in states)
        or any(row["NodeList"] not in details.MISSING for row in rows)
    ):
        return "started"
    if record is None or record.restarts is None or not accounted or record.state is None:
        return "unknown"
    return "never_started" if all(count == "0" for count in counts) else "unknown"


def _see(index: int, read: Read) -> Seen:
    holders = [found for found in read.records if found.indices and index in found.indices]
    record = holders[0] if len(holders) == 1 else None
    rows = read.rows.get(index, [])
    state = record.state if record else None
    if not holders and rows:
        state = rows[-1]["State"].partition(" ")[0]
    return Seen(
        job_id_raw=record.job_id if record else None,
        state=state,
        restarts=record.restarts if record else None,
        identity=record.identity if record else None,
        history=_history(record, rows, read.accounted),
        attempts=[
            {key: attempt[key] for key in ATTEMPT}
            for attempt in (details.normalized(row, "") for row in rows)
        ],
        held=len(holders),
    )


# ---------------------------------------------------------------- plan, dispatch, settle


def _guard(read: Read, site: sites.Site) -> None:
    """Refuse (exit 3, nothing dispatched) where Slurm cannot be held to exactly these elements."""
    match = VERSION.fullmatch(read.version)
    series = (int(match[1]), int(match[2])) if match else (0, 0)
    if match is None or series not in VERSIONS or int(match[3]) < VERSIONS[series]:
        raise ShkError(
            EXIT_REFUSED,
            "unsupported_slurm",
            f"scancel --version printed {read.version!r}; the controller-side match of element and "
            "state was checked for Slurm 25.05 (from 25.05.2) and 25.11 only",
            hint="nothing ran",
        )
    if not _verified(read):
        return  # no element can match
    if read.clusters != {site.cluster}:
        shown = ", ".join(sorted(read.clusters)) or "no row of the array"
        raise ShkError(
            EXIT_REFUSED,
            "cluster_unverified",
            f"accounting shows {shown} where cluster {site.cluster} is expected"
            + ("" if read.accounted else " (the accounting read was incomplete)"),
            hint="nothing ran; retry once after 60 s",
        )
    if read.dependents is None:
        raise ShkError(
            EXIT_LOCAL,
            "malformed_read",
            "array: squeue failed, so jobs that depend on an element are unknown",
            hint="nothing ran; retry once after 60 s",
        )


def _verified(read: Read) -> bool:
    return any(record.identity == "verified" for record in read.records)


def _plan(index: int, seen: Seen, read: Read, never_started: bool) -> tuple[str, str | None]:
    """("match", None), or ("skip" | "unconfirmed", reason).

    An index that an own pending job depends on is skipped: cancelled out of the array record it is
    gone for Slurm, which lifts the dependency, afterok included, and releases the job (an
    aftercorr partner that shares its array's record, once the controller has dropped N).
    """
    from sherlock_kit.slurm import RUNNING, TERMINAL

    if seen.held > 1:
        return "unconfirmed", "conflicting_records"
    if seen.held and seen.identity != "verified":
        return "skip", "identity_mismatch"
    if seen.state in TERMINAL:
        return "skip", "ended"
    if not seen.held:
        unreadable = any(record.indices is None for record in read.records)
        return "unconfirmed", "unreadable_record" if unreadable else "no_record"
    if seen.state in RUNNING:
        return "skip", "running"
    if seen.state != "PENDING":
        return "skip", "not_pending"
    if never_started and seen.history != "never_started":
        return "skip", f"history_{seen.history}"
    if read.dependents is None or index in read.dependents:
        return "skip", "dependents"
    return "match", None


def _replies(reply: Reply, job: str, sent: set[int]) -> Replies:
    """What scancel's lines say about the indices that were sent."""
    from sherlock_kit.slurm import job_id

    found = Replies()
    if reply.marker == "unknown":
        found.lost = reply.value
    elif reply.value != "0":
        found.lost = f"scancel exit {reply.value}"
    said = _after(reply.lines, "SHK_ERR|")
    found.messages = "\n".join(said)[:4000] or None
    for line in said:
        accepted, declined = ACCEPTED.fullmatch(line), DECLINED.fullmatch(line)
        named = accepted or declined
        if named is None:
            continue
        try:
            base, task, listed = job_id(named[1])
        except ValueError:
            continue
        if str(base) != job:
            continue
        indices = sent & {*(listed or ()), *(() if task is None else (task,))}
        if accepted is not None:  # the bare N names no index
            (found.array_record if task is None else found.own_record).update(indices)
        elif declined is not None:  # the bare N stands for every index of the array record
            for index in indices if task is not None or listed else sent:
                found.declined.setdefault(index, declined[2])
    return found


def _settle(index: int, after: Seen, read: Read, replies: Replies) -> tuple[str, str | None]:
    """(result, detail) of a sent index, from the second read and what scancel said of it."""
    from sherlock_kit.slurm import RUNNING, TERMINAL

    if after.held > 1:
        return "unknown", "conflicting_records"
    if after.held and after.identity != "verified":  # changed since the first read
        left = replies.lost is None and index in replies.declined
        return ("identity_mismatch", after.identity) if left else ("unknown", "identity_mismatch")
    if after.state == "CANCELLED":
        return "cancelled", None
    if after.state in TERMINAL:
        return "ended", None
    if not after.held:
        if any(record.indices is None for record in read.records):
            return "unknown", "unreadable_record"
        if index in replies.array_record and after.history == "unknown":
            return "cancelled", None
        return "unknown", "vanished"
    if after.state == "PENDING":
        if replies.lost is None and index in replies.declined:
            return "pending", replies.declined[index]
        return "unknown", "still_pending"
    if index in replies.own_record:
        return "unknown", "not_yet_terminal"
    return ("started", None) if after.state in RUNNING else ("unknown", "not_pending")


def _outcome(index: int, before: Seen, read: Read | None, replies: Replies) -> dict[str, Any]:
    """The result fields of a sent index; read is the second read, None when it failed.

    history is the worse of both reads. An index cancelled out of the array record has no record
    afterwards: scancel's line that named it there, with no accounting row that says otherwise,
    stands for one.
    """
    result, later = "unknown", "unknown"
    detail: str | None = "second_read_failed"
    after: dict[str, Any] | None = None
    if read is not None:
        seen = _see(index, read)
        result, detail = _settle(index, seen, read, replies)
        after, later = seen.document(), seen.history
        unsplit = result == "cancelled" and not seen.held and index in replies.array_record
        if unsplit and read.accounted and later == "unknown":
            later = "never_started"
    return {
        "result": result,
        "detail": detail,
        "reply": replies.text(index),
        "history": min((before.history, later), key=HISTORIES.index),
        "after": after,
    }


def _groups(elements: list[dict[str, Any]], key: str) -> dict[str, str]:
    """Each value of key with the list of its indices."""
    groups: dict[str, list[int]] = {}
    for element in elements:
        groups.setdefault(element[key], []).append(element["index"])
    return {value: compact(indices) for value, indices in groups.items()}


def cancel_pending(args: argparse.Namespace, ctx: Context) -> Outcome:
    """Plan the chosen indices; without --dry-run cancel the matching ones in one request."""
    from sherlock_kit.slurm import _cadence, _mutate, _unknown

    job, name = args.job_id, args.expect_name
    if not re.fullmatch(r"[1-9][0-9]{0,7}", job) or int(job) > MAX_JOB_ID:
        raise ShkError(EXIT_LOCAL, "spec_invalid", f"--job-id {job!r}: use N, an ArrayJobId")
    token = control._expected_token(args) or ""
    indices = _requested(args.indices)
    read = _read(ctx, job, name, token)
    _guard(read, ctx.site)
    seen = {index: _see(index, read) for index in indices}
    plans = {index: _plan(index, seen[index], read, args.never_started) for index in indices}
    sent = {index for index, (plan, _reason) in plans.items() if plan == "match"}
    elements: list[dict[str, Any]] = [
        {"index": index, "plan": plan, "reason": reason, "before": seen[index].document()}
        for index, (plan, reason) in plans.items()
    ]
    report = {
        "job_id": job,
        "name": name,
        "submission_token": token,
        "requested": compact(indices),
        "never_started": args.never_started,
        "user": read.user,
        "uid": read.uid,
        "host": read.host,
        "cluster": ctx.site.cluster if read.clusters == {ctx.site.cluster} else None,
        "slurm_client": read.version,
        "accounting_complete": read.accounted,
        "dependents": {
            str(index): read.dependents[index]
            for index in indices
            if read.dependents and index in read.dependents
        },
        "plan": _groups(elements, "plan"),
    }
    tail = {"executor": ctx.executor().kind, **sites.reply_fields(ctx.site), **_cadence(ctx)}
    if not args.dry_run:
        for element in elements:
            element.update(
                result=UNDISPATCHED.get(element["reason"], "unknown"),
                detail=element["reason"],
                reply=None,
                history=seen[element["index"]].history,
                after=None,
            )
    if not _verified(read):
        fields = ", ".join(sorted({record.identity for record in read.records}))
        error = "identity_mismatch" if fields else "no_controller_record"
        message = (
            f"no record of array {job} has the expected name, owner and token "
            f"(first difference: {fields})"
            if fields
            else f"the controller holds no record of array {job}, so nothing of it is pending"
        )
        failure = {"ok": False, "error": error, "message": message, "hint": "nothing ran"}
        return Outcome({**failure, **report, **tail, "elements": elements}, EXIT_REFUSED)
    if args.dry_run:
        return Outcome({"action": "dry_run", **report, **tail, "elements": elements})
    if not sent:
        report |= {"dispatched": None, "results": _groups(elements, "result")}
        return Outcome({"action": "nothing_dispatched", **report, **tail, "elements": elements})
    reply = _mutate(ctx, "cancel-pending", [job, name, compact(sent)], ("SHK_DISPATCHED",))
    replies = _replies(reply, job, sent)
    problem, after = replies.lost, None
    try:
        after = _read(ctx, job, name, token)
    except ShkError as exc:
        problem = f"the second read failed: {exc.message}"
    for element in elements:
        if element["index"] in sent:
            found = _outcome(element["index"], seen[element["index"]], after, replies)
            element.update(found)
    report |= {
        "accounting_complete": read.accounted and after is not None and after.accounted,
        "dispatched": compact(sent),
        "results": _groups(elements, "result"),
        "slurm_messages": replies.messages,
    }
    tail |= _cadence(ctx)
    unresolved = [e["index"] for e in elements if e["index"] in sent and e["result"] == "unknown"]
    if not unresolved:
        return Outcome({"action": "dispatched", **report, **tail, "elements": elements})
    identity = shlex.join(["--expect-name", name, "--expect-token", token])
    unknown = _unknown(
        ctx,
        name,
        f"--job-id {job} {identity} --indices {compact(unresolved)} --pending --dry-run",
        f"no confirmed result for {compact(unresolved)}" + (f": {problem}" if problem else ""),
        command="cancel",
    )
    return Outcome({**unknown.payload, **report, **tail, "elements": elements}, unknown.code)
