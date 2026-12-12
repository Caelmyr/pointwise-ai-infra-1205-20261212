"""Deterministic replay of diagnosis custody invariants.

The replay exercises the fault families the service must survive: duplicate
and conflicting resends, stale revisions, invalid coupons, paired constant
shifts, shuffled/sharded arrival, recipe-version isolation and the
whole-lot quarantine chain.  It is pure standard library and safe to run
in-memory or against a file database.
"""
from decimal import Decimal

from coatdrift.coating_intake import normalize_observations
from coatdrift.custody_gateway import CustodyRejected
from coatdrift.diagnostic_probe import replay_digest, stable_replays
from coatdrift.diagnostic_probe.transform import shift_pair

from .demo import INCIDENT, INCIDENT_CLOSURE
from .workbench import Workbench


def _observation_payloads():
    return [dict(row) for row in INCIDENT]


def replay_faults(database=":memory:"):
    checks = {}
    workbench = Workbench(database)
    try:
        payloads = _observation_payloads()

        # 1. Identical resend of the same observation/revision counts once.
        #    Within a single batch the normalizer counts duplicates; across
        #    separate calls the ledger treats an identical resend as an
        #    idempotent no-op, so no extra row is ever persisted.
        first = workbench.ingest(payloads)
        in_batch = workbench.ingest([dict(payloads[0]), dict(payloads[0])])
        resent = workbench.ingest(payloads)
        stored_ids = {row.observation_id for row in workbench.records()}
        checks["identical_resend_counts_once"] = (
            first["inserted"] == 12
            and in_batch["duplicate_count"] == 1
            and resent["inserted"] == 0
            and len(stored_ids) == 12
        )

        # 2. A same-revision content conflict is isolated, not merged. A
        #    single-row resend is caught by the ledger's stored-content guard;
        #    a within-batch conflict is caught by the normalizer.
        conflict = dict(payloads[0])
        conflict["inline_um"] = "99"
        rejected = workbench.ingest([conflict])
        in_batch_conflict = workbench.ingest(
            [dict(payloads[1]), {**dict(payloads[1]), "inline_um": "88"}]
        )
        conflict_reasons = {
            item["reason"] for item in rejected["rejected"]
        } | {item["reason"] for item in in_batch_conflict["rejected"]}
        checks["conflicting_resend_is_isolated"] = bool(
            conflict_reasons & {"revision-conflict", "stored-revision-conflict"}
        )
        conflict_row = next(
            row for row in workbench.records() if row.observation_id == "a-left"
        )
        checks["conflict_does_not_overwrite_value"] = conflict_row.inline_um == Decimal("11")

        # 3. A stale revision arriving late never overwrites the newer one.
        #    revision 0 is rejected at parse time; a positive same-revision
        #    change is rejected by the revision-monotonic conflict rule.
        non_positive = dict(payloads[0])
        non_positive["revision"] = 0
        non_positive_result = workbench.ingest([non_positive])
        same_revision_change = dict(payloads[0])
        same_revision_change["inline_um"] = "18"
        same_revision_result = workbench.ingest([same_revision_change])
        checks["stale_revision_rejected"] = (
            any("positive" in item["reason"] for item in non_positive_result["rejected"])
            and any(
                item["reason"] in {"revision-conflict", "stored-revision-conflict"}
                for item in same_revision_result["rejected"]
            )
        )
        current = next(
            row for row in workbench.records() if row.observation_id == "a-left"
        )
        checks["stale_revision_does_not_overwrite"] = (
            current.revision == 1 and current.inline_um == Decimal("11")
        )
        # Persisted monotonic revision: an older revision row arriving late
        # can never win against the already-stored newer revision.
        newer = dict(payloads[0])
        newer["revision"] = 3
        newer["inline_um"] = "19"
        workbench.ingest([newer])
        late_old = dict(payloads[0])
        late_old["revision"] = 2
        late_old["inline_um"] = "40"
        workbench.ingest([late_old])
        persisted = next(
            row for row in workbench.records() if row.observation_id == "a-left"
        )
        checks["late_old_revision_loses_to_newer"] = (
            persisted.revision == 3 and persisted.inline_um == Decimal("19")
        )

        # 4. Invalid coupons are stored but never add usable evidence.
        invalid = dict(payloads[0])
        invalid["observation_id"] = "a-left-invalid"
        invalid["valid"] = False
        workbench.ingest([invalid])
        stored_invalid = next(
            row for row in workbench.records() if row.observation_id == "a-left-invalid"
        )
        checks["invalid_coupon_adds_no_evidence"] = (
            stored_invalid.paired_residual is None
        )

        # 5. Shifting both inline and offline readings by the same constant
        #    leaves paired residuals and the diagnosis digest untouched.
        records = workbench.records()
        shifted = tuple(shift_pair(row, Decimal(250)) for row in records)
        checks["paired_constant_shift_invariant"] = (
            replay_digest(records) == replay_digest(shifted)
        )

        # 6. Out-of-order arrival and different shards converge.
        checks["out_of_order_and_shards_converge"] = stable_replays(
            records, rounds=6, seed=11
        )

        # 7. Old recipe-version evidence is isolated from the current profile.
        old_recipe = dict(payloads[0])
        old_recipe["observation_id"] = "a-left-old-recipe"
        old_recipe["recipe_version"] = 3
        workbench.ingest([old_recipe])
        report = workbench.diagnose()
        isolated_reasons = {
            item["reason"] for item in report["profile"]["isolated"]
        }
        checks["old_recipe_evidence_isolated"] = "recipe-version" in isolated_reasons

        # 8. The three-point profile is never collapsed to one mean: every
        #    diagnosed batch keeps left/center/right residuals.
        checks["three_point_profile_preserved"] = all(
            set(batch["corrected_residuals"]) == {"left", "center", "right"}
            for batch in report["profile"]["batches"]
        )

        # 9. Whole-lot quarantine: the shared lot blocks every head, the
        #    other lot keeps its own custody path. The revision experiment
        #    above intentionally mutated a-left; publish a newer revision
        #    restoring the baseline value so the event starts from the
        #    canonical incident digest.
        restore = dict(payloads[0])
        restore["revision"] = 4
        workbench.ingest([restore])
        workbench.open_quarantine("lot-77")
        decisions = {
            batch_id: workbench.decide_batch(batch_id)["decision"]
            for batch_id in ("B-77A", "B-78A")
        }
        try:
            workbench.claim({
                "decision_id": decisions["B-77A"]["decision_id"],
                "batch_id": "B-77A", "head_id": "head-a",
                "lot_id": "lot-77", "request_id": "fr-whole-lot-held",
            })
            checks["whole_lot_blocks_shared_lot"] = False
        except CustodyRejected as error:
            checks["whole_lot_blocks_shared_lot"] = error.reason == "quarantine-hold"
        other_lot = workbench.claim({
            "decision_id": decisions["B-78A"]["decision_id"],
            "batch_id": "B-78A", "head_id": "head-a",
            "lot_id": "lot-78", "request_id": "fr-other-lot-free",
        })
        checks["other_lot_keeps_own_custody"] = other_lot["accepted"]

        # 10. Effective evidence closes only the affected lot.
        workbench.ingest(INCIDENT_CLOSURE)
        workbench.revise_quarantine("lot-77")
        closed = workbench.close_quarantine("lot-77")
        checks["closure_lifts_only_target_lot"] = (
            closed["order"]["status"] == "closed"
            and closed["order"]["lot_id"] == "lot-77"
        )

        # 11. Viewing diagnosis and planning the event never consumed quota.
        before = len(workbench.claims())
        workbench.diagnose()
        workbench.quarantine_orders()
        checks["read_only_actions_do_not_consume_quota"] = (
            len(workbench.claims()) == before
        )

        return {
            "all_invariants_hold": all(checks.values()),
            "checks": checks,
            "counts": workbench.ledger.counts(),
        }
    finally:
        workbench.close()
