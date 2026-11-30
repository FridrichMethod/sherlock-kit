"""A fake slurmctld and accounting for arrays: scontrol, squeue, sacct and scancel --ctld.

``ArraySlurm(directory)`` writes wrappers that run this file over a JSON state; ``.env()`` puts
them first on PATH. Tests build arrays and move elements with the same operations the state can
schedule (``between``) to happen after the first read, before the controller handles scancel.
Modelled Slurm 25.11.9 behavior, read in its source and seen on an isolated 25.11.9 controller:

- unsplit indices share one record, JobId=ArrayJobId=N with ArrayTaskId=LIST[%throttle]; a
  started, held or updated element has its own record; the list is cut to 64 bytes with "..."
  unless SLURM_BITSTR_LEN is 0, and becomes 4294967294 when no index is left;
- scancel --ctld N_[LIST] matches each element, the owner, the name and the base state under one
  lock: PENDING|COMPLETING, which scontrol prints as COMPLETING, also has base state PENDING;
- it clears only the listed indices of the shared record, which leaves no record and no
  accounting row of them, and exits 0 whatever it cancelled;
- every transport failure prints "Unable to signal jobs: Operation not permitted" and exits 1,
  executed or not;
- a requeue keeps the old accounting row and adds one with Restarts + 1; an element split before
  it starts may have no row.

Any other argv exits 2, so a changed remote program cannot pass by accident.
"""

import json
import os
import pwd
import re
import shlex
import signal
import sys
from pathlib import Path

USER = pwd.getpwuid(os.getuid()).pw_name
UID = os.getuid()
STATE = "FAKE_ARRAY_SLURM"
NO_VAL = "4294967294"
SUBMIT = "2026-10-10T05:00:00"
NODE = "sh02-01n01"
RECORDED = ("TZ", "LC_ALL", "SLURM_TIME_FORMAT", "SLURM_BITSTR_LEN", "SLURM_CONF")
STEERING = ("SCANCEL_", "SCONTROL_", "SACCT_", "SQUEUE_", "SLURM_")
DENIED = "Access/permission denied"
TRANSPORT = (
    "scancel: error: slurm_kill_jobs: Unable to signal jobs: Operation not permitted\n"
    "scancel: error: Operation not permitted\n"
)
ROW = ("JobID", "Cluster", "State", "Restarts", "Submit", "Start", "End", "NodeList", "UID")


def ranges(indices):
    """bit_fmt: sorted a and a-b parts."""
    parts = []
    for index in sorted(indices):
        if parts and index == parts[-1][1] + 1:
            parts[-1][1] = index
        else:
            parts.append([index, index])
    return ",".join(f"{a}" if a == b else f"{a}-{b}" for a, b in parts)


def expression(array):
    if not array["unsplit"]:
        return NO_VAL
    text = array.get("expression") or ranges(array["unsplit"])
    limit = os.environ.get("SLURM_BITSTR_LEN", "64")
    if limit != "0" and len(text) > 63:
        text = text[:60] + "..."
    return text + (f"%{array['throttle']}" if array["throttle"] else "")


class ArraySlurm:
    """Test-side API: build arrays, schedule what happens, read the recorded calls."""

    def __init__(self, directory):
        self.path = Path(directory) / "array-slurm.json"
        self.bin = Path(directory) / "array-bin"
        self.bin.mkdir(exist_ok=True)
        for tool in ("squeue", "sacct", "scontrol", "scancel"):
            command = shlex.join([sys.executable, "-ISB", str(Path(__file__).resolve()), tool])
            wrapper = self.bin / tool
            wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
            wrapper.chmod(0o755)
        self.save({
            "calls": [],
            "version": "slurm 25.11.9",
            "cluster": "sherlock",
            "arrays": {},
            "next_id": 1000,
            "dependencies": [],
            "between": [],
            "reply": "answer",
            "deferred": None,
            "fail": {},
            "extra_rows": [],
        })

    def env(self):
        return {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", STATE: str(self.path)}

    def load(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, state):
        self.path.write_text(json.dumps(state), encoding="utf-8")

    def set(self, **changes):
        self.save({**self.load(), **changes})

    def array(self, job, indices, *, name, token="tok-1", uid=UID, throttle=None, **changes):
        state = self.load()
        state["arrays"][job] = {
            "name": name,
            "token": token,
            "uid": uid,
            "throttle": throttle,
            "unsplit": sorted(indices),
            "state": "PENDING",
            "restarts": 0,
            "elements": {},
            **changes,
        }
        self.save(state)

    def do(self, job, *operations):
        """Apply operations such as ("start", 3) to the array now."""
        state = self.load()
        for operation in operations:
            apply(state, job, *operation)
        self.save(state)

    def between(self, job, *operations):
        """Apply operations when scancel reaches the controller, before it filters."""
        self.set(between=[[job, *operation] for operation in operations])

    def run_deferred(self):
        """The controller now executes a request whose client gave up."""
        state = self.load()
        kill(state, *state["deferred"])
        self.save({**state, "deferred": None})

    def calls(self, tool=None):
        return [call for call in self.load()["calls"] if tool in (None, call["tool"])]

    def unsplit(self, job):
        return self.load()["arrays"][job]["unsplit"]

    def states(self, job):
        elements = self.load()["arrays"][job]["elements"]
        return {int(index): found["state"] for index, found in elements.items()}


# ---------------------------------------------------------------- the controller


def row(state, job, index, found, **changes):
    values = {
        "JobID": f"{job}_{index}",
        "Cluster": state["cluster"],
        "State": "PENDING",
        "Restarts": str(found["restarts"]),
        "Submit": SUBMIT,
        "Start": "Unknown",
        "End": "Unknown",
        "NodeList": "None assigned",
        "UID": str(state["arrays"][job]["uid"]),
    }
    return {**values, **changes}


def apply(state, job, what, index=None, *rest):
    """One thing that happens to an element; a split takes it out of the shared record."""
    array = state["arrays"][job]
    if what == "cancel_all":  # plain scancel N of the shared record keeps its list
        array["state"] = "CANCELLED"
        return
    if what == "purge_record":
        array["gone"] = True
        return
    key = str(index)
    if index in array["unsplit"]:
        array["unsplit"].remove(index)
        job_id = str(state["next_id"])
        state["next_id"] += 1
        array["elements"][key] = {
            "job_id": job_id,
            "state": "PENDING",
            "base": "PENDING",
            "restarts": 0,
            "nodes": "",
            "rows": [],
        }
    found = array["elements"][key]
    if what in ("split", "split_without_row"):
        found["rows"] = (
            [] if rest or what == "split_without_row" else [row(state, job, index, found)]
        )
    elif what == "start":
        ran = {"State": "RUNNING", "Start": "2026-10-10T06:00:00", "NodeList": NODE}
        found.update(state="RUNNING", base="RUNNING", nodes=NODE)
        found["rows"] = (
            [*found["rows"][:-1], row(state, job, index, found, **ran)]
            if any(old["State"] == "PENDING" for old in found["rows"][-1:])
            else [*found["rows"], row(state, job, index, found, **ran)]
        )
    elif what == "finish":
        final = rest[0] if rest else "COMPLETED"
        found.update(state=final, base=final)
        found["rows"][-1].update(State=final, End="2026-10-10T07:00:00")
    elif what in ("preempt", "preempt_completing"):
        found["rows"][-1].update(State="PREEMPTED", End="2026-10-10T07:00:00")
        found["restarts"] += 1
        if what == "preempt":
            found.update(state="PENDING", base="PENDING", nodes="")
            found["rows"].append(row(state, job, index, found, Submit="2026-10-10T07:00:01"))
        else:  # the epilog of the old run is not over
            found.update(state="COMPLETING", base="PENDING")
    elif what == "purge":
        array["elements"].pop(key)
        array.setdefault("purged_rows", []).extend(found["rows"])
    elif what == "set":
        found.update(rest[0])
    else:
        raise ValueError(what)


def why_not(array, base, uid, name):
    """The first filter that a record fails, in the order of the controller."""
    if base not in ("PENDING", "RUNNING", "SUSPENDED"):
        return "Job/step already completing or completed"
    if array["name"] != name:
        return f"Job name {array['name']} != filter name {name}: Cannot signal job"
    if base != "PENDING":
        return f"Job state {base} != filter state PENDING: Cannot signal job"
    if array["uid"] != uid:
        return f"Job user id {array['uid']} != filter user id {uid}: Cannot signal job"
    return None


def cancel_element(found, uid):
    if found["state"] == "COMPLETING":  # the old processes are still being killed
        found["base"] = "CANCELLED"
        return
    found.update(state="CANCELLED", base="CANCELLED")
    if found["rows"]:
        found["rows"][-1].update(
            State=f"CANCELLED by {uid}", Start="None", End="2026-10-10T08:00:00"
        )


def cancel_unsplit(state, job, array, indices):
    """Clear the bits; the form of the success line is that of the version."""
    array["unsplit"] = [index for index in array["unsplit"] if index not in indices]
    if array["unsplit"]:
        return f"{job}_[{ranges(indices)}]"
    array["state"] = "CANCELLED"
    if " 25.05" not in state["version"] or len(indices) > 1:
        return f"{job}_[{ranges(indices)}]"
    # 25.05 turns the last unsplit index into an element that keeps the id of the array.
    array["gone"] = True
    array["elements"][str(indices[0])] = {
        "job_id": job,
        "state": "CANCELLED",
        "base": "CANCELLED",
        "restarts": 0,
        "nodes": "",
        "rows": [],
    }
    return f"{job}_{indices[0]}"


def kill(state, uid, name, job, indices):
    """slurm_kill_jobs with the filters of shk: the lines of scancel --verbose."""
    array = state["arrays"].get(job) or {"elements": {}, "unsplit": []}
    missing, declined, done, unsplit = [], {}, [], []
    for index in sorted(indices):
        found = array["elements"].get(str(index))
        if found is None and index not in array["unsplit"]:
            missing.append(index)
            continue
        why = why_not(array, found["base"] if found else array["state"], uid, name)
        if why is not None:  # one answer, naming the bare id, for the whole shared record
            declined.setdefault(f"{job}_{index}" if found else job, why)
        elif found is None:
            unsplit.append(index)
        else:
            cancel_element(found, uid)
            done.append(f"{job}_{index}")
    if unsplit:
        done.insert(0, cancel_unsplit(state, job, array, unsplit))
    if missing:
        declined = {f"{job}_[{ranges(missing)}]": "Invalid job id specified", **declined}
    lines = [f"scancel: error: Kill job error on job id {i}: {why}" for i, why in declined.items()]
    if not done:
        lines.append(
            f"scancel: error: No active jobs match ALL job filters, including: job_name={name} "
            f"state=PENDING user_name={uid} "
        )
    return [*lines, *(f"scancel: Terminating job {i}" for i in done)]


# ---------------------------------------------------------------- the clients


def record(job_id, job, array, task, state_, restarts, nodes, overrides):
    token = overrides.get("token", array["token"])
    values = {
        "JobId": job_id,
        "ArrayJobId": job,
        "ArrayTaskId": task,
        "ArrayTaskThrottle": array["throttle"],
        "JobName": overrides.get("name", array["name"]),
        "UserId": f"demo({overrides.get('uid', array['uid'])})",
        "GroupId": "lab(1000)",
        "Priority": "1000",
        "JobState": state_,
        "Reason": "JobArrayTaskLimit",
        "Dependency": "(null)",
        "Requeue": "1",
        "Restarts": restarts,
        "BatchFlag": "1",
        "SubmitTime": SUBMIT,
        "StartTime": "2026-10-10T08:00:00",  # an estimate, or the time of a cancellation
        "EndTime": "Unknown",
        "Partition": "owners",
        "ReqNodeList": "(null)",
        "ExcNodeList": "(null)",
        "NodeList": nodes,
        "BatchHost": nodes or None,
        "NumNodes": "1",
        "ReqTRES": "cpu=1,mem=2G,node=1,billing=1",
        "Command": "/home/demo/job.sh",
        "SubmitLine": f"sbatch --array=0-9 --comment={token} job.sh",
        "WorkDir": overrides.get("workdir", "/home/demo"),
        "Comment": token or None,
        "StdOut": "/home/demo/slurm.out",
    }
    return " ".join(f"{key}={value}" for key, value in values.items() if value is not None)


def scontrol(state, argv):
    if len(argv) != 4 or argv[:2] != ["show", "job"] or argv[3] != "--oneliner":
        return 2, "", f"fake scontrol: unexpected argv {argv}\n"
    job = argv[2]
    array = state["arrays"].get(job)
    if array is None:
        for parent, other in state["arrays"].items():
            for index, found in other["elements"].items():
                if found["job_id"] == job:
                    text = record(
                        job,
                        parent,
                        other,
                        index,
                        found["state"],
                        found["restarts"],
                        found["nodes"],
                        found.get("shown", {}),
                    )
                    return 0, text + "\n", ""
        plain = state.get("plain", {}).get(job)
        if plain is not None:
            return 0, plain + "\n", ""
        return 1, "", "slurm_load_jobs error: Invalid job id specified\n"
    lines = []
    if not array.get("gone"):
        lines.append(
            record(
                job,
                job,
                array,
                expression(array),
                array["state"],
                array["restarts"],
                "",
                array.get("shown", {}),
            )
        )
    for index, found in reversed(list(array["elements"].items())):
        lines.append(
            record(
                found["job_id"],
                job,
                array,
                index,
                found["state"],
                found["restarts"],
                found["nodes"],
                found.get("shown", {}),
            )
        )
    if not lines:
        return 1, "", "slurm_load_jobs error: Invalid job id specified\n"
    return 0, "".join(line + "\n" for line in lines), ""


def sacct(state, argv):
    expected = [
        "-n",
        "-P",
        "--delimiter=\x1f",
        "--local",
        "--allocations",
        "--duplicates",
        "-u",
        USER,
        None,
        "--format=JobID%8192,Cluster%256,State%64,Restarts,Submit,Start,End,NodeList%4096,UID",
    ]
    if len(argv) != len(expected) or any(
        want not in (None, got) for want, got in zip(expected, argv, strict=True)
    ):
        return 2, "", f"fake sacct: unexpected argv {argv}\n"
    job = argv[8].removeprefix("--jobs=")
    array = state["arrays"].get(job)
    rows = list(state["extra_rows"])
    if array is not None:
        rows += array.get("purged_rows", [])
        for found in array["elements"].values():
            rows += found["rows"]
        # The list of the array record is stale: it can name any index.
        rows.append(
            row(state, job, 0, {"restarts": 0}, JobID=f"{job}_[0-9%2]", State=array["state"])
        )
    lines = [
        line if isinstance(line, str) else "\x1f".join(line[key] for key in ROW) for line in rows
    ]
    return 0, "".join(line + "\n" for line in lines), ""


def squeue(state, argv):
    if argv != ["-h", "--local", "--array", "-u", USER, "-t", "PENDING", "-o", "%i\x1f%E"]:
        return 2, "", f"fake squeue: unexpected argv {argv}\n"
    lines = [f"{job}\x1f{text}\n" for job, text in state["dependencies"]]
    return 0, "".join(lines), ""


def scancel(state, argv):
    if argv == ["--version"]:
        return 0, state["version"] + "\n", ""
    match = re.fullmatch(
        r"--ctld --verbose --user=([0-9]+) --name=(\S+) --state=PENDING ([0-9]+)_\[([0-9,-]+)\]",
        " ".join(argv),
    )
    if match is None:
        return 2, "", f"fake scancel: unexpected argv {argv}\n"
    indices = set()
    for part in match[4].split(","):
        first, _, last = part.partition("-")
        indices.update(range(int(first), int(last or first) + 1))
    request = [int(match[1]), match[2], match[3], sorted(indices)]
    for job, *operation in state["between"]:
        apply(state, job, *operation)
    state["between"] = []
    if state["reply"] == "late":
        state["deferred"] = request
        return 1, "", TRANSPORT
    if state["reply"] == "never":
        return 1, "", TRANSPORT
    if state["reply"] == "denied":
        return 0, "", f"scancel: error: Kill job error on job id {argv[-1]}: {DENIED}\n"
    lines = kill(state, *request)
    if state["reply"] == "lost":
        return 1, "", TRANSPORT
    if state["reply"] == "die":
        return None, "", ""
    return 0, "", "".join(line + "\n" for line in state.get("lines") or lines)


def main():
    tool, *argv = sys.argv[1:]
    path = Path(os.environ[STATE])
    state = json.loads(path.read_text(encoding="utf-8"))
    earlier = sum(call["tool"] == tool for call in state["calls"])
    state["calls"].append({
        "tool": tool,
        "argv": argv,
        "env": {key: os.environ[key] for key in RECORDED if key in os.environ},
        "steering": sorted(
            key for key in os.environ if key.startswith(STEERING) and key not in RECORDED
        ),
    })
    code, out, err = {"scontrol": scontrol, "sacct": sacct, "squeue": squeue, "scancel": scancel}[
        tool
    ](state, argv)
    path.write_text(json.dumps(state), encoding="utf-8")
    fail = state["fail"].get(tool)
    if fail is not None and earlier >= fail.get("from", 0):
        code, out, err = fail.get("rc", 1), fail.get("out", ""), fail.get("err", "")
    if code is None:
        os.killpg(os.getpgrp(), signal.SIGKILL)  # the remote program and its shell
    sys.stdout.write(out)
    sys.stderr.write(err)
    return code


if __name__ == "__main__":
    sys.exit(main())
