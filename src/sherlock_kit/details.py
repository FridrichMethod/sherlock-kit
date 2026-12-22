"""Lossless own-UID Slurm evidence and compatibility summaries for detailed status."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from sherlock_kit import control, executor, sites
from sherlock_kit.errors import EXIT_ANOMALY, EXIT_LOCAL, Outcome, ShkError

if TYPE_CHECKING:
    from sherlock_kit.cli import Context
    from sherlock_kit.slurm import Read, Rows

ACCOUNTING = (
    "JobID",
    "JobIDRaw",
    "Cluster",
    "DBIndex",
    "State",
    "Partition",
    "ElapsedRaw",
    "AllocCPUS",
    "AllocTRES",
    "Submit",
    "Start",
    "End",
    "Restarts",
    "ExitCode",
    "NodeList",
    "UID",
    "Comment",
    "JobName",
)
QUEUE = (
    "JobID",
    "JobIDRaw",
    "State",
    "Partition",
    "Elapsed",
    "AllocCPUS",
    "Submit",
    "Start",
    "End",
    "NodeList",
    "UID",
    "Comment",
    "JobName",
)
NORMALIZED = {
    "JobID": "job_id",
    "JobIDRaw": "job_id_raw",
    "Cluster": "cluster",
    "DBIndex": "db_index",
    "State": "state",
    "Partition": "partition",
    "ElapsedRaw": "elapsed_seconds",
    "AllocCPUS": "allocated_cpus",
    "AllocTRES": "allocated_tres",
    "Submit": "submitted_at",
    "Start": "started_at",
    "End": "ended_at",
    "Restarts": "restarts",
    "ExitCode": "exit_code",
    "NodeList": "nodes",
    "JobName": "name",
    "Comment": "comment",
    "UID": "uid",
}
TOOLS = ("squeue", "sacct", "scontrol")
SEPARATOR = "\x1f"  # details.sh: the ASCII unit separator, so "|" in names and comments is data
NUMBERS = {"ElapsedRaw", "AllocCPUS", "Restarts", "UID"}
TIMES = {"Submit", "Start", "End"}
MISSING = {"", "Unknown", "N/A", "None", "(null)", "None assigned"}
FIELD = re.compile(r"(?:^| )([A-Za-z][A-Za-z0-9_/:]*)=")


def fields(line: str) -> dict[str, str]:
    """Preserve space-containing scontrol values using the next named field boundary."""
    matches = list(FIELD.finditer(line))
    return {
        match[1]: line[
            match.end() : matches[i + 1].start() if i + 1 < len(matches) else len(line)
        ].strip()
        for i, match in enumerate(matches)
    }


def _elapsed(value: str) -> int | None:
    if value in MISSING or value == "INVALID":
        return None
    days, sep, clock = value.partition("-")
    parts = (clock if sep else days).split(":")
    if not all(part.isdecimal() for part in parts) or len(parts) > 3:
        return None
    result = 0
    for part in parts:
        result = 60 * result + int(part)
    return result + (int(days) * 86400 if sep and days.isdecimal() else 0)


def normalized(values: dict[str, str], raw: str) -> dict[str, Any]:
    """The public record contract, with absent evidence represented by null."""
    from sherlock_kit.slurm import TERMINAL

    record: dict[str, Any] = dict.fromkeys(NORMALIZED.values())
    for key, label in NORMALIZED.items():
        value = values.get(key, "")
        if value in MISSING:
            record[label] = None
        elif key in NUMBERS:
            record[label] = int(value)
        elif key in TIMES:
            record[label] = value + "Z" if "T" in value and not value.endswith("Z") else value
        else:
            record[label] = value
    if "Elapsed" in values:  # a squeue row
        record["elapsed_seconds"] = _elapsed(values["Elapsed"])
        # squeue prints requested CPUs, and a placeholder start, for a job without nodes
        # (pending, or cancelled before any allocation); pending end times are estimates.
        if values.get("State") == "PENDING" or values.get("NodeList", "") in MISSING:
            record.update(allocated_cpus=None, started_at=None)
        if values.get("State") not in TERMINAL:
            record["ended_at"] = None
    record["raw"] = raw
    return record


def _selected(value: str, ids: list[str]) -> bool:
    return not ids or any(
        value == job or ("_" not in job and value.startswith(job + "_")) for job in ids
    )


def _allocation_complete(data: dict[str, str]) -> bool:
    """Missing TRES is valid only for a job that never had an allocation, in any state.

    Pending, held and cancelled-before-start rows print AllocCPUS 0, ElapsedRaw 0, no Start
    and no AllocTRES; a started job without AllocTRES is incomplete evidence.
    """
    return data["AllocTRES"] not in MISSING or (
        data["Start"] in MISSING and data["ElapsedRaw"] == "0" and data["AllocCPUS"] == "0"
    )


def parse(read: Read, uid: int, keep: Any, ids: list[str]) -> tuple[dict[str, Any], Rows, set[str]]:
    """Keep every full record; derive summaries from the same accounting identities.

    Also returns the base job ids whose own accounting evidence is incomplete.
    """
    from sherlock_kit import slurm

    report: dict[str, Any] = {
        "queue": [],
        "accounting": [],
        "jobs": [],
        "malformed": [],
        "complete": True,
        "allocation_evidence_complete": True,
    }
    by_name: dict[str, list[slurm.Row]] = {}
    malformed: Counter[str | None] = Counter()
    gaps: set[str] = set()
    seen: set[str] = set()  # job ids of rows that parsed: an unreadable ID stays missing
    for label, columns, lines in (
        ("queue", QUEUE, read.queue),
        ("accounting", ACCOUNTING, read.acct),
    ):
        for line in lines:
            values = line.split(SEPARATOR)
            name: str | None = None
            try:
                if len(values) != len(columns):
                    raise ValueError("field count")
                data = dict(zip(columns, values, strict=True))
                if int(data["UID"]) != uid:
                    continue
                if not (
                    _selected(data["JobID"], ids) or (ids and data["JobIDRaw"] in ids)
                ) or not keep(data["JobName"]):
                    continue
                # As in plain status, a selected name's unreadable row is its own (so the name is
                # listed); selected by job id, it belongs to no entry and so to every one.
                found = by_name.setdefault(data["JobName"], [])
                name = None if ids else data["JobName"]
                record = normalized(data, line)
                report[label].append(record)
                base = data["JobID"].partition("_")[0]
                if label == "accounting" and any(
                    data[key] in MISSING
                    for key in (
                        "JobIDRaw",
                        "Cluster",
                        "DBIndex",
                        "ElapsedRaw",
                        "AllocCPUS",
                        "Restarts",
                    )
                ):
                    gaps.add(base)
                if label == "accounting" and not _allocation_complete(data):
                    report["allocation_evidence_complete"] = False
                    gaps.add(base)
                legacy = dict(data)
                if label == "queue":
                    legacy = {key: data[key] for key in slurm.QUEUE_FIELDS}
                else:
                    for key in ("ElapsedRaw", "AllocCPUS", "Restarts"):
                        if data[key] in MISSING:
                            legacy[key] = "0"
                found.append(slurm._row(legacy))
                seen.update(data[key] for key in ("JobID", "JobIDRaw") if data[key] not in MISSING)
            except ValueError:
                report["malformed"].append({"source": label, "raw": line})
                malformed[name] += 1
    report["missing_job_ids"] = [
        job for job in ids if not any(_selected(value, [job]) for value in seen)
    ]
    report["complete"] = not (gaps or report["malformed"] or report["missing_job_ids"])
    return report, slurm.Rows(by_name, malformed, truncated=False), gaps


def _jobs(stdout: str, uid: int, report: dict[str, Any]) -> set[str]:
    """Keep the own control records of the queued physical IDs; other records are not evidence.

    show job ARRAY_ID also prints sibling elements that the selection or the queue read
    did not include; they are ignored, while every queued physical ID needs its record.
    A requeued or held element that squeue folded into the pending N_[...] row of its array is
    in the queue read under that row's ID only, so its pending record is kept too.
    Returns the base job ids with a queued physical ID that has none.
    """
    from sherlock_kit import slurm

    bases = {
        record["job_id_raw"]: (record["job_id"] or "").partition("_")[0]
        for record in report["queue"]
        if record["job_id_raw"] is not None
    }
    expected = set(bases)
    folded: set[tuple[str | None, str]] = set()
    for record in report["queue"]:
        row = slurm.JOB_ID.fullmatch(record["job_id"] or "")
        if row and row[3]:
            folded.update((row[1], str(index)) for index in slurm._indices(row[3]))
    observed: set[str | None] = set()
    for line in executor.records(stdout):
        if not line.startswith("SHK_J|"):
            continue
        raw = line.removeprefix("SHK_J|")
        data = fields(raw)
        own = re.fullmatch(r"[^()]*\(([0-9]+)\)", data.get("UserId", ""))
        job = data.get("JobId")
        pending = slurm._kind(data.get("JobState", "")) == "pending"
        element = pending and (data.get("ArrayJobId"), data.get("ArrayTaskId", "")) in folded
        if not own or int(own[1]) != uid or job in observed or not (job in expected or element):
            continue
        observed.add(job)
        report["jobs"].append({
            "job_id": job,
            "name": data.get("JobName"),
            "comment": data.get("Comment"),
            "uid": uid,
            "fields": data,
            "raw": raw,
        })
    report["missing_control_job_ids"] = sorted(expected - observed)
    report["control_identities_complete"] = not report["missing_control_job_ids"]
    if not report["control_identities_complete"]:
        report["complete"] = False
    return {bases[job] for job in report["missing_control_job_ids"]}


def _summary_evidence(
    names: list[dict[str, Any]], rows: Rows, ids: list[str], report: dict[str, Any], gaps: set[str]
) -> None:
    """Mark history gaps and exact element selections without inventing sibling states.

    Each entry's evidence_complete (and so its final cost) rests on its own job's evidence, its
    own name's unreadable rows and lines that no job can be told apart from; complete covers
    the whole query.
    """
    partial = {
        str(row.base)
        for found in rows.by_name.values()
        for row in found
        if ids and row.array and str(row.base) not in ids
    }
    report["selection"] = {
        "mode": "job_ids" if ids else "names",
        "requested_job_ids": ids,
        "partial_array_ids": sorted(partial, key=int),
    }
    report["history_complete"] = not any(
        entry["current"] and entry["current"]["tasks"]["incomplete_history"] for entry in names
    )
    if partial or not report["history_complete"]:
        report["complete"] = False
    for entry in names:
        current = entry["current"]
        if current is None:
            continue
        job = current["job_id"]
        if job in partial:
            entry.update(state="unknown", scope="partial_array")
            current["array"].update(count=None, count_known=False)
            current["tasks"].update(count=None, missing=None)
        current["evidence_complete"] = (
            not (rows.malformed[None] or rows.malformed[entry["name"]])
            and not (job in gaps or job in partial)
            and not current["tasks"]["incomplete_history"]
        )
        current["cost"]["final"] = current["cost"]["final"] and current["evidence_complete"]


def _by_job(rows: Rows, site: sites.Site) -> list[dict[str, Any]]:
    """--job-id: one entry per base job, in job id order, against the site's partition table.

    Legacy jobs often share a script name, so a name is no task identity there: only shk
    names keep the duplicate_live (across the selected jobs) and unknown_partition checks.
    """
    from sherlock_kit import slurm, spec

    entries = []
    for name, found in rows.by_name.items():
        jobs: dict[int, list[slurm.Row]] = {}
        for row in found:
            jobs.setdefault(row.base, []).append(row)
        shk = spec.NAME.fullmatch(name) is not None
        malformed = rows.malformed[name] + rows.malformed[None]
        resolved = [
            {
                "name": name,
                **slurm.resolve_name(group, malformed=malformed, invariants=shk, site=site),
            }
            for group in jobs.values()
        ]
        live = [entry["current"] for entry in resolved if entry["state"] == "live"]
        if shk and len(live) > 1:
            for current in live:
                current["anomalies"] = sorted([*current["anomalies"], "duplicate_live"])
        entries.extend(resolved)
    return sorted(entries, key=lambda entry: int(entry["current"]["job_id"]))


def _returncodes(lines: list[str]) -> dict[str, int | None]:
    """The SHK_RC exit status of each tool, or None when the program never reported it."""
    found = {}
    for line in lines:
        words = line.split()
        if len(words) == 3 and words[0] == "SHK_RC" and words[2].isdecimal():
            found[words[1]] = int(words[2])
    return {tool: found.get(tool) for tool in TOOLS}


def status(args: argparse.Namespace, ctx: Context) -> Outcome:
    """Query own selected IDs or names and retain evidence before any summary reduction."""
    from sherlock_kit import slurm

    ids = [control.checked_id(value) for value in args.job_id or []]
    since = slurm._since(args, ctx.site)
    selected = slurm._selection(args, ctx)
    mode = "ids" if ids else ("all" if args.all else "names")
    query = [mode, str(since), *ids]
    if args.all:
        query.append(slurm._all_prefix(ctx))
    for item in selected:
        query.extend((item.name, item.run_dir or "-"))
    result = executor.check(executor.run_program(ctx.executor(), "details", query), "details")
    lines = executor.records(result.stdout)
    ended, codes = "SHK_END" in lines, _returncodes(lines)
    # Partial tool evidence stays reviewable: parse it all, then refuse to summarize below.
    read = slurm.parse_read(result.stdout + "\nSHK_END\n", ())
    uid_line = [line.removeprefix("SHK_UID ") for line in lines if line.startswith("SHK_UID ")]
    if len(uid_line) != 1 or not uid_line[0].isdecimal():
        raise ShkError(EXIT_LOCAL, "malformed_read", "details query has no verified current UID")
    uid = int(uid_line[0])
    wanted = {item.name for item in selected}
    keep = (
        (lambda _name: True)
        if ids
        else (slurm._all_names(ctx) if args.all else lambda name: name in wanted)
    )
    report, rows, gaps = parse(read, uid, keep, ids)
    gaps |= _jobs(result.stdout, uid, report)
    report["returncodes"] = codes
    report["complete"] = bool(report["complete"] and ended and set(codes.values()) == {0})
    meta = {
        "executor": ctx.executor().kind,
        **sites.reply_fields(result.site),
        "user": read.user,
        "uid": uid,
        "host": read.host,
        **slurm._cadence(ctx),
    }
    report.update(queried_at=meta["queried_at"], history_window_days=since)
    unreadable: ShkError | None = None
    if ids:
        names = _by_job(rows, ctx.site)
    else:
        listed = selected or [slurm.Selected(name) for name in sorted(rows.by_name)]
        try:
            names = [
                {
                    "name": item.name,
                    **item.labels,
                    **slurm._resolve(read, rows, item.name, ctx.site),
                }
                for item in listed
            ]
        except ShkError as exc:  # a name with rows but none readable, as in plain status
            names, unreadable = [], exc
    _summary_evidence(names, rows, ids, report, gaps)
    if not ended or codes["squeue"] != 0 or codes["sacct"] != 0:
        # Like plain status: states derived from a failed queue or accounting read could
        # call a live or finished job new. The evidence is kept; the summaries are not.
        return Outcome(
            {
                "ok": False,
                "error": "malformed_read",
                "message": f"details query incomplete: end={ended}, rc={codes} "
                f"{result.stderr.strip()[-2000:]}".strip(),
                "hint": f"retry once after 60 s; {sites.command(result.site)} doctor --remote "
                "checks the remote tools",
                **meta,
                "details": report,
            },
            EXIT_LOCAL,
        )
    if unreadable is not None:
        return Outcome({**unreadable.payload(), **meta, "details": report}, unreadable.code)
    anomaly = any(entry["current"] and entry["current"]["anomalies"] for entry in names)
    payload = {**meta, "names": names, "truncated": False, "details": report}
    return Outcome(payload, EXIT_ANOMALY if anomaly else 0)
