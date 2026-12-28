"""The preparation of a live broadcast (Mission 45, C053): the order of the talk with cue cards, who moderates, a replacement recording and
the checks before the start.

A person goes live. The application starts nothing, holds no key for it and cannot see whether a broadcast runs, so the record knows only
"in preparation", "prepared" and "withdrawn". Another person than those who wrote it says that it is prepared, and only while nothing is
missing. It is looked at again whenever it is read: when the recording is no longer cleared or the time is over, "prepared" does not hold.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.own_posts import asks_personal, regulated
from brain_nexus.core.piece_store import AUTHOR_ROLES, TEAM, PieceStore, uid

PLATFORM = "youtube"
AHEAD = timedelta(days=366)
MAX_RECORDINGS = 50
# What a person looks at, and the parts of the record it is about: a change of one of them asks for a new look.
CHECKS: dict[str, tuple[str, tuple[str, ...]]] = {
    "account": ("The channel may go live: somebody looked in the account", ("platform",)),
    "sound": ("A test recording with the microphones of the broadcast can be understood well", ("place", "starts_at")),
    "picture": ("Picture and light were looked at in a test recording", ("place", "starts_at")),
    "network": ("The connection was measured at the place, and there is a second way", ("place", "starts_at")),
    "replacement": ("The replacement recording was played to its end on the device of the broadcast", ("replacement",)),
    "words": ("Names, figures and terms on the cards were compared with their sources", ("title", "language", "notice", "segments")),
    "people": ("Everybody who speaks agreed to be shown and knows the order", ("segments", "starts_at")),
    "moderation": ("The moderator has the rules and can remove messages", ("moderator", "rules", "starts_at"))}
_NUMBER = re.compile(r"\d")


def recordings(conn: Connection, tenant: str, brand: str, only: str | None = None) -> dict[str, dict[str, Any]]:
    """``{content_id: recording}``: finished videos of the brand whose newest approval stands, with why one cannot be used."""
    from brain_nexus.core import content_passport as CP
    from brain_nexus.core import corrections
    from brain_nexus.core.piece_store import runs_of
    from brain_nexus.media import rights_records
    from brain_nexus.memory import revocation

    sql = ("SELECT e.execution_id, e.brand_id, e.property_id, e.idempotency_key, e.objective, e.result FROM brain_executions e JOIN approvals a ON"
           " a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id AND a.approval_id::text = e.result->'state'->>'approval_id' WHERE e.tenant_id = :t"
           " AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c' AND NOT (e.objective ? 'test') AND a.decision = 'GO' AND"
           " (a.expires_at IS NULL OR a.expires_at > now()) AND (CAST(:only AS uuid[]) IS NULL OR e.execution_id = ANY(CAST(:only AS uuid[])))"
           " ORDER BY e.created_at DESC LIMIT :n")
    ids = None if only is None else [r["run_id"] for r in runs_of(conn, tenant, brand, only)]
    out: dict[str, dict[str, Any]] = {}
    for row in conn.execute(text(sql), {"t": tenant, "b": brand, "n": MAX_RECORDINGS, "only": ids}).mappings().all():
        run = CP._read(dict(row))
        sha = next((f["sha256"] for f in run.role("video") if f["mime_type"] == "video/mp4"), None)
        cid = CP.content_id_of(conn, tenant, dict(row))
        if sha is None or cid in out:
            continue
        ms = conn.execute(text("SELECT duration_ms FROM media_assets WHERE tenant_id = :t AND brand_id = :b AND sha256 = :s"),
                          {"t": tenant, "b": brand, "s": sha}).scalar()
        why = ("It is held: its approval, or something it was made with, was withdrawn." if revocation.approval_block(
                   conn, brand, run.state.get("approval_id")) else "A correction is open for it." if corrections.open_for(conn, tenant, brand, cid) else
               None if PLATFORM in rights_records.effective(conn, tenant, brand, sha)["uses"] else "Its rights are not cleared for YouTube.")
        out[cid] = {"content_id": cid, "title": str(run.state.get("title") or "Video"), "sha256": sha,
                    "seconds": round(ms / 1000) if ms else None, "blocked": why}
    return out


def problems(conn: Connection, tenant: str, brand: str, b: dict[str, Any], *, strict: bool, words: list[dict[str, str]],
             rules: list[dict[str, Any]], now: datetime) -> list[str]:
    """What is missing or wrong in the record itself, one sentence each. It can be saved like this, but not be called prepared."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.agents.central_brain.wording import matches
    from brain_nexus.core import brand_words
    from brain_nexus.core.piece_control import check
    from brain_nexus.media.creative.language import approved, for_brand

    out = []
    if datetime.fromisoformat(b["starts_at"]) <= now:
        out.append("The planned time is over. Set a new one.")
    if not b["replacement"]:
        out.append("Choose a recording that can be shown when the broadcast fails.")
    else:
        r = recordings(conn, tenant, brand, b["replacement"]["content_id"]).get(b["replacement"]["content_id"])
        if r is None:
            out.append("The replacement recording is no longer an approved video.")
        elif r["blocked"]:
            out.append(f"The replacement recording cannot be used. {r['blocked']}")
        elif r["sha256"] != b["replacement"]["sha256"]:
            out.append("The replacement recording was made again. Choose it once more.")
    speakers = {s["speaker"].casefold() for s in b["segments"]}
    if b["moderator"].casefold() in speakers:
        out.append("The moderator also speaks. Somebody else must read the messages meanwhile.")
    for i, s in enumerate(b["segments"], 1):
        if _NUMBER.search(s["card"]) and not s["source"]:
            out.append(f"Part {i} has a figure without a source. Say where it comes from.")
    said = "\n\n".join([b["title"], *(f"{s['title']}\n{s['card']}" for s in b["segments"]), b["notice"] or ""]).strip()
    if strict:
        with for_brand(tenant, brand):
            need = approved(b["language"], FINANCE_DISCLAIMER)
        if need is None:
            out.append("The notice for regulated subjects has no approved wording in this language yet.")
        elif need not in (b["notice"] or ""):
            out.append(f"This brand works on regulated subjects. Say at the beginning: “{need}”")
    # the notice was looked at above in its own language; a limit of the brand for the length of a post is none for cue cards
    whole = f"{said}\n{FINANCE_DISCLAIMER}" if strict else said
    stops, _ = check(whole, whole, financial=strict, language=None, platform=PLATFORM, limit=len(whole), rules=[r for r in rules if r.get("rule") != "format_limit"])
    if not matches(said, b["language"]):
        out.append(f"The cards are not in {'Hindi' if b['language'] == 'hi' else 'English'}, the language of the broadcast.")
    return [*out, *stops, *(f"“{x['found']}” is a word this brand never uses." for x in brand_words.look(said, words)["never"]),
            *asks_personal(b["title"], [x for s in b["segments"] for x in (s["title"], s["card"])])]


class Broadcasts(PieceStore):
    @staticmethod
    def may(p: Principal, roles: frozenset[str] = AUTHOR_ROLES, *, person: bool = True) -> str | None:
        """Mission 46: a broadcast belongs to the whole brand. Somebody limited to one property reads it."""
        return PieceStore.may(p, roles, person=person) or (None if property_in_scope(p, None) else WHOLE_BRAND)

    def require(self, p: Principal, roles: frozenset[str] = AUTHOR_ROLES) -> None:
        if self.may(p, roles) == WHOLE_BRAND:
            raise ContentError(403, "SCOPE_DENIED", WHOLE_BRAND)
        super().require(p, roles)

    # ---- reading
    def view(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self.brand(p, brand_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            return self._view(conn, p, tid, brand)

    def _judge(self, conn: Connection, tid: str, brand: str) -> dict[str, Any]:
        """What every record of the brand is measured by."""
        from brain_nexus.core.policy import PolicyStore

        words = conn.execute(text("SELECT settings->'words' FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": tid, "b": brand}).scalar()
        rules = (PolicyStore(self.db, self.settings).current(tid, brand) or {}).get("rules") or []
        return {"strict": regulated(conn, tid, brand), "words": words if isinstance(words, list) else [],
                "rules": json.loads(rules) if isinstance(rules, str) else rules, "now": datetime.now(timezone.utc)}

    @staticmethod
    def _rows(conn: Connection, tid: str, brand: str, plan: uuid.UUID | None = None) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(text(
            "SELECT * FROM (SELECT DISTINCT ON (plan_id) * FROM broadcast_plans WHERE tenant_id = :t AND brand_id = :b AND"
            " (CAST(:p AS uuid) IS NULL OR plan_id = :p) ORDER BY plan_id, revision DESC) x ORDER BY created_at DESC LIMIT 50"),
            {"t": tid, "b": brand, "p": plan}).mappings()]

    def _view(self, conn: Connection, p: Principal, tid: str, brand: str) -> dict[str, Any]:
        why, judge = self.may(p, TEAM), self._judge(conn, tid, brand)
        author = self.may(p)
        return {"brand_id": brand, "plans": [self._one(conn, p, tid, brand, r, judge) for r in self._rows(conn, tid, brand)],
                "recordings": [{k: r[k] for k in ("content_id", "title", "seconds", "blocked")} for r in recordings(conn, tid, brand).values()],
                "can_change": author is None, "can_check": why is None, "why_not": why or author}

    def _one(self, conn: Connection, p: Principal, tid: str, brand: str, r: dict[str, Any], judge: dict[str, Any]) -> dict[str, Any]:
        b, seen = r["body"], r["checks"]
        gone = r["step"] == "withdrawn"
        wrong = [] if gone else problems(conn, tid, brand, b, **judge)
        left = [k for k in CHECKS if k not in seen]
        at, parts = 0, []
        for s in b["segments"]:
            parts.append({**s, "from_minute": at})
            at += s["minutes"]
        return {"plan_id": str(r["plan_id"]), "revision": r["revision"], "sha256": r["body_sha256"], "state": "prepared" if r["step"] == "prepared" else "withdrawn" if gone else "draft",
                "holds": r["step"] == "prepared" and not wrong, **{k: b[k] for k in ("title", "purpose", "starts_at", "place", "language", "moderator", "rules", "notice")},
                "replacement": {k: b["replacement"][k] for k in ("content_id", "title")} if b["replacement"] else None, "segments": parts, "minutes": at,
                "problems": wrong, "checks": [{"key": k, "label": label, "done": k in seen, **{x: (seen.get(k) or {}).get(x) for x in ("by", "at", "note")}}
                                              for k, (label, _) in CHECKS.items()],
                "last_step": r["step"], "note": r["note"], "changed_by": r["created_by"], "changed_at": format_utc(r["created_at"]),
                "can_decide": not gone and self._decides(conn, p, tid, r["plan_id"], judge["strict"]) is None,
                "why_not_prepared": None if gone or r["step"] == "prepared" else self._why_not(conn, p, tid, r, judge["strict"], wrong, left)}

    def _why_not(self, conn: Connection, p: Principal, tid: str, r: dict[str, Any], strict: bool, wrong: list[str], left: list[str]) -> str | None:
        """Why this person cannot say now that it is prepared."""
        if (why := self._decides(conn, p, tid, r["plan_id"], strict)) is not None:
            return why
        if wrong:
            return "Something is missing: " + " ".join(wrong)
        return f"{len(left)} check(s) before the start are not done." if left else None

    def _decides(self, conn: Connection, p: Principal, tid: str, plan: uuid.UUID, strict: bool) -> str | None:
        if (why := self.may(p, frozenset({"financial_reviewer" if strict else "sandbox_approver"}))) is not None:
            return ("This brand works on regulated subjects, so somebody with the role financial reviewer says that it is prepared."
                    if strict and self.may(p, TEAM) is None else why)
        wrote = conn.execute(text("SELECT EXISTS (SELECT 1 FROM broadcast_plans WHERE tenant_id = :t AND plan_id = :p AND step = 'content' AND created_key = :k)"),
                             {"t": tid, "p": plan, "k": self.key(conn, tid, p)}).scalar()
        return "You wrote a part of it. Another person says that it is prepared." if wrote else None

    # ---- writing
    def _body(self, conn: Connection, tid: str, brand: str, d: dict[str, Any], have: dict[str, Any] | None) -> dict[str, Any]:
        start = datetime.fromisoformat(d["starts_at"]).astimezone(timezone.utc)
        if (have is None or have["starts_at"] != format_utc(start)) and not datetime.now(timezone.utc) < start < datetime.now(timezone.utc) + AHEAD:
            raise ContentError(422, "TIME_NOT_POSSIBLE", "The start lies in the future, at most a year ahead.")
        spare = None
        if (cid := d["replacement"]) is not None:
            r = recordings(conn, tid, brand, cid).get(cid)
            if r is None:
                raise ContentError(409, "NO_RECORDING", "Only an approved video of this brand can be the replacement.")
            if r["blocked"]:
                raise ContentError(409, "RECORDING_BLOCKED", f"This video cannot be the replacement. {r['blocked']}")
            spare = {k: r[k] for k in ("content_id", "title", "sha256")}

        def one(v: Any) -> str | None:
            return " ".join(str(v or "").split()) or None
        out = {"platform": PLATFORM, "starts_at": format_utc(start), "language": d["language"], "replacement": spare,
               **{k: one(d[k]) for k in ("title", "purpose", "place", "moderator", "notice")}, "rules": d["rules"].strip(),
               "segments": [{"title": one(s["title"]), "minutes": s["minutes"], "speaker": one(s["speaker"]), "card": s["card"].strip(), "source": one(s["source"])}
                            for s in d["segments"]]}
        if not all((out["title"], out["purpose"], out["place"], out["moderator"], out["rules"], *(x for s in out["segments"] for x in (s["title"], s["speaker"], s["card"])))):
            raise ContentError(422, "VALIDATION_FAILED", "Fill in every field that is not marked as optional.")
        return out

    def _store(self, conn: Connection, p: Principal, tid: str, brand: str, plan: uuid.UUID, revision: int, step: str, body: dict[str, Any],
               checks: dict[str, Any], note: str | None = None) -> None:
        from brain_nexus.core.content_passport import digest

        conn.execute(text(
            "INSERT INTO broadcast_plans (plan_id, revision, tenant_id, brand_id, step, body, body_sha256, checks, note, created_by, created_key)"
            " VALUES (:p, :r, :t, :b, :s, CAST(:bo AS jsonb), :h, CAST(:c AS jsonb), :n, :by, :k)"),
            {"p": plan, "r": revision, "t": tid, "b": brand, "s": step, "bo": json.dumps(body, ensure_ascii=False), "h": digest(body),
             "c": json.dumps(checks, ensure_ascii=False), "n": note, "by": p.actor_id, "k": self.key(conn, tid, p)})
        self.audit(conn, p, tid, brand, f"content.broadcast_{step}", str(plan), {"revision": revision})

    def _have(self, conn: Connection, tid: str, brand: str, plan_id: str, revision: int) -> dict[str, Any]:
        plan = uid(plan_id, "broadcast")
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"broadcast:{plan}"})
        r = next(iter(self._rows(conn, tid, brand, plan)), None)
        if r is None:
            raise ContentError(404, "NOT_FOUND", "this broadcast was not found")
        if r["revision"] != revision or r["step"] == "withdrawn":
            raise ContentError(409, "VERSION_CHANGED", "Somebody changed this record. Open it again.")
        return r

    def make(self, p: Principal, brand_id: str, d: dict[str, Any]) -> dict[str, Any]:
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            self._store(conn, p, tid, brand, uuid.uuid4(), 1, "content", self._body(conn, tid, brand, d, None), {})
            return self._view(conn, p, tid, brand)

    def change(self, p: Principal, brand_id: str, plan_id: str, revision: int, d: dict[str, Any]) -> dict[str, Any]:
        """A new revision. It is in preparation again, and the checks of what changed are open again."""
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            r = self._have(conn, tid, brand, plan_id, revision)
            body = self._body(conn, tid, brand, d, r["body"])
            other = {k for k in body if body[k] != r["body"].get(k)}
            if not other:
                raise ContentError(409, "NOTHING_CHANGED", "Nothing changed.")
            keep = {k: v for k, v in r["checks"].items() if k in CHECKS and not other & set(CHECKS[k][1])}
            self._store(conn, p, tid, brand, r["plan_id"], revision + 1, "content", body, keep)
            return self._view(conn, p, tid, brand)

    def check(self, p: Principal, brand_id: str, plan_id: str, revision: int, key: str, done: bool, note: str | None) -> dict[str, Any]:
        """Somebody of the team looked at one point, or takes that back. What was seen is written down."""
        self.require(p, TEAM)
        tid, brand = self.brand(p, brand_id)
        said = (note or "").strip()
        if key not in CHECKS:
            raise ContentError(422, "VALIDATION_FAILED", "This check does not exist.")
        if done and len(said) < 5:
            raise ContentError(422, "NOTE_REQUIRED", "Write what you looked at and what you saw.")
        with self.db.scoped(tid, brand) as conn:
            r = self._have(conn, tid, brand, plan_id, revision)
            if key == "replacement" and done and not r["body"]["replacement"]:
                raise ContentError(409, "NO_RECORDING", "Choose the replacement recording first.")
            if not done and key not in r["checks"]:
                raise ContentError(409, "NOTHING_CHANGED", "This check is open already.")
            checks = {k: v for k, v in r["checks"].items() if k != key}
            if done:
                checks[key] = {"by": p.actor_id, "at": format_utc(datetime.now(timezone.utc)), "note": said}
            self._store(conn, p, tid, brand, r["plan_id"], revision + 1, "check", r["body"], checks)
            return self._view(conn, p, tid, brand)

    def decide(self, p: Principal, brand_id: str, plan_id: str, revision: int, sha256: str, prepared: bool, note: str) -> dict[str, Any]:
        """Another person says that it is prepared, or gives it back with a reason. Nothing goes live by it."""
        self.require(p, TEAM)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            r = self._have(conn, tid, brand, plan_id, revision)
            if r["body_sha256"] != sha256:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed this record. Open it again.")
            judge = self._judge(conn, tid, brand)
            if (why := self._decides(conn, p, tid, r["plan_id"], judge["strict"])) is not None:
                raise ContentError(403, "SEPARATION_OF_DUTIES" if why.startswith("You wrote") else "FORBIDDEN", why)
            if r["step"] == ("prepared" if prepared else "back"):
                raise ContentError(409, "NOTHING_CHANGED", "This was said already.")
            if prepared and (why := self._why_not(conn, p, tid, r, judge["strict"], problems(conn, tid, brand, r["body"], **judge),
                                                  [k for k in CHECKS if k not in r["checks"]])) is not None:
                raise ContentError(409, "NOT_PREPARED", why)
            self._store(conn, p, tid, brand, r["plan_id"], revision + 1, "prepared" if prepared else "back", r["body"], r["checks"], note.strip())
            return self._view(conn, p, tid, brand)

    def withdraw(self, p: Principal, brand_id: str, plan_id: str, revision: int, note: str) -> dict[str, Any]:
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            r = self._have(conn, tid, brand, plan_id, revision)
            self._store(conn, p, tid, brand, r["plan_id"], revision + 1, "withdrawn", r["body"], r["checks"], note.strip())
            return self._view(conn, p, tid, brand)


__all__ = ["CHECKS", "Broadcasts", "problems", "recordings"]
