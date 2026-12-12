"""Observation transformations for deterministic replay."""
from dataclasses import replace
from decimal import Decimal


def shift_pair(observation, amount=Decimal(100)):
    return replace(
        observation,
        inline_um=None if observation.inline_um is None else observation.inline_um + amount,
        coupon_um=None if observation.coupon_um is None else observation.coupon_um + amount,
    )


def partition(items, cuts):
    values = tuple(items)
    result = []
    start = 0
    for width in cuts:
        if width < 0:
            raise ValueError("partition width cannot be negative")
        result.append(values[start:start + width])
        start += width
    if start < len(values):
        result.append(values[start:])
    return tuple(result)


def flatten(groups):
    return tuple(item for group in groups for item in group)

