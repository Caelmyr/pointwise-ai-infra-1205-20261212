"""Event quarantine value objects.

The service operates a single, persisted quarantine strategy:
``whole-lot-hold``.  While a shared slurry lot carries an unclosed common
risk, every batch and coating head under that lot is held; other lots keep
their own diagnosis-driven custody path.
"""
from dataclasses import dataclass, field


# Fixed, persisted strategy. The narrow-scope alternative is intentionally
# not implemented: the product commits to one policy so reports, quarantine
# orders and physical claims can never disagree.
WHOLE_LOT_HOLD = "whole-lot-hold"
ACTIVE = "active"
CLOSED = "closed"


class QuarantineConflict(ValueError):
    """Raised when an event quarantine action is not admissible."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class QuarantineCoverage:
    batch_id: str
    head_id: str
    lot_id: str
    recipe_version: int

    def payload(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "recipe_version": self.recipe_version,
        }


@dataclass(frozen=True)
class QuarantineEvent:
    event_id: str
    order_id: str
    event_type: str  # opened | revised | closed
    diagnosis_digest: str
    evidence_ids: tuple[str, ...]
    note: str
    created_at: str

    def payload(self) -> dict:
        return {
            "event_id": self.event_id,
            "order_id": self.order_id,
            "event_type": self.event_type,
            "diagnosis_digest": self.diagnosis_digest,
            "evidence_ids": list(self.evidence_ids),
            "note": self.note,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class QuarantineOrder:
    order_id: str
    lot_id: str
    recipe_version: int
    diagnosis_digest: str
    scope_policy: str
    status: str
    reason: str
    head_ids: tuple[str, ...]
    coverage: tuple[QuarantineCoverage, ...]
    opened_at: str
    closed_at: str | None = None
    events: tuple[QuarantineEvent, ...] = field(default=())

    @property
    def active(self) -> bool:
        return self.status == ACTIVE

    def covers(self, batch_id: str, head_id: str, lot_id: str) -> bool:
        """Whole-lot policy: the hold follows the shared lot identity.

        Every batch and coating head of the held lot is blocked while the
        order is active; the recorded coverage documents the included batch
        set, but enforcement is deliberately lot-wide.
        """
        return self.active and lot_id == self.lot_id

    def recorded_batches(self) -> tuple[str, ...]:
        return tuple(sorted({item.batch_id for item in self.coverage}))

    def payload(self) -> dict:
        return {
            "order_id": self.order_id,
            "lot_id": self.lot_id,
            "recipe_version": self.recipe_version,
            "diagnosis_digest": self.diagnosis_digest,
            "scope_policy": self.scope_policy,
            "status": self.status,
            "reason": self.reason,
            "head_ids": list(self.head_ids),
            "coverage": [item.payload() for item in self.coverage],
            "opened_at": self.opened_at,
            "closed_at": self.closed_at,
            "events": [item.payload() for item in self.events],
        }
