"""shk cancel --job-id: array.sh and cancel-pending.sh, run for real against a fake slurmctld.

fakes/array_slurm.py models what Slurm 25.11.9 does with array records and scancel --ctld; the
cases run under dash, under bash as sh, over the fake ssh and as Marlowe. Values are synthetic.
"""

import io
import json
import os
import pwd
import shlex
import shutil
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

from fakes import SRC, install_fake_ssh, marlowe_config
from fakes.array_slurm import DENIED, NODE, TRANSPORT, UID, ArraySlurm
from test_flows import NEXT, NOW, Flow

sys.path.insert(0, str(SRC))
from sherlock_kit import cancel_pending, cli, sites, slurm

NAME = "shk.demo.train-a.0123456789"
TOKEN = "tok-1"
READ = ("scancel", "scontrol", "squeue", "sacct")  # array.sh: scancel --version first


class ArrayFlow(Flow):
    project = "demo"
    site = None  # --site

    def setUp(self):
        super().setUp()
        self.arrays = ArraySlurm(self.tmp)
        self.knobs(**self.arrays.env())

    def shk(self, *argv):
        ctx = cli.Context(
            project_dir=self.tmp,
            executor=self.executor,
            site=self.site,
            env={},
            hostname="lab-ubuntu",
            clock=lambda: NOW,
        )
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main(list(argv), modules=[slurm], context=ctx)
        return code, json.loads(out.getvalue())

    def cancel(self, indices, *extra, job="50", name=NAME, token=TOKEN):
        return self.shk(
            "cancel",
            "--job-id",
            job,
            "--expect-name",
            name,
            "--expect-token",
            token,
            "--indices",
            indices,
            "--pending",
            *extra,
        )

    def usage_error(self, *argv):
        """The message of a usage error: exit 2, text on stderr and nothing on stdout."""
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            self.assertRaises(SystemExit, msg=argv) as caught,
        ):
            cli.main(["--project-dir", str(self.tmp), *argv], modules=[slurm])
        self.assertEqual((caught.exception.code, out.getvalue()), (2, ""), argv)
        return err.getvalue().splitlines()[-1]

    def array(self, indices=None, **changes):
        chosen = list(range(10) if indices is None else indices)
        self.arrays.array("50", chosen, **{"name": NAME, "throttle": 2, **changes})

    def dispatched(self):
        """The argv of every scancel besides --version."""
        calls = [call["argv"] for call in self.arrays.calls("scancel")]
        return [argv for argv in calls if argv != ["--version"]]

    def request(self, indices, job="50", name=NAME):
        return [
            "--ctld",
            "--verbose",
            f"--user={UID}",
            f"--name={name}",
            "--state=PENDING",
            f"{job}_[{indices}]",
        ]

    def element(self, report, index):
        return next(found for found in report["elements"] if found["index"] == index)

    def settled(self, report, index):
        found = self.element(report, index)
        return found["result"], found["detail"], found["reply"], found["history"]


class Core:
    """What the remote programs take part in; mixed into every flow below."""

    cluster, version = "sherlock", "slurm 25.11.9"

    def record(self):
        return sites.site(self.site or "sherlock")

    def test_dry_run_lists_matched_skipped_and_unconfirmed_elements(self):
        self.array()
        self.arrays.do(
            "50",
            ("start", 0),
            ("start", 1),
            ("preempt", 1),
            ("start", 2),
            ("preempt_completing", 2),
            ("start", 3),
            ("finish", 3),
            ("split", 4),
            ("split_without_row", 5),
        )
        code, report = self.cancel("0-7,20", "--dry-run")
        self.assertEqual((code, report["ok"], report["action"]), (0, True, "dry_run"), report)
        self.assertEqual(
            report["plan"], {"skip": "0,2-3", "match": "1,4-7", "unconfirmed": "20"}, report
        )
        found = {
            e["index"]: (e["plan"], e["reason"], e["before"]["state"], e["before"]["history"])
            for e in report["elements"]
        }
        self.assertEqual(
            found,
            {
                0: ("skip", "running", "RUNNING", "started"),
                1: ("match", None, "PENDING", "requeued"),
                2: ("skip", "running", "COMPLETING", "requeued"),
                3: ("skip", "ended", "COMPLETED", "started"),
                4: ("match", None, "PENDING", "never_started"),
                5: ("match", None, "PENDING", "never_started"),
                6: ("match", None, "PENDING", "never_started"),
                7: ("match", None, "PENDING", "never_started"),
                20: ("unconfirmed", "no_record", None, "unknown"),
            },
        )
        shared = {self.element(report, index)["before"]["job_id_raw"] for index in (6, 7)}
        self.assertEqual(shared, {"50"})  # two indices of the one shared record
        self.assertEqual(
            self.element(report, 1)["before"],
            {
                "job_id_raw": "1001",
                "state": "PENDING",
                "restarts": 1,
                "identity": "verified",
                "history": "requeued",
                "attempts": [
                    {
                        "state": "PREEMPTED",
                        "restarts": 0,
                        "submitted_at": "2026-10-10T05:00:00Z",
                        "started_at": "2026-10-10T06:00:00Z",
                        "ended_at": "2026-10-10T07:00:00Z",
                        "nodes": NODE,
                    },
                    {
                        "state": "PENDING",
                        "restarts": 1,
                        "submitted_at": "2026-10-10T07:00:01Z",
                        "started_at": None,
                        "ended_at": None,
                        "nodes": None,
                    },
                ],
            },
        )
        self.assertEqual(set(report["elements"][0]), {"index", "plan", "reason", "before"})
        self.assertEqual(self.dispatched(), [])
        expected = {
            "job_id": "50",
            "name": NAME,
            "submission_token": TOKEN,
            "requested": "0-7,20",
            "never_started": False,
            "user": pwd.getpwuid(UID).pw_name,
            "uid": UID,
            "host": os.uname().nodename,
            "cluster": self.cluster,
            "slurm_client": self.version,
            "executor": self.executor,
            "next_check_after": NEXT,
        }
        self.assertEqual({key: report[key] for key in expected}, expected)
        # With --never-started everything that started, was requeued or is unknown is skipped.
        code, report = self.cancel("0-7,20", "--dry-run", "--never-started")
        self.assertEqual(
            (code, report["plan"]), (0, {"skip": "0-3", "match": "4-7", "unconfirmed": "20"})
        )
        self.assertEqual(self.element(report, 1)["reason"], "history_requeued")
        self.assertIs(report["never_started"], True)

    def test_mixed_states_settle_element_by_element(self):
        self.array()
        self.arrays.do(
            "50",
            ("start", 0),
            ("start", 1),
            ("preempt", 1),
            ("start", 2),
            ("finish", 2, "FAILED"),
            ("split", 3),
            ("set", 3, {"shown": {"token": "other"}}),
            ("split", 4),
        )
        code, report = self.cancel("0-6,20", "--never-started")
        self.assertEqual((code, report["action"]), (0, "dispatched"), report)
        self.assertEqual(self.dispatched(), [self.request("4-6")])
        self.assertEqual(report["dispatched"], "4-6")
        self.assertEqual(
            {e["index"]: (e["result"], e["detail"], e["history"]) for e in report["elements"]},
            {
                0: ("started", "running", "started"),
                1: ("skipped", "history_requeued", "requeued"),
                2: ("ended", "ended", "started"),
                3: ("identity_mismatch", "identity_mismatch", "unknown"),
                4: ("cancelled", None, "never_started"),
                5: ("cancelled", None, "never_started"),
                6: ("cancelled", None, "never_started"),
                20: ("unknown", "no_record", "unknown"),
            },
        )
        self.assertEqual(
            self.arrays.states("50"),
            {0: "RUNNING", 1: "PENDING", 2: "FAILED", 3: "PENDING", 4: "CANCELLED"},
        )
        self.assertEqual(self.element(report, 4)["reply"], "terminating_own_record")

    def test_an_element_that_starts_after_the_first_read_is_left_running(self):
        self.array()
        self.arrays.do("50", ("split", 4))
        self.arrays.between(
            "50",
            ("start", 3),
            ("start", 4),
            ("start", 5),
            ("finish", 5),
            ("start", 6),
            ("finish", 6),
            ("purge", 6),
        )
        code, report = self.cancel("3-8", "--never-started")
        self.assertEqual((code, report["action"]), (0, "dispatched"), report)
        self.assertEqual(self.dispatched(), [self.request("3-8")])
        running = "Job state RUNNING != filter state PENDING: Cannot signal job"
        done = "Job/step already completing or completed"
        self.assertEqual(
            {e["index"]: self.settled(report, e["index"]) for e in report["elements"]},
            {
                3: ("started", None, running, "started"),
                4: ("started", None, running, "started"),
                5: ("ended", None, done, "started"),
                6: ("ended", None, "Invalid job id specified", "started"),
                7: ("cancelled", None, "terminating_array_record", "never_started"),
                8: ("cancelled", None, "terminating_array_record", "never_started"),
            },
        )
        self.assertEqual(self.arrays.states("50"), {3: "RUNNING", 4: "RUNNING", 5: "COMPLETED"})

    def test_a_lost_reply_is_unknown_until_the_controller_shows_a_terminal_state(self):
        self.array()
        self.arrays.do("50", ("split", 4))
        self.arrays.set(reply="lost")
        self.arrays.between("50", ("start", 6))
        code, report = self.cancel("3-6", "--never-started")
        self.assertEqual((code, report["ok"], report["action"]), (5, False, "unknown"), report)
        self.assertEqual(
            {e["index"]: self.settled(report, e["index"]) for e in report["elements"]},
            {
                3: ("unknown", "vanished", None, "unknown"),
                4: ("cancelled", None, None, "never_started"),  # its own record says so
                5: ("unknown", "vanished", None, "unknown"),
                6: ("started", None, None, "started"),
            },
        )
        self.assertEqual(report["slurm_messages"], TRANSPORT.rstrip("\n"))
        self.assertEqual(report["detail"], "no confirmed result for 3,5: scancel exit 1")
        # The first read is in the reply: the caller keeps it beside a later read.
        self.assertEqual(self.element(report, 3)["before"]["history"], "never_started")
        command = shlex.join([
            "shk",
            "--project-dir",
            str(self.tmp),
            *sites.selector(self.record()),
            "--executor",
            self.executor,
            "cancel",
        ])
        self.assertEqual(
            report["next"],
            f"{command} --job-id 50 --expect-name {NAME} --expect-token {TOKEN} "
            f"--indices 3,5 --pending --dry-run (not before {NEXT})",
        )
        self.assertEqual(len(self.dispatched()), 1)  # never retried
        code, report = self.cancel("3,5", "--dry-run")
        self.assertEqual((code, report["plan"]), (0, {"unconfirmed": "3,5"}))

    def test_a_program_that_dies_after_the_dispatch_is_unknown_without_a_retry(self):
        self.array()
        self.arrays.do("50", ("split", 4))
        self.arrays.set(reply="die")
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["action"]), (5, "unknown"), report)
        self.assertEqual(report["results"], {"unknown": "3", "cancelled": "4"})
        self.assertEqual(report["detail"], "no confirmed result for 3: no reply")
        self.assertIsNone(report["slurm_messages"])
        self.assertEqual(len(self.dispatched()), 1)

    def test_the_environment_steers_no_tool(self):
        self.knobs(
            SCANCEL_STATE="RUNNING",
            SCANCEL_CTLD="0",
            SCANCEL_PARTITION="owners",
            SCANCEL_VERBOSE="3",
            SCONTROL_ALL="1",
            SLURM_CLUSTERS="other",
            SLURM_TIME_FORMAT="relative",
            SLURM_BITSTR_LEN="64",
            SQUEUE_STATES="all",
            SACCT_LOCAL="0",
            SLURM_CONF="/etc/slurm/slurm.conf",
        )
        self.array()
        self.assertEqual(self.cancel("3")[1]["results"], {"cancelled": "3"})
        site = self.record().slurm
        conf = site.conf if site else "/etc/slurm/slurm.conf"
        for call in self.arrays.calls():
            with self.subTest(tool=call["tool"], argv=call["argv"]):
                self.assertEqual(call["steering"], [])
                self.assertEqual(call["env"]["SLURM_CONF"], conf)
        read = next(call["env"] for call in self.arrays.calls("scontrol"))
        self.assertEqual(
            {key: read[key] for key in ("TZ", "LC_ALL", "SLURM_TIME_FORMAT", "SLURM_BITSTR_LEN")},
            {"TZ": "UTC", "LC_ALL": "C", "SLURM_TIME_FORMAT": "standard", "SLURM_BITSTR_LEN": "0"},
        )
        self.assertEqual(
            [call["tool"] for call in self.arrays.calls()],
            [*READ, "scancel", *READ],
        )


class Cases(Core):
    """The classification of every state and answer; under dash only."""

    def test_only_the_listed_indices_leave_the_shared_record(self):
        self.array(range(0, 300), throttle=1)
        code, report = self.cancel("3,5-7,7,6,150-152", "--never-started")
        self.assertEqual((code, report["action"]), (0, "dispatched"), report)
        self.assertEqual(self.dispatched(), [self.request("3,5-7,150-152")])
        self.assertEqual(report["requested"], "3,5-7,150-152")
        self.assertEqual(report["results"], {"cancelled": "3,5-7,150-152"})
        self.assertEqual(
            self.arrays.unsplit("50"),
            [i for i in range(300) if i not in {3, 5, 6, 7, 150, 151, 152}],
        )
        for index in (3, 5, 150):
            self.assertEqual(
                self.settled(report, index),
                ("cancelled", None, "terminating_array_record", "never_started"),
            )
        # Nothing of a cancelled unsplit index is left: its history rests on the reply.
        self.assertEqual(
            self.element(report, 3)["after"],
            {
                "job_id_raw": None,
                "state": None,
                "restarts": None,
                "identity": None,
                "history": "unknown",
                "attempts": [],
            },
        )
        self.assertIn("Terminating job 50_[3,5-7,150-152]", report["slurm_messages"])
        self.assertTrue(report["accounting_complete"])

    def test_a_sparse_list_longer_than_the_default_text_is_read_whole(self):
        self.array(range(1, 1000, 2))
        code, report = self.cancel("501,502,997-999")
        self.assertEqual(
            (code, report["results"]), (0, {"cancelled": "501,997,999", "unknown": "502,998"})
        )
        self.assertEqual(self.dispatched(), [self.request("501,997,999")])

    def test_the_reply_to_the_longest_list_is_read_whole(self):
        chosen = range(0, 2000, 2)  # 1000 indices, none adjacent
        self.array(chosen)
        code, report = self.cancel(cancel_pending.compact(chosen), "--never-started")
        self.assertEqual((code, list(report["results"])), (0, ["cancelled"]))

    def test_a_start_and_requeue_after_the_first_read_is_cancelled_but_not_never_started(self):
        self.array()
        self.arrays.between("50", ("start", 3), ("preempt", 3))
        code, report = self.cancel("3-4", "--never-started")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3-4"}), report)
        self.assertEqual(
            self.settled(report, 3), ("cancelled", None, "terminating_own_record", "requeued")
        )
        self.assertEqual(self.settled(report, 4)[3], "never_started")
        # While the epilog of the old run is not over, slurmctld matches the element as PENDING
        # too and says Terminating: its processes may still run, so it has no result yet.
        self.arrays.between("50", ("start", 5), ("preempt_completing", 5))
        code, report = self.cancel("5-6", "--never-started")
        self.assertEqual((code, report["action"]), (5, "unknown"), report)
        self.assertEqual(
            self.settled(report, 5),
            ("unknown", "not_yet_terminal", "terminating_own_record", "requeued"),
        )
        self.assertEqual(self.settled(report, 6)[0], "cancelled")

    def test_a_repeated_call_dispatches_nothing_again(self):
        self.array()
        self.arrays.do("50", ("split", 4))
        self.assertEqual(self.cancel("3-5", "--never-started")[1]["results"], {"cancelled": "3-5"})
        code, report = self.cancel("3-5", "--never-started")
        self.assertEqual((code, report["action"]), (0, "nothing_dispatched"), report)
        self.assertEqual((report["dispatched"], len(self.dispatched())), (None, 1))
        self.assertEqual(report["results"], {"unknown": "3,5", "ended": "4"})
        self.assertEqual(self.settled(report, 3), ("unknown", "no_record", None, "unknown"))
        ended = self.element(report, 4)
        self.assertEqual(
            (ended["before"]["state"], ended["history"]), ("CANCELLED", "never_started")
        )

    def test_the_last_unsplit_indices_empty_the_array_record(self):
        self.array([4, 5])
        self.assertEqual(self.cancel("5")[1]["results"], {"cancelled": "5"})
        code, report = self.cancel("4-5", "--never-started")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "4", "unknown": "5"}), report)
        self.assertEqual(self.settled(report, 4)[3], "never_started")
        # The emptied record (ArrayTaskId=4294967294) holds no index, not that one.
        code, report = self.cancel("4-5")
        self.assertEqual((code, report["results"]), (0, {"unknown": "4-5"}))
        # A whole array that plain scancel ended keeps its list and is ended, not pending.
        self.arrays.array("60", [1, 2], name=NAME)
        self.arrays.do("60", ("cancel_all",))
        code, report = self.cancel("1-2", "--never-started", job="60")
        self.assertEqual(
            (code, report["action"], report["results"]),
            (0, "nothing_dispatched", {"ended": "1-2"}),
        )
        self.assertEqual(self.element(report, 1)["history"], "never_started")

    def test_the_same_name_with_another_token_is_not_touched(self):
        self.array()
        self.arrays.array("60", range(10), name=NAME, token="tok-2")
        for argv in ((), ("--dry-run",)):
            with self.subTest(argv=argv):
                code, report = self.cancel("3-4", *argv, job="60")
                self.assertEqual(
                    (code, report["ok"], report["error"]), (3, False, "identity_mismatch"), report
                )
                self.assertIn("first difference: token", report["message"])
                self.assertEqual(report["plan"], {"skip": "3-4"})
                self.assertEqual(self.element(report, 3)["before"]["identity"], "token")
        self.assertEqual(
            self.element(self.cancel("3", job="60")[1], 3)["result"], "identity_mismatch"
        )
        cases = (
            ("name", {"name": "shk.demo.train-a.9876543210"}),
            ("token", {"token": "tok-9"}),
        )
        for field, given in cases:
            with self.subTest(field=field):
                code, report = self.cancel("3", **given)
                self.assertEqual((code, report["error"]), (3, "identity_mismatch"))
                self.assertEqual(self.element(report, 3)["before"]["identity"], field)
        self.arrays.array("70", range(10), name=NAME, uid=UID + 1)
        code, report = self.cancel("3", job="70")
        self.assertEqual((code, report["error"]), (3, "identity_mismatch"), report)
        self.assertEqual(self.element(report, 3)["before"]["identity"], "uid")
        self.assertEqual(self.dispatched(), [])
        # The token of the other array selects the other array only.
        code, report = self.cancel("3-4", job="60", token="tok-2")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3-4"}))
        self.assertEqual(len(self.arrays.unsplit("50")), 10)

    def test_free_text_never_stands_for_the_token_or_a_field(self):
        cases = (
            ("tok-2", {"workdir": f"/home/demo/a Comment={TOKEN}"}),  # two candidates
            ("", {"submit": f"sbatch --array=0-9 job.sh Comment={TOKEN}"}),  # no Comment at all
            ("tok-2", {"submit": f"sbatch --array=0-9 job.sh Comment={TOKEN}"}),
        )
        for token, shown in cases:
            with self.subTest(token=token, shown=shown):
                self.array(token=token, shown=shown)
                code, report = self.cancel("3")
                self.assertEqual((code, report["error"]), (3, "identity_mismatch"), report)
        self.array(shown={"submit": "sbatch --array=0-9 job.sh Comment=phase2"})
        self.assertEqual(self.cancel("3", "--dry-run")[1]["plan"], {"match": "3"})
        self.array(shown={"workdir": "/home/demo/a JobState=PENDING Restarts=7 UserId=x(1)"})
        self.arrays.do("50", ("start", 4))
        code, report = self.cancel("3-4", "--never-started")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3", "started": "4"}))

    def test_a_request_that_runs_late_or_never_is_unknown_while_the_element_is_pending(self):
        for reply in ("late", "never"):
            with self.subTest(reply=reply):
                self.array()
                self.arrays.set(reply=reply)
                code, report = self.cancel("3-4", "--never-started")
                self.assertEqual((code, report["action"]), (5, "unknown"), report)
                self.assertEqual(
                    self.settled(report, 3), ("unknown", "still_pending", None, "never_started")
                )
                self.assertIn(3, self.arrays.unsplit("50"))
                if reply == "late":
                    self.arrays.run_deferred()
                    self.assertNotIn(3, self.arrays.unsplit("50"))

    def test_a_failed_second_read_is_unknown_for_every_dispatched_element(self):
        self.array()
        self.arrays.do("50", ("start", 0))
        down = "slurm_load_jobs error: Socket timed out on send/recv operation\n"
        self.arrays.set(fail={"scontrol": {"from": 1, "err": down}})
        code, report = self.cancel("0,3-4", "--never-started")
        self.assertEqual((code, report["action"]), (5, "unknown"), report)
        self.assertEqual(report["results"], {"started": "0", "unknown": "3-4"})
        # The reply is kept as evidence, but alone it is no result.
        self.assertEqual(
            self.settled(report, 3),
            ("unknown", "second_read_failed", "terminating_array_record", "unknown"),
        )
        self.assertIn("the second read failed: array: Slurm controller", report["detail"])
        self.assertFalse(report["accounting_complete"])

    def test_accounting_that_fails_after_the_dispatch_leaves_the_history_unknown(self):
        self.array()
        self.arrays.set(fail={"sacct": {"from": 1, "rc": 1}})
        code, report = self.cancel("3", "--never-started")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3"}), report)
        self.assertEqual(self.element(report, 3)["history"], "unknown")
        self.assertFalse(report["accounting_complete"])

    def test_an_unknown_history_is_skipped_on_request(self):
        self.array()
        self.arrays.set(extra_rows=["50_4\x1fnot a row"])
        code, report = self.cancel("3-4", "--never-started")
        self.assertEqual((code, report["action"]), (0, "nothing_dispatched"), report)
        self.assertEqual(self.settled(report, 3), ("skipped", "history_unknown", None, "unknown"))
        self.assertEqual(self.dispatched(), [])
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3-4"}))
        self.assertEqual(self.element(report, 3)["history"], "unknown")

    def test_a_start_that_only_one_source_shows_counts(self):
        self.array()
        self.arrays.do(
            "50",
            # After a controller crash the record can say PENDING with Restarts=0 again.
            ("split", 3),
            ("set", 3, {"rows": [self.row("50_3", State="RUNNING")]}),
            ("split", 4),
            ("set", 4, {"rows": [self.row("50_4", State="CANCELLED by 1", Restarts="1")]}),
            ("split", 5),
            ("set", 5, {"rows": [self.row("50_5", State="CANCELLED by 1", NodeList=NODE)]}),
            # slurmdbd is behind: only the record tells that the element ran.
            ("start", 7),
            ("finish", 7, "CANCELLED"),
            ("set", 7, {"rows": []}),
        )
        code, report = self.cancel("3-7", "--never-started")
        self.assertEqual(
            (code, report["results"]), (0, {"skipped": "3-5", "cancelled": "6", "ended": "7"})
        )
        self.assertEqual(
            [self.element(report, index)["history"] for index in (3, 4, 5, 6, 7)],
            ["started", "requeued", "started", "never_started", "started"],
        )

    def test_a_held_requeue_is_not_dispatched(self):
        # Their base state is PENDING: the controller would cancel them.
        self.array()
        for index, state in ((3, "REQUEUE_HOLD"), (4, "SPECIAL_EXIT")):
            self.arrays.do("50", ("split", index), ("set", index, {"state": state, "restarts": 1}))
        code, report = self.cancel("3-5")
        self.assertEqual((code, report["results"]), (0, {"skipped": "3-4", "cancelled": "5"}))
        self.assertEqual(self.settled(report, 3)[:2], ("skipped", "not_pending"))
        self.assertEqual(self.dispatched(), [self.request("5")])
        # In such a state after the request it did not start to run, and may start again.
        self.arrays.set(reply="lost")
        self.arrays.between(
            "50", ("split", 6), ("set", 6, {"state": "SPECIAL_EXIT", "base": "FAILED"})
        )
        code, report = self.cancel("6")
        self.assertEqual((code, self.settled(report, 6)[:2]), (5, ("unknown", "not_pending")))

    def test_an_identity_that_changes_after_the_first_read(self):
        # The controller has no filter for the Comment: it cancels 3 all the same.
        self.array()
        self.arrays.between("50", ("split", 3), ("set", 3, {"shown": {"token": "other"}}))
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["results"]), (5, {"unknown": "3", "cancelled": "4"}))
        self.assertEqual(
            self.settled(report, 3)[:3], ("unknown", "identity_mismatch", "terminating_own_record")
        )
        # It declines an element whose state changed too, so that one was left alone.
        self.arrays.between("50", ("start", 5), ("set", 5, {"shown": {"name": "other"}}))
        code, report = self.cancel("5")
        self.assertEqual((code, report["results"]), (0, {"identity_mismatch": "5"}), report)
        self.assertEqual(self.element(report, 5)["detail"], "name")

    def test_the_history_is_the_worse_of_the_two_reads(self):
        self.array()
        self.arrays.do("50", ("split", 5), ("set", 5, {"rows": ["50_5\x1fnot a row"]}))
        self.arrays.between("50", ("set", 5, {"rows": [self.row("50_5")]}))
        code, report = self.cancel("5")  # only the first read is incomplete
        self.assertEqual((code, report["results"]), (0, {"cancelled": "5"}), report)
        found = self.element(report, 5)
        self.assertEqual(
            (found["after"]["history"], found["history"]), ("never_started", "unknown")
        )
        self.assertFalse(report["accounting_complete"])
        self.arrays.do(
            "50",
            ("split", 3),
            ("set", 3, {"rows": [self.row("50_3", State="RUNNING", NodeList=NODE)]}),
            ("split", 4),
            ("set", 4, {"rows": [self.row("50_4", Restarts="1")]}),
        )
        self.arrays.set(fail={"sacct": {"from": 3, "rc": 1}})  # only the second read has no row
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["results"]), (0, {"cancelled": "3-4"}), report)
        self.assertEqual(
            [self.element(report, index)["history"] for index in (3, 4)], ["started", "requeued"]
        )

    def test_an_element_that_the_controller_dropped_rests_on_accounting(self):
        self.array()
        again = ("start", 4), ("preempt", 4), ("start", 4), ("finish", 4), ("purge", 4)
        self.arrays.do("50", ("split", 3), *again)
        self.assertEqual(self.cancel("3")[1]["results"], {"cancelled": "3"})
        self.arrays.do("50", ("purge", 3))
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["results"]), (0, {"ended": "3-4"}), report)
        self.assertEqual(
            [self.element(report, index)["before"]["state"] for index in (3, 4)],
            ["CANCELLED", "COMPLETED"],  # the last row of 4 counts, not its PREEMPTED one
        )

    def test_an_array_that_the_controller_dropped_is_refused_with_its_accounting(self):
        self.array([3, 4])
        self.arrays.do("50", ("split", 4))
        self.assertEqual(self.cancel("3-4")[1]["results"], {"cancelled": "3-4"})
        self.arrays.do("50", ("purge", 4), ("purge_record",))
        for argv in ((), ("--dry-run",)):
            with self.subTest(argv=argv):
                code, report = self.cancel("3-4", *argv)
                self.assertEqual((code, report["error"]), (3, "no_controller_record"), report)
                self.assertEqual(report["plan"], {"unconfirmed": "3", "skip": "4"})
                self.assertTrue(report["accounting_complete"])
                self.assertEqual(self.element(report, 3)["before"]["attempts"], [])
                state = [row["state"] for row in self.element(report, 4)["before"]["attempts"]]
                self.assertEqual(state, [f"CANCELLED by {UID}"])
        # Without accounting 4 reads like 3: only accounting_complete tells them apart.
        for fail in ({"rc": 1}, {"rc": 0}):
            self.arrays.set(fail={"sacct": fail})
            report = self.cancel("3-4", "--dry-run")[1]
            self.assertEqual(
                (report["plan"], report["accounting_complete"]), ({"unconfirmed": "3-4"}, False)
            )
        self.assertEqual(len(self.dispatched()), 1)

    def test_a_success_line_that_accounting_contradicts_confirms_nothing(self):
        # After a controller crash the list can hold an index that accounting shows running.
        self.array()
        self.arrays.set(extra_rows=[self.row("50_3", State="RUNNING", NodeList=NODE)])
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["results"]), (5, {"unknown": "3", "cancelled": "4"}))
        self.assertEqual(
            self.settled(report, 3), ("unknown", "vanished", "terminating_array_record", "started")
        )

    def row(self, job, **changes):
        return {
            "JobID": job,
            "Cluster": self.cluster,
            "State": "PENDING",
            "Restarts": "0",
            "Submit": "2026-10-10T05:00:00",
            "Start": "Unknown",
            "End": "Unknown",
            "NodeList": "None assigned",
            "UID": str(UID),
            **changes,
        }

    def test_the_time_of_a_cancellation_is_no_start(self):
        # Slurm also prints a Start for an element that was cancelled before it started.
        self.array()
        self.arrays.do("50", ("split", 3))
        self.assertEqual(self.cancel("3")[1]["results"], {"cancelled": "3"})
        state = self.arrays.load()
        rows = state["arrays"]["50"]["elements"]["3"]["rows"]
        rows[0].update(Start="2026-10-10T08:00:00")
        self.arrays.save(state)
        report = self.cancel("3", "--dry-run")[1]
        self.assertEqual(self.element(report, 3)["before"]["history"], "never_started")

    def test_an_element_that_another_own_job_depends_on_is_skipped(self):
        # Cancelled out of the shared record, 50_3 would lift afterok:50_3 and release job 80.
        self.array()
        self.arrays.set(
            dependencies=[
                ["80", "afterok:50_3(unfulfilled),afterany:50_4(unfulfilled)"],
                ["81_1", "after:500_5(unfulfilled)?after:50_6+5(unfulfilled)"],
                ["82", "afterok:50_*(unfulfilled)"],
                ["83_5", "afterany:50_*(unfulfilled),aftercorr:500_*(unfulfilled)"],
                ["84_8", "aftercorr:500_*(unfulfilled),aftercorr:50_*(unfulfilled)"],
                ["85_6", "afterok:50_6(unfulfilled),aftercorr:50_*(unfulfilled)"],
                ["50_1", "(null)"],
            ]
        )
        code, report = self.cancel("3-9", "--never-started")
        self.assertEqual(
            (code, report["results"]), (0, {"skipped": "3-4,6,8", "cancelled": "5,7,9"})
        )
        self.assertEqual(
            report["dependents"],
            {"3": ["80"], "4": ["80"], "6": ["81_1", "85_6"], "8": ["84_8"]},
        )
        self.assertEqual(self.settled(report, 3), ("skipped", "dependents", None, "never_started"))
        self.assertEqual(self.dispatched(), [self.request("5,7,9")])

    def test_what_slurm_cannot_be_held_to_is_refused_before_the_dispatch(self):
        plain = "JobId=90 JobName=x UserId=demo(1) JobState=PENDING Command=x"
        cases = (
            ("unsupported_slurm", {"version": "slurm 24.11.6"}, {}),
            ("unsupported_slurm", {"version": "slurm 25.05.1"}, {}),
            ("unsupported_slurm", {"version": "slurm 26.05.0"}, {}),
            ("unsupported_slurm", {"version": "slurm 25.11"}, {}),
            ("unsupported_slurm", {"version": ""}, {}),
            ("cluster_unverified", {"cluster": "elsewhere"}, {}),
            ("cluster_unverified", {"fail": {"sacct": {"rc": 1}}}, {}),
            ("cluster_unverified", {"fail": {"sacct": {"rc": 0}}}, {}),
            ("not_an_array", {"plain": {"90": plain}}, {"job": "90"}),
        )
        for error, change, given in cases:
            with self.subTest(error=error, change=change):
                self.arrays = ArraySlurm(self.tmp)
                self.array()
                self.arrays.set(**change)
                for argv in ((), ("--dry-run",)):
                    code, report = self.cancel("3", *argv, **given)
                    self.assertEqual((code, report["error"]), (3, error), report)
                self.assertEqual((self.dispatched(), len(self.arrays.unsplit("50"))), ([], 10))
        # The own id of a split element names the element, never the array.
        self.array()
        self.arrays.do("50", ("split", 3))
        code, report = self.cancel("3", job="1000")
        self.assertEqual((code, report["error"]), (3, "not_an_array"), report)
        self.assertIn("an element of array 50", report["message"])

    def test_a_read_that_failed_is_no_verdict_and_dispatches_nothing(self):
        cases = (
            {"scontrol": {"err": "Unable to contact slurm controller (connect failure)\n"}},
            {"scontrol": {"err": "some other error\n"}},
            {"squeue": {"rc": 1}},
        )
        for fail in cases:
            with self.subTest(fail=fail):
                self.array()
                self.arrays.set(fail=fail)
                code, report = self.cancel("3")
                self.assertEqual((code, report["error"]), (1, "malformed_read"), report)
                self.assertEqual(self.dispatched(), [])

    def test_a_list_that_cannot_be_read_is_unconfirmed(self):
        self.array(expression="0-3,7,...")
        code, report = self.cancel("3")
        self.assertEqual((code, report["results"]), (0, {"unknown": "3"}), report)
        self.assertEqual(self.element(report, 3)["reason"], "unreadable_record")
        self.assertEqual(self.dispatched(), [])

    def test_a_reply_that_names_no_index_confirms_none(self):
        self.array()
        self.arrays.between("50", ("split", 4))
        self.arrays.set(
            lines=["scancel: Terminating job 50", "scancel: Terminating job 51_[3]", "scancel: x"]
        )
        code, report = self.cancel("3-4", "--never-started")
        self.assertEqual(code, 5, report)
        self.assertEqual(self.settled(report, 3), ("unknown", "vanished", None, "unknown"))
        self.assertEqual(self.settled(report, 4)[0], "cancelled")  # its own record says so

    def test_an_explicit_refusal_leaves_a_pending_element_not_an_unknown_one(self):
        self.array()
        self.arrays.set(reply="denied")
        code, report = self.cancel("3-4")
        self.assertEqual((code, report["action"]), (0, "dispatched"), report)
        self.assertEqual(self.settled(report, 3), ("pending", DENIED, DENIED, "never_started"))

    def test_offline_refusals_make_no_remote_call(self):
        for indices in (
            "",
            "3-",
            "-3",
            "a",
            "3,",
            "5-3",
            "3:2",
            "0-999,1000",
            "1,5-3",
            "0-9%2",
            "[3]",
            "3 4",
        ):
            with self.subTest(indices=indices):
                code, report = self.cancel(f"{indices}" if indices[:1] != "-" else f"={indices}")
                self.assertEqual((code, report["error"]), (1, "spec_invalid"), report)
        for job in ("50_3", "0", "", "50,51", "067108863", "67108864", "x", "50_[3]"):
            with self.subTest(job=job):
                self.assertEqual(self.cancel("3", job=job)[1]["error"], "spec_invalid")
        self.assertEqual(self.cancel("3", name="")[1]["error"], "spec_invalid")
        self.assertEqual(self.cancel("3", token="bad|token")[1]["error"], "spec_invalid")
        self.assertEqual(self.arrays.calls(), [])

    def test_the_two_forms_of_cancel_share_no_option(self):
        # An ignored --indices or --dry-run would cancel every live job of the name.
        self.array()
        required = {
            "--expect-name": [NAME],
            "--expect-token": [TOKEN],
            "--indices": ["3"],
            "--pending": [],
        }
        options = {**required, "--never-started": [], "--dry-run": []}
        for selector in (["--name", NAME], ["--task", "t"], ["--task", "t", "--campaign", "c"]):
            for option, value in options.items():
                for given in (value, [""]) if value else (value,):
                    with self.subTest(selector=selector, option=option, value=given):
                        self.assertEqual(
                            self.usage_error("cancel", *selector, option, *given),
                            f"shk cancel: error: {option}: only with --job-id",
                        )
        every = [word for option, value in options.items() for word in (option, *value)]
        self.assertEqual(
            self.usage_error("cancel", "--name", NAME, *every),
            f"shk cancel: error: {', '.join(options)}: only with --job-id",
        )
        for left in required:
            given = [
                w for option, value in options.items() if option != left for w in (option, *value)
            ]
            with self.subTest(missing=left):
                self.assertEqual(
                    self.usage_error("cancel", "--job-id", "50", *given),
                    f"shk cancel: error: --job-id also requires {left}",
                )
        self.assertEqual(
            self.usage_error("cancel", "--job-id", "50"),
            f"shk cancel: error: --job-id also requires {', '.join(required)}",
        )
        for campaign in ("c", "default", ""):
            with self.subTest(campaign=campaign):
                self.assertEqual(
                    self.usage_error("cancel", "--job-id", "50", *every, "--campaign", campaign),
                    "shk cancel: error: --campaign: only with --task",
                )
        for other in ("--name", "--task"):
            with self.subTest(other=other):
                message = self.usage_error("cancel", "--job-id", "50", *every, other, NAME)
                self.assertIn("not allowed with argument", message)
        self.assertIn("--task --name --job-id is required", self.usage_error("cancel", *every))
        self.assertEqual(self.arrays.calls(), [])


class Dash(Cases, ArrayFlow):
    """The remote programs run under /bin/sh (dash here)."""


class BashAsSh(Core, ArrayFlow):
    """Sherlock's sh is bash in POSIX mode."""

    def setUp(self):
        super().setUp()
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("needs bash")
        shim = self.tmp / "bash-as-sh"
        shim.mkdir()
        (shim / "sh").symlink_to(bash)
        self.knobs(PATH=f"{shim}{os.pathsep}{os.environ['PATH']}")


class OverSsh(Core, ArrayFlow):
    """The same over the fake ssh, which runs the remote command on this machine."""

    executor = "ssh"

    def setUp(self):
        super().setUp()
        self.knobs(**install_fake_ssh(self.tmp).env())


class OnMarlowe(Core, ArrayFlow):
    """A Marlowe configuration: the client environment, cluster slurm and Slurm 25.05.2."""

    site = "marlowe"
    cluster, version = "slurm", "slurm 25.05.2"

    def config(self, **_extra):
        marlowe_config(self.tmp)

    def setUp(self):
        super().setUp()
        self.arrays.set(cluster=self.cluster, version=self.version)

    def test_the_last_index_left_by_a_split_keeps_the_array_id_in_25_05(self):
        self.array([8, 9], throttle=None)
        self.arrays.do(
            "50", ("start", 8), ("split", 9), ("set", 9, {"job_id": "50"}), ("purge_record",)
        )
        code, report = self.cancel("8-9", "--never-started")
        self.assertEqual((code, report["results"]), (0, {"started": "8", "cancelled": "9"}), report)
        self.assertEqual(
            self.settled(report, 9), ("cancelled", None, "terminating_own_record", "never_started")
        )

    def test_the_reply_names_the_site(self):
        self.array()
        for argv in ((), ("--dry-run",)):
            report = self.cancel("3", *argv)[1]
            keys = list(report)
            self.assertEqual(keys[keys.index("executor") + 1], "site", report)
            self.assertEqual(report["site"], "marlowe")


class Lists(unittest.TestCase):
    def test_the_array_task_id_text_of_scontrol(self):
        cases = (
            ("7", {7}),
            ("2-4", {2, 3, 4}),
            ("2-4,9%2", {2, 3, 4, 9}),
            ("0-15:3%2", {0, 3, 6, 9, 12, 15}),
            ("4294967294", set()),
            ("0-3,7,...", None),
            ("0-3,7,...%2", None),
            ("", None),
            ("3-x", None),
            ("0-9:0", None),
            ("1-4294967294", None),
        )
        for text, indices in cases:
            with self.subTest(text=text):
                self.assertEqual(
                    cancel_pending._expand(text), None if indices is None else frozenset(indices)
                )

    def test_a_compact_list_reads_back(self):
        for indices in ([0], list(range(1000)), [3, 5, 6, 7, 9], list(range(1, 1000, 2))):
            text = cancel_pending.compact(reversed(indices))
            self.assertEqual(cancel_pending._requested(text), indices)


if __name__ == "__main__":
    unittest.main()
