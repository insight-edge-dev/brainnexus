"""The Release Verification agent (Mission 47, PROPOSED ADR-0080; A44, migration 0129).

It reads what is on record about exactly the installed build and one release, checks it with fixed rules, and writes a report with a digest for
the person of T19 and one for the person of T47. A thing nobody recorded is "missing", never "fine". No model is asked.

It decides nothing. This module has no way to a decision, the table of the reports can only hold ones that decide nothing, and the database takes
no decision of T19 or T47 from a program (``release_decider_guard``). A person reads the report, looks at the evidence and decides on the page
of the release, as before; T50 and T51 stay with their people.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import release_manifest as RM
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.guardian import backups

IDENTITY = "agent:A44@release"
GATES = ("T19", "T47")
TITLES = {"build": "The build is signed", "clean": "Nothing in it differs from its commit", "one_number": "All parts carry the same release number",
          "tests": "Test reports of this build", "images": "The programs it starts are fixed", "database": "The database fits the build", "place": "It runs on a server",
          "in_time": "The record of the release is still open", "launch_check": "Launch check of the brand", "first_check": "Check on the test server (T19)",
          "backup": "A complete backup", "restore": "A backup was restored and checked", "copy": "A copy away from the server", "rollback": "Going back was tried",
          "incidents": "No open incident", "alerts": "No open critical alert", "limits": "Limits for spending"}
ONLY_T47 = frozenset({"first_check", "backup", "restore", "copy", "rollback", "limits"})
NOTE = "Prepared by a program from what is on record. It decides nothing: the named person reads the evidence and decides."


def _item(iid: str, state: str, said: str, ref: str | None = None) -> dict[str, Any]:
    """``state``: there, missing or problem."""
    return {"id": iid, "title": TITLES[iid], "state": state, "text": said[:500], "ref": ref}


def _build(m: dict[str, Any], head: str | None) -> list[dict[str, Any]]:
    b = m["manifest"] if m["state"] in ("VALID", "UNSIGNED") else None
    out = [_item("build", "there" if m["state"] == "VALID" else "missing" if m["state"] in ("NO_MANIFEST", "UNSIGNED") else "problem", m["text"], (b or {}).get("manifest_sha256"))]
    if b is None:
        return out + [_item(k, "missing", "Unknown without a valid record of the build.") for k in ("clean", "one_number", "tests", "images", "database")]
    n, tests, loose = int(b["source"].get("uncommitted_files") or 0), b.get("tests") or [], [i["image"] for i in b.get("images") or [] if not i.get("digest")]
    named = [t for t in tests if t.get("name") and len(str(t.get("sha256") or "")) == 64]
    one = m.get("one_number")
    return out + [
        _item("clean", "problem" if n else "there", f"{n} files differ from the commit." if n else "Every file is the one of the commit.", b["source"].get("commit")),
        _item("one_number", "there" if one else "missing" if one is None else "problem", "Every part was compared." if one else "A part was not compared." if one is None
              else "A part carries another number."),
        _item("tests", "there" if named and len(named) == len(tests) else "missing", f"{len(named)} reports: {', '.join(t['name'] for t in named)}" if named
              else "The record of the build names no test report."),
        _item("images", "problem" if loose or not b.get("images") else "there", f"Without a fixed digest: {', '.join(loose)}" if loose else
              f"{len(b['images'])} are fixed by their digest." if b.get("images") else "None is named."),
        _item("database", "there" if head and head == b.get("migration_head") else "missing" if head is None else "problem",
              "The database has the state this build was made for." if head and head == b.get("migration_head") else "The state of the database could not be read."
              if head is None else "The database has another state than the build expects.", head)]


def _rollback(m: dict[str, Any]) -> dict[str, Any]:
    tests = (m["manifest"] or {}).get("tests") or [] if m["state"] in ("VALID", "UNSIGNED") else []
    t = next((t for t in tests if "rollback" in str(t.get("name")).lower() and t.get("sha256")), None)
    return _item("rollback", "there" if t else "missing", f"Report: {t['name']}" if t else "No report of this build shows that the version before was started again.", t and t["sha256"])


def _backups(now: datetime) -> list[dict[str, Any]]:
    j = backups.judge(backups.read(now), now)
    return [_item(iid, {"ok": "there", "critical": "problem"}.get(j[k]["state"], "missing"), j[k]["text"])
            for iid, k in (("backup", "backup_age"), ("restore", "restore_check"), ("copy", "backup_away"))]


class ReleaseReadiness:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    def _limits(self, conn: Connection) -> dict[str, Any]:
        from brain_nexus.core import generation_activation as ga

        if ga.server(self.settings) is None:
            return _item("limits", "missing", "This is no server: the limits of a server are approved on it.")
        s = ga.state(conn, self.settings, ga.price_list())
        return _item("limits", "there" if not s["why"] else "missing", "Two people approved the limits for real AI content; every order is held to them." if not s["why"]
                     else "Real AI content is switched off on this server. Nothing can be spent.")

    def _collect(self, r: dict[str, Any], now: datetime) -> tuple[list[dict[str, Any]], str | None]:
        from brain_nexus.core.release_records import SERVERS, _decisions, _passed, launch_check

        op, m, env = operator_tenant(), RM.status(), self.settings.env
        sha = m["manifest"]["manifest_sha256"] if m["state"] in ("VALID", "UNSIGNED") else None
        with self.db.scoped(op) as conn:
            head = conn.execute(text("SELECT bn_schema_revision()")).scalar()
            first, limits = _passed(_decisions(conn, op, r["release_id"]), "T19", sha), self._limits(conn)
        waiting = {"incidents": 0, "alerts": 0}
        for t in {op, r["scope_tenant"]}:
            with self.db.scoped(t) as conn:
                waiting["incidents"] += conn.execute(text("SELECT count(*) FROM guardian_incidents WHERE tenant_id = :t AND state <> 'closed'"), {"t": t}).scalar_one()
                waiting["alerts"] += conn.execute(text("SELECT count(*) FROM guardian_alerts WHERE tenant_id = :t AND state = 'open' AND severity = 'critical'"),
                                                  {"t": t}).scalar_one()
        with self.db.scoped(r["scope_tenant"], r["scope_brand"]) as conn:
            found = launch_check(conn, r["scope_tenant"], r["scope_brand"])
        made = str((m["manifest"] or {}).get("created_at") or "9999")
        items = _build(m, head) + [
            _item("place", "there" if env in SERVERS else "missing", "The program runs on a server." if env in SERVERS else "This is a development computer."),
            _item("in_time", "there" if r["state"] == "open" and r["expires_at"] > now else "problem", "It takes decisions." if r["state"] == "open" and r["expires_at"] > now
                  else "It takes no decision any more."),
            _item("launch_check", "problem" if found and found["p0"] else "there" if found and format_utc(found["at"]) >= made else "missing",
                  "It found a serious failure." if found and found["p0"] else "It ended without a serious failure." if found and format_utc(found["at"]) >= made
                  else "None has ended since this build was made.", found and found["execution_id"]),
            *(_item(k, "problem" if n else "there", f"{n} open." if n else "None is open.") for k, n in waiting.items()),
            _item("first_check", "there" if first else "missing", "The person of the first check passed this build." if first else "Nobody has passed this build on the test server yet."),
            *_backups(now), _rollback(m), limits]
        return items, sha

    def write(self, release_id: Any, now: datetime | None = None) -> int:
        """One report per check when something is new; the number of new ones. The caller is a program or a Super Admin, never the decision."""
        at, op, n = now or datetime.now(timezone.utc), operator_tenant(), 0
        with self.db.scoped(op) as conn:
            r = conn.execute(text("SELECT * FROM release_records WHERE tenant_id = :t AND release_id = :r"), {"t": op, "r": uuid.UUID(str(release_id))}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "release not found")
        items, sha = self._collect(dict(r), at)
        for gate in GATES:
            mine = [i for i in items if gate == "T47" or i["id"] not in ONLY_T47]
            body = {"release_id": str(r["release_id"]), "gate": gate, "build": sha, "place": [r["scope_tenant"], r["scope_brand"], r["scope_property"], r["platform"]], "items": mine}
            digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            with self.db.scoped(op) as conn:
                claim(conn, op, platform=True)
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-release-report:' || :r))"), {"r": str(r["release_id"])})
                last = conn.execute(text("SELECT report_sha256 FROM ai_release_reports WHERE tenant_id = :t AND release_id = :r AND gate = :g ORDER BY seq DESC LIMIT 1"),
                                    {"t": op, "r": r["release_id"], "g": gate}).scalar()
                if last != digest:
                    conn.execute(text(
                        "INSERT INTO ai_release_reports (report_id, tenant_id, release_id, manifest_sha256, gate, identity, items, missing, report_sha256)"
                        " VALUES (:i, :t, :r, :m, :g, :w, CAST(:it AS jsonb), CAST(:mi AS jsonb), :d)"),
                        {"i": uuid.uuid4(), "t": op, "r": r["release_id"], "m": sha, "g": gate, "w": IDENTITY, "it": json.dumps(mine, ensure_ascii=False),
                         "mi": json.dumps([i["title"] for i in mine if i["state"] != "there"], ensure_ascii=False), "d": digest})
                    n += 1
        return n

    def open_ones(self) -> list[Any]:
        with self.db.scoped(operator_tenant()) as conn:
            return list(conn.execute(text("SELECT release_id FROM release_records WHERE tenant_id = :t AND state = 'open' AND expires_at > clock_timestamp()"),
                                     {"t": operator_tenant()}).scalars())

    # ---- people ----------------------------------------------------------------------------------------------------------------------
    def view(self, p: Principal, release_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        op, now_build = operator_tenant(), (RM.installed() or {}).get("manifest_sha256")
        with self.db.scoped(op) as conn:
            r = conn.execute(text("SELECT name, qa, human FROM release_records WHERE tenant_id = :t AND release_id = :r"), {"t": op, "r": uuid.UUID(release_id)}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "release not found")
            rows = conn.execute(text("SELECT DISTINCT ON (gate) * FROM ai_release_reports WHERE tenant_id = :t AND release_id = :r ORDER BY gate, seq DESC"),
                                {"t": op, "r": uuid.UUID(release_id)}).mappings().all()
        return {"release_id": release_id, "name": r["name"], "note": NOTE,
                "reports": [{**{k: v for k, v in row(x).items() if k in ("report_id", "gate", "items", "missing", "report_sha256", "manifest_sha256", "created_at")},
                             "for_person": r["qa"] if x["gate"] == "T19" else r["human"], "for_this_build": x["manifest_sha256"] is not None and x["manifest_sha256"] == now_build,
                             "complete": not x["missing"]} for x in rows]}

    def prepare(self, p: Principal, release_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        self.write(release_id)
        return self.view(p, release_id)


__all__ = ["GATES", "IDENTITY", "NOTE", "ReleaseReadiness", "TITLES"]
