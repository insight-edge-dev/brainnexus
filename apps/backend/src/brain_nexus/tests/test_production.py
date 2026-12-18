"""Must-test: unapproved production action denied (production stays HOLD in the prototype)."""

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.core.contracts import Decision, EvidenceReceipt
from brain_nexus.core.production import PRODUCTION_ACTIONS, HumanReleaseApproval, authorize_production_action
from brain_nexus.tests.conftest import principal

H = "f" * 64
EV = [EvidenceReceipt(receipt_id="r-1", kind="staging_receipt", source="PRIVATE_ACTUAL", synthetic=False,
                      observed_at="2026-12-18T10:00:00.000Z", digest="1" * 64)]


def approval(**over):
    base = dict(approval_ref="appr-1", approver_id="human-release-1", approver_role="release_human", human=True,
                asset_sha256=H, decision="GO", synthetic=False,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    base.update(over)
    return HumanReleaseApproval(**base)


@pytest.mark.parametrize("action", sorted(PRODUCTION_ACTIONS))
def test_no_approval_denied(action):
    assert authorize_production_action(principal(), action, asset_sha256=H, approval=None, evidence=EV) == (
        Decision.DENY, "APPROVAL_REQUIRED")


@pytest.mark.parametrize("over,reason", [
    ({"synthetic": True}, "SYNTHETIC_APPROVAL"),
    ({"human": False}, "APPROVER_NOT_NAMED_HUMAN"),
    ({"approver_role": "agent"}, "APPROVER_NOT_NAMED_HUMAN"),
    ({"approver_id": "actor-a1"}, "SELF_APPROVAL"),
    ({"asset_sha256": "0" * 64}, "APPROVAL_NOT_BOUND_TO_ASSET"),
    ({"decision": "HOLD"}, "APPROVAL_NOT_BOUND_TO_ASSET"),
    ({"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}, "APPROVAL_EXPIRED"),
])
def test_invalid_approval_denied(over, reason):
    out = authorize_production_action(principal(), "release_go", asset_sha256=H, approval=approval(**over),
                                      evidence=EV)
    assert out == (Decision.DENY, reason)


def test_synthetic_evidence_denied():
    syn = [EV[0].model_copy(update={"receipt_id": "MOCK-1"})]
    assert authorize_production_action(principal(), "canary", asset_sha256=H, approval=approval(),
                                       evidence=syn) == (Decision.DENY, "SYNTHETIC_EVIDENCE")


@pytest.mark.parametrize("action", sorted(PRODUCTION_ACTIONS))
def test_even_fully_approved_action_is_hold_never_allow(action):
    d, reason = authorize_production_action(principal(), action, asset_sha256=H, approval=approval(), evidence=EV)
    assert d is Decision.HOLD and reason.startswith("PRODUCTION_HOLD")


def test_unknown_action_denied():
    assert authorize_production_action(principal(), "drop_database", asset_sha256=H, approval=approval(),
                                       evidence=EV)[0] is Decision.DENY


def test_settings_refuse_production_env(monkeypatch):
    from brain_nexus.config.settings import SettingsError, load_settings
    monkeypatch.setenv("BN_ENV", "production")
    with pytest.raises(SettingsError):
        load_settings()
    monkeypatch.setenv("BN_ENV", "test")
    monkeypatch.setenv("BN_LIVE_PUBLISHING", "true")
    with pytest.raises(SettingsError):
        load_settings()
