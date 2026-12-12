"""Event quarantine use cases.

A single, persisted policy is supported: ``whole-lot-hold``.  The office
issues append-only event quarantine orders bound to a shared slurry lot,
recipe version and diagnosis digest.  Issued orders are never silently
rewritten: new evidence produces an explicit ``revised`` or ``closed``
event record.
"""
import json
from hashlib import sha256

from .contracts import (
    ACTIVE,
    CLOSED,
    QuarantineConflict,
    QuarantineCoverage,
    QuarantineEvent,
    QuarantineOrder,
    WHOLE_LOT_HOLD,
)


def _digest(material):
    return sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def order_id_for(lot_id, digest):
    return "qo-" + _digest(f"lot:{lot_id}:{digest}")[:20]


class QuarantineOffice:
    def __init__(self, ledger):
        self.ledger = ledger
        self.ensure_policy()

    # -- policy ---------------------------------------------------------

    def ensure_policy(self):
        """Persist the fixed strategy exactly once per database."""
        stored = self.ledger.quarantine_policy()
        if stored is None:
            self.ledger.save_quarantine_policy(WHOLE_LOT_HOLD)
            return WHOLE_LOT_HOLD
        if stored != WHOLE_LOT_HOLD:
            raise QuarantineConflict(
                "policy-conflict",
                f"database is bound to {stored}; cannot switch to {WHOLE_LOT_HOLD}",
            )
        return stored

    def policy(self):
        return {
            "scope_policy": self.ensure_policy(),
            "description": (
                "hold every batch and coating head of a shared slurry lot "
                "until the common risk is closed with effective evidence"
            ),
        }

    # -- hydration ------------------------------------------------------

    def _hydrate(self, row):
        if row is None:
            return None
        coverage = tuple(
            QuarantineCoverage(
                batch_id=item["batch_id"],
                head_id=item["head_id"],
                lot_id=item["lot_id"],
                recipe_version=item["recipe_version"],
            )
            for item in self.ledger.quarantine_scope_rows(row["order_id"])
        )
        events = tuple(
            QuarantineEvent(
                event_id=item["event_id"],
                order_id=item["order_id"],
                event_type=item["event_type"],
                diagnosis_digest=item["diagnosis_digest"],
                evidence_ids=tuple(json.loads(item["evidence_json"])),
                note=item["note"],
                created_at=item["created_at"],
            )
            for item in self.ledger.quarantine_event_rows(row["order_id"])
        )
        return QuarantineOrder(
            order_id=row["order_id"],
            lot_id=row["lot_id"],
            recipe_version=row["recipe_version"],
            diagnosis_digest=row["diagnosis_digest"],
            scope_policy=row["scope_policy"],
            status=row["status"],
            reason=row["reason"],
            head_ids=tuple(json.loads(row["head_ids_json"])),
            coverage=coverage,
            opened_at=row["opened_at"],
            closed_at=row["closed_at"],
            events=events,
        )

    def get_order(self, order_id):
        return self._hydrate(self.ledger.get_quarantine_order(order_id))

    def active_order_for(self, lot_id):
        return self._hydrate(self.ledger.active_quarantine_order(lot_id))

    def orders(self):
        return tuple(
            self._hydrate(row) for row in self.ledger.quarantine_orders()
        )

    # -- mutations ------------------------------------------------------

    def open_lot_hold(self, diagnosis, lot_id, note=""):
        self.ensure_policy()
        diagnosed = {
            item.batch_id: item for item in diagnosis.batches if item.lot_id == lot_id
        }
        if not diagnosed:
            raise QuarantineConflict(
                "unknown-lot", f"lot {lot_id} has no diagnosed batches"
            )
        risk = diagnosis.risk_for_lot(lot_id)
        if risk not in {"uncertain", "actuator-confirmed"}:
            raise QuarantineConflict(
                "risk-not-open",
                f"lot {lot_id} risk is {risk}; no open common risk to hold",
            )
        existing = self.active_order_for(lot_id)
        if existing is not None:
            if (
                existing.recipe_version == diagnosis.recipe_version
                and existing.diagnosis_digest == diagnosis.digest
            ):
                return {"action": "already-open", "order": existing.payload()}
            raise QuarantineConflict(
                "order-already-active",
                f"lot {lot_id} already has active order {existing.order_id}; "
                "revise or close it instead of issuing another order",
            )
        coverage = tuple(
            QuarantineCoverage(
                batch_id=item.batch_id,
                head_id=item.head_id,
                lot_id=item.lot_id,
                recipe_version=diagnosis.recipe_version,
            )
            for item in sorted(diagnosed.values(), key=lambda row: row.batch_id)
        )
        head_ids = tuple(sorted({item.head_id for item in coverage}))
        order_id = order_id_for(lot_id, diagnosis.digest)
        from coatdrift.batch_ledger.repository import _now
        opened_at = _now()
        self.ledger.insert_quarantine_order(
            order_id=order_id,
            lot_id=lot_id,
            recipe_version=diagnosis.recipe_version,
            diagnosis_digest=diagnosis.digest,
            scope_policy=WHOLE_LOT_HOLD,
            status=ACTIVE,
            reason=f"lot-risk:{risk}",
            head_ids=head_ids,
            coverage=[item.payload() for item in coverage],
            opened_at=opened_at,
        )
        evidence_ids = tuple(
            evidence
            for item in coverage
            for evidence in diagnosed[item.batch_id].evidence_ids
        )
        self.ledger.add_quarantine_event(
            event_id="qe-" + _digest(f"{order_id}:opened:{opened_at}")[:20],
            order_id=order_id,
            event_type="opened",
            diagnosis_digest=diagnosis.digest,
            evidence_ids=evidence_ids,
            note=note or f"whole-lot hold opened on {lot_id} ({risk})",
            created_at=opened_at,
        )
        return {"action": "opened", "order": self.get_order(order_id).payload()}

    def revise_lot_hold(self, diagnosis, lot_id, note=""):
        """Record new evidence against an open order without rewriting it.

        The issued order keeps its original diagnosis digest and coverage;
        the new evidence summary and any extra batches are appended as an
        explicit, explainable revision event.
        """
        existing = self.active_order_for(lot_id)
        if existing is None:
            raise QuarantineConflict(
                "no-active-order", f"lot {lot_id} has no active quarantine order"
            )
        if diagnosis.recipe_version != existing.recipe_version:
            raise QuarantineConflict(
                "recipe-mismatch",
                "a recipe change requires a new order, not a revision",
            )
        diagnosed = {
            item.batch_id: item for item in diagnosis.batches if item.lot_id == lot_id
        }
        new_batches = sorted(set(diagnosed) - set(existing.recorded_batches()))
        if new_batches:
            coverage = [
                QuarantineCoverage(
                    batch_id=batch_id,
                    head_id=diagnosed[batch_id].head_id,
                    lot_id=lot_id,
                    recipe_version=diagnosis.recipe_version,
                ).payload()
                for batch_id in new_batches
            ]
            self.ledger.add_quarantine_scope(existing.order_id, coverage)
        from coatdrift.batch_ledger.repository import _now
        created_at = _now()
        evidence_ids = tuple(
            evidence
            for item in diagnosed.values()
            for evidence in item.evidence_ids
        )
        self.ledger.add_quarantine_event(
            event_id="qe-" + _digest(
                f"{existing.order_id}:revised:{created_at}:{diagnosis.digest}"
            )[:20],
            order_id=existing.order_id,
            event_type="revised",
            diagnosis_digest=diagnosis.digest,
            evidence_ids=evidence_ids,
            note=note or (
                f"new evidence attached to open hold on {lot_id}; "
                f"issued order {existing.order_id} left unchanged"
            ),
            created_at=created_at,
        )
        refreshed = self.get_order(existing.order_id)
        return {
            "action": "revised",
            "order": refreshed.payload(),
            "issued_digest_unchanged": existing.diagnosis_digest
            == refreshed.diagnosis_digest,
        }

    def close_lot_hold(self, diagnosis, lot_id, note=""):
        existing = self.active_order_for(lot_id)
        if existing is None:
            raise QuarantineConflict(
                "no-active-order", f"lot {lot_id} has no active quarantine order"
            )
        if diagnosis.recipe_version != existing.recipe_version:
            raise QuarantineConflict(
                "recipe-mismatch",
                "closure evidence must use the order's recipe version",
            )
        if diagnosis.risk_for_lot(lot_id) == "uncertain":
            raise QuarantineConflict(
                "risk-still-open",
                f"lot {lot_id} remains mixed-uncertain; hold cannot be closed",
            )
        diagnosed = {
            item.batch_id: item for item in diagnosis.batches if item.lot_id == lot_id
        }
        if not diagnosed:
            raise QuarantineConflict(
                "no-closure-evidence",
                f"no current evidence for lot {lot_id}",
            )
        from coatdrift.batch_ledger.repository import _now
        closed_at = _now()
        evidence_ids = tuple(
            evidence
            for item in diagnosed.values()
            for evidence in item.evidence_ids
        )
        self.ledger.add_quarantine_event(
            event_id="qe-" + _digest(
                f"{existing.order_id}:closed:{closed_at}:{diagnosis.digest}"
            )[:20],
            order_id=existing.order_id,
            event_type="closed",
            diagnosis_digest=diagnosis.digest,
            evidence_ids=evidence_ids,
            note=note or f"common risk on {lot_id} closed by effective evidence",
            created_at=closed_at,
        )
        self.ledger.close_quarantine_order(existing.order_id, closed_at)
        return {"action": "closed", "order": self.get_order(existing.order_id).payload()}

    # -- custody integration --------------------------------------------

    def blocking_order(self, batch_id, head_id, lot_id):
        """Return the active whole-lot order that blocks this identity."""
        order = self.active_order_for(lot_id)
        if order is not None and order.covers(batch_id, head_id, lot_id):
            return order
        return None
