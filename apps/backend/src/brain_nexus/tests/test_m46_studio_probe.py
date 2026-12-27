"""TEMPORARY: which statements one studio draft sends, and from where. Removed before the merge."""
import re
import sys
from collections import Counter

import pytest
from sqlalchemy import event

from brain_nexus.tests.test_cb_api import B2, CH2, H2, OBJ, P_B2, _idem, client  # noqa: F401


def test_which_statements(client, db):  # noqa: F811
    seen, sql, begun = Counter(), Counter(), [0]

    def before(_c, _cur, statement, *_):
        f, at = sys._getframe(1), []
        while f and len(at) < 3:
            n = f.f_code.co_filename
            if "/brain_nexus/" in n and "/infra/db" not in n and "/tests/" not in n:
                at.append(f"{n.rsplit('/', 1)[1]}:{f.f_lineno}:{f.f_code.co_name}")
            f = f.f_back
        s = re.sub(r"\s+", " ", statement)[:90]
        seen[(" < ".join(at), s)] += 1
        sql[s] += 1

    body = {"brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2, "brief": "Topic: Forex risk management\n\n" + OBJ,
            "format": "text", "engine": "central_brain"}
    client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
    event.listen(db.engine, "before_cursor_execute", before)
    event.listen(db.engine, "begin", lambda _c: begun.__setitem__(0, begun[0] + 1))
    client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
    print("TRANSACTIONS", begun[0], "STATEMENTS", sum(sql.values()))
    for s, n in sql.most_common(45):
        print(f"SQL {n:4d} {s}")
    for (at, s), n in seen.most_common(70):
        print(f"AT {n:4d} {at} | {s}")
    pytest.fail("measured")
