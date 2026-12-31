"""Mission 48 (PROPOSED ADR-0089): the acceptance demonstration of the directive (7.17) over the real API, from the profile to the use in content.

Label of this evidence: SIMULATED. The websites are invented and answer from memory; the database, the rules, the API and the search are the real ones."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy import text

from brain_nexus.memory.category_knowledge import CategoryKnowledgeAdapter
from brain_nexus.tests import m48_company as C
from brain_nexus.tests import m48_web as M
from brain_nexus.tests.m48_company import reader, run

X = C.of("m48ca")
A, B, ONE, OTHER, TWO, W, c = X.A, X.B, X.ONE, X.OTHER, X.TWO, X.W, X.c

SETTINGS = {"history_from": "2018-01-01", "website": f"https://{M.OWN}/", "names": ["Harbour School"], "competitors": ["Riverbank Academy"], "topics": ["risk"],
            "regulators": ["Example Conduct Authority"], "part": "quarter", "frequency": "daily", "depth": 1}
OK = {"decision": "approve", "terms_url": f"https://{M.OWN}/terms", "terms_read": True, "permission_basis": "own_property", "ai_use": "allowed", "full_text": True, "min_delay_ms": 0}


def on_the_wire(value, path):
    """Every time in an answer has the one form that the pages accept (``isUtcTimestamp`` in contracts/validate.ts); one other form and the page refuses the whole answer."""
    todo = [value]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                assert not k.endswith(("_at", "_until")) or v is None or re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", str(v)), (path, k, v)
        todo += list(x.values()) if isinstance(x, dict) else x if isinstance(x, list) else []
    return value


def base(tenant=A, brand=ONE):
    return f"/sandbox/v1/clients/{tenant}/brands/{brand}/company-intelligence"


class Caller:
    def __init__(self, c, who, root=None):
        self.c, self.h, self.root = c, W.h(who), root or base()

    def __call__(self, method, path, code=200, key=None, **kw):
        r = self.c.request(method, self.root + path, headers={**self.h, **({"Idempotency-Key": key} if key else {})}, **kw)
        assert r.status_code == code, (method, path, r.status_code, r.text[:600])
        return on_the_wire(r.json(), path)

    def no(self, method, path, error, code=None, **kw):
        r = self.c.request(method, self.root + path, headers=self.h, **kw)
        assert r.json()["error_code"] == error and (code is None or r.status_code == code), (method, path, r.status_code, r.text[:400])


def test_the_whole_way_over_the_api(c, db, settings, capsys):
    ed, ad, see = Caller(c, f"{ONE}:editor"), Caller(c, f"{A}:admin1"), Caller(c, f"{ONE}:viewer")
    web = M.Web(M.harbour(), M.riverbank())
    assert ed("GET", "/profile")["profile"] is None and ed("GET", "/status")["profile"] is False
    ed.no("GET", "/coverage", "NO_PROFILE", 404)

    # 1, 2: the profile, from 2018 on, in quarters, looked at every day
    bad = c.put(base() + "/profile", headers=ed.h, json={"settings": {**SETTINGS, "history_from": "2999-01-01"}})
    assert bad.status_code == 422
    saved = ed("PUT", "/profile", json={"settings": {**SETTINGS, "node_id": c.node}})
    assert saved["profile"]["range"]["from"] == "2018-01-01" and saved["profile"]["range"]["moves_along"] and saved["profile"]["next_refresh_at"]
    ed.no("PUT", "/profile", "VERSION_CONFLICT", 409, json={"settings": {**SETTINGS, "node_id": c.node, "topics": ["other"]}, "expected_version": 9})

    # 3, 4: candidates with their reason; another person approves; terms and right are asked for
    sid = ed("POST", "/sources/from-profile")["source_ids"][0]
    rival = ed("POST", "/sources", 201, json={"url": f"https://{M.RIVAL}/", "kind": "website", "why": "the school next door", "category": "competitor", "competitor": "Riverbank Academy"})["source_id"]
    ed.no("POST", "/sources", "SOURCE_KNOWN", 409, json={"url": f"https://{M.RIVAL}/", "kind": "website", "category": "competitor", "competitor": "Riverbank Academy"})
    assert c.post(base() + "/sources", headers=ed.h, json={"url": "https://127.0.0.1/x", "kind": "website"}).status_code == 422
    ed.no("POST", f"/sources/{sid}/decision", "SELF_APPROVAL", 403, json=OK)
    ad.no("POST", f"/sources/{sid}/decision", "COMPLIANCE_REQUIRED", 422, json={"decision": "approve"})
    ad("POST", f"/sources/{sid}/decision", json=OK)
    ad("POST", f"/sources/{rival}/decision", json={**OK, "permission_basis": "public_api_terms"})
    listed = ed("GET", "/sources")
    assert listed["counts"] == {"approved": 2} and listed["search"]["connected"] is False and all(s["relevance_why"] for s in listed["sources"] if s["found_by"] == "person")

    # 5, 6, 7: the history in parts, stopped and gone on with, no page twice
    job = ed("POST", "/work", 202, key="history-1", json={"kind": "history"})
    assert ed("POST", "/work", 202, key="history-1", json={"kind": "history"})["duplicate"]
    r = reader(db, settings, web)
    r.work(*[w for w in r.waiting(5) if w[1] == ONE][0])
    assert ed("POST", f"/work/{job['job_id']}/change", json={"action": "pause", "reason": "we look first"})["state"] == "paused"
    assert [w for w in r.waiting(50) if w[1] == ONE] == []
    ed("POST", f"/work/{job['job_id']}/change", json={"action": "go_on", "reason": "go on"})
    run(r, A)
    done = ed("GET", "/work")["jobs"][0]
    news = [u for u in web.asked if "/news/" in u or "/press/" in u]
    assert done["state"] == "done" and len(news) == len(set(news))
    parts = ed("GET", f"/work/{job['job_id']}/parts", params={"state": "done"})["batches"]
    assert len(parts) == min(200, done["parts_total"])

    # 8, 9: every page with its days, the unknown ones said to be unknown, the copy joined
    pages = ed("GET", "/pages", params={"state": "read", "limit": 200})
    byurl = {p["url"]: p for p in pages["pages"]}
    story = byurl[f"https://{M.OWN}/news/2020/03/04/story-2020.html"]
    assert story["published_at"].startswith("2020-03-04") and story["discovered_at"] and story["collected_at"]
    assert ed("GET", "/pages", params={"undated": True})["pages"] and byurl[f"https://{M.OWN}/about.html"]["published_at"] is None
    one = ed("GET", f"/pages/{story['document_id']}")
    assert "course number 10" in one["versions"][0]["text"]

    # 10, 11, 12: statements wait; exactly the chosen ones are approved by another person; nothing is used before
    q = {"question": "when did Harbour School launch its course number 10"}
    assert ed("POST", "/questions", json=q)["hold"] == "NO_APPROVED_EVIDENCE" and ed("GET", "/questions/open")["gaps"][0]["question"] == q["question"]
    wait = ed("GET", "/statements", params={"state": "waiting", "limit": 200})
    mine = next(f for f in wait["facts"] if "course number 10 " in f["statement"])
    assert not see("GET", "/statements")["may_change"] and mine["quote"] == mine["statement"] and mine["may_decide"]
    out = ad("POST", "/statements/decisions", json={"fact_ids": [mine["fact_id"]], "decision": "approve"})
    assert out["decided"] == 1 and ed("GET", "/statements", params={"state": "approved"})["total"] == 1

    # 13, 14: the answer names the page; content gets the same
    yes = ed("POST", "/questions", json=q)
    assert yes["answered"] and yes["statements"][0]["url"] == story["url"] and yes["statements"][0]["published_at"].startswith("2020-03-04")
    assert ed("GET", "/questions/open")["gaps"] == []

    def given(brand=ONE, tenant=A):
        return (CategoryKnowledgeAdapter(db, settings).context_value(W.p(f"{brand}:editor"), brand, topic=q["question"], keywords=(), objective_text=q["question"]) or {"items": []})["items"]
    assert "course number 10" in given()[0]["content"] and given(TWO) == [] and given(OTHER, B) == []

    # 15: timeline, competitors, coverage, what is missing
    everything = [f["fact_id"] for f in wait["facts"] if f["fact_id"] != mine["fact_id"]]
    ad("POST", "/statements/decisions", json={"fact_ids": everything[:200], "decision": "approve"})
    line = ed("GET", "/timeline", params={"date_from": "2021-01-01", "date_to": "2021-12-31"})
    assert line["events"] and all(e["event_from"][:4] == "2021" for e in line["events"])
    assert ed("GET", "/competitors")["competitors"][0]["statements"] >= 1
    cov = ed("GET", "/coverage")
    assert cov["parts"][0]["to"] == "2018-03-31" and "not known" in cov["meaning"] and ed("GET", "/missing")["categories_without_source"]
    assert ed("GET", "/seasons")["repeats"] and isinstance(ed("GET", "/contradictions")["pairs"], list) and ed("GET", "/model-reading")["simulated"]

    # content planning: a chosen idea waits in the topic queue for another person; the history names who did what
    ideas = ed("GET", "/ideas")["ideas"]
    pick = next(i for i in ideas if i["kind"] == "story")
    assert "Harbour School" in pick["subject"] and pick["known"] is None and pick["statements"][0]["item_id"]
    took = ed("POST", "/ideas/propose", json={"keys": [pick["key"]]})
    assert [a["subject"] for a in took["added"]] == [pick["subject"]], took
    again = ed("GET", "/ideas")["ideas"]
    assert next(i for i in again if i["key"] == pick["key"])["known"] == "in_the_queue"
    with db.scoped(A, ONE) as conn:
        q1 = conn.execute(text("SELECT state, source, asked_by FROM topic_queue WHERE topic_id=CAST(:i AS uuid)"), {"i": took["added"][0]["topic_id"]}).one()
    assert tuple(q1) == ("proposed", "intelligence", f"{ONE}-editor")
    ed.no("POST", "/ideas/propose", "IDEA_GONE", 409, json={"keys": ["new:nothing"]})
    log = ed("GET", "/history")
    assert {"profile_saved", "source_decided", "work_started", "facts_decided", "ideas_taken"} <= {x["action"] for x in log["changes"]} and log["total"] >= 8

    # 16: a person takes one statement back: gone from the answers and from content, at once
    ad("POST", f"/statements/{mine['fact_id']}/revoke", json={"reason": "the date was wrong"})
    assert not any("course number 10 " in s["statement"] for s in ed("POST", "/questions", json=q)["statements"]) and not any("course number 10 " in i["content"] for i in given())

    # 17: another client, another brand, a read-only account, a program
    other = Caller(c, f"{OTHER}:editor")
    for path in ("/profile", "/sources", "/work", "/pages", "/statements", "/coverage", "/timeline", "/status", "/model-reading", "/ideas", "/history"):
        assert c.get(base() + path, headers=other.h).status_code == 403 and c.get(base() + path, headers=see.h).status_code == 200, path
        assert c.get(base() + path).status_code == 401
    two = Caller(c, f"{TWO}:editor", base(A, TWO))
    assert two("GET", "/pages")["total"] == two("GET", "/statements")["total"] == 0
    for path, body in (("/work", {"kind": "history"}), ("/statements/decisions", {"fact_ids": [mine["fact_id"]], "decision": "approve"}), ("/export", None)):
        assert c.post(base() + path, headers=see.h, json=body).status_code == 403, path
    assert c.get(base() + "/profile", headers=W.h("padmin1")).status_code == 200

    # 18, 19, 20: export, removal, and the next look plans itself
    book = ad("POST", "/export")
    assert book["pages"] and book["statements"] and "password" not in json.dumps(book).lower()
    gone = ad("POST", f"/pages/{story['document_id']}/remove", json={"reason": "the author asked us"})
    assert gone["state"] == "deleted" and ed("GET", f"/pages/{story['document_id']}")["title"] is None
    st = ed("GET", "/status")
    assert st["next_look_at"] and st["collecting"] is False and st["way_out"]["open"] is False
    with capsys.disabled():
        print("\n7.17, simulated websites:", json.dumps({"from": "2018-01-01", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "parts": done["parts_total"],
                                                          "requests": len(web.asked), "pages_read": pages["total"], "statements": wait["total"]}))
