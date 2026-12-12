"""Profile construction service."""
from .profile import build_profiles


class ResidualProfiler:
    def report(self, records, recipe_version):
        values = tuple(records)
        if values and not hasattr(values[0], "paired_residual"):
            raise TypeError("records must be coating observations")
        return build_profiles(values, recipe_version)

