from decimal import Decimal
import unittest

from coatdrift.coating_intake import Observation
from coatdrift.drift_diagnosis import DriftDiagnoser
from coatdrift.recipe_registry import RecipeConfig
from coatdrift.residual_profile import build_profiles


CONFIG = RecipeConfig(4, ("left", "center", "right"), Decimal(2), Decimal(2), Decimal(2))


def obs(batch, head, lot, position, inline, coupon="10", control="0"):
    return Observation(
        f"{batch}-{position}", batch, head, lot, position,
        Decimal(inline), Decimal(coupon), Decimal(control),
        1, 4, True,
    )


def batch(batch_id, head, lot, values, control="0"):
    return tuple(
        obs(batch_id, head, lot, position, value, control=control)
        for position, value in zip(("left", "center", "right"), values)
    )


def diagnose(records):
    report = build_profiles(tuple(records), 4)
    return DriftDiagnoser().diagnose(report, CONFIG)


class TestDriftDiagnosis(unittest.TestCase):
    def test_stable_three_point_profile(self):
        result = diagnose(batch("B-S", "head-a", "lot-1", ("10", "10", "10")))
        self.assertEqual(result.by_batch()["B-S"].classification, "stable")

    def test_left_edge_gradient_is_actuator_drift(self):
        result = diagnose(batch("B-A", "head-a", "lot-1", ("17", "11", "10")))
        self.assertEqual(result.by_batch()["B-A"].classification, "actuator-drift")
        self.assertIn("B-A", result.confirmed_actuator_batches)

    def test_control_wafer_bias_is_gauge_drift(self):
        result = diagnose(batch("B-G", "head-a", "lot-1", ("13", "13", "13"), "3"))
        self.assertEqual(result.by_batch()["B-G"].classification, "gauge-bias")
        self.assertIn("B-G", result.gauge_batches)

    def test_uniform_material_offset_is_classified(self):
        result = diagnose(batch("B-M", "head-a", "lot-9", ("13", "13", "13")))
        self.assertEqual(result.by_batch()["B-M"].classification, "material-shift")

    def test_cross_head_risk_marks_mixed_uncertain(self):
        result = diagnose(
            batch("B-A", "head-a", "lot-77", ("17", "11", "10"))
            + batch("B-B", "head-b", "lot-77", ("12", "11", "11"))
        )
        self.assertEqual(result.by_batch()["B-B"].classification, "mixed-uncertain")
        self.assertEqual(result.risk_for_lot("lot-77"), "uncertain")

    def test_other_lot_remains_closed(self):
        result = diagnose(
            batch("B-A", "head-a", "lot-77", ("17", "11", "10"))
            + batch("B-C", "head-a", "lot-78", ("10", "10", "10"))
        )
        self.assertEqual(result.risk_for_lot("lot-78"), "closed")

    def test_empty_report_has_no_incident(self):
        result = diagnose(())
        self.assertEqual(result.batches, ())
        self.assertEqual(result.confirmed_actuator_batches, ())

    def test_diagnosis_digest_changes_with_profile(self):
        left = diagnose(batch("B-1", "head-a", "lot-1", ("10", "10", "10")))
        right = diagnose(batch("B-1", "head-a", "lot-1", ("17", "11", "10")))
        self.assertNotEqual(left.digest, right.digest)

