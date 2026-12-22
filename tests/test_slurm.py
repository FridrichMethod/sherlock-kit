"""Row parsing and per-name resolution: pure functions over squeue and sacct text."""

import sys
import unittest

from fakes import SRC

sys.path.insert(0, str(SRC))
from sherlock_kit import slurm
from sherlock_kit.errors import ShkError

N = "shk.demo.train-a.0123456789"
READ = (
    "\n".join([
        "banner from a login shell",
        "SHK_USER demo",
        "SHK_HOST sh02-ln04.stanford.edu",
        "SHK_Q|1|PENDING|normal|n",
        "SHK_A|x",
        "SHK_S|n|2",
        'SHK_SPEC|n|7|{"resources":{"array":{"count":4,"throttle":null}}}',
        "SHK_SPEC|m|8|{truncated",
        'SHK_SPEC|s|9|{"resources":{"array":null}}',
        "SHK_O|owners|row",
        "SHK_RC squeue 0",
        "SHK_RC sacct 0",
        "SHK_END",
    ])
    + "\n"
)


def q(job, state="PENDING", partition="normal", name=N, submitted="2026-10-10T12:00:00"):
    return f"{job}|{state}|{partition}|{submitted}|{name}"


def a(
    job,
    state="COMPLETED",
    restart=0,
    elapsed=60,
    cpus=2,
    tres="cpu=2,mem=4G,node=1",
    exit_code="0:0",
    partition="normal",
    name=N,
    submitted="2026-10-10T12:00:00",
):
    return (
        f"{job}|{state}|{partition}|{elapsed}|{cpus}|{tres}|{submitted}|{restart}"
        f"|{exit_code}|{name}"
    )


def resolve(queue=(), acct=(), spec_files=0, spec=None):
    rows = slurm.parse_rows(list(queue), list(acct), lambda _name: True)
    newest = slurm.SpecFile(*spec) if spec else None
    return slurm.resolve_name(rows.by_name.get(N, []), spec_files, newest, rows.malformed[N])


def current(*args, **kwargs):
    return resolve(*args, **kwargs)["current"]


class ParsingTests(unittest.TestCase):
    def test_job_id_grammar(self):
        self.assertEqual(slurm.job_id("123"), (123, None, None))
        self.assertEqual(slurm.job_id("123_7"), (123, 7, None))
        self.assertEqual(slurm.job_id("123_[2-3%2]"), (123, None, [2, 3]))
        self.assertEqual(slurm.job_id("123_[0,2-4,9,2%2]"), (123, None, [0, 2, 3, 4, 9]))
        for text in (
            "0",
            "",
            "123.batch",
            "123_2.0",
            "123_",
            "123_[]",
            "123_[1-]",
            "123_[a]",
            "x123",
            "123_[1,,2]",
            " 123",
            "123+0",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                slurm.job_id(text)

    def test_gpus_from_tres(self):
        cases = {
            "": 0,
            "N/A": 0,
            "cpu=4,mem=32G,node=1": 0,
            "cpu=4,gres/gpu=2": 2,
            "gres/gpu:h100=1": 1,
            "gres/gpu:a100=1,gres/gpu:h100=2": 3,
            "cpu=4,gres/gpu=2,gres/gpu:h100=2": 2,
            "gres/gpu=3,gres/gpu:h100=1": 3,
        }  # untyped GPUs beside typed ones: the total wins
        self.assertEqual({tres: slurm.gpus(tres) for tres in cases}, cases)
        for bad in ("gres/gpu=x", "gres/gpu:h100=", "gres/gpu=-1", "gres/gpu"):
            with self.subTest(tres=bad), self.assertRaises(ValueError):
                slurm.gpus(bad)

    def test_read_is_complete_only_with_end_and_every_tool(self):
        read = slurm.parse_read(READ, ("squeue", "sacct"))
        self.assertEqual((read.user, read.host), ("demo", "sh02-ln04.stanford.edu"))
        self.assertEqual((read.queue, read.acct), (["1|PENDING|normal|n"], ["x"]))
        self.assertEqual((read.occupancy, read.spec_files), ({"owners": ["row"]}, {"n": 2}))
        self.assertEqual(
            read.specs,
            {"n": slurm.SpecFile(7, 4), "m": slurm.SpecFile(8, None), "s": slurm.SpecFile(9, 1)},
        )
        broken = (
            (READ.replace("SHK_END\n", ""), ("squeue",)),
            (READ.replace("sacct 0", "sacct 1"), ("sacct",)),
            (READ, ("occupancy",)),
            ("SHK_RC squeue 0\nSHK_RC sacct 0\n", ("squeue",)),
        )
        for text, tools in broken:
            with self.subTest(tools=tools), self.assertRaises(ShkError) as caught:
                slurm.parse_read(text, tools)
            self.assertEqual((caught.exception.code, caught.exception.token), (1, "malformed_read"))
            self.assertEqual(
                caught.exception.hint,
                "retry once after 60 s; shk doctor --remote checks the remote tools",
            )

    def test_spec_file_keeps_the_partitions_of_a_set_only(self):
        specs = {
            "set": '{"resources":{"array":null,"partitions":["gpu","bioe"]}}',
            "single": '{"resources":{"array":null,"partition":"gpu"}}',
            "text": '{"resources":{"array":null,"partitions":"gpu,bioe"}}',
            "numbers": '{"resources":{"array":null,"partitions":[1,2]}}',
            "broken": '{"resources":{"partitions":["gpu",',
            "foreign": '{"resources":[]}',
        }
        lines = [f"SHK_SPEC|{name}|7|{text}" for name, text in specs.items()]
        read = slurm.parse_read("\n".join([*lines, "SHK_END"]) + "\n", ())
        self.assertEqual(
            read.specs,
            {
                "set": slurm.SpecFile(7, 1, ("gpu", "bioe")),
                "single": slurm.SpecFile(7, 1),
                "text": slurm.SpecFile(7, 1),
                "numbers": slurm.SpecFile(7, 1),
                "broken": slurm.SpecFile(7, None),
                "foreign": slurm.SpecFile(7, None),
            },
        )
        self.assertEqual(slurm.SpecFile(7, 1).partitions, ())

    def test_a_row_shows_a_start_by_alloc_cpus_or_a_running_queue_state(self):
        def ran(queue=(), acct=()):
            rows = slurm.parse_rows(list(queue), list(acct), lambda _name: True)
            return [row.ran for row in rows.by_name[N]]

        self.assertEqual(
            ran(acct=[a("1", cpus=2), a("2", "PENDING", elapsed=0, cpus=0)]), [True, False]
        )
        # AllocCPUS decides, not the elapsed time; a pending row never shows a start.
        self.assertEqual(
            ran(
                acct=[
                    a("6", "RUNNING", elapsed=0, cpus=2),
                    a("7", "CANCELLED", elapsed=60, cpus=0),
                    a("8", "PENDING", elapsed=0, cpus=2),
                ]
            ),
            [True, False, False],
        )
        self.assertEqual(ran(acct=[a("3_[0-1]", "RUNNING", cpus=2)]), [False])  # an aggregate
        states = ("RUNNING", "COMPLETING", "PENDING", "COMPLETED", "CANCELLED")
        self.assertEqual(
            ran([q("4", state) for state in states]), [True, True, False, False, False]
        )
        self.assertEqual(ran([q("5_[1-2]", "RUNNING")]), [False])

    def test_rows_attribution_and_filter(self):
        rows = slurm.parse_rows(
            [q("5", name="odd|name"), "short"],
            [a("x1"), a("1", name="other"), a("2")],
            lambda n: n != "other",
        )
        self.assertEqual(sorted(rows.by_name), ["odd|name", N])
        self.assertEqual(
            ([r.base for r in rows.by_name[N]], rows.by_name["odd|name"][0].state), ([2], "PENDING")
        )
        self.assertEqual((rows.malformed[N], rows.malformed[None]), (1, 1))
        rows = slurm.parse_rows(
            [],
            [a("8", name="shk.foo-bar.t.0123456789"), a("9", name="shk.foo.t.1")],
            lambda name: name.startswith("shk.foo."),
        )
        self.assertEqual(list(rows.by_name), ["shk.foo.t.1"])

    def test_occupancy_fixed_width_rows(self):
        def row(user, state, tres):
            return f"{user:<64}{state:<24}{tres:<128}"

        users, totals = slurm.occupancy_summary([
            row("alice", "RUNNING", "cpu=4,gres/gpu=2,gres/gpu:h100=2"),
            row("alice", "PENDING", ""),
            row("bob", "RUNNING", "cpu=8,gres/gpu:h100=1"),
            row("bob", "COMPLETING", "gres/gpu=1"),
            row("carol", "SUSPENDED", "cpu=1,gres/gpu=4"),
            row("dave", "PENDING", "N/A"),
        ])
        self.assertEqual(
            users,
            {
                "alice": {"running_jobs": 1, "running_gpus": 2, "pending_jobs": 1},
                "bob": {"running_jobs": 2, "running_gpus": 2, "pending_jobs": 0},
                "dave": {"running_jobs": 0, "running_gpus": 0, "pending_jobs": 1},
            },
        )
        self.assertEqual(totals, {"running_jobs": 3, "running_gpus": 4, "pending_jobs": 2})
        with self.assertRaises(ShkError) as caught:
            slurm.occupancy_summary([row("erin", "RUNNING", "gres/gpu=x")])
        self.assertEqual(caught.exception.token, "malformed_read")


class ResolveTests(unittest.TestCase):
    def test_new_stale_and_single_job_states(self):
        self.assertEqual(
            resolve(), {"state": "new", "current": None, "history": [], "spec_files": 0}
        )
        self.assertEqual(resolve(spec_files=2)["state"], "stale")
        live = resolve([q("100", "PENDING")])
        tasks = live["current"]["tasks"]
        self.assertEqual(
            (live["state"], live["current"]["job_id"], tasks["pending"]), ("live", "100", 1)
        )
        self.assertIsNone(live["current"]["array"])
        done = current([q("100", "COMPLETED")], [a("100")])
        self.assertEqual(
            (done["tasks"]["completed"], done["exit_codes"], done["anomalies"]), (1, {"0:0": 1}, [])
        )
        self.assertEqual(
            (done["max_restart"], done["cost"]),
            (0, {"cpu_seconds": 120, "gpu_seconds": 0, "final": True}),
        )
        failed = resolve(acct=[a("100", "FAILED", exit_code="1:0")])
        self.assertEqual((failed["state"], failed["current"]["tasks"]["failed"]), ("failed", 1))
        self.assertEqual(failed["current"]["exit_codes"], {"1:0": 1})
        cancelled = resolve(acct=[a("100", "CANCELLED by 123", elapsed=0)])
        self.assertEqual(cancelled["state"], "failed")
        self.assertEqual(resolve(acct=[a("100", "RUNNING")])["state"], "live")
        squeue_wins = current([q("100", "RUNNING")], [a("100", "PENDING", elapsed=0)])
        self.assertEqual(squeue_wins["tasks"]["running"], 1)
        self.assertEqual(current(acct=[a("100"), a("100")])["cost"]["cpu_seconds"], 120)

    def test_every_slurm_state_resolves_from_a_single_row(self):
        table = {  # (name state, task kind): Slurm states
            ("done", "completed"): ("COMPLETED",),
            ("failed", "failed"): (
                "FAILED",
                "CANCELLED",
                "TIMEOUT",
                "NODE_FAIL",
                "OUT_OF_MEMORY",
                "BOOT_FAIL",
                "DEADLINE",
                "PREEMPTED",
                "REVOKED",
            ),
            ("live", "running"): (
                "RUNNING",
                "COMPLETING",
                "SUSPENDED",
                "CONFIGURING",
                "STAGE_OUT",
                "SIGNALING",
                "RESIZING",
                "STOPPED",
            ),
            # Pending, requeued and unknown states are not running yet: the name stays owned.
            ("live", "pending"): (
                "PENDING",
                "REQUEUE_HOLD",
                "REQUEUE_FED",
                "SPECIAL_EXIT",
                "RESV_DEL_HOLD",
                "NOT_A_SLURM_STATE",
            ),
        }
        for (expected, kind), states in table.items():
            for state in states:
                for source, rows in (
                    ("squeue", {"queue": [q("100", state)]}),
                    ("sacct", {"acct": [a("100", state)]}),
                ):
                    with self.subTest(state=state, source=source):
                        result = resolve(**rows)
                        tasks = result["current"]["tasks"]
                        self.assertEqual(
                            (result["state"], tasks[kind], tasks["by_state"]),
                            (expected, 1, {state: 1}),
                        )

    def test_a_requeued_row_is_pending_in_squeue_and_an_ended_attempt_in_accounting(self):
        row = a("100", "REQUEUED")
        for queue, state, kind in (
            ([q("100", "REQUEUED")], "live", "pending"),
            ([], "failed", "failed"),
        ):
            with self.subTest(queue=queue):
                result = resolve(queue, [row])
                tasks = result["current"]["tasks"]
                self.assertEqual(
                    (result["state"], tasks[kind], tasks["by_state"]), (state, 1, {"REQUEUED": 1})
                )
                self.assertEqual(result["current"]["cost"]["final"], state == "failed")
        array = resolve(acct=[a("300_0"), a("300_1"), a("300_2", "REQUEUED")])
        self.assertEqual((array["state"], array["current"]["tasks"]["failed"]), ("failed", 1))

    def test_newest_job_is_current_and_older_jobs_are_history(self):
        result = resolve(acct=[a("100", "FAILED", exit_code="1:0"), a("200")])
        self.assertEqual((result["state"], result["current"]["job_id"]), ("done", "200"))
        history = [{"job_id": "100", "state": "failed", "submitted": "2026-10-10T12:00:00Z"}]
        self.assertEqual(result["history"], history)
        older_live = resolve([q("100", "RUNNING")], [a("100", "RUNNING"), a("200", "FAILED")])
        self.assertEqual((older_live["state"], older_live["current"]["job_id"]), ("live", "200"))
        self.assertEqual(older_live["current"]["anomalies"], [])
        both = resolve([q("100", "RUNNING"), q("200", "PENDING")])
        self.assertEqual(
            (both["state"], both["current"]["anomalies"]), ("live", ["duplicate_live"])
        )

    def test_the_newest_submission_is_current_after_the_job_id_counter_wraps(self):
        old = a("67043327", "FAILED", exit_code="1:0")
        rerun = a("5", submitted="2026-10-11T12:00:00")
        result = resolve(acct=[rerun, old])
        self.assertEqual((result["state"], result["current"]["job_id"]), ("done", "5"))
        self.assertEqual([job["job_id"] for job in result["history"]], ["67043327"])
        # Accounting has no row of it yet.
        queued = resolve([q("5", submitted="2026-10-11T12:00:00")], [old])
        self.assertEqual((queued["state"], queued["current"]["job_id"]), ("live", "5"))

    def test_squeue_gives_the_submission_time_of_a_job_that_accounting_does_not_list(self):
        first, second, third = (f"2026-10-{day}T12:00:00" for day in (10, 11, 12))
        done = a("100", submitted=first)
        held = q("67043327", "CANCELLED", submitted=first)  # a windowed sacct never lists it
        for case, queue, acct, expected in (
            (
                "rerun cancelled while held",
                [q("200", "CANCELLED", submitted=second)],
                [done],
                ("failed", "200"),
            ),
            (
                "rerun of a job cancelled while held, after the job ids wrapped",
                [held, q("5", "RUNNING", submitted=second)],
                [a("5", "RUNNING", submitted=second)],
                ("live", "5"),
            ),
            ("neither is listed", [held, q("5", submitted=second)], [], ("live", "5")),
            (
                "ended before accounting lists it",
                [q("200", "COMPLETED", submitted=second)],
                [done],
                ("done", "200"),
            ),
            (
                "a requeue is no new submission",
                [q("100", submitted=third)],
                [a("100", "PREEMPTED", submitted=first), a("200", submitted=second)],
                ("live", "200"),
            ),
            (
                "nor is that of one array element",
                [q("100_0", submitted=first), q("100_1", "REQUEUE_HOLD", submitted=third)],
                [a("200", submitted=second)],
                ("live", "200"),
            ),
            (
                "accounting does not know the time",
                [q("100", "COMPLETED", submitted=second)],
                [a("100", submitted="Unknown"), a("200", submitted=first)],
                ("done", "100"),
            ),
        ):
            with self.subTest(case=case):
                result = resolve(queue, acct)
                self.assertEqual((result["state"], result["current"]["job_id"]), expected)
                self.assertEqual(result["history"][0]["submitted"], f"{first}Z")
        unknown = resolve([q("200", submitted="N/A")], [a("100", submitted="")])
        self.assertEqual(unknown["current"]["job_id"], "200")
        self.assertIsNone(unknown["history"][0]["submitted"])

    def test_arrays_throttle_aggregates_and_counts(self):
        live = current(
            [q("300_1", "RUNNING"), q("300_[2-3%2]", "PENDING")],
            [a("300_0"), a("300_1", "RUNNING")],
            spec=(300, 4),
        )
        tasks = live["tasks"]
        keys = ("count", "completed", "failed", "running", "pending", "missing")
        self.assertEqual([tasks[key] for key in keys], [4, 1, 0, 1, 2, 0])
        self.assertEqual(live["array"], {"count": 4, "count_known": True})
        self.assertEqual(tasks["by_state"], {"COMPLETED": 1, "PENDING": 2, "RUNNING": 1})
        self.assertFalse(live["cost"]["final"])
        inferred = resolve(acct=[a(f"300_{i}") for i in range(3)])
        self.assertEqual(
            (inferred["state"], inferred["current"]["array"]),
            ("done", {"count": 3, "count_known": False}),
        )
        short = resolve(acct=[a(f"300_{i}") for i in range(3)], spec=(300, 4))
        self.assertEqual((short["state"], short["current"]["tasks"]["missing"]), ("failed", 1))
        other_spec = current(acct=[a("300_0"), a("300_1")], spec=(299, 4))
        self.assertEqual(other_spec["array"], {"count": 2, "count_known": False})
        cancelled = a("300_[0-1]", "CANCELLED", elapsed=0, cpus=0, tres="")
        explicit = current(acct=[cancelled, a("300_0")])
        self.assertEqual(
            (explicit["tasks"]["by_state"], explicit["cost"]["cpu_seconds"]),
            ({"CANCELLED": 1, "COMPLETED": 1}, 120),
        )

    def test_the_emptied_record_of_a_cancelled_remainder_is_no_task(self):
        """squeue keeps the array record as a bare N once its pending tasks are cancelled."""
        keys = ("count", "completed", "failed", "running", "missing")

        def counts(result):
            return [result["current"]["tasks"][key] for key in keys]

        rest = a("300_[2-4]", "CANCELLED", elapsed=0, cpus=0, tres="")
        done = [a("300_0"), a("300_1")]
        partly = resolve([q("300", "CANCELLED")], [*done, rest], spec=(300, 5))  # 0 left squeue
        self.assertEqual((partly["state"], counts(partly)), ("failed", [5, 2, 3, 0, 0]))
        # Slurm sorts by partition first, so the record can follow the row of a running task 0.
        running = resolve(
            [q("300_0", "RUNNING"), q("300", "CANCELLED", "owners")],
            [a("300_0", "RUNNING"), a("300_1"), rest],
            spec=(300, 5),
        )
        self.assertEqual((running["state"], counts(running)), ("live", [5, 1, 3, 1, 0]))
        based_on_1 = resolve(
            [q("300", "CANCELLED")], [a("300_[1-3]", "CANCELLED", elapsed=0, cpus=0, tres="")]
        )
        self.assertEqual(counts(based_on_1), [None, 0, 3, 0, None])
        # Neither a spec nor an aggregate row tells which tasks were cancelled.
        unseen = resolve([q("300", "CANCELLED")], done)
        self.assertEqual((unseen["state"], counts(unseen)), ("failed", [None, 2, 0, 0, None]))
        self.assertFalse(unseen["current"]["cost"]["final"])

    def test_cost_is_final_only_once_sacct_holds_the_deciding_terminal_state(self):
        lagging = current([q("100", "COMPLETED")], [a("100", "RUNNING", elapsed=30)])
        self.assertEqual(lagging["cost"], {"cpu_seconds": 60, "gpu_seconds": 0, "final": False})
        self.assertFalse(current([q("100", "COMPLETED")])["cost"]["final"])
        requeued = current(
            [q("500", "COMPLETED", partition="owners")],
            [a("500", "PREEMPTED", elapsed=30, partition="owners")],
        )
        self.assertFalse(requeued["cost"]["final"])
        array = current([q("300_0", "COMPLETED"), q("300_1", "COMPLETED")], [a("300_0")])
        self.assertFalse(array["cost"]["final"])
        self.assertTrue(current([q("100", "COMPLETED")], [a("100")])["cost"]["final"])
        self.assertTrue(current(acct=[a("100", "FAILED", exit_code="1:0")])["cost"]["final"])

    def test_restarts_cost_and_anomalies(self):
        owners = resolve(
            acct=[
                a("500", "PREEMPTED", elapsed=30, partition="owners"),
                a("500", restart=1, partition="owners"),
            ]
        )
        self.assertEqual((owners["state"], owners["current"]["max_restart"]), ("done", 1))
        self.assertEqual(
            (owners["current"]["cost"]["cpu_seconds"], owners["current"]["anomalies"]), (180, [])
        )
        normal = resolve(
            [q("500", "RUNNING")],
            [a("500", "PREEMPTED", elapsed=30), a("500", "RUNNING", restart=1)],
        )
        self.assertEqual(
            (normal["state"], normal["current"]["anomalies"]), ("live", ["unexpected_preemption"])
        )
        gpu = current(
            acct=[a("500", "PREEMPTED", partition="gpu", tres="cpu=2,gres/gpu=1", exit_code="0:15")]
        )
        self.assertEqual(
            (gpu["anomalies"], gpu["cost"]["gpu_seconds"], gpu["tasks"]["failed"]),
            (["unexpected_preemption"], 60, 1),
        )
        gap = current(acct=[a("500", restart=2, partition="owners")])["tasks"]
        self.assertEqual(gap["incomplete_history"], [0])
        self.assertEqual(
            current(acct=[a("500", partition="mystery")])["anomalies"], ["unknown_partition"]
        )
        self.assertEqual(
            current(acct=[a("500"), a("500", elapsed="x")])["anomalies"], ["malformed_rows"]
        )


class InterruptedPartitionTests(unittest.TestCase):
    """A PREEMPTED attempt is judged on the partition it ran on; another restart is no anomaly."""

    def test_preemption_on_owners_before_a_restart_on_normal_is_routine(self):
        moved = current(
            [q("500", "RUNNING")],
            [a("500", "PREEMPTED", elapsed=30, partition="owners"), a("500", "RUNNING", restart=1)],
        )
        self.assertEqual((moved["max_restart"], moved["anomalies"]), (1, []))

    def test_only_a_preemption_on_a_non_preemptible_partition_is_unexpected(self):
        for label, acct, anomalies in (
            ("node failure", [a("500", "NODE_FAIL", elapsed=30), a("500", restart=1)], []),
            ("requeued", [a("500", "REQUEUED", elapsed=30), a("500", restart=1)], []),
            ("aged out", [a("500", restart=1)], []),
            (
                "preempted",
                [a("500", "PREEMPTED", elapsed=30), a("500", restart=1, partition="owners")],
                ["unexpected_preemption"],
            ),
        ):
            with self.subTest(label):
                found = current(acct=acct)
                self.assertEqual((found["max_restart"], found["anomalies"]), (1, anomalies))


class FinalHistoryTests(unittest.TestCase):
    def test_missing_restart_rows_prevents_final_legacy_cost(self):
        result = current(acct=[a("500", restart=2, partition="owners")])
        self.assertEqual(result["tasks"]["incomplete_history"], [0])
        self.assertFalse(result["cost"]["final"])


class UnknownCountTests(unittest.TestCase):
    def test_unseen_indices_without_a_known_count_are_neither_failed_nor_missing(self):
        for indices in ((1, 2, 3), (0, 4, 8)):
            with self.subTest(indices=indices):
                result = resolve(acct=[a(f"300_{i}") for i in indices])
                tasks = result["current"]["tasks"]
                self.assertEqual(
                    (result["state"], tasks["count"], tasks["missing"]), ("done", None, None)
                )
                self.assertEqual(result["current"]["array"], {"count": None, "count_known": False})
                self.assertFalse(result["current"]["cost"]["final"])
        failed = resolve(acct=[a("300_1"), a("300_2", "FAILED", exit_code="1:0")])
        self.assertEqual((failed["state"], failed["current"]["tasks"]["failed"]), ("failed", 1))
        self.assertEqual(resolve([q("300_[5-6]")], [a("300_1")])["state"], "live")
        known = resolve(acct=[a(f"300_{i}") for i in (1, 2, 3)], spec=(300, 4))
        self.assertEqual((known["state"], known["current"]["tasks"]["missing"]), ("failed", 1))


class ChronologyTests(unittest.TestCase):
    def test_explicit_task_row_outranks_a_pending_aggregate_on_the_details_path(self):
        identity = {"JobIDRaw": "44", "Cluster": "sherlock", "DBIndex": "1", "Restarts": "0"}
        common = {**identity, "Partition": "normal", "Submit": "2026-10-10T12:00:00", "JobName": N}
        pending = {"JobID": "44_[0-3]", "State": "PENDING", "ElapsedRaw": "0", "AllocCPUS": "0"}
        pending |= {"AllocTRES": "", "Start": "Unknown", "End": "Unknown", "ExitCode": "0:0"}
        done = {"JobID": "44_0", "State": "COMPLETED", "ElapsedRaw": "60", "AllocCPUS": "1"}
        done |= {"AllocTRES": "cpu=1", "Start": "2026-10-10T12:00:01", "ExitCode": "0:0"}
        done |= {"End": "2026-10-10T12:01:01"}
        rows = [slurm._row({**common, **pending}), slurm._row({**common, **done})]
        tasks = slurm.resolve_name(rows)["current"]["tasks"]
        self.assertEqual(tasks["by_state"], {"COMPLETED": 1, "PENDING": 3})


if __name__ == "__main__":
    unittest.main()
