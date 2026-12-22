"""shk wait: the real query.sh against the fake Slurm, with a fake clock and a fake sleep.

The fake sleep records each delay wait asks for, advances the clock by it and then, after every
sleep but the first (the 60 s before the first read), applies the next scripted change to the
fake Slurm state (or to the environment), so the next read sees what a real wait would see one
delay later; a test may also give one change for that first sleep. Every run also checks what each wait guarantees: only squeue and sacct run (one of
each per read, nothing reaches the tripwire, so no sbatch, scancel or scontrol), nothing is
printed before the end and nothing on stderr, no file is written, the first read comes 60 s
after the start and consecutive reads are at least 60 s apart.
"""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from functools import partial
from itertools import pairwise

from fakes import SRC, install_fake_ssh, tripwire_hits
from test_flows import NOW, Flow
from test_marlowe_submit import NAME as MARLOWE_NAME
from test_marlowe_submit import OnMarlowe

sys.path.insert(0, str(SRC))
from sherlock_kit import cli, slurm, spec, wait


def iso(seconds):
    """The reply time format, seconds after NOW."""
    return (NOW + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class WaitFlow(Flow):
    site = None
    modules = (slurm, wait)

    def setUp(self):
        super().setUp()
        self.now = NOW
        self.sleeps = []
        self.changes = []
        self.first = None

    def name(self, task="a"):
        return spec.job_name("demo", "default", task)

    def sleep(self, seconds):
        self.assertEqual((self.out.getvalue(), self.err.getvalue()), ("", ""))
        self.assertLess(len(self.sleeps), 50, "the wait does not end")  # fail instead of hanging
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)
        if len(self.sleeps) == 1:
            change, self.first = self.first, None
        else:
            change = self.changes.pop(0) if self.changes else None
        if change is not None:
            change()

    def context(self):
        return cli.Context(
            project_dir=self.tmp,
            executor=self.executor,
            site=self.site,
            env={},
            hostname="lab-ubuntu",
            clock=lambda: self.now,
            sleep=self.sleep,
        )

    def shk(self, *argv):
        self.out, self.err = io.StringIO(), io.StringIO()
        with redirect_stdout(self.out), redirect_stderr(self.err):
            code = cli.main(list(argv), modules=list(self.modules), context=self.context())
        return code, json.loads(self.out.getvalue())

    def files(self):
        """Every path under the test directory, with the bytes of each file (no Slurm or ssh log)."""
        logs = {self.slurm.path, self.tmp / "ssh-calls.jsonl"}
        return {
            path: path.read_bytes() if path.is_file() else None
            for path in self.tmp.rglob("*")
            if path not in logs
        }

    def wait(self, *argv, changes=(), first=None):
        """shk wait with one change per sleep between reads (and first in the sleep before them)."""
        self.sleeps, self.changes, self.first = [], list(changes), first
        before, hits, calls = self.files(), len(tripwire_hits()), len(self.slurm.calls())
        code, reply = self.shk("wait", *argv)
        self.assertEqual(self.err.getvalue(), "")
        self.assertEqual((self.changes, self.first), ([], None), "every change must happen")
        self.assertEqual(self.files(), before)
        self.assertEqual(len(tripwire_hits()), hits)
        tools = [call["tool"] for call in self.slurm.calls()[calls:]]
        self.assertLessEqual(set(tools), {"squeue", "sacct"})
        self.assertTrue(all(seconds >= 60 for seconds in self.sleeps), self.sleeps)
        if "wait" in reply:
            reads = reply["wait"]["reads"]
            self.assertEqual(tools, ["squeue", "sacct"] * reads)
            self.assertEqual((len(self.sleeps), self.sleeps[0]), (reads, 60))
            self.assertEqual(list(reply)[-1], "wait")
            self.assert_wait_keys(argv, reply)
        return code, reply

    def assert_wait_keys(self, argv, reply):
        """events follows names only with --wake-on; it lists requested events in a fixed order."""
        keys = ["outcome", "names", "events", "reads", "started_at", "timeout_at"]
        if "--wake-on" not in argv:
            keys.remove("events")
        self.assertEqual(list(reply["wait"]), keys)
        if "events" not in keys:
            return
        events = reply["wait"]["events"]
        listed = [entry["name"] for entry in reply["names"]]
        self.assertEqual(list(events), [name for name in dict.fromkeys(listed) if name in events])
        given = {value for option, value in pairwise(argv) if option == "--wake-on"}
        requested = [event for event in wait.EVENTS if event in given]
        for found in events.values():
            self.assertTrue(found)
            self.assertEqual(found, [event for event in requested if event in found])
        if reply["wait"]["outcome"] == "changed":
            self.assertEqual(list(events), reply["wait"]["names"])

    def assert_outcome(self, reply, outcome, names=(), reads=1, events=None):
        found = reply["wait"]
        self.assertEqual(
            (found["outcome"], found["names"], found["reads"]), (outcome, list(names), reads), reply
        )
        if events is not None:
            self.assertEqual(found["events"], events, reply)

    def assert_status_reply(self, code, reply, *selection):
        """Without "wait", the reply is what shk status prints for the selection at that moment."""
        status = self.shk("status", *selection)
        self.assertEqual((code, list(reply.items())[:-1]), (status[0], list(status[1].items())))


class WaitOutcomes(WaitFlow):
    def test_a_selection_without_a_live_or_failed_name_settles_at_the_first_read(self):
        self.slurm.add(self.name("done"), "COMPLETED")
        selection = ("--task", "done", "--task", "never")
        code, reply = self.wait(*selection, "--timeout", "1h")
        self.assertEqual(code, 0)
        self.assertEqual(
            reply["wait"],
            {
                "outcome": "settled",
                "names": [],
                "reads": 1,
                "started_at": iso(0),
                "timeout_at": iso(3600),
            },
        )
        self.assertEqual([entry["state"] for entry in reply["names"]], ["done", "new"])
        self.assertEqual((self.sleeps, reply["queried_at"]), ([60], iso(60)))
        self.assert_status_reply(code, reply, *selection)

    def test_it_settles_once_no_name_is_live(self):
        job = self.slurm.add(self.name(), "PENDING")
        changes = [lambda: self.slurm.set(job, "RUNNING"), lambda: self.slurm.set(job, "COMPLETED")]
        code, reply = self.wait("--task", "a", "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=3)
        self.assertEqual(self.sleeps, [60, 300, 300])
        self.assertEqual(
            (reply["names"][0]["state"], reply["queried_at"], reply["executor"]),
            ("done", iso(660), "local"),
        )
        self.assertEqual(
            (reply["wait"]["started_at"], reply["wait"]["timeout_at"]), (iso(0), iso(7200))
        )
        self.assert_status_reply(code, reply, "--task", "a")

    def test_a_failure_after_live_ends_the_wait_while_another_name_is_live(self):
        first = self.slurm.add(self.name("a"), "RUNNING")
        self.slurm.add(self.name("b"), "RUNNING")
        selection = ("--task", "a", "--task", "b")
        changes = [lambda: self.slurm.set(first, "FAILED")]
        code, reply = self.wait(*selection, "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name("a")], reads=2)
        self.assertEqual([entry["state"] for entry in reply["names"]], ["failed", "live"])
        self.assert_status_reply(code, reply, *selection)

    def test_a_listed_name_failed_at_the_first_read_ends_the_wait_there(self):
        self.slurm.add(self.name("old"), "FAILED")
        self.slurm.add(self.name("b"), "RUNNING")
        selection = ("--task", "old", "--task", "b")
        code, reply = self.wait(*selection, "--timeout", "2h")
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name("old")])
        self.assertEqual([entry["state"] for entry in reply["names"]], ["failed", "live"])
        # A job that fails in the 60 s before the first read, while another name is live, too.
        first = self.slurm.add(self.name("a"), "PENDING")
        selection = ("--task", "a", "--task", "b")
        code, reply = self.wait(
            *selection, "--timeout", "2h", first=lambda: self.slurm.set(first, "FAILED")
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name("a")])
        self.assertEqual(self.sleeps, [60])
        self.assert_status_reply(code, reply, *selection)

    def test_with_all_an_older_failure_never_counts_and_a_watched_one_does(self):
        self.slurm.add(self.name("old"), "FAILED")
        watched = self.slurm.add(self.name("new"), "RUNNING")
        changes = [lambda: self.slurm.set(watched, "COMPLETED")]
        code, reply = self.wait("--all", "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=2)
        states = {entry["name"]: entry["state"] for entry in reply["names"]}
        self.assertEqual(states, {self.name("old"): "failed", self.name("new"): "done"})
        self.slurm.add(self.name("running"), "RUNNING")
        later = []  # submitted while the wait runs: first live at its second read
        changes = [
            lambda: later.append(self.slurm.add(self.name("later"), "RUNNING")),
            lambda: self.slurm.set(later[0], "FAILED"),
        ]
        code, reply = self.wait("--all", "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name("later")], reads=3)
        self.assert_status_reply(code, reply, "--all")

    def test_a_pending_job_that_no_source_lists_any_more_is_a_failure(self):
        self.slurm.add(self.name("a"), "COMPLETED")
        for selection, task, states in (
            (("--task", "a"), "a", ["done"]),  # the rerun is gone, the earlier job is current again
            (("--task", "b"), "b", ["new"]),
            (("--all",), "b", ["done"]),  # b is not listed at all
        ):
            with self.subTest(selection=selection):
                job = self.slurm.add(self.name(task), "PENDING")
                changes = [None, partial(self.slurm.forget, job)]
                code, reply = self.wait(*selection, "--timeout", "2h", changes=changes)
                self.assertEqual(code, 0)
                self.assert_outcome(reply, "failed", [self.name(task)], reads=3)
                self.assertEqual([entry["state"] for entry in reply["names"]], states)

    def test_a_vanished_job_is_no_failure_when_its_name_is_live_again(self):
        first = self.slurm.add(self.name(), "PENDING")
        rerun = []

        def replace():
            self.slurm.forget(first)
            rerun.append(self.slurm.add(self.name(), "PENDING"))

        changes = [replace, lambda: self.slurm.set(rerun[0], "COMPLETED")]
        code, reply = self.wait("--task", "a", "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=3)

    def test_a_job_that_history_shows_has_not_vanished(self):
        first = self.slurm.add(self.name(), "PENDING")

        def replace():
            self.slurm.set(first, "CANCELLED")
            self.slurm.add(self.name(), "COMPLETED")

        code, reply = self.wait("--task", "a", "--timeout", "2h", changes=[replace])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=2)
        self.assertEqual([job["state"] for job in reply["names"][0]["history"]], ["failed"])

    def test_a_cancelled_duplicate_of_a_running_job_neither_fails_nor_idles_its_name(self):
        running = self.slurm.add(self.name(), "RUNNING")
        duplicate = self.slurm.add(self.name(), "CANCELLED")  # the current job, until forgotten

        def finish():
            self.slurm.forget(duplicate)
            self.slurm.set(running, "COMPLETED")

        code, reply = self.wait(
            *("--task", "a", "--timeout", "2h", "--interval", "1m", "--max-pending", "2m"),
            changes=[None, None, finish],
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=4)

    def test_a_job_that_can_leave_the_window_between_two_reads_is_no_failure(self):
        for interval, outcome, names in (("23h", "failed", [self.name()]), ("24h", "settled", [])):
            with self.subTest(interval=interval):
                job = self.slurm.add(self.name(), "PENDING")
                code, reply = self.wait(
                    *("--all", "--since", "1", "--timeout", "72h", "--interval", interval),
                    changes=[partial(self.slurm.forget, job)],
                )
                self.assertEqual(code, 0)
                self.assert_outcome(reply, outcome, names, reads=2)

    def test_an_anomaly_ends_the_wait_with_exit_6(self):
        first = self.slurm.add(self.name("a"), "RUNNING")
        self.slurm.add(self.name("b"), "RUNNING")
        selection = ("--task", "a", "--task", "b")
        # Preempted on normal, which never preempts, then failed: the anomaly decides, not failed.
        changes = [lambda: (self.slurm.requeue(first), self.slurm.set(first, "FAILED"))]
        code, reply = self.wait(*selection, "--timeout", "2h", changes=changes)
        self.assertEqual((code, reply["ok"]), (6, True))
        self.assert_outcome(reply, "anomaly", [self.name("a")], reads=2)
        self.assertEqual([entry["state"] for entry in reply["names"]], ["failed", "live"])
        anomalies = [entry["current"]["anomalies"] for entry in reply["names"]]
        self.assertEqual(anomalies, [["unexpected_preemption"], []])
        self.assert_status_reply(code, reply, *selection)

    def test_max_pending_ends_a_wait_on_a_name_that_never_starts(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait(
            "--task", "a", "--timeout", "4h", "--max-pending", "20m", changes=[None, None, None]
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name()], reads=4)
        # Reads at 1, 6, 16 and 21 min: the backoff asks for 20 min after the third read, and the
        # sleep is cut to 5 min, so the last read falls on the bound, 20 min after the first.
        self.assertEqual(self.sleeps, [60, 300, 600, 300])
        self.assertEqual(reply["queried_at"], iso(1260))

    def test_max_pending_reads_on_its_bound_and_wins_over_timeout_there(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait(
            "--task", "a", "--timeout", "30m", "--max-pending", "0:28:30", changes=[None] * 3
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name()], reads=4)
        # Idle since the read at 60 s: the bound falls at 1770 s, 30 s before timeout_at.
        self.assertEqual(self.sleeps, [60, 300, 600, 810])
        self.assertEqual((reply["queried_at"], reply["wait"]["timeout_at"]), (iso(1770), iso(1800)))

    def test_a_bound_under_60_s_away_is_read_60_s_later(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait(
            "--task", "a", "--timeout", "1h", "--max-pending", "0:05:30", changes=[None] * 2
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name()], reads=3)
        self.assertEqual(self.sleeps, [60, 300, 60])  # the bound falls 30 s after the second read

    def test_a_running_array_task_keeps_max_pending_off_while_others_pend(self):
        self.slurm.add(self.name(), "RUNNING", "PENDING")  # a throttled array
        code, reply = self.wait(
            "--task",
            "a",
            "--timeout",
            "30m",
            "--interval",
            "10m",
            "--max-pending",
            "10m",
            changes=[None] * 3,
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=4)
        self.assertEqual(self.sleeps, [60, 600, 600, 540])

    def test_a_running_task_resets_max_pending(self):
        job = self.slurm.add(self.name(), "PENDING", partition="owners")  # requeue is expected
        changes = [lambda: self.slurm.set(job, "RUNNING"), lambda: self.slurm.requeue(job)]
        code, reply = self.wait(
            "--task",
            "a",
            "--timeout",
            "4h",
            "--max-pending",
            "10m",
            changes=[*changes, None, None],
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name()], reads=5)
        # Without the reset the read at 660 s would end it: idle since 60. Idle since 660 instead,
        # so the last sleep is cut from the 600 s delay to the 300 s left before the bound.
        self.assertEqual(self.sleeps, [60, 300, 300, 300, 300])
        self.assertEqual(reply["queried_at"], iso(1260))
        self.assertEqual(reply["names"][0]["current"]["anomalies"], [])

    def test_a_new_job_under_the_name_resets_max_pending(self):
        job = self.slurm.add(self.name(), "PENDING")
        added = []

        def replace():
            self.slurm.set(job, "CANCELLED")
            added.append(self.slurm.add(self.name(), "PENDING"))

        code, reply = self.wait(
            "--task",
            "a",
            "--timeout",
            "4h",
            "--max-pending",
            "20m",
            changes=[None, replace, None, None, None],
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name()], reads=6)
        # The new job is idle since its first read at 960 s, not since the first job's at 60 s.
        self.assertEqual(self.sleeps, [60, 300, 600, 300, 600, 300])
        self.assertEqual(reply["queried_at"], iso(960 + 1200))
        self.assertEqual(reply["names"][0]["current"]["job_id"], str(added[0]))

    def test_timeout_reads_once_more_at_the_deadline(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait("--task", "a", "--timeout", "12m", changes=[None, None])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=3)
        self.assertEqual(self.sleeps, [60, 300, 360])
        self.assertEqual((reply["queried_at"], reply["wait"]["timeout_at"]), (iso(720), iso(720)))
        self.assertEqual(reply["names"][0]["state"], "live")

    def test_less_than_60_s_before_the_deadline_is_a_timeout_without_another_read(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait("--task", "a", "--timeout", "0:06:30", changes=[None])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2)
        self.assertEqual(self.sleeps, [60, 300])
        self.assertEqual((reply["queried_at"], reply["wait"]["timeout_at"]), (iso(360), iso(390)))


class WaitCadence(WaitFlow):
    def test_reads_are_at_least_60_s_apart(self):
        self.slurm.add(self.name(), "PENDING")
        cases = (
            ("1m", [60]),
            ("0:02:59", [60, 60]),
            ("0:03:30", [60, 60, 90]),
            ("0:03:59", [60, 60, 119]),
        )
        for timeout, sleeps in cases:
            with self.subTest(timeout=timeout):
                code, reply = self.wait(
                    "--task",
                    "a",
                    "--timeout",
                    timeout,
                    "--interval",
                    "1m",
                    changes=[None] * (len(sleeps) - 1),
                )
                self.assertEqual(code, 0)
                self.assert_outcome(reply, "timeout", reads=len(sleeps))
                self.assertEqual(self.sleeps, sleeps)

    def test_the_delay_doubles_to_30_min_and_a_running_task_resets_it(self):
        job = self.slurm.add(self.name(), "PENDING")
        changes = [None] * 4 + [
            lambda: self.slurm.set(job, "RUNNING"),
            None,  # still running, nothing changed: no backoff while a task runs
            lambda: self.slurm.set(job, "COMPLETED"),
        ]
        code, reply = self.wait("--task", "a", "--timeout", "4h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=8)
        self.assertEqual(self.sleeps, [60, 300, 600, 1200, 1800, 1800, 300, 300])

    def test_running_work_and_the_earliest_bound_pace_a_wait_over_several_names(self):
        self.slurm.add(self.name("a"), "PENDING")
        b = self.slurm.add(self.name("b"), "RUNNING", partition="owners")  # requeue is expected
        code, reply = self.wait(
            "--task",
            "a",
            "--task",
            "b",
            "--timeout",
            "4h",
            "--max-pending",
            "20m",
            changes=[None, lambda: self.slurm.requeue(b), None, None],
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "max_pending", [self.name("a")], reads=5)
        # The delay stays 300 s while b runs. The last sleep is cut from 600 s to the bound of a,
        # idle since 60 s, not to that of b, idle since 660 s.
        self.assertEqual(self.sleeps, [60, 300, 300, 300, 300])

    def test_a_change_without_a_running_task_resets_the_delay(self):
        job = self.slurm.add(self.name(), "PENDING", "PENDING")
        changes = [
            None,
            lambda: self.slurm.set(job, "COMPLETED", None),
            None,
            lambda: self.slurm.set(job, None, "COMPLETED"),
        ]
        code, reply = self.wait("--task", "a", "--timeout", "4h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", reads=5)
        self.assertEqual(self.sleeps, [60, 300, 600, 300, 600])

    def test_an_interval_above_30_min_is_the_delay_and_its_cap(self):
        self.slurm.add(self.name(), "PENDING")
        code, reply = self.wait(
            "--task", "a", "--timeout", "4h", "--interval", "45m", changes=[None] * 6
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=7)
        self.assertEqual(self.sleeps, [60] + [2700] * 5 + [840])

    def test_a_huge_interval_or_max_pending_acts_as_one_longer_than_the_wait(self):
        self.slurm.add(self.name(), "PENDING")
        argv = ("--interval", "99999999999999h", "--max-pending", "99999999999999:00:00")
        code, reply = self.wait("--task", "a", "--timeout", "1h", *argv, changes=[None])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2)
        self.assertEqual(self.sleeps, [60, 3540])

    def test_a_wait_reads_first_60_s_after_it_starts(self):
        """So a wait started right after a submit, or after another wait, reads 60 s after it."""
        code, previous = self.submit(task="a")
        self.assertEqual((code, previous["action"]), (0, "submitted"))
        for _ in range(2):
            code, reply = self.wait("--task", "a", "--timeout", "1m")
            self.assertEqual(code, 0)
            self.assert_outcome(reply, "timeout")
            self.assertEqual(reply["wait"]["started_at"], previous["queried_at"])
            self.assertEqual(reply["queried_at"], previous["next_check_after"])
            previous = reply


class WaitEvents(WaitFlow):
    """--wake-on: edges of a name's current job between two consecutive reads of one wait."""

    ALL = ("--wake-on", "start", "--wake-on", "task-failed", "--wake-on", "requeue")

    def test_start_wakes_once_and_the_same_wait_again_is_quiet(self):
        job = self.slurm.add(self.name(), "PENDING")
        argv = ("--task", "a", "--wake-on", "start")
        changes = [None, lambda: self.slurm.set(job, "RUNNING")]
        code, reply = self.wait(*argv, "--timeout", "4h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 3, {self.name(): ["start"]})
        self.assertEqual(self.sleeps, [60, 300, 600])
        self.assert_status_reply(code, reply, "--task", "a")
        # The same wait again: its first read, with the job running, is its baseline.
        code, reply = self.wait(*argv, "--timeout", "0:11:30", changes=[None, None])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=3, events={})

    def test_the_first_read_is_the_baseline(self):
        a = self.slurm.add(self.name("a"), "PENDING")
        b = self.slurm.add(self.name("b"), "FAILED", "RUNNING", "PENDING")
        c = self.slurm.add(self.name("c"), "RUNNING", partition="owners")
        self.slurm.requeue(c)
        self.slurm.set(c, "RUNNING")
        d = self.slurm.add(self.name("d"), "RUNNING", partition="owners")
        self.slurm.set(d, "REQUEUE_HOLD")
        selection = ("--task", "a", "--task", "b", "--task", "c", "--task", "d", *self.ALL)
        code, reply = self.wait(
            *selection, "--timeout", "0:06:30", first=lambda: self.slurm.set(a, "RUNNING")
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})
        currents = [entry["current"] for entry in reply["names"]]
        self.assertEqual(
            [(current["tasks"]["running"], current["tasks"]["failed"]) for current in currents[:2]],
            [(1, 0), (1, 1)],
        )
        self.assertEqual(currents[2]["max_restart"], 1)
        self.assertEqual(currents[3]["tasks"]["by_state"], {"REQUEUE_HOLD": 1})
        changes = [lambda: self.slurm.set(b, None, "FAILED")]
        code, reply = self.wait(*selection, "--timeout", "1h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(
            reply, "changed", [self.name("b")], 2, {self.name("b"): ["task-failed"]}
        )
        self.assertEqual(reply["names"][1]["state"], "live")

    def test_a_failed_element_of_a_live_array_wakes_and_failed_still_ends_it(self):
        job = self.slurm.add(self.name(), "RUNNING", "RUNNING", "PENDING", "PENDING")
        argv = ("--task", "a", "--timeout", "4h", "--wake-on", "task-failed")
        changes = [lambda: self.slurm.set(job, "OUT_OF_MEMORY", "COMPLETED")]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["task-failed"]})
        entry = reply["names"][0]
        tasks = entry["current"]["tasks"]
        self.assertEqual((entry["state"], tasks["failed"], tasks["pending"]), ("live", 1, 2))
        # The same wait again: the rest start (start is not requested), then one more fails.
        changes = [
            lambda: self.slurm.set(job, None, None, "RUNNING", "RUNNING"),
            lambda: self.slurm.set(job, None, None, "FAILED", "COMPLETED"),
        ]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name()], 3, {self.name(): ["task-failed"]})

    def test_a_requeue_on_owners_wakes_once_and_its_restart_wakes_start(self):
        job = self.slurm.add(self.name(), "RUNNING", partition="owners")
        argv = ("--task", "a", "--timeout", "2h", "--wake-on", "requeue", "--wake-on", "start")
        # squeue shows the task pending a read before accounting lists its new attempt: no event.
        changes = [lambda: self.slurm.set(job, "PENDING"), lambda: self.slurm.requeue(job)]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 3, {self.name(): ["requeue"]})
        current = reply["names"][0]["current"]
        self.assertEqual((current["max_restart"], current["anomalies"]), (1, []))
        code, reply = self.wait(*argv, changes=[lambda: self.slurm.set(job, "RUNNING")])
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["start"]})
        # Requeued and running again between two reads: no read saw it idle, so no start.
        changes = [lambda: (self.slurm.requeue(job), self.slurm.set(job, "RUNNING"))]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["requeue"]})
        self.assertEqual(reply["names"][0]["current"]["max_restart"], 2)

    def test_each_read_is_compared_with_the_read_before_it(self):
        job = self.slurm.add(self.name(), "RUNNING", partition="owners")
        # Running at the first read, idle at the second (requeue is not requested), then again.
        changes = [lambda: self.slurm.requeue(job), lambda: self.slurm.set(job, "RUNNING")]
        code, reply = self.wait(
            "--task", "a", "--timeout", "0:11:30", "--wake-on", "start", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 3, {self.name(): ["start"]})

    def test_a_second_running_element_is_no_start(self):
        job = self.slurm.add(self.name(), "RUNNING", "PENDING")
        changes = [lambda: self.slurm.set(job, None, "RUNNING")]
        code, reply = self.wait(
            "--task", "a", "--timeout", "0:06:30", "--wake-on", "start", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})
        self.assertEqual(reply["names"][0]["current"]["tasks"]["running"], 2)

    def test_events_come_in_a_fixed_order_and_repeats_collapse(self):
        job = self.slurm.add(self.name(), "PENDING", partition="owners")
        argv = ("--wake-on", "requeue", "--wake-on", "start", "--wake-on", "start")
        changes = [
            lambda: (
                self.slurm.set(job, "RUNNING"),
                self.slurm.requeue(job),
                self.slurm.set(job, "RUNNING"),
            )
        ]
        code, reply = self.wait("--task", "a", "--timeout", "2h", *argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["start", "requeue"]})

    def test_every_name_with_an_event_at_a_read_wakes_in_the_order_of_names(self):
        a = self.slurm.add(self.name("a"), "PENDING")
        b = self.slurm.add(self.name("b"), *["PENDING"] * 4, partition="owners")
        changes = [
            lambda: (
                self.slurm.set(b, "RUNNING", "FAILED", "REQUEUE_HOLD"),
                self.slurm.set(a, "RUNNING"),
            )
        ]
        code, reply = self.wait(
            "--task", "b", "--task", "a", "--timeout", "2h", *self.ALL, changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(
            reply,
            "changed",
            [self.name("b"), self.name("a")],
            2,
            {self.name("b"): ["start", "task-failed", "requeue"], self.name("a"): ["start"]},
        )
        self.assertEqual(list(reply["wait"]["events"]), [self.name("b"), self.name("a")])

    def test_a_requeue_hold_wakes_without_a_new_restart_row_and_its_release_does_not(self):
        job = self.slurm.add(self.name(), "RUNNING", partition="owners")
        argv = ("--task", "a", "--wake-on", "requeue")
        changes = [lambda: self.slurm.set(job, "REQUEUE_HOLD")]
        code, reply = self.wait(*argv, "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["requeue"]})
        entry, current = reply["names"][0], reply["names"][0]["current"]
        self.assertEqual(
            (entry["state"], current["max_restart"], current["tasks"]["by_state"]),
            ("live", 0, {"REQUEUE_HOLD": 1}),
        )
        # The hold released: the REQUEUE_HOLD count falls, which is no event.
        changes = [lambda: self.slurm.set(job, "PENDING")]
        code, reply = self.wait(*argv, "--timeout", "0:06:30", changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})
        current = reply["names"][0]["current"]
        self.assertEqual(
            (current["max_restart"], current["tasks"]["by_state"]), (0, {"PENDING": 1})
        )

    def test_an_array_wakes_on_requeue_only_at_a_new_highest_restart_count(self):
        job = self.slurm.add(self.name(), "RUNNING", "RUNNING", "RUNNING", partition="owners")
        argv = ("--task", "a", "--timeout", "0:11:30", "--wake-on", "requeue")
        changes = [lambda: (self.slurm.requeue(job, 0), self.slurm.set(job, "RUNNING"))]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name()], 2, {self.name(): ["requeue"]})
        # A second element's first requeue: the array's highest restart count stays 1.
        changes = [
            lambda: (self.slurm.requeue(job, 2), self.slurm.set(job, None, None, "RUNNING")),
            None,
        ]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=3, events={})
        self.assertEqual(reply["names"][0]["current"]["max_restart"], 1)

    def test_higher_outcomes_keep_the_events_of_their_read(self):
        a = self.slurm.add(self.name("a"), "RUNNING")
        b = self.slurm.add(self.name("b"), "PENDING")
        argv = ("--task", "a", "--task", "b", "--timeout", "2h", "--wake-on", "start")
        changes = [lambda: (self.slurm.set(a, "FAILED"), self.slurm.set(b, "RUNNING"))]
        code, reply = self.wait(*argv, changes=changes)
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "failed", [self.name("a")], 2, {self.name("b"): ["start"]})
        owners = self.slurm.add(self.name("o"), "RUNNING", partition="owners")
        changes = [lambda: (self.slurm.requeue(owners), self.slurm.set(owners, "COMPLETED"))]
        code, reply = self.wait(
            "--task", "o", "--timeout", "2h", "--wake-on", "requeue", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "settled", [], 2, {self.name("o"): ["requeue"]})
        normal = self.slurm.add(self.name("n"), "RUNNING")  # normal never preempts: an anomaly
        changes = [lambda: self.slurm.requeue(normal)]
        code, reply = self.wait(
            "--task", "n", "--timeout", "2h", "--wake-on", "requeue", changes=changes
        )
        self.assertEqual(code, 6)
        self.assert_outcome(reply, "anomaly", [self.name("n")], 2, {self.name("n"): ["requeue"]})

    def test_max_pending_comes_before_changed_and_changed_before_timeout(self):
        self.slurm.add(self.name("a"), "PENDING")
        b = self.slurm.add(self.name("b"), "PENDING")
        argv = ("--task", "a", "--task", "b", "--max-pending", "20m", "--wake-on", "start")
        changes = [None, None, lambda: self.slurm.set(b, "RUNNING")]
        code, reply = self.wait(*argv, "--timeout", "2h", changes=changes)
        self.assertEqual(code, 0)
        # b starts at the read on a's bound: both reach the agent.
        self.assert_outcome(reply, "max_pending", [self.name("a")], 4, {self.name("b"): ["start"]})
        self.assertEqual(self.sleeps, [60, 300, 600, 300])
        c = self.slurm.add(self.name("c"), "PENDING")
        changes = [lambda: self.slurm.set(c, "RUNNING")]
        code, reply = self.wait(
            "--task", "c", "--timeout", "0:06:30", "--wake-on", "start", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "changed", [self.name("c")], 2, {self.name("c"): ["start"]})
        # 30 s before timeout_at, where timeout would apply too: changed comes first.
        self.assertEqual((reply["queried_at"], reply["wait"]["timeout_at"]), (iso(1620), iso(1650)))

    def test_a_new_job_id_or_a_newly_listed_name_is_a_baseline(self):
        job = self.slurm.add(self.name(), "PENDING")
        added = []
        changes = [
            lambda: (
                self.slurm.set(job, "CANCELLED"),
                added.append(self.slurm.add(self.name(), "RUNNING")),
            )
        ]
        code, reply = self.wait(
            "--task", "a", "--timeout", "0:06:30", "--wake-on", "start", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})
        current = reply["names"][0]["current"]
        self.assertEqual((current["job_id"], current["tasks"]["running"]), (str(added[0]), 1))
        changes = [lambda: self.slurm.add(self.name("later"), "RUNNING", "PENDING")]
        code, reply = self.wait(
            "--all", "--timeout", "0:06:30", "--wake-on", "start", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})
        self.assertEqual(
            [entry["name"] for entry in reply["names"]], sorted([self.name(), self.name("later")])
        )

    def test_only_requested_events_wake(self):
        job = self.slurm.add(self.name(), "PENDING", partition="owners")
        changes = [lambda: self.slurm.set(job, "RUNNING")]
        code, reply = self.wait(
            "--task", "a", "--timeout", "0:06:30", "--wake-on", "requeue", changes=changes
        )
        self.assertEqual(code, 0)
        self.assert_outcome(reply, "timeout", reads=2, events={})


class WaitArguments(WaitFlow):
    def test_durations_are_checked_before_any_read(self):
        cases = (
            ("--timeout", "0:00:59"),
            ("--timeout", "0m"),
            ("--timeout", "169h"),
            ("--timeout", "168:00:01"),
            ("--timeout", "2d"),
            ("--timeout", "90"),
            ("--timeout", "1h30m"),
            ("--timeout", ""),
            ("--timeout", "99999999999999h"),
            ("--timeout", "99999999999:00:00"),
            ("--interval", "0:00:59"),
            ("--interval", "30s"),
            ("--max-pending", "0:00:30"),
            ("--max-pending", "1.5h"),
            ("--max-pending", ""),
        )
        for option, value in cases:
            with self.subTest(option=option, value=value):
                given = {"--timeout": "1h", option: value}
                code, reply = self.wait(
                    "--task", "a", *(word for pair in given.items() for word in pair)
                )
                self.assertEqual((code, reply["error"]), (1, "spec_invalid"))
                self.assertTrue(
                    reply["message"].startswith(f"{option} {value!r}: use 2h, 90m or H:MM:SS")
                )
        self.assertEqual(self.slurm.calls(), [])

    def test_timeout_is_required(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["wait", "--task", "a"], modules=list(self.modules), context=self.context())
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.slurm.calls(), [])

    def test_bounds_are_inclusive_and_the_interval_has_no_upper_bound(self):
        self.slurm.add(self.name(), "COMPLETED")
        cases = (
            (("--timeout", "1m"), 60),
            (("--timeout", "168h"), 168 * 3600),
            (("--timeout", "168:00:00", "--interval", "1m", "--max-pending", "1m"), 168 * 3600),
            (("--timeout", "1h", "--interval", "1000h", "--max-pending", "1000h"), 3600),
            (
                ("--timeout", "1h", "--interval", "9" * 20 + "h", "--max-pending", "9" * 20 + "m"),
                3600,
            ),
        )
        for argv, seconds in cases:
            with self.subTest(argv=argv):
                self.now = NOW  # each wait sleeps 60 s before its read
                code, reply = self.wait("--task", "a", *argv)
                self.assertEqual(code, 0)
                self.assert_outcome(reply, "settled")
                started = reply["wait"]["started_at"]
                self.assertEqual(reply["wait"]["timeout_at"], iso(seconds))
                self.assertEqual(started, iso(0))

    def test_the_selection_is_checked_as_status_checks_it(self):
        cases = (
            ("--name", "not-a-shk-name"),
            ("--task", "a", "--since", "0"),
            ("--all", "--since", "32"),
            ("--task", "a", "--campaign", "x", "--campaign", "y", "--task", "b", "--campaign", "z"),
            ("--task", ""),
        )
        for selection in cases:
            with self.subTest(selection=selection):
                code, reply = self.wait(*selection, "--timeout", "1h")
                self.assertEqual((code, reply), self.shk("status", *selection))
                self.assertEqual((code, reply["error"]), (1, "spec_invalid"))
        self.assertEqual(self.slurm.calls(), [])
        status, waits = self.options("status"), self.options("wait")
        self.assertEqual(waits - status, {"--timeout", "--interval", "--max-pending", "--wake-on"})
        self.assertEqual(status - waits, {"--job-id", "--details"})

    def test_wake_on_takes_only_its_events_before_any_read(self):
        cases = (("stop",), ("start,requeue",), ("Start",), ("start", "--wake-on"), ())
        for values in cases:
            with self.subTest(values=values):
                out, err = io.StringIO(), io.StringIO()
                argv = ["wait", "--task", "a", "--timeout", "1h", "--wake-on", *values]
                with (
                    redirect_stdout(out),
                    redirect_stderr(err),
                    self.assertRaises(SystemExit) as caught,
                ):
                    cli.main(argv, modules=list(self.modules), context=self.context())
                self.assertEqual((caught.exception.code, out.getvalue()), (2, ""))
                self.assertIn("argument --wake-on: ", err.getvalue())
        self.assertEqual(self.slurm.calls(), [])

    def options(self, command):
        parser = cli.build_parser(list(self.modules))
        commands = next(action for action in parser._actions if action.dest == "command")
        return {
            option
            for action in commands.choices[command]._actions
            for option in action.option_strings
        }


class WaitErrors(WaitFlow):
    def test_a_malformed_read_ends_the_wait_with_its_error(self):
        broken = self.tmp / "broken"
        broken.mkdir()
        (broken / "squeue").write_text("#!/bin/sh\necho squeue: error: unreachable >&2\nexit 1\n")
        (broken / "squeue").chmod(0o755)
        self.slurm.add(self.name(), "RUNNING")

        def fail_squeue():
            os.environ["PATH"] = f"{broken}{os.pathsep}{os.environ['PATH']}"

        code, reply = self.wait("--task", "a", "--timeout", "1h", changes=[fail_squeue])
        self.assertEqual((code, reply["ok"], reply["error"]), (1, False, "malformed_read"))
        self.assertNotIn("wait", reply)
        self.assertEqual(self.sleeps, [60, 300])
        self.assertEqual(
            [call["tool"] for call in self.slurm.calls()], ["squeue", "sacct", "sacct"]
        )


class SshWait(WaitFlow):
    executor = "ssh"

    def setUp(self):
        super().setUp()
        self.fake = install_fake_ssh(self.tmp)
        self.knobs(**self.fake.env(FAKE_SSH_BANNER="none"))

    def dials(self):
        return [call[-2] for call in self.fake.calls() if "-O" not in call]

    def test_a_wait_through_the_fake_ssh(self):
        job = self.slurm.add(self.name(), "RUNNING")
        changes = [lambda: self.slurm.set(job, "COMPLETED")]
        code, reply = self.wait("--task", "a", "--timeout", "1h", changes=changes)
        self.assertEqual((code, reply["executor"]), (0, "ssh"))
        self.assert_outcome(reply, "settled", reads=2)
        self.assertEqual(self.dials(), ["sherlock-plain"] * 2)

    def test_an_unreachable_read_ends_the_wait_with_exit_4(self):
        self.slurm.add(self.name(), "RUNNING")
        changes = [lambda: os.environ.update(FAKE_SSH_MODE="disconnect")]
        code, reply = self.wait("--task", "a", "--timeout", "1h", changes=changes)
        self.assertEqual((code, reply["error"]), (4, "unavailable"))
        self.assertNotIn("wait", reply)
        self.assertEqual(self.sleeps, [60, 300])
        self.assertEqual(self.dials(), ["sherlock-plain"] * 2)


class MarloweWait(OnMarlowe, WaitFlow):
    """One Marlowe wait from a workstation: query.sh behind the site environment, over ssh."""

    executor = "ssh"
    site = "marlowe"
    modules = (slurm, wait)
    shk = WaitFlow.shk

    def setUp(self):
        super().setUp()
        self.fake = install_fake_ssh(self.tmp)
        self.knobs(**self.fake.env(FAKE_SSH_BANNER="none"))

    def test_a_marlowe_wait_settles_through_marlowe_plain(self):
        job = self.slurm.add(MARLOWE_NAME, "PENDING", partition="preempt")
        changes = [lambda: self.slurm.set(job, "RUNNING"), lambda: self.slurm.requeue(job)]
        changes += [lambda: self.slurm.set(job, "COMPLETED")]
        code, reply = self.wait("--task", "train-a", "--timeout", "1h", changes=changes)
        self.assertEqual((code, reply["executor"], reply["site"]), (0, "ssh", "marlowe"))
        self.assertEqual(list(reply)[list(reply).index("executor") + 1], "site")
        self.assert_outcome(reply, "settled", reads=4)
        self.assertEqual(reply["names"][0]["current"]["anomalies"], [])  # preempt requeues
        dials = [call[-2] for call in self.fake.calls() if "-O" not in call]
        self.assertEqual(dials, ["marlowe-plain"] * 4)
        self.assert_status_reply(code, reply, "--task", "train-a")

    def test_a_marlowe_preemption_wakes_with_requeue(self):
        job = self.slurm.add(MARLOWE_NAME, "RUNNING", partition="preempt")
        argv = ("--task", "train-a", "--timeout", "1h", "--wake-on", "requeue")
        code, reply = self.wait(*argv, changes=[lambda: self.slurm.requeue(job)])
        self.assertEqual((code, reply["site"]), (0, "marlowe"))
        self.assert_outcome(reply, "changed", [MARLOWE_NAME], 2, {MARLOWE_NAME: ["requeue"]})
        current = reply["names"][0]["current"]
        self.assertEqual((current["max_restart"], current["anomalies"]), (1, []))  # preempt
        self.assert_status_reply(code, reply, "--task", "train-a")


if __name__ == "__main__":
    unittest.main()
