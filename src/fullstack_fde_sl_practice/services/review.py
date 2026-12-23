"""What the specialist has to look at before a quote moves on."""

from datetime import datetime, timedelta

from ..config import ReviewPolicy
from ..models import Draft, Flag
from ..reference_data import ReferenceData
from .pricing import LIST_CONTRACT_EXPIRED, PricedQuote
from .stock import StockCheck


class ReviewService:
    def __init__(self, policy: ReviewPolicy, reference: ReferenceData):
        self.policy = policy
        self.reference = reference

    def flags(
        self, draft: Draft, priced: PricedQuote, stock: StockCheck, now: datetime
    ) -> list[Flag]:
        flags = []
        export_age = now - self.reference.exported_at
        if export_age > timedelta(hours=self.policy.export_max_age_hours):
            flags.append(Flag(line=None, reason=f"pricing data is {_hours(export_age)} old"))
        if not stock.available:
            flags.append(Flag(line=None, reason="stock unavailable after retries"))

        for line, price in zip(draft.lines, priced.lines, strict=True):
            product = self.reference.products[line.part_number]
            reasons = []
            if line.extraction_confidence < self.policy.min_extraction_confidence:
                reasons.append(f"extraction confidence {line.extraction_confidence:.2f}")
            if price.source == LIST_CONTRACT_EXPIRED:
                reasons.append("contract price expired, list price used")
            if product.status != "active":
                replacement = f", replaced by {product.replaced_by}" if product.replaced_by else ""
                reasons.append(f"product is {product.status}{replacement}")
            if product.unit != line.unit:
                reasons.append(f"unit {line.unit} does not match catalog unit {product.unit}")
            if stock.available:
                reasons += self._stock_reasons(line.part_number, stock, now)
            flags += [Flag(line=line.line, reason=reason) for reason in reasons]
        return flags

    def _stock_reasons(self, part_number: str, stock: StockCheck, now: datetime) -> list[str]:
        if part_number in stock.not_found:
            return ["part not found in stock API"]
        reading = stock.readings.get(part_number)
        if reading is None:
            return ["stock API returned no reading for this part"]
        reasons = []
        if sum(reading.warehouses.values()) <= 0:
            reasons.append("out of stock in all warehouses")
        age = now - reading.as_of
        if age > timedelta(hours=self.policy.stock_max_age_hours):
            reasons.append(f"stock reading is {_hours(age)} old")
        return reasons


def _hours(age: timedelta) -> str:
    return f"{age.total_seconds() / 3600:.1f} hours"
