"""Probe use cases."""
from .contracts import ProbeResult
from .replay import rebuild, replay_digest, stable_replays
from .transform import shift_pair


class DiagnosticProbe:
    def inspect(self, records, rounds=12, seed=23):
        records = tuple(records)
        shifted = tuple(shift_pair(row) for row in records)
        shift_ok = replay_digest(records) == replay_digest(shifted)
        reorder_ok = stable_replays(records, rounds, seed)
        return ProbeResult(
            stable=shift_ok and reorder_ok,
            observations=len(records),
            digest=replay_digest(records),
            checks={
                "paired_shift": shift_ok,
                "reorder_replay": reorder_ok,
                "profile_count": len(rebuild(records)[0].profiles),
            },
        )

