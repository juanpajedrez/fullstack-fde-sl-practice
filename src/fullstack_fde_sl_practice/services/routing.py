"""Steps 6 and 7: which approval tier applies, and which person fills it today."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..config import ApprovalPolicy
from ..reference_data import ReferenceData


class PolicyError(Exception):
    """The policy file does not fit the reference data."""


@dataclass(frozen=True)
class Assignment:
    approver_id: str
    covered: bool = True  # False when this person is out and nobody can stand in


@dataclass(frozen=True)
class Route:
    approver: Assignment | None  # None: the specialist's sign-off is enough
    reason: str


class RoutingService:
    def __init__(self, policy: ApprovalPolicy, reference: ReferenceData):
        self.policy = policy
        self.reference = reference
        self._check_policy()

    def _check_policy(self) -> None:
        """Fail at startup, not on the first quote that needs a missing approver."""
        p = self.policy
        ids = {p.vp.id, *p.regional_managers.values(), *p.backups, *p.backups.values()}
        problems = [f"unknown approver {i}" for i in sorted(ids - self.reference.approvers.keys())]
        uncovered = set(self.reference.customer_regions.values()) - p.regional_managers.keys()
        problems += [f"no regional manager for {region}" for region in sorted(uncovered)]
        if problems:
            raise PolicyError("; ".join(problems))

    def route(
        self, net_total: Decimal, effective_discount_pct: Decimal, region: str, today: date
    ) -> Route:
        p = self.policy
        if effective_discount_pct > p.manager_threshold:
            required, reason = p.vp.id, f"effective discount over {p.manager_threshold}%"
        elif effective_discount_pct > p.specialist_threshold:
            required = p.regional_managers[region]
            reason = f"effective discount over {p.specialist_threshold}%"
        elif net_total >= p.net_total_threshold:
            required = p.regional_managers[region]
            reason = f"net total at or above ${p.net_total_threshold:,}"
        else:
            return Route(None, "within specialist limits")

        assignment = self.available(required, today)
        if assignment.approver_id != required:
            reason += f"; {required} is out of office, routed to {assignment.approver_id}"
        return Route(assignment, reason)

    def available(self, approver_id: str, today: date) -> Assignment:
        """Follow backups until someone is in. If nobody is, stay with the original person."""
        current, seen = approver_id, set()
        while current and current not in seen:
            person = self.reference.approvers[current]
            if not person.is_out(today):
                return Assignment(current)
            seen.add(current)
            current = self.policy.backups.get(current) or person.backup_id
        return Assignment(approver_id, covered=False)
