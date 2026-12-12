"""Application service for coating diagnosis and custody."""
from decimal import Decimal
from pathlib import Path
from threading import RLock

from .batch_ledger import BatchLedger, LedgerService
from .coating_intake import CoatingIntake, Observation
from .custody_gateway import CustodyGateway
from .diagnostic_probe import DiagnosticProbe
from .drift_diagnosis import DriftDiagnoser
from .quarantine_office import QuarantineOffice
from .recipe_registry import RecipeBook, RecipeRegistry
from .residual_profile import ResidualProfiler


class Workbench:
    def __init__(self, database=":memory:"):
        self.database = str(database)
        self.lock = RLock()
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.recipe_store = RecipeRegistry(self.database)
        self.recipes = RecipeBook(self.recipe_store)
        self.config = self.recipes.current()
        self.ledger = BatchLedger(self.database)
        self.ledger_service = LedgerService(self.ledger)
        self.intake = CoatingIntake()
        self.profiler = ResidualProfiler()
        self.diagnoser = DriftDiagnoser()
        self.gateway = CustodyGateway(self.ledger)
        self.quarantine = QuarantineOffice(self.ledger)
        self.probe = DiagnosticProbe()

    def close(self):
        self.ledger.close()
        self.recipe_store.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def configure(self, version, gauge_limit="2", slope_limit="2", material_limit="2"):
        with self.lock:
            self.config = self.recipes.configure(
                version, gauge_limit, slope_limit, material_limit
            )
            return {
                "recipe": self.config.payload(),
                "history": [item.payload() for item in self.recipes.history()],
            }

    def ingest(self, payloads):
        if not isinstance(payloads, list):
            raise ValueError("observations must be a list")
        with self.lock:
            intake = self.intake.normalize(payloads)
            inserted, persisted_conflicts = self.ledger_service.save_intake(intake)
            rejected = [item.payload() for item in intake.rejected]
            for observation_id, revision in persisted_conflicts:
                rejected.append({
                    "observation_id": observation_id,
                    "reason": "stored-revision-conflict",
                    "revision": revision,
                })
            return {
                "inserted": inserted,
                "duplicate_count": intake.duplicate_count,
                "rejected": rejected,
                "superseded": [
                    {"observation_id": item, "revision": revision}
                    for item, revision in intake.superseded
                ],
            }

    def records(self):
        result = []
        for row in self.ledger.observation_rows():
            result.append(Observation(
                observation_id=row["observation_id"],
                batch_id=row["batch_id"],
                head_id=row["head_id"],
                lot_id=row["lot_id"],
                position=row["position"],
                inline_um=None if row["inline_um"] is None else Decimal(row["inline_um"]),
                coupon_um=None if row["coupon_um"] is None else Decimal(row["coupon_um"]),
                control_residual_um=(
                    None if row["control_residual_um"] is None
                    else Decimal(row["control_residual_um"])
                ),
                revision=row["revision"],
                recipe_version=row["recipe_version"],
                valid=bool(row["valid"]),
            ))
        return tuple(result)

    def diagnose(self):
        with self.lock:
            profile = self.profiler.report(
                self.records(), self.config.recipe_version
            )
            diagnosis = self.diagnoser.diagnose(profile, self.config)
            self.ledger_service.save_diagnosis(diagnosis)
            return {
                "recipe": self.config.payload(),
                "profile": profile.payload(),
                "diagnosis": diagnosis.payload(),
                "quarantine_policy": self.quarantine.policy(),
                "counts": self.ledger.counts(),
            }

    def current_diagnosis(self):
        """Rebuild the current diagnosis without exposing persistence."""
        profile = self.profiler.report(self.records(), self.config.recipe_version)
        diagnosis = self.diagnoser.diagnose(profile, self.config)
        self.ledger_service.save_diagnosis(diagnosis)
        return diagnosis

    def decide_batch(self, batch_id):
        with self.lock:
            profile = self.profiler.report(self.records(), self.config.recipe_version)
            diagnosis = self.diagnoser.diagnose(profile, self.config)
            self.ledger_service.save_diagnosis(diagnosis)
            return self.gateway.decide_batch(diagnosis, batch_id)

    def claim(self, payload):
        with self.lock:
            # Reading the diagnosis never consumes batch eligibility; it only
            # pins the claim to the current evidence summary.
            current = self.current_diagnosis()
            return self.gateway.claim(
                payload,
                self.config.recipe_version,
                current_diagnosis_digest=current.digest,
                quarantine_office=self.quarantine,
            )

    # -- event quarantine (whole-lot-hold, persisted) -------------------

    def quarantine_policy(self):
        with self.lock:
            return self.quarantine.policy()

    def open_quarantine(self, lot_id, note=""):
        with self.lock:
            diagnosis = self.current_diagnosis()
            return self.quarantine.open_lot_hold(diagnosis, lot_id, note)

    def revise_quarantine(self, lot_id, note=""):
        with self.lock:
            diagnosis = self.current_diagnosis()
            return self.quarantine.revise_lot_hold(diagnosis, lot_id, note)

    def close_quarantine(self, lot_id, note=""):
        with self.lock:
            diagnosis = self.current_diagnosis()
            return self.quarantine.close_lot_hold(diagnosis, lot_id, note)

    def quarantine_orders(self):
        with self.lock:
            return [order.payload() for order in self.quarantine.orders()]

    def quarantine_order(self, order_id):
        with self.lock:
            order = self.quarantine.get_order(order_id)
            if order is None:
                raise KeyError(order_id)
            return order.payload()

    def decisions(self):
        return self.ledger_service.decisions()

    def claims(self):
        return self.ledger_service.claims()

    def snapshot(self):
        return {
            "recipe": self.config.payload(),
            "quarantine_policy": self.quarantine.policy(),
            "quarantine_orders": self.quarantine_orders(),
            "ledger": self.ledger_service.snapshot(),
            "observations": list(self.ledger.observation_rows()),
        }

    def invariants(self, rounds=12, seed=23):
        return self.probe.inspect(self.records(), rounds, seed).payload()

    def history(self):
        return [item.payload() for item in self.recipes.history()]

    def audit(self):
        diagnosis = self.diagnose()
        claims = self.claims()
        decisions = self.decisions()
        released = {item["batch_id"] for item in decisions if item["action"] == "release"}
        active_orders = [
            order for order in self.quarantine_orders() if order["status"] == "active"
        ]
        return {
            "valid": all(
                claim["decision_id"] in {item["decision_id"] for item in decisions}
                for claim in claims
            ),
            "quarantine_policy": self.quarantine.policy()["scope_policy"],
            "active_quarantine_orders": [order["order_id"] for order in active_orders],
            "diagnosis_digest": diagnosis["diagnosis"]["digest"],
            "released_batches": sorted(released),
            "held_batches": sorted(
                item["batch_id"] for item in decisions if item["action"] == "hold"
            ),
            "claim_count": len(claims),
            "counts": diagnosis["counts"],
        }

