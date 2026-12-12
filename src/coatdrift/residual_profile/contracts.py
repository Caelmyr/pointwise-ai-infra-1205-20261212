"""Batch profile objects."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class BatchProfile:
    batch_id: str
    head_id: str
    lot_id: str
    recipe_version: int
    raw_residuals: tuple[tuple[str, Decimal], ...]
    corrected_residuals: tuple[tuple[str, Decimal], ...]
    control_residual: Decimal
    center_offset: Decimal
    slope: Decimal
    evidence_ids: tuple[str, ...]

    def as_map(self) -> dict[str, Decimal]:
        return dict(self.corrected_residuals)

    def payload(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "recipe_version": self.recipe_version,
            "raw_residuals": {
                position: format(value, "f")
                for position, value in self.raw_residuals
            },
            "corrected_residuals": {
                position: format(value, "f")
                for position, value in self.corrected_residuals
            },
            "control_residual": format(self.control_residual, "f"),
            "center_offset": format(self.center_offset, "f"),
            "slope": format(self.slope, "f"),
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class ProfileReport:
    recipe_version: int
    profiles: tuple[BatchProfile, ...]
    isolated: tuple[dict, ...]

    def by_batch(self) -> dict[str, BatchProfile]:
        return {profile.batch_id: profile for profile in self.profiles}

    def payload(self) -> dict:
        return {
            "recipe_version": self.recipe_version,
            "batches": [profile.payload() for profile in self.profiles],
            "isolated": list(self.isolated),
        }

