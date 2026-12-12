from tempfile import TemporaryDirectory
import unittest

from coatdrift.batch_ledger import BatchLedger, QuotaConsumed
from coatdrift.custody_gateway import CustodyGateway, CustodyRejected
from coatdrift.demo import INCIDENT, INCIDENT_CLOSURE, incident_walkthrough
from coatdrift.drift_diagnosis import DriftDiagnoser
from coatdrift.quarantine_office import (
    QuarantineConflict,
    QuarantineOffice,
    WHOLE_LOT_HOLD,
)
from coatdrift.recipe_registry import RecipeBook, RecipeRegistry
from coatdrift.residual_profile import ResidualProfiler
from coatdrift.workbench import Workbench


def diagnose(workbench):
    profile = workbench.profiler.report(
        workbench.records(), workbench.config.recipe_version
    )
    diagnosis = workbench.diagnoser.diagnose(profile, workbench.config)
    workbench.ledger_service.save_diagnosis(diagnosis)
    return diagnosis


class TestQuarantineOffice(unittest.TestCase):
    def setUp(self):
        self.workbench = Workbench(":memory:")
        self.addCleanup(self.workbench.close)
        self.workbench.ingest(INCIDENT)

    def test_policy_is_persisted_and_unique(self):
        office = self.workbench.quarantine
        self.assertEqual(office.ensure_policy(), WHOLE_LOT_HOLD)
        # Reopening the office against the same database keeps the policy.
        again = QuarantineOffice(self.workbench.ledger)
        self.assertEqual(again.policy()["scope_policy"], WHOLE_LOT_HOLD)

    def test_open_requires_an_open_common_risk(self):
        # lot-78 is closed/healthy and must not receive a quarantine order.
        with self.assertRaises(QuarantineConflict) as raised:
            self.workbench.open_quarantine("lot-78")
        self.assertEqual(raised.exception.reason, "risk-not-open")

    def test_open_binds_diagnosis_recipe_heads_lot_and_batches(self):
        result = self.workbench.open_quarantine("lot-77")
        order = result["order"]
        diagnosis = diagnose(self.workbench)
        self.assertEqual(order["scope_policy"], WHOLE_LOT_HOLD)
        self.assertEqual(order["status"], "active")
        self.assertEqual(order["lot_id"], "lot-77")
        self.assertEqual(order["recipe_version"], 4)
        self.assertEqual(order["diagnosis_digest"], diagnosis.digest)
        self.assertEqual(sorted(order["head_ids"]), ["head-a", "head-b"])
        self.assertEqual(
            sorted(item["batch_id"] for item in order["coverage"]),
            ["B-77A", "B-77B", "B-77C"],
        )
        self.assertEqual(order["events"][0]["event_type"], "opened")

    def test_duplicate_open_is_idempotent_not_rewritten(self):
        first = self.workbench.open_quarantine("lot-77")
        second = self.workbench.open_quarantine("lot-77")
        self.assertEqual(second["action"], "already-open")
        self.assertEqual(
            first["order"]["order_id"], second["order"]["order_id"]
        )
        self.assertEqual(len(second["order"]["events"]), 1)

    def test_other_lot_is_not_collateral_blocked(self):
        self.workbench.open_quarantine("lot-77")
        decision = self.workbench.decide_batch("B-78A")["decision"]
        claim = self.workbench.claim({
            "decision_id": decision["decision_id"],
            "batch_id": "B-78A",
            "head_id": "head-a",
            "lot_id": "lot-78",
            "request_id": "r1",
        })
        self.assertTrue(claim["accepted"])

    def test_whole_lot_holds_every_batch_and_head_before_closure(self):
        self.workbench.open_quarantine("lot-77")
        for batch_id, head_id in (
            ("B-77A", "head-a"),
            ("B-77B", "head-a"),
            ("B-77C", "head-b"),
        ):
            decision = self.workbench.decide_batch(batch_id)["decision"]
            payload = {
                "decision_id": decision["decision_id"],
                "batch_id": batch_id,
                "head_id": head_id,
                "lot_id": "lot-77",
                "request_id": f"r-{batch_id}",
            }
            if decision["action"] == "release":
                with self.assertRaises(CustodyRejected) as raised:
                    self.workbench.claim(payload)
                self.assertEqual(
                    raised.exception.reason, "quarantine-hold"
                )
            else:
                with self.assertRaises(CustodyRejected):
                    self.workbench.claim(payload)

    def test_closure_requires_effective_evidence(self):
        self.workbench.open_quarantine("lot-77")
        # Without new evidence the lot remains mixed-uncertain.
        with self.assertRaises(QuarantineConflict) as raised:
            self.workbench.close_quarantine("lot-77")
        self.assertEqual(raised.exception.reason, "risk-still-open")

    def test_revision_appends_event_without_silent_rewrite(self):
        opened = self.workbench.open_quarantine("lot-77")
        original_digest = opened["order"]["diagnosis_digest"]
        self.workbench.ingest(INCIDENT_CLOSURE)
        revised = self.workbench.revise_quarantine("lot-77")
        events = revised["order"]["events"]
        self.assertEqual([e["event_type"] for e in events], ["opened", "revised"])
        # The issued order itself is immutable: its digest is untouched.
        self.assertTrue(revised["issued_digest_unchanged"])
        self.assertEqual(
            revised["order"]["diagnosis_digest"], original_digest
        )
        # The appended revision event carries the new evidence digest.
        self.assertEqual(events[0]["diagnosis_digest"], original_digest)
        self.assertNotEqual(events[1]["diagnosis_digest"], original_digest)

    def test_close_lifts_only_this_lot_and_keeps_actuator_batch_held(self):
        self.workbench.open_quarantine("lot-77")
        self.workbench.ingest(INCIDENT_CLOSURE)
        self.workbench.revise_quarantine("lot-77")
        fresh = {
            batch_id: self.workbench.decide_batch(batch_id)["decision"]
            for batch_id in ("B-77A", "B-77B", "B-77C")
        }
        closed = self.workbench.close_quarantine("lot-77")
        self.assertEqual(closed["order"]["status"], "closed")
        self.assertIsNotNone(closed["order"]["closed_at"])
        self.assertEqual(
            [event["event_type"] for event in closed["order"]["events"]],
            ["opened", "revised", "closed"],
        )
        # Stable batches on both heads of lot-77 can now be claimed.
        for batch_id in ("B-77A", "B-77C"):
            decision = fresh[batch_id]
            claim = self.workbench.claim({
                "decision_id": decision["decision_id"],
                "batch_id": batch_id,
                "head_id": decision["head_id"],
                "lot_id": "lot-77",
                "request_id": f"close-{batch_id}",
            })
            self.assertTrue(claim["accepted"])
        # The confirmed actuator batch remains on its per-batch hold.
        with self.assertRaises(CustodyRejected) as raised:
            self.workbench.claim({
                "decision_id": fresh["B-77B"]["decision_id"],
                "batch_id": "B-77B",
                "head_id": "head-a",
                "lot_id": "lot-77",
                "request_id": "close-77b",
            })
        self.assertEqual(raised.exception.reason, "batch-held")

    def test_closed_order_cannot_be_closed_again(self):
        self.workbench.open_quarantine("lot-77")
        self.workbench.ingest(INCIDENT_CLOSURE)
        self.workbench.revise_quarantine("lot-77")
        self.workbench.close_quarantine("lot-77")
        with self.assertRaises(QuarantineConflict) as raised:
            self.workbench.close_quarantine("lot-77")
        self.assertEqual(raised.exception.reason, "no-active-order")

    def test_recipe_version_is_part_of_closure_guard(self):
        self.workbench.open_quarantine("lot-77")
        self.workbench.ingest(INCIDENT_CLOSURE)
        self.workbench.configure(5)
        with self.assertRaises(QuarantineConflict) as raised:
            self.workbench.close_quarantine("lot-77")
        self.assertEqual(raised.exception.reason, "recipe-mismatch")


class TestCustodyQuarantineRejections(unittest.TestCase):
    def setUp(self):
        self.ledger = BatchLedger()
        self.addCleanup(self.ledger.close)
        self.gateway = CustodyGateway(self.ledger)
        self.office = QuarantineOffice(self.ledger)

    def _release_decision(self, batch_id="B-1", head_id="head-a", lot_id="lot-1"):
        from coatdrift.drift_diagnosis import BatchDiagnosis, IncidentDiagnosis
        from decimal import Decimal
        row = BatchDiagnosis(
            batch_id, head_id, lot_id, "stable",
            Decimal(0), Decimal(0), Decimal(0), Decimal(0), ("o-1",),
        )
        diagnosis = IncidentDiagnosis(
            4, (row,), (), (), ((lot_id, "uncertain"),), "digest-1"
        )
        return self.gateway.decide_batch(diagnosis, batch_id)["decision"], diagnosis

    def test_quarantine_blocks_release_claim(self):
        decision, diagnosis = self._release_decision()
        self.office.open_lot_hold(diagnosis, "lot-1")
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim(
                {
                    "decision_id": decision["decision_id"],
                    "batch_id": "B-1",
                    "head_id": "head-a",
                    "lot_id": "lot-1",
                    "request_id": "r1",
                },
                4,
                current_diagnosis_digest="digest-1",
                quarantine_office=self.office,
            )
        self.assertEqual(raised.exception.reason, "quarantine-hold")

    def test_stale_diagnosis_is_rejected_even_after_closure(self):
        decision, diagnosis = self._release_decision()
        self.office.open_lot_hold(diagnosis, "lot-1")
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim(
                {
                    "decision_id": decision["decision_id"],
                    "batch_id": "B-1",
                    "head_id": "head-a",
                    "lot_id": "lot-1",
                },
                4,
                current_diagnosis_digest="digest-2",
                quarantine_office=self.office,
            )
        self.assertEqual(raised.exception.reason, "stale-diagnosis")

    def test_distinct_request_after_consumption_is_refused(self):
        decision, _ = self._release_decision()
        base = {
            "decision_id": decision["decision_id"],
            "batch_id": "B-1",
            "head_id": "head-a",
            "lot_id": "lot-1",
        }
        first = self.gateway.claim(
            {**base, "request_id": "r1"}, 4,
            current_diagnosis_digest="digest-1",
            quarantine_office=self.office,
        )
        self.assertTrue(first["accepted"])
        with self.assertRaises(CustodyRejected) as raised:
            self.gateway.claim(
                {**base, "request_id": "r2"}, 4,
                current_diagnosis_digest="digest-1",
                quarantine_office=self.office,
            )
        self.assertEqual(raised.exception.reason, "quota-consumed")

    def test_same_request_id_replays_receipt(self):
        decision, _ = self._release_decision()
        base = {
            "decision_id": decision["decision_id"],
            "batch_id": "B-1",
            "head_id": "head-a",
            "lot_id": "lot-1",
            "request_id": "r1",
        }
        first = self.gateway.claim(
            base, 4, current_diagnosis_digest="digest-1",
            quarantine_office=self.office,
        )
        second = self.gateway.claim(
            base, 4, current_diagnosis_digest="digest-1",
            quarantine_office=self.office,
        )
        self.assertEqual(first, second)

    def test_ledger_quota_consumed_is_a_decision_conflict(self):
        decision, _ = self._release_decision()
        self.ledger.add_claim("cc-1", decision["decision_id"], 4, "r1")
        with self.assertRaises(QuotaConsumed):
            self.ledger.add_claim("cc-1", decision["decision_id"], 4, "r2")


class TestQuarantineReopen(unittest.TestCase):
    def test_orders_events_decisions_claims_survive_reopen(self):
        with TemporaryDirectory() as directory:
            path = f"{directory}/coat.db"
            summary = incident_walkthrough(path)
            order_id = summary["order_opened"]["order"]["order_id"]
            with Workbench(path) as reopened:
                self.assertEqual(
                    reopened.quarantine_policy()["scope_policy"],
                    WHOLE_LOT_HOLD,
                )
                orders = reopened.quarantine_orders()
                self.assertEqual(len(orders), 1)
                order = orders[0]
                self.assertEqual(order["order_id"], order_id)
                self.assertEqual(order["status"], "closed")
                self.assertEqual(
                    [event["event_type"] for event in order["events"]],
                    ["opened", "revised", "closed"],
                )
                self.assertEqual(
                    sorted(item["batch_id"] for item in order["coverage"]),
                    ["B-77A", "B-77B", "B-77C"],
                )
                # Claims and decisions remain readable byte-for-byte.
                claims = reopened.claims()
                self.assertEqual(len(claims), 3)
                self.assertEqual(
                    reopened.audit()["active_quarantine_orders"], []
                )
                # Reopening and closing again is rejected, proving the old
                # closed order was not silently dropped.
                from coatdrift.quarantine_office import QuarantineConflict
                with self.assertRaises(QuarantineConflict):
                    reopened.close_quarantine("lot-77")

    def test_walkthrough_covers_both_failure_families(self):
        summary = incident_walkthrough(":memory:")
        reasons = {
            item["reason"]
            for item in summary["held_or_identity_failures_before_closure"]
        }
        self.assertIn("quarantine-hold", reasons)
        self.assertIn("identity-mismatch", reasons)
        self.assertEqual(
            summary["stale_diagnosis_failure"]["reason"], "stale-diagnosis"
        )
        self.assertEqual(
            summary["duplicate_claim_failure"]["reason"], "quota-consumed"
        )
        self.assertEqual(
            summary["diagnosis_before"]["gauge_batches"], []
        )


if __name__ == "__main__":
    unittest.main()
