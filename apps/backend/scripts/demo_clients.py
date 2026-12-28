"""DEVELOPMENT-ONLY: three synthetic client organizations that run on their own (Mission 43; operator-approved).

Everything except the first sign-in is done through the real HTTP API with real sign-ins at the loopback identity
provider: client, categories, niches, reviewed notes, brand memory, a collected source, automations that are validated
and approved by a second person, and their schedules. The memberships are server-side administration records, exactly
like ``dev_identity_seed.py`` (nobody can grant the first administrator through the API). Idempotent: what exists is
kept. Never runs outside development. No provider call, no upload, no publication: mock providers, publishing held.

  ./dev.sh demo clients                       set up the clients; each automation gets a daily or weekly schedule
  ./dev.sh demo clients --first-run-in 3      the first scheduled runs start 3 minutes from now (then daily)
  ./dev.sh demo clients --paused              set up everything but leave the schedules paused
  ./dev.sh demo clients --list                who can sign in, and to which client

People (choose them on the sign-in page of the development identity provider): ``<client>-owner`` and
``<client>-manager`` administer the client, ``-editor`` writes, ``-approver`` approves, ``-viewer`` only reads.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dev_oidc_provider import DEMO_CLIENTS, DEMO_PEOPLE, SYNTHETIC_USERS, RefusedToStart, check_allowed  # noqa: E402

COOKIE = "__Host-bn_session"
P, C, AU = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/automations"
CLIENTS: dict[str, dict[str, Any]] = {
    "demo-forex": {
        "root": "finance/trading/forex", "niche": "finance/trading/forex/forex-education-beginners",
        "facts": [
            ("Risk per trade", "Risk management means deciding in advance how much of your account you are prepared to"
                               " lose on a single forex trade, and writing that limit down before you open a position."),
            ("Placing a stop-loss", "A stop-loss order closes a forex position at a pre-set level to limit a loss."
                                    " Place it where your trade idea is proven wrong, not where it feels comfortable."),
            ("Leverage in practice", "Leverage increases both potential gains and potential losses in forex trading."
                                     " Beginners should understand the size of the full position, not only the deposit."),
            ("Keeping a trading journal", "A forex trading journal records why each position was opened, the planned"
                                          " exit and what happened. Reviewing it shows habits that numbers alone hide."),
            ("Position sizing", "Position sizing sets how large a forex trade is, so that the distance to the stop-loss"
                                " and the size together stay inside the loss you accepted before the trade."),
            ("Stop-loss discipline", "A stop-loss only limits a forex loss when it is left in place. Moving it further"
                                     " away during the trade raises the risk you agreed to at the start."),
            ("Reading a currency pair", "A forex currency pair names the base currency first and the quote currency"
                                        " second. The rate says how much of the quote currency buys one unit of the"
                                        " base.")],
        "automations": [
            {"name": "Daily short lesson", "template": "youtube_short_resilient",
             "settings": {"topic_rotation": ["Position sizing basics", "Stop-loss discipline",
                                             "Leverage explained simply", "Reading a currency pair"]}},
            {"name": "Weekly carousel from our notes", "template": "carousel", "weekly": True,
             "settings": {"topic_source": "knowledge"}}]},
    "demo-bakery": {
        "root": "food-beverage/home-cooking/baking", "niche": "food-beverage/home-cooking/baking/sourdough-baking",
        "facts": [
            ("Feed the starter", "Feed a sourdough starter with equal weights of flour and water, and bake with it when"
                                 " it has doubled and smells pleasantly sour."),
            ("Bread dough hydration", "Hydration in sourdough baking is the weight of water divided by the weight of"
                                      " flour. A wetter dough opens the crumb but is harder to shape."),
            ("Steam for a crisp crust", "Steam early in baking keeps the surface of sourdough bread soft so the loaf can"
                                        " rise. Let the steam out for the last part so the crust turns crisp."),
            ("Cooling a loaf", "Cool sourdough bread on a rack for an hour so the crumb sets before slicing."),
            ("Shaping a round loaf", "Shape a round sourdough loaf by folding the edges to the middle, turning it over"
                                     " and pulling it towards you until the surface feels tight."),
            ("Reading the dough", "Sourdough dough is ready to bake when a light press with a floured finger springs back"
                                  " slowly. A quick spring back means the dough needs more time."),
            ("Storing baked bread", "Keep baked sourdough bread cut side down or in a paper bag at room temperature, and"
                                    " freeze slices that you will not eat within a few days.")],
        "automations": [
            {"name": "Daily baking carousel", "template": "carousel", "settings": {"topic_source": "knowledge"}},
            {"name": "Weekly baking short", "template": "youtube_short", "weekly": True,
             "settings": {"topic_rotation": ["Shaping a round loaf", "Reading the dough", "Storing baked bread"]}},
            {"name": "Customer requests", "template": "static_graphic", "event": "content_request"}]},
    "demo-fitness": {
        "root": "health-fitness", "niche": "health-fitness/fitness/strength-training/home-workouts",
        "facts": [
            ("Warming up at home", "A short warm-up raises body temperature and prepares the joints before a home"
                                   " workout session."),
            ("The bodyweight squat", "A bodyweight squat in home workouts keeps the chest up, the heels down and the"
                                     " knees in line with the toes."),
            ("Rest between sessions", "Rest days let muscles recover between home workout sessions and make a routine"
                                      " easier to keep."),
            ("Progressing safely", "Progress in home workouts by adding a few repetitions each week before you add a"
                                   " harder variation."),
            ("Rest day habits", "Easy walking and light stretching on a rest day keep a home workout habit going without"
                                " adding strain."),
            ("Weekly progress", "Write down the repetitions of each home workout once a week, so that small progress is"
                                " easy to see.")],
        "source": True,
        "automations": [
            {"name": "Graphic from new research", "template": "static_graphic", "event": "research_opportunity",
             "settings": {"topic_rotation": ["Warm-up routine", "Bodyweight squat form", "Rest day habits",
                                             "Weekly progress"]}},
            {"name": "Daily training short", "template": "youtube_short", "settings": {"topic_source": "knowledge"}}]},
}


class Api:
    """The HTTP API as one signed-in person. The session cookie stays in memory and is never printed."""

    def __init__(self, http, origin: str, user: str, tenant: str, brand: str | None):
        self.http, self.origin, self.user = http, origin, user
        cb = f"{origin}/auth/callback"
        r = http.post("/auth/v1/login", json={"redirect_uri": cb, "tenant_id": tenant, "brand_id": brand})
        start = self._ok(r, "sign-in start")
        at = http.get(f"{start['authorization_url']}&login_hint={user}", follow_redirects=False)
        q = parse_qs(urlsplit(at.headers.get("location", "")).query)
        if "code" not in q:
            raise SystemExit(f"{user}: the identity provider gave no code (HTTP {at.status_code}); restart it with"
                             " ./dev.sh idp stop && ./dev.sh idp up")
        r = http.post("/auth/v1/callback", json={"state": q["state"][0], "code": q["code"][0], "redirect_uri": cb})
        self._ok(r, "sign-in")
        m = re.search(rf"{COOKIE}=([^;]+)", r.headers.get("set-cookie", ""))
        self.cookie = f"{COOKIE}={m.group(1)}" if m else ""
        http.cookies.clear()

    def _ok(self, r, what: str) -> Any:
        if r.status_code >= 400:
            raise SystemExit(f"{self.user}: {what} failed: HTTP {r.status_code} {r.text[:400]}")
        return r.json()

    def call(self, method: str, path: str, body: Any = None, **params) -> Any:
        r = self.http.request(method, path, json=body, params=params or None,
                              headers={"Cookie": self.cookie, "Origin": self.origin})
        return self._ok(r, f"{method} {path}")

    def get(self, path: str, **params) -> Any:
        return self.call("GET", path, **params)

    def post(self, path: str, body: Any = None) -> Any:
        return self.call("POST", path, body)


def grant_people(db, issuer: str, cid: str) -> int:
    from dev_identity_seed import has_membership

    from brain_nexus.core.identity_store import DbMembershipStore

    store, n = DbMembershipStore(db), 0
    for person, spec in DEMO_PEOPLE.items():
        uid, brand = f"{cid}-{person}", None if spec["wide"] else f"{cid}-brand"
        with db.engine.begin() as conn:
            if has_membership(conn, issuer, SYNTHETIC_USERS[uid]["sub"], cid, uid):
                continue
        store.grant(issuer=issuer, subject=SYNTHETIC_USERS[uid]["sub"], actor_id=uid, tenant_id=cid, brand_id=brand,
                    property_id=None, roles=spec["roles"], kind=spec["kind"], human=True, created_by="demo-clients")
        n += 1
    return n


def mark_internal(settings) -> None:
    """Mission 44 (PROPOSED ADR-0072): development tests are for these synthetic clients only. Needs the local migration
    role: no API and no application role can mark a client."""
    from sqlalchemy import create_engine, text

    eng = create_engine(settings.admin_dsn(settings.db.name))
    try:
        with eng.begin() as c:
            for cid in CLIENTS:
                c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'demo_clients')"
                               " ON CONFLICT DO NOTHING"), {"t": cid})
    finally:
        eng.dispose()


def client(admin: Api, cid: str) -> None:
    have = {x["tenant_id"]: x for x in admin.get(f"{P}/clients", limit=200)["items"]}
    if cid not in have:
        admin.post(f"{P}/clients", {"tenant_id": cid, "display_name": DEMO_CLIENTS[cid], "reason": "synthetic demo",
                                    "brands": [{"brand_id": f"{cid}-brand", "name": DEMO_CLIENTS[cid].split(" (")[0]}]})
        have[cid] = admin.get(f"{C}/{cid}")
    if have[cid]["status"] == "onboarding":
        admin.post(f"{P}/clients/{cid}/status", {"status": "active", "reason": "synthetic demo",
                                                 "expected_version": have[cid]["version"]})
    plan = admin.get(f"{P}/commercial/clients/{cid}/subscription")
    if not plan["may_work"] and plan["exception"] is None and plan["subscription"] is None:  # what somebody withdrew stays withdrawn
        admin.post(f"{P}/commercial/clients/{cid}/work-exception", {
            "reason": "synthetic demonstration client of the sandbox", "valid_until": (datetime.now(timezone.utc) + timedelta(days=180)).isoformat()})


def knowledge(who: dict[str, Api], admin: Api, cid: str, nodes: dict[str, str]) -> None:
    spec, b, owner = CLIENTS[cid], f"{cid}-brand", who["owner"]
    node = nodes[spec["niche"]]
    allowed = {x["node_id"] for x in owner.get(f"{C}/{cid}/taxonomy")["authorizations"]}
    if nodes[spec["root"]] not in allowed:
        admin.post(f"{P}/clients/{cid}/taxonomy", {"node_id": nodes[spec["root"]], "reason": "synthetic demo"})
    owner.call("PUT", f"{C}/{cid}/brands/{b}/niches", {"node_ids": [node], "primary_node_id": node})
    if not owner.get(f"{C}/{cid}/brands/{b}/knowledge-grants")["grants"]:
        owner.post(f"{C}/{cid}/brands/{b}/knowledge-grants", {"node_id": node, "reason": "our own notes"})
    done = {x["title"] for x in owner.get(f"{C}/{cid}/client-intelligence", limit=200)["items"]}
    for i, (title, content) in enumerate(spec["facts"]):
        if title in done:
            continue
        item = owner.post(f"{C}/{cid}/client-intelligence", {
            "title": title, "content": content, "node_id": node, "source_label": "synthetic demo notes", "ai_use": "allowed",
            "synthetic": True})
        who["manager"].post(f"{C}/{cid}/client-intelligence/{item['item_id']}/review",
                            {"decision": "approve", "note": "checked (synthetic demo)"})
        ref = f"synthetic:demo:{cid}:{i}"
        who["editor"].post("/sandbox/v1/knowledge/items", {"brand_id": b, "kind": "knowledge", "title": title,
                                                           "content": content, "source_ref": ref, "topic": title})
        doc = who["editor"].post("/sandbox/v1/knowledge/documents", {
            "brand_id": b, "title": title, "content": content, "source_ref": f"{ref}:doc", "domain": "brand",
            "topic": title})
        for chunk in doc["chunk_ids"]:
            who["reviewer"].post(f"/sandbox/v1/knowledge/chunks/{chunk}/review",
                                 {"brand_id": b, "decision": "APPROVED", "note": "independent review (synthetic demo)"})
    if spec.get("source") and not owner.get(f"{C}/{cid}/knowledge-sources")["sources"]:
        owner.post(f"{C}/{cid}/knowledge-sources", {
            "node_id": node, "name": "Training notes feed (synthetic fixture)", "collector": "fixture",
            "permission_basis": "own_property", "ai_use": "allowed", "ai_use_note": "synthetic demo text, written for this demo", "rate_limit_per_minute": 60, "fetch_interval_minutes": 1440})


def automations(who: dict[str, Api], cid: str, first_in: int | None, paused: bool, at: int) -> list[str]:
    from brain_nexus.workflows.automation import definition as D

    b, ed, out = f"{cid}-brand", who["editor"], []
    have = {x["name"]: x["automation_id"] for x in ed.get(AU, brand_id=b, limit=200)["items"]}
    for spec in CLIENTS[cid]["automations"]:
        if spec["name"] in have:
            line = f"kept    {spec['name']}"
            if first_in is not None and not spec.get("event"):  # move the planned time, then plan it again as before
                when = datetime.now(timezone.utc) + timedelta(minutes=first_in + at)
                at += 4
                for s in ed.get(f"{AU}/{have[spec['name']]}")["schedules"]:
                    ed.call("PATCH", f"{AU}/schedules/{s['schedule_id']}", {
                        "spec": {**s["spec"], "times": [f"{when:%H:%M}"], **(
                            {"weekdays": [when.weekday()]} if spec.get("weekly") else {})},
                        "expected_version": s["version"]})
                line += f" (next run {when:%H:%M} UTC)"
            out.append(line)
            continue
        event = spec.get("event")
        d = D.template_definition(spec["template"], trigger="event_trigger" if event else "schedule_trigger",
                                  **spec.get("settings", {}))
        if event:
            d["nodes"][0]["config"] = {"event": event}
        aid = ed.post(AU, {"brand_id": b, "name": spec["name"], "template_id": spec["template"], "definition": d})[
            "automation_id"]
        v = ed.post(f"{AU}/{aid}/versions/1/validate")
        if not v["valid"]:
            raise SystemExit(f"{cid} {spec['name']}: {v['issues']}")
        ap = who["approver"].post(f"{AU}/{aid}/versions/1/approve", {"note": "independent review (synthetic demo)"})
        ed.post(f"{AU}/{aid}/status", {"status": "active", "expected_version": ap["version"]})
        if event:
            out.append(f"created {spec['name']} (starts on {event.replace('_', ' ')})")
            continue
        when = datetime.now(timezone.utc) + timedelta(minutes=first_in + at) if first_in is not None else \
            datetime(2026, 1, 1, 6, 0, tzinfo=timezone.utc) + timedelta(minutes=at)
        at += 4  # one at a time: every run renders on this machine
        clock = {"times": [f"{when:%H:%M}"]}
        s = ed.post(f"{AU}/{aid}/schedules", {
            "kind": "weekly" if spec.get("weekly") else "daily", "timezone": "UTC",
            "spec": {**clock, "weekdays": [when.weekday()]} if spec.get("weekly") else clock})
        if paused:
            ed.post(f"{AU}/schedules/{s['schedule_id']}/status", {"status": "paused", "expected_version": s["version"]})
        out.append(f"created {spec['name']} ({'weekly' if spec.get('weekly') else 'daily'} {when:%H:%M} UTC"
                   f"{', paused' if paused else ''})")
    return out


def people() -> None:
    print("Sign-in page: choose the person, then the client and brand shown here.")
    for cid, name in DEMO_CLIENTS.items():
        print(f"\n{name}\n  client {cid}, brand {cid}-brand")
        for person, spec in DEMO_PEOPLE.items():
            print(f"    {cid}-{person:<9} {spec['label']}{'' if not spec['wide'] else ' (leave the brand empty)'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="DEVELOPMENT-ONLY synthetic demo clients")
    ap.add_argument("--api", default="http://127.0.0.1:8100")
    ap.add_argument("--issuer", default="http://127.0.0.1:8189")
    ap.add_argument("--origin", default="http://127.0.0.1:3100")
    ap.add_argument("--first-run-in", type=int, metavar="MINUTES")
    ap.add_argument("--paused", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        people()
        return 0
    try:
        for url in (a.api, a.issuer, a.origin):
            check_allowed(urlsplit(url).hostname or "")
    except RefusedToStart as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    import httpx

    import dev_identity_seed
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.infra.db import Database

    settings = load_settings()
    if settings.env != "development":
        print("REFUSED: demo clients exist only with BN_ENV=development", file=sys.stderr)
        return 2
    db = Database(settings.app_dsn())
    try:
        dev_identity_seed.seed_operator(db, settings, issuer=a.issuer)
        with httpx.Client(base_url=a.api, timeout=60, trust_env=False) as http:
            admin = Api(http, a.origin, "dev-platform-admin", operator_tenant(), None)
            admin.post(f"{P}/taxonomy/seed")
            tree = admin.get(f"{P}/taxonomy/nodes")["nodes"]
            slug = {n["node_id"]: n["slug"] for n in tree}
            nodes = {"/".join(slug[x["node_id"]] for x in n["path"]): n["node_id"] for n in tree}
            at = 0
            for cid in CLIENTS:
                client(admin, cid)
                n = grant_people(db, a.issuer, cid)
                who = {p: Api(http, a.origin, f"{cid}-{p}", cid, None if s["wide"] else f"{cid}-brand")
                       for p, s in DEMO_PEOPLE.items() if s["kind"] == "internal"}
                knowledge(who, admin, cid, nodes)
                lines = automations(who, cid, a.first_run_in, a.paused, at)
                at += 4 * sum("UTC" in x for x in lines)
                print(f"{cid}: {n} new sign-ins", *lines, sep="\n  ", flush=True)
        mark_internal(settings)
    finally:
        db.dispose()
    people()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
