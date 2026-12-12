from decimal import Decimal
import unittest

from coatdrift.batch_ledger import BatchLedger
from coatdrift.custody_gateway import CustodyGateway, CustodyRejected
from coatdrift.drift_diagnosis import BatchDiagnosis, IncidentDiagnosis


def diagnosis(classification="stable", digest="abc"):
    row = BatchDiagnosis(
        "B-1", "head-a", "lot-1", classification,
        Decimal(0), Decimal(0), Decimal(0), Decimal(0), ("o-1", "o-2", "o-3"),
    )
    return IncidentDiagnosis(4, (row,), (), (), (("lot-1", "closed"),), digest)


class TestCustodyGateway(unittest.TestCase):
    def setUp(self):
        self.ledger = BatchLedger()
        self.addCleanup(self.ledger.close)
        self.gateway = CustodyGateway(self.ledger)

    def test_stable_batch_is_released(self):
        result = self.gateway.decide_batch(diagnosis(), "B-1")
        self.assertEqual(result["action"], "release")

    def test_drifting_batch_is_held(self):
        result = self.gateway.decide_batch(diagnosis("actuator-drift"), "B-1")
        self.assertEqual(result["action"], "hold")

    def test_release_decision_can_be_claimed(self):
        decision = self.gateway.decide_batch(diagnosis(), "B-1")["decision"]
        result = self.gateway.claim({
            "decision_id": decision["decision_id"],
            "batch_id": "B-1",
            "head_id": "head-a",
            "lot_id": "lot-1",
        }, 4)
        self.assertTrue(result["accepted"])

    def test_hold_decision_cannot_be_claimed(self):
        decision = self.gateway.decide_batch(diagnosis("mixed-uncertain"), "B-1")["decision"]
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim({
                "decision_id": decision["decision_id"],
                "batch_id": "B-1",
                "head_id": "head-a",
                "lot_id": "lot-1",
            }, 4)
        self.assertEqual(raised.exception.reason, "batch-held")

    def test_wrong_identity_is_rejected(self):
        decision = self.gateway.decide_batch(diagnosis(), "B-1")["decision"]
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim({
                "decision_id": decision["decision_id"],
                "batch_id": "B-2",
                "head_id": "head-a",
                "lot_id": "lot-1",
            }, 4)
        self.assertEqual(raised.exception.reason, "identity-mismatch")

    def test_recipe_version_must_match(self):
        decision = self.gateway.decide_batch(diagnosis(), "B-1")["decision"]
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim({
                "decision_id": decision["decision_id"],
                "batch_id": "B-1",
                "head_id": "head-a",
                "lot_id": "lot-1",
            }, 5)
        self.assertEqual(raised.exception.reason, "recipe-mismatch")

    def test_claim_replay_is_idempotent(self):
        decision = self.gateway.decide_batch(diagnosis(), "B-1")["decision"]
        payload = {
            "decision_id": decision["decision_id"],
            "batch_id": "B-1",
            "head_id": "head-a",
            "lot_id": "lot-1",
        }
        self.assertEqual(self.gateway.claim(payload, 4), self.gateway.claim(payload, 4))

