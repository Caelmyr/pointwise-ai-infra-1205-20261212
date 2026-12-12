"""Batch ledger use cases."""


class LedgerService:
    def __init__(self, repository):
        self.repository = repository

    def save_intake(self, intake):
        inserted, conflicts = self.repository.save_observations_with_conflicts(
            intake.observations
        )
        return inserted, conflicts

    def save_diagnosis(self, diagnosis):
        self.repository.save_diagnosis(diagnosis)

    def decisions(self):
        return [item.payload() for item in self.repository.decisions()]

    def claims(self):
        return [item.payload() for item in self.repository.claims()]

    def snapshot(self):
        return {
            "counts": self.repository.counts(),
            "decisions": self.decisions(),
            "claims": self.claims(),
        }

