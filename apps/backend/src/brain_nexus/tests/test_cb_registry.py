"""Central Brain registries: pinned snapshot integrity, spec counts, status ladder, registration rules."""

import json

import pytest
from pydantic import BaseModel

from brain_nexus.agents.central_brain.contracts import AgentStatus
from brain_nexus.agents.central_brain.registry import CentralRegistry, Implementation, RegistryValidationError
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Decision
from brain_nexus.prompt_registry.snapshot import (
    DIGEST_PATH,
    SNAPSHOT_PATH,
    RegistryIntegrityError,
    load_snapshot_bytes,
    pinned_snapshot,
)


class _M(BaseModel):
    x: int = 0


def _impl(role="A14", cap="C018", wfs=("W12",), tools=("editorial brief editor",), tests=("t::x",)):
    return Implementation(role, cap, frozenset(wfs), _M, _M, frozenset(tools), lambda rt, i: None, tests, "0")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def test_snapshot_counts_match_spec(reg):
    c = reg.counts()
    assert (c["defined"], c["capabilities"], c["workflows"], c["role_mappings"]) == (65, 185, 34, 504)
    assert c["registered"] == 65


def test_status_ladder_distinguishes_defined_registered_executable(reg):
    c = reg.counts()
    assert c["implemented"] == c["tested"] == c["executable"] == 64  # roles with >= 1 executable capability (B6 F: +4; fm-1: +A07 A30 A31)
    # Batch 7 lane D: +6 roles (A49 A56 A57 A58 A59 A60: W21 supporting reviews, PROPOSED routing default OFF)
    # W12 4, W09 7, W05 5, W14 3, W10 4 new (C023 C026 C024 C033) + W10 variants of C036/C034 (same pairs),
    # W26 4 new (C046 O41 O46 C035) + W26 variants of C034/C040 (same pairs),
    # W20 variants only (C035 O46 O03: same pairs), W08 2 new (C058 C052) + W08 variants of C022/C031/C056/C027/C039,
    # W04 2 new (A09 C047, A38 C048) + W04 variants of A42 C046 / A48 C035 (same pairs),
    # W21 6 new (A50 O50, A51 O51, A52 O52, A53 O53, A54 O54, A40 O40)
    # W23 3 new (A45 C045, A44 C042, A47 O47) + W23 variant of A46 O46 (same pair)
    # W22 5 new (A63 O63, A61 O61, A62 O62, A64 O64, A65 O65) + W22 variant of A45 C045 (same pair)
    # W07 1 new (A55 O55) + W07 variants of A44 C042 / A03 O03 / A04 O04 / A18 C022 / A48 C035 (same pairs)
    # Batch 2 shared: A16 C038 content factual QA (W06 + W11; C019 not routed, so not implemented)
    # W01 2 new (A02 O02, A01 O01) + W01 variants of A46 O46 / A41 O41 / A45 C045 / A48 C035 (same pairs)
    # W19 1 new (A37 C050) + W19 variants of A46 O46 / A38 C048 / A04 O04 / A45 C045 (same pairs)
    # W24 1 new (A29 C041 receipt verification, reconcile only) + W24 variants of A45 C045 / A03 O03 / A47 O47 /
    # A44 C042 (same pairs); no new role (A29 was already executable through prepare-only C040)
    # W06: variants only (A03 O03, A41 O41 new W06 handlers; A14 C018 / A15 C096 / A18 C023 / A28 C036 reused)
    # W11 4 new (A17 C014, A15 C065, A25 C066, A24 C067) + W11 variants of A28 C036 / A41 O41 (same pairs)
    # W29 5 new (A38 V4C10 V4C11 V4C13, A36 V4C12, A44 V4C14); A36 is a new executable role
    # W30 4 new (A01 V4C15, A45 V4C16, A45 V4C17, A44 V4C18; steps 1-4 pinned); no new role
    # W16: variants only (A42 C046, A45 C045, A38 C048, A09 C047, A48 C035, A37 C050; steps 1/3 pinned)
    # W17 3 new (A36 C125, A36 C126, A38 C127) + W17 variants of A45 C045 / A37 C050 (same pairs)
    # W18 2 new (A39 C049, A35 C044) + W18 variants of A38 C048 / A37 C050 / A04 O04 / A40 O40 / A48 C035
    # Batch 4 lane E: W02 2 new (A05 C005, A05 C001; steps 2/6 pinned) + W02 variants of A46 O46 / A45 C045 /
    # A09 C047 / A48 C035; W03 3 new (A06 C002, A08 C008, A11 C015; pinned) + W03 variants of A09 C047 / A03 O03
    # Batch 5 lane E: W27 5 new (A47 V4C01 V4C03 V4C05, A45 V4C02, A03 V4C04) and W28 4 new (A45 V4C06 V4C07,
    # A46 V4C08, A63 V4C09); every step pinned; no new role (all five roles were already executable)
    # Batch 6 lane C: 4 new research format variants (A05 C003 C004 at W02 step 6, A06 C006 at W03 step 1, A11 C007
    # at W03 step 4); routed only for their format; no new role
    # Batch 6 lane C: A15 C020 opening hook (W12 step 2 format variant of C096, whatsapp only); no new role
    # Batch 6 lane C: A17 C078 glossary brief (W11 step 1 format variant of C014, article only); no new role
    # Batch 6 lane F: W31 3 new (A02 V4C19, A45 V4C20, A44 V4C21), W32 3 new (A02 V4C22, A46 V4C23 V4C24),
    # W33 3 new (A04 V4C25, A37 V4C26, A40 V4C27), W34 3 new (A03 V4C30, A44 V4C28 V4C29); no new role
    # Batch 6 lane F: W13 5 new (A23 C064, A24 C068, A25 C070, A26 C077, A38 C079) + W13 variant of A41 O41;
    # W15 4 new (A33 C043, A34 C013, A35 C121, A36 C122) + W15 variants of A41 O41 / A29 C040 (prepare-only) /
    # A38 C127; new roles A23 A26 A33 A34
    # Batch 6 lane D: 6 new (A19 C028, A20 C025, A21 C029 C032, A22 C063, A43 C030; existing step routes pinned);
    # no new role (all five roles were already executable)
    # Batch 7 lane D: 7 new (A49 O49, A56 O56, A57 O57, A58 O58, A59 O59, A60 O60 for W21 only; A08 C009 as a W03
    # step 3 format variant of C008) + 1 (A15 C057 at W08/W09 step 1, opt-in proposal; C058/C021 pinned)
    # Batch 8 lane E: 11 new format variants (W13: A23 C076, A24 C069 C071 C074, A25 C072 C073 C075; W15: A33 C059,
    # A35 C060, A38 C062 C103); no new role (all six roles were already executable)
    # Batch 9 lane 2: 2 new format variants (A16 C019 at W11 step 3 ``claim_ledger``; A33 C101 at W15 step 1
    # ``whatsapp_invite``); no new role (A16 and A33 were already executable)
    # Final mission fm-1: 4 supporting pairs (A07 C010, A30 C055, A31 C061 C095) via PROPOSED opt-in routing proposals
    assert c["implemented_capabilities"] == c["executable_capabilities"] == 142  # +1: A39 C128 (M45); 124 + 11 (B8 E) + 2 (B9 lane 2) + 4 (fm-1)
    assert {r for r in reg.agents if reg.agent_status(r) is AgentStatus.EXECUTABLE} == {
        "A14", "A15", "A28", "A43", "A18", "A19", "A20", "A21", "A22",  # W12 + W09
        "A10", "A12", "A13", "A04", "A03",  # W05
        "A27", "A42", "A29",  # W14 (A29 prepare-only: C040 intent and lock; publishing stays blocked)
        "A41", "A46", "A48",  # W26 (A42/A43/A29 add W26 variants or capabilities)
        "A09", "A38",  # W04 (A42/A48 add W04 variants)
        "A50", "A51", "A52", "A53", "A54", "A40",  # W21
        "A44", "A45", "A47",  # W23 (A46 adds a W23 variant)
        "A63", "A61", "A62", "A64", "A65",  # W22 Agent Factory (proposals only; A45 adds a W22 variant)
        "A55",  # W07 (A44/A03/A04/A18/A48 add W07 variants)
        "A16",  # W06/W11 shared fact-check (C038)
        "A02", "A01",  # W01 onboarding (proposals only; A46/A41/A45/A48 add W01 variants)
        "A37",  # W19 (A46/A38/A04/A45 add W19 variants)
        "A17", "A24", "A25",  # W11 (A15/A28/A41 add a W11 capability or variant)
        "A36", "A39", "A35",  # W29 cost DNA (A36); W17 attribution (A36) and W18 experiment plan/variants (A39/A35)
        "A05", "A06", "A08", "A11",  # Batch 4 lane E: W02 historical backfill (A05), W03 live signals (A06/A08/A11)
        "A23", "A26", "A33", "A34",  # Batch 6 lane F: W13 search intelligence / organic authority, W15 journey / intent
        "A49", "A56", "A57", "A58", "A59", "A60",  # Batch 7 lane D: W21 supporting prompt reviews (proposal, default OFF)
        "A07", "A30", "A31"}  # Final mission fm-1: supporting annexes (PROPOSED routing proposals, opt-in)
    assert reg.agent_status("A32") is AgentStatus.REGISTERED  # defined in the spec, not implemented (W12 step 6 not reachable)
    assert reg.view("A15").spec_execution_status == "registered design; disabled until tested"


def test_tampered_snapshot_is_refused():
    raw = SNAPSHOT_PATH.read_bytes()
    expected = DIGEST_PATH.read_text(encoding="utf-8").split()[0]
    data = json.loads(raw)
    data["agents"][0]["allowed_tools"].append("publish anything")
    with pytest.raises(RegistryIntegrityError):
        load_snapshot_bytes(json.dumps(data).encode(), expected)
    assert load_snapshot_bytes(raw, expected)["counts"]["agents"] == 65


def test_valid_registration_accepted():
    r = CentralRegistry(pinned_snapshot(), [_impl()], frozenset({("A14", "C018")}))
    assert r.agent_status("A14") is AgentStatus.EXECUTABLE


@pytest.mark.parametrize("impl,needle", [
    (_impl(role="A99"), "unknown role"),
    (_impl(cap="C999"), "unknown capability"),
    (_impl(cap="C020"), "does not own"),  # C020 belongs to A15
    (_impl(tools=("publish to whatsapp",)), "tools outside the role allowlist"),
    (_impl(wfs=("W08",)), "no spec mapping for workflow W08"),
])
def test_invalid_registration_rejected(impl, needle):
    with pytest.raises(RegistryValidationError) as e:
        CentralRegistry(pinned_snapshot(), [impl])
    assert any(needle in p for p in e.value.problems)


def test_policy_cannot_authorize_untested_or_missing_implementation():
    with pytest.raises(RegistryValidationError):
        CentralRegistry(pinned_snapshot(), [_impl(tests=())], frozenset({("A14", "C018")}))
    with pytest.raises(RegistryValidationError):
        CentralRegistry(pinned_snapshot(), [], frozenset({("A14", "C018")}))


def test_implemented_but_unauthorized_is_not_executable():
    r = CentralRegistry(pinned_snapshot(), [_impl()], frozenset())
    assert r.agent_status("A14") is AgentStatus.TESTED
    d = r.authorize_step("A14", "C018", "W12")
    assert d.decision is Decision.DENY and d.policy_id == "policy.not_authorized"


@pytest.mark.parametrize("role,cap,wf,policy", [
    ("A99", "C018", "W12", "registry.unknown_role"),
    ("A14", "C018", "W99", "registry.unknown_workflow"),
    ("A14", None, "W12", "registry.unknown_capability"),
    ("A14", "C018", "W08", "registry.unmapped"),
    ("A15", "C089", "W12", "registry.not_implemented"),  # Batch 6 lane C: was A15 C020 (now a W12 format variant)
    # Mission 41 S7: was (A28, C027, W12), now a W12 format variant (message_keyword_metadata); W14 stays undeclared
    ("A28", "C027", "W14", "registry.workflow_not_declared"),
])
def test_authorize_step_denies(reg, role, cap, wf, policy):
    d = reg.authorize_step(role, cap, wf)
    assert d.decision is Decision.DENY and d.policy_id == policy


def test_kill_switched_role_denied():
    r = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, disabled_roles=frozenset({"A15"}))
    assert r.authorize_step("A15", "C096", "W12").policy_id == "policy.role_disabled"
    assert r.agent_status("A15") is AgentStatus.TESTED


@pytest.mark.parametrize("role,own,other", [("A01", "O01", "O02"), ("A02", "O02", "O01")])
def test_leading_and_planning_roles_act_only_within_their_own_authority(reg, role, own, other):
    """The role may take its own step of the onboarding; the step of the other one, a text of the writer and an
    unmapped workflow are refused by the same check that every step passes before it runs."""
    assert reg.authorize_step(role, own, "W01").decision is Decision.ALLOW
    for cap, wf in ((other, "W01"), ("C018", "W12"), (own, "W12")):
        d = reg.authorize_step(role, cap, wf)
        assert (d.decision, d.policy_id) == (Decision.DENY, "registry.unmapped"), (cap, wf, d)
