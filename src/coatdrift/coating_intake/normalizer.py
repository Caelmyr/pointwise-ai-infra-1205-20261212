"""Normalize three-position coating observations."""
from decimal import Decimal, InvalidOperation
from collections.abc import Iterable, Mapping

from .contracts import (
    IntakeBatch,
    Observation,
    ObservationRejected,
    RejectedObservation,
    require_mapping,
)


POSITIONS = {"left": -1, "center": 0, "right": 1}
MISSING = {"", "-", "n/a", "null", "none", "unknown", "未知"}


def _required_text(payload, name, default=None):
    value = payload.get(name, default)
    if value is None:
        raise ObservationRejected(f"{name} is required")
    text = str(value).strip()
    if not text:
        raise ObservationRejected(f"{name} is required")
    return text


def _positive_integer(payload, name):
    try:
        value = int(payload[name])
    except (KeyError, TypeError, ValueError) as error:
        raise ObservationRejected(f"{name} must be a positive integer") from error
    if value < 1:
        raise ObservationRejected(f"{name} must be positive")
    return value


def _decimal(value, name, required):
    if value is None:
        if required:
            raise ObservationRejected(f"{name} is missing")
        return None
    text = str(value).strip()
    if text.lower() in MISSING:
        if required:
            raise ObservationRejected(f"{name} is missing")
        return None
    try:
        number = Decimal(text)
    except InvalidOperation as error:
        raise ObservationRejected(f"{name} must be decimal") from error
    if not number.is_finite():
        raise ObservationRejected(f"{name} must be finite")
    return number


def parse_observation(payload: Mapping) -> Observation:
    require_mapping(payload)
    valid_value = payload.get("valid", True)
    if isinstance(valid_value, str):
        valid = valid_value.strip().lower() not in {"false", "0", "no", "masked"}
    else:
        valid = bool(valid_value)
    position = _required_text(payload, "position").lower()
    if position not in POSITIONS:
        raise ObservationRejected("position must be left, center or right")
    return Observation(
        observation_id=_required_text(payload, "observation_id"),
        batch_id=_required_text(payload, "batch_id"),
        head_id=_required_text(payload, "head_id"),
        lot_id=_required_text(payload, "lot_id"),
        position=position,
        inline_um=_decimal(payload.get("inline_um"), "inline_um", valid),
        coupon_um=_decimal(payload.get("coupon_um"), "coupon_um", valid),
        control_residual_um=_decimal(
            payload.get("control_residual_um", "0"),
            "control_residual_um",
            valid,
        ),
        revision=_positive_integer(payload, "revision"),
        recipe_version=_positive_integer(payload, "recipe_version"),
        valid=valid,
    )


def normalize_observations(payloads: Iterable[Mapping | Observation]) -> IntakeBatch:
    selected = {}
    rejected = []
    superseded = []
    duplicates = 0
    for raw in payloads:
        try:
            row = raw if isinstance(raw, Observation) else parse_observation(raw)
        except ObservationRejected as error:
            observation_id = str(raw.get("observation_id", "unknown")) if isinstance(raw, Mapping) else "unknown"
            revision = raw.get("revision") if isinstance(raw, Mapping) else None
            rejected.append(RejectedObservation(observation_id, str(error), revision))
            continue
        current = selected.get(row.observation_id)
        if current is None:
            selected[row.observation_id] = row
        elif row.revision > current.revision:
            superseded.append((current.observation_id, current.revision))
            selected[row.observation_id] = row
        elif row.revision < current.revision:
            rejected.append(RejectedObservation(
                row.observation_id, "stale-revision", row.revision
            ))
        elif row.fingerprint() == current.fingerprint():
            duplicates += 1
        else:
            rejected.append(RejectedObservation(
                row.observation_id, "revision-conflict", row.revision
            ))
    return IntakeBatch(
        observations=tuple(selected[key] for key in sorted(selected)),
        rejected=tuple(sorted(
            rejected,
            key=lambda item: (item.reason, item.observation_id, item.revision or 0),
        )),
        duplicate_count=duplicates,
        superseded=tuple(sorted(superseded)),
    )

