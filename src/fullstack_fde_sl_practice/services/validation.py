"""Step 1: check that a draft is well formed and refers to things that exist."""

from pydantic import ValidationError

from ..models import Draft
from ..reference_data import ReferenceData


class InvalidDraft(Exception):
    """The draft cannot be processed and goes back to the extraction team."""


class ValidationService:
    def __init__(self, reference: ReferenceData):
        self.reference = reference

    def validate(self, raw: dict) -> Draft:
        try:
            draft = Draft.model_validate(raw)
        except ValidationError as e:
            problems = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
            raise InvalidDraft("; ".join(problems)) from e

        problems = []
        if draft.customer_id not in self.reference.customer_regions:
            problems.append(f"unknown customer {draft.customer_id}")
        preparer = self.reference.approvers.get(draft.prepared_by)
        if preparer is None or preparer.role != "quote_specialist":
            problems.append(f"prepared_by {draft.prepared_by} is not a quote specialist")
        numbers = [line.line for line in draft.lines]
        if len(numbers) != len(set(numbers)):
            problems.append("line numbers are not unique")
        for line in draft.lines:
            # Without a list price there is nothing to price or to measure a discount against.
            if line.part_number not in self.reference.products:
                problems.append(f"line {line.line}: unknown part {line.part_number}")
        if problems:
            raise InvalidDraft("; ".join(problems))
        return draft
