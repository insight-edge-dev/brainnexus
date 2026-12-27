"""Selections somebody exported from the Client Studio, kept as drafts (Mission 45, UI 11).

HELD: reading a file and checking its costs is not part of this repository. That part follows confidential material of the client's
business; where it may live is the owner's decision. Until then nothing can be checked, so nothing is imported, and the page says
so. What is here: the list of stored selections, and the word of a second person about a draft, which switches nothing on.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import PieceStore, uid

MAX_CHARS = 100_000
ROLES = frozenset({"tenant_admin", "brand_editor"})
NOT_HERE = ("Selections of the Client Studio cannot be read in yet: the part that checks their costs is not installed. The owner decides"
            " where it is kept.")

_COLS = "receipt_id, reference, receipt_sha256, draft, issued_at, state, imported_by, imported_at, reviewed_by, reviewed_at, review_note"


class StudioReceipts(PieceStore):
    def _client(self, p: Principal, tenant_id: str | None) -> str:
        (tid, own), *_ = self.center.scopes(p, tenant_id)
        if own is not None:
            raise ContentError(403, "FORBIDDEN", "A selection is about the whole client. Your account belongs to one brand of it.")
        return tid

    def view(self, p: Principal, tenant_id: str | None = None) -> dict[str, Any]:
        tid = self._client(p, tenant_id)
        self.center._audit(p, "platform.content.viewed", {"client": tid, "part": "client studio"})
        with self.db.scoped(tid) as conn:
            return self._view(conn, p, tid)

    def _view(self, conn: Connection, p: Principal, tid: str) -> dict[str, Any]:
        why, me = self.may(p, ROLES), self.key(conn, tid, p)
        items = []
        for r in conn.execute(text(f"SELECT {_COLS} FROM studio_receipts WHERE tenant_id = :t ORDER BY imported_at DESC LIMIT 50"), {"t": tid}).mappings():
            mine = p.actor_id == r["imported_by"] or me == human_key(conn, tid, r["imported_by"])
            items.append({**row(r), "receipt_id": str(r["receipt_id"]), "draft": r["draft"],
                          "review_blocked": None if r["state"] != "draft" else why or ("Another person decides about it." if mine else None)})
        return {"items": items, "ready": False, "can_import": False, "why_not": why or NOT_HERE}

    def add(self, p: Principal, raw: str) -> dict[str, Any]:
        """Refused as long as the check is not installed: an unchecked selection is never stored."""
        self.require(p, ROLES)
        self._client(p, None)
        raise ContentError(409, "PRICE_LIST_MISSING", NOT_HERE + " Nothing was imported.")

    def decide(self, p: Principal, receipt_id: str, accept: bool, note: str) -> dict[str, Any]:
        """The word of a second person about the draft. It creates and switches on nothing."""
        self.require(p, ROLES)
        tid = self._client(p, None)
        key = {"t": tid, "i": uid(receipt_id, "selection")}
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT state, imported_by FROM studio_receipts WHERE tenant_id = :t AND receipt_id = :i FOR UPDATE"), key).mappings().first()
            if r is None:
                raise ContentError(404, "NOT_FOUND", "selection not found")
            if r["state"] != "draft":
                raise ContentError(409, "ALREADY_DECIDED", "Somebody decided this already.")
            if p.actor_id == r["imported_by"] or self.key(conn, tid, p) == human_key(conn, tid, r["imported_by"]):
                raise ContentError(409, "SECOND_PERSON", "Another person decides about it.")
            conn.execute(text("UPDATE studio_receipts SET state = :s, reviewed_by = :by, reviewed_at = clock_timestamp(), review_note = :n WHERE"
                              " tenant_id = :t AND receipt_id = :i"),
                         {**key, "s": "accepted" if accept else "rejected", "by": p.actor_id, "n": note.strip()})
            self.audit(conn, p, tid, None, "studio.receipt_accepted" if accept else "studio.receipt_rejected", receipt_id, {"note": note.strip()})
            return self._view(conn, p, tid)


__all__ = ["MAX_CHARS", "NOT_HERE", "StudioReceipts"]
