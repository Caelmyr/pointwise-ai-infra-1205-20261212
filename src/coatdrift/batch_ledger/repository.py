"""SQLite persistence for coating observations, decisions and custody."""
from datetime import datetime, timezone
import sqlite3

from .contracts import BatchDecision, CustodyClaim, DecisionConflict


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BatchLedger:
    def __init__(self, database=":memory:"):
        self.connection = sqlite3.connect(database, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS thickness_observations (
                observation_id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                head_id TEXT NOT NULL,
                lot_id TEXT NOT NULL,
                position TEXT NOT NULL,
                inline_um TEXT,
                coupon_um TEXT,
                control_residual_um TEXT,
                revision INTEGER NOT NULL,
                recipe_version INTEGER NOT NULL,
                valid INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS incident_diagnoses (
                recipe_version INTEGER NOT NULL,
                diagnosis_digest TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (recipe_version, diagnosis_digest)
            );
            CREATE TABLE IF NOT EXISTS batch_decisions (
                decision_id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                head_id TEXT NOT NULL,
                lot_id TEXT NOT NULL,
                recipe_version INTEGER NOT NULL,
                diagnosis_digest TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS custody_claims (
                claim_id TEXT PRIMARY KEY,
                decision_id TEXT NOT NULL UNIQUE,
                batch_id TEXT NOT NULL,
                head_id TEXT NOT NULL,
                lot_id TEXT NOT NULL,
                recipe_version INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (decision_id) REFERENCES batch_decisions(decision_id)
            );
            """
        )
        self.connection.commit()

    def close(self):
        self.connection.close()

    def save_observations(self, rows):
        inserted = 0
        with self.connection:
            for row in rows:
                current = self.connection.execute(
                    "SELECT revision FROM thickness_observations WHERE observation_id = ?",
                    (row.observation_id,),
                ).fetchone()
                if current is not None and row.revision < current["revision"]:
                    continue
                self.connection.execute(
                    """
                    INSERT INTO thickness_observations(
                        observation_id, batch_id, head_id, lot_id, position,
                        inline_um, coupon_um, control_residual_um, revision,
                        recipe_version, valid
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(observation_id) DO UPDATE SET
                        batch_id=excluded.batch_id,
                        head_id=excluded.head_id,
                        lot_id=excluded.lot_id,
                        position=excluded.position,
                        inline_um=excluded.inline_um,
                        coupon_um=excluded.coupon_um,
                        control_residual_um=excluded.control_residual_um,
                        revision=excluded.revision,
                        recipe_version=excluded.recipe_version,
                        valid=excluded.valid
                    WHERE excluded.revision >= thickness_observations.revision
                    """,
                    (
                        row.observation_id,
                        row.batch_id,
                        row.head_id,
                        row.lot_id,
                        row.position,
                        None if row.inline_um is None else format(row.inline_um, "f"),
                        None if row.coupon_um is None else format(row.coupon_um, "f"),
                        None if row.control_residual_um is None else format(row.control_residual_um, "f"),
                        row.revision,
                        row.recipe_version,
                        int(row.valid),
                    ),
                )
                inserted += 1
        return inserted

    def observation_rows(self):
        return tuple(dict(row) for row in self.connection.execute(
            "SELECT * FROM thickness_observations ORDER BY observation_id"
        ).fetchall())

    def save_diagnosis(self, diagnosis):
        import json
        with self.connection:
            self.connection.execute(
                """
                INSERT OR IGNORE INTO incident_diagnoses(
                    recipe_version, diagnosis_digest, payload_json, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    diagnosis.recipe_version,
                    diagnosis.digest,
                    json.dumps(diagnosis.payload(), sort_keys=True, separators=(",", ":")),
                    _now(),
                ),
            )

    def issue_decision(
        self,
        decision_id,
        batch_id,
        head_id,
        lot_id,
        recipe_version,
        diagnosis_digest,
        action,
        reason,
    ):
        created_at = _now()
        with self.connection:
            existing = self.get_decision(decision_id)
            if existing is not None:
                if (
                    existing.batch_id != batch_id
                    or existing.head_id != head_id
                    or existing.lot_id != lot_id
                    or existing.action != action
                    or existing.diagnosis_digest != diagnosis_digest
                ):
                    raise DecisionConflict("decision identity collision")
                return existing
            self.connection.execute(
                """
                INSERT INTO batch_decisions(
                    decision_id, batch_id, head_id, lot_id, recipe_version,
                    diagnosis_digest, action, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id, batch_id, head_id, lot_id, recipe_version,
                    diagnosis_digest, action, reason, created_at,
                ),
            )
        return self.get_decision(decision_id)

    def get_decision(self, decision_id):
        row = self.connection.execute(
            "SELECT * FROM batch_decisions WHERE decision_id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            return None
        return BatchDecision(**dict(row))

    def decisions(self):
        return tuple(
            BatchDecision(**dict(row)) for row in self.connection.execute(
                "SELECT * FROM batch_decisions ORDER BY created_at, decision_id"
            ).fetchall()
        )

    def add_claim(self, claim_id, decision_id, recipe_version):
        created_at = _now()
        with self.connection:
            decision = self.get_decision(decision_id)
            if decision is None:
                raise DecisionConflict("unknown decision")
            if decision.recipe_version != recipe_version:
                raise DecisionConflict("decision recipe does not match")
            existing = self.connection.execute(
                "SELECT * FROM custody_claims WHERE decision_id = ?",
                (decision_id,),
            ).fetchone()
            if existing is not None:
                return CustodyClaim(**dict(existing))
            self.connection.execute(
                """
                INSERT INTO custody_claims(
                    claim_id, decision_id, batch_id, head_id, lot_id,
                    recipe_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim_id, decision_id, decision.batch_id, decision.head_id,
                    decision.lot_id, recipe_version, created_at,
                ),
            )
            row = self.connection.execute(
                "SELECT * FROM custody_claims WHERE claim_id = ?",
                (claim_id,),
            ).fetchone()
        return CustodyClaim(**dict(row))

    def claims(self):
        return tuple(
            CustodyClaim(**dict(row)) for row in self.connection.execute(
                "SELECT * FROM custody_claims ORDER BY created_at, claim_id"
            ).fetchall()
        )

    def counts(self):
        return {
            table: self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "thickness_observations",
                "incident_diagnoses",
                "batch_decisions",
                "custody_claims",
            )
        }

