from decimal import Decimal
import unittest

from coatdrift.batch_ledger import BatchLedger, DecisionConflict
from coatdrift.coating_intake import Observation
from coatdrift.drift_diagnosis import BatchDiagnosis, IncidentDiagnosis


def observation(ident, value, revision=1):
    return Observation(
        ident, "B-1", "head-a", "lot-1", "left",
        Decimal(value), Decimal(1), Decimal(0), revision, 4, True,
    )


def diagnosis(digest="abc"):
    row = BatchDiagnosis(
        "B-1", "head-a", "lot-1", "stable",
        Decimal(0), Decimal(0), Decimal(0), Decimal(0), ("o-1",),
    )
    return IncidentDiagnosis(4, (row,), (), (), (("lot-1", "closed"),), digest)


class TestBatchLedger(unittest.TestCase):
    def setUp(self):
        self.store = BatchLedger()
        self.addCleanup(self.store.close)

    def test_revision_replaces_old_observation(self):
        self.store.save_observations((observation("o-1", 1),))
        self.store.save_observations((observation("o-1", 2, 2),))
        self.assertEqual(self.store.observation_rows()[0]["revision"], 2)

    def test_diagnosis_is_saved_once_per_digest(self):
        self.store.save_diagnosis(diagnosis())
        self.store.save_diagnosis(diagnosis())
        self.assertEqual(self.store.counts()["incident_diagnoses"], 1)

    def test_decision_issue_is_idempotent(self):
        first = self.store.issue_decision(
            "bd-1", "B-1", "head-a", "lot-1", 4, "abc", "release", "stable"
        )
        second = self.store.issue_decision(
            "bd-1", "B-1", "head-a", "lot-1", 4, "abc", "release", "stable"
        )
        self.assertEqual(first.payload(), second.payload())

    def test_decision_collision_is_rejected(self):
        self.store.issue_decision(
            "bd-1", "B-1", "head-a", "lot-1", 4, "abc", "release", "stable"
        )
        with self.assertRaises(DecisionConflict):
            self.store.issue_decision(
                "bd-1", "B-2", "head-a", "lot-1", 4, "abc", "release", "stable"
            )

    def test_claim_binds_decision_identity(self):
        self.store.issue_decision(
            "bd-1", "B-1", "head-a", "lot-1", 4, "abc", "release", "stable"
        )
        claim = self.store.add_claim("cc-1", "bd-1", 4)
        self.assertEqual((claim.batch_id, claim.head_id, claim.lot_id), ("B-1", "head-a", "lot-1"))

    def test_claim_replay_returns_same_receipt(self):
        self.store.issue_decision(
            "bd-1", "B-1", "head-a", "lot-1", 4, "abc", "release", "stable"
        )
        first = self.store.add_claim("cc-1", "bd-1", 4)
        second = self.store.add_claim("cc-1", "bd-1", 4)
        self.assertEqual(first.payload(), second.payload())

    def test_counts_follow_persisted_rows(self):
        self.store.save_observations((observation("o-1", 1),))
        self.assertEqual(self.store.counts()["thickness_observations"], 1)

    def test_identical_resend_is_persisted_idempotent(self):
        self.store.save_observations((observation("o-1", 1),))
        inserted, conflicts = self.store.save_observations_with_conflicts(
            (observation("o-1", 1),)
        )
        self.assertEqual((inserted, conflicts), (0, ()))
        self.assertEqual(self.store.observation_rows()[0]["inline_um"], "1")

    def test_same_revision_conflict_is_refused_by_ledger(self):
        self.store.save_observations((observation("o-1", 1),))
        inserted, conflicts = self.store.save_observations_with_conflicts(
            (observation("o-1", 9),)
        )
        self.assertEqual(inserted, 0)
        self.assertEqual(conflicts, (("o-1", 1),))
        # The originally stored evidence is untouched.
        self.assertEqual(self.store.observation_rows()[0]["inline_um"], "1")

    def test_late_older_revision_never_overwrites(self):
        self.store.save_observations((observation("o-1", 1, revision=2),))
        self.store.save_observations((observation("o-1", 9, revision=1),))
        row = self.store.observation_rows()[0]
        self.assertEqual(row["revision"], 2)
        self.assertEqual(row["inline_um"], "1")

