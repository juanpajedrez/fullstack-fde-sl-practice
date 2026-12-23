"""Steps 8 to 10: a person decides, the decision is logged, the quote moves on."""

from datetime import UTC, datetime
from enum import StrEnum

from ..models import AuditEntry, Quote, State
from ..store import Store


class Decision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class QuoteNotFound(Exception):
    pass


class NotAssigned(Exception):
    pass


class NotPending(Exception):
    pass


class DecisionService:
    def __init__(self, store: Store):
        self.store = store

    def decide(
        self, draft_id: str, actor_id: str, decision: Decision, comment: str | None = None
    ) -> Quote:
        quote = self.store.get(draft_id)
        if quote is None:
            raise QuoteNotFound(f"quote {draft_id} not found")
        if quote.assignee is None:
            raise NotPending(f"quote {draft_id} is {quote.state}; no decision is pending")
        if actor_id != quote.assignee:
            raise NotAssigned(f"quote {draft_id} is not waiting for {actor_id}")

        if decision is Decision.REJECT:
            new = State.REJECTED
        elif quote.state is State.PENDING_SPECIALIST and quote.approver_id:
            new = State.PENDING_APPROVER
        else:
            new = State.APPROVED

        entry = AuditEntry(
            at=datetime.now(UTC),
            actor=actor_id,
            action=decision,
            quote_id=draft_id,
            before={"state": quote.state},
            after={"state": new},
            comment=comment,
        )
        if not self.store.transition(draft_id, quote.state, new, entry):
            raise NotPending(f"quote {draft_id} was just decided by another request")
        return quote.model_copy(update={"state": new})
