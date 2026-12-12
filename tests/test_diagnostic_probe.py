from decimal import Decimal
import unittest

from coatdrift.coating_intake import Observation
from coatdrift.diagnostic_probe import (
    DiagnosticProbe,
    benchmark,
    rebuild,
    replay_digest,
    stable_replays,
)
from coatdrift.diagnostic_probe.transform import flatten, partition, shift_pair


def records():
    result = []
    for batch in range(2):
        for offset, position in enumerate(("left", "center", "right")):
            result.append(Observation(
                f"o-{batch}-{position}", f"B-{batch}", "head-a", "lot-1",
                position, Decimal(10 + offset), Decimal(10), Decimal(0),
                1, 4, True,
            ))
    return tuple(result)


class TestDiagnosticProbe(unittest.TestCase):
    def test_paired_shift_preserves_diagnosis(self):
        moved = tuple(shift_pair(row, Decimal(100)) for row in records())
        self.assertEqual(replay_digest(records()), replay_digest(moved))

    def test_reorder_and_replay_is_stable(self):
        self.assertTrue(stable_replays(records(), rounds=4, seed=2))

    def test_partition_and_flatten_round_trip(self):
        original = records()
        self.assertEqual(flatten(partition(original, (1, 4))), original)

    def test_benchmark_reports_p95(self):
        result = benchmark(99, 3)
        self.assertEqual(result["observations"], 99)
        self.assertGreaterEqual(result["p95_seconds"], 0)

    def test_negative_partition_is_rejected(self):
        with self.assertRaises(ValueError):
            partition(records(), (-1,))

    def test_unpaired_inline_shift_changes_digest(self):
        original = records()
        row = original[0]
        changed = row.__class__(**{**row.__dict__, "inline_um": row.inline_um + Decimal(5)})
        self.assertNotEqual(replay_digest(original), replay_digest((changed, *original[1:])))

    def test_service_exposes_checks(self):
        result = DiagnosticProbe().inspect(records(), rounds=3).payload()
        self.assertTrue(result["checks"]["paired_shift"])
        self.assertEqual(result["checks"]["profile_count"], 2)
        self.assertTrue(rebuild(records())[1].batches)

