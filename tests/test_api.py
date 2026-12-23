"""Who can decide, in which order, and what gets logged."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from fullstack_fde_sl_practice.api import create_app
from fullstack_fde_sl_practice.auth import AuthError, issue_token
from fullstack_fde_sl_practice.models import AuditEntry, State


@pytest.fixture
def client(settings, make_processor, sample_drafts):
    make_processor().process_batch(sample_drafts)
    return TestClient(create_app(settings))


@pytest.fixture
def decide(client, settings):
    def call(draft_id, user, decision="approve", **kwargs):
        token = issue_token(settings.auth_secret, user)
        headers = {"Authorization": f"Bearer {token}"}
        return client.post(f"/quotes/{draft_id}/{decision}", headers=headers, **kwargs)

    return call


def test_list_and_detail(client):
    quotes = client.get("/quotes").json()
    assert len(quotes) == 10
    assert quotes[0]["waiting_for"] == "S01"
    detail = client.get("/quotes/DQ-24107").json()
    assert detail["lines"][0]["price_source"] == "list (contract expired)"
    actions = [e["action"] for e in detail["audit_log"]]
    assert actions == ["draft_received", "priced", "stock_checked", "routed"]
    assert client.get("/quotes/nope").status_code == 404


def test_specialist_only_quote_needs_one_approval(decide):
    assert decide("DQ-24101", "S01").json()["state"] == "approved"


def test_specialist_then_backup_approver(decide):
    assert decide("DQ-24106", "U04").status_code == 403  # not before the specialist
    assert decide("DQ-24106", "S03").json()["state"] == "pending_approver"
    assert decide("DQ-24106", "S03").status_code == 403  # the specialist cannot do both steps
    assert decide("DQ-24106", "U02").status_code == 403  # out of office, replaced by U04
    body = decide("DQ-24106", "U04", json={"comment": "volume deal"}).json()
    assert (body["state"], body["waiting_for"]) == ("approved", None)
    last = body["audit_log"][-1]
    assert (last["actor"], last["action"], last["comment"]) == ("U04", "approve", "volume deal")
    assert last["before"] == {"state": "pending_approver"}
    assert last["after"] == {"state": "approved"}


def test_reject_is_final(decide):
    assert decide("DQ-24102", "S02", "reject").json()["state"] == "rejected"
    assert decide("DQ-24102", "S02").status_code == 409
    assert decide("DQ-24102", "U01").status_code == 409


def test_duplicate_cannot_be_decided(decide):
    assert decide("DQ-24110", "S02").status_code == 409


def test_bad_tokens(client, settings):
    good = issue_token(settings.auth_secret, "S01")
    bad = [
        None,
        "S01",
        "garbage",
        good.replace("S01", "S02"),
        issue_token("another-secret-" * 4, "S01"),
        issue_token(settings.auth_secret, "S01", ttl_seconds=-5),
        issue_token(settings.auth_secret, "X99"),
    ]
    for token in bad:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        assert client.post("/quotes/DQ-24101/approve", headers=headers).status_code == 401
    assert client.get("/quotes/DQ-24101").json()["state"] == "pending_specialist"


def test_second_of_two_simultaneous_decisions_loses(make_processor, make_draft):
    processor = make_processor()
    quote = processor.process(make_draft())
    entry = AuditEntry(at=quote.created_at, actor="S01", action="approve", quote_id="DQ-1")
    move = ("DQ-1", State.PENDING_SPECIALIST, State.APPROVED, entry)
    assert processor.store.transition(*move) is True
    assert processor.store.transition(*move) is False
    assert [e.action for e in processor.store.audit("DQ-1")].count("approve") == 1


def test_service_refuses_to_start_without_a_secret(settings):
    with pytest.raises(AuthError):
        create_app(replace(settings, auth_secret=""))
