"""Mission 45 (owner's addendum, part 16): what people say about a version, tied to how it was made (throwaway database)."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import content_feedback as F
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

MADE = {"kind": "real", "template": "script.main@3", "template_sha256": "a" * 64, "prompt_sha256": "b" * 64, "provider_id": "openai", "model_id": "model-x",
        "prompt_version": {"version_id": "v-7"}}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    S.wipe(admin_engine)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


def piece(engine, title="Weekly review", **kw):
    p = S.finished(engine, title, **kw)
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{stages}', (SELECT jsonb_agg(CASE WHEN s->>'key' = 'script_generation' THEN"
                       " s || jsonb_build_object('provenance', CAST(:m AS jsonb)) ELSE s END) FROM jsonb_array_elements(result->'stages') s)) WHERE"
                       " execution_id = :e AND result->'stages' @> '[{\"provenance\": {\"kind\": \"real\"}}]'"), {"m": json.dumps(MADE), "e": p["run"]})
    return p


def give(c, who, p, sha=None, *, code=200, error=None, **kw):
    v = S.call(c, "maker", f"content/items/{p['id']}/feedback")
    return S.call(c, who, f"content/items/{p['id']}/feedback", {"version": 1, "piece_sha256": sha or v["piece_sha256"], **kw}, code=code, error=error)


def test_feedback_keeps_how_the_version_was_made_and_changes_nothing(c, db, admin_engine):
    p = piece(admin_engine)
    before = S.call(c, "maker", f"content/items/{p['id']}")["actions"]
    v = give(c, "editor", p, scores={"overall": 4, "facts": 2}, verdict="do_not_use", correct_part="words", correct_wrong="three percent", correct_right="two percent",
             wish="Say why first.", example="bad", example_why="The number is wrong.")
    (e,) = v["entries"]
    (m,) = [x for x in e["made_by"] if x["instruction"]]
    assert (m["instruction"], m["prompt_version"], m["provider"], m["model"], m["agent"]) == ("script.main@3", "v-7", "openai", "model-x", "A15")
    assert e["sources"] and e["run_id"] == str(p["run"]) and e["content_version"] == 1 and not e["practice"]
    assert {a["key"]: a["mean"] for a in v["averages"] if a["ratings"]} == {"overall": 4.0, "facts": 2.0}
    assert not any(a["enough"] for a in v["averages"])
    assert S.call(c, "maker", f"content/items/{p['id']}")["actions"] == before
    with db.scoped(T1, S.A) as conn:
        s = next(x for x in F.signals(conn, T1, S.A) if x["kind"] == "feedback")
        assert s["correct_right"] == "two percent" and s["made_by"][0] and conn.execute(text("SELECT count(*) FROM learning_proposals")).scalar() == 0


def test_one_person_counts_once_and_practice_counts_nowhere(c, admin_engine):
    p, sample = piece(admin_engine), piece(admin_engine, "Sample", real=False)
    give(c, "editor", p, scores={"overall": 1})
    give(c, "editor", p, scores={"overall": 5})
    give(c, "maker", p, scores={"overall": 3})
    give(c, "maker", sample, scores={"overall": 1}, wish="Only a test.")
    d = S.call(c, "maker", "quality/feedback", brand_id=S.A)
    overall = next(a for a in d["averages"] if a["key"] == "overall")
    assert (overall["mean"], overall["ratings"]) == (4.0, 2) and d["entries"] == 3 and d["practice"] == 1 and not d["wishes"]
    assert [(x["instruction"], x["overall"], x["enough"]) for x in d["by_instruction"]] == [("v-7", 4.0, False)]


def test_every_judgement_of_a_piece_stands_on_the_page_of_all_feedback(c, admin_engine):
    p = piece(admin_engine)
    give(c, "editor", p, scores={"overall": 2, "facts": 4}, verdict="do_not_use", wish="Say why first.", example="bad", example_why="The number is wrong.")
    d = S.call(c, "editor", "training-center/feedback", brand_id=S.A)
    got = {x["kind"]: (x["said"], x["led_to"]["state"], x["yours"], x["ref"]) for x in d["items"] if x["ref"] == p["id"]}
    assert got["rating"] == ("3.0 of 5 on average, 2 questions; would not use it", "counted", True, p["id"])
    assert got["wish"][0] == "Say why first." and got["example"][1] == "closed"
    assert not any(x["yours"] for x in S.call(c, "maker", "training-center/feedback", brand_id=S.A)["items"] if x["ref"] == p["id"])


def test_decisions_of_people_are_in_the_same_list(c, db, admin_engine):
    p = piece(admin_engine)
    S.approve(c, "approver", p, note="Clear and calm.")
    v = S.call(c, "maker", f"content/items/{p['id']}/feedback")
    assert [(x["decision"], x["note"]) for x in v["decisions"]] == [("approve", "Clear and calm.")]
    with db.scoped(T1, S.A) as conn:
        assert [x["kind"] for x in F.signals(conn, T1, S.A)] == ["approval"]


def test_what_is_refused(c, admin_engine):
    p = piece(admin_engine)
    give(c, "maker", p, code=422, error="NOTHING_SAID")
    give(c, "maker", p, scores={"overall": 6}, code=422, error="VALIDATION_FAILED")
    give(c, "maker", p, scores={"beauty": 3}, code=422, error="VALIDATION_FAILED")
    give(c, "maker", p, correct_part="title", code=422, error="CORRECTION_INCOMPLETE")
    give(c, "maker", p, example="good", code=422, error="EXAMPLE_WITHOUT_REASON")
    give(c, "maker", p, sha="0" * 64, scores={"overall": 3}, code=409, error="CONTENT_CHANGED")
    for who in ("viewer", "bot", "padmin"):
        give(c, who, p, scores={"overall": 3}, code=403)
    for who in ("neighbour", "stranger"):
        give(c, who, p, scores={"overall": 3}, code=404)
    give(c, "maker", p, scores={"overall": 3})
    for change in ("DELETE FROM content_feedback", "UPDATE content_feedback SET wish = 'other words'"):  # what somebody said stays
        with pytest.raises(DBAPIError), admin_engine.begin() as x:
            x.execute(text(change))
