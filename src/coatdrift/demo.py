"""Representative coating incident and bounded probes."""
import json
from pathlib import Path

from .diagnostic_probe import benchmark as run_benchmark
from .diagnostic_probe import stable_replays
from .workbench import Workbench


INCIDENT = json.loads(
    (Path(__file__).resolve().parents[2] / "examples" / "incident.json").read_text()
)


def sample(workbench):
    intake = workbench.ingest(INCIDENT)
    report = workbench.diagnose()
    decisions = {}
    for batch_id in ("B-77A", "B-77B", "B-77C", "B-78A"):
        decisions[batch_id] = workbench.decide_batch(batch_id)
    released = decisions["B-78A"]["decision"]
    claim = workbench.claim({
        "decision_id": released["decision_id"],
        "batch_id": released["batch_id"],
        "head_id": released["head_id"],
        "lot_id": released["lot_id"],
    })
    return {
        "intake": intake,
        "diagnosis": report["diagnosis"],
        "decisions": decisions,
        "claim": claim,
        "invariants": workbench.invariants(rounds=4),
        "audit": workbench.audit(),
    }


def fuzz(rounds=12, seed=23):
    workbench = Workbench(":memory:")
    try:
        workbench.ingest(INCIDENT)
        return {
            "observations": len(INCIDENT),
            "rounds": rounds,
            "stable": stable_replays(workbench.records(), rounds, seed),
            "seed": seed,
        }
    finally:
        workbench.close()


def benchmark(observations=1500, runs=3):
    return run_benchmark(observations, runs)


def baseline_contract(database=":memory:"):
    workbench = Workbench(database)
    try:
        workbench.ingest(INCIDENT)
        stable = workbench.decide_batch("B-78A")
        unstable = workbench.decide_batch("B-77B")
        return {
            "stable": stable,
            "unstable": unstable,
            "decisions": workbench.decisions(),
        }
    finally:
        workbench.close()

