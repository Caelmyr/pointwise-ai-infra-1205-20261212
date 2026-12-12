"""Gateway rejection type."""
from dataclasses import dataclass


class CustodyRejected(ValueError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class CustodyScope:
    batch_ids: tuple[str, ...]
    head_ids: tuple[str, ...]
    lot_ids: tuple[str, ...]
    recipe_version: int
    diagnosis_digest: str

    def includes(self, batch_id, head_id, lot_id) -> bool:
        return (
            batch_id in self.batch_ids
            and head_id in self.head_ids
            and lot_id in self.lot_ids
        )

    def payload(self) -> dict:
        return {
            "batch_ids": list(self.batch_ids),
            "head_ids": list(self.head_ids),
            "lot_ids": list(self.lot_ids),
            "recipe_version": self.recipe_version,
            "diagnosis_digest": self.diagnosis_digest,
        }


@dataclass(frozen=True)
class CustodyInspection:
    decision_id: str
    action: str
    reason: str
    claimable: bool
    identity: tuple[str, str, str]

    def payload(self) -> dict:
        return {
            "decision_id": self.decision_id,
            "action": self.action,
            "reason": self.reason,
            "claimable": self.claimable,
            "identity": {
                "batch_id": self.identity[0],
                "head_id": self.identity[1],
                "lot_id": self.identity[2],
            },
        }

    def allowed_identity(self, batch_id, head_id, lot_id) -> bool:
        return self.claimable and self.identity == (batch_id, head_id, lot_id)

    def rejection_reason(self, batch_id, head_id, lot_id) -> str | None:
        if not self.claimable:
            return "batch-held"
        if self.identity != (batch_id, head_id, lot_id):
            return "identity-mismatch"
        return None

