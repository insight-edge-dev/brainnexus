"""Temporary measurement."""
import time
import warnings

from sqlalchemy import event

from brain_nexus.core import work_holds
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests import tmp_old_holds
from brain_nexus.tests.test_m43_content_index import center, clients, who  # noqa: F401


def test_measure(center, clients, db, settings):  # noqa: F811
    p = who(operator_tenant(), role="platform_admin")
    stages = [{"index": i, "key": f"s{i}", "status": "DONE", "reason": "x" * 200, "output": {"t": "lorem ipsum " * 300}} for i in range(15)]
    clients([f"{i:02d}" for i in range(20)], 100, stages)
    clients([f"e{i:02d}" for i in range(60)], 0)
    work_holds.holds(db, settings, p)
    for name, f in (("old", tmp_old_holds.holds), ("new", work_holds.holds), ("old", tmp_old_holds.holds), ("new", work_holds.holds)):
        n, note = [], lambda *a: n.append(1)  # noqa: B023,E731
        event.listen(db.engine, "before_cursor_execute", note)
        t = time.perf_counter()
        out = f(db, settings, p)
        t = time.perf_counter() - t
        event.remove(db.engine, "before_cursor_execute", note)
        warnings.warn(f"MEASURED {name}: {t:.2f} s, {len(n)} statements, {len(out['items'])} of {out['total']}", stacklevel=1)
