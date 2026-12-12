import unittest

from coatdrift.coating_intake import CoatingIntake, normalize_observations


def row(**changes):
    payload = {
        "observation_id": "obs-1",
        "batch_id": "B-1",
        "head_id": "head-a",
        "lot_id": "lot-1",
        "position": "left",
        "inline_um": "17",
        "coupon_um": "10",
        "control_residual_um": "0",
        "revision": 1,
        "recipe_version": 4,
        "valid": True,
    }
    payload.update(changes)
    return payload


class TestCoatingIntake(unittest.TestCase):
    def test_pair_difference_preserves_decimal(self):
        result = normalize_observations([row()])
        self.assertEqual(str(result.observations[0].paired_residual), "7")

    def test_invalid_coupon_is_retained_but_not_usable(self):
        result = normalize_observations([row(valid=False)])
        self.assertIsNone(result.observations[0].paired_residual)

    def test_missing_coupon_is_isolated(self):
        result = normalize_observations([row(coupon_um="N/A")])
        self.assertEqual(result.observations, ())
        self.assertIn("missing", result.rejected[0].reason)

    def test_identical_replay_is_idempotent(self):
        result = normalize_observations([row(), row()])
        self.assertEqual(len(result.observations), 1)
        self.assertEqual(result.duplicate_count, 1)

    def test_new_revision_replaces_old(self):
        result = normalize_observations([row(), row(inline_um="18", revision=2)])
        self.assertEqual(result.observations[0].revision, 2)
        self.assertEqual(result.superseded, (("obs-1", 1),))

    def test_stale_revision_is_rejected(self):
        result = normalize_observations([row(revision=3), row(revision=2)])
        self.assertEqual(result.rejected[0].reason, "stale-revision")

    def test_conflicting_same_revision_is_rejected(self):
        result = normalize_observations([row(), row(inline_um="18")])
        self.assertEqual(result.rejected[0].reason, "revision-conflict")

    def test_recipe_filter_keeps_versions(self):
        result = normalize_observations([row(), row(observation_id="old", recipe_version=3)])
        self.assertEqual([item.observation_id for item in result.for_recipe(4)], ["obs-1"])

    def test_service_returns_structured_payload(self):
        payload = CoatingIntake().ingest([row()])
        self.assertEqual(payload["observations"][0]["batch_id"], "B-1")

