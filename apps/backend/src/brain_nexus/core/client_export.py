"""CSV downloads of a client: content, monthly figures, properties (Mission 45, tasks T17 and T42; sandbox).

A file holds exactly what the person sees on the pages: the same stores read it, under the same limits (brands and properties
open to the person). A person who may only look gets no file. Every download is recorded. Cells that a spreadsheet would take
for a formula are written as text. Nothing here is a cost or a supplier's name.
"""

from __future__ import annotations

import csv as csvlib
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.config.settings import Settings
from brain_nexus.core.access_grants import require_analyst
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_insights import MONTH, ClientInsights
from brain_nexus.core.clients import ClientError, ClientStore, target_tenant
from brain_nexus.core.content_items import ContentCenter, ContentError
from brain_nexus.core.properties import PropertyStore
from brain_nexus.infra.db import Database

MAX_ROWS = 5000
KINDS = {"branded": "branded", "generic": "generic", "adjacent": "neighbouring subject"}  # in the words of the pages
CONTENT = ("brand_name", "title", "format_label", "language", "platform", "status_label", "version", "created_at", "updated_at",
           "scheduled_at", "published_at", "synthetic", "content_id")


def cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (list, tuple)):
        v = ", ".join(str(x) for x in v)
    s = str(v).replace("\r", " ").replace("\n", " ")
    return "'" + s if s.lstrip()[:1] in ("=", "+", "-", "@", "\t") and not isinstance(v, (int, float)) else s


@dataclass
class ClientExport:
    db: Database
    settings: Settings

    def csv(self, p: Principal, tenant_id: str, what: str, *, brand_id: str | None = None, month: str | None = None
            ) -> tuple[str, bytes]:
        tid = target_tenant(p, tenant_id)
        if not p.human:
            raise ClientError(403, "FORBIDDEN", "downloads are for people")
        require_analyst(p)
        if month is not None and not MONTH.match(month):
            raise ClientError(422, "VALIDATION_FAILED", "month must be YYYY-MM")
        month = month or datetime.now(timezone.utc).strftime("%Y-%m")
        head, rows = {"content": self._content, "figures": self._figures, "properties": self._properties}[what](p, tid, brand_id, month)
        buf = io.StringIO()
        w = csvlib.writer(buf, lineterminator="\r\n")
        w.writerow(head)
        w.writerows([cell(v) for v in r] for r in rows)
        with self.db.scoped(tid) as conn:
            ClientStore(self.db, self.settings)._audit_both(conn, p, tid, "client.exported", {
                "what": what, "brand_id": brand_id or p.scope.brand_id, "month": month, "rows": len(rows)},
                brand=brand_id or p.scope.brand_id)
        name = re.sub(r"[^a-z0-9-]+", "-", f"{tid}-{what}{'' if what == 'properties' else '-' + month}".lower())
        return f"{name}.csv", b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")

    def _content(self, p: Principal, tid: str, brand: str | None, month: str) -> tuple[tuple[str, ...], list[list[Any]]]:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
        end = start.replace(year=start.year + start.month // 12, month=start.month % 12 + 1)
        center, rows = ContentCenter(self.db, self.settings), []
        while True:
            try:
                page = center.list(p, tenant_id=tid, brand_id=brand, created_from=start, created_to=end, limit=100, offset=len(rows))
            except ContentError as e:
                raise ClientError(e.status, e.code, e.message) from None
            rows += [[it.get(k) for k in CONTENT] for it in page["items"]]
            if len(rows) > MAX_ROWS:
                raise ClientError(422, "TOO_MUCH_FOR_ONE_FILE", f"more than {MAX_ROWS} rows; choose one brand")
            if not page["items"] or len(rows) >= page["total"]:
                break
        return ("Brand", "Title", "Format", "Language", "Platform", "State", "Version", "Created", "Changed", "Planned for",
                "Published", "Contains test material", "Content id"), rows

    def _figures(self, p: Principal, tid: str, brand: str | None, month: str) -> tuple[tuple[str, ...], list[list[Any]]]:
        a = ClientInsights(self.db, self.settings).analytics(p, tid, month=month)
        with self.db.scoped(tid) as conn:
            names = {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t"), {"t": tid})}
        if brand is not None and brand not in names:
            raise ClientError(404, "NOT_FOUND", "brand not found")

        def line(name: str, x: dict[str, Any]) -> list[Any]:
            return [name, month, *(x["runs"][k] for k in ("total", "succeeded", "failed", "held")), x["content_packages"],
                    x["approvals_pending"]]

        rows = [line(names.get(x["brand_id"], x["brand_id"]), x) for x in a["brands"] if brand in (None, x["brand_id"])]
        if brand is None:
            rows.append(line("All brands in this file", a["totals"]))
        return ("Brand", "Month", "Automation runs", "Finished", "Failed", "Waiting", "Content pieces", "Approvals open"), rows

    def _properties(self, p: Principal, tid: str, brand: str | None, month: str) -> tuple[tuple[str, ...], list[list[Any]]]:
        return ("Brand", "Property", "Type", "State", "Languages", "Regions", "Switched on", "Approved addresses", "Property id"), [
            [x["brand_name"], x["name"], KINDS[x["kind"]], x["status"], x["languages"], x["regions"],
             [f for f, on in x["switches"].items() if on], x["approved_destinations"], x["property_id"]]
            for x in PropertyStore(self.db, self.settings).list(p, tid, brand)]


__all__ = ["ClientExport", "cell"]
