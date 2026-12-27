"""Mission 45: live events for a person with chosen brands. A real server and real open connections over a throwaway database: no event of
another brand or client arrives, also not after access was withdrawn while the stream is open. Everything is synthetic."""

from __future__ import annotations

import json
import secrets
import socket
import threading
import time
import uuid

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from brain_nexus.core.contracts import Scope
from brain_nexus.core.sessions import SESSION_COOKIE
from brain_nexus.sandbox import live_router as LV
from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45v", "m45w"
ONE, TWO, THREE = f"{A}-one", f"{A}-two", f"{A}-three"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45v-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
PEOPLE = {"pat": ["brand_editor"], "kim": ["client_viewer"], "sam": ["sandbox_approver"]}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, **{n: {"roles": r, "rostered": True} for n, r in PEOPLE.items()}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}
CL = f"/sandbox/v1/clients/{A}"


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45v-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def until(what, seconds=15.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45v-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setattr(LV, "EVERY_S", 0.2)
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid in (A, B):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 9,
                "brands": [{"brand_id": f"{cid}-{n}", "name": n.title()} for n in ("one", "two", "three")]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                           json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
            for n, roles in PEOPLE.items():
                ok(client.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
                    "actor_id": f"{cid}-{n}", "display_name": n.title(), "roles": roles, "choose_access": True}), 201)
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def url(c):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    api = uvicorn.Server(uvicorn.Config(c.app, host="127.0.0.1", port=port, lifespan="off", log_level="warning", timeout_graceful_shutdown=2))
    t = threading.Thread(target=api.run, name="m45-live-api", daemon=True)
    t.start()
    assert until(lambda: api.started)
    yield f"http://127.0.0.1:{port}"
    api.should_exit = True
    t.join(20)


class Page:
    """An open page: everything its stream says, as it arrives."""

    def __init__(self, url: str, headers: dict[str, str], query: str = ""):
        self.events: list[tuple[str, dict]] = []
        self.raw, self.status, self.ended = "", None, False
        self.http, self.socket = httpx.Client(timeout=httpx.Timeout(20)), None
        self.t = threading.Thread(target=self._read, args=(f"{url}/sandbox/v1/live{query}", headers), daemon=True)
        self.t.start()
        assert until(lambda: self.status is not None and (self.events or self.ended)), self.status

    def _read(self, url, headers):
        try:
            with self.http.stream("GET", url, headers=headers) as r:
                self.socket = r.extensions["network_stream"].get_extra_info("socket")
                self.status, self.type = r.status_code, r.headers.get("content-type", "")
                name = ""
                for line in r.iter_lines():
                    self.raw += line + "\n"
                    if line.startswith("event: "):
                        name = line[7:]
                    elif line.startswith("data: "):
                        self.events.append((name, json.loads(line[6:])))
        except (httpx.HTTPError, RuntimeError):
            pass
        self.ended = True

    def brands(self) -> set[str]:
        return {d["brand_id"] for n, d in self.events if n == "changed"}

    def close(self):
        """As a browser does it: the connection ends, also while this program still waits for the next line."""
        if self.socket is not None and not self.ended:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.t.join(10)
        self.http.close()


@pytest.fixture
def page(url):
    opened: list[Page] = []

    def go(who: str, query: str = "", headers: dict | None = None) -> Page:
        opened.append(Page(url, headers or H(who), query))
        return opened[-1]
    yield go
    for p in opened:
        p.close()


def give(c, who: str, *brands: str, **more) -> dict:
    v = ok(c.get(f"{CL}/team/{A}-{who}/access", headers=H("admin")))["version"]
    return ok(c.put(f"{CL}/team/{A}-{who}/access", headers=H("admin"), json={
        "expected_version": v, "reason": "agreed with the client", "grants": [{"brand_id": b, "role": "viewer", **more} for b in brands]}))


def happens(admin_engine, brand: str, prop: str | None = None) -> None:
    """A new record of a brand: an approval is asked for."""
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, risk_class, level, decision,"
            " source, synthetic) VALUES (:a, :t, :b, :p, 'M45 secret title', :h, 'm45v-author', 'standard', 'sandbox_review', 'PENDING',"
            " 'SYNTHETIC', true)"),
            {"a": uuid.uuid4(), "t": brand.split("-")[0], "b": brand, "p": prop or f"{brand}-main", "h": secrets.token_hex(32)})


def test_only_the_chosen_brands_of_the_own_client_are_heard(c, page, admin_engine):
    give(c, "pat", ONE, TWO)
    pat, boss, other = page("pat"), page("admin"), page(f"{B}:admin")
    assert (pat.status, pat.type.split(";")[0], pat.events[0]) == (200, "text/event-stream", ("ready", {}))
    for brand in (THREE, f"{B}-one", TWO, ONE):  # what is hidden first: when the last one arrived, the others would have too
        happens(admin_engine, brand)
    assert until(lambda: pat.brands() == {ONE, TWO}) and until(lambda: boss.brands() == {ONE, TWO, THREE}) and until(lambda: other.brands() == {f"{B}-one"})
    time.sleep(1)
    assert pat.brands() == {ONE, TWO} and other.brands() == {f"{B}-one"}
    # not even a word about the hidden brand, and no content at all
    assert THREE not in pat.raw and B not in pat.raw and "secret title" not in pat.raw + boss.raw
    assert {tuple(sorted(d)) for n, d in boss.events if n == "changed"} == {("brand_id", "kind")}


def test_a_withdrawal_counts_while_the_stream_is_open(c, page, admin_engine):
    now = give(c, "pat", ONE, TWO)
    pat = page("pat")
    happens(admin_engine, TWO)
    assert until(lambda: pat.brands() == {TWO})
    two = next(g for g in now["grants"] if g["brand_id"] == TWO and g["state"] == "active")
    ok(c.post(f"{CL}/team/{A}-pat/access/{two['grant_id']}/withdraw", headers=H("admin"), json={"reason": "left the project"}))
    before = len(pat.events)
    happens(admin_engine, TWO)
    happens(admin_engine, ONE)
    assert until(lambda: ONE in pat.brands())
    time.sleep(1)
    assert {d["brand_id"] for _, d in pat.events[before:]} == {ONE} and not pat.ended
    # a brand that is given again is heard again, and the end of everything ends the stream
    give(c, "pat", ONE, TWO)
    n = len(pat.events)
    assert until(lambda: any(d.get("brand_id") == TWO for _, d in pat.events[n:]))
    give(c, "pat")
    assert until(lambda: pat.ended) and pat.events[-1] == ("closed", {"code": "ACCESS_NONE"})
    n = len(pat.events)
    happens(admin_engine, ONE)
    time.sleep(0.6)
    assert len(pat.events) == n
    assert page("pat").status == 403


def test_a_stream_for_one_brand_ends_with_the_access_to_it(c, page, admin_engine):
    give(c, "kim", ONE, TWO)
    assert page("kim", f"?brand_id={THREE}").status == 403
    kim = page("kim", f"?brand_id={TWO}")
    happens(admin_engine, ONE)
    happens(admin_engine, TWO)
    assert until(lambda: TWO in kim.brands())
    time.sleep(0.6)
    assert kim.brands() == {TWO}
    give(c, "kim", ONE)
    assert until(lambda: kim.ended) and kim.events[-1] == ("closed", {"code": "SCOPE_DENIED"})


def test_a_person_with_one_property_hears_nothing_of_the_rest_of_the_brand(c, page, admin_engine):
    second = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "generic"}), 201)["property_id"]
    give(c, "sam", ONE, property_id=f"{ONE}-main")
    sam, boss = page("sam"), page("admin")
    happens(admin_engine, ONE, second)
    assert until(lambda: ONE in boss.brands())
    time.sleep(0.6)
    assert sam.brands() == set()
    happens(admin_engine, ONE)
    assert until(lambda: sam.brands() == {ONE})


def test_a_sign_out_and_a_removed_person_end_an_open_stream_and_the_stream_is_no_activity(c, page, db, admin_engine):
    from brain_nexus.core.authz import Principal

    give(c, "pat", ONE)
    sessions = c.app.state.sandbox.auth_runtime.sessions
    token, rec = sessions.create(Principal(actor_id=f"{A}-pat", roles=frozenset({"brand_editor"}), scope=Scope(tenant_id=A, brand_id=None, property_id=None),
                                           human=True), auth_method="dev_token", mfa=True)
    pat = page("pat", headers={"Cookie": f"{SESSION_COOKIE}={token}"})
    assert pat.status == 200, pat.raw
    seen = sessions.validate(token, touch=False).last_seen_at
    happens(admin_engine, ONE)
    assert until(lambda: pat.brands() == {ONE})
    assert sessions.validate(token, touch=False).last_seen_at == seen  # only a person's own requests keep a sign-in alive
    sessions.revoke(token)
    assert until(lambda: pat.ended) and pat.events[-1] == ("closed", {"code": "UNAUTHENTICATED"})
    assert page("pat", headers={"Cookie": f"{SESSION_COOKIE}={token}"}).status == 401


def test_nobody_without_a_sign_in_and_not_more_than_a_fair_number_of_pages(c, url, page, monkeypatch):
    assert httpx.get(f"{url}/sandbox/v1/live").status_code == 401
    give(c, "pat", ONE)
    monkeypatch.setattr(LV, "PER_PERSON", 2)
    a, b = page("pat"), page("pat")
    third = page("pat")
    assert (a.status, b.status, third.status) == (200, 200, 429) and page("admin").status == 200  # another person has own places
    a.close()
    time.sleep(1)
    assert page("pat").status == 200  # the place of a closed page is free again


def test_a_place_that_nobody_gives_back_ends_with_the_longest_life(monkeypatch):
    pl = LV.Places()
    monkeypatch.setattr(LV, "PER_PERSON", 1)
    pl.take("t", "a")
    with pytest.raises(LV.SandboxError):
        pl.take("t", "a")
    monkeypatch.setattr(LV, "LIFE_S", -61)
    pl.give_back(pl.take("t", "b"))
    pl.take("t", "c")
    assert pl.count() == 2
    pl.take("t", "c")  # the one before is over
    assert LV.changes({("runs", "x"): (1,)}, {}) == [] and LV.changes({}, {("runs", "x"): (1,)}) == [{"kind": "runs", "brand_id": "x"}]
