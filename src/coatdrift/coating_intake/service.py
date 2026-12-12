"""Observation intake use cases."""
from .normalizer import normalize_observations


class CoatingIntake:
    def normalize(self, payloads):
        return normalize_observations(payloads)

    def ingest(self, payloads):
        return self.normalize(payloads).payload()

