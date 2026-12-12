"""Decision and custody value objects."""
from dataclasses import dataclass


class DecisionConflict(ValueError):
    """Raised for stale or incompatible custody actions."""


class QuotaConsumed(DecisionConflict):
    """Raised when a one-time claim quota was already consumed."""


@dataclass(frozen=True)
class BatchDecision:
    decision_id: str
    batch_id: str
    head_id: str
    lot_id: str
    recipe_version: int
    diagnosis_digest: str
    action: str
    reason: str
    created_at: str

    def payload(self) -> dict:
        return {
            "decision_id": self.decision_id,
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "recipe_version": self.recipe_version,
            "diagnosis_digest": self.diagnosis_digest,
            "action": self.action,
            "reason": self.reason,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class DecisionRequest:
    decision_id: str
    batch_id: str
    head_id: str
    lot_id: str

    @classmethod
    def parse(cls, payload):
        values = {
            name: str(payload.get(name, "")).strip()
            for name in ("decision_id", "batch_id", "head_id", "lot_id")
        }
        if not all(values.values()):
            raise DecisionConflict("decision, batch, head and lot are required")
        return cls(**values)

    def payload(self) -> dict:
        return {
            "decision_id": self.decision_id,
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
        }


@dataclass(frozen=True)
class CustodyClaim:
    claim_id: str
    decision_id: str
    batch_id: str
    head_id: str
    lot_id: str
    recipe_version: int
    created_at: str
    request_id: str | None = None

    def payload(self) -> dict:
        result = {
            "claim_id": self.claim_id,
            "decision_id": self.decision_id,
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "recipe_version": self.recipe_version,
            "created_at": self.created_at,
        }
        if self.request_id is not None:
            result["request_id"] = self.request_id
        return result

