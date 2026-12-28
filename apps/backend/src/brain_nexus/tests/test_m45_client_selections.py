"""Mission 45 (UI 11) and 46: what a client would like to have, taken out as a file and read in again (throwaway database).

The costs in a file are never believed; a draft waits for a second person; nothing is bought or switched on by it. Every plan, price and
person here is made up."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import selection_files as F
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.core.commercial.prices import PlanTerms, Prices
from brain_nexus.core.contracts import Scope
from brain_nexus.core.studio_receipts import StudioReceipts
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.m44_support import approve_waiting

PATH, PLAN, BARE, M = "client-studio/selections", "m46-plan", "m46-bare", 1_000_000
OWNER = Principal(actor_id="m46-owner", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id="platform-operator", brand_id=None, property_id=None), human=True)
CHARGES = {"whatsapp": 2 * M, "static": 5 * M, "carousel": 8 * M, "shorts": 40 * M, "longform": 200 * M}
WHO = {"person_name": "Example Person", "reason": "an example of a test"}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        ClientStore(db, settings).ensure_operator()
        with admin_engine.begin() as a:
            for pid, active in ((PLAN, True), (BARE, True), ("m46-gone", False)):
                a.execute(text("INSERT INTO subscription_plans (plan_id, name, limits, active, created_by) VALUES (:p, :n, CAST(:l AS jsonb), :x, 'm46')"
                               " ON CONFLICT DO NOTHING"), {"p": pid, "n": f"{pid} (example)", "x": active, "l": json.dumps({"max_brands": 2, "max_accounts": 3})})
        yield client
    S.wipe(admin_engine)
    with admin_engine.begin() as a:
        a.execute(text("DELETE FROM subscription_plans WHERE plan_id LIKE 'm46-%'"))


@pytest.fixture(autouse=True)
def clean(admin_engine, c):
    yield
    S.wipe(admin_engine)


def terms(db, settings, month: int | None, version: int = 0, **over) -> None:
    add = [{"add_on_id": "credits", "name": "Ten credits more", "kind": "credits", "amount": 10 * M, "price_paisa": 5_000},
           {"add_on_id": "brand", "name": "One brand more", "kind": "max_brands", "amount": 1, "price_paisa": 20_000},
           {"add_on_id": "open", "name": "An extra without a price", "kind": "max_accounts", "amount": 1, "price_paisa": None}]
    t = PlanTerms(**{"price_month_paisa": month, "price_year_paisa": None, "credits_month_microcredits": 100 * M, "credits_year_microcredits": 1_200 * M,
                     "pipelines": ["static", "carousel", "shorts"], "add_ons": add, **over})
    Prices(db, settings).set_terms(OWNER, PLAN, {**WHO, "status": "EXAMPLE", "expected_version": version, "terms": t.model_dump()})


def credit(db, settings, price: int = 1_000 * M, version: int = 0) -> None:
    Prices(db, settings).add_price(OWNER, {**WHO, "status": "EXAMPLE", "expected_version": version, "credit_price_micropaisa": price,
                                          "credit_basis_micropaisa": 400 * M, "charges": CHARGES})


@pytest.fixture
def priced(db, settings, clean):
    terms(db, settings, 100_000)
    credit(db, settings)
    approve_waiting(db, settings)


def choice(*pieces, brand: str | None = S.A, plan: str = PLAN, every: str = "month", extras=(), brands=None) -> dict:
    return {"plan": plan, "pay_every": every, "extras": [{"extra": e, "count": n} for e, n in extras],
            "brands": brands if brands is not None else [{"brand": brand, "pieces": [{"channel": ch, "format": f, "pieces_per_month": n} for ch, f, n in pieces]}]}


TEN = choice(("whatsapp", "static", 10))  # 50 of the 100 credits of the plan


def take(c, who: str = "boss", body: dict | None = None, **kw) -> dict:
    return S.call(c, who, f"{PATH}/file", TEN if body is None else body, **kw)


def put(c, raw: str, who: str = "boss", **kw) -> dict:
    return S.call(c, who, PATH, {"text": raw}, **kw)


def forged(raw: str, change) -> str:
    """A person who knows the format changed the content and wrote a fitting checksum."""
    doc = json.loads(raw)
    change(doc["content"])
    return json.dumps({**doc, "checksum": F.checksum(doc["content"])})


def rows(admin_engine) -> int:
    with admin_engine.connect() as a:
        return a.execute(text("SELECT count(*) FROM studio_receipts")).scalar_one()


def events(admin_engine, sid: str) -> list[tuple[str, str, dict]]:
    """What the audit chain of the client says about one file: event, person, detail."""
    with admin_engine.connect() as a:
        return [tuple(r) for r in a.execute(text("SELECT event->'envelope'->>'event_type', event->'envelope'->>'actor_id', event->'detail' FROM audit_log WHERE"
                                                 " tenant_id = :t AND event->'envelope'->>'task_id' = :s ORDER BY chain_index"), {"t": T1, "s": sid})]


def decide(c, sid: str, who: str, accept: bool, seen: int | None = None, **kw) -> dict:
    return S.call(c, who, f"{PATH}/{sid}/decision", {"accept": accept, "note": "looked at it", "seen_total_paisa": seen}, **kw)


# ---- there and back ----------------------------------------------------------------------------------------------------------------
def test_out_as_a_file_and_in_again_is_the_same_wish(c, priced, admin_engine):
    body = choice(brands=[{"brand": S.A, "pieces": [{"channel": "whatsapp", "format": "static", "pieces_per_month": 10}, {"channel": "youtube", "format": "shorts", "pieces_per_month": 2}]},
                          {"brand": None, "pieces": [{"channel": "youtube", "format": "shorts", "pieces_per_month": 1}]}], extras=[("credits", 2), ("brand", 1)])
    out = take(c, body=body)
    now = out["costs"]
    # 50 + 80 + 40 = 170 credits; 100 + 20 are there; 50 at 1,000 paisa
    assert (now["needed_microcredits"], now["included_microcredits"]) == (170 * M, 120 * M)
    assert [(x["kind"], x["amount_paisa"]) for x in now["lines"]] == [("plan", 100_000), ("extra", 10_000), ("extra", 20_000), ("credits", 50_000)]
    assert now["total_paisa"] == 180_000 and now["missing"] == [] and now["example"] and now["before_tax"]
    doc = json.loads(out["text"])
    assert doc["content"]["client"] == T1 and doc["content"]["choice"] == body and doc["content"]["prices"] == {"plan_terms_version": 1, "credit_price_version": 1}
    for never in ("m45c-boss", "Example Person", "cost_basis", "400000000", "token", "secret"):
        assert never not in out["text"]
    assert rows(admin_engine) == 0  # taking it out stores nothing
    (x,) = put(c, out["text"], "partner")["items"]
    assert (x["state"], x["selection_id"], x["checksum"]) == ("draft", doc["content"]["file_id"], doc["checksum"])
    assert x["costs"] == now and x["difference"] == [] and x["costs_now"] == {"total_paisa": 180_000, "missing": []}
    assert [(w["channel"], w["format"], w["pieces_per_month"]) for w in x["wishes"]] == [
        ("WhatsApp", "Static creative", 10), ("YouTube", "YouTube Short", 2), ("YouTube", "YouTube Short", 1)] and x["wishes"][2]["brand"] == "A new brand"
    (e1, by1, _), (e2, by2, detail) = events(admin_engine, x["selection_id"])
    assert (e1, by1, e2, by2) == ("studio.selection_exported", "m45c-boss", "studio.selection_imported", "m45c-partner")
    assert (detail["total_paisa"], detail["differs"], detail["checksum"]) == (180_000, False, x["checksum"])


def test_the_costs_in_the_file_are_never_believed(c, priced):
    raw = forged(take(c)["text"], lambda x: x["costs"].update(total_paisa=1))
    (x,) = put(c, raw)["items"]
    assert x["costs"]["total_paisa"] == 100_000
    assert x["difference"][0] == "The file says ₹0.01. With the prices stored today it is ₹1,000.00: ₹999.99 more."
    assert "the figure in the file is wrong" in x["difference"][1]


def test_a_price_that_changed_in_between_is_said_and_must_be_seen(c, priced, db, settings):
    raw = take(c)["text"]
    terms(db, settings, 120_000, version=1)
    v = put(c, raw)["items"][0]  # the new price waits for its second person: the one of before counts
    assert v["costs"]["total_paisa"] == 100_000 and v["difference"] == []
    second = take(c)["text"]
    approve_waiting(db, settings)
    x = next(i for i in put(c, second)["items"] if i["checksum"] == json.loads(second)["checksum"])
    assert x["costs"]["total_paisa"] == 120_000 and x["costs"]["plan_terms_version"] == 2
    assert x["difference"] == ["The file says ₹1,000.00. With the prices stored today it is ₹1,200.00: ₹200.00 more.", "Changed since the file was made: the terms of the plan."]
    # the draft of before: its costs of then stay, those of today stand beside them, and only the seen ones can be accepted
    old = next(i for i in S.call(c, "partner", PATH)["items"] if i["selection_id"] == v["selection_id"])
    assert (old["costs"]["total_paisa"], old["costs_now"]["total_paisa"]) == (100_000, 120_000)
    for seen in (100_000, None):
        decide(c, v["selection_id"], "partner", True, seen, code=409, error="PRICES_CHANGED")
    assert next(i for i in decide(c, v["selection_id"], "partner", True, 120_000)["items"] if i["selection_id"] == v["selection_id"])["state"] == "accepted"


# ---- without a price ------------------------------------------------------------------------------------------------------------------
def test_without_an_approved_price_nothing_is_calculated(c, db, settings):
    terms(db, settings, 100_000)
    credit(db, settings)
    out = take(c)  # both wait for the second person
    assert out["costs"]["total_paisa"] is None and [x["amount_paisa"] for x in out["costs"]["lines"]] == [None] and len(out["costs"]["missing"]) == 2
    assert json.loads(out["text"])["content"]["costs"]["total_paisa"] is None
    assert json.loads(out["text"])["content"]["prices"] == {"plan_terms_version": None, "credit_price_version": None}
    (x,) = put(c, out["text"])["items"]
    assert x["costs"]["total_paisa"] is None and x["costs_now"]["total_paisa"] is None
    for seen in (None, 0):
        decide(c, x["selection_id"], "partner", True, seen, code=409, error="COSTS_NOT_KNOWN")
    offer = S.call(c, "boss", PATH)["offer"]
    p = next(i for i in offer["plans"] if i["plan"] == PLAN)
    assert not p["priced"] and p["price_month_paisa"] is None and {f["microcredits"] for f in offer["formats"]} == {None}
    approve_waiting(db, settings)
    assert decide(c, x["selection_id"], "partner", True, 100_000)["items"][0]["state"] == "accepted"


def test_a_part_without_a_price_makes_the_whole_unknown(c, priced):
    for body, why in ((choice(every="year", brands=[]), "The price of the plan for one year is not decided."),
                      (choice(extras=[("open", 1)], brands=[]), 'The price of the extra "An extra without a price" is not decided.')):
        now = take(c, body=body)["costs"]
        assert now["total_paisa"] is None and now["missing"] == [why]
    now = take(c, body=choice(plan=BARE, brands=[]))["costs"]
    assert now["total_paisa"] is None and now["missing"] == ["The plan has no price that a second person approved."]


# ---- refusals ----------------------------------------------------------------------------------------------------------------------------
def test_files_that_are_refused_leave_nothing(c, priced, admin_engine):
    raw = take(c)["text"]
    doc = json.loads(raw)
    for text_, code, error in ((" " * (F.MAX_BYTES + 1), 413, "FILE_TOO_LARGE"), ("not a file", 422, "FILE_NOT_READABLE"), ("", 422, "FILE_NOT_READABLE"),
                               (json.dumps({**doc, "format": "other"}), 422, "FILE_WRONG_FORMAT"), (json.dumps({**doc, "version": 2}), 422, "FILE_WRONG_VERSION"),
                               (raw.replace('"pieces_per_month": 10', '"pieces_per_month": 11'), 422, "FILE_CHANGED")):
        put(c, text_, code=code, error=error)
    assert rows(admin_engine) == 0


@pytest.mark.parametrize(("body", "error"), [
    (choice(plan="m46-none", brands=[]), "UNKNOWN_PLAN"), (choice(plan="m46-gone", brands=[]), "UNKNOWN_PLAN"),
    (choice(extras=[("nothing", 1)]), "UNKNOWN_EXTRA"), (choice(plan=BARE, extras=[("credits", 1)]), "UNKNOWN_EXTRA"),
    (choice(("whatsapp", "poem", 1)), "UNKNOWN_FORMAT"), (choice(("youtube", "static", 1)), "UNKNOWN_FORMAT"),
    (choice(("instagram", "static", 1)), "UNKNOWN_CHANNEL"), (choice(("youtube", "longform", 1)), "NOT_IN_PLAN"),
    (choice(brand="brand-of-nobody"), "UNKNOWN_BRAND"), (choice(brand=S.OTHER), "UNKNOWN_BRAND"),
    (choice(("whatsapp", "static", 0)), "OUTSIDE_LIMITS"), (choice(("whatsapp", "static", -5)), "OUTSIDE_LIMITS"),
    (choice(("whatsapp", "static", F.MOST_PIECES + 1)), "OUTSIDE_LIMITS"), (choice(extras=[("credits", 0)]), "OUTSIDE_LIMITS"),
    (choice(extras=[("credits", F.MOST_EXTRAS + 1)]), "OUTSIDE_LIMITS"), (choice(brands=[{"brand": None, "pieces": []}] * 3), "OUTSIDE_LIMITS"),
    (choice(brands=[{"brand": b, "pieces": [{"channel": ch, "format": f, "pieces_per_month": 1} for ch, f in (("whatsapp", "static"), ("youtube", "shorts"))]} for b in (S.A, S.B2)]), "OUTSIDE_LIMITS"),
    (choice(extras=[("credits", 1), ("credits", 1)]), "CHOSEN_TWICE"), (choice(brands=[{"brand": S.A, "pieces": []}] * 2), "CHOSEN_TWICE"),
    (choice(("whatsapp", "static", 1), ("whatsapp", "static", 1)), "CHOSEN_TWICE")])
def test_a_wish_that_cannot_be_had_is_refused_on_both_ways(c, priced, admin_engine, body, error):
    raw = take(c)["text"]
    take(c, body=body, code=422, error=error)
    put(c, forged(raw, lambda x: x.update(choice=body)), code=422, error=error)
    assert rows(admin_engine) == 0


def test_a_file_is_read_in_once(c, priced, admin_engine):
    raw = take(c)["text"]
    put(c, raw)
    put(c, raw, "partner", code=409, error="FILE_KNOWN")
    put(c, forged(raw, lambda x: x["choice"].update(brands=[])), code=409, error="FILE_KNOWN")  # the same file, changed
    raw = take(c)["text"]
    with ThreadPoolExecutor(4) as pool:  # at the same moment
        codes = sorted(pool.map(lambda _: c.post(f"/sandbox/v1/{PATH}", json={"text": raw}, headers={
            "Authorization": f"Bearer {S.TOK['boss']}", "Idempotency-Key": uuid.uuid4().hex}).status_code, range(4)))
    assert codes == [200, 409, 409, 409] and rows(admin_engine) == 2


# ---- who ------------------------------------------------------------------------------------------------------------------------------------
def test_a_file_of_another_client_is_refused_and_not_seen(c, priced, admin_engine, db):
    raw = take(c)["text"]
    put(c, raw, "boss_other", code=403, error="OTHER_CLIENT")
    put(c, take(c, "boss_other", choice(brand=S.OTHER))["text"], code=403, error="OTHER_CLIENT")
    assert rows(admin_engine) == 0
    sid = put(c, raw)["items"][0]["selection_id"]
    assert S.call(c, "boss_other", PATH)["items"] == []
    assert {b["brand"] for b in S.call(c, "boss_other", PATH)["offer"]["brands"]}.isdisjoint({S.A, S.B2})
    S.call(c, "boss_other", PATH, tenant_id=T1, code=403)
    decide(c, sid, "boss_other", True, 100_000, code=404, error="NOT_FOUND")
    with db.scoped(T2) as conn:  # the database itself, not only the page
        assert conn.execute(text("SELECT count(*) FROM studio_receipts")).scalar_one() == 0
        assert conn.execute(text("UPDATE studio_receipts SET state = 'rejected'")).rowcount == 0


def test_who_may_not_take_out_read_in_or_decide(c, priced, admin_engine):
    raw = take(c)["text"]
    sid = put(c, raw)["items"][0]["selection_id"]
    for who in ("maker", "viewer", "bot", "padmin"):  # one brand only, read only, no person, platform
        take(c, who, code=403)
        put(c, raw, who, code=403)
        decide(c, sid, who, False, code=403)
    S.call(c, "stranger", PATH, code=403)
    seen = S.call(c, "padmin", PATH, tenant_id=T1)
    assert seen["items"][0]["review_blocked"] and not seen["can_change"]
    assert rows(admin_engine) == 1


def test_a_person_with_chosen_brands_is_not_the_whole_client(c, db, settings):
    p = Principal(actor_id="m46-chosen", roles=frozenset({"brand_editor"}), scope=Scope(tenant_id=T1, brand_id=None, property_id=None), human=True, brands=frozenset({S.A}))
    s = StudioReceipts(db, settings)
    for fn in (lambda: s.view(p), lambda: s.export(p, F.SelectionChoice.model_validate(TEN)), lambda: s.add(p, "{}"), lambda: s.decide(p, str(uuid.uuid4()), False, "not mine")):
        with pytest.raises(ClientError) as e:
            fn()
        assert (e.value.status, e.value.code) == (403, "FORBIDDEN")


def test_a_second_person_decides_once_and_nothing_starts(c, priced, db, admin_engine):
    counts = text("SELECT (SELECT count(*) FROM brands), (SELECT count(*) FROM social_accounts), (SELECT count(*) FROM publication_jobs), (SELECT count(*) FROM"
                  " client_subscriptions), (SELECT count(*) FROM client_invoices), (SELECT count(*) FROM credit_ledger_entries),"
                  " (SELECT row_to_json(e)::text FROM client_entitlements e WHERE tenant_id = :t), (SELECT plan_id FROM tenants WHERE tenant_id = :t)")
    with admin_engine.connect() as a:
        before = a.execute(counts, {"t": T1}).one()
    (x,) = put(c, take(c)["text"])["items"]
    sid = x["selection_id"]
    assert x["review_blocked"] == "Another person decides about it."
    decide(c, sid, "boss", True, 100_000, code=409, error="SECOND_PERSON")
    decide(c, sid, "boss", False, code=409, error="SECOND_PERSON")
    assert S.call(c, "partner", PATH)["items"][0]["review_blocked"] is None
    (x,) = decide(c, sid, "partner", True, 100_000)["items"]
    assert (x["state"], x["review_note"], x["reviewed_by"], x["costs_now"]) == ("accepted", "looked at it", "m45c-partner", None)
    decide(c, sid, "partner", False, code=409, error="ALREADY_DECIDED")
    decide(c, str(uuid.uuid4()), "partner", False, code=404, error="NOT_FOUND")
    said = events(admin_engine, sid)
    assert [e for e, *_ in said] == ["studio.selection_exported", "studio.selection_imported", "studio.selection_accepted"]  # no entry for what was refused
    assert said[-1][1] == "m45c-partner" and said[-1][2]["total_paisa"] == 100_000
    (x, _) = put(c, take(c)["text"], "partner")["items"]
    assert next(i for i in decide(c, x["selection_id"], "boss", False)["items"] if i["selection_id"] == x["selection_id"])["state"] == "rejected"
    with admin_engine.connect() as a:
        assert a.execute(counts, {"t": T1}).one() == before


def test_a_second_account_of_the_same_person_is_no_second_person(c, priced, admin_engine):
    sid = put(c, take(c)["text"], "partner")["items"][0]["selection_id"]
    boss = uuid.uuid5(uuid.NAMESPACE_DNS, "m45c-boss")
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES (:u, :t, 'm45c-partner',"
                       " ARRAY['brand_editor'], 'internal', 'm46')"), {"u": boss, "t": T1})
    try:
        decide(c, sid, "boss", True, 100_000, code=409, error="SECOND_PERSON")
    finally:
        with admin_engine.begin() as a:
            a.execute(text("SET LOCAL session_replication_role = replica"))
            a.execute(text("DELETE FROM tenant_memberships WHERE created_by = 'm46'"))


def test_a_draft_of_an_earlier_version_can_only_be_rejected(c, admin_engine):
    sid = str(uuid.uuid4())
    with admin_engine.begin() as a:
        a.execute(text("INSERT INTO studio_receipts (tenant_id, receipt_id, reference, receipt_sha256, receipt, draft, issued_at, imported_by) VALUES"
                       " (:t, :i, 'Made-up selection', repeat('a', 64), '{}', '{\"anything\": 1}', now(), 'somebody-else')"), {"t": T1, "i": sid})
    (x,) = S.call(c, "boss", PATH)["items"]
    assert x["costs"] is None and x["costs_now"] is None and x["accept_blocked"] and x["wishes"] == []
    decide(c, sid, "boss", True, 0, code=409, error="OLD_SELECTION")
    assert decide(c, sid, "boss", False)["items"][0]["state"] == "rejected"


# ---- the edges (QA501-Q03-05) ---------------------------------------------------------------------------------------------------------------
def test_the_largest_selection_becomes_a_draft_and_switches_nothing_on(c, priced, db, settings, admin_engine):
    """Every number at its limit: as many brands as one file can have, a thousand pieces a month of each kind, a hundred of each extra."""
    add = [{"add_on_id": i, "name": f"More {i}", "kind": k, "amount": n, "price_paisa": 5_000} for i, k, n in (("credits", "credits", 10 * M), ("brand", "max_brands", 1), ("channel", "max_accounts", 1))]
    terms(db, settings, 100_000, version=1, add_ons=add)
    approve_waiting(db, settings)
    kinds = [("whatsapp", "static"), ("whatsapp", "carousel"), ("youtube", "shorts")]
    pieces = [{"channel": ch, "format": f, "pieces_per_month": F.MOST_PIECES} for ch, f in kinds]
    brands = [{"brand": b, "pieces": pieces} for b in (S.A, S.B2, *[None] * (F.MOST_BRANDS - 2))]
    extras = [(x["add_on_id"], F.MOST_EXTRAS) for x in add]
    counts = text("SELECT (SELECT count(*) FROM brands), (SELECT count(*) FROM social_accounts), (SELECT count(*) FROM publication_jobs), (SELECT count(*) FROM"
                  " automations), (SELECT count(*) FROM client_subscriptions), (SELECT count(*) FROM client_invoices), (SELECT count(*) FROM credit_ledger_entries),"
                  " (SELECT count(*) FROM provider_requests), (SELECT row_to_json(e)::text FROM client_entitlements e WHERE tenant_id = :t),"
                  " (SELECT plan_id FROM tenants WHERE tenant_id = :t)")
    with admin_engine.connect() as a:
        before = a.execute(counts, {"t": T1}).one()
    out = take(c, body=choice(extras=extras, brands=brands))
    assert len(out["text"].encode()) <= F.MAX_BYTES
    (x,) = put(c, out["text"])["items"]
    assert (x["state"], x["brands"], len(x["wishes"]), x["difference"]) == ("draft", F.MOST_BRANDS, F.MOST_BRANDS * len(kinds), [])
    assert x["costs"]["needed_microcredits"] == F.MOST_BRANDS * F.MOST_PIECES * sum(CHARGES[f] for _, f in kinds)
    assert x["costs"]["total_paisa"] == out["costs"]["total_paisa"] > 0
    with admin_engine.connect() as a:
        assert a.execute(counts, {"t": T1}).one() == before  # reading it in switches nothing on
    decide(c, x["selection_id"], "partner", True, x["costs_now"]["total_paisa"])
    with admin_engine.connect() as a:
        assert a.execute(counts, {"t": T1}).one() == before  # and accepting it neither
    more = choice(extras=extras, brands=[*brands, {"brand": None, "pieces": []}])
    take(c, body=more, code=422, error="OUTSIDE_LIMITS")  # one brand more is too many, also for a file that somebody wrote
    put(c, forged(out["text"], lambda d: d.update(choice=more, file_id=str(uuid.uuid4()))), code=422, error="OUTSIDE_LIMITS")
    assert rows(admin_engine) == 1


def test_the_time_in_a_file(c, priced, admin_engine):
    raw, now = take(c)["text"], datetime.now(timezone.utc)
    made = lambda t: forged(raw, lambda x: x.update(made_at=t.strftime("%Y-%m-%dT%H:%M:%SZ"), file_id=str(uuid.uuid4())))  # noqa: E731
    for ahead in (timedelta(minutes=10), timedelta(days=1), timedelta(days=9_000)):
        put(c, made(now + ahead), code=422, error="FILE_FROM_FUTURE")
    assert rows(admin_engine) == 0
    put(c, made(now + timedelta(minutes=2)))  # two clocks are never the same
    for back in (F.OLD_DAYS - 1, F.OLD_DAYS + 1, 5_000):
        t = now - timedelta(days=back)
        raw_ = made(t)
        x = next(i for i in put(c, raw_)["items"] if i["checksum"] == json.loads(raw_)["checksum"])
        assert x["state"] == "draft" and x["difference"] == ([] if back < F.OLD_DAYS else [f"This file is from {t:%Y-%m-%d}, {back:,} days ago. Ask whether it is still what is wanted."])
