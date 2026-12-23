import json
from dataclasses import replace

import httpx
import pytest

from fullstack_fde_sl_practice.bootstrap import build_processor
from fullstack_fde_sl_practice.config import ROOT, Settings, load_policy
from fullstack_fde_sl_practice.reference_data import ReferenceData

STOCK = json.loads((ROOT / "data" / "stock_fixture.json").read_text(encoding="utf-8"))


def answer_stock(request: httpx.Request) -> httpx.Response:
    """The mock stock API without the network, latency or random failures."""
    parts = request.url.params["part_numbers"].split(",")
    return httpx.Response(
        200,
        json={
            "items": [STOCK[p] for p in parts if p in STOCK],
            "not_found": [p for p in parts if p not in STOCK],
        },
    )


@pytest.fixture
def stock_api():
    return answer_stock


@pytest.fixture
def sample_drafts():
    return json.loads((ROOT / "data" / "draft_quotes.json").read_text(encoding="utf-8"))["drafts"]


@pytest.fixture
def settings(tmp_path):
    return Settings(
        policy=load_policy(ROOT / "config" / "approval_policy.yaml"),
        db_path=tmp_path / "quotes.db",
        auth_secret="test-secret-" * 4,
    )


@pytest.fixture
def reference(settings):
    return ReferenceData.load(settings.reporting_db)


@pytest.fixture
def make_processor(settings, reference):
    def make(handler=answer_stock, **reference_changes):
        processor = build_processor(
            settings, replace(reference, **reference_changes), httpx.MockTransport(handler)
        )
        processor.stock.sleep = lambda _: None
        return processor

    return make


@pytest.fixture
def make_draft():
    """A clean one-line draft: 10 gaskets at a $2.40 list price, no contract, West region."""

    def make(line=None, **changes):
        base_line = {
            "line": 1,
            "part_number": "RL118373",
            "quantity": 10,
            "unit": "EA",
            "extraction_confidence": 0.97,
        }
        return {
            "draft_id": "DQ-1",
            "rfq_id": "RFQ-1",
            "customer_id": "C1002",
            "created_at": "2026-10-12T09:00:00-05:00",
            "prepared_by": "S01",
            "proposed_discount_pct": 0,
            "lines": [base_line | (line or {})],
        } | changes

    return make
