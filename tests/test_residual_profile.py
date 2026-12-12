from decimal import Decimal
import unittest

from coatdrift.coating_intake import Observation
from coatdrift.residual_profile import ResidualProfiler, build_profiles


def obs(batch, position, inline, coupon, control="0", ident=None):
    return Observation(
        observation_id=ident or f"{batch}-{position}",
        batch_id=batch,
        head_id="head-a",
        lot_id="lot-1",
        position=position,
        inline_um=Decimal(inline),
        coupon_um=Decimal(coupon),
        control_residual_um=Decimal(control),
        revision=1,
        recipe_version=4,
        valid=True,
    )


def profile(batch="B-1", control="0"):
    return (
        obs(batch, "left", "17", "10", control),
        obs(batch, "center", "11", "10", control),
        obs(batch, "right", "10", "10", control),
    )


class TestResidualProfile(unittest.TestCase):
    def test_three_positions_are_preserved(self):
        report = build_profiles(profile(), 4)
        self.assertEqual(
            report.profiles[0].payload()["corrected_residuals"],
            {"left": "7", "center": "1", "right": "0"},
        )

    def test_control_residual_is_removed(self):
        report = build_profiles(profile(control="2"), 4)
        self.assertEqual(report.profiles[0].center_offset, Decimal("-1"))
        self.assertEqual(report.profiles[0].as_map()["left"], Decimal("5"))

    def test_left_edge_has_negative_slope_signature(self):
        report = build_profiles(profile(), 4)
        self.assertLess(report.profiles[0].slope, -3)

    def test_incomplete_profile_is_isolated(self):
        report = build_profiles(profile()[:2], 4)
        self.assertEqual(report.profiles, ())
        self.assertEqual(report.isolated[0]["reason"], "incomplete-profile")

    def test_duplicate_position_is_isolated(self):
        records = profile() + (obs("B-1", "left", "18", "10", ident="extra"),)
        report = build_profiles(records, 4)
        self.assertEqual(report.profiles[0].center_offset, 1)
        self.assertEqual(report.isolated[0]["reason"], "duplicate-position")

    def test_batch_identity_conflict_is_isolated(self):
        changed = obs("B-1", "right", "10", "10")
        changed = changed.__class__(
            **{**changed.__dict__, "head_id": "head-b"}
        )
        report = build_profiles(profile()[:2] + (changed,), 4)
        self.assertEqual(report.isolated[0]["reason"], "batch-identity-conflict")

    def test_reordering_does_not_change_profile(self):
        first = build_profiles(profile(), 4).payload()
        second = ResidualProfiler().report(tuple(reversed(profile())), 4).payload()
        self.assertEqual(first, second)

