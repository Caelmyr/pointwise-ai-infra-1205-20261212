"""Recipe use cases."""
from decimal import Decimal

from .contracts import RecipeConfig


class RecipeBook:
    def __init__(self, repository):
        self.repository = repository

    def current(self):
        return self.repository.current()

    def configure(self, version, gauge_limit="2", slope_limit="2", material_limit="2"):
        config = RecipeConfig(
            recipe_version=int(version),
            positions=("left", "center", "right"),
            gauge_limit=Decimal(str(gauge_limit)),
            slope_limit=Decimal(str(slope_limit)),
            material_limit=Decimal(str(material_limit)),
        )
        return self.repository.publish(config)

    def history(self):
        return self.repository.history()

