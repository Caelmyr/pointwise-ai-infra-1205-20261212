from decimal import Decimal
from tempfile import TemporaryDirectory
import unittest

from coatdrift.recipe_registry import RecipeBook, RecipeConfig, RecipeConflict, RecipeRegistry


def config(version):
    return RecipeConfig(
        version, ("left", "center", "right"),
        Decimal("2"), Decimal("2"), Decimal("2"),
    )


class TestRecipeRegistry(unittest.TestCase):
    def test_default_recipe_is_created(self):
        store = RecipeRegistry()
        self.addCleanup(store.close)
        self.assertEqual(store.current().recipe_version, 4)

    def test_new_recipe_becomes_current(self):
        store = RecipeRegistry()
        self.addCleanup(store.close)
        store.publish(config(4))
        self.assertEqual(store.publish(config(5)).recipe_version, 5)

    def test_stale_recipe_is_rejected(self):
        store = RecipeRegistry()
        self.addCleanup(store.close)
        store.publish(config(5))
        with self.assertRaises(RecipeConflict):
            store.publish(config(4))

    def test_position_contract_is_enforced(self):
        store = RecipeRegistry()
        self.addCleanup(store.close)
        with self.assertRaises(ValueError):
            store.publish(RecipeConfig(4, ("left", "right"), Decimal(2), Decimal(2), Decimal(2)))

    def test_history_preserves_versions(self):
        store = RecipeRegistry()
        self.addCleanup(store.close)
        store.publish(config(4))
        store.publish(config(5))
        self.assertEqual([item.recipe_version for item in store.history()], [4, 5])

    def test_recipe_survives_reopen(self):
        with TemporaryDirectory() as directory:
            path = f"{directory}/recipe.db"
            store = RecipeRegistry(path)
            store.publish(config(5))
            store.close()
            reopened = RecipeRegistry(path)
            self.addCleanup(reopened.close)
            self.assertEqual(RecipeBook(reopened).current().recipe_version, 5)

