"""`shk wait`: repeat the status read of a selection until it needs the agent, or --timeout.

Each read is the read `shk status` makes for the same --task/--name/--all selection
(slurm.status_reader(): one query.sh run, one squeue and one sacct). The wait takes its start and
--timeout deadline from Context.clock, then sleeps 60 s through Context.sleep before its first
read, so that read comes at least 60 s after the shk reply before it (a submit, a status read, an
earlier wait). After each read it decides, in this order:

- anomaly (exit 6): the read is exit 6; names holds the names whose current job has anomalies;
- failed: with --task or --name, a listed name is failed now, at any read, the first included (so
  a job that fails before the first read counts); with --all, a name is failed now that an earlier
  read of this wait saw live (an older failure that --all finds never counts); with either, a
  name whose current job was pending at the previous read is no longer live, and this read
  shows that job neither as current nor in history: squeue has forgotten a job that was
  cancelled before it was eligible, which a windowed sacct never lists (not judged when
  --interval reaches --since: a job can then also end and leave the window unread);
- settled: no listed name is live (a selection without a live name, and with --task or --name
  without a failed one, settles at the first read);
- max_pending (with --max-pending): a live name whose current job was pending, without a running
  task, at every read since the wait first read it so, for at least that long on Context.clock; a
  read with a running task resets the name;
- changed (with --wake-on): a name had a requested event since the previous read of this wait,
  with the same current job id at both reads: a running task after none (start), more failed
  tasks (task-failed), or a higher max_restart or more tasks in REQUEUE_HOLD (requeue); the
  first read of a wait, and of a job in it, is the baseline and has no event;
- timeout: less than 60 s are left before --timeout ends.

Otherwise it sleeps for the delay, cut to what is left before the deadline and, with
--max-pending, to what is left before the earliest idle name reaches that bound (but never under
60 s), and reads again. Consecutive reads are therefore at least 60 s apart (site rule 10), the
last one can fall on the deadline, and max_pending comes at the read on its bound, or 60 s after
the read before it when the bound falls sooner. The first delay is --interval; after a read in
which no listed name has a running task and every name kept its state, current job id and task
counts, the delay doubles, up to max(30 min, --interval), and any other read resets it to
--interval; the cuts leave the delay itself unchanged. A ShkError of a read ends the wait with
that error and exit code, without a retry. The reply, printed once at the end, is the last read's
status reply unchanged plus "wait": {outcome, names, reads, started_at, timeout_at}, with
--wake-on also "events" after names: {name: [event, ...]} of the last read, at every outcome.
wait dispatches no mutation and writes nothing, here or remotely; what it remembers between
reads, the previous read's current job per name included, lives only in this process.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sherlock_kit import slurm, spec
from sherlock_kit.errors import EXIT_ANOMALY, EXIT_OK, Outcome

if TYPE_CHECKING:
    from sherlock_kit.cli import Context
    from sherlock_kit.slurm import Subparsers

FORMS = "2h, 90m or H:MM:SS"  # the forms of submit --time
LEAST = timedelta(minutes=1)
MAX_TIMEOUT = timedelta(hours=168)
BACKOFF_CAP = timedelta(minutes=30)
BEYOND = MAX_TIMEOUT + LEAST  # acts as any longer --interval or --max-pending: no wait lasts longer
EVENTS = ("start", "task-failed", "requeue")  # the order of a name's events in the reply


def register(subparsers: Subparsers) -> None:
    """Add the wait command, with the selection options of status."""
    parser = subparsers.add_parser(
        "wait", help="repeat the status read until a name needs attention, at most --timeout"
    )
    slurm.selection_arguments(parser)
    parser.add_argument(
        "--timeout", required=True, metavar="DUR", help=f"how long to wait, 1m to 168h: {FORMS}"
    )
    parser.add_argument(
        "--interval",
        default="5m",
        metavar="DUR",
        help="delay between reads, at least 1m (default 5m); while nothing runs or changes it "
        "doubles, up to 30m or --interval when that is longer",
    )
    parser.add_argument(
        "--max-pending",
        metavar="DUR",
        help="at least 1m: end when a live name's current job has had no running task for this long",
    )
    parser.add_argument(
        "--wake-on",
        action="append",
        choices=EVENTS,
        metavar="EVENT",
        help="repeatable; also end (outcome changed) when, since the previous read, a name's "
        "current job has a running task after none (start), more failed tasks (task-failed), "
        "or a higher max_restart or more tasks in REQUEUE_HOLD (requeue)",
    )
    parser.set_defaults(handler=wait)


def duration(option: str, text: str, bounds: str, most: timedelta | None = None) -> timedelta:
    """A DUR in the forms of submit --time, from 1m to most; else exit 1 spec_invalid.

    The whole seconds are checked before a timedelta exists, so no value overflows one; without
    most, a value above BEYOND becomes BEYOND, which behaves the same.
    """
    seconds = spec._seconds(text)  # 0 for any other form
    if seconds < LEAST.total_seconds() or (most is not None and seconds > most.total_seconds()):
        raise spec._invalid(f"{option} {text!r}: use {FORMS}, {bounds}")
    return timedelta(seconds=min(seconds, (most or BEYOND).total_seconds()))


@dataclass
class _Watch:
    """What one wait remembers between its reads."""

    interval: timedelta
    max_pending: timedelta | None
    listed: bool  # --task or --name: every failed name counts; --all: only one seen live
    window: timedelta  # --since
    wake_on: frozenset[str] = frozenset()  # the requested EVENTS
    seen_live: set[str] = field(default_factory=set)
    # (name, current job id), pending without a running task -> the first read that showed it so
    idle_since: dict[tuple[str, str], datetime] = field(default_factory=dict)
    observed: list[tuple[Any, ...]] | None = None  # what the backoff compares, per name
    delay: timedelta = timedelta(0)
    previous: dict[str, Any] = field(default_factory=dict)  # name -> current of the last read
    events: dict[str, list[str]] = field(default_factory=dict)  # of the last read

    def compare(self, entries: list[dict[str, Any]]) -> dict[str, list[str]]:
        """The requested events of each name since the previous read, which this read replaces."""
        events: dict[str, list[str]] = {}
        for entry in entries:
            now, before = entry["current"], self.previous.get(entry["name"])
            if not (now and before and now["job_id"] == before["job_id"]):
                continue  # the first read of this job in this wait: its baseline
            seen = {
                "start": now["tasks"]["running"] > 0 and before["tasks"]["running"] == 0,
                "task-failed": now["tasks"]["failed"] > before["tasks"]["failed"],
                "requeue": now["max_restart"] > before["max_restart"] or _held(now) > _held(before),
            }
            if found := [event for event in EVENTS if event in self.wake_on and seen[event]]:
                events[entry["name"]] = found
        self.previous = {entry["name"]: entry["current"] for entry in entries if entry["current"]}
        return events

    def decide(
        self, read: Outcome, now: datetime, deadline: datetime
    ) -> tuple[str, list[str]] | None:
        """The outcome of this read and its names, or None to read again."""
        entries = read.payload["names"]
        self.events = self.compare(entries)
        if read.code == EXIT_ANOMALY:
            return "anomaly", [
                entry["name"]
                for entry in entries
                if entry["current"] and entry["current"]["anomalies"]
            ]
        failed = [
            entry["name"]
            for entry in entries
            if entry["state"] == "failed" and (self.listed or entry["name"] in self.seen_live)
        ]
        live = [entry for entry in entries if entry["state"] == "live"]
        self.seen_live.update(entry["name"] for entry in live)
        if self.interval < self.window:
            shown = {job["job_id"] for e in entries for job in (e["current"], *e["history"]) if job}
            judged = {entry["name"] for entry in entries if entry["state"] in ("live", "failed")}
            failed += [
                name for name, job in self.idle_since if job not in shown and name not in judged
            ]
        if failed:
            return "failed", failed
        if not live:
            return "settled", []
        idle = [
            (entry["name"], entry["current"]["job_id"])
            for entry in live
            if entry["current"]["tasks"]["pending"] and not entry["current"]["tasks"]["running"]
        ]
        self.idle_since = {job: self.idle_since.get(job, now) for job in idle}
        limit = self.max_pending or timedelta.max
        stuck = [name for (name, _), since in self.idle_since.items() if now - since >= limit]
        if stuck:
            return "max_pending", stuck
        if self.events:
            return "changed", list(self.events)
        if deadline - now < slurm.CADENCE:
            return "timeout", []
        return None

    def next_delay(self, entries: list[dict[str, Any]]) -> timedelta:
        """--interval after a change or a running task, else the last delay doubled and capped."""
        currents = [entry["current"] or {} for entry in entries]
        observed = [
            (entry["name"], entry["state"], current.get("job_id"), current.get("tasks"))
            for entry, current in zip(entries, currents)
        ]
        running = any(current and current["tasks"]["running"] for current in currents)
        if running or observed != self.observed:
            self.delay = self.interval
        else:
            self.delay = min(2 * self.delay, max(BACKOFF_CAP, self.interval))
        self.observed = observed
        return self.delay

    def until_pending(self, now: datetime) -> timedelta:
        """The time left before the earliest idle name reaches --max-pending, but at least 60 s."""
        if self.max_pending is None or not self.idle_since:
            return timedelta.max
        idle = now - min(self.idle_since.values())
        return max(self.max_pending - idle, slurm.CADENCE)


def _held(current: dict[str, Any]) -> int:
    """The number of tasks of a current job that read REQUEUE_HOLD."""
    return int(current["tasks"]["by_state"].get("REQUEUE_HOLD", 0))


def wait(args: argparse.Namespace, ctx: Context) -> Outcome:
    """`shk wait`: read, decide and sleep until an outcome; the module docstring gives the order."""
    timeout = duration("--timeout", args.timeout, "1m to 168h", MAX_TIMEOUT)
    interval = duration("--interval", args.interval, "at least 1m")
    pending = args.max_pending
    max_pending = None if pending is None else duration("--max-pending", pending, "at least 1m")
    wake_on = frozenset(args.wake_on or ())
    window = timedelta(days=slurm._since(args, ctx.site))
    watch = _Watch(interval, max_pending, listed=not args.all, window=window, wake_on=wake_on)
    read = slurm.status_reader(args, ctx)
    started = ctx.clock()
    deadline = started + timeout
    reads = 0
    ctx.sleep(slurm.CADENCE.total_seconds())  # within --timeout, which is at least 1m
    while True:
        found = read()
        reads += 1
        now = ctx.clock()
        decided = watch.decide(found, now, deadline)
        if decided is not None:
            outcome, names = decided
            summary: dict[str, Any] = {"outcome": outcome, "names": names}
            if wake_on:
                summary["events"] = watch.events
            summary |= {
                "reads": reads,
                "started_at": slurm._iso(started),
                "timeout_at": slurm._iso(deadline),
            }
            code = EXIT_ANOMALY if outcome == "anomaly" else EXIT_OK
            return Outcome({**found.payload, "wait": summary}, code)
        delay = watch.next_delay(found.payload["names"])
        ctx.sleep(min(delay, deadline - now, watch.until_pending(now)).total_seconds())
