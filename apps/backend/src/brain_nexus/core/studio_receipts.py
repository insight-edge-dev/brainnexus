"""Selections of a client: made here, taken out as a file, read in again as a draft, and decided about by a second person (Mission 45, UI 11).

``export`` checks a choice, calculates it and writes the file; nothing is stored but the audit entry. ``add`` reads a file: the costs in it
are never believed, they are calculated again (``selection_costs``) and a difference is kept with the draft. ``decide`` is the word of
another person. Nothing here buys, bills or switches on anything: no subscription, brand, account, budget or permission is touched.

The table is that of 0070. ``receipt_id`` is the file's own id, so one file can be read in once for a client; the primary key decides that.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, text

from brain_nexus.core import selection_costs as costs
from brain_nexus.core import selection_files as files
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.commercial.common import now_utc
from brain_nexus.core.content_items import FORMAT_LABELS, ContentError
from brain_nexus.core.piece_store import PieceStore, uid
from brain_nexus.core.separation import is_same_person

ROLES = frozenset({"tenant_admin", "brand_editor"})
SECOND = "Another person decides about it."
OLD = "This draft is from an earlier version of this page and has no costs that were calculated here. It can only be rejected."

_COLS = "receipt_id, reference, receipt_sha256, draft, issued_at, state, imported_by, imported_at, reviewed_by, reviewed_at, review_note"


def _choice(draft: Any) -> files.SelectionChoice | None:
    """The choice of a stored draft; ``None``: a draft that this version did not write."""
    if not isinstance(draft, dict) or draft.get("format") != files.FORMAT:
        return None
    try:
        return files.SelectionChoice.model_validate(draft.get("choice"))
    except ValidationError:
        return None


class StudioReceipts(PieceStore):
    def _client(self, p: Principal, tenant_id: str | None) -> str:
        (tid, own), *_ = self.center.scopes(p, tenant_id)
        if own is not None or p.brands is not None:
            raise ContentError(403, "FORBIDDEN", "A selection is about the whole client. Your account belongs to a part of it.")
        return tid

    def view(self, p: Principal, tenant_id: str | None = None) -> dict[str, Any]:
        tid = self._client(p, tenant_id)
        self.center._audit(p, "platform.content.viewed", {"client": tid, "part": "selections"})
        with self.db.scoped(tid) as conn:
            return self._view(conn, p, tid)

    def _now(self, conn: Connection, tid: str, choice: files.SelectionChoice) -> dict[str, Any]:
        """The costs of today for a waiting draft. A plan or brand that is gone is a reason, not an error of the page."""
        try:
            now = costs.calculate(conn, tid, choice)
        except ContentError as e:
            return {"total_paisa": None, "missing": [e.message]}
        return {"total_paisa": now["total_paisa"], "missing": now["missing"]}

    def _view(self, conn: Connection, p: Principal, tid: str) -> dict[str, Any]:
        why, names, items = self.may(p, ROLES), costs.brands_of(conn, tid), []
        for r in conn.execute(text(f"SELECT {_COLS} FROM studio_receipts WHERE tenant_id = :t ORDER BY imported_at DESC LIMIT 50"), {"t": tid}).mappings():
            x, c, waits = row(r), _choice(r["draft"]), r["state"] == "draft"
            mine = waits and is_same_person(conn, tid, p, r["imported_by"])
            d = r["draft"] if c else {}
            items.append({
                "selection_id": str(r["receipt_id"]), "title": x["reference"], "checksum": x["receipt_sha256"], "made_at": x["issued_at"],
                **{k: x[k] for k in ("state", "imported_by", "imported_at", "reviewed_by", "reviewed_at", "review_note")},
                "wishes": [{"brand": names.get(b.brand, b.brand) if b.brand else "A new brand", "channel": costs.CHANNELS.get(w.channel, w.channel),
                            "format": FORMAT_LABELS.get(w.format, w.format), "pieces_per_month": w.pieces_per_month}
                           for b in (c.brands if c else []) for w in b.pieces],
                "brands": len(c.brands) if c else None, "costs": d.get("costs"), "difference": d.get("difference") or [],
                "costs_now": self._now(conn, tid, c) if c and waits else None,
                "accept_blocked": OLD if waits and c is None else None,
                "review_blocked": (why or (SECOND if mine else None)) if waits else None})
        return {"items": items, "can_change": why is None, "why_not": why, "offer": costs.offer(conn, tid)}

    def export(self, p: Principal, choice: files.SelectionChoice) -> dict[str, Any]:
        """The file of a choice, with the costs of this moment."""
        self.require(p, ROLES)
        tid = self._client(p, None)
        with self.db.scoped(tid) as conn:
            now = costs.calculate(conn, tid, choice)
            c, body = files.write(tid, choice, {k: now[k] for k in files.UsedPrices.model_fields}, now["total_paisa"])
            self.audit(conn, p, tid, None, "studio.selection_exported", c.file_id,
                       {"plan": choice.plan, "total_paisa": now["total_paisa"], **c.prices.model_dump()})
        return {"filename": f"selection-{c.made_at[:10]}-{c.file_id[:8]}.json", "text": body, "costs": now}

    def add(self, p: Principal, raw: str) -> dict[str, Any]:
        """Read a file as a draft. A refusal stores nothing."""
        self.require(p, ROLES)
        tid = self._client(p, None)
        c, sha = files.read(raw)
        if c.client != tid:
            raise ContentError(403, "OTHER_CLIENT", "This file belongs to another client. It cannot be read in here.")
        old = files.age(c.when(), now_utc())
        known = ContentError(409, "FILE_KNOWN", "This file was read in already. It is in the list below.")
        with self.db.scoped(tid) as conn:
            if conn.execute(text("SELECT 1 FROM studio_receipts WHERE tenant_id = :t AND receipt_id = :i"), {"t": tid, "i": c.file_id}).first():
                raise known
            now = costs.calculate(conn, tid, c.choice)
            differs = old + costs.difference(c.costs.total_paisa, c.prices.model_dump(), now)
            draft = {"format": files.FORMAT, "version": files.VERSION, "choice": c.choice.model_dump(), "costs": now, "difference": differs}
            new = conn.execute(text(
                "INSERT INTO studio_receipts (tenant_id, receipt_id, reference, receipt_sha256, receipt, draft, issued_at, imported_by) VALUES"
                " (:t, :i, :r, :s, CAST(:f AS jsonb), CAST(:d AS jsonb), :m, :a) ON CONFLICT (tenant_id, receipt_id) DO NOTHING RETURNING receipt_id"),
                {"t": tid, "i": c.file_id, "r": f"{now['lines'][0]['text']}, selection of {c.made_at[:10]}"[:200], "s": sha, "f": json.dumps(c.model_dump()),
                 "d": json.dumps(draft), "m": c.when(), "a": p.actor_id}).first()
            if new is None:  # somebody read it at the same moment
                raise known
            self.audit(conn, p, tid, None, "studio.selection_imported", c.file_id,
                       {"checksum": sha, "plan": c.choice.plan, "total_paisa": now["total_paisa"], "file_total_paisa": c.costs.total_paisa,
                        "differs": bool(differs), "plan_terms_version": now["plan_terms_version"], "credit_price_version": now["credit_price_version"]})
            return self._view(conn, p, tid)

    def decide(self, p: Principal, selection_id: str, accept: bool, note: str, seen_total_paisa: int | None = None) -> dict[str, Any]:
        """The word of a second person about the draft. ``seen_total_paisa``: the costs of today they had before them when they accepted."""
        self.require(p, ROLES)
        tid = self._client(p, None)
        key = {"t": tid, "i": uid(selection_id, "selection")}
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT state, imported_by, draft FROM studio_receipts WHERE tenant_id = :t AND receipt_id = :i FOR UPDATE"), key).mappings().first()
            if r is None:
                raise ContentError(404, "NOT_FOUND", "selection not found")
            if r["state"] != "draft":
                raise ContentError(409, "ALREADY_DECIDED", "Somebody decided this already.")
            if is_same_person(conn, tid, p, r["imported_by"]):
                raise ContentError(409, "SECOND_PERSON", SECOND)
            detail: dict[str, Any] = {"note": note.strip()}
            if accept:
                if (c := _choice(r["draft"])) is None:
                    raise ContentError(409, "OLD_SELECTION", OLD)
                now = costs.calculate(conn, tid, c)
                if now["total_paisa"] is None:
                    raise ContentError(409, "COSTS_NOT_KNOWN", "The costs cannot be calculated, so this cannot be accepted. " + " ".join(now["missing"]))
                if now["total_paisa"] != seen_total_paisa:
                    raise ContentError(409, "PRICES_CHANGED", f"The costs of today are {costs.rupees(now['total_paisa'])}. Look at them and decide again.")
                detail |= {k: now[k] for k in ("total_paisa", "plan_terms_version", "credit_price_version")}
            conn.execute(text("UPDATE studio_receipts SET state = :s, reviewed_by = :by, reviewed_at = clock_timestamp(), review_note = :n WHERE"
                              " tenant_id = :t AND receipt_id = :i"),
                         {**key, "s": "accepted" if accept else "rejected", "by": p.actor_id, "n": note.strip()})
            self.audit(conn, p, tid, None, "studio.selection_accepted" if accept else "studio.selection_rejected", str(key["i"]), detail)
            return self._view(conn, p, tid)


__all__ = ["StudioReceipts"]
