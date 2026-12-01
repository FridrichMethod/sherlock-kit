"""Packaged partition tables per site (schema 1, 6-key profiles) and the generated rules blocks."""

import json
import sys
import unittest

from fakes import SRC

sys.path.insert(0, str(SRC))
from sherlock_kit import partitions, sites
from sherlock_kit.errors import ShkError

NAMES = [
    "normal",
    "bigmem",
    "dev",
    "service",
    "gpu",
    "owners",
    "bioe",
    "stat",
    "hns",
    "btrippe",
    "possu",
]
KEYS = {"preemptible", "requeue", "borrowed", "gpus_allowed", "batch", "courtesy"}
RULES = SRC / "sherlock_kit" / "data" / "rules"
MARLOWE_BLOCK = (
    "### Partition profiles\n"
    "`shk` refuses partitions not listed here. Requeue only where `requeue=yes`.\n"
    "- `preempt`: preemptible=yes, requeue=yes, borrowed=no, gpus=yes. Preempted jobs are "
    "requeued and restart from the top; scripts must checkpoint and resume. Usage is charged per "
    "GPU-hour and CPU-hour. Limits are per project account and shared.\n"
)


class PartitionTableTests(unittest.TestCase):
    def test_packaged_table_shape(self):
        raw = json.loads((SRC / "sherlock_kit/data/partitions.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["schema_version"], 1)
        self.assertEqual(list(raw["partitions"]), NAMES)
        for name, entry in raw["partitions"].items():
            self.assertEqual(set(entry), KEYS, name)
        self.assertEqual(list(partitions.profiles()), NAMES)

    def test_flags(self):
        p = partitions.profiles()
        self.assertTrue(p["owners"].preemptible and p["owners"].requeue)
        self.assertEqual([n for n in NAMES if p[n].requeue], ["owners"])
        self.assertEqual([n for n in NAMES if p[n].borrowed], ["btrippe", "possu"])
        self.assertEqual(
            [n for n in NAMES if not p[n].gpus_allowed], ["normal", "bigmem", "service"]
        )
        self.assertIn("about 2 jobs x 2 h while others are active", p["btrippe"].courtesy)
        self.assertIn("between 00:00 and 07:00 Pacific", p["possu"].courtesy)
        # the text of stat and hns refers to bioe's, the line directly above theirs in the rules
        # block
        self.assertIn("leave room for other department users", p["bioe"].courtesy)
        for name in ("stat", "hns"):
            self.assertEqual(p[name].courtesy, "Same terms as `bioe`.")
        self.assertEqual(p["normal"].courtesy, "")
        # Sherlock refuses every sbatch job in dev (interactive sessions only, seen 2026-10-18)
        self.assertEqual([n for n in NAMES if not p[n].batch], ["dev"])
        self.assertIn("srun --partition=dev --time=", p["dev"].courtesy)
        self.assertIn("`sh_dev`", p["dev"].courtesy)

    def test_profile_lookup(self):
        self.assertEqual(partitions.profile("gpu").name, "gpu")
        with self.assertRaises(ShkError) as caught:
            partitions.profile("borrowed-guess")
        self.assertEqual((caught.exception.code, caught.exception.token), (3, "unknown_partition"))
        self.assertIn("normal", caught.exception.message)
        self.assertIsNone(partitions.profiles().get("borrowed-guess"))

    def test_read_only(self):
        with self.assertRaises(TypeError):
            partitions.profiles()["normal"] = None
        with self.assertRaises(AttributeError):
            partitions.profile("normal").requeue = True


class MarkdownTests(unittest.TestCase):
    def test_block(self):
        text = partitions.markdown()
        self.assertEqual(text, partitions.markdown())
        self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))
        lines = text.splitlines()
        self.assertEqual(lines[0], "### Partition profiles")
        self.assertEqual(
            lines[1],
            "`shk` refuses partitions not listed here. Requeue only where `requeue=yes`. "
            "Borrowed partitions need `shk occupancy` first and `--courtesy-ack`; releasing a job "
            "held there counts as submitting it (same occupancy check, budget and time window).",
        )
        # one line per profile, except that neighbors with the same flags and text share a line
        self.assertEqual(len(lines), 2 + len(NAMES) - 1)
        labels = [line.removeprefix("- ").partition(":")[0] for line in lines[2:]]
        self.assertEqual([name.strip("`") for label in labels for name in label.split(", ")], NAMES)
        self.assertEqual(
            lines[8:10],
            [
                "- `bioe`: preemptible=no, requeue=no, borrowed=no, gpus=yes. "
                + partitions.profile("bioe").courtesy,
                "- `stat`, `hns`: preemptible=no, requeue=no, borrowed=no, gpus=yes. "
                "Same terms as `bioe`.",
            ],
        )
        self.assertEqual(lines[2], "- `normal`: preemptible=no, requeue=no, borrowed=no, gpus=no.")
        owners = partitions.profile("owners")
        owners_line = (
            "- `owners`: preemptible=yes, requeue=yes, borrowed=no, gpus=yes. " + owners.courtesy
        )
        self.assertEqual(lines[7], owners_line)
        self.assertNotIn("\n\n", text)
        self.assertEqual(text, partitions.markdown(sites.SHERLOCK))


class MarloweTableTests(unittest.TestCase):
    """The Marlowe table is its own: one profile, never merged with Sherlock's."""

    def test_one_profile_preempt(self):
        table = partitions.profiles(sites.MARLOWE)
        self.assertEqual(list(table), ["preempt"])
        preempt = partitions.profile("preempt", sites.MARLOWE)
        self.assertEqual(
            (preempt.preemptible, preempt.requeue, preempt.borrowed, preempt.gpus_allowed),
            (True, True, False, True),
        )
        self.assertTrue(preempt.batch)
        with self.assertRaises(TypeError):
            table["normal"] = None

    def test_the_tables_never_merge(self):
        for name in ("batch", "hero", "normal", "owners"):
            with self.subTest(name=name), self.assertRaises(ShkError) as caught:
                partitions.profile(name, sites.MARLOWE)
            error = caught.exception
            self.assertEqual((error.code, error.token), (3, "unknown_partition"))
            self.assertEqual(error.message, f"partition {name!r} is not listed; listed: preempt")
        with self.assertRaises(ShkError) as caught:
            partitions.profile("preempt")
        self.assertEqual(
            caught.exception.message,
            f"partition 'preempt' is not listed; listed: {', '.join(NAMES)}",
        )
        self.assertNotIn("preempt", partitions.profiles(sites.SHERLOCK))

    def test_block(self):
        self.assertEqual(partitions.markdown(sites.MARLOWE), MARLOWE_BLOCK)
        self.assertEqual(
            MARLOWE_BLOCK.splitlines()[2].removeprefix(
                "- `preempt`: preemptible=yes, requeue=yes, borrowed=no, gpus=yes. "
            ),
            partitions.profile("preempt", sites.MARLOWE).courtesy,
        )

    def test_both_marlowe_rules_files_end_with_the_generated_block(self):
        block = partitions.markdown(sites.MARLOWE)
        for name in sites.MARLOWE.rules.values():
            with self.subTest(name=name):
                text = (RULES / name).read_text(encoding="utf-8")
                self.assertEqual(
                    text.count(block),
                    1,
                    "paste the output of partitions.markdown(sites.MARLOWE) unchanged",
                )
                self.assertTrue(text.endswith(block), "the partition block closes the file")


if __name__ == "__main__":
    unittest.main()
