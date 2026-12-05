"""GET /api/dashboard money + quality numbers: per-call cost/resolved/repeat/saved/upsell, rates, human comparison."""
from __future__ import annotations

from app import dashboard

DAY = 86_400_000
T0 = 1_797_000_000_000


def rec(i, cust, t, handled="ai", outcome="resolved", cost=0.01, outcomes=None, seed=False):
    r = {"call_id": f"k{i}", "customer_id": cust, "started_at": t, "handled_by": handled, "outcome": outcome,
         "cost_usd": cost, "outcomes": outcomes or [], "lang": "hinglish", "reason_key": "refund"}
    if seed:
        r.update(synthetic=True, source="seed")
    return r


CALLS = [
    rec(1, "c01", T0, cost=0.02, outcomes=[{"kind": "saved", "value_inr": 1798}, {"kind": "upsell", "value_inr": 899}]),
    rec(2, "c01", T0 + 2 * DAY, handled="copilot_ai", outcome="handed_off", cost=0.03),   # repeat; handed back = resolved
    rec(3, "c02", T0 + 3 * DAY, handled="copilot", outcome="handed_off", cost=0.05),       # left with a person
    rec(4, "c02", T0 + 20 * DAY, cost=0.02, seed=True),                                    # > 7 days later: not a repeat
]


def test_per_call_fields_and_tiles():
    d = dashboard.build(CALLS, approvals=0, range_="30d", human_cost_inr=60)
    rows = {r["call_id"]: r for r in d["recent"]}
    assert rows["k1"]["revenue_saved_inr"] == 1798 and rows["k1"]["saved_inr"] == 1798 and rows["k1"]["upsell_inr"] == 899
    assert rows["k1"]["cost_usd"] == 0.02 and rows["k1"]["cost_inr"] == round(0.02 * 95.23, 2)
    assert [rows[k]["resolved"] for k in ("k1", "k2", "k3", "k4")] == [True, True, False, True]
    assert [rows[k]["repeat_call"] for k in ("k1", "k2", "k3", "k4")] == [False, True, False, False]
    assert [rows[k]["is_sample"] for k in ("k1", "k2", "k3", "k4")] == [False, False, False, True]
    t = d["tiles"]
    assert t["revenue_saved_inr"] == 1798 and t["upsell_inr"] == 899        # upsell counted apart
    assert t["resolution_rate_pct"] == 75 and t["resolved_calls"] == 3
    assert t["repeat_calls"] == 1 and t["repeat_call_rate_pct"] == 25
    # (Gemini cost of all 4 calls + ₹60 for k3, which a person finished) / 3 resolved
    assert t["cost_per_resolved_call_inr"] == round((0.12 * 95.23 + 60) / 3, 2)
    assert t["cost_per_resolved_call_usd"] == round((0.12 * 95.23 + 60) / 3 / 95.23, 4)
    assert t["human_finished_calls"] == 1 and t["human_cost_inr"] == 60
    assert t["ai_only_resolved"] == 2                                       # k1, k4
    assert t["ai_only_cost_per_resolved_inr"] == round(0.04 * 95.23 / 2, 2)
    assert t["sample_calls"] == 1


def test_human_comparison_uses_configured_cost():
    d = dashboard.build(CALLS, approvals=0, range_="30d", human_cost_inr=80)
    h = d["human_comparison"]
    ai = (0.12 * 95.23 + 80) / 3  # includes the person who finished k3
    assert h["human_cost_per_resolved_inr"] == 80 and h["ai_cost_per_resolved_inr"] == round(ai, 2)
    assert h["resolved_by_ai"] == 2 and h["ai_only_resolved"] == 2  # k1, k4 (k2 needed a person)
    assert h["ai_only_cost_per_resolved_inr"] == round(0.04 * 95.23 / 2, 2)
    assert h["estimated_saving_inr"] == round(2 * (80 - ai))
    assert dashboard.HUMAN_COST_PER_RESOLVED_INR == 60


def test_repeat_detection_looks_back_before_the_range():
    history = [rec(0, "c02", T0 + 2 * DAY)] + CALLS  # same reason ("refund") the day before k3
    d = dashboard.build(CALLS, approvals=0, range_="30d", history=history)
    assert {r["call_id"]: r["repeat_call"] for r in d["recent"]}["k3"] is True


def test_empty_range():
    d = dashboard.build([], approvals=0, range_="today")
    assert d["tiles"]["resolution_rate_pct"] == 0 and d["tiles"]["cost_per_resolved_call_inr"] is None
    assert d["human_comparison"]["estimated_saving_inr"] == 0


def test_a_call_about_a_different_reason_is_not_a_repeat():
    calls = [rec(1, "c01", T0), {**rec(2, "c01", T0 + DAY), "reason_key": "where_is_my_order"}]
    d = dashboard.build(calls, approvals=0, range_="30d")
    assert d["tiles"]["repeat_calls"] == 0


def test_abandoned_copilot_call_has_no_human_cost():
    calls = [rec(1, "c01", T0), rec(2, "c02", T0, handled="copilot", outcome="abandoned")]
    t = dashboard.build(calls, approvals=0, range_="30d", human_cost_inr=60)["tiles"]
    assert t["human_finished_calls"] == 0 and t["cost_per_resolved_call_inr"] == round(0.02 * 95.23, 2)
