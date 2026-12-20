"""Final mission fm-1: every implemented (role, capability, workflow) triple counted by the registry has a supported
runtime entry point (plan step, format variant, routing proposal or typed endpoint), not only a test caller.
Pure test (no DB, no network, nothing executed)."""

from __future__ import annotations

from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.runtime_paths import entry_points
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

# TEMPORARY ALLOW-LIST (final mission): the Batch 6 lane D media handlers have no runtime entry point on this branch.
# Lane fm-4-media is connecting them (media pipeline / media_router). MAIN REMOVES THESE ENTRIES AFTER INTEGRATING
# fm-4 (the stale-entry assertion below fails once a listed triple becomes reachable, so none can linger).
PENDING_FM4_MEDIA: frozenset[tuple[str, str, str]] = frozenset({
    ("A19", "C028", "W08"), ("A19", "C028", "W09"),
    ("A20", "C025", "W08"), ("A20", "C025", "W09"), ("A20", "C025", "W10"),
    ("A21", "C029", "W08"), ("A21", "C029", "W09"),
    ("A21", "C032", "W08"), ("A21", "C032", "W09"),
    ("A22", "C063", "W08"), ("A22", "C063", "W09"),
    ("A43", "C030", "W10"), ("A43", "C030", "W26")})


def _reg() -> CentralRegistry:
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def test_every_implemented_triple_has_a_runtime_entry_point():
    reg = _reg()
    eps = entry_points(reg)
    unreached = {t for t, e in eps.items() if not e}
    assert unreached <= PENDING_FM4_MEDIA, f"implemented but unreachable (no runtime path): {sorted(unreached - PENDING_FM4_MEDIA)}"
    stale = PENDING_FM4_MEDIA - unreached
    assert not stale, f"now reachable: remove from PENDING_FM4_MEDIA {sorted(stale)}"


def test_every_counted_executable_pair_is_reachable_except_pending_media():
    reg = _reg()
    eps = entry_points(reg)
    pending_pairs = {(r, c) for r, c, _ in PENDING_FM4_MEDIA}
    for (r, c) in reg.impls:
        if not reg.executable_pair(r, c):
            continue
        reached = [w for (r2, c2, w), e in eps.items() if (r2, c2) == (r, c) and e]
        assert reached or (r, c) in pending_pairs, f"{r} {c} is counted executable but has no runtime entry point"
    c = reg.counts()
    reachable_pairs = {(r, c_) for (r, c_, _), e in eps.items() if e and reg.executable_pair(r, c_)}
    # counts() includes the six pending media pairs until fm-4 is integrated
    assert c["executable_capabilities"] == len(reachable_pairs | (pending_pairs & set(reg.impls)))
    assert len(pending_pairs) == 6


def test_entry_points_are_authorized_spec_mappings():
    reg = _reg()
    for (r, c, w), e in entry_points(reg).items():
        assert reg.is_mapped(r, c, w)
        if e:
            assert reg.authorize_step(r, c, w).decision.value == "ALLOW", (r, c, w)
