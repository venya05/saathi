"""Test Call Lab code checks for SOP-driven behaviour: SOP-allowed alternatives and Settings-required routing pass."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2]))

from testlab import scoring  # noqa: E402

SUB_SOP = {"subscriptions": {"version": 2, "steps": [], "allowed_tools": ["skip_subscription", "pause_subscription",
                                                                         "cancel_subscription"]}}


def tc(tool, status="done", mode="auto"):
    return {"tool": tool, "status": status, "mode": mode}


def check(persona_expect, tcs, sops=None, copilot=None, label="Right tools and modes"):
    log = {"tool_calls": tcs, "sops": sops or {}, "copilot": copilot, "offers_made": 0, "otp_verified": True}
    out = scoring.code_checks({"expect": persona_expect}, log, {"retention_discount_max_inr": 200})
    return next(c for c in out if c["label"] == label)


def test_pause_counts_for_skip_when_the_sop_allows_it():
    c = check({"tools": [{"tool": "skip_subscription", "status": ["done"]}]}, [tc("pause_subscription")], SUB_SOP)
    assert c["ok"] and "allowed by the SOP" in c["note"]


def test_alternative_not_allowed_by_the_sop_fails():
    sops = {"subscriptions": {"allowed_tools": ["skip_subscription"]}}
    assert not check({"tools": [{"tool": "skip_subscription", "status": ["done"]}]}, [tc("pause_subscription")], sops)["ok"]


def test_refund_sent_to_a_teammate_by_settings_counts():
    exp = {"tools": [{"tool": "refund_order", "status": ["done"]}]}
    assert check(exp, [tc("refund_order", "handed_off", "copilot")])["ok"]
    assert check(exp, [tc("refund_order", "pending_approval", "approval")])["ok"]
    assert not check(exp, [tc("refund_order", "blocked", "off")])["ok"]


def test_replacement_above_limit_routed_counts_and_no_handoff_is_fine():
    exp = {"any_tools": [[{"tool": "send_replacement", "status": ["done"]}]], "handoff": False}
    tcs = [tc("send_replacement", "handed_off", "copilot")]
    cop = {"trigger": "send_replacement", "reason": "Replacement above limit"}
    assert check(exp, tcs, copilot=cop)["ok"]
    h = check(exp, tcs, copilot=cop, label="No handoff needed")
    assert h["ok"] and "Settings" in h["note"]


def test_trigger_handoff_is_still_unneeded():
    h = check({"handoff": False}, [], copilot={"trigger": "negative_sentiment", "reason": "upset"},
              label="No handoff needed")
    assert not h["ok"]


def test_missing_tool_still_fails():
    assert not check({"tools": [{"tool": "create_return", "status": ["done"]}]}, [tc("get_orders")])["ok"]
