"""Thickness observation value objects."""
from dataclasses import dataclass
from decimal import Decimal
from collections.abc import Mapping


class ObservationRejected(ValueError):
    """Raised when an observation cannot be safely represented."""


@dataclass(frozen=True)
class Observation:
    observation_id: str
    batch_id: str
    head_id: str
    lot_id: str
    position: str
    inline_um: Decimal | None
    coupon_um: Decimal | None
    control_residual_um: Decimal | None
    revision: int
    recipe_version: int
    valid: bool

    @property
    def paired_residual(self) -> Decimal | None:
        if not self.valid or self.inline_um is None or self.coupon_um is None:
            return None
        return self.inline_um - self.coupon_um

    def fingerprint(self) -> tuple:
        return (
            self.batch_id,
            self.head_id,
            self.lot_id,
            self.position,
            self.inline_um,
            self.coupon_um,
            self.control_residual_um,
            self.revision,
            self.recipe_version,
            self.valid,
        )

    def payload(self) -> dict:
        return {
            "observation_id": self.observation_id,
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "position": self.position,
            "inline_um": decimal_text(self.inline_um),
            "coupon_um": decimal_text(self.coupon_um),
            "control_residual_um": decimal_text(self.control_residual_um),
            "revision": self.revision,
            "recipe_version": self.recipe_version,
            "valid": self.valid,
        }


@dataclass(frozen=True)
class RejectedObservation:
    observation_id: str
    reason: str
    revision: int | None = None

    def payload(self) -> dict:
        result = {"observation_id": self.observation_id, "reason": self.reason}
        if self.revision is not None:
            result["revision"] = self.revision
        return result


@dataclass(frozen=True)
class IntakeBatch:
    observations: tuple[Observation, ...]
    rejected: tuple[RejectedObservation, ...]
    duplicate_count: int
    superseded: tuple[tuple[str, int], ...]

    def payload(self) -> dict:
        return {
            "observations": [row.payload() for row in self.observations],
            "rejected": [row.payload() for row in self.rejected],
            "duplicate_count": self.duplicate_count,
            "superseded": [
                {"observation_id": observation_id, "revision": revision}
                for observation_id, revision in self.superseded
            ],
        }

    def for_recipe(self, recipe_version: int) -> tuple[Observation, ...]:
        return tuple(
            row for row in self.observations
            if row.recipe_version == recipe_version
        )


def decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value.normalize(), "f")
    return "0" if text in {"-0", "0"} else text


def require_mapping(payload: Mapping | Observation) -> Mapping:
    if isinstance(payload, Mapping):
        return payload
    raise ObservationRejected("observation must be a mapping")

