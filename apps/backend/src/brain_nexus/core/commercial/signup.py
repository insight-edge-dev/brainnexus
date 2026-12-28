"""Somebody wants to become a client (T41; migration 0065). Switched off by default: ``BN_SELF_SERVICE_SIGNUP=1`` opens the form.

An application creates nothing: no client, no sign-in, no credits, no mail. It waits in the queue of the platform administrator,
who checks the proof that the accounts belong to the applicant and then decides. Only an approval creates the client (state:
onboarding), its first brand with the words it wants and does not want, and one invitation for the person who applied. The
applicant can look at the state of the application with the secret that was shown once. When an application is refused, the
name and the address of the person are erased in the same step.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import unicodedata
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core import brand_words
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, _json, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial import second
from brain_nexus.core.commercial.common import audit_row, now_utc, words
from brain_nexus.core.invitations import InvitationStore, normalize_email
from brain_nexus.core.notifications import notify

FLAG = "BN_SELF_SERVICE_SIGNUP"
MAX_PER_DAY, MAX_WAITING = 50, 200
COLS = ("request_id, company, website, contact_name, contact_email, brand_name, answers, plan_id, state, created_at, client_id, accounts_proved,"
        " person_name, decision_reason, decided_by, decided_at")


def signup_on(env: Any = None) -> bool:
    return (os.environ if env is None else env).get(FLAG) == "1"


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40].strip("-")


def word_list(answers: dict[str, Any]) -> list[dict[str, str]] | None:
    """The words of the form as the brand's word list; a word in both lists counts as never used, one that is no word is left out."""
    out: dict[str, dict[str, str]] = {}
    for rule, key in (("never", "words_to_avoid"), ("write", "words_to_use")):
        for w in answers.get(key) or []:
            try:
                x = brand_words.clean([{"word": w, "use": rule}])[0]
            except ValueError:
                continue
            out.setdefault(x["word"].casefold(), x)
    return list(out.values()) or None


def voice(answers: dict[str, Any]) -> str | None:
    """The same words in the field that shapes every piece of the brand."""
    use, avoid = ", ".join(answers.get("words_to_use") or []), ", ".join(answers.get("words_to_avoid") or [])
    out = " ".join(x for x in (f"Use these words: {use}." if use else "", f"Never use: {avoid}." if avoid else "") if x)
    return out[:500] or None


class Signups:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.clients = db, settings, ClientStore(db, settings)

    def _open(self) -> None:
        if not signup_on():
            raise ClientError(404, "NOT_FOUND", "not found")

    # ---- anybody, while the form is open -----------------------------------------------------------------------------------------
    def offer(self) -> dict[str, Any]:
        """The plans somebody can name. A price is shown only when the owner decided it."""
        if not signup_on():
            return {"open": False, "plans": []}
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            plans = [{"plan_id": r.plan_id, "name": r.name, "price_month_paisa": r.terms.get("price_month_paisa") if r.status == "OWNER_SET" else None,
                      "trial_days": r.terms.get("trial_days") or 0} for r in conn.execute(text(
                          "SELECT DISTINCT ON (t.plan_id) t.plan_id, p.name, t.terms, t.status FROM plan_terms t JOIN subscription_plans p USING (plan_id)"
                          f" WHERE p.active AND {second.counts('PLAN_TERMS', 't')} ORDER BY t.plan_id, t.version DESC"))]
        return {"open": True, "plans": plans}

    def apply(self, b: dict[str, Any]) -> dict[str, Any]:
        self._open()
        email = normalize_email(b["contact_email"])
        if not email:
            raise ClientError(422, "VALIDATION_FAILED", "a work e-mail address is needed")
        if not b["agreed"]:
            raise ClientError(422, "AGREEMENT_NEEDED", "please agree that we keep these answers while we decide")
        self.clients.ensure_operator()
        op, secret = operator_tenant(), secrets.token_urlsafe(32)
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-signup'))"))
            today, waiting = conn.execute(text("SELECT count(*) FILTER (WHERE created_at > now() - interval '1 day'), count(*) FILTER (WHERE"
                                               " state='waiting') FROM signup_requests WHERE tenant_id=:o"), {"o": op}).one()
            if today >= MAX_PER_DAY or waiting >= MAX_WAITING:
                raise ClientError(429, "TOO_MANY_APPLICATIONS", "there are many applications at the moment; please try again tomorrow")
            if b.get("plan_id") and conn.execute(text("SELECT 1 FROM subscription_plans WHERE plan_id=:p AND active"), {"p": b["plan_id"]}).first() is None:
                raise ClientError(422, "PLAN_UNAVAILABLE", "this plan does not exist any more")
            answers = {k: b.get(k) for k in ("about", "language", "timezone", "platforms", "words_to_use", "words_to_avoid", "proof")}
            try:
                with conn.begin_nested():
                    rid = conn.execute(text(
                        "INSERT INTO signup_requests (tenant_id, secret_sha256, company, website, contact_name, contact_email, brand_name, answers, plan_id)"
                        " VALUES (:o, :s, :c, :w, :n, :e, :b, CAST(:a AS jsonb), :p) RETURNING request_id"),
                        {"o": op, "s": hashlib.sha256(secret.encode()).hexdigest(), "c": words(b["company"], "company", 2, 200), "w": b.get("website"),
                         "n": words(b["contact_name"], "name", 2, 120), "e": email, "b": words(b["brand_name"], "brand", 2, 200), "a": _json(answers),
                         "p": b.get("plan_id")}).scalar_one()
            except IntegrityError:
                raise ClientError(409, "APPLICATION_EXISTS", "an application with this address waits already") from None
            audit_row(conn, self.settings, op, "system:sign-up", "commercial.signup_received", f"signup:{rid}", {})
            notify(conn, op, "signup.received", "info", "Somebody wants to become a client", "Decide about it under Applications.", "signup_request",
                   str(rid), dedup_key=f"signup:{rid}")
        return {"request_id": str(rid), "secret": secret, "state": "waiting"}

    def look(self, request_id: str, secret: str) -> dict[str, Any]:
        self._open()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            r = conn.execute(text("SELECT state, created_at, decided_at, decision_reason FROM signup_requests WHERE tenant_id=:o AND request_id::text=:r"
                                  " AND secret_sha256=:s"), {"o": op, "r": request_id, "s": hashlib.sha256(secret.encode()).hexdigest()}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "there is no such application")
        out = row(r)
        return {"request_id": request_id, "state": out["state"], "created_at": out["created_at"], "decided_at": out["decided_at"],
                "reason": out["decision_reason"] if out["state"] == "refused" else None}

    # ---- the platform administrator ------------------------------------------------------------------------------------------------
    def queue(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        self.clients.ensure_operator()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            items = [row(r) for r in conn.execute(text(f"SELECT {COLS} FROM signup_requests WHERE tenant_id=:o ORDER BY (state='waiting') DESC,"
                                                       " created_at DESC LIMIT 300"), {"o": op}).mappings()]
        ids = set(self.clients.tenant_ids())
        for x in items:
            base = slug(x["company"]) or "client"
            base = base if len(base) > 1 else f"{base}-client"
            x["suggested_client_id"] = next(i for i in (base, *(f"{base}-{n}" for n in range(2, 1000))) if i not in ids) if x["state"] == "waiting" else None
        return {"open": signup_on(), "items": items}

    def decide(self, p: Principal, request_id: str, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        name, why, op, invitation = words(b["person_name"], "name", 3, 120), words(b["reason"], "reason", 5), operator_tenant(), None
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-signup:{request_id}"})
            r = conn.execute(text(f"SELECT {COLS} FROM signup_requests WHERE tenant_id=:o AND request_id::text=:r"), {"o": op, "r": request_id}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "there is no such application")
            if r["state"] != "waiting":
                raise ClientError(409, "ALREADY_DECIDED", f"this application was {r['state']} already")
            new: dict[str, Any] = {"state": "refused", "contact_name": None, "contact_email": None}
            if b["approve"]:
                if not b.get("accounts_proved"):
                    raise ClientError(422, "PROOF_NEEDED", "confirm that you checked who owns the accounts")
                invitation = self._create(p, dict(r), b["client_id"])  # own transactions; asking again after a fault goes on where it stopped
                new = {"state": "approved", "client_id": b["client_id"], "accounts_proved": True}
            new |= {"person_name": name, "decision_reason": why, "decided_by": p.actor_id, "decided_at": now_utc()}
            conn.execute(text(f"UPDATE signup_requests SET {', '.join(f'{k}=:{k}' for k in new)} WHERE request_id=:_r"), {**new, "_r": r["request_id"]})
            audit_row(conn, self.settings, op, p.actor_id, f"commercial.signup_{new['state']}", f"signup:{request_id}",
                      {"person": name, "reason": why, "client": new.get("client_id")})
        return {**self.queue(p), "invitation": invitation}

    def _create(self, p: Principal, r: dict[str, Any], client_id: str) -> dict[str, Any]:
        why, a = f"application {r['request_id']}", r["answers"]
        brand = {"language": a.get("language"), "timezone": a.get("timezone"), "audience": None, "brand_voice": voice(a),
                 "words": word_list(a)}
        try:
            self.clients.create(p, {"tenant_id": client_id, "display_name": r["company"], "plan_id": r["plan_id"], "reason": why,
                                    "brands": [{"brand_id": f"{client_id}-main"[:63], "name": r["brand_name"], "settings": {k: v for k, v in brand.items() if v}}]})
        except ClientError as e:
            made = self.clients.lifecycle_events(p, client_id) if e.code == "CLIENT_EXISTS" else []
            if not any(x["reason"] == why for x in made):
                raise
        inv = InvitationStore(self.db, self.settings).create(
            p, client_id, {"actor_id": f"{client_id}-admin", "display_name": r["contact_name"], "roles": ["tenant_admin"], "email": r["contact_email"],
                           "expires_in_hours": 168}, idempotency_key=f"signup-{r['request_id']}")
        return {"client_id": client_id, "invitation_id": inv["invitation_id"], "email": r["contact_email"], "token": inv["token"],
                "expires_at": inv["expires_at"]}


__all__ = ["FLAG", "Signups", "signup_on", "slug", "voice", "word_list"]
