"""Which model a provider really used, beside the one that was ordered (Mission 45, T27; sandbox, pre-T00).

The gateway notes it after each real order that worked: one measurement for each provider, model and client, and only when the
answer says something new. A dated version of the ordered name fits. An answer that names no model is stored as "unknown" and
never counts as fitting: pictures, voices and films come without the name.

Another model is an alert for the platform until a later answer fits again. Orders go on: a person decides, tests the model again
and can stop the provider with the emergency switch.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

SOURCE, MEASURE = "served_model", "served_model"
_DATED = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8}|\d{4})")


def fits(ordered: str, served: str | None) -> bool | None:
    """None: the answer named no model, so nobody knows."""
    if not served:
        return None
    return served == ordered or bool(served.startswith(ordered) and _DATED.fullmatch(served[len(ordered):]))


def note(conn: Connection, tenant: str, provider: str, ordered: str, served: str | None, request_id: str) -> bool:
    """Store what this answer said, when it differs from the last one of this client. True: stored."""
    subject, ok = f"{provider}:{ordered}"[:200], fits(ordered, served)
    last = conn.execute(text("SELECT detail->>'served' FROM guardian_measurements WHERE tenant_id=:t AND measure=:m AND subject=:s"
                             " AND measured_at > now() - interval '1 day' ORDER BY measured_at DESC, seq DESC LIMIT 1"),
                        {"t": tenant, "m": MEASURE, "s": subject}).first()
    if last is not None and last[0] == served:
        return False
    ME.store(conn, tenant, MEASURE, subject, None if ok is None else float(not ok), "differs", "ok" if ok else "critical",
             "answer of the provider", provider=provider, ordered=ordered, served=served, request_id=request_id)
    return True


class ServedModels:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def read(self) -> list[dict[str, Any]]:
        """The newest answer for each model, whichever client ordered it."""
        new: dict[str, dict[str, Any]] = {}
        for t in dict.fromkeys([operator_tenant(), *self.store.tenant_ids()]):
            with self.db.scoped(t) as conn:
                for r in conn.execute(text(
                        "SELECT DISTINCT ON (subject) subject, value, detail, measured_at FROM guardian_measurements WHERE"
                        " tenant_id=:t AND measure=:m ORDER BY subject, measured_at DESC, seq DESC"), {"t": t, "m": MEASURE}).mappings():
                    if r["subject"] not in new or r["measured_at"] > new[r["subject"]]["at"]:
                        d = r["detail"]
                        new[r["subject"]] = {"provider_id": d["provider"], "ordered": d["ordered"], "served": d.get("served"),
                                             "state": "unknown" if r["value"] is None else "critical" if r["value"] else "ok",
                                             "request_id": d["request_id"], "tenant_id": t, "at": r["measured_at"]}
        return [{**x, "at": x["at"].isoformat()} for _, x in sorted(new.items())]

    def check(self) -> int:
        """Only an answer that fits closes the alert: one without a name, or no order for a long time, closes nothing."""
        rows, op = self.read(), operator_tenant()
        found = [AL.Finding(SOURCE, "served_model.differs", self._fp(x), "critical",
                            f"{x['provider_id']} used another model than the one ordered",
                            f"Ordered: {x['ordered']}. Used: {x['served']}. Orders go on.",
                            "Look at the plan and the models in the account of the provider, then test the model again. The emergency"
                            " switch stops this provider.", "/platform/guardian/providers", "provider", x["provider_id"])
                 for x in rows if x["state"] == "critical"]
        fit = {self._fp(x) for x in rows if x["state"] == "ok"}
        self.store.ensure_operator()
        with self.db.scoped(op) as conn:
            keep = [r[0] for r in conn.execute(text("SELECT fingerprint FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND"
                                                    " state='open'"), {"t": op, "s": SOURCE}) if r[0] not in fit]
            AL.settle(conn, op, SOURCE, found, keep=keep, how="a later answer named the ordered model")
        return len(found)

    @staticmethod
    def _fp(x: dict[str, Any]) -> str:
        return f"served-model:{x['provider_id']}:{x['ordered']}"[:200]


__all__ = ["MEASURE", "SOURCE", "ServedModels", "fits", "note"]
