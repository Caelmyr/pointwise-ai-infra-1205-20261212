"""SQLite persistence for coating observations, decisions and custody."""
from datetime import datetime, timezone
import sqlite3

from .contracts import BatchDecision, CustodyClaim, DecisionConflict, QuotaConsumed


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
                request_id TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (decision_id) REFERENCES batch_decisions(decision_id)
            );
            CREATE TABLE IF NOT EXISTS quarantine_policy (
                policy_key TEXT PRIMARY KEY,
                scope_policy TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS quarantine_orders (
                order_id TEXT PRIMARY KEY,
                lot_id TEXT NOT NULL,
                recipe_version INTEGER NOT NULL,
                diagnosis_digest TEXT NOT NULL,
                scope_policy TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                head_ids_json TEXT NOT NULL,
                opened_at TEXT NOT NULL,
                closed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS quarantine_scope (
                order_id TEXT NOT NULL,
                batch_id TEXT NOT NULL,
                head_id TEXT NOT NULL,
                lot_id TEXT NOT NULL,
                recipe_version INTEGER NOT NULL,
                PRIMARY KEY (order_id, batch_id, head_id),
                FOREIGN KEY (order_id) REFERENCES quarantine_orders(order_id)
            );
            CREATE TABLE IF NOT EXISTS quarantine_events (
                event_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                sequence_no INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                diagnosis_digest TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (order_id) REFERENCES quarantine_orders(order_id)
            );
            """
        )
        self._migrate_claim_request_id()
        self.connection.commit()

    def _migrate_claim_request_id(self):
        columns = {
            row["name"] for row in self.connection.execute(
                "PRAGMA table_info(custody_claims)"
            ).fetchall()
        }
        if "request_id" not in columns:
            self.connection.execute(
                "ALTER TABLE custody_claims ADD COLUMN request_id TEXT"
            )

    def close(self):
        self.connection.close()

    def save_observations(self, rows):
        inserted, _conflicts = self.save_observations_with_conflicts(rows)
        return inserted

    def save_observations_with_conflicts(self, rows):
        inserted = 0
        conflicts = []
        with self.connection:
            for row in rows:
                current = self.connection.execute(
                    "SELECT * FROM thickness_observations WHERE observation_id = ?",
                    (row.observation_id,),
                ).fetchone()
                if current is not None:
                    # A late older revision can never overwrite newer evidence.
                    if row.revision < current["revision"]:
                        continue
                    if row.revision == current["revision"]:
                        if self._same_observation_content(current, row):
                            # Identical same-revision resend: idempotent no-op.
                            continue
                        # Same revision, different content: isolate, do not
                        # silently overwrite the stored evidence.
                        conflicts.append((row.observation_id, row.revision))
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
                    WHERE excluded.revision > thickness_observations.revision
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
        return inserted, tuple(conflicts)

    @staticmethod
    def _same_observation_content(stored, row):
        return (
            stored["batch_id"] == row.batch_id
            and stored["head_id"] == row.head_id
            and stored["lot_id"] == row.lot_id
            and stored["position"] == row.position
            and stored["inline_um"] == (
                None if row.inline_um is None else format(row.inline_um, "f")
            )
            and stored["coupon_um"] == (
                None if row.coupon_um is None else format(row.coupon_um, "f")
            )
            and stored["control_residual_um"] == (
                None if row.control_residual_um is None
                else format(row.control_residual_um, "f")
            )
            and stored["recipe_version"] == row.recipe_version
            and bool(stored["valid"]) == bool(row.valid)
        )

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

    def add_claim(self, claim_id, decision_id, recipe_version, request_id=None):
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
                stored = CustodyClaim(**dict(existing))
                # A retried, client-identified request replays its own
                # receipt, and a bare identical request keeps the legacy
                # idempotent replay; a fresh request against a consumed
                # quota is explicitly refused.
                if request_id is None or stored.request_id == request_id:
                    return stored
                raise QuotaConsumed("claim quota already consumed")
            self.connection.execute(
                """
                INSERT INTO custody_claims(
                    claim_id, decision_id, batch_id, head_id, lot_id,
                    recipe_version, request_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim_id, decision_id, decision.batch_id, decision.head_id,
                    decision.lot_id, recipe_version, request_id, created_at,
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

    def save_quarantine_policy(self, scope_policy):
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO quarantine_policy(policy_key, scope_policy, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(policy_key) DO UPDATE SET scope_policy = excluded.scope_policy
                """,
                ("event-quarantine", scope_policy, _now()),
            )

    def quarantine_policy(self):
        row = self.connection.execute(
            "SELECT scope_policy FROM quarantine_policy WHERE policy_key = ?",
            ("event-quarantine",),
        ).fetchone()
        return None if row is None else row["scope_policy"]

    def insert_quarantine_order(
        self, order_id, lot_id, recipe_version, diagnosis_digest,
        scope_policy, status, reason, head_ids, coverage, opened_at,
    ):
        import json
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO quarantine_orders(
                    order_id, lot_id, recipe_version, diagnosis_digest,
                    scope_policy, status, reason, head_ids_json,
                    opened_at, closed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    order_id, lot_id, recipe_version, diagnosis_digest,
                    scope_policy, status, reason, json.dumps(list(head_ids)),
                    opened_at,
                ),
            )
            self.connection.executemany(
                """
                INSERT INTO quarantine_scope(
                    order_id, batch_id, head_id, lot_id, recipe_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (order_id, item["batch_id"], item["head_id"],
                     item["lot_id"], item["recipe_version"])
                    for item in coverage
                ],
            )

    def add_quarantine_scope(self, order_id, coverage):
        with self.connection:
            self.connection.executemany(
                """
                INSERT OR IGNORE INTO quarantine_scope(
                    order_id, batch_id, head_id, lot_id, recipe_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (order_id, item["batch_id"], item["head_id"],
                     item["lot_id"], item["recipe_version"])
                    for item in coverage
                ],
            )

    def close_quarantine_order(self, order_id, closed_at):
        with self.connection:
            self.connection.execute(
                """
                UPDATE quarantine_orders
                SET status = 'closed', closed_at = ?
                WHERE order_id = ?
                """,
                (closed_at, order_id),
            )

    def add_quarantine_event(
        self, event_id, order_id, event_type,
        diagnosis_digest, evidence_ids, note, created_at,
    ):
        import json
        with self.connection:
            next_sequence = self.connection.execute(
                "SELECT COALESCE(MAX(sequence_no), 0) + 1 FROM quarantine_events WHERE order_id = ?",
                (order_id,),
            ).fetchone()[0]
            self.connection.execute(
                """
                INSERT INTO quarantine_events(
                    event_id, order_id, sequence_no, event_type,
                    diagnosis_digest, evidence_json, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id, order_id, next_sequence, event_type,
                    diagnosis_digest, json.dumps(list(evidence_ids)),
                    note, created_at,
                ),
            )

    def get_quarantine_order(self, order_id):
        row = self.connection.execute(
            "SELECT * FROM quarantine_orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        return None if row is None else dict(row)

    def active_quarantine_order(self, lot_id):
        row = self.connection.execute(
            """
            SELECT * FROM quarantine_orders
            WHERE lot_id = ? AND status = 'active'
            ORDER BY opened_at DESC, order_id DESC LIMIT 1
            """,
            (lot_id,),
        ).fetchone()
        return None if row is None else dict(row)

    def quarantine_scope_rows(self, order_id):
        return tuple(
            dict(row) for row in self.connection.execute(
                """
                SELECT * FROM quarantine_scope
                WHERE order_id = ?
                ORDER BY batch_id, head_id
                """,
                (order_id,),
            ).fetchall()
        )

    def quarantine_event_rows(self, order_id):
        return tuple(
            dict(row) for row in self.connection.execute(
                """
                SELECT * FROM quarantine_events
                WHERE order_id = ?
                ORDER BY sequence_no
                """,
                (order_id,),
            ).fetchall()
        )

    def quarantine_orders(self):
        return tuple(
            dict(row) for row in self.connection.execute(
                "SELECT * FROM quarantine_orders ORDER BY opened_at, order_id"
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
                "quarantine_orders",
                "quarantine_scope",
                "quarantine_events",
            )
        }

