"""Synthetic registry fixtures (tests / explicit demo seeding only; never inserted automatically, never into the
persistent DB by any code path here). Every row says ``synthetic = true``; ``RegistryStore.resolve`` ignores them,
so a synthetic fixture can never let a workflow proceed."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from brain_nexus.core.authz import Principal
from brain_nexus.publishing.registries.store import RegistryStore

FIXTURE_AUTHOR = "fixture:registry-author"
FIXTURE_REVIEWER = "fixture:registry-reviewer"


def seed_synthetic(store: RegistryStore, p: Principal, brand_id: str,
                   rows: list[tuple[str, str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Insert (registry, subject_key, value) rows as synthetic RECORDs with a synthetic APPROVED review."""
    author = replace(p, actor_id=FIXTURE_AUTHOR, human=False)
    reviewer = replace(p, actor_id=FIXTURE_REVIEWER, human=False)
    out = []
    for registry, key, value in rows:
        e = store._insert(author, brand_id, registry, key, "RECORD", value, "synthetic fixture", synthetic=True,
                          author_role="fixture")
        out.append(store.review(reviewer, brand_id, e["entry_id"], "APPROVED", "synthetic fixture", synthetic=True))
    return out


__all__ = ["seed_synthetic", "FIXTURE_AUTHOR", "FIXTURE_REVIEWER"]
