"""Releases of this server: what is there, what is missing, who allowed it, what happened (Mission 47, PROPOSED ADR-0082). Migration 0131.

* The **program on the server** (``infra/deploy/host/release_updater.example.py``) brings a release with its proof (``offer``), asks for one that may be
  installed (``next_release``), asks once more before it touches anything (``still``) and reports every step (``told``). It starts
  ``scripts/release_desk.py`` inside the container and gets no address of its own. The application never reaches the server.
* **By hand**: a signed-in Super Admin orders exactly one release on the page, with one confirmation; the program does the rest. On the main server another
  person has confirmed the check on the test server first (T19); the one who orders is the independent person (T47, T50). As today, without the terminal.
* **By itself**: a release owner gives a standing authorization (``grant``), ends it, stops everything at once, and opens it again after a stop, a return or
  an incident. Effective only while parts 1 and 2 of the amendment are accepted (``core.amendments``); until then nobody can even make one.

A failed or missing check, a wrong proof and a "block" of a reviewing agent stop both ways. What no program may pass is in the database as well
(``release_runs_guard``).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import amendments as AM
from brain_nexus.core import release_ai_reviews
from brain_nexus.core import release_gate as G
from brain_nexus.core import release_kinds as K
from brain_nexus.core import release_provenance as P
from brain_nexus.core import release_reviews as RV
from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin
from brain_nexus.core.generation_activation import server
from brain_nexus.core.notifications import notify
from brain_nexus.core.redaction import redact

PROGRAM = "service:release-updater"
NOTICE, GO_LASTS = timedelta(hours=4), timedelta(hours=24)
ORDER_TRIAL = 15   # minutes of watching when a person ordered it
DONE = ("finished", "stopped", "went_back", "settled")
NEEDS_PEOPLE = ("A person orders each release here. On the main server another person confirms the check on the test server first (T19), and the one who "
                "orders is independent of the people who made it (T47, T50). Releases that start without a person need the accepted amendment.")
CHECKED = "I used exactly this release on the test server, and it worked."
ORDER = "Install this release now. I looked at what it changes."
STATEMENT = ("I allow this server to install releases by itself within these limits, without asking me each time. I know that a release can then run "
             "without any person having looked at it, that a wrong access right may not be noticed by the health checks, and that I can stop this at any time.")
WHY = {
    "NO_POLICY": "Nobody has allowed automatic releases on this server.", "POLICY_ENDED": "The authorization was ended.",
    "POLICY_OVER": "The time of the authorization is over.", "STOPPED": "Automatic releases are stopped. A person has to open them again.",
    "RUN_OPEN": "An installation has not ended yet.", "INCIDENT_OPEN": "A critical incident is open.",
    "INCIDENT_SINCE": "There was a critical incident. A person has to open automatic releases again.",
    "WEEK_FULL": "The largest number of releases for seven days is reached.", "OUTSIDE_HOURS": "It is outside the allowed days and hours."}
SOON = ("RUN_OPEN", "OUTSIDE_HOURS", "WEEK_FULL")   # over by itself
EVENTS = {
    "images": "The programs were fetched and compared", "stopping": "The application was stopped for a moment", "backup": "A backup was made, opened and compared",
    "switching": "The new release is being installed", "installed": "The new release has started", "healthy": "All health checks passed",
    "trial": "The trial began", "finished": "The trial ended well", "stopped": "Stopped before anything was changed", "going_back": "Going back to the release before",
    "went_back": "The release before runs again", "needs_person": "The way back did not work. A person has to look at the server now",
    "settled": "A person looked at the server and settled it"}


def _refuse(e: DBAPIError) -> ClientError | None:
    """What the database said no to, in words."""
    said = str(getattr(e, "orig", e))
    for code, words in (("RELEASE_INCIDENT_OPEN", "first the critical incident has to be closed"), ("RELEASE_RUN_OPEN", "an installation has not ended yet"),
                        ("RELEASE_REFUSED", "a person refused this release; it is never installed by itself"), ("RELEASE_TIMEZONE", "this time zone is not known")):
        if code in said:
            return ClientError(409, code, words)
    if getattr(getattr(e, "orig", None), "sqlstate", None) in ("23514", "23505"):
        return ClientError(409, "RELEASE_NOT_POSSIBLE", "the database refused this")
    return None


class ReleaseCenter:
    def __init__(self, db: Any, settings: Any, trust: Mapping[str, Any] | None = None):
        self.db, self.settings, self.clients, self._trust = db, settings, ClientStore(db, settings), trust

    # ---- shared ------------------------------------------------------------------------------------------------------------------
    def _env(self) -> str | None:
        env = server(self.settings)
        return env if env in ("staging", "production") else None

    @staticmethod
    def _accepted(conn: Connection) -> bool:
        return AM.accepted(conn, AM.RELEASE_REVIEW) is not None and AM.accepted(conn, AM.RELEASE_APPROVAL) is not None

    @staticmethod
    def _now(conn: Connection, env: str) -> dict[str, Any]:
        return dict(conn.execute(text("SELECT * FROM release_policy_now(:e)"), {"e": env}).mappings().one())

    @staticmethod
    def _policy(conn: Connection, seq: int | None) -> dict[str, Any] | None:
        r = conn.execute(text("SELECT * FROM release_policies WHERE seq=:s"), {"s": seq}).mappings().first() if seq else None
        return dict(r) if r else None

    @staticmethod
    def _events(conn: Connection, table: str, key: str, value: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(text(f"SELECT * FROM {table} WHERE tenant_id=:t AND {key}=:v ORDER BY seq"),
                                              {"t": operator_tenant(), "v": value}).mappings()]

    @staticmethod
    def _first(conn: Connection, env: str) -> bool:
        return env == "production" and conn.execute(text(
            "SELECT 1 FROM release_runs r JOIN release_run_events e USING (tenant_id, run_id) WHERE r.tenant_id=:t AND r.environment='production'"
            " AND e.event='finished' LIMIT 1"), {"t": operator_tenant()}).first() is None

    @staticmethod
    def _order(conn: Connection, env: str, ev: list[dict[str, Any]]) -> dict[str, Any] | None:
        """A person's order that still counts: of the last 24 hours, and nobody stopped everything after it."""
        stop = conn.execute(text("SELECT max(at) FROM release_policies WHERE tenant_id=:t AND environment=:e AND kind='STOP'"), {"t": operator_tenant(), "e": env}).scalar()
        since = max(datetime.now(timezone.utc) - GO_LASTS, stop) if stop else datetime.now(timezone.utc) - GO_LASTS
        return next((e for e in reversed(ev) if e["event"] == "go" and e["at"] > since), None)

    def _tell(self, conn: Connection, severity: str, title: str, words: str, key: str) -> None:
        notify(conn, operator_tenant(), "release.automation", severity, title, words, "release", dedup_key=f"release:{key}")

    # ---- the judgement of one release ----------------------------------------------------------------------------------------------
    def judge(self, conn: Connection, c: Mapping[str, Any], env: str, order: Mapping[str, Any] | None = None) -> list[dict[str, str]]:
        """Every condition with its state. Only when each is ``ok`` may this release be installed; the order is the one of the page. ``order``: as if this
        person ordered it now."""
        now, out = datetime.now(timezone.utc), []
        try:   # judged again every time, never remembered
            p = P.verify(c["package"], c["bundle"], self._trust)["package"]
            out.append(G.item("origin", "origin", "Built by our own build", "ok", f"{c['proof']['trust']}: {c['proof']['run']}"))
        except P.NotTrusted as e:
            p = json.loads(c["package"])
            out.append(G.item("origin", "origin", "Built by our own build", "failed", P.WORDS[e.code]))
        dirty = int(((p.get("manifest") or {}).get("source") or {}).get("uncommitted_files") or 0)
        out.append(G.item("clean", "origin", "Exactly the files of its commit", "failed" if dirty else "ok", f"{dirty} files differ." if dirty else f"Commit {c['commit_sha'][:12]}"))
        out += G.judge_checks(p.get("checks") or [])
        ev, accepted, key = self._events(conn, "release_candidate_events", "candidate_id", c["candidate_id"]), self._accepted(conn), {"t": operator_tenant(), "e": env, "c": c["commit_sha"]}
        go = order or self._order(conn, env, ev)
        other = next((e for e in reversed(ev) if e["event"] == "checked" and (go is None or e["user_id"] != go["user_id"])), None)
        out += self._reviewed(conn, c, env, accepted, go, other, now)
        no = conn.execute(text("SELECT e.human_name, e.words FROM release_candidate_events e JOIN release_candidates o USING (tenant_id, candidate_id)"
                               " WHERE e.tenant_id=:t AND e.event='refused' AND o.environment=:e AND o.commit_sha=:c LIMIT 1"), key).first()
        if no:
            out.append(G.item("refused", "permission", "Nobody refused it", "failed", f"{no[0]} refused it: {no[1]}"))
        if conn.execute(text("SELECT 1 FROM release_runs WHERE tenant_id=:t AND environment=:e AND commit_sha=:c"), key).first():
            out.append(G.item("once", "permission", "It was not tried before", "failed", "This release was tried already. It is never tried again."))
        state = self._now(conn, env)
        if go:
            out.append(G.item("order", "permission", "A person ordered it", "ok", f"{go['human_name']} ordered exactly this release."))
            return out + [G.item(f"policy_{w.lower()}", "permission", "Nothing stands against it now", "waiting" if w == "RUN_OPEN" else "person", WHY[w])
                          for w in state["why"] if w in ("RUN_OPEN", "INCIDENT_OPEN")]
        return out + self._by_itself(conn, c, env, ev, accepted, state, now)

    @staticmethod
    def _reviewed(conn: Connection, c: Mapping[str, Any], env: str, accepted: bool, go: Mapping[str, Any] | None, other: Mapping[str, Any] | None,
                  now: datetime) -> list[dict[str, str]]:
        """The agents once part 1 is accepted, else people. An agent's "block" holds a release in both cases."""
        found = G.judge_reviews(RV.reviews(conn, c["commit_sha"], c["package_sha256"]), commit=c["commit_sha"], package_sha256=c["package_sha256"],
                                makers=c["makers"], now=now)
        if accepted:   # a person decides about an uncertain review; one that is missing is replaced only by what people check without the amendment
            may = ("person", "missing") if go and (other or env == "staging") else ("person",) if go else ()
            return [G.item(x["id"], x["group"], x["title"], "ok", f"{x['text']} {go['human_name']} decided." if go else x["text"]) if x["state"] in may else x for x in found]
        blocked = [x for x in found if x["state"] == "failed"]
        if env == "staging":
            return blocked
        return [*blocked, G.item("people", "reviews", "Another person checked it on the test server (T19)", "ok" if other else "person",
                                 f"{other['human_name']} confirmed it." if other else "A second person confirms this here. The one who orders cannot do it too.")]

    def _by_itself(self, conn: Connection, c: Mapping[str, Any], env: str, ev: list[dict[str, Any]], accepted: bool, state: dict[str, Any], now: datetime
                   ) -> list[dict[str, str]]:
        """What the standing authorization needs when nobody ordered this release."""
        if not accepted:
            return [G.item("order", "permission", "A person ordered it", "person", NEEDS_PEOPLE)]
        policy, kinds, first = self._policy(conn, state["policy"]) or {}, set(c["kinds"]), self._first(conn, env)
        need = [K.NAMES[k] for k in K.NAMES if k in kinds and (k in K.PERSON or k not in (policy.get("kinds") or []))]
        need += ["First production release"] if first and not policy.get("first_production") else []
        out = [G.item("kind", "permission", "This kind of release may start by itself", "person" if need else "ok",
                      f"A person has to order it: {', '.join(need)}." if need else "Every kind of change in it is in the authorization.")]
        out += [G.item(f"policy_{w.lower()}", "permission", "The authorization holds now", "waiting" if w in SOON else "person", WHY[w]) for w in state["why"]]
        if first or kinds & set(K.SENSITIVE):
            told = next((e["at"] for e in ev if e["event"] == "announced"), None)
            out.append(G.item("notice", "permission", "The owner was told four hours before", "ok" if told is not None and told <= now - NOTICE else "waiting",
                              "The owner is told as soon as everything else is right." if told is None else
                              f"Told at {told:%Y-%m-%d %H:%M} UTC. It can start from {told + NOTICE:%Y-%m-%d %H:%M} UTC, and can be stopped until then."))
        return out

    # ---- the program on the server --------------------------------------------------------------------------------------------------
    def _program(self) -> str:
        if (env := self._env()) is None:
            raise ClientError(409, "RELEASE_NOT_A_SERVER", "automatic releases exist only on a server")
        return env

    def offer(self, *, package: str, bundle: Any, base: str, changed: list[Any], sources: Mapping[str, str], makers: list[str],
              files: list[Mapping[str, str]] | None = None) -> dict[str, Any]:
        """Keep one release whose proof is right. The kinds of change come from the files, by the rules of the release that runs now.
        ``files``: every changed file with its difference, for the agents that read it; without them they have nothing to look at and the release waits."""
        env = self._program()
        try:
            v = P.verify(package, bundle, self._trust)
        except P.NotTrusted as e:
            raise ClientError(422, f"RELEASE_{e.code}", P.WORDS[e.code], details={"detail": e.detail}) from None
        p, kinds, op = v["package"], K.classify(changed, sources), operator_tenant()
        if p["commit"] == base:   # the release that runs here: kept for its proof (``core.release_evidence``), never installed
            kinds = {"routine": ["it is installed already"]}
        self.clients.ensure_operator()
        row = {"t": op, "e": env, "c": p["commit"], "b": base, "p": v["package_sha256"]}
        with self.db.scoped(op) as conn:
            cid = conn.execute(text(
                "INSERT INTO release_candidates (tenant_id, environment, commit_sha, base_commit, package_sha256, manifest_sha256, images, kinds, reasons,"
                " makers, package, bundle, proof, valid_until) VALUES (:t, :e, :c, :b, :p, :m, CAST(:i AS jsonb), :k, CAST(:r AS jsonb), :mk, :raw,"
                " CAST(:bu AS jsonb), CAST(:pr AS jsonb), :u) ON CONFLICT (tenant_id, environment, commit_sha, base_commit, package_sha256) DO NOTHING"
                " RETURNING candidate_id"),
                {**row, "m": p["manifest"]["manifest_sha256"], "i": json.dumps(p["images"]), "k": list(kinds), "r": json.dumps(kinds),
                 "mk": sorted({m.strip()[:200] for m in makers if m.strip()})[:100], "raw": package, "bu": bundle if isinstance(bundle, str) else json.dumps(bundle),
                 "pr": json.dumps(v["proof"]), "u": datetime.fromisoformat(v["proof"]["valid_until"])}).scalar()
            if cid is not None:
                self._note(conn, cid, "offered", f"Offered with its proof, compared with {base[:12]}.")
                self.clients._audit(conn, op, PROGRAM, "release.offered", str(cid), {"commit": p["commit"], "package": v["package_sha256"], "kinds": list(kinds)})
            else:
                cid = conn.execute(text("SELECT candidate_id FROM release_candidates WHERE tenant_id=:t AND environment=:e AND commit_sha=:c AND base_commit=:b"
                                        " AND package_sha256=:p"), row).scalar_one()
            if files and p["commit"] != base:
                release_ai_reviews.keep(conn, commit=p["commit"], package_sha256=v["package_sha256"], base=base, files=files, checks=p["checks"], kinds=kinds, makers=makers)
        return {"candidate_id": str(cid), "commit": p["commit"], "kinds": list(kinds)}

    @staticmethod
    def _note(conn: Connection, cid: Any, event: str, words: str, **who: Any) -> None:
        conn.execute(text("INSERT INTO release_candidate_events (tenant_id, candidate_id, event, words, actor_id, user_id, human_name)"
                          " VALUES (:t, :c, :e, :w, :a, :u, :n)"),
                     {"t": operator_tenant(), "c": cid, "e": event, "w": words, "a": who.get("actor", PROGRAM), "u": who.get("user"), "n": who.get("name")})

    def next_release(self, *, installed: str) -> dict[str, Any]:
        """The one release this server may install now, claimed for it, or every reason why there is none."""
        env, op = self._program(), operator_tenant()
        self.clients.ensure_operator()
        try:
            with self.db.scoped(op) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(4731, 1)"))
                left = conn.execute(text("SELECT run_id, commit_sha FROM release_runs r WHERE tenant_id=:t AND environment=:e AND NOT EXISTS (SELECT 1 FROM"
                                         " release_run_events x WHERE x.tenant_id=r.tenant_id AND x.run_id=r.run_id AND x.event = ANY(:d)) LIMIT 1"),
                                    {"t": op, "e": env, "d": list(DONE)}).first()
                if left:
                    return {"run": None, "open": str(left[0]), "commit": left[1], "why": [WHY["RUN_OPEN"]]}
                c = conn.execute(text("SELECT * FROM release_candidates WHERE tenant_id=:t AND environment=:e AND base_commit=:b AND commit_sha<>:b"
                                      " ORDER BY created_at DESC LIMIT 1"),
                                 {"t": op, "e": env, "b": installed}).mappings().first()
                if c is None:
                    return {"run": None, "open": None, "commit": None, "why": ["There is no release for this server."]}
                c, found = dict(c), self.judge(conn, c, env)
                held = [x for x in found if x["state"] != "ok"]
                notice = next((x for x in held if x["id"] == "notice"), None)
                if notice and len(held) == 1 and not [e for e in self._events(conn, "release_candidate_events", "candidate_id", c["candidate_id"]) if e["event"] == "announced"]:
                    kinds = ", ".join(K.NAMES[k] for k in c["kinds"])
                    self._note(conn, c["candidate_id"], "announced", f"The owner was told: {kinds}.")
                    self._tell(conn, "warning", "A release starts by itself in four hours", f"Commit {c['commit_sha'][:12]}. Changes: {kinds}. No answer is needed. "
                               "To stop it, open the page Releases.", f"announced:{c['candidate_id']}")
                if held:
                    return {"run": None, "open": None, "commit": c["commit_sha"], "why": [f"{x['title']}: {x['text']}" for x in held]}
                policy, first = self._policy(conn, self._now(conn, env)["policy"]) or {}, self._first(conn, env)
                go = self._order(conn, env, self._events(conn, "release_candidate_events", "candidate_id", c["candidate_id"]))
                by = go or policy
                basis = {"conditions": found, "reason": "order" if go else "authorization", "seq": by["seq"], "given_by": by["human_name"], "words": by["words"],
                         "amendment_accepted": self._accepted(conn), "trust": c["proof"]["trust"], "real": c["proof"]["real"], "trust_sha256": c["proof"]["trust_sha256"]}
                run = conn.execute(text(
                    "INSERT INTO release_runs (tenant_id, environment, candidate_id, commit_sha, from_commit, policy_seq, go_seq, first_production, basis)"
                    " VALUES (:t, :e, :c, :s, :f, :p, :g, :o, CAST(:b AS jsonb)) RETURNING run_id"),
                    {"t": op, "e": env, "c": c["candidate_id"], "s": c["commit_sha"], "f": installed, "p": None if go else policy["seq"],
                     "g": go["seq"] if go else None, "o": first, "b": json.dumps(basis)}).scalar_one()
                self.clients._audit(conn, op, PROGRAM, "release.started", str(run), {"commit": c["commit_sha"], "from": installed, "reason": basis["reason"], "seq": by["seq"]})
                self._tell(conn, "info", "A release is being installed", f"Commit {c['commit_sha'][:12]}, allowed by {by['human_name']}.", f"run:{run}")
                return {"run": {"run_id": str(run), "commit": c["commit_sha"], "from_commit": installed, "package_sha256": c["package_sha256"], "images": c["images"],
                                "kinds": c["kinds"], "ordered": bool(go), "trial_minutes": ORDER_TRIAL if go else policy["trial_minutes"]}, "open": None, "commit": c["commit_sha"], "why": []}
        except DBAPIError as e:
            said = str(getattr(e, "orig", e)).split("\n")[0][:300]
            if getattr(getattr(e, "orig", None), "sqlstate", None) in ("23514", "23505"):   # the database keeps the last word
                return {"run": None, "open": None, "commit": None, "why": [said]}
            raise

    def still(self, *, run_id: str) -> dict[str, Any]:
        """Asked right before the server changes anything: did somebody stop it since? ``settled``: a person closed an installation that needed one."""
        env, op = self._program(), operator_tenant()
        with self.db.scoped(op) as conn:
            r = conn.execute(text("SELECT * FROM release_runs WHERE tenant_id=:t AND run_id=:r AND environment=:e"), {"t": op, "r": uuid.UUID(run_id), "e": env}).mappings().first()
            if r is None:
                return {"go": False, "settled": False, "why": ["This installation is not known."]}
            codes = {w for w in self._now(conn, env)["why"] if w == "INCIDENT_OPEN" or r["go_seq"] is None and w not in SOON}
            if conn.execute(text("SELECT 1 FROM release_policies WHERE tenant_id=:t AND environment=:e AND kind='STOP' AND at >= :a LIMIT 1"),
                            {"t": op, "e": env, "a": r["at"]}).first():
                codes.add("STOPPED")
            why = [WHY[w] for w in sorted(codes)] + ([NEEDS_PEOPLE] if r["go_seq"] is None and not self._accepted(conn) else [])
            if any(e["event"] == "refused" for e in self._events(conn, "release_candidate_events", "candidate_id", r["candidate_id"])):
                why.append("A person refused this release.")
            return {"go": not why, "settled": any(e["event"] == "settled" for e in self._events(conn, "release_run_events", "run_id", r["run_id"])), "why": why}

    def told(self, *, run_id: str, events: list[Mapping[str, Any]]) -> dict[str, Any]:
        """What the server reports, each step once. A return, a stop or a failure stops automatic releases until a person opens them again."""
        env, op, new = self._program(), operator_tenant(), []
        rid = uuid.UUID(run_id)
        with self.db.scoped(op) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(4731, 1)"))
            r = conn.execute(text("SELECT * FROM release_runs WHERE tenant_id=:t AND run_id=:r AND environment=:e"), {"t": op, "r": rid, "e": env}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "this installation is not known")
            for e in events:
                got = conn.execute(text("INSERT INTO release_run_events (tenant_id, run_id, number, event, detail, at) VALUES (:t, :r, :n, :e, CAST(:d AS jsonb), :a)"
                                        " ON CONFLICT ON CONSTRAINT release_run_events_once DO NOTHING RETURNING seq"),
                                   {"t": op, "r": rid, "n": e["number"], "e": e["event"], "d": redact(json.dumps(e.get("detail") or {})), "a": e["at"]}).first()
                if got:
                    new.append(e["event"])
                    self.clients._audit(conn, op, PROGRAM, f"release.{e['event']}", str(rid), {"number": e["number"], "commit": r["commit_sha"]})
            bad = next((x for x in ("needs_person", "went_back", "stopped") if x in new), None)
            if bad:
                conn.execute(text("INSERT INTO release_policies (tenant_id, environment, kind, cause, words, actor_id) VALUES (:t, :e, 'STOP', 'return', :w, :a)"),
                             {"t": op, "e": env, "w": f"{EVENTS[bad]}: commit {r['commit_sha'][:12]}.", "a": PROGRAM})
                self._tell(conn, "critical" if bad == "needs_person" else "warning", EVENTS[bad][:200], f"Commit {r['commit_sha'][:12]}. Automatic releases are stopped "
                           "until a person opens them again. This release is never tried again by itself.", f"{bad}:{rid}")
            elif "finished" in new:
                self._tell(conn, "info", "A release was installed", f"Commit {r['commit_sha'][:12]}. The trial ended well.", f"finished:{rid}")
        return {"kept": len(new)}

    # ---- people --------------------------------------------------------------------------------------------------------------------
    def _person(self, p: Principal) -> str:
        """The server this is about. Only a signed-in Super Admin, never a program that an AI or test session started."""
        from brain_nexus.core.human_session import is_agent_session

        require_platform_admin(p)
        if (env := self._env()) is None:
            raise ClientError(409, "RELEASE_NOT_A_SERVER", "this is for a server; on this computer nothing is installed by itself")
        if not p.human or is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "only a person decides this, not a program or a session of an AI or a test")
        return env

    @staticmethod
    def _who(conn: Connection, p: Principal) -> dict[str, Any]:
        """The signed-in person; the name of the account, nobody types it again."""
        op = operator_tenant()
        name = conn.execute(text("SELECT display_name FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"), {"t": op, "a": p.actor_id}).scalar()
        return {"actor_id": p.actor_id, "user_id": human_key(conn, op, p.actor_id, p.user_id), "human_name": (name or p.actor_id).strip()[:120]}

    @staticmethod
    def _words(reason: str | None, instead: str) -> str:
        words = (reason or "").strip() or instead
        if redact(words) != words:
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        return words

    @staticmethod
    def _confirmed(accept: bool) -> None:
        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")

    def _write(self, p: Principal, env: str, kind: str, words: str, **v: Any) -> None:
        op = operator_tenant()
        self.clients.ensure_operator()
        try:
            with self.db.scoped(op) as conn:
                if kind == "GRANT" and not self._accepted(conn):
                    raise ClientError(409, "RELEASE_NEEDS_PEOPLE", NEEDS_PEOPLE)
                row = {"tenant_id": op, "environment": env, "kind": kind, "words": words, **self._who(conn, p), **v}
                if kind == "REOPEN":
                    self._settle(conn, env, row, words)
                seq = conn.execute(text(f"INSERT INTO release_policies ({', '.join(row)}) VALUES ({', '.join(f':{k}' for k in row)}) RETURNING seq"), row).scalar_one()
                self.clients._audit(conn, op, p.actor_id, f"release.policy_{kind.lower()}", str(seq),
                                    {"seq": seq, **{k: x.isoformat() if isinstance(x, datetime) else x for k, x in v.items()}})
        except DBAPIError as e:
            raise _refuse(e) or e from None

    def _settle(self, conn: Connection, env: str, who: Mapping[str, Any], words: str) -> None:
        """An installation whose way back did not work ends with the person who looked at the server."""
        op = operator_tenant()
        for r in conn.execute(text("SELECT run_id FROM release_runs WHERE tenant_id=:t AND environment=:e"), {"t": op, "e": env}).scalars().all():
            ev = [e["event"] for e in self._events(conn, "release_run_events", "run_id", r)]
            if ev and ev[-1] == "needs_person":
                conn.execute(text("INSERT INTO release_run_events (tenant_id, run_id, number, event, detail, at) VALUES (:t, :r, 1000, 'settled', CAST(:d AS jsonb),"
                                  " clock_timestamp())"), {"t": op, "r": r, "d": json.dumps({"words": f"{who['human_name']}: {words}"})})
                self.clients._audit(conn, op, who["actor_id"], "release.settled", str(r), {})

    def grant(self, p: Principal, *, kinds: list[str], first_production: bool, timezone_name: str, weekdays: list[int], from_minute: int, to_minute: int,
              per_week: int, trial_minutes: int, days: int | None, accept: bool) -> dict[str, Any]:
        env = self._person(p)
        self._confirmed(accept)
        if not set(kinds) <= set(K.ALLOWED):
            raise ClientError(422, "RELEASE_KIND_NOT_ALLOWED", "these kinds of change are always decided by a person: " + ", ".join(K.NAMES[k] for k in K.PERSON))
        self._write(p, env, "GRANT", STATEMENT, kinds=[k for k in K.ALLOWED if k in {*kinds, "routine"}], first_production=first_production, timezone=timezone_name,
                    weekdays=sorted(set(weekdays)), from_minute=from_minute, to_minute=to_minute, per_week=per_week, trial_minutes=trial_minutes,
                    expires_at=None if days is None else datetime.now(timezone.utc) + timedelta(days=days))
        return self.view(p)

    def end(self, p: Principal, *, reason: str | None = None) -> dict[str, Any]:
        self._write(p, self._person(p), "END", self._words(reason, "Taken back on the page."))
        return self.view(p)

    def stop(self, p: Principal, *, reason: str | None = None) -> dict[str, Any]:
        """Nothing new begins from this moment. An installation that has not touched the server yet stops too; a later one ends its trial or goes back."""
        self._write(p, self._person(p), "STOP", self._words(reason, "Stopped on the page."))
        return self.view(p)

    def reopen(self, p: Principal, *, reason: str | None = None) -> dict[str, Any]:
        self._write(p, self._person(p), "REOPEN", self._words(reason, "A person looked at it and opened automatic releases again."))
        return self.view(p)

    def decide(self, p: Principal, candidate_id: str, *, decision: str, accept: bool, reason: str | None = None) -> dict[str, Any]:
        """``go``: install exactly this one (counts for 24 hours). ``checked``: it worked on the test server (T19). ``refused``: never here."""
        env, op = self._person(p), operator_tenant()
        self._confirmed(accept)
        words = self._words(reason, {"go": ORDER, "checked": CHECKED, "refused": "Refused on the page."}[decision])
        try:
            with self.db.scoped(op) as conn:
                c = conn.execute(text("SELECT * FROM release_candidates WHERE tenant_id=:t AND candidate_id=:c AND environment=:e AND commit_sha<>base_commit"),
                                 {"t": op, "c": uuid.UUID(candidate_id), "e": env}).mappings().first()
                if c is None:
                    raise ClientError(404, "NOT_FOUND", "this release is not known")
                who = self._who(conn, p)
                if decision != "refused" and env == "production" and not self._accepted(conn) and p.actor_id.lower() in {m.lower() for m in c["makers"]}:
                    raise ClientError(409, "RELEASE_OWN_WORK", "you worked on this release yourself; another person checks and orders it (T47)")
                if decision == "go" and (held := [x for x in self.judge(conn, c, env, who) if x["state"] not in ("ok", "waiting")]):
                    raise ClientError(409, "RELEASE_HELD", "; ".join(f"{x['title']}: {x['text']}" for x in held)[:900], details={"missing": [x["id"] for x in held]})
                self._note(conn, c["candidate_id"], decision, words, actor=who["actor_id"], user=who["user_id"], name=who["human_name"])
                self.clients._audit(conn, op, p.actor_id, f"release.{decision}", str(c["candidate_id"]), {"commit": c["commit_sha"]})
        except DBAPIError as e:
            raise _refuse(e) or e from None
        return self.view(p)

    # ---- the page ------------------------------------------------------------------------------------------------------------------
    def _run(self, conn: Connection, r: Mapping[str, Any]) -> dict[str, Any]:
        ev = self._events(conn, "release_run_events", "run_id", r["run_id"])
        last = ev[-1]["event"] if ev else None
        end = next((e["event"] for e in reversed(ev) if e["event"] in DONE), None)
        return {"run_id": str(r["run_id"]), "commit": r["commit_sha"], "from_commit": r["from_commit"], "at": r["at"], "first_production": r["first_production"],
                "state": {"finished": "installed", "stopped": "stopped", "went_back": "went_back", "settled": "settled"}.get(end or "", "needs_person" if last == "needs_person" else "running"),
                "allowed_by": r["basis"]["given_by"], "ordered": r["go_seq"] is not None, "trust": r["basis"]["trust"], "real": r["basis"]["real"],
                "events": [{"text": EVENTS[e["event"]], "at": e["at"], "detail": str((e["detail"] or {}).get("words") or "")} for e in ev]}

    def view(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        env, op = self._env(), operator_tenant()
        out: dict[str, Any] = {"server": env is not None, "environment": env, "accepted": False, "needs_people": NEEDS_PEOPLE, "state": "people", "why": [],
                               "policy": None, "stopped": None, "releases": [], "runs": [], "statement": STATEMENT, "order_statement": ORDER, "checked_statement": CHECKED,
                               "kinds": [{"id": k, "title": K.NAMES[k], "sensitive": k in K.SENSITIVE} for k in K.ALLOWED],
                               "always_person": [K.NAMES[k] for k in K.PERSON], "may_grant": False, "may_stop": False, "may_reopen": False, "may_end": False}
        if env is None:
            return out
        with self.db.scoped(op) as conn:
            state, accepted = self._now(conn, env), self._accepted(conn)
            policy = self._policy(conn, state["policy"])
            if policy and "POLICY_ENDED" not in state["why"]:
                out["policy"] = {**{k: policy[k] for k in ("seq", "kinds", "first_production", "timezone", "weekdays", "from_minute", "to_minute", "per_week",
                                                           "trial_minutes", "expires_at", "human_name")}, "at": policy["at"]}
            stop = conn.execute(text("SELECT * FROM release_policies WHERE tenant_id=:t AND environment=:e AND kind='STOP' ORDER BY seq DESC LIMIT 1"),
                                {"t": op, "e": env}).mappings().first()
            if stop and "STOPPED" in state["why"]:
                out["stopped"] = {"by": stop["human_name"] or "The server itself", "at": stop["at"], "reason": stop["words"]}
            rows = [dict(r) for r in conn.execute(text("SELECT * FROM release_candidates WHERE tenant_id=:t AND environment=:e AND commit_sha<>base_commit"
                                                       " ORDER BY created_at DESC LIMIT 10"),
                                                  {"t": op, "e": env}).mappings()]
            runs = [dict(r) for r in conn.execute(text("SELECT * FROM release_runs WHERE tenant_id=:t AND environment=:e ORDER BY at DESC LIMIT 20"),
                                                  {"t": op, "e": env}).mappings()]
            out["runs"] = [self._run(conn, r) for r in runs]
            tried = {r["commit_sha"]: r["state"] for r in ({**x, "state": y["state"]} for x, y in zip(runs, out["runs"]))}
            me = self._who(conn, p)
            for n, c in enumerate(rows):
                # only the newest can still be installed; the others show how they ended
                items = self.judge(conn, c, env) if n == 0 and c["commit_sha"] not in tried else []
                held = [x for x in items if x["state"] != "ok"]
                live = bool(items) and p.human
                now_ok = live and all(x["state"] in ("ok", "waiting") for x in self.judge(conn, c, env, me))
                ev = self._events(conn, "release_candidate_events", "candidate_id", c["candidate_id"])
                out["releases"].append({
                    "candidate_id": str(c["candidate_id"]), "commit": c["commit_sha"], "from_commit": c["base_commit"], "at": c["created_at"], "valid_until": c["valid_until"],
                    "kinds": [{"id": k, "title": K.NAMES[k], "sensitive": k in (*K.SENSITIVE, *K.PERSON), "files": c["reasons"].get(k, [])} for k in c["kinds"]],
                    "state": tried.get(c["commit_sha"]) or ("older" if n else "held" if [x for x in held if x["state"] != "waiting"] else "waiting" if held else "ready"),
                    "conditions": items, "images": c["images"], "package_sha256": c["package_sha256"], "origin": c["proof"].get("run") or "",
                    "events": [{"text": e["words"], "at": e["at"], "detail": e["human_name"] or ""} for e in ev],
                    "may_install": now_ok and self._order(conn, env, ev) is None, "may_refuse": live and not [e for e in ev if e["event"] == "refused"],
                    "may_check": live and not accepted and env == "production" and me["user_id"] not in {e["user_id"] for e in ev if e["event"] == "checked"}})
        why = [w for w in state["why"] if w not in SOON]
        needs = any(x["state"] == "needs_person" for x in out["runs"])
        out |= {"accepted": accepted, "why": [WHY[w] for w in state["why"]], "state": "people" if not accepted else "off" if why else "on",
                "may_grant": accepted and p.human, "may_stop": "STOPPED" not in state["why"] and (bool(out["policy"]) or bool({"RUN_OPEN"} & set(state["why"])) or bool(out["releases"])), "may_end": bool(out["policy"]),
                "may_reopen": bool({"STOPPED", "INCIDENT_SINCE"} & set(state["why"])) and "INCIDENT_OPEN" not in state["why"] and ("RUN_OPEN" not in state["why"] or needs)}
        return out


__all__ = ["CHECKED", "DONE", "EVENTS", "NEEDS_PEOPLE", "ORDER", "ReleaseCenter", "STATEMENT", "WHY"]
