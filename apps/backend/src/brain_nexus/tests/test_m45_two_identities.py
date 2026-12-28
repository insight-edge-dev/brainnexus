"""Mission 45 (T002): one subject, one niche, three brands of one client. The generic page and the two own brands get the same
topic; their voice, their look, their goals and the addresses they may send people to stay their own, and are compared by
measured values. The notes of the niche are used by all who were granted them, each time with where they come from.
API over a throwaway DB with mock AI; everything is synthetic."""

from __future__ import annotations

import colorsys
import io
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from itertools import combinations

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice as bv
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import palette
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative.brief import StructuredCreativeBrief
from brain_nexus.memory.category_knowledge import KnowledgeComposer
from brain_nexus.publishing import destinations as D
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m41ld_support import SOURDOUGH

T = "m45id"
GENERIC, WARM, EXACT, OUTSIDE = (f"{T}-{n}" for n in ("generic", "warm", "exact", "outside"))  # the last one has no grant
THREE = (GENERIC, WARM, EXACT)
CL, TOPIC = f"/sandbox/v1/clients/{T}", "Sourdough bread baking basics"
NOTES = [("Feed the sourdough starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Sourdough dough hydration", "Hydration of sourdough bread dough is the weight of water divided by the weight of flour."),
         ("Steam for sourdough bread", "Steam in the oven during the first minutes of baking keeps sourdough bread soft.")]
# each brand has one approved fact of its own: without any, a piece is held ("approved knowledge" is missing)
OWN = {GENERIC: ("Sourdough bread in short", "Sourdough bread needs flour, water, salt and a living starter."),
       WARM: ("Sourdough bread with children", "Children can shape small sourdough bread rolls at the kitchen table."),
       EXACT: ("Sourdough bread by weight", "A scale that shows single grams keeps every sourdough bread dough the same.")}
SAID = {GENERIC: {},
        WARM: {"tone": "Warm and friendly", "audience": "Parents who bake at home", "color_primary": "#0B5A3C", "color_accent": "#C2410C"},
        EXACT: {"tone": "Formal and precise", "audience": "Teachers of a baking class", "color_primary": "#7A1F3D", "color_accent": "#1D7A8A"}}
IDENTITY = {GENERIC: {"description": "Open baking notes", "audience": "Anybody who bakes", "disclosure": "Run by the test client."},
            WARM: {"description": "Baking for families", "audience": "Parents", "tone": "warm"},
            EXACT: {"description": "Baking for classes", "audience": "Teachers", "tone": "formal and precise"}}
DUE = (datetime.now(timezone.utc) + timedelta(days=40)).date().isoformat()
GOALS = {b: [{"metric": m, "target": n, "unit": u, "days": 30, "owner": f"{b}-approver", "due_on": DUE}]
         for b, m, n, u in ((GENERIC, "readers", 100, "people"), (WARM, "recipe letters", 20, "sign-ups"), (EXACT, "class places", 8, "bookings"))}
PLACE = {WARM: "https://example.com/families", EXACT: "https://example.com/classes"}
WORDS = {"exact": True, "script_ref": "production-run:t002", "headline": "Sourdough: feed the starter first", "hook": "Why does the bread not rise?",
         "key_message": "Feed the starter with equal weights of flour and water.",
         "points": ["Feed: flour and water, equal weights.", "Rest: until it doubles.", "Bake: with steam at the start."], "takeaway": "Feed first, then bake."}
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "boss", *(f"{b}:{r}" for b in (*THREE, OUTSIDE) for r in ("author", "approver")))}
ROLES = {"author": ["brand_editor", "publisher"], "approver": ["sandbox_approver"]}


def _who(key: str) -> dict:
    if key == "padmin":
        return {"actor_id": f"{T}-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True}
    brand, _, role = key.rpartition(":")
    return {"actor_id": f"{brand or T}-{role}", "roles": ROLES.get(role, ["tenant_admin"]), "tenant_id": T, "human": True,
            **({"brand_id": brand} if brand else {})}


TABLE = {t: _who(k) for k, t in TOK.items()}


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}


def ok(r, code: int = 200) -> dict:
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def prop(c, b: str) -> dict:
    return ok(c.get(f"{CL}/properties/{b}-main", headers=h("admin")))


def change(c, b: str, method: str, path: str = "", who: str = "admin", code: int = 200, **body) -> dict:
    return ok(c.request(method, f"{CL}/properties/{b}-main{path}", headers=h(who), json={"expected_version": prop(c, b)["version"], **body}), code)


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, as_in_production):
    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m45id")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media",
                 "BN_PROVIDER_CONFIG": root / "absent.json", "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c):
    """One client, its niche notes (another administrator approved them), and per brand its settings, property and address."""
    made = ok(c.post("/sandbox/v1/platform/clients", headers=h("padmin"), json={
        "tenant_id": T, "display_name": "Three identities (synthetic)", "max_brands": 6,
        "brands": [{"brand_id": b, "name": b.rpartition("-")[2].title()} for b in (*THREE, OUTSIDE)]}), 201)
    ok(c.post(f"/sandbox/v1/platform/clients/{T}/status", headers=h("padmin"),
              json={"status": "active", "reason": "onboarded", "expected_version": made["version"]}))
    ok(c.post("/sandbox/v1/platform/taxonomy/seed", headers=h("padmin")))
    nodes = ok(c.get("/sandbox/v1/platform/taxonomy/nodes", headers=h("padmin")))["nodes"]
    slug = {n["node_id"]: n["slug"] for n in nodes}
    node = next(n["node_id"] for n in nodes if "/".join(slug[x["node_id"]] for x in n["path"]) == SOURDOUGH)
    ok(c.post(f"/sandbox/v1/platform/clients/{T}/taxonomy", headers=h("padmin"), json={"node_id": node}), 201)
    ids = []
    for title, content in NOTES:
        ids.append(ok(c.post(f"{CL}/client-intelligence", headers=h("admin"), json={"ai_use": "allowed",
            "title": title, "content": content, "node_id": node, "source_label": "synthetic niche notes", "synthetic": True}), 201)["item_id"])
        ok(c.post(f"{CL}/client-intelligence/{ids[-1]}/review", headers=h("boss"), json={"decision": "approve", "note": "checked"}))
    for b in (*THREE, OUTSIDE):
        ok(c.put(f"{CL}/brands/{b}/niches", headers=h("admin"), json={"node_ids": [node], "primary_node_id": node}))
        if b == OUTSIDE:
            continue
        ok(c.post(f"{CL}/brands/{b}/knowledge-grants", headers=h("admin"), json={"node_id": node, "reason": "own niche"}), 201)
        if SAID[b]:
            v = ok(c.get(f"{CL}/brands/{b}", headers=h("admin")))["version"]
            ok(c.patch(f"{CL}/brands/{b}", headers=h("admin"), json={"expected_version": v, "settings": SAID[b]}))
        ok(c.post("/sandbox/v1/knowledge/items", headers=h(f"{b}:author"), json={
            "brand_id": b, "kind": "knowledge", "title": OWN[b][0], "content": OWN[b][1], "source_ref": f"synthetic:{b}",
            "topic": "sourdough bread"}), 201)
        ok(c.post(f"{CL}/team", headers=h("admin"), json={
            "actor_id": f"{b}-approver", "display_name": "Approver", "roles": ["sandbox_approver"], "brand_id": b}), 201)
        change(c, b, "PATCH", kind="generic" if b == GENERIC else "branded", identity=IDENTITY[b], languages=["en"], regions=["IN"],
               goals=GOALS[b], rights={"basis": "owned", "holder": "The client"}, approvers=[f"{b}-approver"], presence="website")
        if b in PLACE:
            p = ok(c.post(f"{CL}/properties/{b}-main/destinations", headers=h(f"{b}:author"),
                          json={"url": PLACE[b], "label": "Place", "purpose": "website"}), 201)
            ok(c.post(f"{CL}/properties/{b}-main/destinations/{p['destinations'][0]['destination_id']}/decision",
                      headers=h(f"{b}:approver"), json={"expected_version": 0, "decision": "approve"}))
    return ids


@pytest.fixture(scope="module")
def drafts(c, world, db) -> dict[str, dict]:
    """The same request for the three brands, each on its active property."""
    out = {}
    for b in THREE:
        change(c, b, "PUT", "/switches", switches={"content": True, "research": True}, reason="agreed")
        change(c, b, "POST", "/status", step="request", reason="agreed")
        assert change(c, b, "POST", "/status", who="boss", step="activate", reason="agreed",
                      confirms_who_runs_it=True)["status"] == "active"  # the generic brand says in a sentence who runs it; a person confirms that
        run = ok(c.post("/sandbox/v1/production/runs", headers=h(f"{b}:author"), json={
            "brand_id": b, "property_id": f"{b}-main", "pipeline": "whatsapp", "topic": TOPIC}), 202)
        eid = next(s for s in run["stages"] if s["key"] == "agent_delegation")["evidence"].get("execution_id")
        assert eid, [(s["key"], s["status"], s.get("error")) for s in run["stages"]]
        with db.scoped(T, b) as conn:
            ex = dict(conn.execute(text("SELECT * FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"), {"e": eid}).mappings().one())
            refs = [dict(r) for r in conn.execute(text("SELECT level, item_ref, item_id::text AS item_id, usage, title FROM knowledge_references"
                                                       " WHERE execution_id=CAST(:e AS uuid)"), {"e": eid}).mappings()]
        done = [(s["capability_id"], s.get("status"), str(s.get("error") or s.get("warnings") or "")[:200]) for s in ex["steps"]]
        assert ex["result"] and run["approval"]["status"] == "WAITING", (ex["status"], done, run["status"], run["approval"])
        note = next(s["output"] for s in ex["steps"] if s["capability_id"] == "C018")
        out[b] = {"run": run, "ex": ex, "refs": refs, "note": note, "voice": bv.of_execution(ex)}
    return out


def _framing(d: dict) -> list[str]:
    """What the brand says around the facts: the first and the last line of the finished text."""
    said = [x for s in d["ex"]["steps"] for x in (s.get("output") or {}).get("sentences") or []]  # of the writing step and all after it
    lines = {ref: {x["text"] for x in said if ref in x["support"]} for ref in ("template:intro", "template:closing")}
    assert [len(v) for v in lines.values()] == [1, 1], lines  # one wording from the first draft to the end
    return [*lines["template:intro"], *lines["template:closing"]]


def test_t002_the_same_subject_is_said_in_each_brands_own_voice(drafts):
    page = drafts[GENERIC]["voice"]  # only its page says whom it is for; nothing else was said, so nothing is made up
    assert (page["settings"], page["sources"]) == ({"audience": IDENTITY[GENERIC]["audience"]}, {"audience": bv.PAGE})
    assert page["voice"] == bv.HouseVoice().model_dump(mode="json") and page["wishes"] == page["not_followed"] == []
    how = {b: drafts[b]["voice"]["voice"] for b in (WARM, EXACT)}
    assert (how[WARM]["manner"], how[WARM]["audience"]) == ("friendly", "parents")
    assert (how[EXACT]["manner"], how[EXACT]["audience"]) == ("formal", "teachers")
    for a, b in combinations(THREE, 2):
        assert not set(_framing(drafts[a])) & set(_framing(drafts[b])), (a, b)  # no line around the facts is shared
    assert "for parents" in _framing(drafts[WARM])[0] and "for teachers" in _framing(drafts[EXACT])[0]
    for d in drafts.values():  # each waits for its own approval, and nothing went out
        assert d["run"]["approval"]["status"] == "WAITING" and d["run"]["published"] is False


def test_t002_the_facts_of_the_niche_are_shared_with_their_source_and_own_facts_are_not(c, world, drafts, db, settings):
    said = {b: {k["item_id"]: k["text"] for k in drafts[b]["note"]["key_points"]} for b in THREE}
    niche = {f"kn:client:{i}": content for i, (_, content) in zip(world, NOTES, strict=True)}
    both = set.intersection(*(set(s) for s in said.values())) & set(niche)
    assert both, said  # at least one note of the niche stands in all three
    for b in THREE:
        for ref in both:
            assert said[b][ref].rstrip(".").lower() in niche[ref].lower() and said[b][ref] == said[GENERIC][ref]  # the same fact in every voice
            used = [r for r in drafts[b]["refs"] if r["item_ref"] == ref]
            assert {r["level"] for r in used} == {"client"} and "cited" in {r["usage"] for r in used}, used
            with db.scoped(T, b) as conn:  # and the reference leads back to the note, its source and its approval
                assert tuple(conn.execute(text("SELECT source_label, review_state FROM client_intelligence_items WHERE item_id=CAST(:i AS uuid)"),
                                          {"i": used[0]["item_id"]}).one()) == ("synthetic niche notes", "approved")
        for other in set(OWN) - {b}:
            blob = json.dumps([drafts[b]["ex"], drafts[b]["run"], drafts[b]["refs"]], default=str, ensure_ascii=False)
            assert not [x for x in (*OWN[other], *(SAID[other][k] for k in ("tone", "audience") if k in SAID[other]), other) if x in blob], (b, other)
    for b, own in OWN.items():
        assert own[1].rstrip(".") in json.dumps(drafts[b]["note"], ensure_ascii=False)
    # the same niche without a grant: the notes stay closed
    who = Principal(actor_id="reader", roles=frozenset({"brand_editor"}), human=True, scope=Scope(tenant_id=T, brand_id=OUTSIDE, property_id=None))
    assert KnowledgeComposer(db, settings).compose(who, T, OUTSIDE, TOPIC, levels=("client",))["items"] == []


def test_t002_goals_identity_and_the_way_out_belong_to_one_property(c, world, drafts, db):
    now = {b: prop(c, b) for b in THREE}
    for b in THREE:
        assert (now[b]["kind"], now[b]["goals"]) == ("generic" if b == GENERIC else "branded", GOALS[b])
        assert {k: v for k, v in now[b]["identity"].items() if v} == IDENTITY[b]
        with db.scoped(T) as conn:
            closed = {place for place in PLACE.values() if D.unregistered(conn, T, b, [place], f"{b}-main")}
        assert closed == set(PLACE.values()) - {PLACE.get(b)}, b  # only its own page; the generic one sends nobody anywhere
    # a call to action is ready where an approved address exists, and nowhere else
    ready = {}
    for b in THREE:
        change(c, b, "PUT", "/switches", switches={"content": False, "research": False}, reason="agreed")
        change(c, b, "POST", "/status", step="pause", reason="agreed")
        change(c, b, "PUT", "/switches", switches={"cta": True}, reason="agreed")
        checks = ok(c.get(f"{CL}/properties/{b}-main/dry-run", headers=h("admin")))["checks"]
        ready[b] = {x["key"]: x["ok"] for x in checks}["cta"]
    assert ready == {GENERIC: False, WARM: True, EXACT: True}
    assert [prop(c, b)["goals"] for b in THREE] == [GOALS[b] for b in THREE]


def _far(a: str, b: str) -> float:
    """Distance of two colours in the RGB cube, 0 (the same) to 1 (black and white)."""
    x, y = (tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for v in (a, b))
    return (sum((m - n) ** 2 for m, n in zip(x, y, strict=True)) / (3 * 255 ** 2)) ** 0.5


@pytest.fixture(scope="module")
def looks(c, world) -> dict[str, StructuredCreativeBrief]:
    """The same finished words as a graphic of each brand, and a second piece of one of them ("again")."""
    out = {}
    for name, b, seed in (*((b, b, "t002") for b in THREE), ("again", WARM, "t002-again")):
        r = ok(c.post("/sandbox/v1/creative/lab/briefs", headers=h(f"{b}:author"), json={
            "seed": seed, "use_dna": False, "use_research": False, "items": [{
                "topic": TOPIC, "format_key": "educational_graphic", "platform": "youtube", "category": "general", "copy_override": WORDS}]}))
        out[name] = StructuredCreativeBrief.model_validate(r["briefs"][0])
    return out


def test_t002_the_same_words_get_each_brands_own_colours(looks):
    colours = {b: x.visual.palette.model_dump() for b, x in looks.items()}
    for a, b in combinations(THREE, 2):
        assert _far(colours[a]["primary"], colours[b]["primary"]) >= 0.1, (a, b, colours)
    assert colours["again"]["primary"] == colours[WARM]["primary"]  # its next piece keeps them
    for b in (WARM, EXACT):  # the brand's own colour, not one near to it
        assert colours[b]["primary"] == SAID[b]["color_primary"], colours[b]
        assert palette.contrast(colours[b]["ink"], colours[b]["background"]) >= 4.5


def _hues(png: bytes) -> dict[int, float]:
    """Which colours a page really shows: the share of each hue (steps of 10 degrees) among its coloured points."""
    from PIL import Image

    out: dict[int, int] = {}
    for x in Image.open(io.BytesIO(png)).convert("RGB").resize((216, 270)).get_flattened_data():
        if max(x) - min(x) >= 48:  # white, black, grey and a faint tint are no colour of a brand
            k = int(colorsys.rgb_to_hsv(*(v / 255 for v in x))[0] * 36) % 36
            out[k] = out.get(k, 0) + 1
    n = sum(out.values())
    assert n >= 0.02 * 216 * 270, "a page of a brand shows its colours"
    return {k: v / n for k, v in out.items()}


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
@pytest.mark.parametrize("dark", [False, True])
def test_t002_the_finished_graphics_can_be_told_apart(looks, tmp_path, dark):
    pages = []
    for b, brief in looks.items():
        fr = P.frame_for(brief, "4:5")
        plain, _, _ = P.page_spec(brief, brief.units[0], "4:5", fr)
        s = ST.direct(plain, brief, brief.units[0], points=list(WORDS["points"]), composition="panel", dark=dark)
        pages.append(R.Page(id=b.rpartition("-")[2], html=H.page_html(s), width=fr[0], height=fr[1], shots=P._shots_static()))
    res = R.render_pages(pages, tmp_path)  # one composition and one kind of ground for all: the brand is what changes
    words = {k: [(e["id"], e["text"]) for e in r.metrics["elements"] if e.get("text")] for k, r in res.items()}
    assert len({json.dumps(w) for w in words.values()}) == 1  # the same words
    seen = {k: _hues(r.png("full")) for k, r in res.items()}
    far = {(a, b): round(sum(abs(seen[a].get(k, 0) - seen[b].get(k, 0)) for k in range(36)) / 2, 2) for a, b in combinations(seen, 2)}
    same = far.pop(("warm", "again"))
    assert min(far.values()) >= 0.6 and same <= 0.1, (far, same)  # 0: the same colours, 1: none in common
