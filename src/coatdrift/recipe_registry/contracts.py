"""Recipe and diagnostic limit contracts."""
from dataclasses import dataclass
from decimal import Decimal


class RecipeConflict(ValueError):
    """Raised for stale recipe publication."""


@dataclass(frozen=True)
class RecipeConfig:
    recipe_version: int
    positions: tuple[str, ...]
    gauge_limit: Decimal
    slope_limit: Decimal
    material_limit: Decimal

    def payload(self) -> dict:
        return {
            "recipe_version": self.recipe_version,
            "positions": list(self.positions),
            "gauge_limit": format(self.gauge_limit, "f"),
            "slope_limit": format(self.slope_limit, "f"),
            "material_limit": format(self.material_limit, "f"),
        }

    def limits(self) -> tuple[Decimal, Decimal, Decimal]:
        return (self.gauge_limit, self.slope_limit, self.material_limit)

    def valid(self) -> bool:
        return (
            self.recipe_version >= 1
            and self.positions == ("left", "center", "right")
            and all(value >= 0 for value in self.limits())
        )

    def same_thresholds(self, other) -> bool:
        return self.limits() == other.limits()

    def threshold_values(self) -> tuple[str, str, str]:
        return tuple(format(value, "f") for value in self.limits())

    def threshold_map(self) -> dict:
        return dict(zip(("gauge", "slope", "material"), self.threshold_values()))

    def label(self) -> str:
        return f"recipe-{self.recipe_version}"

    def has_safe_limits(self) -> bool:
        return all(value > 0 for value in self.limits())

    def is_three_position(self) -> bool:
        return self.positions == ("left", "center", "right")


DEFAULT_RECIPE = RecipeConfig(
    recipe_version=4,
    positions=("left", "center", "right"),
    gauge_limit=Decimal("2"),
    slope_limit=Decimal("2"),
    material_limit=Decimal("2"),
)

