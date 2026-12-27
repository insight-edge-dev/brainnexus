"""Mission 44 (operator OP-11/OP-13, beyond RC4, DB): the small stage of the real benchmark, from the owner's sentence to the
finished files, on fake transports (``m44_real``): the activation command, the shipped gateway configuration, ordinary
production runs, script and media orders, the creative engine and its measured checks. No key, no socket, no spend.
"""

from __future__ import annotations

import json
import secrets
import shlex
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, Operation, ProviderError
from brain_nexus.media.benchmark import costs
from brain_nexus.media.benchmark import pieces as P
from brain_nexus.media.benchmark import real
from brain_nexus.media.creative import render as R
from brain_nexus.media.render import engine
from brain_nexus.media.studio_preferences import Preferences
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m44_real as MR
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import _no_network, rows, scope  # noqa: F401 - fixtures
from brain_nexus.tests.test_m44_activate_benchmark import cmd, desk, dev_answers  # noqa: F401 - fixtures

B, RUNS = "/sandbox/v1/benchmark", "/sandbox/v1/production/runs"
SMALL = [p.piece_id for p in P.pieces_of("smoke")]
needs_renderer = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                    reason="Chromium or FFmpeg is not installed")


def cmd_admin():
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.contracts import Scope

    return Principal(actor_id="admin", roles=frozenset({"platform_admin"}), human=True,
                     scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None))


@pytest.fixture
def owner(desk, scope, db, settings, admin_engine, monkeypatch, tmp_path):  # noqa: F811
    """An internal test client with the seven facts, whose owner has typed the one sentence for the small stage."""
    from brain_nexus.media.benchmark.runner import BenchmarkRunner

    made = []

    def make(tag: str, *, stage: str = "smoke", only: tuple[str, ...] = (), **over):
        tn, b = scope(tag)
        made.append(tn)
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": tn})
        prop = f"prop-{secrets.token_hex(3)}"
        MR.seed_facts(settings, db, tn, b, prop)
        assert Preferences(db, settings).first_start(cmd_admin())  # as on a real installation: automatic, voices named there
        fake = MR.install(monkeypatch, tmp_path / "clips")
        x = SimpleNamespace(tn=tn, b=b, fake=fake, kept=desk.dir / "paid-media")

        def decide(name: str) -> None:
            x.a = dev_answers(tn, b, stage=name, **over)
            rc, x.out, asked = desk(x.a, db=db, settings=settings, environ={**desk.env, "BN_ENV": "dev"})
            assert rc == 0 and len(asked) == 1, x.out

        decide(stage)
        for k, v in {**desk.env, "BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1", "BN_PRODUCTION_DESIGN": "engine",
                     "BN_MEDIA_STORE_DIR": tmp_path / "store", "BN_MEDIA_SCRATCH_DIR": tmp_path / "s",
                     "BN_PRODUCTION_RUNS_DIR": tmp_path / "runs"}.items():
            monkeypatch.setenv(k, str(v))
        store = BenchmarkRunner._media_store  # the files stay local; only the name of the selected store is Cloudinary
        monkeypatch.setattr(BenchmarkRunner, "_media_store", lambda self: (store(self)[0], "cloudinary", None))
        if only:  # some of the pieces only: the others are made in the walk
            monkeypatch.setattr(P, "PIECES", tuple(p for p in P.PIECES if p.piece_id in only))
        tok = secrets.token_urlsafe(32)
        client = inprocess.build_client(settings, db, {tok: {
            "actor_id": f"owner-{tn}", "roles": ["publisher", "brand_editor"], "tenant_id": tn, "brand_id": b, "property_id": prop,
            "human": True}})
        head = {"Authorization": f"Bearer {tok}"}

        def post(path, body, status):
            r = client.post(path, headers={**head, "Idempotency-Key": uuid.uuid4().hex}, json=body)
            assert r.status_code == status, (r.status_code, r.json().get("failure") or r.text[:1500])
            return r.json()

        def bench(name="smoke", status=202, **kw):
            return post(f"{B}/runs", {"brand_id": b, "property_id": prop, "stage": name, "mode": "live", "confirm_spend": True,
                                      "max_microcredits": cmd.plan_of(x.a)["max_microcredits"], "avatar_id": "look_1", **kw}, status)

        def run(piece: str, **kw):
            prices, step = cmd.prices_of(x.a)
            body = real.request(P.BY_ID[piece], brand=b, property_id=prop, planned_date="2027-03-01", prices=prices, increment_s=step)
            return post(RUNS, {**body, **kw}, 202)

        def command(name="smoke"):
            """The start command that ``activate-benchmark`` printed, in this process, as the person who types it."""
            import benchmark_m41 as cli

            line = next(s for s in x.out.splitlines() if "./dev.sh benchmark run" in s and f"--stage {name} " in s)
            told = shlex.split(line)
            assert told[:2] == ["BN_PROVIDER_REAL_ENABLED=1", "BN_MEDIA_STORE_BACKEND=cloudinary"], line
            monkeypatch.setattr(cli, "human_guard", lambda *_a: None)
            monkeypatch.setattr("brain_nexus.config.settings.load_settings", lambda *_a, **_k: settings)
            path = tmp_path / "result.json"
            rc = cli.main([*told[told.index("run"):], "--allow-persistent-sandbox", "--out", str(path)])
            v = json.loads(path.read_text(encoding="utf-8"))["run"]
            assert (rc == 0) is (v["status"] == "PREPARED"), (rc, v["failure"])
            return v

        def get(path):
            r = client.get(path, headers=head)
            assert r.status_code == 200, r.text[:1500]
            return r.json()

        x.client, x.command, x.decide, x.bench, x.run, x.get = client, command, decide, bench, run, get
        x.head = lambda: {**head, "Idempotency-Key": uuid.uuid4().hex}
        return x

    yield make
    drop_m44_rows(admin_engine)
    drop_creative_rows(admin_engine, made)


def by(v: dict, kind: str = "deliverables") -> dict:
    return {x["sample_id" if kind == "samples" else "deliverable_id"]: x for x in v[kind]}


def why(v: dict) -> dict:
    return {k: (x["status"], x.get("error_code"), x.get("message"), x.get("mandatory_holds")) for k, x in by(v).items()}


@needs_renderer
def test_the_small_stage_is_made_of_real_production_runs(owner, db, settings, admin_engine):
    from brain_nexus.connectors import development_mode as dev

    x = owner("walk")
    for title, words in MR.facts():
        assert title in x.out and words in x.out  # the owner has read every fact before the sentence
    # the voice whose end is announced is pointed out before the sentence
    assert "Bella: This voice is announced to end on " in x.out
    v = x.command()  # exactly the line the owner is shown
    assert v["status"] == "PREPARED", (v["failure"], why(v))
    d = by(v)
    assert sorted(d) == sorted(SMALL) and {i["status"] for i in d.values()} == {"PRODUCED"}, why(v)
    assert by(v, "samples")["V1"]["status"] == "READY"
    # made and measured; what is still open is for a person only: the rights to the pictures and the run's own approval
    assert {i["verdict"] for i in d.values()} <= {"QC_PASSED", "HELD"}, why(v)
    assert {pid: [h for h in i["mandatory_holds"] if not h.startswith("R-")] for pid, i in d.items()} == {p: [] for p in SMALL}
    # every piece: its own script from approved facts, its own orders, every scene its own picture, and nothing drawn
    for pid, i in d.items():
        need = P.BY_ID[pid].most
        assert i["script"]["model_id"] == "gpt-6.2-sol" and i["script"]["sources"] and i["synthetic"] is False
        assert {o["status"] for o in i["orders"]} == {"READY"} and not any(a["synthetic"] for a in i["assets"]), pid
        art = [o for o in i["orders"] if o["role"] == "artwork"]
        assert 1 <= len(art) <= need.pictures and len({o["asset_sha256"] for o in art}) == len(art)
    # every scene of a piece asks for its own picture (the fake writer has one stock of ideas for all pieces)
    said = [(r.correlation_id, r.messages[-1].parts[-1].text) for r in x.fake.of("openai", Operation.IMAGE)]
    assert len({c for c, _t in said}) == len(SMALL) and len(set(said)) == len(said)
    clips = [o for o in d["D10"]["orders"] if o["role"] == "presenter"]
    assert 2 <= len(clips) <= 3 and [o for o in d["D10"]["orders"] if o["role"] == "artwork"]
    # what was bought is what is counted, below what was approved
    plan = {i["provider_id"]: i for i in costs.benchmark_plan("smoke", prices=cmd.prices_of(x.a)[0])["by_provider"]}
    for prov, n in x.fake.calls.items():
        assert n == v["result"]["calls_by_provider"][prov] <= plan[prov]["requests"]
        assert v["result"]["spent_microcredits"][prov] <= plan[prov]["max_microcredits"]
    assert dev.status(db, settings, x.tn)["stopped"]["code"] == "BENCHMARK_FINISHED"  # it ends itself
    assert rows(admin_engine, "SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND synthetic", t=x.tn) == [(0,)]


@needs_renderer
def test_a_blocked_piece_keeps_the_stage_open_and_only_it_is_made_again(owner, db, settings):
    from brain_nexus.connectors import development_mode as dev

    x = owner("again", only=("D01", "D06"))
    n = iter(range(99))

    def rule(prov, r, _n):
        if r.operation is Operation.IMAGE and next(n) == 0:
            raise ProviderError(ErrorKind.CONTENT_POLICY,
                                "the provider refused the picture", charge=ChargeStatus.NONE)

    x.fake.rule = rule
    v = x.bench()
    d = by(v)
    assert v["status"] == "HELD" and v["failure"]["code"] == "PIECES_BLOCKED", (v["failure"], why(v))
    assert (d["D01"]["status"], d["D06"]["status"]) == ("BLOCKED", "PRODUCED"), why(v)
    gone = d["D01"]["missing_assets"]
    assert d["D01"]["error_code"] == "REAL_ASSET_MISSING" and gone[0]["asset"] == "artwork" and gone[0]["provider_id"] == "text and picture service"  # a client reads what the service does
    assert d["D01"]["assets"] == [] and dev.status(db, settings, x.tn)["ready"] is True
    before, old = x.fake.calls, v
    v = x.bench()
    assert v["status"] == "PREPARED", (v["failure"], why(v))
    assert by(v)["D06"]["primary_sha256"] == d["D06"]["primary_sha256"]
    assert x.fake.calls == {**before, "openai": before["openai"] + 1}  # the picture alone: its script was paid for before
    (first,), (again,) = ([s["content"]["production_run_id"] for s in r["deliverables"] if s["deliverable_id"] == "D01"] for r in (old, v))
    assert first != again and by(old)["D01"]["script"]["sha256"] == by(v)["D01"]["script"]["sha256"]


@needs_renderer
def test_what_was_paid_for_is_never_bought_again_after_the_program_ended(owner, db, monkeypatch):
    """D-56: the picture arrives, is paid for and cannot be put into the brand's store; the program ends. The next start reads
    the file from the disk: no second script, no second picture."""
    from brain_nexus.media import provider_assets as pa

    x = owner("kept", only=("D01",))
    put = pa.ingest_gateway_asset

    def away(store, t, b, asset, *a, **kw):
        if asset.mime_type.startswith("image/"):
            raise RuntimeError("the store is away")
        return put(store, t, b, asset, *a, **kw)

    monkeypatch.setattr(pa, "ingest_gateway_asset", away)
    v = x.bench()
    assert v["status"] == "HELD" and "PAID_BUT_NOT_STORED: RuntimeError" in by(v)["D01"]["message"], why(v)
    paid = x.fake.calls
    assert paid["openai"] == 2 and sorted(x.kept.rglob("*.json"))
    monkeypatch.setattr(pa, "ingest_gateway_asset", put)
    # every start builds its gateway and adapters anew: what the first ones had in memory is gone
    v = x.bench()
    assert v["status"] == "PREPARED", (v["failure"], why(v))
    assert x.fake.calls == paid and by(v)["D01"]["orders"][0]["replayed"] is True


def refuse(prov, op):
    def rule(p, r, _n):
        if p == prov and r.operation is op:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "refused", charge=ChargeStatus.NONE)
    return rule


@needs_renderer
@pytest.mark.parametrize("piece,prov,op,asset", [
    ("D01", "openai", Operation.STRUCTURED, "script"), ("D09", "openai", Operation.IMAGE, "artwork"),
    ("D09", "elevenlabs", Operation.SPEECH, "narration"), ("D10", "heygen", Operation.VIDEO, "presenter")])
def test_a_missing_asset_blocks_an_ordinary_run_and_nothing_is_put_in_its_place(owner, admin_engine, piece, prov, op, asset):
    x = owner(f"no{asset[:4]}")
    x.fake.rule = refuse(prov, op)
    v = x.run(piece)
    stop = next(s for s in v["stages"] if s["status"] == "BLOCKED")
    code = "REAL_SCRIPT_MISSING" if asset == "script" else "REAL_ASSET_MISSING"
    assert v["status"] == "HELD" and stop["reason"].startswith(code) and prov in str(stop["evidence"]) + stop["reason"], stop
    if asset != "script":
        assert asset in {m["asset"] for m in stop["evidence"]["missing_assets"]}
    assert not any(s["evidence"].get("bundles") for s in v["stages"])
    assert rows(admin_engine, "SELECT count(*) FROM media_assets WHERE tenant_id=:t AND synthetic", t=x.tn) == [(0,)]


def test_what_refuses_the_stage_before_anything_is_sent(owner, admin_engine, monkeypatch):
    from brain_nexus.media import piece_limits as L

    x = owner("deny")
    with admin_engine.begin() as c:  # a fact the owner has never read
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE memory_items SET content = content || ' Added later.' WHERE brand_id=:b AND title='Position sizing'"),
                  {"b": x.b})
    v = x.bench(status=409)
    assert v["failure"]["codes"] == ["FACTS_NOT_CONFIRMED"] and "Position sizing" in str(v["failure"]["problems"])
    assert "HINDI_WORDING_NOT_APPROVED" not in x.bench("full", status=409)["failure"]["codes"]  # the draft is for tests only
    monkeypatch.setattr(real, "deployed", lambda: True)
    assert "HINDI_WORDING_NOT_APPROVED" in x.bench("full", status=409)["failure"]["codes"]
    for wrong in ({"D01": 99}, {"X9": 1}):
        assert "RETAKE_NOT_ALLOWED" in x.bench(status=409, retakes=wrong)["failure"]["codes"], wrong
    assert x.fake.seen == []
    # an order above the fixed maximum of its format is refused as a whole; the script is the only thing that was paid
    monkeypatch.setitem(L.MOST, "educational_graphic", L.Most(pictures=0))
    v = x.run("D01")
    assert v["status"] == "HELD" and "PIECE_ABOVE_MAXIMUM" in str(v["stages"]) and x.fake.calls == {"openai": 1}


def test_an_unclear_charge_stops_the_stage_and_is_never_repeated(owner):
    x = owner("unc", only=("D01",))

    def rule(prov, r, _n):
        if r.operation is Operation.STRUCTURED:
            raise ProviderError(ErrorKind.READ_TIMEOUT, "no answer after the order", charge=ChargeStatus.UNKNOWN)

    x.fake.rule = rule
    v = x.bench()
    assert v["status"] == "HELD" and v["failure"]["code"] == "RECONCILIATION_REQUIRED", (v["failure"], why(v))
    n = len(x.fake.seen)
    v = x.bench(status=409)
    assert "RECONCILIATION_REQUIRED" in v["failure"]["codes"] and len(x.fake.seen) == n


@needs_renderer
def test_the_full_stage_follows_a_good_small_stage(owner, db, settings, admin_engine):
    """As the owner does it: one sentence and the small stage, a second sentence and all 18 pieces. The four that exist are
    not paid again; a hybrid gets generated scenes, a motion graphic gets rendered ones, the Hindi presenter is Avatar 3."""
    x = owner("both")
    first = x.command()
    assert first["status"] == "PREPARED", (first["failure"], why(first))
    before = dict(x.fake.calls)
    x.decide("full")
    v = x.command("full")
    assert v["status"] == "PREPARED", (v["failure"], {k: w for k, w in why(v).items() if w[0] != "PRODUCED"})
    d = by(v)
    assert sorted(d) == sorted(p.piece_id for p in P.PIECES) and {i["status"] for i in d.values()} == {"PRODUCED"}, why(v)
    assert {pid: d[pid]["primary_sha256"] for pid in SMALL} == {pid: by(first)[pid]["primary_sha256"] for pid in SMALL}
    for pid, role, model, orders in (("D11", "b_roll", "presenter service video-1", P.BY_ID["D11"].most.scenes),
                                     ("D08", "motion", "graphics service render", P.BY_ID["D08"].most.motion),
                                     ("D18", "presenter", "avatar_iii", P.BY_ID["D18"].most.clips)):  # opening, middle and closing
        mine = [i for i in d[pid]["orders"] if i["role"] == role]
        assert len(mine) == orders and {(i["status"], i["model_id"]) for i in mine} == {("READY", model)}, d[pid]["orders"]
    for pid in ("D13", "D18"):  # Hindi: written from the English facts, with our draft notice
        assert d[pid]["script"]["language"] == "hi" and d[pid]["script"]["sources"]
    for pid, i in d.items():
        need = P.BY_ID[pid].most
        assert not any(a["synthetic"] for a in i["assets"]), pid
        assert {o["status"] for o in i["orders"]} == {"READY"} and len([o for o in i["orders"] if o["role"] == "artwork"]) <= need.pictures
    # every open finding of every piece in one message: a run takes half an hour
    found = [f"{pid}: {h}" for pid, i in d.items() for h in i["mandatory_holds"] if not h.startswith(("R-", "C-WORDING"))]
    if found:
        pytest.fail("\n".join(found))
    plan = {i["provider_id"]: i for i in costs.benchmark_plan("full", prices=cmd.prices_of(x.a)[0])["by_provider"]}
    for prov, n in x.fake.calls.items():
        assert before.get(prov, 0) < n <= plan[prov]["requests"], prov
    with admin_engine.connect() as c:
        paid = dict(c.execute(text("SELECT provider_id, sum(amount_microcredits) FROM development_ledger WHERE kind='settle' AND"
                                   " tenant_id=:t GROUP BY 1"), {"t": x.tn}).all())
    assert all(int(paid[k]) <= plan[k]["max_microcredits"] for k in plan), paid


@needs_renderer
def test_a_person_decides_on_exactly_these_words_and_files(owner, db, settings, admin_engine):
    """D-08: the approval of a real piece is about its script and its finished file, not about the sample words of the plan.
    The person who started the run cannot decide; an approved development test is still never publishable."""
    x = owner("review", only=("D01",))
    v = x.command()
    rid, main = by(v)["D01"]["content"]["production_run_id"], by(v)["D01"]["primary_sha256"]
    run = x.get(f"{RUNS}/{rid}")
    stage = next(s for s in run["stages"] if s["key"] == "approval")
    assert run["run_status"] == "AWAITING_APPROVAL" and stage["reason"].startswith("READY_FOR_REVIEW") and stage["evidence"]["files"] == [main]
    aid, sha = stage["evidence"]["approval_id"], stage["evidence"]["asset_hash"]
    with admin_engine.connect() as c:
        mine = c.execute(text("SELECT approval_id::text, asset_sha256, decision, revoked_reason, subject_ref FROM approvals WHERE"
                              " tenant_id=:t ORDER BY created_at"), {"t": x.tn}).all()
    # the approval of the sample words is withdrawn; one about this run is open: this script and this file
    withdrawn = [m for m in mine if m.decision == "REVOKED"]
    assert len(withdrawn) == 1 and withdrawn[0].revoked_reason.startswith("SAMPLE_WORDS"), mine
    assert [(m.approval_id, m.asset_sha256, m.decision) for m in mine if rid in m.subject_ref] == [(aid, sha, "PENDING")], mine

    def reviewer(actor: str):
        tok = secrets.token_urlsafe(32)
        client = inprocess.build_client(settings, db, {tok: {"actor_id": actor, "roles": ["sandbox_approver", "financial_reviewer"],
                                                              "tenant_id": x.tn, "brand_id": x.b, "property_id": None, "human": True}})
        head = {"Authorization": f"Bearer {tok}"}
        return (lambda path: client.get(path, headers=head).json(), lambda digest, what="approve": client.post(
            f"/sandbox/v1/approvals/{aid}/decision", headers={**head, "Idempotency-Key": secrets.token_hex(8)},
            json={"decision": what, "asset_hash": digest, "note": "looked at the file"}))

    _see, self_decide = reviewer(f"owner-{x.tn}")
    assert self_decide(sha).json()["error_code"] == "SELF_APPROVAL"
    see, decide = reviewer("rita-reviewer")
    item = next(i for i in see("/sandbox/v1/approvals")["items"] if i["approval_id"] == aid)
    assert item["group"] == "content" and item["display_title"] == by(v)["D01"]["script"]["title"]
    assert decide("0" * 64).json()["error_code"] == "ASSET_HASH_MISMATCH"
    got = decide(sha)
    if got.json().get("decision") == "PENDING":  # a brand that asks for two people
        got = reviewer("sam-reviewer")[1](sha)
    assert got.status_code == 200 and got.json()["decision"] == "GO", got.text
    done = x.client.post(f"{RUNS}/{rid}/advance", headers=x.head(), json={})
    assert done.status_code == 200, done.text[:600]
    after = {s["key"]: s for s in done.json()["stages"]}
    assert after["approval"]["status"] == "PASS" and after["scheduling"]["status"] == "NOT_APPLICABLE"
    assert after["scheduling"]["reason"].startswith("PUBLISHING_OFF")
    from brain_nexus.media import media_status
    from brain_nexus.publishing.whatsapp import from_approved

    with db.scoped(x.tn, x.b) as conn:
        st = media_status.of_approval(conn, x.tn, x.b, aid)
        piece = from_approved.piece(conn, x.tn, x.b, aid)  # what a WhatsApp job would carry: the hash the person decided on
    assert piece is not None and piece["sha256"] == sha and piece["files"] == [main]
    shown = x.get(f"/sandbox/v1/content/items/{by(v)['D01']['content']['content_id']}")["script"]
    assert shown["text"] == piece["text"] and shown["synthetic"] is False  # the item page shows the words that are approved
    assert (st["origin"], st["release"], st["code"]) == ("REAL_AI_GENERATED", "NOT_APPROVED", "DEVELOPMENT_TEST_OUTPUT") and st["rehearsed"]
