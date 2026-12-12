"""Classify drift from preserved spatial profiles."""
from decimal import Decimal
from hashlib import sha256
import json

from coatdrift.residual_profile import ProfileReport

from .contracts import BatchDiagnosis, IncidentDiagnosis


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


def _base_class(profile, gauge_limit, slope_limit, material_limit):
    material_offset = _median(value for _, value in profile.corrected_residuals)
    if abs(profile.control_residual) >= gauge_limit:
        classification = "gauge-bias"
    elif abs(profile.slope) >= slope_limit:
        classification = "actuator-drift"
    elif abs(material_offset) >= material_limit:
        classification = "material-shift"
    else:
        classification = "stable"
    return classification, material_offset


def diagnose_profiles(
    report: ProfileReport,
    gauge_limit=Decimal("2"),
    slope_limit=Decimal("2"),
    material_limit=Decimal("2"),
    lot_watch_limit=Decimal("1"),
) -> IncidentDiagnosis:
    base = []
    for profile in report.profiles:
        classification, material_offset = _base_class(
            profile, gauge_limit, slope_limit, material_limit
        )
        base.append((profile, classification, material_offset))
    actuator_by_lot = {}
    for profile, classification, _ in base:
        if classification == "actuator-drift":
            actuator_by_lot.setdefault(profile.lot_id, set()).add(profile.batch_id)
    lot_states = {}
    diagnosed = []
    for profile, classification, material_offset in base:
        actuator_batches = actuator_by_lot.get(profile.lot_id, set())
        if (
            classification in {"stable", "material-shift"}
            and actuator_batches - {profile.batch_id}
            and abs(material_offset) >= lot_watch_limit
        ):
            classification = "mixed-uncertain"
        diagnosed.append(BatchDiagnosis(
            batch_id=profile.batch_id,
            head_id=profile.head_id,
            lot_id=profile.lot_id,
            classification=classification,
            control_residual=profile.control_residual,
            center_offset=profile.center_offset,
            material_offset=material_offset,
            slope=profile.slope,
            evidence_ids=profile.evidence_ids,
        ))
        current = lot_states.get(profile.lot_id, "closed")
        if classification == "mixed-uncertain":
            current = "uncertain"
        lot_states[profile.lot_id] = current
    for lot_id in actuator_by_lot:
        if lot_states.get(lot_id) != "uncertain":
            lot_states[lot_id] = "actuator-confirmed"
    diagnosed = sorted(diagnosed, key=lambda item: item.batch_id)
    material = {
        "recipe_version": report.recipe_version,
        "batches": [
            {
                "batch_id": item.batch_id,
                "classification": item.classification,
                "slope": format(item.slope, "f"),
                "material_offset": format(item.material_offset, "f"),
                "evidence": list(item.evidence_ids),
            }
            for item in diagnosed
        ],
        "lot_risks": sorted(lot_states.items()),
    }
    digest = sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return IncidentDiagnosis(
        recipe_version=report.recipe_version,
        batches=tuple(diagnosed),
        confirmed_actuator_batches=tuple(sorted(
            item.batch_id for item in diagnosed
            if item.classification == "actuator-drift"
        )),
        gauge_batches=tuple(sorted(
            item.batch_id for item in diagnosed
            if item.classification == "gauge-bias"
        )),
        lot_risks=tuple(sorted(lot_states.items())),
        digest=digest,
    )

