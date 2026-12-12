"""Representative coating incident and bounded probes."""
import json
from pathlib import Path

from .diagnostic_probe import benchmark as run_benchmark
from .diagnostic_probe import stable_replays
from .workbench import Workbench


ROOT = Path(__file__).resolve().parents[2]
INCIDENT = json.loads((ROOT / "examples" / "incident.json").read_text())
INCIDENT_CLOSURE = json.loads(
    (ROOT / "examples" / "incident_closure.json").read_text()
)


def sample(workbench):
    intake = workbench.ingest(INCIDENT)
    report = workbench.diagnose()
    decisions = {}
    for batch_id in ("B-77A", "B-77B", "B-77C", "B-78A"):
        decisions[batch_id] = workbench.decide_batch(batch_id)
    released = decisions["B-78A"]["decision"]
    claim = workbench.claim({
        "decision_id": released["decision_id"],
        "batch_id": released["batch_id"],
        "head_id": released["head_id"],
        "lot_id": released["lot_id"],
    })
    return {
        "intake": intake,
        "diagnosis": report["diagnosis"],
        "decisions": decisions,
        "claim": claim,
        "invariants": workbench.invariants(rounds=4),
        "audit": workbench.audit(),
    }


def _claim_payload(decision, request_id=None, **identity):
    payload = {
        "decision_id": decision["decision_id"],
        "batch_id": decision["batch_id"],
        "head_id": decision["head_id"],
        "lot_id": decision["lot_id"],
    }
    payload.update(identity)
    if request_id is not None:
        payload["request_id"] = request_id
    return payload


def _attempt(workbench, label, payload):
    """Capture an independent custody failure without aborting the run."""
    try:
        workbench.claim(payload)
    except Exception as error:  # noqa: BLE001 - demonstration harness
        return {
            "label": label,
            "rejected": True,
            "reason": getattr(error, "reason", "bad-request"),
            "message": str(error),
        }
    return {"label": label, "rejected": False}


def incident_walkthrough(database=":memory:"):
    """End-to-end whole-lot-hold scenario on the shared business sample."""
    workbench = Workbench(database)
    try:
        workbench.ingest(INCIDENT)
        first_report = workbench.diagnose()
        classes_before = {
            row["batch_id"]: row["classification"]
            for row in first_report["diagnosis"]["batches"]
        }
        lot_risks_before = dict(first_report["diagnosis"]["lot_risks"])
        digest_before = first_report["diagnosis"]["digest"]

        decisions = {
            batch_id: workbench.decide_batch(batch_id)
            for batch_id in ("B-77A", "B-77B", "B-77C", "B-78A")
        }
        # The fixed policy is persisted before any order is issued.
        policy = workbench.quarantine_policy()
        opened = workbench.open_quarantine(
            "lot-77",
            "actuator drift confirmed on head-a; shared lot risk still open",
        )
        order_id = opened["order"]["order_id"]

        # Re-opening the same risk is idempotent, not a silent rewrite.
        reopen = workbench.open_quarantine("lot-77", "duplicate operator request")

        # Other lots follow their own diagnosis: B-78A can still be claimed.
        lot78_claim = workbench.claim(
            _claim_payload(decisions["B-78A"]["decision"], request_id="req-78-1")
        )

        # The order covers every batch and both coating heads of the lot,
        # including batches with their own complete three-point evidence.
        order_coverage = {
            (item["batch_id"], item["head_id"])
            for item in opened["order"]["coverage"]
        }
        order_heads = set(opened["order"]["head_ids"])

        # A release decision alone cannot override the quarantine obligation:
        # even a releasable identity on head-b is physically blocked.
        demo_release = workbench.ledger.issue_decision(
            decision_id="bd-demo-cross-head-release",
            batch_id="B-77C",
            head_id="head-b",
            lot_id="lot-77",
            recipe_version=workbench.config.recipe_version,
            diagnosis_digest=digest_before,
            action="release",
            reason="demo: independent re-check would release",
        )
        cross_head_attempt = _attempt(
            workbench,
            "head-b/lot-77 release decision blocked by whole-lot order",
            _claim_payload(demo_release.payload(), request_id="req-77c-cross"),
        )

        # Independent failure family 1: quarantine enforcement.
        held_attempts = [
            cross_head_attempt,
            _attempt(
                workbench,
                "B-77A blocked although its own decision is release",
                _claim_payload(decisions["B-77A"]["decision"], request_id="req-77a-1"),
            ),
            _attempt(
                workbench,
                "B-77C original mixed-uncertain decision stays batch-held",
                _claim_payload(decisions["B-77C"]["decision"], request_id="req-77c-1"),
            ),
            _attempt(
                workbench,
                "wrong head identity rejected",
                _claim_payload(
                    decisions["B-77A"]["decision"],
                    request_id="req-wrong-head",
                    head_id="head-b",
                ),
            ),
            _attempt(
                workbench,
                "wrong lot identity rejected",
                _claim_payload(
                    decisions["B-77A"]["decision"],
                    request_id="req-wrong-lot",
                    lot_id="lot-78",
                ),
            ),
            _attempt(
                workbench,
                "wrong batch identity rejected",
                _claim_payload(
                    decisions["B-77A"]["decision"],
                    request_id="req-wrong-batch",
                    batch_id="B-77B",
                ),
            ),
        ]

        # Effective evidence arrives as a new revision; the old order is not
        # silently overwritten - an explicit revision event is appended.
        closure_intake = workbench.ingest(INCIDENT_CLOSURE)
        revised = workbench.revise_quarantine(
            "lot-77", "revised three-point coupons for head-b/lot-77"
        )
        second_report = workbench.diagnose()
        classes_after = {
            row["batch_id"]: row["classification"]
            for row in second_report["diagnosis"]["batches"]
        }
        digest_after = second_report["diagnosis"]["digest"]

        # Re-issue decisions against the new evidence summary.
        fresh_decisions = {
            batch_id: workbench.decide_batch(batch_id)
            for batch_id in ("B-77A", "B-77B", "B-77C", "B-78A")
        }

        # Independent failure family 2: stale evidence summary and quota.
        stale_attempt = _attempt(
            workbench,
            "old B-77A decision bound to pre-closure digest rejected",
            _claim_payload(decisions["B-77A"]["decision"], request_id="req-stale-1"),
        )
        # The lot is still held, so the fresh decision is blocked as well.
        fresh_held_attempt = _attempt(
            workbench,
            "fresh B-77A decision still blocked while order is active",
            _claim_payload(
                fresh_decisions["B-77A"]["decision"], request_id="req-77a-2"
            ),
        )

        closing = workbench.close_quarantine(
            "lot-77", "shared lot common risk closed; actuator batch stays held"
        )
        lot77_a_claim = workbench.claim(
            _claim_payload(
                fresh_decisions["B-77A"]["decision"], request_id="req-77a-3"
            )
        )
        lot77_c_claim = workbench.claim(
            _claim_payload(
                fresh_decisions["B-77C"]["decision"], request_id="req-77c-3"
            )
        )
        # B-77B keeps its per-batch hold: closing the shared risk does not
        # release the confirmed actuator-drift batch.
        actuator_still_held = _attempt(
            workbench,
            "B-77B remains on per-batch hold after lot closure",
            _claim_payload(
                fresh_decisions["B-77B"]["decision"], request_id="req-77b-1"
            ),
        )
        duplicate_claim = _attempt(
            workbench,
            "second distinct request for consumed B-77A quota rejected",
            _claim_payload(
                fresh_decisions["B-77A"]["decision"], request_id="req-77a-4"
            ),
        )
        replayed_claim = workbench.claim(
            _claim_payload(
                fresh_decisions["B-77A"]["decision"], request_id="req-77a-3"
            )
        )

        return {
            "strategy": policy,
            "order_scope": {
                "head_ids": sorted(order_heads),
                "coverage": sorted(order_coverage),
            },
            "diagnosis_before": {
                "classifications": classes_before,
                "lot_risks": lot_risks_before,
                "digest": digest_before,
                "gauge_batches": first_report["diagnosis"]["gauge_batches"],
            },
            "order_opened": opened,
            "order_reopen_idempotent": reopen,
            "other_lot_claim": lot78_claim,
            "held_or_identity_failures_before_closure": held_attempts,
            "closure_evidence_intake": closure_intake,
            "order_revised": revised,
            "diagnosis_after": {
                "classifications": classes_after,
                "lot_risks": dict(second_report["diagnosis"]["lot_risks"]),
                "digest": digest_after,
            },
            "stale_diagnosis_failure": stale_attempt,
            "fresh_decision_still_held": fresh_held_attempt,
            "order_closed": closing,
            "claims_after_closure": {
                "B-77A": lot77_a_claim,
                "B-77C": lot77_c_claim,
            },
            "actuator_batch_still_held": actuator_still_held,
            "duplicate_claim_failure": duplicate_claim,
            "idempotent_replay": replayed_claim,
            "orders": workbench.quarantine_orders(),
            "audit": workbench.audit(),
        }
    finally:
        workbench.close()


def fuzz(rounds=12, seed=23):
    workbench = Workbench(":memory:")
    try:
        workbench.ingest(INCIDENT)
        return {
            "observations": len(INCIDENT),
            "rounds": rounds,
            "stable": stable_replays(workbench.records(), rounds, seed),
            "seed": seed,
        }
    finally:
        workbench.close()


def benchmark(observations=1500, runs=3):
    return run_benchmark(observations, runs)


def baseline_contract(database=":memory:"):
    workbench = Workbench(database)
    try:
        workbench.ingest(INCIDENT)
        stable = workbench.decide_batch("B-78A")
        unstable = workbench.decide_batch("B-77B")
        return {
            "stable": stable,
            "unstable": unstable,
            "decisions": workbench.decisions(),
        }
    finally:
        workbench.close()
