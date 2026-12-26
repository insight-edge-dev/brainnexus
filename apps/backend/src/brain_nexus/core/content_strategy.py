"""The content strategy of a brand (Mission 44, D-11; operator-approved, beyond RC4; sandbox, pre-T00).

A strategy says in plain fields what a brand's content is for: goals, audience, subjects with their share, formats and
rhythm per platform, tone, languages, subjects to avoid and how success is measured. It is written in versions. A
version is submitted, then a person other than its author decides about it; the approved version that is valid today is
the one *in force*. The database refuses a changed version and a self-approval (migration 0057).

What the approved version does: the topic choice weighs subjects by their share and drops subjects to avoid, the planner
and the calendar refuse such subjects and note the version on every planned item, the scripts receive tone, audience and
goals as guidance, and automations that follow the learned format use its format shares. All of them reach it through
``memory.active_learning.active``; every run names the version it used.

Without an approved version nothing changes. ``proposal`` then suggests one from what the system really knows of the
brand, says for every field where it comes from, and leaves open what nobody has told it. A proposal counts for nothing
until a person takes it over and another one approves it.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text

from brain_nexus.core.authz import CLIENT_ROLES, Principal
from brain_nexus.core.client_read import own_brand
from brain_nexus.core.clients import ClientError, is_platform_admin, require_platform_admin, row, target_tenant
from brain_nexus.core.separation import is_self_decision

AUTHOR_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
APPROVER_ROLES = frozenset({"tenant_admin", "sandbox_approver"})
Format = Literal["whatsapp_text", "whatsapp_image", "whatsapp_carousel", "youtube_short", "youtube_longform", "presenter_video",
                 "static_graphic", "carousel"]  # the formats an automation can make
Metric = Literal["views", "impressions", "reach", "likes", "comments", "shares", "saves", "clicks", "subscribers_gained",
                 "watch_time_minutes", "average_view_duration", "engagement_rate", "click_through_rate", "reactions", "replies"]
VALID_DAYS = 90
COLUMNS = ("strategy_id, tenant_id, brand_id, version, status, payload, payload_sha256, source, basis, valid_from, valid_to,"
           " created_by, edited_by, created_at, updated_at, submitted_at, decided_by, decided_at, decision_note")


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Pillar(_Part):
    name: str = Field(min_length=2, max_length=80)
    share: int = Field(ge=1, le=100)  # percent of all pieces
    words: list[str] = Field(default_factory=list, max_length=20)  # other words by which this subject is recognised


class Rhythm(_Part):
    platform: Literal["youtube", "whatsapp", "instagram", "facebook", "linkedin", "x", "telegram", "website"]
    formats: list[Format] = Field(min_length=1, max_length=6)
    posts_per_week: int = Field(ge=0, le=21)


class Kpi(_Part):
    metric: Metric
    target: float | None = Field(default=None, ge=0)  # None: watched, without a number anybody promised


class Strategy(_Part):
    goals: list[str] = Field(min_length=1, max_length=6)
    audience: str = Field(min_length=3, max_length=800)
    pillars: list[Pillar] = Field(min_length=1, max_length=8)
    channels: list[Rhythm] = Field(min_length=1, max_length=8)
    tone: list[str] = Field(default_factory=list, max_length=6)
    languages: list[Literal["en", "hi"]] = Field(min_length=1, max_length=2)
    avoid: list[str] = Field(default_factory=list, max_length=30)
    kpis: list[Kpi] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _whole(self) -> Strategy:
        for name, items, most in (("goals", self.goals, 300), ("tone", self.tone, 200), ("avoid", self.avoid, 80)):
            if any(not 2 <= len(x) <= most for x in items):
                raise ValueError(f"{name}: every entry has 2 to {most} characters")
        for name, keys in (("pillars", [p.name.lower() for p in self.pillars]), ("channels", [c.platform for c in self.channels]),
                           ("kpis", [k.metric for k in self.kpis])):
            if len(set(keys)) != len(keys):
                raise ValueError(f"{name}: an entry is named twice")
        if sum(p.share for p in self.pillars) != 100:
            raise ValueError("pillars: the shares must add up to 100 percent")
        return self


def ref_of(r: Mapping[str, Any]) -> str:
    return f"strategy:brand:{r['strategy_id']}:v{r['version']}"


def _sha(payload: Mapping[str, Any]) -> str:
    from brain_nexus.memory.active_learning import payload_sha256

    return payload_sha256(payload)


def in_force(conn: Connection, tenant: str, brand: str, on: date | None = None) -> dict[str, Any] | None:
    """The newest approved version that is valid on this day; a version whose content fails its digest never counts."""
    for r in conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE tenant_id = :t AND brand_id = :b AND status ="
                               " 'APPROVED' AND valid_from <= :d AND (valid_to IS NULL OR valid_to >= :d) ORDER BY version DESC"),
                          {"t": tenant, "b": brand, "d": on or datetime.now(timezone.utc).date()}).mappings():
        if _sha(r["payload"]) == r["payload_sha256"]:
            return {**row(r), "payload": r["payload"], "basis": r["basis"], "ref": ref_of(r)}
    return None


# ==== what the approved version means for planning and writing ========================================================
def about(names: Iterable[str], topic: str, more: Iterable[str] = ()) -> str | None:
    """The first name the topic is about: by words, word forms and words of equal meaning, in English and Hindi."""
    from brain_nexus.memory import search

    doc = {"title": topic, "content": " ".join(x.replace("_", " ") for x in more)}
    best = [(search.Query.of(n).rate([doc])[0].relevance, n) for n in names]
    top = max(best, default=(0.0, ""), key=lambda x: x[0])
    return top[1] if top[0] >= search.GROUNDS else None


def avoided(strategy: Mapping[str, Any] | None, topic: str) -> str | None:
    return about(strategy["payload"]["avoid"], topic) if strategy else None


def pillar_of(payload: Mapping[str, Any], topic: str, more: Iterable[str] = ()) -> dict[str, Any] | None:
    names = {w: p for p in payload["pillars"] for w in (p["name"], *p["words"])}
    hit = about(names, topic, more)
    return names[hit] if hit else None


def as_learning(s: Mapping[str, Any]) -> dict[str, Any]:
    """The version in the terms of ``active_learning.active``, so that every place that follows approved learning follows it."""
    p, ref = s["payload"], s["ref"]
    formats: dict[str, float] = {}
    for c in p["channels"]:
        for f in c["formats"]:
            formats[f] = formats.get(f, 0.0) + max(c["posts_per_week"], 0) / len(c["formats"])
    total = sum(formats.values())
    tips = [f"Tone: {t}" for t in p["tone"]] + [f"Written for: {p['audience']}"] + [f"Goal of the piece: {g}" for g in p["goals"][:2]]
    who = s["decided_by"]
    return {"ref": ref, "mix": {x["name"]: x["share"] / 100 for x in p["pillars"]},
            "formats": {k: round(v / total, 4) for k, v in formats.items() if v} if total else {},
            "avoid": list(p["avoid"]), "guidance": [{"ref": ref, "text": t} for t in tips],
            "record": {"ref": ref, "proposal_id": s["strategy_id"], "version": s["version"], "target_key": "content strategy",
                       "language": None, "uses": ["topic", "format", "brief"], "basis": "content_strategy",
                       "basis_label": f"the brand's content strategy, version {s['version']}, approved by {who}",
                       "synthetic": False, "approved_by": who, "rationale": "; ".join(p["goals"])[:300],
                       "source_kind": "content_strategies"}}


# ==== versions ========================================================================================================
class ContentStrategies:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- who ----
    def _scope(self, p: Principal, tenant_id: str | None, brand: str) -> str:
        t = target_tenant(p, tenant_id)
        if p.scope.brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if t == p.scope.tenant_id:  # the client's own team: the same answer as elsewhere; a platform administrator named the client
            own_brand(self.db, p, brand)
        with self.db.scoped(t) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id = :b AND tenant_id = :t"), {"b": brand, "t": t}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
        return t

    @staticmethod
    def may_write(p: Principal) -> bool:
        return p.human and (is_platform_admin(p) or bool(p.roles & AUTHOR_ROLES)) and not p.roles & CLIENT_ROLES

    @staticmethod
    def may_decide(p: Principal) -> bool:
        return p.human and bool(p.roles & APPROVER_ROLES) and not is_platform_admin(p)

    def _writer(self, p: Principal) -> None:
        if not self.may_write(p):
            raise ClientError(403, "FORBIDDEN", "a content strategy is written by the client's administrator, brand editor or publisher")

    def _audit(self, conn: Connection, p: Principal, t: str, what: str, r: Mapping[str, Any], detail: dict[str, Any]) -> None:
        from brain_nexus.core.taxonomy import audit_event

        audit_event(conn, self.settings, tenant=t, actor=p.actor_id, event_type=f"content_strategy.{what}", ref=ref_of(r),
                    detail={"brand_id": r["brand_id"], "version": r["version"], "sha256": r["payload_sha256"], **detail})

    def _view(self, p: Principal, r: Mapping[str, Any], today: date | None = None) -> dict[str, Any]:
        v = {**row(r), "payload": r["payload"], "basis": r["basis"], "ref": ref_of(r)}
        author = is_self_decision(r["created_by"], p.actor_id) or is_self_decision(r["edited_by"], p.actor_id)
        v["expired"] = r["valid_to"] is not None and r["valid_to"] < (today or datetime.now(timezone.utc).date())
        v["can"] = {"edit": r["status"] == "DRAFT" and self.may_write(p), "submit": r["status"] == "DRAFT" and self.may_write(p),
                    "decide": r["status"] == "SUBMITTED" and self.may_decide(p) and not author,
                    "withdraw": r["status"] in ("DRAFT", "SUBMITTED", "APPROVED") and self.may_write(p)}
        v["waits_for"] = ("another person than its author" if r["status"] == "SUBMITTED" and self.may_decide(p) and author else
                          "the client's approver" if r["status"] == "SUBMITTED" else None)
        return v

    # ---- read ----
    def overview(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        t = self._scope(p, tenant_id, brand)
        with self.db.scoped(t, brand) as conn:
            rows = conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE brand_id = :b ORDER BY version DESC LIMIT 50"),
                                {"b": brand}).mappings().all()
            now = in_force(conn, t, brand)
            used = conn.execute(text(
                "SELECT count(DISTINCT execution_id) FROM knowledge_references WHERE brand_id = :b AND item_ref = :r"),
                {"b": brand, "r": now["ref"]}).scalar() if now else 0
            planned = conn.execute(text("SELECT count(*) FROM content_calendar_entries WHERE brand_id = :b AND strategy_ref = :r"
                                        " AND NOT test_run"), {"b": brand, "r": now["ref"]}).scalar() if now else 0
        return {"tenant_id": t, "brand_id": brand, "in_force": now["strategy_id"] if now else None,
                "versions": [self._view(p, r) for r in rows], "used_by_runs": int(used or 0), "planned_items": int(planned or 0),
                "can_write": self.may_write(p),
                "note": f"Version {now['version']} is in force: planning, calendar and scripts follow it." if now else
                        "No approved strategy is in force: planning uses the brand's knowledge and approved learning only."}

    def platform_list(self, p: Principal) -> list[dict[str, Any]]:
        """For the platform administrator: every client's brands and where their strategy stands."""
        from brain_nexus.core.clients import ClientStore

        require_platform_admin(p)
        out = []
        for c in ClientStore(self.db, self.settings).list_clients(p, limit=200)["items"]:
            if c["status"] == "archived":
                continue
            with self.db.scoped(c["tenant_id"]) as conn:
                for b in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id = :t ORDER BY name"),
                                      {"t": c["tenant_id"]}).mappings().all():
                    now = in_force(conn, c["tenant_id"], b["brand_id"])
                    new = conn.execute(text("SELECT version, status FROM content_strategies WHERE brand_id = :b ORDER BY version DESC"
                                            " LIMIT 1"), {"b": b["brand_id"]}).mappings().first()
                    out.append({"tenant_id": c["tenant_id"], "client_name": c["display_name"] or c["name"], "brand_id": b["brand_id"], "brand_name": b["name"],
                                "in_force_version": now["version"] if now else None, "valid_to": now["valid_to"] if now else None,
                                "latest_version": new["version"] if new else None, "latest_status": new["status"] if new else None})
        return out

    # ---- write ----
    def save(self, p: Principal, tenant_id: str | None, brand: str, payload: Strategy, *, valid_from: date | None = None,
             valid_to: date | None = None, from_proposal: bool = False) -> dict[str, Any]:
        """The brand's one open draft: created as the next version, or changed. A submitted version is not touched."""
        self._writer(p)
        t = self._scope(p, tenant_id, brand)
        if valid_from and valid_to and valid_to < valid_from:
            raise ClientError(422, "VALIDATION_FAILED", "the last day lies before the first day")
        basis = self.proposal(p, tenant_id, brand)["basis"] if from_proposal else {}
        body = payload.model_dump(mode="json")
        with self.db.scoped(t, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"content-strategy:{t}:{brand}"})
            open_ = conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE brand_id = :b AND status IN ('DRAFT',"
                                      " 'SUBMITTED') FOR UPDATE"), {"b": brand}).mappings().first()
            if open_ is not None and open_["status"] == "SUBMITTED":
                raise ClientError(409, "STRATEGY_WAITS", f"version {open_['version']} waits for a decision; withdraw it to change it")
            args = {"b": brand, "p": json.dumps(body), "h": _sha(body), "f": valid_from, "u": valid_to, "a": p.actor_id}
            if open_ is None:
                r = conn.execute(text(
                    "INSERT INTO content_strategies (tenant_id, brand_id, version, payload, payload_sha256, source, basis, valid_from,"
                    " valid_to, created_by, edited_by) SELECT :t, :b, coalesce(max(version), 0) + 1, CAST(:p AS jsonb), :h, :s,"
                    f" CAST(:x AS jsonb), :f, :u, :a, :a FROM content_strategies WHERE brand_id = :b RETURNING {COLUMNS}"),
                    {**args, "t": t, "s": "proposal" if from_proposal else "person", "x": json.dumps(basis)}).mappings().one()
            else:
                r = conn.execute(text(
                    "UPDATE content_strategies SET payload = CAST(:p AS jsonb), payload_sha256 = :h, valid_from = :f, valid_to = :u,"
                    f" edited_by = :a WHERE strategy_id = :i RETURNING {COLUMNS}"), {**args, "i": open_["strategy_id"]}).mappings().one()
            self._audit(conn, p, t, "saved", r, {"new_version": open_ is None, "from_proposal": from_proposal})
            return self._view(p, r)

    def _locked(self, conn: Connection, brand: str, strategy_id: str) -> Any:
        try:
            sid = uuid.UUID(strategy_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "strategy version not found") from None
        r = conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE strategy_id = :i AND brand_id = :b FOR UPDATE"),
                         {"i": sid, "b": brand}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "strategy version not found")
        return r

    def _move(self, p: Principal, t: str, brand: str, strategy_id: str, allowed: tuple[str, ...], new: str, sql: str = "",
              args: dict[str, Any] | None = None, *, deciding: bool = False) -> dict[str, Any]:
        with self.db.scoped(t, brand) as conn:
            r = self._locked(conn, brand, strategy_id)
            if deciding and (is_self_decision(r["created_by"], p.actor_id) or is_self_decision(r["edited_by"], p.actor_id)):
                raise ClientError(403, "SELF_APPROVAL", "the author of a strategy cannot decide about it; another person must")
            if r["status"] not in allowed:
                raise ClientError(409, "STRATEGY_STATE", f"version {r['version']} is {r['status'].lower()}")
            if new == "APPROVED" and r["valid_to"] is not None and r["valid_to"] < datetime.now(timezone.utc).date():
                raise ClientError(409, "STRATEGY_EXPIRED", "the last valid day of this version has passed")
            r = conn.execute(text(f"UPDATE content_strategies SET status = :s{sql} WHERE strategy_id = :i RETURNING {COLUMNS}"),
                             {"s": new, "i": r["strategy_id"], **(args or {})}).mappings().one()
            self._audit(conn, p, t, new.lower(), r, {"note": (args or {}).get("n")})
            return self._view(p, r)

    def submit(self, p: Principal, tenant_id: str | None, brand: str, strategy_id: str) -> dict[str, Any]:
        self._writer(p)
        t = self._scope(p, tenant_id, brand)
        with self.db.scoped(t, brand) as conn:  # the first day is fixed while the version may still change
            conn.execute(text("UPDATE content_strategies SET valid_from = CURRENT_DATE WHERE strategy_id = :i AND status = 'DRAFT'"
                              " AND valid_from IS NULL AND (valid_to IS NULL OR valid_to >= CURRENT_DATE)"),
                         {"i": self._locked(conn, brand, strategy_id)["strategy_id"]})
        return self._move(p, t, brand, strategy_id, ("DRAFT",), "SUBMITTED", ", submitted_at = now()")

    def decide(self, p: Principal, tenant_id: str | None, brand: str, strategy_id: str, approve: bool, note: str | None) -> dict[str, Any]:
        if not self.may_decide(p):
            raise ClientError(403, "FORBIDDEN", "the client's approver or administrator decides about a content strategy")
        t = self._scope(p, tenant_id, brand)
        if not approve and not note:
            raise ClientError(422, "VALIDATION_FAILED", "a refusal needs a reason")
        return self._move(p, t, brand, strategy_id, ("SUBMITTED",), "APPROVED" if approve else "REJECTED",
                          ", decided_by = :w, decided_at = now(), decision_note = :n", {"w": p.actor_id, "n": note}, deciding=True)

    def withdraw(self, p: Principal, tenant_id: str | None, brand: str, strategy_id: str) -> dict[str, Any]:
        self._writer(p)
        return self._move(p, self._scope(p, tenant_id, brand), brand, strategy_id, ("DRAFT", "SUBMITTED", "APPROVED"), "WITHDRAWN")

    # ---- a proposal from what is known ----
    def proposal(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        """Suggested values with their origin per field, and the fields a person has to fill in. Stored nowhere."""
        from brain_nexus.memory import active_learning, category_insights

        t = self._scope(p, tenant_id, brand)
        out: dict[str, Any] = {}
        basis: dict[str, dict[str, Any]] = {}
        gaps: dict[str, str] = {}

        def add(name: str, value: Any, origin: str, refs: Iterable[str], missing: str) -> None:
            if value:
                out[name] = value
                basis[name] = {"from": origin, "refs": list(dict.fromkeys(refs))[:20]}
            else:
                gaps[name] = missing

        with self.db.scoped(t, brand) as conn:
            mem = conn.execute(text(
                "SELECT item_id, kind, content FROM memory_items m WHERE brand_id = :b AND kind IN ('tone', 'audience') AND trust ="
                " 'trusted' AND status IN ('active', 'approved') AND (m.expires_at IS NULL OR m.expires_at > now()) AND NOT EXISTS"
                " (SELECT 1 FROM memory_items n WHERE n.supersedes = m.item_id) ORDER BY created_at DESC LIMIT 20"), {"b": brand}).mappings().all()
            accounts = conn.execute(text("SELECT account_id, platform, language, target_audience, approved_formats FROM social_accounts"
                                         " WHERE brand_id = :b ORDER BY account_id"), {"b": brand}).mappings().all()
            niches = conn.execute(text("SELECT s.node_id, n.name FROM brand_niche_selections s JOIN taxonomy_nodes n USING (node_id)"
                                       " WHERE s.brand_id = :b AND s.removed_at IS NULL ORDER BY s.is_primary DESC, n.name"),
                                  {"b": brand}).mappings().all()
            plans = conn.execute(text("SELECT channel_id, platform, posts_per_week FROM channel_schedule_config WHERE brand_id = :b"
                                      " ORDER BY channel_id"), {"b": brand}).mappings().all()
        tone = [m for m in mem if m["kind"] == "tone"][:3]
        heard = next((m for m in mem if m["kind"] == "audience"), None)
        told = [a for a in accounts if a["target_audience"]]
        add("audience", heard["content"][:800] if heard else told[0]["target_audience"][:800] if told else None,
            "the brand's memory" if heard else "the settings of the brand's accounts",
            [f"memory:{heard['item_id']}"] if heard else [f"account:{a['account_id']}" for a in told[:1]],
            "nobody has described the audience")
        add("tone", [m["content"][:200] for m in tone], "the brand's memory", [f"memory:{m['item_id']}" for m in tone],
            "the brand's memory holds no tone")
        langs = sorted({a["language"].split("-")[0].lower() for a in accounts} & {"en", "hi"})
        add("languages", langs, "the settings of the brand's accounts", [f"account:{a['account_id']}" for a in accounts],
            "no account of the brand names its language")
        # subjects: what the brand's real results reward, then what its category asks for, then its chosen niches
        measured = [x for x in active_learning.measured(self.db, t, brand)["pieces"] if x["score"] is not None]
        subjects: dict[str, tuple[float, str, str]] = {}
        try:
            ins = category_insights.insights(self.db, p, tenant_id=t, brand_id=brand, now=datetime.now(timezone.utc))
            found = ins["opportunities"]["opportunities"][:6]
        except ClientError:
            found = []
        for o in found:
            subjects[o["topic"].replace("_", " ").strip().capitalize()] = (float(o["score"]), "category", f"category:{o['topic']}")
        for x in sorted(measured, key=lambda x: -x["score"])[:3]:
            hit = about(subjects, x["topic"])
            if hit:
                s = subjects[hit]
                subjects[hit] = (s[0] + x["score"], "results", f"report:{x['report_id']}")
        for n in niches:
            subjects.setdefault(n["name"], (0.3, "niche", f"taxonomy:{n['node_id']}"))
        top = sorted(subjects.items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]
        shares = _percent([v[0] for _, v in top])
        words = {"category": "what the brand's category asks for", "results": "approved results of earlier pieces",
                 "niche": "the niches chosen for the brand"}
        add("pillars", [{"name": k[:80], "share": s, "words": []} for (k, _), s in zip(top, shares, strict=True) if s],
            ", ".join(words[k] for k in dict.fromkeys(v[1] for _, v in top)), [v[2] for _, v in top],
            "no niche is chosen and the category has no collected knowledge yet")
        per: dict[str, dict[str, Any]] = {}
        for a in accounts:
            known = [f for f in a["approved_formats"] or [] if f in Format.__args__]  # type: ignore[attr-defined]
            c = per.setdefault(a["platform"], {"platform": a["platform"], "formats": [], "posts_per_week": 0})
            c["formats"] = list(dict.fromkeys([*c["formats"], *known]))[:6]
        for c in plans:
            if c["platform"] in per:
                per[c["platform"]]["posts_per_week"] = max(per[c["platform"]]["posts_per_week"], min(21, c["posts_per_week"]))
        add("channels", [c for c in per.values() if c["formats"] and c["platform"] in Rhythm.model_fields["platform"].annotation.__args__],  # type: ignore[union-attr]
            "the brand's accounts and its posting rhythm", [f"account:{a['account_id']}" for a in accounts],
            "no account of the brand has approved formats")
        kpis = [k for k in dict.fromkeys(m for x in measured for m in x["metrics"]) if k in Metric.__args__][:5]  # type: ignore[attr-defined]
        add("kpis", [{"metric": k, "target": None} for k in kpis], "numbers that approved reports really contain",
            [f"report:{x['report_id']}" for x in measured], "no approved report with real numbers exists; no target is made up")
        gaps["goals"] = "only the client knows what the content is for"
        gaps["avoid"] = "only the client knows what must not be a subject"
        today = datetime.now(timezone.utc).date()
        return {"tenant_id": t, "brand_id": brand, "is_proposal": True, "suggested": out, "basis": basis, "open": gaps,
                "valid_from": today.isoformat(), "valid_to": (today + timedelta(days=VALID_DAYS)).isoformat(),
                "note": "A proposal from stored knowledge. It changes nothing until a person completes it and another one approves it."}


def _percent(weights: list[float]) -> list[int]:
    """Whole percentages that add up to 100; the largest remainders get what rounding leaves."""
    total = sum(weights)
    if not weights or total <= 0:
        return [0] * len(weights)
    raw = [w / total * 100 for w in weights]
    out = [max(1, int(x)) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: (int(raw[i]) - raw[i], i))[: 100 - sum(out)] if sum(out) < 100 else []:
        out[i] += 1
    out[0] += 100 - sum(out)
    return out


__all__ = ["APPROVER_ROLES", "AUTHOR_ROLES", "ContentStrategies", "Strategy", "about", "as_learning", "avoided", "in_force",
           "pillar_of", "ref_of"]
