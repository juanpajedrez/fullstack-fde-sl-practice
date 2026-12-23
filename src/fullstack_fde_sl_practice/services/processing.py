"""Runs a draft through every automatic step and leaves it waiting for a person."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..config import ClockConfig
from ..models import (
    AuditEntry,
    Draft,
    Flag,
    Quote,
    QuoteLine,
    RoutingResult,
    RoutingStatus,
    State,
)
from ..reference_data import ReferenceData
from ..store import Store
from .duplicates import DuplicateService, lines_key
from .pricing import PricedQuote, PricingService, round2
from .review import ReviewService
from .routing import RoutingService
from .stock import StockCheck, StockService
from .validation import InvalidDraft, ValidationService

SYSTEM = "system"


@dataclass
class BatchResult:
    results: list[RoutingResult] = field(default_factory=list)
    invalid: list[tuple[str | None, str]] = field(default_factory=list)  # (draft_id, problem)


@dataclass
class QuoteProcessor:
    reference: ReferenceData
    clock: ClockConfig
    store: Store
    validation: ValidationService
    duplicates: DuplicateService
    pricing: PricingService
    stock: StockService
    review: ReviewService
    routing: RoutingService

    def process_batch(self, raw_drafts: list[dict]) -> BatchResult:
        """One bad draft does not stop the others."""
        batch = BatchResult()
        for raw in raw_drafts:
            try:
                quote = self.process(raw)
            except InvalidDraft as e:
                batch.invalid.append((_draft_id(raw), str(e)))
            else:
                batch.results.append(RoutingResult.model_validate(quote.model_dump()))
        return batch

    def process(self, raw: dict) -> Quote:
        try:
            draft = self.validation.validate(raw)
            draft_hash = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
            known_hash = self.store.draft_hash(draft.draft_id)
            if known_hash and known_hash != draft_hash:
                raise InvalidDraft("this draft_id was already processed with different content")
        except InvalidDraft as e:
            self.store.add_audit(_entry("draft_refused", _draft_id(raw), comment=str(e)))
            raise
        if known_hash:
            return self.store.get(draft.draft_id)  # same draft sent again: nothing to redo

        quote, entries = self._evaluate(draft)
        self.store.add(quote, draft_hash, lines_key(draft), entries)
        return quote

    def _evaluate(self, draft: Draft) -> tuple[Quote, list[AuditEntry]]:
        entries = [_entry("draft_received", draft.draft_id, after={"rfq_id": draft.rfq_id})]
        common = {
            "draft_id": draft.draft_id,
            "rfq_id": draft.rfq_id,
            "customer_id": draft.customer_id,
            "created_at": draft.created_at,
            "proposed_discount_pct": float(draft.proposed_discount_pct),
        }

        if original := self.duplicates.original_of(draft):
            entries.append(
                _entry("duplicate_detected", draft.draft_id, after={"duplicate_of": original})
            )
            quote = Quote(
                **common,
                status=RoutingStatus.DUPLICATE,
                state=State.DUPLICATE,
                duplicate_of=original,
                routing_reason=f"same RFQ and lines as {original}",
            )
            return quote, entries

        now = self.clock.now()
        today = now.date()
        priced = self.pricing.price(draft, today)
        stock = self.stock.check([line.part_number for line in draft.lines])
        flags = self.review.flags(draft, priced, stock, now)
        region = self.reference.customer_regions[draft.customer_id]
        route = self.routing.route(priced.net_total, priced.effective_discount_pct, region, today)
        specialist = self.routing.available(draft.prepared_by, today)
        for person in (specialist, route.approver):
            if person and not person.covered:
                reason = f"{person.approver_id} is out of office and no backup is available"
                flags.append(Flag(line=None, reason=reason))

        quote = Quote(
            **common,
            status=(
                RoutingStatus.APPROVER_REQUIRED if route.approver else RoutingStatus.SPECIALIST_ONLY
            ),
            state=State.PENDING_SPECIALIST,
            net_total=float(priced.net_total),
            effective_discount_pct=float(round2(priced.effective_discount_pct)),
            specialist_id=specialist.approver_id,
            approver_id=route.approver.approver_id if route.approver else None,
            specialist_review_flags=flags,
            routing_reason=route.reason,
            lines=_quote_lines(draft, priced, stock),
        )
        entries += [
            _entry(
                "priced",
                draft.draft_id,
                after={
                    "net_total": quote.net_total,
                    "effective_discount_pct": quote.effective_discount_pct,
                },
            ),
            _entry("stock_checked", draft.draft_id, after={"available": stock.available}),
            _entry(
                "routed",
                draft.draft_id,
                after={
                    "state": quote.state,
                    "specialist_id": quote.specialist_id,
                    "approver_id": quote.approver_id,
                    "reason": quote.routing_reason,
                    "flags": [flag.model_dump() for flag in flags],
                },
            ),
        ]
        return quote, entries


def _draft_id(raw: object) -> str | None:
    """The ID of a draft that may be malformed."""
    value = raw.get("draft_id") if isinstance(raw, dict) else None
    return str(value) if value else None


def _quote_lines(draft: Draft, priced: PricedQuote, stock: StockCheck) -> list[QuoteLine]:
    lines = []
    for line, price in zip(draft.lines, priced.lines, strict=True):
        reading = stock.readings.get(line.part_number)
        lines.append(
            QuoteLine(
                line=line.line,
                part_number=line.part_number,
                description=line.description,
                quantity=line.quantity,
                unit=line.unit,
                list_price=float(price.list_price),
                unit_price=float(price.unit_price),
                price_source=price.source,
                net_amount=float(price.net_amount),
                stock_by_warehouse=reading.warehouses if reading else None,
                stock_as_of=reading.as_of if reading else None,
            )
        )
    return lines


def _entry(
    action: str, quote_id: str | None, after: dict | None = None, comment: str | None = None
) -> AuditEntry:
    return AuditEntry(
        at=datetime.now(UTC),
        actor=SYSTEM,
        action=action,
        quote_id=quote_id,
        after=after,
        comment=comment,
    )
