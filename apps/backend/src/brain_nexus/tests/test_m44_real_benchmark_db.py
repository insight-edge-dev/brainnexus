"""Mission 44 (operator OP-11/OP-13, beyond RC4, DB): the real benchmark, smoke then full, on fake transports.

Throwaway database, in-process fake adapters that return small playable files (no SDK, no socket, no key, no spend).
Covers: the smoke stage buys its four requests and makes the graphic and the presenter Short; the full stage buys only
the rest and leaves out nothing it does not name; the Avatar 3 comparison goes first when the money is short; an
uncertain charge stops the run; a paid replacement is ordered by a person and bounded; a missing file is never replaced
by a stand-in.
"""

from __future__ import annotations

import hashlib
import io
import json
import secrets
import subprocess
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.benchmark import orders as O
from brain_nexus.media.benchmark import real
from brain_nexus.media.benchmark.definition import definition
from brain_nexus.media.creative import render as R
from brain_nexus.media.render import engine
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import TOKEN_TABLE
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.media_b6_fixtures import wav_bytes
from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    AVATAR, ENV_ON, MODELS, NVOICE, PROVIDERS, PVOICE, SHA, _no_network, activate, calls, fakes, live_gw, people, rows, scope)

B = "/sandbox/v1/benchmark"
LIMITS = dict(per_request=90_000, per_run=3_000_000, total=3_000_000, daily=3_000_000, go_requests=40, go_max=3_000_000)
needs_renderer = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                    reason="Chromium or FFmpeg is not installed")


@pytest.fixture(scope="module", autouse=True)
def _clean(admin_engine):
    yield
    drop_m44_rows(admin_engine)


def clip(n: int, ratio: str, folder) -> bytes:
    w, h = {"9:16": (180, 320), "16:9": (320, 180)}[ratio]
    out = folder / f"c{n}.mp4"
    subprocess.run([str(engine.ffmpeg_path()), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color=c=0x{(n * 37) % 255:02x}6090:s={w}x{h}:r=30:d=2", "-f", "lavfi", "-i",
                    f"sine=frequency={300 + 20 * n}:duration=2:sample_rate=48000", "-shortest", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", str(out)], check=True)
    return out.read_bytes()


def playable(adapters, folder) -> list:
    """Every answer has its own bytes and can be decoded, as a provider's answers do."""
    from PIL import Image

    seen: list = []

    def image(n: int, r) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (int(r.options.get("width") or 1024), int(r.options.get("height") or 1024)),
                  (20 * n % 255, 64, 112)).save(buf, "PNG")
        return buf.getvalue()

    for prov, make in (("openai", image), ("elevenlabs", lambda n, r: wav_bytes(len(r.input_texts[0]) / 16 + n / 100)),
                       ("heygen", lambda n, r: clip(n, str(r.options.get("aspect_ratio") or "9:16"), folder))):
        a, run = adapters[prov], adapters[prov].execute

        def execute(request, *, timeout_s, cancel, a=a, run=run, make=make):
            seen.append(request)
            a.data = make(len(a.calls) + 1, request)
            return run(request, timeout_s=timeout_s, cancel=cancel)

        a.execute = execute
    return seen


def owner_allows(db, settings, admin_engine, tn: str, files: int = 20) -> None:
    """The owner's development authorization (PROPOSED ADR-0072) instead of the staging records."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.media import cloudinary_store as cs

    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": tn})
    w, lim = people(tn), {"total": 3_000_000, "per_request": 90_000, "per_run": 3_000_000, "daily": 3_000_000, "requests": 40}
    provs = (*PROVIDERS, "cloudinary")
    dev.authorize(db, settings, w["owner"], w["h_owner"], environ=ENV_ON, operator_actor_id=w["op_id"],
                  operator_name="Opal Operator", models={p: [cs.CAPABILITY if p == "cloudinary" else MODELS[p]] for p in provs},
                  limits={p: lim if p != "cloudinary" else {**dict.fromkeys(lim, 0), "requests": files, "bytes": 10 ** 9}
                          for p in provs}, config_sha256=dict.fromkeys(provs, SHA), evidence_ref="decision:m44-test",
                  expires_at=datetime.now(timezone.utc) + timedelta(days=1), facts=None)


@pytest.fixture
def stage(db, settings, admin_engine, scope, monkeypatch, tmp_path):
    """A brand with its provider settings and consents, an API and a fake gateway."""
    from brain_nexus.connectors import provider_setup
    from brain_nexus.media.benchmark.runner import BenchmarkRunner
    from brain_nexus.media.render import presenter_video as pv

    made = []

    def make(tag: str, *, limits=LIMITS, heygen=None, development=False, files=20, **scripts):
        tn, b = scope(tag)
        made.append(tn)
        if development:
            monkeypatch.setenv("BN_ENV", "dev")
            owner_allows(db, settings, admin_engine, tn, files)
        for prov in () if development else (*PROVIDERS, "cloudinary"):
            activate(db, settings, tn, prov, **({**limits, **(heygen or {})} if prov == "heygen" else limits))
        adapters = fakes(**scripts)
        seen = playable(adapters, tmp_path)
        gw = live_gw(db, settings, adapters)
        monkeypatch.setattr(provider_setup, "configure_gateway", lambda _g, **_k: gw)
        exp = date.today() + timedelta(days=30)
        monkeypatch.setattr(vo, "load_consents_safe", lambda *_a: {NVOICE: vo.VoiceConsent(
            voice_id=NVOICE, consent_ref="consent:m44-voice", subject="provider_library", recorded_by="Olga Owner",
            brands=(b,), languages=("en", "hi"), expires_on=exp,
            allowed_uses=("narration", "short_narration", "presenter_audio"))})
        monkeypatch.setattr(pv, "load_consents_safe", lambda *_a: {AVATAR: vt.AvatarConsent(
            avatar_id=AVATAR, consent_ref="consent:m44-avatar", subject="stock", recorded_by="Olga Owner", brands=(b,),
            voice_ids=(PVOICE,), expires_on=exp, allowed_uses=("short_presenter", "presenter_segment"))})
        files = tmp_path / "pipelines.json"
        files.write_text(json.dumps({"brands": {b: {"text": "openai", "narration": "elevenlabs", "presenter": "heygen"}}}),
                         encoding="utf-8")
        for k, v in (("BN_PROVIDER_PIPELINES", files), ("BN_MEDIA_STORE_DIR", tmp_path / "store"),
                     ("BN_MEDIA_SCRATCH_DIR", tmp_path / "s"), ("BN_PRODUCTION_RUNS_DIR", tmp_path / "runs")):
            monkeypatch.setenv(k, str(v))
        store = BenchmarkRunner._media_store  # the files stay local; only the name of the selected store is Cloudinary
        monkeypatch.setattr(BenchmarkRunner, "_media_store", lambda self: (store(self)[0], "cloudinary", None))
        tok = secrets.token_urlsafe(32)
        table = {**TOKEN_TABLE, tok: {"actor_id": f"operator-{tn}", "roles": ["publisher", "brand_editor"], "tenant_id": tn,
                                      "brand_id": b, "property_id": None, "human": True}}
        client = inprocess.build_client(settings, db, table)

        def run(name: str, status: int = 202, **kw) -> dict:
            r = client.post(f"{B}/runs", headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": str(uuid.uuid4())},
                            json={"brand_id": b, "stage": name, "mode": "live", "confirm_spend": True, "scale": 4,
                                  "max_microcredits": 3_000_000, "avatar_id": AVATAR, "narration_voice_id": NVOICE,
                                  "hindi_voice_id": NVOICE, "repair": False, **kw})
            assert r.status_code == status, (r.status_code, r.json().get("failure") or r.text[:1500])
            return r.json()

        def read(path: str) -> dict:
            r = client.get(path, headers={"Authorization": f"Bearer {tok}"})
            assert r.status_code == 200, r.text[:2000]
            return r.json()

        return tn, b, adapters, seen, run, read

    yield make
    drop_creative_rows(admin_engine, made)


def by(v: dict, kind: str) -> dict:
    key = "sample_id" if kind == "samples" else "deliverable_id"
    return {x[key]: x for x in v[kind]}


@needs_renderer
def test_smoke_then_full_buys_every_order_once_and_makes_the_pieces(stage, admin_engine):
    tn, b, adapters, seen, run, read = stage("all")
    v = run("smoke")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    assert {k: x["status"] for k, x in by(v, "samples").items()} == {"A1": "READY", "H1": "READY", "N1": "READY"}
    assert calls(adapters) == {"openai": 1, "elevenlabs": 2, "heygen": 1}  # H1 has its own English speech
    d = by(v, "deliverables")
    assert d["D01"]["status"] == "PRODUCED" and d["D01"]["provider_artwork_sha256"], d["D01"]
    assert d["D10"]["status"].startswith("PRODUCED"), d["D10"]
    assert d["D10"]["inputs"]["presenter_clips"] == [by(v, "samples")["H1"]["asset_sha256"]]
    got = read(f"/sandbox/v1/media/generations/origins?brand_id={b}&execution_id={v['run_id']}")
    assert {x["asset_sha256"] for x in got["items"]} >= {by(v, "samples")[k]["asset_sha256"] for k in ("A1", "H1", "N1")}
    ev = {i["item_id"]: i for i in read(f"{B}/runs/{v['run_id']}/evidence")["items"]}
    assert ev["H1"]["evidence_class"].startswith("REAL provider output") and ev["H1"]["human_acceptance"] == "PENDING"

    v = run("full")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    s = by(v, "samples")
    assert set(s) == {o.order_id for o in O.ORDERS} and {x["status"] for x in s.values()} == {"READY"}, {
        k: (x["status"], x.get("reason")) for k, x in s.items() if x["status"] != "READY"}
    keys = [r.idempotency_key for r in seen]
    assert len(set(keys)) == len(keys) and calls(adapters) == {"openai": 14, "elevenlabs": 12, "heygen": 7}
    assert {k for k, x in s.items() if x["replayed"]} >= {"A1", "H1", "N1"}
    d = by(v, "deliverables")
    assert sorted(d) == [x.deliverable_id for x in definition().deliverables]
    assert all(str(x["status"]).startswith("PRODUCED") for x in d.values()), {
        k: (x["error_code"], x["message"]) for k, x in d.items() if x.get("error_code")}
    assert len(d["D12"]["inputs"]["narration"]) == 4 and len(d["D12"]["inputs"]["scene_media"]) == 4
    # a third run costs nothing
    again = run("full")
    assert again["status"] == "PREPARED" and again["result"]["network_calls"] == 0 and len(seen) == len(keys)


@needs_renderer
def test_a_development_stage_ends_its_own_authorization(stage, db, settings):
    from brain_nexus.connectors import development_mode as dev

    tn, b, adapters, seen, run, _read = stage("devrun", development=True)
    v = run("smoke")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    assert calls(adapters) == {"openai": 1, "elevenlabs": 2, "heygen": 1} and v["result"]["test_mode"] == dev.LABEL
    st = dev.status(db, settings, tn)
    assert st["stopped"]["code"] == "BENCHMARK_FINISHED" and st["total_spent_microcredits"] > 0 and not st["ready"]
    n = len(seen)
    again = run("full", status=409)
    assert "DEVELOPMENT_STOPPED" in again["failure"]["codes"] and len(seen) == n


@needs_renderer
def test_one_authorization_covers_the_small_stage_and_then_the_full_one(stage, db, settings):
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.media.benchmark import costs

    assert costs.whole_test() == {"openai": 14, "elevenlabs": 12, "heygen": 6, "cloudinary": 23}
    _tn, _b, adapters, seen, run, _read = stage("devboth", development=True, files=23)
    v = run("smoke")
    assert v["status"] == "PREPARED" and v["result"]["next_stage"] == "full", (v["failure"], v["result"])
    assert dev.status(db, settings, _tn)["ready"] is True and calls(adapters) == {"openai": 1, "elevenlabs": 2, "heygen": 1}
    assert v["result"]["test_mode"] == dev.LABEL  # still a test: nothing of it can be published
    v = run("full")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    keys = [r.idempotency_key for r in seen]
    assert len(set(keys)) == len(keys) and calls(adapters) == {"openai": 14, "elevenlabs": 12, "heygen": 7}
    st = dev.status(db, settings, _tn)
    assert st["stopped"]["code"] == "BENCHMARK_FINISHED" and not st["ready"]


def test_the_comparison_is_left_out_when_the_money_is_short_and_nothing_else(stage):
    # 500 microcredits a second in this file; H6 is the last 61 seconds (30,500) of the HeyGen plan
    full = 500 * sum(real_seconds(o) for o in O.ORDERS if o.provider_id == "heygen")
    tn, b, adapters, seen, run, read = stage("short", heygen={"total": full - 1, "per_run": full - 1, "daily": full - 1,
                                                              "go_max": full - 1})
    from brain_nexus.media.benchmark.runner import BenchmarkRunner

    with pytest.MonkeyPatch.context() as mp:  # the purchase only: the pieces are made in the test above
        mp.setattr(BenchmarkRunner, "_deliverables", lambda *a, **k: None)
        v = run("full")
    assert v["status"] == "PREPARED" and v["result"]["left_out"] == ["H6"], (v["failure"], v["result"])
    assert calls(adapters)["heygen"] == 6 and "H6" not in by(v, "samples")


def real_seconds(o) -> int:
    from brain_nexus.media.benchmark.costs import units_of

    return units_of(o, 60)  # without a provider config one started minute is counted


def test_an_uncertain_charge_stops_the_run_and_a_replacement_is_bounded(stage):
    tn, b, adapters, seen, run, read = stage("unc", heygen=None)
    adapters["heygen"].script[:] = [ProviderError(ErrorKind.READ_TIMEOUT, "read timed out after the order",
                                                  charge=ChargeStatus.UNKNOWN)]
    v = run("smoke")
    assert v["status"] == "HELD" and v["failure"]["code"] == "RECONCILIATION_REQUIRED" and v["failure"]["sample_id"] == "H1"
    s = by(v, "samples")
    assert (s["A1"]["status"], s["H1"]["status"], s["N1"]["status"]) == ("READY", "UNCERTAIN", "NOT_SENT")
    assert v["deliverables"] == []
    n = len(seen)
    v = run("smoke", 409)  # refused before anything is sent, until the billing approver has reconciled
    assert "RECONCILIATION_REQUIRED" in v["failure"]["codes"] and len(seen) == n, v["failure"]
    for wrong in ({"H1": 3}, {"X9": 1}, {"H1": 2, "H2": 1}):
        v = run("smoke", 409, retakes=wrong)
        assert v["failure"]["codes"] == ["RETAKE_NOT_ALLOWED"], wrong


def test_a_piece_without_its_own_file_is_not_made():
    got = {o.order_id: {"status": "READY", "asset_sha256": hashlib.sha256(o.order_id.encode()).hexdigest()} for o in O.ORDERS}
    assert all(real.missing(f"D{i:02d}", got, video=i >= 8) == [] for i in range(1, 13))
    got["S2"] = {"status": "FAILED", "asset_sha256": None}
    got["N3"] = {"status": "FAILED", "asset_sha256": None}
    assert real.missing("D09", got, video=True) == ["N3 FAILED"]  # a picture can be missing, the voice cannot
    got["H5"] = {"status": "FAILED", "asset_sha256": None}
    assert real.missing("D08", got, video=True) == ["H5 FAILED"]


def test_the_words_of_every_order_pass_the_rules_and_the_clips_fit_their_length():
    from brain_nexus.agents.central_brain import compliance as cp

    texts = [o.need.text for o in O.ORDERS if o.engine not in ("openai_image", "video_1")]
    texts += [t for s in O.SCRIPTS.values() for x in s["sections"] for t in (x["heading"], x["text"]) if t]
    texts += [s[k] for s in O.SCRIPTS.values() for k in ("title", "cta")]
    texts += [t for x in O.STORY.scenes for t in (x.heading, x.text) if t]
    for t in texts:
        for one in cp.split_sentences(t):
            assert cp._kind(one) not in ("PREDICTIVE", "REGULATED"), one
        bad = [p.rule for p in cp.content_policy(t + "\n" + cp.FINANCE_DISCLAIMER, financial=True, max_chars=10_000)
               if p.severity in ("BLOCK", "HOLD")]
        assert bad == [], (bad, t)
        assert not any(ch.isdigit() for ch in t), t  # no figure without approved evidence
    from brain_nexus.media.creative import language as lang

    for s in O.SCRIPTS.values():  # everything on the screen is in the language of the speech, borrowed names aside
        shown = [s["title"], s["cta"], *(x[k] for x in s["sections"] for k in ("heading", "text", "speaker") if x.get(k))]
        assert [t for t in shown if not lang.matches(t, s["language"])] == []
    for did, s in O.SCRIPTS.items():  # the speech of an order is the text of its section, word for word
        for o in O.ORDERS:
            if o.deliverable_id == did and o.need.role in ("narration", "presenter"):
                assert s["sections"][o.section_index]["text"] == o.need.text, o.order_id
