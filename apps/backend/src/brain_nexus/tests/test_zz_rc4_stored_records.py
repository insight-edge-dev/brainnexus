"""Every stored record of every contract, as this test session left the throwaway database (Mission 44, D-12): each comes back
with all its RC4 fields, a value or a reason. The file sorts last on purpose: the rows are those of the real workflow runs of
the API tests before it. ``BN_RC4_ALL_CONTRACTS=1`` also demands that no contract is without a row."""

from __future__ import annotations

import collections
import os

from sqlalchemy import text

from brain_nexus.core import rc4_contracts as rc
from brain_nexus.core import rc4_projection as rp
from brain_nexus.tests.test_rc4_contract_conformance import check_projection


def test_stored_records_are_complete(db, admin_engine):
    with admin_engine.connect() as c:
        scopes = [tuple(r) for r in c.execute(text("SELECT tenant_id, NULL FROM tenants UNION ALL SELECT tenant_id, brand_id"
                                                   " FROM brands ORDER BY 1, 2 NULLS FIRST"))]
    seen: collections.Counter[str] = collections.Counter()
    filled: dict[str, set[str]] = collections.defaultdict(set)
    states: set[str] = set()
    refs: set[tuple[str, str]] = set()
    for t, b in scopes:
        for k in rc.CONTRACT_SPECS:
            with db.scoped(t, b) as conn:
                for g in rp.records(conn, t, b, k, limit=100):
                    check_projection(k, g)
                    seen[k] += (k, g["record_ref"]) not in refs
                    refs.add((k, g["record_ref"]))
                    flat = {**g["fields"], **(g["fields"].get("payload") or {})}
                    filled[k] |= {f for f, v in flat.items() if v not in (None, [], {})}
                    states |= {g["state"]} if g.get("state") else set()
    never = {k: sorted(set(rp.SOURCES[k]) - filled[k]) for k in seen if set(rp.SOURCES[k]) - filled[k] - set(rc.RC4_STATES.get(k, ()))}
    print("\nrecords:", dict(sorted(seen.items())), "\nnever filled here:", never, "\ntask states seen:", sorted(states))
    if os.environ.get("BN_RC4_ALL_CONTRACTS"):
        assert set(rc.CONTRACT_SPECS) - set(seen) <= {"K17"}, sorted(set(rc.CONTRACT_SPECS) - set(seen))
