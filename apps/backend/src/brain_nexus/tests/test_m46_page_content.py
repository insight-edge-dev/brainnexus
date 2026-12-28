"""Mission 46 (T048, CA44-C120, CA44-C121, TR01-03, G46-08): a real release waits until the page it leads to was read and shows the
registered notice. Nothing is posted; every page is a stand-in for the network."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.core.guardian import destinations as GD
from brain_nexus.core.guardian import page_content as PC
from brain_nexus.core.guardian import page_look as PL
from brain_nexus.publishing import day_limit
from brain_nexus.publishing import platform_rules as P
from brain_nexus.publishing.registries.store import RegistryError, RegistryStore
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import record_look
from brain_nexus.tests.test_m44_manual_release import clean, env, refused, shown, upto, who  # noqa: F401 (fixtures clean and env)
from brain_nexus.tests.test_m45_guardian_unit import Page, public
from brain_nexus.tests.test_m46_page_content_unit import NOTICE, OTHER, PHONE, page

LONG = "<p>" + "Many other words stand here. " * 10 + "</p>"


@pytest.fixture
def shop(db, monkeypatch):
    """One page of the brand: what is registered about it, and what the stand-in for the network answers."""
    monkeypatch.setenv(GD.ENABLED_ENV, "1")
    monkeypatch.setattr(Page, "certificate_ends_at", datetime.now(timezone.utc) + timedelta(days=60))
    url, store = f"https://shop.test/{uuid.uuid4().hex}", RegistryStore(db)

    def register(address=url, approve=True, **value):
        e = store.record(who("author", "brand_editor"), R.B, "destination", address, {"regulated": False, **value})
        if approve:
            store.review(who("approver", "sandbox_approver"), R.B, e["entry_id"], "APPROVED")

    def read(body: bytes, status: int = 200, kind: str = "text/html"):
        return GD.Destinations(db, transport=Page({url: (status, {"content-type": kind}, body)}), resolver=public).check_one(T1, R.B, url)

    def shows(now=None):
        return next(x for x in GD.Destinations(db).list(T1, R.B, now) if x["url"] == url)["content"]

    return SimpleNamespace(url=url, register=register, read=read, shows=shows)


def test_each_open_point_stops_the_release_with_its_own_sentence(env, shop, admin_engine):  # noqa: F811
    shop.register()
    job = R.item(env, admin_engine, words=f"Read more: {shop.url}")[0]
    ask = lambda: env["rel"].request(who("publisher"), job, channel_url=R.CHANNEL, reason="first controlled post")  # noqa: E731

    def waits(code):
        e = refused(ask, code)
        assert e.status == 409 and str(e) == PC.SENTENCE[code] and R.releases(admin_engine) == 0
        assert code in [h["code"] for h in shop.shows()["holds"]]

    assert shop.read(page())["result"] == "healthy"
    waits(PC.NOTICE_UNKNOWN)  # the page works and is approved: nobody said which notice belongs on it
    shop.register(notice=NOTICE, approve=False)
    refused(ask, "DESTINATION_NOT_REGISTERED")  # while a newer entry waits for the second person the page does not count
    shop.register(notice=NOTICE)
    waits(PC.NOT_READ)  # read before the notice was known
    for body, code in ((page(notice=LONG), PC.NOTICE_MISSING), (page(notice=f"<p hidden>{NOTICE}</p>{LONG}"), PC.NOTICE_MISSING),
                       (page('<form><input autocomplete="cc-number"></form>'), PC.FORM), (page('<label><input type="checkbox" checked>I agree</label>'), PC.PRESET),
                       (page(f'<a class="btn" href="{OTHER}">Go</a>'), PC.BUTTON), (page(head=""), PC.PHONES), (page(head=PHONE + "<style>p{font-size:6px}</style>"), PC.NOTICE_UNSURE), (page(head=PHONE + "<style>p{display:none}</style>"), PC.NOTICE_MISSING),
                       (page("<script>1</script>", notice=""), PC.NOT_READ)):
        shop.read(body)
        waits(code)
    shop.read(b"%PDF", kind="application/pdf")
    waits(PC.NOT_READ)  # the address works, but nobody knows what it says: the reading before does not count any more
    shop.read(page())
    waits(PL.MISSING)  # everything the reading can say is in order: now a person looks at it
    record_look(admin_engine, T1, R.B, shop.url)
    seen = shop.shows()
    assert (seen["state"], seen["holds"], seen["notice"]) == ("ok", [], {"words": NOTICE, "found": "visible"}) and len(seen["sha256"]) == 64 and seen["read_at"]
    assert ask()["release_id"]


def test_the_page_is_asked_again_at_the_last_step_and_by_the_gate_itself(env, shop, admin_engine, monkeypatch):  # noqa: F811
    shop.register(notice=NOTICE)
    shop.read(page())
    record_look(admin_engine, T1, R.B, shop.url)
    job = R.item(env, admin_engine, words=f"Read more: {shop.url}")[0]
    rid, rel = upto(env, job, "GO"), env["rel"]
    ask = lambda: rel.place(who("publisher"), rid, **shown(rel, job), reason="posting now")  # noqa: E731
    shop.read(page(notice=LONG))  # the page was changed after the GO
    assert str(refused(ask, PC.NOTICE_MISSING)) == PC.SENTENCE[PC.NOTICE_MISSING]
    real, asked = PC.refusal, []

    def first_not(*a):
        asked.append(1)
        return None if len(asked) == 1 else real(*a)  # the release did not see it: the gate still does

    monkeypatch.setattr(PC, "refusal", first_not)
    assert str(refused(ask, PC.NOTICE_MISSING)) == PC.SENTENCE[PC.NOTICE_MISSING] and len(asked) == 2
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE idempotency_key=:k"), {"k": f"release:{rid}"}).scalar_one() == 0
    monkeypatch.setattr(PC, "refusal", real)
    shop.read(page())
    assert ask()["state"] == "PLACED"


def test_an_old_reading_counts_as_none_and_one_brand_never_uses_that_of_another(db, shop, admin_engine):
    shop.register(notice=NOTICE)
    shop.read(page())
    record_look(admin_engine, T1, R.B, shop.url)
    now = datetime.now(timezone.utc)
    with db.scoped(T1, R.B) as conn:
        assert PC.refusal(conn, T1, R.B, [shop.url]) is None and PC.refusal(conn, T1, R.B, []) is None
        assert PC.refusal(conn, T1, R.B, [shop.url + "?utm_source=whatsapp"]) is None  # the tags of a measured link are the same page
        assert PC.refusal(conn, T1, R.B, [shop.url], now + timedelta(hours=25)) == PC.NOT_READ
        assert PC.refusal(conn, T1, R.B, [shop.url, "https://shop.test/unknown"]) == PC.NOTICE_UNKNOWN  # every link counts
        assert PC.refusal(conn, T1, "another-brand", [shop.url]) == PC.NOTICE_UNKNOWN
    old = shop.shows(now + timedelta(hours=25))
    assert (old["state"], old["notice"]["found"]) == ("unknown", "unknown")


def test_a_send_of_the_system_itself_asks_the_same_gate(db, shop, admin_engine, monkeypatch):
    shop.register(notice=NOTICE)
    req = SimpleNamespace(route=SimpleNamespace(scope=SimpleNamespace(tenant_id=T1, brand_id=R.B), platform="whatsapp", account_id="a", format="static"),
                          approval_id=None, destinations=(shop.url,))
    monkeypatch.setattr(P, "refusal", lambda *_: None)  # the rules of the platform are known: they have their own tests
    with db.scoped(T1, R.B) as conn:
        monkeypatch.setattr(day_limit, "automatic_formats", lambda *_: [])
        assert P.automatic_refusal(conn, req) is None  # a person starts it: a rehearsal publishes nothing
        monkeypatch.setattr(day_limit, "automatic_formats", lambda *_: ["static"])
        assert P.automatic_refusal(conn, req) == PC.NOT_READ
    shop.read(page())
    with db.scoped(T1, R.B) as conn:
        assert P.automatic_refusal(conn, req) == PL.MISSING
    record_look(admin_engine, T1, R.B, shop.url)
    with db.scoped(T1, R.B) as conn:
        assert P.automatic_refusal(conn, req) is None


def test_a_website_of_the_brand_itself_takes_no_payment_whatever_is_registered(db, shop, admin_engine, monkeypatch):
    shop.register(notice=NOTICE, forms=["payment"])
    shop.read(page('<form><input autocomplete="cc-number"></form>'))
    record_look(admin_engine, T1, R.B, shop.url, form="refuses_wrong_input", thanks="appears")
    with db.scoped(T1, R.B) as conn:
        assert PC.refusal(conn, T1, R.B, [shop.url]) is None and PC.own_sites(conn, T1, R.B) == frozenset()
        monkeypatch.setattr(PC, "own_sites", lambda *_: frozenset({"shop.test"}))
        assert PC.refusal(conn, T1, R.B, [shop.url]) == PC.FORM


def test_two_people_stand_behind_a_look_at_the_page_as_it_was_read(db, shop):
    store, editor, approver = RegistryStore(db), who("author", "brand_editor"), who("approver", "sandbox_approver")

    def look(page_sha256=None, **kw):
        v = {"looked_on": datetime.now(timezone.utc).date().isoformat(), "page_sha256": page_sha256 or shop.shows()["look_sha256"] or "0" * 64, "device": "A made up phone", "notice": "seen", "touch": "easy",
             "form": "no_form", "thanks": "no_form", **kw}
        return store.record(editor, R.B, PL.REGISTRY, shop.url, v)

    def wrong(code, fn):
        with pytest.raises(RegistryError) as e:
            fn()
        assert e.value.code == code

    wrong("DESTINATION_NOT_REGISTERED", lambda: look(page_sha256="a" * 64))
    shop.register(notice=NOTICE)
    wrong("PAGE_NOT_READ", look)
    shop.read(page('<form><input type="password"></form>'))
    wrong("FORM_ON_PAGE", look)
    wrong("PAGE_CHANGED", lambda: look(page_sha256="a" * 64))
    shop.read(page())
    assert shop.shows()["look"] is None
    first = look()
    assert shop.shows()["look"]["state"] == "waiting"
    wrong("SELF_REVIEW", lambda: store.review(who("author", "sandbox_approver"), R.B, first["entry_id"], "APPROVED"))
    shop.read(page("<p>New words</p>"))
    wrong("PAGE_CHANGED", lambda: store.review(approver, R.B, first["entry_id"], "APPROVED"))  # changed between the two people
    store.review(approver, R.B, look()["entry_id"], "APPROVED")
    now = shop.shows()
    assert (now["look"]["state"], now["look"]["looked_by"], now["look"]["approved_by"], now["holds"]) == ("in_order", editor.actor_id, approver.actor_id, [])
    shop.read(page("<p>Newer words</p>"))
    assert (shop.shows()["look"]["state"], [h["code"] for h in shop.shows()["holds"]]) == ("out_of_date", [PL.OLD])
    shop.read(page("<p>New words</p>"))
    assert shop.shows()["look"]["state"] == "in_order"
    store.revoke(editor, R.B, PL.REGISTRY, shop.url)
    assert (shop.shows()["look"], [h["code"] for h in shop.shows()["holds"]]) == (None, [PL.MISSING])


def test_what_is_kept_is_what_was_found_and_never_the_page(shop, admin_engine):
    shop.register(notice=NOTICE)
    shop.read(page("<p>Words only a visitor reads</p>"))
    with admin_engine.connect() as c:
        kept = c.execute(text("SELECT detail FROM guardian_measurements WHERE tenant_id=:t AND measure=:m AND detail->>'url'=:u"), {"t": T1, "m": PC.MEASURE, "u": shop.url}).scalar_one()
    assert kept["read"] is True and len(kept["sha256"]) == 64 and kept["stand_in"] is True and "only a visitor" not in str(kept) and NOTICE not in str(kept)
