"""Which plan steps may run at the same time (Mission 44; beyond RC4; sandbox, pre-T00).

Until now every step waited for the one before it. A step really has to wait only for the steps whose results it
reads. ``READS`` records those reads per workflow. They were measured, not guessed: for every step the inputs built by
``CentralBrain.build_inputs`` were compared with each earlier result removed and changed, over all Central Brain tests;
``tests/test_m44_parallel_steps.py`` repeats that proof. The rules, all deterministic:

* a workflow that is not listed, or a step that runs another capability than the measured ones, keeps the old order;
* a step of a guard, approval, budget or publishing role (``BARRIER_ROLES``) waits for everything before it, and
  everything after it waits for it, whatever it reads;
* a step receives the results of the steps it depends on, directly or through others, and nothing else.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

# Fact checking, publishing, compliance, rights, risk audit, operations/budget, access, recovery, memory, governance.
BARRIER_ROLES = frozenset({"A16", "A29", "A41", "A42", "A43", "A44", "A45", "A46", "A47", "A48", "A53"})

# workflow -> step index -> (steps whose results it reads, capabilities this was measured with)
READS: dict[str, dict[int, tuple[tuple[int, ...], frozenset[str]]]] = {
    "W06": {1: ((), frozenset({"O03"})), 2: ((), frozenset({"C018"})), 3: ((2,), frozenset({"C096", "C021"})),
            4: ((2, 3), frozenset({"C038"})), 5: ((2, 3), frozenset({"C023"})), 6: ((3,), frozenset({"C036"})),
            7: ((1, 3, 4, 5, 6), frozenset({"O41"}))},
    "W08": {1: ((), frozenset({"C058"})), 2: ((1,), frozenset({"C022", "C023"})),
            3: ((1, 2), frozenset({"C051", "C052"})), 4: ((1, 2), frozenset({"C031"})),
            5: ((1,), frozenset({"C056", "C024"})), 6: ((1, 2, 3, 4, 5), frozenset({"C027", "C036"})),
            7: ((2, 3, 4, 5, 6), frozenset({"C039", "C033"}))},
    "W09": {1: ((), frozenset({"C021"})), 2: ((1,), frozenset({"C022", "C023"})),
            3: ((1, 2), frozenset({"C051"})), 4: ((1, 2), frozenset({"C031"})),
            5: ((1,), frozenset({"C056", "C024"})), 6: ((1, 2, 3, 4, 5), frozenset({"C027", "C036"})),
            7: ((2, 3, 4, 5, 6), frozenset({"C039", "C033"}))},
}


def closure(deps: Mapping[str, Iterable[str]], key: str) -> set[str]:
    """Every step ``key`` waits for, directly or through others."""
    out: set[str] = set()
    todo = list(deps.get(key, ()))
    while todo:
        d = todo.pop()
        if d not in out:
            out.add(d)
            todo.extend(deps.get(d, ()))
    return out


def dependencies(workflow_id: str, steps: list[tuple[int, str, str | None]]) -> dict[int, tuple[int, ...]]:
    """Dependencies between the executed steps ``(index, role, capability)``, given in plan order."""
    order = [i for i, _, _ in steps]
    table = READS.get(workflow_id)
    if table is None or any(i not in table or cap not in table[i][1] for i, _, cap in steps):
        return {i: (order[n - 1],) if n else () for n, i in enumerate(order)}
    full: dict[int, set[int]] = {}
    barrier: int | None = None
    for n, (i, role, _) in enumerate(steps):
        need = set(order[:n]) if role in BARRIER_ROLES else {d for d in table[i][0] if d in order[:n]}
        if barrier is not None:
            need.add(barrier)
        full[i] = need.union(*(full[d] for d in need)) if need else set()
        if role in BARRIER_ROLES:
            barrier = i
    # keep only the direct edges: a dependency already reached through another one is not repeated
    return {i: tuple(sorted(d for d in ds if not any(d in full[o] for o in ds if o != d))) for i, ds in full.items()}


__all__ = ["BARRIER_ROLES", "READS", "closure", "dependencies"]
