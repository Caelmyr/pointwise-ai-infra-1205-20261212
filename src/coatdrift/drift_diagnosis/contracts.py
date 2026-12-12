"""Diagnosis result objects."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class BatchDiagnosis:
    batch_id: str
    head_id: str
    lot_id: str
    classification: str
    control_residual: Decimal
    center_offset: Decimal
    material_offset: Decimal
    slope: Decimal
    evidence_ids: tuple[str, ...]

    @property
    def stable(self) -> bool:
        return self.classification == "stable"

    @property
    def actionable(self) -> bool:
        return self.stable

    def payload(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "head_id": self.head_id,
            "lot_id": self.lot_id,
            "classification": self.classification,
            "control_residual": format(self.control_residual, "f"),
            "center_offset": format(self.center_offset, "f"),
            "material_offset": format(self.material_offset, "f"),
            "slope": format(self.slope, "f"),
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class IncidentDiagnosis:
    recipe_version: int
    batches: tuple[BatchDiagnosis, ...]
    confirmed_actuator_batches: tuple[str, ...]
    gauge_batches: tuple[str, ...]
    lot_risks: tuple[tuple[str, str], ...]
    digest: str

    def by_batch(self) -> dict[str, BatchDiagnosis]:
        return {item.batch_id: item for item in self.batches}

    def risk_for_lot(self, lot_id: str) -> str:
        return dict(self.lot_risks).get(lot_id, "unobserved")

    def payload(self) -> dict:
        return {
            "recipe_version": self.recipe_version,
            "batches": [item.payload() for item in self.batches],
            "confirmed_actuator_batches": list(self.confirmed_actuator_batches),
            "gauge_batches": list(self.gauge_batches),
            "lot_risks": dict(self.lot_risks),
            "digest": self.digest,
        }

