"""Replay, transform and timing probes."""
from decimal import Decimal
from hashlib import sha256
import json
from random import Random
from time import perf_counter
import tracemalloc

from coatdrift.coating_intake import Observation, normalize_observations
from coatdrift.drift_diagnosis import diagnose_profiles
from coatdrift.residual_profile import build_profiles

from .transform import shift_pair


def rebuild(records, recipe_version=4):
    profile = build_profiles(tuple(records), recipe_version)
    diagnosis = diagnose_profiles(profile)
    return profile, diagnosis


def replay_digest(records, recipe_version=4):
    profile, diagnosis = rebuild(records, recipe_version)
    material = {
        "profile": profile.payload(),
        "diagnosis": diagnosis.payload(),
    }
    return sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def stable_replays(records, rounds=12, seed=23):
    baseline = replay_digest(records)
    rng = Random(seed)
    for _ in range(rounds):
        payloads = [row.payload() for row in records]
        rng.shuffle(payloads)
        payloads.extend(payloads[::max(1, len(payloads) // 6)])
        normalized = normalize_observations(payloads).observations
        if replay_digest(normalized) != baseline:
            return False
    return True


def benchmark(count=1500, runs=3):
    size = max(3, ((count + 2) // 3) * 3)
    records = tuple(
        Observation(
            observation_id=f"bench-{index:06d}",
            batch_id=f"batch-{index // 3:05d}",
            head_id="head-a" if index % 2 else "head-b",
            lot_id="lot-bench",
            position=("left", "center", "right")[index % 3],
            inline_um=Decimal(index % 7),
            coupon_um=Decimal(index % 3),
            control_residual_um=Decimal(0),
            revision=1,
            recipe_version=4,
            valid=True,
        )
        for index in range(size)
    )
    timings = []
    digests = []
    tracemalloc.start()
    for _ in range(runs):
        started = perf_counter()
        digests.append(replay_digest(records))
        timings.append(perf_counter() - started)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if len(set(digests)) != 1:
        raise AssertionError("diagnosis digest changed between runs")
    ordered = sorted(timings)
    p95_index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95) - 1))
    return {
        "observations": size,
        "runs": runs,
        "p95_seconds": round(ordered[p95_index], 6),
        "observations_per_second": round(size * runs / max(sum(timings), 1e-9), 2),
        "peak_bytes": peak,
        "digest": digests[0],
    }

