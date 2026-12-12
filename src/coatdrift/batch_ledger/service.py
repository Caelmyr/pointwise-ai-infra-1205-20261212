"""Batch ledger use cases."""


class LedgerService:
    def __init__(self, repository):
        self.repository = repository

    def save_intake(self, intake):
        return self.repository.save_observations(intake.observations)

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

