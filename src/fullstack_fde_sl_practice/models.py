"""Data shapes shared by the services."""

from decimal import Decimal
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, Field


class DraftLine(BaseModel):
    line: int = Field(ge=1)
    part_number: str = Field(min_length=1)
    description: str = ""
    quantity: int = Field(gt=0)
    unit: str = Field(min_length=1)
    extraction_confidence: float = Field(ge=0, le=1)


class Draft(BaseModel):
    draft_id: str = Field(min_length=1)
    rfq_id: str = Field(min_length=1)
    customer_id: str
    created_at: AwareDatetime
    prepared_by: str
    proposed_discount_pct: Decimal = Field(ge=0, le=100)
    lines: list[DraftLine] = Field(min_length=1)
    note: str | None = None


class RoutingStatus(StrEnum):
    """How the quote was routed. Fixed once processed."""

    SPECIALIST_ONLY = "specialist_only"
    APPROVER_REQUIRED = "approver_required"
    DUPLICATE = "duplicate"


class State(StrEnum):
    """Where the quote is in the human workflow."""

    PENDING_SPECIALIST = "pending_specialist"
    PENDING_APPROVER = "pending_approver"
    APPROVED = "approved"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"


class Flag(BaseModel):
    line: int | None
    reason: str


class RoutingResult(BaseModel):
    """One entry of outputs/routing_results.json."""

    draft_id: str
    status: RoutingStatus
    net_total: float | None = None
    effective_discount_pct: float | None = None
    approver_id: str | None = None
    specialist_review_flags: list[Flag] = []
    duplicate_of: str | None = None


class QuoteLine(BaseModel):
    line: int
    part_number: str
    description: str
    quantity: int
    unit: str
    list_price: float
    unit_price: float
    price_source: str
    net_amount: float
    stock_by_warehouse: dict[str, int] | None = None
    stock_as_of: AwareDatetime | None = None


class Quote(RoutingResult):
    """The stored quote: the routing result plus what an approver needs to decide."""

    rfq_id: str
    customer_id: str
    created_at: AwareDatetime
    proposed_discount_pct: float
    specialist_id: str | None = None
    routing_reason: str
    lines: list[QuoteLine] = []
    state: State

    @property
    def assignee(self) -> str | None:
        """The one person who can decide right now."""
        return {
            State.PENDING_SPECIALIST: self.specialist_id,
            State.PENDING_APPROVER: self.approver_id,
        }.get(self.state)


class AuditEntry(BaseModel):
    at: AwareDatetime
    actor: str
    action: str
    quote_id: str | None
    before: dict | None = None
    after: dict | None = None
    comment: str | None = None
