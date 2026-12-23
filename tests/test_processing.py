"""Drafts through the whole automatic flow."""

import sqlite3
from datetime import timedelta

import httpx
import pytest

from fullstack_fde_sl_practice.services.validation import InvalidDraft

# Worked out separately from the CSV prices and data/approval_rules.md, not copied from output.
EXPECTED = [
    # draft, status, net total, effective %, approver, flagged lines, duplicate of
    ("DQ-24101", "specialist_only", 435.23, 8.0, None, [], None),
    ("DQ-24102", "approver_required", 132.46, 18.0, "U01", [], None),
    ("DQ-24103", "approver_required", 728.80, 26.22, "U05", [3], None),
    ("DQ-24104", "approver_required", 2191.0, 30.0, "U05", [1], None),
    ("DQ-24105", "specialist_only", 471.2, 5.0, None, [3], None),
    ("DQ-24106", "approver_required", 47652.0, 5.0, "U04", [], None),
    ("DQ-24107", "approver_required", 456.54, 15.38, "U01", [1], None),
    ("DQ-24108", "specialist_only", 1517.4, 10.0, None, [1], None),
    ("DQ-24109", "approver_required", 1409.86, 18.36, "U04", [3, 6], None),
    ("DQ-24110", "duplicate", None, None, None, [], "DQ-24102"),
]


def reasons(quote):
    return [flag.reason for flag in quote.specialist_review_flags]


def test_sample_drafts(make_processor, sample_drafts):
    batch = make_processor().process_batch(sample_drafts)
    assert batch.invalid == []
    assert [
        (
            r.draft_id,
            r.status,
            r.net_total,
            r.effective_discount_pct,
            r.approver_id,
            [flag.line for flag in r.specialist_review_flags],
            r.duplicate_of,
        )
        for r in batch.results
    ] == EXPECTED


def test_exactly_15_percent_stays_with_the_specialist(make_processor, make_draft):
    quote = make_processor().process(make_draft(proposed_discount_pct=15, line={"quantity": 7}))
    assert quote.status == "specialist_only"


@pytest.mark.parametrize(("confidence", "flagged"), [(0.84, True), (0.85, False)])
def test_low_confidence(make_processor, make_draft, confidence, flagged):
    quote = make_processor().process(make_draft(line={"extraction_confidence": confidence}))
    assert reasons(quote) == ([f"extraction confidence {confidence}"] if flagged else [])


def test_old_pricing_export_is_flagged(make_processor, make_draft, settings):
    old = settings.policy.clock.now() - timedelta(hours=37)
    quote = make_processor(exported_at=old).process(make_draft())
    assert reasons(quote) == ["pricing data is 37.0 hours old"]


@pytest.mark.parametrize("failure", ["503", "timeout", "garbage"])
def test_stock_outage_flags_the_quote_after_all_retries(make_processor, make_draft, failure):
    calls = []

    def broken(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("too slow")
        return httpx.Response(503) if failure == "503" else httpx.Response(200, text="<html>")

    quote = make_processor(broken).process(make_draft())
    assert reasons(quote) == ["stock unavailable after retries"]
    assert len(calls) == 4


def test_stock_retry_recovers_and_honours_retry_after(make_processor, make_draft, stock_api):
    failures = [httpx.Response(503, json={"retry_after_seconds": 2})]
    processor = make_processor(lambda r: failures.pop() if failures else stock_api(r))
    waits = []
    processor.stock.sleep = waits.append
    assert reasons(processor.process(make_draft())) == []
    assert waits == [2]


def test_outage_does_not_repeat_every_retry_for_each_draft(make_processor, make_draft, stock_api):
    calls, down = [], True

    def handler(request):
        calls.append(request)
        return httpx.Response(503) if down else stock_api(request)

    processor = make_processor(handler)
    drafts = [make_draft(draft_id=f"DQ-{i}", rfq_id=f"RFQ-{i}") for i in range(4)]
    processor.process(drafts[0])
    assert reasons(processor.process(drafts[1])) == ["stock unavailable after retries"]
    assert len(calls) == 4 + 1  # full retries once, then a single attempt
    down = False
    assert reasons(processor.process(drafts[2])) == []
    down = True
    processor.process(drafts[3])
    assert len(calls) == 4 + 1 + 1 + 4  # a success brings the full retries back


def test_duplicate_ignores_line_order(make_processor, make_draft):
    first = make_draft()
    first["lines"].append({**first["lines"][0], "line": 2, "part_number": "RL124050"})
    second = make_draft(draft_id="DQ-2", lines=first["lines"][::-1])
    processor = make_processor()
    processor.process(first)
    assert processor.process(second).duplicate_of == "DQ-1"


@pytest.mark.parametrize(
    "changes",
    [
        {"created_at": "2026-10-13T09:00:01-05:00"},  # just over 24 hours later
        {"rfq_id": "RFQ-2"},
        {"line": {"quantity": 11}},
    ],
)
def test_not_a_duplicate(make_processor, make_draft, changes):
    processor = make_processor()
    processor.process(make_draft())
    assert processor.process(make_draft(draft_id="DQ-2", **changes)).duplicate_of is None


def test_same_draft_again_changes_nothing(make_processor, make_draft):
    processor = make_processor()
    first = processor.process(make_draft())
    log = processor.store.audit("DQ-1")
    assert processor.process(make_draft()) == first
    assert processor.store.audit("DQ-1") == log
    with pytest.raises(InvalidDraft, match="different content"):
        processor.process(make_draft(proposed_discount_pct=1))


def test_bad_draft_is_logged_and_does_not_stop_the_batch(make_processor, make_draft):
    processor = make_processor()
    bad = make_draft(draft_id="DQ-BAD", customer_id="C9", line={"part_number": "NOPE"})
    batch = processor.process_batch([bad, {"draft_id": "DQ-EMPTY"}, make_draft()])
    assert [r.draft_id for r in batch.results] == ["DQ-1"]
    assert [draft_id for draft_id, _ in batch.invalid] == ["DQ-BAD", "DQ-EMPTY"]
    assert batch.invalid[0][1] == "unknown customer C9; line 1: unknown part NOPE"
    assert [e.action for e in processor.store.audit("DQ-BAD")] == ["draft_refused"]


def test_audit_log_cannot_be_changed(make_processor, make_draft, settings):
    make_processor().process(make_draft())
    db = sqlite3.connect(settings.db_path)
    for statement in ("UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(statement)
    db.close()
