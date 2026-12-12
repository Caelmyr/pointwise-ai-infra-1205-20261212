"""SQLite recipe registry."""
from decimal import Decimal
import sqlite3

from .contracts import DEFAULT_RECIPE, RecipeConfig, RecipeConflict


class RecipeRegistry:
    def __init__(self, database=":memory:"):
        self.connection = sqlite3.connect(database, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS coating_recipes (
                recipe_version INTEGER PRIMARY KEY,
                positions_json TEXT NOT NULL,
                gauge_limit TEXT NOT NULL,
                slope_limit TEXT NOT NULL,
                material_limit TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        self.connection.commit()

    def close(self):
        self.connection.close()

    def current(self):
        row = self.connection.execute(
            "SELECT * FROM coating_recipes WHERE active = 1 ORDER BY recipe_version DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return self.publish(DEFAULT_RECIPE)
        return self._row(row)

    def _row(self, row):
        import json
        return RecipeConfig(
            recipe_version=row["recipe_version"],
            positions=tuple(json.loads(row["positions_json"])),
            gauge_limit=Decimal(row["gauge_limit"]),
            slope_limit=Decimal(row["slope_limit"]),
            material_limit=Decimal(row["material_limit"]),
        )

    def publish(self, config):
        if config.recipe_version < 1:
            raise ValueError("recipe version must be positive")
        if tuple(config.positions) != ("left", "center", "right"):
            raise ValueError("three-position recipe is required")
        import json
        with self.connection:
            current = self.connection.execute(
                "SELECT recipe_version FROM coating_recipes WHERE active = 1 ORDER BY recipe_version DESC LIMIT 1"
            ).fetchone()
            if current is not None and config.recipe_version <= current["recipe_version"]:
                raise RecipeConflict("recipe version must increase")
            self.connection.execute("UPDATE coating_recipes SET active = 0 WHERE active = 1")
            self.connection.execute(
                """
                INSERT INTO coating_recipes(
                    recipe_version, positions_json, gauge_limit,
                    slope_limit, material_limit, active
                ) VALUES (?, ?, ?, ?, ?, 1)
                """,
                (
                    config.recipe_version,
                    json.dumps(list(config.positions)),
                    format(config.gauge_limit, "f"),
                    format(config.slope_limit, "f"),
                    format(config.material_limit, "f"),
                ),
            )
        return self.current()

    def history(self):
        return tuple(
            self._row(row) for row in self.connection.execute(
                "SELECT * FROM coating_recipes ORDER BY recipe_version"
            ).fetchall()
        )

