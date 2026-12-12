"""Build deterministic left-center-right residual profiles."""
from decimal import Decimal

from coatdrift.coating_intake import Observation

from .contracts import BatchProfile, ProfileReport


POSITION_ORDER = {"left": 0, "center": 1, "right": 2}


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


def _slope(points):
    if len(points) < 2:
        return Decimal(0)
    x_values = [Decimal(value) for value, _ in points]
    y_values = [value for _, value in points]
    x_mean = sum(x_values, Decimal(0)) / Decimal(len(points))
    y_mean = sum(y_values, Decimal(0)) / Decimal(len(points))
    numerator = sum(
        (x - x_mean) * (y - y_mean)
        for x, y in zip(x_values, y_values)
    )
    denominator = sum((x - x_mean) ** 2 for x in x_values)
    return numerator / denominator if denominator else Decimal(0)


def build_profiles(records: tuple[Observation, ...], recipe_version: int) -> ProfileReport:
    isolated = []
    grouped = {}
    for row in records:
        if row.recipe_version != recipe_version:
            isolated.append({"observation_id": row.observation_id, "reason": "recipe-version"})
            continue
        if not row.valid or row.paired_residual is None:
            isolated.append({"observation_id": row.observation_id, "reason": "invalid-coupon"})
            continue
        grouped.setdefault(row.batch_id, []).append(row)
    profiles = []
    for batch_id in sorted(grouped):
        rows = sorted(
            grouped[batch_id],
            key=lambda item: (POSITION_ORDER[item.position], item.observation_id),
        )
        identity = {(row.head_id, row.lot_id, row.recipe_version) for row in rows}
        if len(identity) != 1:
            isolated.append({"batch_id": batch_id, "reason": "batch-identity-conflict"})
            continue
        by_position = {}
        for row in rows:
            if row.position in by_position:
                isolated.append({
                    "observation_id": row.observation_id,
                    "reason": "duplicate-position",
                })
                continue
            by_position[row.position] = row
        if set(by_position) != set(POSITION_ORDER):
            isolated.append({"batch_id": batch_id, "reason": "incomplete-profile"})
            continue
        ordered = [by_position[name] for name in POSITION_ORDER]
        control = _median([row.control_residual_um for row in ordered])
        corrected = tuple(
            (row.position, row.paired_residual - control)
            for row in ordered
        )
        center_offset = dict(corrected)["center"]
        points = [
            (POSITION_ORDER[position] - 1, value)
            for position, value in corrected
        ]
        profiles.append(BatchProfile(
            batch_id=batch_id,
            head_id=ordered[0].head_id,
            lot_id=ordered[0].lot_id,
            recipe_version=recipe_version,
            raw_residuals=tuple((row.position, row.paired_residual) for row in ordered),
            corrected_residuals=corrected,
            control_residual=control,
            center_offset=center_offset,
            slope=_slope(points),
            evidence_ids=tuple(row.observation_id for row in ordered),
        ))
    return ProfileReport(
        recipe_version=recipe_version,
        profiles=tuple(profiles),
        isolated=tuple(sorted(
            isolated,
            key=lambda item: (
                item["reason"],
                item.get("batch_id", ""),
                item.get("observation_id", ""),
            ),
        )),
    )

