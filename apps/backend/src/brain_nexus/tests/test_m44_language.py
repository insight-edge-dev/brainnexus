"""Mission 44: a production run is made in the language it was asked for, or it holds and says why (throwaway DB, mock).

The Hindi sentences are synthetic test knowledge. Nothing is translated: the run arranges the approved Hindi words."""

from __future__ import annotations

import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.compliance import content_policy, split_sentences
from brain_nexus.agents.central_brain.intent import classify
from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.memory.brand_memory import BrandMemory, about, similarity
from brain_nexus.publishing.calendar import topic_key
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation.execution import run_create

B, P = "brand-m44l", "prop-m44l"
RUNS = "/sandbox/v1/production/runs"
TOPIC = "रोज़ की बचत की आदत"
HINDI = [("बचत की शुरुआत", "हर महीने की आमदनी से पहले बचत अलग रखें।"),
         ("छोटी रकम", "छोटी रकम से शुरू की गई बचत भी आदत बना देती है।"),
         ("खर्च लिखना", "रोज़ का खर्च लिखने से बचत के मौके दिखते हैं।"),
         ("लक्ष्य", "बचत का एक साफ लक्ष्य रखें और हर महीने उसे देखें।"),
         ("अलग खाता", "बचत के लिए अलग खाता रखने से पैसा जल्दी खर्च नहीं होता।")]
TOK = {k: secrets.token_urlsafe(32) for k in ("author", "asker")}
TABLE = {TOK[k]: {"actor_id": f"m44l-{k}", "roles": r, "tenant_id": T1, "brand_id": B, "property_id": None, "human": True}
         for k, r in (("author", ["publisher", "brand_editor"]), ("asker", ["sandbox_approver"]))}


def h(who="author") -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m44l-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def api(db, settings, tmp_path_factory):
    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m44l")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media",
                 "BN_PROVIDER_CONFIG": root / "absent.json", "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        mp.setenv(k, str(v))
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    ed = Principal(actor_id="m44l-ed", roles=frozenset({"brand_editor"}), human=True,
                   scope=Scope(tenant_id=T1, brand_id=B, property_id=None))
    for title, content in HINDI:
        BrandMemory(db).add_knowledge(ed, B, kind="knowledge", title=title, content=content,
                                      source_ref="synthetic:m44-language-test", tags=["hindi"])
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()


def start(api, pipeline: str, **body) -> dict:
    r = api.post(RUNS, headers=h(), json={"brand_id": B, "property_id": P, "pipeline": pipeline, **body})
    assert r.status_code == 202, r.text
    return r.json()


def stage(run: dict, key: str) -> dict:
    return next(s for s in run["stages"] if s["key"] == key)


def generated(db, run: dict) -> dict:
    eid = stage(run, "agent_delegation")["evidence"]["execution_id"]
    with db.scoped(T1, B) as conn:
        return dict(conn.execute(text("SELECT * FROM brain_executions WHERE execution_id::text=:e"), {"e": eid}).mappings().one())


# ---- pure ---------------------------------------------------------------------------------------------------------
def test_languages_and_scripts():
    assert [wording.of_tag(x) for x in (None, "", "en", "en-IN", "hi", "hi-IN", "HI-Deva")] == [
        None, None, "en", "en", "hi", "hi", "hi"]
    for x in ("hi-Latn", "fr", "mr-IN"):
        with pytest.raises(ValueError):
            wording.of_tag(x)
    assert wording.matches("SIP क्या है और यह कैसे काम करता है", "hi") and not wording.matches("Save this", "hi")
    assert wording.matches("Savings habits", "en") and not wording.matches(TOPIC, "en") and wording.matches("12%", "hi")
    assert wording.line("Recap", "सारांश") == "Recap"  # no language asked for: exactly as before
    fixed = {"text": "Educational only.", "support": ["policy.educational_only"]}
    assert wording.problems([fixed, {"text": HINDI[0][1]}], "hi") == []
    assert wording.problems([{"text": "Save this note."}], "hi") == ["Save this note."]


def test_hindi_text_is_split_compared_classified_and_checked_like_english():
    assert split_sentences("पहला वाक्य। दूसरा वाक्य।") == ["पहला वाक्य।", "दूसरा वाक्य।"]
    assert similarity(HINDI[0][1], HINDI[0][1]) == 1.0 and similarity(HINDI[0][1], "कुछ और बात") < 0.5
    assert topic_key("SIP बचत") != topic_key("SIP जोखिम")
    rows = [{"title": t, "content": c, "tags": []} for t, c in HINDI] + [{"title": "मौसम", "content": "आज बारिश है।"}]
    assert len(about(rows, TOPIC)) == len(HINDI)
    fin = classify("Topic: म्यूचुअल फंड\n\nCreate educational content explaining it", topic_hint="म्यूचुअल फंड")
    assert fin.domain.startswith("finance.") and fin.risk.value == "REGULATED"
    assert classify("Create educational content: गारंटी के साथ पैसा दोगुना").risk.value == "PROHIBITED"
    assert "BLOCK" in [f.severity for f in content_policy("निवेश पर गारंटी वाला रिटर्न।", financial=True, max_chars=1000)]


def test_an_automation_hands_its_language_to_the_run_and_never_falls_back():
    def plan(**kw):
        d = D.template_definition("whatsapp_educational", **kw)
        return D.compile_plan(d, D.validate(d))

    assert run_create(plan(language="hi-IN"), brand_id=B, property_id=P).language == "hi"
    assert run_create(plan(), brand_id=B, property_id=P).language == "en"
    with pytest.raises(ValueError, match="cannot be produced"):
        run_create(plan(language="hi-Latn"), brand_id=B, property_id=P)
    assert ProductionRunCreate(brand_id=B, pipeline="whatsapp").language is None


# ---- runs -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("pipeline", ["whatsapp", "static", "shorts"])
def test_a_hindi_run_is_hindi_in_every_text(api, db, pipeline):
    topic = {"whatsapp": TOPIC, "static": "बचत का आसान तरीका", "shorts": "हर महीने की बचत"}[pipeline]
    run = start(api, pipeline, language="hi", topic=topic)
    why = [(s["key"], s["status"], s["reason"]) for s in run["stages"] if s["status"] not in ("PASS", "NOT_APPLICABLE")]
    assert run["language"] == "hi" and stage(run, "script_generation")["status"] == "PASS", why
    ex = generated(db, run)
    assert ex["objective"]["language"] == "hi" and wording.matches(ex["result"]["title"], "hi")
    said = [x for s in ex["steps"] for k in ("sentences", "beats", "cues", "slides", "ideas")
            for x in (s.get("output") or {}).get(k) or [] if isinstance(x, dict)]
    assert said
    for x in said:
        if any(str(r).startswith("policy.") or r == "template:disclosure" for r in x.get("support") or []):
            continue
        for k in ("text", "headline", "body", "alt_text", "title"):
            assert wording.matches(x.get(k) or "", "hi"), (k, x)
    if pipeline == "whatsapp":  # the approved words themselves
        assert HINDI[0][1] in ex["result"]["payload"]
    assert "Save this" not in str(ex["result"]) and "Quick lesson" not in str(ex["result"])
    held = stage(run, "video_composition")  # the plain cards have no Devanagari letters: no empty boxes
    assert held["status"] == "HELD" and held["reason"].startswith("HINDI_LAYOUT_UNAVAILABLE"), why
    if pipeline == "shorts":
        assert stage(run, "voiceover")["status"] == "PASS", why


def test_without_hindi_words_the_run_holds_before_anything_is_planned(api, db):
    count = "SELECT count(*) FROM content_calendar_entries WHERE brand_id=:b"
    with db.scoped(T1, B) as conn:
        before = conn.execute(text(count), {"b": B}).scalar_one()
    for topic, why in (("Saving habits for families", "not written in Hindi"), ("समुद्र में मछली पकड़ना", "no approved Hindi")):
        run = start(api, "whatsapp", language="hi", topic=topic)
        s = stage(run, "agent_delegation")
        assert s["status"] == "HELD" and s["reason"].startswith("WORDING_MISSING") and why in s["reason"], s
        assert run["run_status"] == "COMPLETED_WITH_HOLDS" and stage(run, "script_generation")["status"] == "BLOCKED"
    run = start(api, "whatsapp", language="en", topic=TOPIC)
    assert "not written in English" in stage(run, "agent_delegation")["reason"]
    with db.scoped(T1, B) as conn:
        assert conn.execute(text(count), {"b": B}).scalar_one() == before


def test_text_in_the_wrong_language_is_withdrawn(api, db, monkeypatch):
    monkeypatch.setattr(wording, "hindi", lambda: False)  # the templates answer in English although Hindi was asked for
    run = start(api, "whatsapp", language="hi", topic="अलग खाता और बचत")
    s = stage(run, "script_generation")
    assert s["status"] == "HELD" and s["reason"].startswith("LANGUAGE_NOT_HONOURED"), s
    assert stage(run, "approval")["status"] == "HELD" and run["run_status"] == "COMPLETED_WITH_HOLDS"
    ex = generated(db, run)
    with db.scoped(T1, B) as conn:
        assert conn.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"), {"a": ex["approval_id"]}
                            ).scalar_one() == "REVOKED"
        assert conn.execute(text("SELECT status FROM content_calendar_entries WHERE content_execution_id=:e"),
                            {"e": ex["execution_id"]}).scalar_one() == "CANCELLED"


def test_an_english_run_uses_no_hindi_knowledge(api, db):
    run = start(api, "whatsapp", language="en", topic="Risk management basics for forex beginners")
    assert stage(run, "video_composition")["status"] == "PASS"
    ex = generated(db, run)
    assert wording.share(ex["result"]["payload"]) == 0 and "Save this note" in ex["result"]["payload"]


def test_a_content_request_keeps_its_language(api):
    def ask(**kw):
        r = api.post("/sandbox/v1/content/requests", headers=h("asker"), json={"brand_id": B, "format": "whatsapp", **kw})
        assert r.status_code == 201, r.text
        return r.json()["request_id"]

    r = api.post(f"/sandbox/v1/content/requests/{ask(topic='खर्च लिखना और बचत', language='hi-IN')}/accept", headers=h())
    assert r.status_code == 200, r.text
    run = api.get(f"{RUNS}/{r.json()['content_id'].split('-', 1)[1]}", headers=h()).json()
    assert run["language"] == "hi" and stage(run, "script_generation")["status"] == "PASS"
    no = api.post(f"/sandbox/v1/content/requests/{ask(topic='Bachat ki aadat', language='hi-Latn')}/accept", headers=h())
    assert (no.status_code, no.json()["error_code"]) == (409, "REQUEST_LANGUAGE_UNSUPPORTED")
