"""Diagnosis application service."""
from decimal import Decimal

from .diagnoser import diagnose_profiles


class DriftDiagnoser:
    def diagnose(self, report, config):
        if report.recipe_version != config.recipe_version:
            raise ValueError("profile and recipe versions differ")
        return diagnose_profiles(
            report,
            gauge_limit=config.gauge_limit,
            slope_limit=config.slope_limit,
            material_limit=config.material_limit,
            lot_watch_limit=Decimal("1"),
        )

