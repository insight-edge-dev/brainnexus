"""Mission 45: a second reading of 0121, its three openings one by one as the application's role. Not for the product; throwaway database only."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import claim
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m45_withdrawals import OTHER, A, B, C, P, W, _ok, _run, _used, c, env  # noqa: F401

GONE = "title='(deleted)', content='(deleted)'"
SAID: list[str] = []
WRONG: list[str] = []


@pytest.fixture(scope="module")
def made(c, env, db, settings):  # noqa: F811
    """A note of A, its shared copy, a second offer that waits, and a piece of B made with the copy."""
    def note(word: str) -> str:
        i = _ok(c.post(f"{C}/{A}/client-intelligence", headers=W.h(f"{A}:admin1"), json={"ai_use": "allowed", "title": f"Sourdough {word}", "node_id": env["sour"], "synthetic": True,
            "content": f"Sourdough bread baking with the starter {word}: feed the sourdough starter twice before baking bread."}), 201)["item_id"]
        _ok(c.post(f"{C}/{A}/client-intelligence/{i}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
        return i

    def offer(i: str) -> str:
        return _ok(c.post(f"{C}/{A}/promotions", headers=W.h(f"{A}:admin1"), json={"client_item_id": i, "node_id": env["sour"]}), 201)["promotion_id"]

    n = note("KLEIENSTERN")
    p = offer(n)
    _ok(c.post(f"{C}/{A}/promotions/{p}/consent", headers=W.h(f"{A}:admin2"), json={"statement": "we agree to share this note"}))
    copy = _ok(c.post(f"{P}/clients/{A}/promotions/{p}/review", headers=W.h("padmin1"), json={"decision": "approve"}))["shared_item_id"]
    waits_note = note("ROGGENMOND")
    waits = offer(waits_note)
    v = _run(db, settings, B, OTHER)
    used = _used(db, B, OTHER, v["execution_id"])
    assert copy in used and env["shared"] in used
    return {"note": n, "offer": p, "copy": copy, "waits_note": waits_note, "waits": waits, "other": env["shared"]}


def tries(db, made, name: str, want: str, who: tuple, *sqls: str) -> None:
    """The statements in one transaction of the application's role, never kept; the outcome of the last one."""
    got = ""
    with db.engine.connect() as conn:
        t = conn.begin()
        tenant, brand, platform = who
        claim(conn, tenant, brand, platform=platform)
        try:
            for n, s in enumerate(sqls):
                r = conn.execute(text(s), {k: v for k, v in made.items() if re.search(rf":{k}\b", s)})
                got = f"{r.rowcount} rows"
                if n < len(sqls) - 1 and r.rowcount < 1:
                    got = f"step {n}: {got}"
                    break
        except Exception as e:  # noqa: BLE001
            got = str(getattr(e, "orig", e)).splitlines()[0][:150]
        t.rollback()
    SAID.append(f"{name}: {got}")
    if not re.search(want, got):
        WRONG.append(f"{name}: wanted {want}, got {got}")


PA, AA, BB, BP, OPP, OPN = (A, None, True), (A, None, False), (B, OTHER, False), (B, None, True), (S.OP, None, True), (S.OP, None, False)
OFFER, WAITS, COPY = "WHERE promotion_id=CAST(:offer AS uuid)", "WHERE promotion_id=CAST(:waits AS uuid)", "WHERE item_id=CAST(:copy AS uuid)"
USED = "WHERE item_id=:copy AND level='shared'"


def offers(db, made, stage: str, open_: bool) -> None:
    yes = r"^1 rows$" if open_ else "immutable"
    tries(db, made, f"offer {stage}: words out, claim of the platform", yes, PA, f"UPDATE knowledge_promotions SET {GONE} {OFFER}")
    tries(db, made, f"offer {stage}: waiting one, words out and withdrawn", yes, AA, f"UPDATE knowledge_promotions SET {GONE}, status='withdrawn' {WAITS}")


def test_the_openings_one_by_one(c, made, db, admin_engine):  # noqa: F811
    end = f"UPDATE shared_knowledge_items SET {GONE}, status='revoked', promotion_id=NULL {COPY}"
    # 1. nothing is withdrawn
    offers(db, made, "in use", False)
    tries(db, made, "reference in use: title out", "append-only", BB, f"UPDATE knowledge_references SET title='(deleted)' {USED}")
    for what, sets in {"pointer only": "promotion_id=NULL", "pointer and end": "promotion_id=NULL, status='revoked'", "pointer and words": f"promotion_id=NULL, {GONE}",
                       "pointer, end, only the title": "promotion_id=NULL, status='revoked', title='(deleted)'", "pointer, words, quarantined": f"promotion_id=NULL, {GONE}, status='quarantined'"}.items():
        tries(db, made, f"copy: {what}", "kind_check", OPP, f"UPDATE shared_knowledge_items SET {sets} {COPY}")
    tries(db, made, "copy: complete end by the platform", r"^1 rows$", OPP, end)
    for what, who in {"client A": AA, "client A, claim of the platform": PA, "client B": BP, "operator without the claim of the platform": OPN}.items():
        tries(db, made, f"copy: complete end by {what}", "^0 rows$|row-level", who, end)
    tries(db, made, "copy: ended, then active again", "kind_check", OPP, end, f"UPDATE shared_knowledge_items SET status='active' {COPY}")
    tries(db, made, "copy: ended, then new words", "kind_check", OPP, end, f"UPDATE shared_knowledge_items SET content='other words' {COPY}")
    tries(db, made, "curated text dressed as an ended copy", ".", OPP, f"UPDATE shared_knowledge_items SET {GONE}, status='revoked', source_kind='promotion', source_id=NULL WHERE item_id=CAST(:other AS uuid)")
    tries(db, made, "curated text loses its source", "kind_check", OPP, f"UPDATE shared_knowledge_items SET {GONE}, status='revoked', source_id=NULL WHERE item_id=CAST(:other AS uuid)")

    # 2. withdrawn, the words still there
    _ok(c.post(f"{C}/{A}/client-intelligence/{made['note']}/revoke", headers=W.h(f"{A}:admin1"), json={"reason": "we take it back"}))
    offers(db, made, "withdrawn, not deleted", False)
    out = f"UPDATE knowledge_references SET title='(deleted)' {USED}"
    tries(db, made, "reference withdrawn: title out", r"^[1-9]\d* rows$", BB, out)
    tries(db, made, "reference withdrawn: other words", "append-only", BB, f"UPDATE knowledge_references SET title='other' {USED}")
    tries(db, made, "reference withdrawn: no title", "append-only", BB, f"UPDATE knowledge_references SET title=NULL {USED}")
    tries(db, made, "reference withdrawn: title and use", "permission denied", BB, f"UPDATE knowledge_references SET title='(deleted)', usage='context' {USED}")
    tries(db, made, "reference withdrawn: title comes back", "append-only", BB, out, f"UPDATE knowledge_references SET title='Sourdough KLEIENSTERN' {USED}")
    tries(db, made, "reference withdrawn: delete", "permission denied", BB, f"DELETE FROM knowledge_references {USED}")
    tries(db, made, "reference of another text of the same piece", "append-only", BB, "UPDATE knowledge_references SET title='(deleted)' WHERE item_id=:other AND level='shared'")
    tries(db, made, "reference of B named by client A", "^0 rows$", (A, f"{A}-one", True), out)
    tries(db, made, "reference of B under the client, without the brand", "^0 rows$", BP, out)
    tries(db, made, "reference of B named by the platform", "^0 rows$", OPP, out)

    # 3. deleted for good (as the library writes it)
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE client_intelligence_items SET status='revoked', title='(deleted)', content='(deleted)' WHERE item_id::text = ANY(:i)"), {"i": [made["note"], made["waits_note"]]})
    offers(db, made, "deleted", True)
    tries(db, made, "offer deleted: approved one without the claim of the platform", "row-level", AA, f"UPDATE knowledge_promotions SET {GONE} {OFFER}")
    tries(db, made, "offer deleted: by client B", "^0 rows$", BP, f"UPDATE knowledge_promotions SET {GONE} {OFFER}")
    tries(db, made, "offer deleted: only the content", "immutable", PA, f"UPDATE knowledge_promotions SET content='(deleted)' {OFFER}")
    tries(db, made, "offer deleted: other words", "immutable", PA, f"UPDATE knowledge_promotions SET title='(deleted)', content='other words' {OFFER}")
    for col, val in {"content_sha256": "repeat('0',64)", "consent_by": "'x'", "reviewer_id": "'x'", "shared_item_id": "gen_random_uuid()", "status": "'withdrawn'", "review_note": "'x'"}.items():
        tries(db, made, f"offer deleted: words out and {col}", "immutable", PA, f"UPDATE knowledge_promotions SET {GONE}, {col}={val} {OFFER}")
    for s in ("proposed", "consented", "approved", "rejected"):
        tries(db, made, f"offer deleted: waiting one, words out and {s}", "immutable", PA, f"UPDATE knowledge_promotions SET {GONE}, status='{s}' {WAITS}")
    tries(db, made, "offer deleted: words come back", "immutable", PA, f"UPDATE knowledge_promotions SET {GONE} {OFFER}", f"UPDATE knowledge_promotions SET content='the old words' {OFFER}")
    tries(db, made, "offer deleted: open again", "not allowed", PA, f"UPDATE knowledge_promotions SET {GONE}, status='withdrawn' {WAITS}", f"UPDATE knowledge_promotions SET status='consented' {WAITS}")

    # 4. the withdrawal was taken back: the mark is still there, and so is the way through
    who = {"t": B, "b": OTHER, "i": made["copy"]}
    with db.scoped(B, OTHER) as conn:
        conn.execute(text("INSERT INTO revocation_reinstatements (reinstatement_id, tenant_id, brand_id, tombstone_id, reviewer_id, reviewer_human, note_sha256) SELECT gen_random_uuid(), :t, :b,"
                          " tombstone_id, 'x', true, repeat('0',64) FROM revocation_tombstones WHERE brand_id=:b AND subject_kind='knowledge_item' AND subject_id=:i"), who)
    tries(db, made, "reference released again: title out", ".", BB, out)
    pytest.fail("\n" + "\n".join("WRONG " + w for w in WRONG) + "\n" + "\n".join("SAID " + s for s in SAID))
