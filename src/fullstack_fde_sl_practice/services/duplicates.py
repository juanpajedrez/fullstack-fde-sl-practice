"""Spot a draft that was already received under another draft ID."""

import json

from ..config import DuplicatePolicy
from ..models import Draft
from ..store import Store


def lines_key(draft: Draft) -> str:
    """What was asked for: part, quantity and unit, in any order.

    Line numbers, descriptions and confidence are left out because a second
    extraction of the same RFQ can change them.
    """
    return json.dumps(sorted([x.part_number, x.quantity, x.unit] for x in draft.lines))


class DuplicateService:
    def __init__(self, policy: DuplicatePolicy, store: Store):
        self.policy = policy
        self.store = store

    def original_of(self, draft: Draft) -> str | None:
        return self.store.find_original(
            draft.rfq_id, lines_key(draft), draft.created_at, self.policy.window_hours
        )
