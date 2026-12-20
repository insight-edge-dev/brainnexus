"""Final mission fm-1: every implemented (role, capability, workflow) triple counted by the registry has a supported
runtime entry point (plan step, format variant, routing proposal or typed endpoint), not only a test caller.
Pure test (no DB, no network, nothing executed)."""

from __future__ import annotations

from functools import lru_cache

from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.runtime_paths import entry_points, fm4_media_runtime_present
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

# Media handlers (Batch 6 lane D). Lane fm-4-media connects them through typed /sandbox/v1/creative endpoints
# (runtime_paths.FM4_MEDIA_ENDPOINTS, registered when media/render/capability_runtime exists).
# - Before fm-4 is integrated (no capability_runtime module): all 13 triples are unreached (PENDING_FM4_MEDIA).
# - After integration: only A20 C025 W10 stays unreached. It is TECHNICALLY INCOMPLETE (a valid one-step plan, but no
#   endpoint feeds it input), listed here so the gap is explicit, not exempted: it is reported as such in
#   docs/sandbox/TRACEABILITY_MATRIX.csv, and the exact-set assertion fails as soon as it (or anything else) changes.
PENDING_FM4_MEDIA: frozenset[tuple[str, str, str]] = frozenset({
    ("A19", "C028", "W08"), ("A19", "C028", "W09"),
    ("A20", "C025", "W08"), ("A20", "C025", "W09"), ("A20", "C025", "W10"),
    ("A21", "C029", "W08"), ("A21", "C029", "W09"),
    ("A21", "C032", "W08"), ("A21", "C032", "W09"),
    ("A22", "C063", "W08"), ("A22", "C063", "W09"),
    ("A43", "C030", "W10"), ("A43", "C030", "W26")})
KNOWN_TECHNICALLY_INCOMPLETE: frozenset[tuple[str, str, str]] = frozenset()  # A20 C025 W10 closed by fm-4 915f0e2


def _expected_unreached() -> frozenset[tuple[str, str, str]]:
    return KNOWN_TECHNICALLY_INCOMPLETE if fm4_media_runtime_present() else PENDING_FM4_MEDIA


@lru_cache(maxsize=1)
def _reg() -> CentralRegistry:
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


@lru_cache(maxsize=1)
def _eps():
    return entry_points(_reg())


def test_every_implemented_triple_has_a_runtime_entry_point():
    unreached = {t for t, e in _eps().items() if not e}
    assert unreached == _expected_unreached(), (
        f"unexpected unreachable triples {sorted(unreached - _expected_unreached())}; "
        f"now reachable (update the lists) {sorted(_expected_unreached() - unreached)}")


def test_every_counted_executable_pair_is_reachable():
    reg = _reg()
    eps = _eps()
    for (r, c) in reg.impls:
        if reg.executable_pair(r, c):
            reached = [w for (r2, c2, w), e in eps.items() if (r2, c2) == (r, c) and e]
            pending = {(r2, c2) for r2, c2, _ in _expected_unreached()}
            # a pair counts once one declared workflow is reachable; A20 C025 is reachable on W08/W09 after fm-4
            assert reached or (r, c) in pending, f"{r} {c} is counted executable but has no runtime entry point"


def test_entry_points_are_authorized_spec_mappings():
    reg = _reg()
    for (r, c, w), e in _eps().items():
        assert reg.is_mapped(r, c, w)
        if e:
            assert reg.authorize_step(r, c, w).decision.value == "ALLOW", (r, c, w)


DISABLED_LABELS = {"Instagram", "Facebook", "X", "Telegram"}  # client scope: OFF / EXCLUDED (CLIENT_SCOPE_MAPPING)


def test_disabled_platform_capabilities_never_route_or_authorize():
    """Deny proof (routing): the 31 Instagram/Facebook/X/Telegram capabilities have no implementation, no planning
    platform admits their labels, every mapped triple is denied, and no router decision on any planning platform,
    step and known format selects one of them."""
    from brain_nexus.agents.central_brain import planner as P
    from brain_nexus.agents.central_brain.runtime_paths import known_formats, workflow_platforms

    reg = _reg()
    disabled = {c for c, cap in reg.capabilities.items() if cap.platform in DISABLED_LABELS}
    assert len(disabled) == 31
    assert not any(c in disabled for (_, c) in reg.impls)
    assert not any(labels & DISABLED_LABELS for labels in P.PLATFORM_LABELS.values())
    for r, c, w in reg.mappings:
        if c in disabled:
            assert reg.authorize_step(r, c, w).decision.value == "DENY"
    planner = P.Planner(reg)
    plats = workflow_platforms()
    for wid, wf in reg.workflows.items():
        for st in wf.steps:
            for plat in P.PLATFORM_LABELS:  # every planning platform, default format
                assert planner.route(wid, st.index, st.owner_id, plat, None).capability_id not in disabled
            for plat in plats.get(wid, ()):  # every declared request format on the workflow's own platforms
                for f in sorted(known_formats()):
                    assert planner.route(wid, st.index, st.owner_id, plat, f).capability_id not in disabled


def test_a32_has_no_executable_step_and_w12_step_6_follows_the_blocked_publish_step():
    """A32 (W12 step 6 owner) stays unimplemented: step 5 (A29 publication) is blocked while live publishing is OFF,
    so step 6 can never be reached; no handler is shipped for an unreachable step."""
    from brain_nexus.agents.central_brain import planner as P

    reg = _reg()
    assert not [k for k in reg.impls if k[0] == "A32"]
    w12 = {s.index: s.owner_id for s in reg.workflows["W12"].steps}
    assert w12[5] in P.PUBLISH_ROLES and w12[6] == "A32"
    r5 = P.Planner(reg).route("W12", 5, w12[5], "whatsapp", None)
    assert r5.capability_id is None and not r5.authorized
    for c in ("C012", "C098"):
        assert reg.authorize_step("A32", c, "W12").policy_id == "registry.not_implemented"
