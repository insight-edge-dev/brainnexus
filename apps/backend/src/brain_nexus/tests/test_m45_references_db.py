"""Creative references through the application (Mission 45, journey D): a stored file becomes a reference, is described and
decided on, and only then steers the next brief of its own brand. Synthetic pictures, throwaway database, no provider."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.contracts import utc_now_ms
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m41_lc_api import _wire
from brain_nexus.tests.test_m45_logo import picture
from brain_nexus.tests.test_m45_references import _png

B1, B2, B3 = "brand-m45ref", "brand-m45ref-two", "brand-m45ref-other"
URL = "/sandbox/v1/creative/references"


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("ref-media")))
    who = {}
    for t, b in ((T1, B1), (T1, B2), (T2, B3)):
        who[b] = inprocess.principals(t, b, f"{b}-std", b[-9:])
        for tok in (who[b].author.token, who[b].operator.token):  # people of the whole brand; the synthetic approver is a program
            who[b].table[tok] |= {"human": True, "property_id": None}
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"{b}-std")
    admin = secrets.token_urlsafe(32)  # the client's administrator, for all its brands
    table = {k: v for p in who.values() for k, v in p.table.items()} | {
        admin: {"actor_id": "m45ref-admin", "roles": ["tenant_admin"], "tenant_id": T1, "brand_id": None, "property_id": None, "human": True}}
    with inprocess.build_client(settings, db, table) as c:
        yield {"c": c, "who": who, "admin": admin}
    mp.undo()


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def _store(env, b, png):
    r = env["c"].post("/sandbox/v1/creative/assets", params={"brand_id": b, "label": "synthetic reference"}, content=png, headers=_h(env["who"][b].author.token))
    assert r.status_code == 201, r.text
    return r.json()["sha256"]


def _add(env, b, sha, **kw):
    return env["c"].post(URL, headers=_h(env["who"][b].author.token), json={"brand_id": b, "kind": "carousel", "title": "A set we liked", "rights": "own", "asset_sha256": sha, **kw})


def _brief(env, b, seed, **kw):
    r = env["c"].post("/sandbox/v1/creative/lab/briefs", headers=_h(env["who"][b].author.token), json={
        "brand_id": b, "seed": seed, "items": [{"topic": "Risk per trade", "format_key": "carousel", "platform": "whatsapp", "category": "finance"}], **kw})
    assert r.status_code == 200, r.text
    return r.json()["briefs"][0]


def test_a_reference_is_measured_described_decided_and_then_used(env):
    c, tok = env["c"], env["who"][B1]
    before = _brief(env, B1, "ref-before")
    assert before["guide"] is None
    sha = _store(env, B1, _png(ground="#101826", boxes=[((100, 100, 700, 200), "#FFFFFF")]))
    r = _add(env, B1, sha)
    assert r.status_code == 201, r.text
    ref = r.json()
    parts = {x["part"]: x for x in ref["characteristics"]}
    assert parts["light"] == {"part": "light", "value": "dark", "origin": "measured"} and parts["typography"]["origin"] == "unknown"
    assert _wire(ref) == []  # the console refuses every other form of a time
    assert (ref["verdict"], ref["guides"], ref["guides_not_because"]) == ("pending", False, "waits for a decision")
    assert _brief(env, B1, "ref-pending")["guide"] is None  # not decided: it changes nothing
    rid = ref["reference_id"]
    r = c.post(f"{URL}/{rid}/characteristics", headers=_h(tok.author.token), json={"recorded": {"typography": "bold_sans", "density": "low"}})
    assert r.status_code == 200 and {x["part"]: x["origin"] for x in r.json()["characteristics"]}["density"] == "recorded"
    r = c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "approved", "reason": "calm and easy to read"})
    assert r.status_code == 200 and r.json()["guides"] and [e["event"] for e in r.json()["history"]] == ["added", "described", "approved"]
    led = _brief(env, B1, "ref-after")
    assert (led["guide"]["light"], led["guide"]["density"], led["guide"]["refs"]) == ("dark", "low", [rid])
    assert led["visual"]["palette"]["scheme"] in ("brand_dark", "ink_contrast")
    listed = c.get(URL, params={"brand_id": B1}, headers=_h(tok.author.token)).json()
    assert next(x for x in listed["items"] if x["reference_id"] == rid)["used_in_briefs"] == 1
    assert next(g for g in listed["guides"] if g["format_kind"] == "carousel")["guide"]["refs"] == [rid] and listed["may_add"] and listed["may_upload"] and not listed["may_decide"]
    assert listed["storing"]["may_decide"] and listed["storing"]["roles"] == ["publisher", "brand_editor"]
    # the first piece stays what it was, also when it is asked for again; without references a brief is made as before
    assert _brief(env, B1, "ref-before")["brief_sha256"] == before["brief_sha256"]
    assert _brief(env, B1, "ref-off", use_references=False)["guide"] is None
    # an archived reference guides nothing new, and the piece it guided can still be asked for again
    assert c.post(f"{URL}/{rid}/archive", headers=_h(tok.author.token), json={}).status_code == 200
    assert _brief(env, B1, "ref-archived")["guide"] is None and _brief(env, B1, "ref-after")["brief_sha256"] == led["brief_sha256"]
    r = c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "rejected", "reason": "too late"})
    assert r.status_code == 409 and r.json()["error_code"] == "REFERENCE_ARCHIVED"


def test_an_administrator_stores_no_file_and_is_told_who_can(env):
    """The role table: files are stored by editors and publishers. An administrator gives those roles, adds colours and the logo."""
    c = env["c"]
    h = _h(env["admin"])
    r = c.post("/sandbox/v1/creative/assets", params={"brand_id": B1, "label": "synthetic"}, content=_png(ground="#101826", boxes=[]), headers=h)
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    got = c.get(URL, params={"brand_id": B1}, headers=h).json()
    assert got["may_add"] and not got["may_upload"]
    assert (got["storing"]["may_decide"], got["storing"]["roles"]) == (False, ["publisher", "brand_editor"]) and got["storing"]["people"] == 0
    r = c.post(URL, headers=h, json={"brand_id": B1, "kind": "palette", "title": "House colours", "rights": "own", "primary_colour": "#17385B"})
    assert r.status_code == 201, r.text
    assert c.post(f"{URL}/{r.json()['reference_id']}/archive", headers=h, json={"brand_id": B1}).status_code == 200


def test_a_change_of_the_description_needs_a_new_decision(env):
    c, tok = env["c"], env["who"][B1]
    rid = _add(env, B1, _store(env, B1, _png(ground="#FAFAFA", boxes=[((90, 90, 300, 300), "#204080")]))).json()["reference_id"]
    c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "approved", "reason": "bright and open"})
    r = c.post(f"{URL}/{rid}/characteristics", headers=_h(tok.author.token), json={"recorded": {"light": "dark"}})
    assert r.json()["verdict"] == "pending" and not r.json()["guides"]
    r = c.post(f"{URL}/{rid}/characteristics", headers=_h(tok.author.token), json={"recorded": {"light": "purple"}})
    assert r.status_code == 422 and r.json()["error_code"] == "CHARACTERISTIC_NOT_KNOWN"


def test_rights_are_stated_and_run_out(env):
    c, tok = env["c"], env["who"][B2]
    sha = _store(env, B2, _png(ground="#142033"))
    assert _add(env, B2, sha, rights="licensed").status_code == 422  # which licence?
    past = (utc_now_ms().date() - timedelta(days=1)).isoformat()
    rid = _add(env, B2, sha, rights="licensed", rights_note="licence 12, posts only", expires_on=past).json()["reference_id"]
    r = c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "approved", "reason": "good light"})
    assert not r.json()["guides"] and "run out" in r.json()["guides_not_because"]
    assert _brief(env, B2, "ref-expired")["guide"] is None
    assert _add(env, B2, sha, rights="own").json()["error_code"] == "REFERENCE_EXISTS"


def test_who_may_do_what(env):
    c, tok = env["c"], env["who"][B2]
    rid = _add(env, B2, None, kind="palette", primary_colour="#5b2a86", accent_colour="#f2b705").json()["reference_id"]
    say = {"verdict": "approved", "reason": "our own colours"}
    assert c.post(f"{URL}/{rid}/decision", headers=_h(tok.author.token), json=say).status_code == 403  # no approver
    r = c.post(f"{URL}/{rid}/decision", headers=_h(tok.approver.token), json=say)
    assert r.status_code == 403 and r.json()["error_code"] == "HUMAN_REQUIRED"  # a program never decides
    assert c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json=say).status_code == 200
    led = _brief(env, B2, "ref-colours")
    assert led["visual"]["palette"]["source_palette"]["primary"] == "#5B2A86" and led["guide"]["accent"] == "#F2B705"
    assert _add(env, B2, None).status_code == 422  # a carousel without a file


def test_no_brand_and_no_client_sees_or_uses_the_references_of_another(env):
    c = env["c"]
    sha = _store(env, B1, _png(ground="#0A0A14", boxes=[((10, 10, 400, 400), "#C04020")]))
    rid = _add(env, B1, sha).json()["reference_id"]
    c.post(f"{URL}/{rid}/decision", headers=_h(env["who"][B1].operator.token), json={"verdict": "approved", "reason": "deep and quiet"})
    for other in (B2, B3):
        tok = env["who"][other]
        assert rid not in c.get(URL, headers=_h(tok.author.token)).text
        assert c.get(f"{URL}/{rid}", headers=_h(tok.author.token)).status_code == 404
        assert c.post(f"{URL}/{rid}/archive", headers=_h(tok.author.token), json={}).status_code == 404
        assert _add(env, other, sha).status_code == 404  # its file is not theirs either
        assert c.get(URL, params={"brand_id": B1}, headers=_h(tok.author.token)).status_code == 403
    assert _brief(env, B3, "ref-foreign")["guide"] is None


def test_the_database_keeps_the_history(env, db, admin_engine):
    with db.scoped(T1, B1) as conn:
        rid = conn.execute(text("SELECT reference_id FROM creative_references LIMIT 1")).scalar()
    assert isinstance(rid, uuid.UUID)
    for sql in ("DELETE FROM creative_references", "DELETE FROM creative_reference_events", "UPDATE creative_reference_events SET actor='x'",
                "UPDATE creative_references SET title='another'"):
        with pytest.raises(DBAPIError), db.scoped(T1, B1) as conn:
            conn.execute(text(sql))
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname IN ('creative_references', 'creative_reference_events')")).scalar()


# ---- the brand's logo ----------------------------------------------------------------------------------------------
def _logo(env, b, data, who="author", **kw):
    return env["c"].post(f"{URL}/logo", headers={**_h(getattr(env["who"][b], who).token), "content-type": "application/octet-stream"}, content=data,
                         params={"brand_id": b, "rights": "own", "rights_confirmed": True, **kw})


def _today(db, b, t=T1):
    from brain_nexus.media.creative.references import logo_for

    return [(x["variant"], x["reference_id"]) for x in logo_for(db, t, b, utc_now_ms().date())]


def test_a_logo_is_cleaned_waits_for_approval_and_replaces_the_one_before(env, db):
    c, tok = env["c"], env["who"][B1]
    r = _logo(env, B1, picture())
    assert r.status_code == 201, r.text
    first = r.json()
    m = first["measured"]["logo"]
    assert (first["kind"], first["variant"], first["mime_type"], first["verdict"]) == ("logo", "any", "image/png", "pending")
    assert m["transparent"] and m["reads_on"] == {"dark": False, "light": True} and first["primary_colour"] == "#17385B"
    assert _today(db, B1) == []  # nobody approved it: the written name stays
    assert c.get(f"/sandbox/v1/creative/assets/{first['asset_sha256']}/preview", params={"brand_id": B1}, headers=_h(tok.author.token)).status_code == 200
    say = {"verdict": "approved", "reason": "our logo"}
    assert c.post(f"{URL}/{first['reference_id']}/decision", headers=_h(tok.author.token), json=say).status_code == 403
    assert c.post(f"{URL}/{first['reference_id']}/decision", headers=_h(tok.operator.token), json=say).status_code == 200
    white = _logo(env, B1, picture(ink="#FFFFFF"), variant="on_dark").json()
    c.post(f"{URL}/{white['reference_id']}/decision", headers=_h(tok.operator.token), json=say)
    assert sorted(_today(db, B1)) == sorted([("any", first["reference_id"]), ("on_dark", white["reference_id"])])
    new = _logo(env, B1, picture(ink="#204060")).json()
    assert c.post(f"{URL}/{new['reference_id']}/decision", headers=_h(tok.operator.token), json=say).json()["guides"]
    assert sorted(_today(db, B1)) == sorted([("any", new["reference_id"]), ("on_dark", white["reference_id"])])  # one per ground
    old = c.get(f"{URL}/{first['reference_id']}", headers=_h(tok.author.token)).json()
    assert old["archived"] and [e["event"] for e in old["history"]] == ["added", "approved", "archived"]
    assert _today(db, B2) == [] and _today(db, B3, T2) == []


def test_a_logo_needs_a_person_their_word_on_the_rights_and_a_usable_file(env, db):
    tok = env["who"][B2]
    assert _logo(env, B2, picture(), rights_confirmed=False).json()["error_code"] == "RIGHTS_NOT_CONFIRMED"
    assert _logo(env, B2, picture(), rights="licensed").json()["error_code"] == "RIGHTS_NOT_CONFIRMED"  # which licence?
    assert _logo(env, B2, picture(), rights="public_example").status_code == 422
    assert _logo(env, B2, picture(), who="approver").status_code == 403  # a program
    assert _logo(env, B2, b"GIF89a").json()["error_code"] == "LOGO_NOT_READABLE"
    assert _logo(env, B2, b"0" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert _logo(env, B2, b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><text>N</text></svg>').json()["error_code"] == "LOGO_HAS_TEXT"
    assert env["c"].post(f"{URL}/logo", params={"brand_id": B1, "rights": "own", "rights_confirmed": True}, content=picture(), headers=_h(tok.author.token)).status_code == 403
    r = _add(env, B2, _store(env, B2, picture()), kind="logo")
    assert r.status_code == 422 and r.json()["error_code"] == "LOGO_HAS_ITS_OWN_UPLOAD"  # not cleaned, not measured
    past = (utc_now_ms().date() - timedelta(days=1)).isoformat()
    rid = _logo(env, B2, picture(ink="#602040"), rights="licensed", rights_note="licence 7", expires_on=past).json()["reference_id"]
    env["c"].post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "approved", "reason": "our logo"})
    assert _today(db, B2) == []  # the licence has run out
    assert [x for x in env["c"].get(URL, headers=_h(tok.author.token)).json()["items"] if x["kind"] == "logo"]


def test_a_piece_is_made_with_the_approved_logo(env, monkeypatch):
    from brain_nexus.media.creative import produce as P

    c, tok, seen = env["c"], env["who"][B3], []
    rid = _logo(env, B3, picture(ink="#0B5D3B")).json()["reference_id"]
    c.post(f"{URL}/{rid}/decision", headers=_h(tok.operator.token), json={"verdict": "approved", "reason": "our logo"})

    def stop(ctx, brief, **kw):
        seen.append(kw["brand_logo"])
        raise P.CreativeProductionError("RENDERER_UNAVAILABLE", "not drawn in this test")
    monkeypatch.setattr(P, "dispatch", stop)
    brief = _brief(env, B3, "logo-piece")
    r = c.post("/sandbox/v1/creative/lab/productions", headers=_h(tok.author.token), json={"brand_id": B3, "brief_id": brief["brief_id"]})
    assert r.status_code == 503, r.text
    assert [(x["reference_id"], x["variant"], x["ground"]) for x in seen[0]] == [(rid, "any", "")]
