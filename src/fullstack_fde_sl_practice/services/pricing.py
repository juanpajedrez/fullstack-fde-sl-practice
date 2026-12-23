"""Steps 2, 3 and 5: contract or list price, proposed discount, effective discount."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ..models import Draft
from ..reference_data import ReferenceData

CENT = Decimal("0.01")
CONTRACT = "contract"
LIST = "list"
LIST_CONTRACT_EXPIRED = "list (contract expired)"


def round2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PricedLine:
    line: int
    list_price: Decimal
    unit_price: Decimal  # before the proposed discount
    source: str
    net_amount: Decimal


@dataclass(frozen=True)
class PricedQuote:
    lines: list[PricedLine]
    net_total: Decimal  # rounded to cents: the amount quoted
    effective_discount_pct: Decimal  # unrounded, so 15.004% is still over 15%


class PricingService:
    def __init__(self, reference: ReferenceData):
        self.reference = reference

    def unit_price(self, customer_id: str, part_number: str, today: date) -> tuple[Decimal, str]:
        contracts = self.reference.contracts.get((customer_id, part_number), [])
        valid = [c for c in contracts if c.valid_from <= today <= c.valid_to]
        if valid:
            return max(valid, key=lambda c: c.valid_from).price, CONTRACT
        expired = any(c.valid_to < today for c in contracts)
        list_price = self.reference.products[part_number].list_price
        return list_price, LIST_CONTRACT_EXPIRED if expired else LIST

    def price(self, draft: Draft, today: date) -> PricedQuote:
        keep = 1 - draft.proposed_discount_pct / 100
        lines, net, at_list = [], Decimal(0), Decimal(0)
        for line in draft.lines:
            list_price = self.reference.products[line.part_number].list_price
            unit_price, source = self.unit_price(draft.customer_id, line.part_number, today)
            amount = unit_price * line.quantity * keep
            net += amount
            at_list += list_price * line.quantity
            lines.append(PricedLine(line.line, list_price, unit_price, source, round2(amount)))
        # Multiply before dividing so that an exact 15% stays exactly 15.
        effective = (at_list - net) * 100 / at_list if at_list else Decimal(0)
        return PricedQuote(lines, round2(net), effective)
