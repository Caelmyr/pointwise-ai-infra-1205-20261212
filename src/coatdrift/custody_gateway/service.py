"""Per-batch custody decisions and claim checks."""
from hashlib import sha256

from coatdrift.batch_ledger import DecisionConflict, DecisionRequest, QuotaConsumed

from .contracts import CustodyInspection, CustodyRejected, CustodyScope


def _decision_id(batch_id, digest):
    material = f"batch:{batch_id}:{digest}".encode("utf-8")
    return "bd-" + sha256(material).hexdigest()[:20]


class CustodyGateway:
    def __init__(self, ledger):
        self.ledger = ledger

    def decide_batch(self, diagnosis, batch_id):
        diagnosed = diagnosis.by_batch().get(batch_id)
        if diagnosed is None:
            raise CustodyRejected("unknown-batch", "batch has no complete profile")
        action = "release" if diagnosed.stable else "hold"
        reason = "stable-profile" if diagnosed.stable else diagnosed.classification
        decision = self.ledger.issue_decision(
            decision_id=_decision_id(batch_id, diagnosis.digest),
            batch_id=diagnosed.batch_id,
            head_id=diagnosed.head_id,
            lot_id=diagnosed.lot_id,
            recipe_version=diagnosis.recipe_version,
            diagnosis_digest=diagnosis.digest,
            action=action,
            reason=reason,
        )
        return {
            "action": action,
            "decision": decision.payload(),
        }

    def claim(
        self,
        payload,
        current_recipe_version,
        current_diagnosis_digest=None,
        quarantine_office=None,
    ):
        request = DecisionRequest.parse(payload)
        request_id = (
            str(payload["request_id"]).strip()
            if payload.get("request_id") not in (None, "")
            else None
        )
        decision = self.ledger.get_decision(request.decision_id)
        if decision is None:
            raise CustodyRejected("unknown-decision", "decision does not exist")
        if decision.action != "release":
            raise CustodyRejected("batch-held", "decision does not permit release")
        if decision.recipe_version != current_recipe_version:
            raise CustodyRejected("recipe-mismatch", "decision belongs to another recipe")
        if (
            request.batch_id != decision.batch_id
            or request.head_id != decision.head_id
            or request.lot_id != decision.lot_id
        ):
            raise CustodyRejected("identity-mismatch", "batch, head and lot must match decision")
        # A decision bound to an older diagnosis digest cannot be claimed:
        # the evidence basis has moved on and a fresh decision is required.
        if (
            current_diagnosis_digest is not None
            and decision.diagnosis_digest != current_diagnosis_digest
        ):
            raise CustodyRejected(
                "stale-diagnosis",
                "decision is bound to a superseded diagnosis summary",
            )
        # Independent custody obligation: the event quarantine order blocks
        # physical release even when the per-batch decision is a release.
        if quarantine_office is not None:
            order = quarantine_office.blocking_order(
                decision.batch_id, decision.head_id, decision.lot_id
            )
            if order is not None:
                raise CustodyRejected(
                    "quarantine-hold",
                    f"quarantine order {order.order_id} holds lot {order.lot_id} "
                    f"under policy {order.scope_policy}",
                )
        claim_id = "cc-" + sha256(request.decision_id.encode("utf-8")).hexdigest()[:20]
        try:
            claim = self.ledger.add_claim(
                claim_id,
                request.decision_id,
                current_recipe_version,
                request_id,
            )
        except QuotaConsumed as error:
            raise CustodyRejected("quota-consumed", str(error)) from error
        except DecisionConflict as error:
            raise CustodyRejected("claim-conflict", str(error)) from error
        return {
            "accepted": True,
            "claim": claim.payload(),
            "decision": decision.payload(),
        }

    def inspect(self, decision_id):
        decision = self.ledger.get_decision(decision_id)
        if decision is None:
            raise CustodyRejected("unknown-decision", "decision does not exist")
        return CustodyInspection(
            decision_id=decision.decision_id,
            action=decision.action,
            reason=decision.reason,
            claimable=decision.action == "release",
            identity=(decision.batch_id, decision.head_id, decision.lot_id),
        ).payload()

    def scope_for(self, diagnosis):
        rows = diagnosis.batches
        return CustodyScope(
            batch_ids=tuple(sorted(item.batch_id for item in rows)),
            head_ids=tuple(sorted({item.head_id for item in rows})),
            lot_ids=tuple(sorted({item.lot_id for item in rows})),
            recipe_version=diagnosis.recipe_version,
            diagnosis_digest=diagnosis.digest,
        ).payload()

    def decision_action(self, decision_id):
        decision = self.ledger.get_decision(decision_id)
        if decision is None:
            raise CustodyRejected("unknown-decision", "decision does not exist")
        return {"decision_id": decision_id, "action": decision.action}

    def decision_reason(self, decision_id):
        decision = self.ledger.get_decision(decision_id)
        if decision is None:
            raise CustodyRejected("unknown-decision", "decision does not exist")
        return decision.reason

