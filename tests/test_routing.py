"""Approval tiers, boundaries and out-of-office cover."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from fullstack_fde_sl_practice.services.routing import PolicyError, RoutingService

MONDAY = date(2026, 10, 12)  # U02 is out from this day to 2026-10-16


@pytest.fixture
def routing(settings, reference):
    return RoutingService(settings.policy.approval, reference)


@pytest.mark.parametrize(
    ("net_total", "discount", "region", "approver"),
    [
        # Specialist only
        ("100", "0", "West", None),
        ("24999.99", "15", "West", None),
        # Regional manager, by discount and by amount
        ("100", "15.0001", "West", "U01"),
        ("100", "25", "East", "U03"),
        ("25000", "0", "West", "U01"),
        # VP, whatever the amount or region
        ("100", "25.0001", "West", "U05"),
        ("90000", "40", "East", "U05"),
        # The Central manager is out: backup
        ("100", "20", "Central", "U04"),
    ],
)
def test_tiers(routing, net_total, discount, region, approver):
    route = routing.route(Decimal(net_total), Decimal(discount), region, MONDAY)
    assert (route.approver.approver_id if route.approver else None) == approver


@pytest.mark.parametrize(
    ("day", "approver"),
    [
        (date(2026, 10, 11), "U02"),
        (date(2026, 10, 12), "U04"),
        (date(2026, 10, 16), "U04"),
        (date(2026, 10, 17), "U02"),
    ],
)
def test_backup_only_while_out(routing, day, approver):
    assert routing.available("U02", day).approver_id == approver


def _out(reference, *ids):
    approvers = {
        k: replace(v, out_from=MONDAY, out_to=MONDAY) if k in ids else v
        for k, v in reference.approvers.items()
    }
    return replace(reference, approvers=approvers)


def test_backup_of_the_backup(settings, reference):
    routing = RoutingService(settings.policy.approval, _out(reference, "U02", "U04"))
    assert routing.available("U02", MONDAY).approver_id == "U05"


@pytest.mark.parametrize("ids", [("U05",), ("S01", "S02", "S03")])
def test_nobody_available_keeps_the_original_and_says_so(settings, reference, ids):
    routing = RoutingService(settings.policy.approval, _out(reference, *ids))
    assignment = routing.available(ids[0], MONDAY)
    assert (assignment.approver_id, assignment.covered) == (ids[0], False)


def test_thresholds_come_from_the_policy(settings, reference):
    policy = settings.policy.approval.model_copy(update={"specialist_threshold": Decimal(5)})
    route = RoutingService(policy, reference).route(Decimal(100), Decimal(6), "West", MONDAY)
    assert route.approver.approver_id == "U01"


def test_policy_with_a_missing_region_or_unknown_person_is_refused(settings, reference):
    policy = settings.policy.approval.model_copy(update={"regional_managers": {"West": "U99"}})
    with pytest.raises(PolicyError, match="unknown approver U99.*Central.*East"):
        RoutingService(policy, reference)
