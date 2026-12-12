"""Probe result object."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ProbeResult:
    stable: bool
    observations: int
    digest: str
    checks: dict

    def payload(self) -> dict:
        return {
            "stable": self.stable,
            "observations": self.observations,
            "digest": self.digest,
            "checks": dict(self.checks),
        }

    def all_checks_pass(self) -> bool:
        return self.stable and all(bool(value) for value in self.checks.values())

    def check_names(self) -> tuple[str, ...]:
        return tuple(sorted(self.checks))

    def failed_checks(self) -> tuple[str, ...]:
        return tuple(sorted(name for name, value in self.checks.items() if not value))

    def check_count(self) -> int:
        return len(self.checks)

