"""Mission 39 §7: integrated end-to-end scenarios A-E (sandbox, pre-T00; DB + throwaway Temporal of
``./dev.sh test backend``). AI-run, synthetic evidence only: nothing here is gate evidence or a real approval.

Every step goes through the public sandbox API where a route exists:

* **A. YouTube Short.** Client onboarded through the platform API (brand policy ``dual_independent``), YouTube account
  connected through the MOCK OAuth flow (state + PKCE, ``/oauth/mock-consent``, callback, encrypted vault), a mock
  production run (OpenAI-role tasks answered by the ``mock`` provider -> script -> narration stage) ending in the
  approval queue, mock narration (``/creative/voiceover/prepare``), the Lane F composer ``youtube_short`` render
  (captions, thumbnail validation), the approval rebound to the rendered video (``/approvals/{id}/revision``), a
  HELD unapproved start, two independent human sign-offs, the Lane J start route on Temporal, mock resumable upload,
  verified synthetic receipt, reconcile, replay without a second upload.
* **B. Long-form video** (1280x720 thumbnail) with the presenter path: mock HeyGen clip driven by the mock narration
  (``audio_sha256`` external audio), ``external_audio_lipsync`` route with ``lip_sync_claimed`` False, the same
  approval -> publish -> receipt chain, and analytics ingestion as PROPOSED proposals (nulls stay "not reported").
* **C. WhatsApp.** Manual admin work order (default) bound to an approved WhatsApp production run, synthetic manual
  receipt, reconcile; the experimental engine on a ``test_account`` (ambiguous -> HOLD -> no switch -> found -> sent
  once); disabled platforms provably deny.
* **D. Three clients**, compact cross-client publishing isolation (does not repeat ``test_m38_e2e_three_clients``).
* **E. Failure and security** invariants.

The module ends with a DB assertion: no real publication record, no non-synthetic provider request, no real spend.

Where no route exists, a minimal fixture is written with SQL and labelled synthetic: properties of brands created by
the platform API (no property route), and approval *requests* that no product path creates for an arbitrary asset
(D/E only; every decision on them still goes through ``POST /sandbox/v1/approvals/{id}/decision``).

Narration is the mock narrator of a mock run (the ``mock`` speech provider; a SYNTHETIC placeholder tone). The real
ElevenLabs adapter on its in-memory mock transport is covered by ``test_m39_elevenlabs_gateway_db.py``; it is not used
here because that path writes ``synthetic = false`` provider-request rows by design, which would hide a real request
from this module's final zero-real assertion.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import math
import os
import re
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.media.render import engine as render_engine
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.publishing.youtube.config import CHUNK_QUANTUM, load_youtube_config
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.scenarios import inprocess

pytestmark = pytest.mark.skipif(render_engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")

UTC = timezone.utc
OP = os.environ.get("BN_PLATFORM_OPERATOR_TENANT", "platform-operator")
CA, CB, CC = "m39e-a", "m39e-b", "m39e-c"
A_YT, A_WA, B_YT, C_YT = "m39e-a-yt", "m39e-a-wa", "m39e-b-yt", "m39e-c-yt"
PROP = {A_YT: "m39e-a-yt-p", A_WA: "m39e-a-wa-p", B_YT: "m39e-b-yt-p", C_YT: "m39e-c-yt-p"}
TENANT = {A_YT: CA, A_WA: CA, B_YT: CB, C_YT: CC}
REDIRECT = "https://app.example.test/oauth/youtube/callback"
CFG = {"GOOGLE_CLIENT_ID": "m39e-test-client.apps.googleusercontent.com", "GOOGLE_PROJECT_ID": "bn-test-project",
       "GOOGLE_REDIRECT_URI": REDIRECT, "BN_YOUTUBE_TOKEN_KEY": secrets.token_hex(32),
       "BN_YOUTUBE_UPLOAD_CHUNK_BYTES": str(CHUNK_QUANTUM)}
WA_CH = "120363000000000077@newsletter"
RUNS = "/sandbox/v1/production/runs"
DISCLOSURE = "Educational content only, not financial advice."

# ---- synthetic identities (dev tokens, random per process; never written anywhere) ---------------------------------
TOK: dict[str, str] = {}
TABLE: dict[str, dict] = {}


def _ident(key: str, **spec) -> None:
    t = secrets.token_urlsafe(32)
    TOK[key] = t
    TABLE[t] = {"actor_id": key.replace(":", "-").replace("@", "-"), **spec}


_ident("padmin", roles=["platform_admin"], tenant_id=OP, human=True)
for _cid, _brands in ((CA, (A_YT, A_WA)), (CB, (B_YT,)), (CC, (C_YT,))):
    _ident(f"{_cid}:admin", roles=["tenant_admin"], tenant_id=_cid, human=True)
    for _b in _brands:
        # the author also holds sandbox_approver (adversarial: it must still never sign its own content)
        _ident(f"{_cid}:author@{_b}", roles=["brand_editor", "publisher", "sandbox_approver"], tenant_id=_cid,
               brand_id=_b, human=True)
        _ident(f"{_cid}:appr1@{_b}", roles=["sandbox_approver"], tenant_id=_cid, brand_id=_b, human=True)
        _ident(f"{_cid}:appr2@{_b}", roles=["sandbox_approver"], tenant_id=_cid, brand_id=_b, human=True)
        _ident(f"{_cid}:fin@{_b}", roles=["financial_reviewer"], tenant_id=_cid, brand_id=_b, human=True)
        _ident(f"{_cid}:bot@{_b}", roles=["publisher"], tenant_id=_cid, brand_id=_b, human=False)
        _ident(f"{_cid}:viewer@{_b}", roles=["client_viewer"], tenant_id=_cid, brand_id=_b, human=True)
        _ident(f"{_cid}:badmin@{_b}", roles=["tenant_admin"], tenant_id=_cid, brand_id=_b, human=True)
# account-scoped member of client A (narrowed to the first YouTube account of A_YT)
SCOPED_ACCOUNT = f"{A_YT}-youtube-d1"
_ident(f"{CA}:scoped", roles=["publisher", "tenant_admin"], tenant_id=CA, brand_id=A_YT, human=True,
       accounts=[SCOPED_ACCOUNT])


def H(key: str, idem: str | bool | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[key]}"}
    if idem:
        h["Idempotency-Key"] = idem if isinstance(idem, str) else f"m39e-{uuid.uuid4()}"
    return h


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def _err(r, status, code):
    assert r.status_code == status and r.json().get("error_code") == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def _q(admin_engine, sql: str, **kw):
    with admin_engine.connect() as c:
        return c.execute(text(sql), kw).scalar()


# ---- fixtures ---------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def env(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m39e2e")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": str(root / "runs"), "BN_MEDIA_STORE_DIR": str(root / "store"),
                 "BN_MEDIA_SCRATCH_DIR": str(root / "scratch"),
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json"),
                 "BN_PROVIDER_PIPELINES": str(root / "absent-pipelines.json"),
                 "BN_ELEVENLABS_VOICES": str(root / "absent-voices.json"),
                 "BN_VOICE_CACHE_DIR": str(root / "voice-cache"),
                 "BN_AUTOMATION_TEMPORAL_SYNC": "0", "BN_PRESENTER_POLL_ATTEMPTS": "1",
                 "BN_PRESENTER_POLL_BASE_S": "0"}.items():
        mp.setenv(k, v)
    mp.delenv("BN_TEMPORAL_DISPATCH", raising=False)  # in-process start (a short-lived worker runs the workflow)
    yield root
    mp.undo()


@pytest.fixture(scope="module")
def c(db, settings, env):
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


@pytest.fixture(scope="module")
def world(c, db, settings, admin_engine):
    """Three synthetic clients onboarded through the platform API (no SQL for clients, brands, accounts)."""
    plan = {CA: [(A_YT, "dual_independent"), (A_WA, "single_independent")], CB: [(B_YT, "single_independent")],
            CC: [(C_YT, "single_independent")]}
    for cid, brands in plan.items():
        created = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M39 E2E {cid} (synthetic)", "max_accounts": 50,
            "brands": [{"brand_id": b, "name": f"{cid} {b.rsplit('-', 1)[-1]}",
                        "settings": {"tone": "calm and educational", "language": "en", "timezone": "UTC",
                                     "approval_policy": pol}} for b, pol in brands]}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "onboarded", "expected_version": created["version"]}))
    pol = _ok(c.get(f"/sandbox/v1/clients/{CA}/brands/{A_YT}/policies", headers=H(f"{CA}:admin")))
    if pol["approval_policy"] != "dual_independent":
        b = _ok(c.get(f"/sandbox/v1/clients/{CA}/brands/{A_YT}", headers=H(f"{CA}:admin")))
        _ok(c.patch(f"/sandbox/v1/clients/{CA}/brands/{A_YT}", headers=H(f"{CA}:admin"),
                    json={"expected_version": b["version"], "settings": {"approval_policy": "dual_independent"}}))
        pol = _ok(c.get(f"/sandbox/v1/clients/{CA}/brands/{A_YT}/policies", headers=H(f"{CA}:admin")))
    assert pol["approval_policy"] == "dual_independent" and pol["enforcement"]["approval_policy"] == "ENFORCED", pol
    # properties: no property route exists; approved synthetic knowledge through the existing review path (helper)
    for brand in (A_YT, A_WA):
        inprocess.seed_brand(settings, db, tenant_id=TENANT[brand], brand_id=brand, property_id=PROP[brand])
    with admin_engine.begin() as conn:
        for brand in (B_YT, C_YT):
            conn.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class) VALUES"
                              " (:p, :t, :b, :s, 'STANDARD') ON CONFLICT DO NOTHING"),
                         {"p": PROP[brand], "t": TENANT[brand], "b": brand, "s": PROP[brand]})

    def account(brand: str, platform: str, n: str, **extra) -> str:
        cid = TENANT[brand]
        acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": brand, "platform": platform, "handle": f"{brand}-{platform}-{n}",
            "account_id": f"{brand}-{platform}-{n}", "property_id": PROP[brand],
            "display_name": f"{brand} {platform} {n}", "timezone": "UTC",
            "approved_formats": ["youtube_short", "youtube_longform", "presenter_video"]
            if platform == "youtube" else ["whatsapp_text"],
            "credential_ref": f"vault://bn/{cid}/{brand}/{platform}{n}", **extra}), 201)
        return acc["account_id"]

    out = {"yt": {A_YT: [account(A_YT, "youtube", n) for n in ("d1", "d2", "a", "b", "e1", "e2", "e3")],
                  B_YT: [account(B_YT, "youtube", "d1")], C_YT: [account(C_YT, "youtube", "d1")]},
           "wa": {"manual": account(A_WA, "whatsapp", "manual"),
                  "exp": account(A_WA, "whatsapp", "exp", approval_required=False)}}
    assert out["yt"][A_YT][0] == SCOPED_ACCOUNT
    mock, wamock = MockGoogleTransport(), MockGatewayTransport()
    # the configured media store is the asset source (the rendered bytes are what is uploaded)
    c.app.state.publishing_services = build_services(
        db, settings, config=load_youtube_config(CFG.get), transport=mock, whatsapp_transport=wamock,
        whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    out.update(mock=mock, wamock=wamock, started=datetime.now(UTC),
               real_pr_before=_q(admin_engine, "SELECT count(*) FROM provider_requests WHERE synthetic = false"))
    return out


# ---- helpers ------------------------------------------------------------------------------------------------------------
def _connect(c, account_id: str, who: str):
    """Mock OAuth: start (state + PKCE) -> simulated consent screen -> callback (code exchange, encrypted vault)."""
    st = _ok(c.post(f"/sandbox/v1/youtube/accounts/{account_id}/oauth/start", headers=H(who), json={}), 201)
    assert st["code_challenge_method"] == "S256" and st["synthetic"] is True and st["transport"] == "mock"
    code = _ok(c.post("/sandbox/v1/youtube/oauth/mock-consent", headers=H(who), json={"state": st["state"]}))
    assert code["synthetic"] is True
    v = _ok(c.post("/sandbox/v1/youtube/oauth/callback", headers=H(who),
                   json={"state": st["state"], "code": code["code"], "redirect_uri": REDIRECT}))
    assert v["status"] == "connected" and v["synthetic"] is True and v["live_enabled"] is False, v
    return st, v


def _run(c, brand: str, pipeline: str, n: int, *, ai_mode: str = "mock") -> dict:
    who = f"{TENANT[brand]}:author@{brand}"
    body = {"brand_id": brand, "property_id": PROP[brand], "pipeline": pipeline, "ai_mode": ai_mode,
            "planned_date": (date.today() + timedelta(days=500 + 7 * n)).isoformat()}
    v = _ok(c.post(RUNS, headers=H(who, f"m39e-run-{brand}-{pipeline}-{n}-{ai_mode}"), json=body), 202)
    st = {s["index"]: s for s in v["stages"]}
    assert not [i for i, s in st.items() if s["status"] == "FAILED"], {i: (s["status"], s["reason"][:200])
                                                                         for i, s in st.items()}
    return v


def _all(obj, key, acc=None) -> list:
    acc = [] if acc is None else acc
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, str) and v not in acc:
                acc.append(v)
            _all(v, key, acc)
    elif isinstance(obj, list):
        for v in obj:
            _all(v, key, acc)
    return acc


def _script_of(c, brand: str, run: dict) -> tuple[str, str]:
    """The run's generated text (the Central Brain execution the run's approval is bound to) and its hash."""
    who = f"{TENANT[brand]}:author@{brand}"
    aid = run["waiting_for"]["approval_id"]
    item = next(i for i in _ok(c.get("/sandbox/v1/approvals", headers=H(who)))["items"] if i["approval_id"] == aid)
    seen = []
    for exe in _all(run, "execution_id"):
        r = c.get(f"/sandbox/v1/brain/executions/{exe}", headers=H(who))
        if r.status_code != 200:
            continue
        res = r.json().get("result") or {}
        seen.append((exe, res.get("payload_sha256")))
        if res.get("payload") and res.get("payload_sha256") == item["asset_hash"]:
            return res["payload"], res["payload_sha256"]
    raise AssertionError(f"no execution of the run carries the approved hash {item['asset_hash']}: {seen}")


def _sections(payload: str, *, want: int, min_words: int = 0) -> list[dict]:
    """Script sections from the generated text (sentences, in order), plus the mandatory disclosure."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", payload) if len(s.strip().split()) >= 3]
    sentences = [re.sub(r"[^\w\s.,;:!?'()%-]", "", s)[:600].strip() for s in sentences]
    sentences = [s for s in sentences if s] or ["Plan every trade before you place it."]
    out: list[dict] = []
    i = 0
    while len(out) < want - 1:
        words = []
        while len(words) < max(min_words, 1):
            words += sentences[i % len(sentences)].split()
            i += 1
        out.append({"kind": "hook" if not out else "point", "text": " ".join(words)[:1400]})
    out.append({"kind": "disclosure", "text": DISCLOSURE})
    return out


def _narrate(c, brand: str, sections: list[dict], tag: str, workflow: str) -> list[dict]:
    """One mock speech task per section through /creative/voiceover/prepare (sole gateway, mock provider)."""
    who = f"{TENANT[brand]}:author@{brand}"
    out = []
    for i, s in enumerate(sections):
        b = _ok(c.post("/sandbox/v1/creative/voiceover/prepare", headers=H(who), json={
            "brand_id": brand, "task_id": f"m39e-{tag}-vo-{i}", "segments": [{"text": s["text"]}],
            "workflow_id": workflow, "provider_id": "mock", "language": "en", "submit": True}))
        tasks = b["provider_tasks"]
        assert tasks and all(t.get("synthetic", True) for t in tasks), tasks
        assert all(t.get("decision") == "ALLOW" for t in tasks), [(t.get("decision"), t.get("reason")) for t in tasks]
        audio = next(a for a in b["assets"] if a["role"] == "voiceover_placeholder")
        out.append({"section_index": i, "asset_sha256": audio["asset_sha256"], "provider_id": "mock",
                    "duration_ms": b["checks"]["duration_ms"]})
    return out


def _render(c, brand: str, request: dict) -> dict:
    who = f"{TENANT[brand]}:author@{brand}"
    return _ok(c.post("/sandbox/v1/creative/production/render", headers=H(who, True),
                      json={"brand_id": brand, "request": request}))


def _asset(res: dict, role: str) -> dict:
    return next(a for a in res["assets"] if a["role"] == role)


def _submit(c, who: str, account: str, sha: str, content: dict, *, version: int = 1, approval_id: str | None = None,
            key: str | None = None):
    body = {"account_id": account, "asset_sha256": sha, "format": content.get("format", "channel_update"),
            "content": content, "content_version": version}
    if approval_id:
        body["approval_id"] = approval_id
    return c.post("/sandbox/v1/publishing/jobs", headers=H(who, key or True), json=body)


def _start(c, who: str, job_id: str, key: str | None = None):
    return c.post(f"/sandbox/v1/publishing/jobs/{job_id}/start", headers=H(who, key or True))


def _decide(c, who: str, aid: str, h: str, decision: str = "approve", **extra):
    return c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=H(who, True),
                  json={"decision": decision, "asset_hash": h, "note": "synthetic independent review (m39 e2e)",
                        **extra})


def _yt_content(fmt: str, duration_ms: int, title: str, **kw) -> dict:
    return {"format": fmt, "title": title[:90], "description": "Synthetic sandbox upload (Mission 39 e2e)",
            "tags": ["education"], "privacy_status": "private", "self_declared_made_for_kids": False,
            "contains_synthetic_media": True, "duration_seconds": max(1, math.ceil(duration_ms / 1000)),
            "mime_type": "video/mp4", **kw}


def _fixture_approval(admin_engine, tenant: str, brand: str, sha: str, author: str, *, risk: str = "standard",
                      level: str = "L2_human") -> str:
    """Synthetic approval REQUEST (PENDING) where no product path creates one for an arbitrary asset. Labelled
    synthetic; it is decided only through POST /sandbox/v1/approvals/{id}/decision."""
    aid = uuid.uuid4()
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " risk_class, level, decision, source, synthetic, expires_at) VALUES (:a, :t, :b, :p, :s, :h, :au, :r,"
            " :l, 'PENDING', 'SYNTHETIC', true, now() + interval '1 day')"),
            {"a": aid, "t": tenant, "b": brand, "p": PROP.get(brand), "s": f"m39e2e:{aid}", "h": sha, "au": author,
             "r": risk, "l": level})
    return str(aid)


def _upload(c, who: str, brand: str, data: bytes) -> str:
    r = c.post(f"/sandbox/v1/creative/assets?brand_id={brand}&label=m39e2e", headers=H(who), content=data)
    return _ok(r, 201)["sha256"]


def _publish_chain(c, world, admin_engine, *, brand: str, account: str, run: dict, video_sha: str, content: dict,
                   tag: str) -> dict:
    """approval queue -> unapproved start HELD -> approval rebound to the rendered asset -> two independent humans ->
    Lane J start on Temporal -> PUBLISHED (synthetic) -> reconcile -> replay never uploads twice."""
    mock = world["mock"]
    cid = TENANT[brand]
    author, a1, a2 = f"{cid}:author@{brand}", f"{cid}:appr1@{brand}", f"{cid}:appr2@{brand}"
    aid = run["waiting_for"]["approval_id"]
    item = next(i for i in _ok(c.get("/sandbox/v1/approvals", headers=H(a1)))["items"] if i["approval_id"] == aid)
    assert item["decision"] == "PENDING"
    before = mock.inserted
    # 1. a single unapproved publish is HELD and starts nothing
    j0 = _ok(_submit(c, author, account, video_sha, content, version=1), 201)
    held = _ok(_start(c, author, j0["job_id"]))
    assert held["status"] == "HELD" and held["reason"] == "APPROVAL_REQUIRED" and held["workflow_id"] is None, held
    assert mock.inserted == before
    # 2. the approval request is rebound to the final rendered asset (content change -> version 2, back to PENDING)
    rev = _ok(c.post(f"/sandbox/v1/approvals/{aid}/revision", headers=H(author, True),
                     json={"asset_hash": video_sha, "expected_content_version": 1,
                           "reason": f"final {tag} render replaces the script draft"}))
    assert rev["content_version"] == 2 and rev["decision"] == "PENDING", rev
    job = _ok(_submit(c, author, account, video_sha, content, version=2, approval_id=aid), 201)
    # 3. the requester can never sign; one human is not enough under dual_independent
    _err(_decide(c, author, aid, video_sha, content_version=2), 409, "SELF_APPROVAL")
    first = _ok(_decide(c, a1, aid, video_sha, content_version=2))
    policy = first["signoffs"]["policy"]
    if policy == "dual_independent":
        assert first["decision"] == "PENDING" and first["signoffs"]["collected"] == 1, first
        _err(_decide(c, a1, aid, video_sha, content_version=2), 409, "DUPLICATE_APPROVER")
        one = _ok(_start(c, author, job["job_id"]))
        assert one["status"] == "HELD" and one["reason"] == "APPROVAL_NOT_GO" and one["workflow_id"] is None, one
        assert mock.inserted == before
        go = _ok(_decide(c, a2, aid, video_sha, content_version=2))
    else:
        go = first
    if go["decision"] == "PENDING" and go["signoffs"]["financial_review_required"]:
        # regulated (financial) content: two content sign-offs are not enough without the financial reviewer
        assert "a financial_reviewer sign-off" in go["signoffs"]["missing"], go["signoffs"]
        fin_held = _ok(_start(c, author, job["job_id"]))
        assert fin_held["status"] == "HELD" and fin_held["reason"] == "APPROVAL_NOT_GO", fin_held
        assert mock.inserted == before
        go = _ok(_decide(c, f"{cid}:fin@{brand}", aid, video_sha, content_version=2))
        assert go["capacity"] == "financial", go
    assert go["decision"] == "GO" and go["receipt"]["synthetic"] is True, go["signoffs"]
    view = _ok(c.get(f"/sandbox/v1/approvals/{aid}/signoffs", headers=H(a1)))
    assert view["publish_authorization"] == {"authorized": True, "reason": None}, view
    # 4. Lane J start (Idempotency-Key) -> PublicationWorkflow on Temporal through the sole gate
    key = f"m39e-start-{tag}-{uuid.uuid4()}"
    out = _ok(_start(c, author, job["job_id"], key))
    assert out["status"] == "COMPLETED" and out["dispatch"] == "inprocess" and out["workflow_id"], out
    assert out["outcome"]["state"] == "PUBLISHED" and out["job"]["state"] == "PUBLISHED", out
    assert out["synthetic"] is True and out["live_publishing_enabled"] is False
    # 5. mock resumable upload of the rendered bytes, verified synthetic receipt, reconcile
    rc = out["job"]["receipt"]
    assert rc["synthetic"] is True and rc["verified"] == "VERIFIED", rc
    ref = out["job"]["platform_ref"]
    assert mock.inserted == before + 1 and mock.videos[ref]["_sha256"] == video_sha
    assert mock.videos[ref]["status"]["containsSyntheticMedia"] is True
    assert mock.videos[ref]["status"]["privacyStatus"] == "private"
    # reconcile: the stored job agrees with the verified receipt; a PUBLISHED job is final (nothing to reconcile)
    got = _ok(c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}", headers=H(author)))
    assert got["state"] == "PUBLISHED" and got["platform_ref"] == ref and got["receipt"]["verified"] == "VERIFIED"
    _err(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)), 409,
         "NOT_RECONCILABLE")
    # 6. replay: same key -> stored response; new key -> ALREADY_PUBLISHED; execute -> no second upload
    again = _ok(_start(c, author, job["job_id"], key))
    assert again == out
    other = _ok(_start(c, author, job["job_id"]))
    assert other["status"] == "ALREADY_PUBLISHED" and other["workflow_id"] is None
    assert _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)))["state"] == \
        "PUBLISHED"
    assert mock.inserted == before + 1
    with admin_engine.connect() as conn:
        sess = conn.execute(text("SELECT state, confirmed_bytes, total_bytes FROM youtube_upload_sessions WHERE"
                                 " job_id=:j"), {"j": job["job_id"]}).all()
        pr = conn.execute(text("SELECT decision, synthetic, mode FROM publish_records WHERE idempotency_key LIKE :k"),
                          {"k": f"pub:{job['job_id']}:%"}).all()
    assert len(sess) == 1 and sess[0][0] == "COMPLETE" and sess[0][1] == sess[0][2], sess
    assert pr == [("ALLOW", True, "sandbox")], pr
    hist = [e["event"] for e in _ok(c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}/history",
                                          headers=H(author)))["items"]]
    assert hist.count("published") == 1 and hist.count("attempt_started") == 1, hist
    return {"job": out["job"], "approval_id": aid, "ref": ref, "receipt": rc, "held_job": j0["job_id"]}


# ======================================================================================================================
# A. YouTube Short, end to end
# ======================================================================================================================
def test_a_youtube_short_end_to_end(c, world, admin_engine):
    acct = world["yt"][A_YT][2]
    author = f"{CA}:author@{A_YT}"
    # 1. mock OAuth connection; tokens only in the encrypted vault
    st, conn_view = _connect(c, acct, author)
    toks = list(world["mock"].refresh_tokens) + list(world["mock"].access_tokens)
    with admin_engine.connect() as a:
        blobs = b"".join(bytes(x[0]) for x in a.execute(text(
            "SELECT ciphertext FROM platform_token_vault WHERE tenant_id=:t"), {"t": CA}).all())
        sess = a.execute(text("SELECT code_verifier, outcome FROM youtube_oauth_sessions WHERE state_sha256=:h"),
                         {"h": hashlib.sha256(st["state"].encode()).hexdigest()}).one()
    assert toks and blobs and not any(t.encode() in blobs for t in toks)
    assert sess == (None, "CONNECTED")
    health = _ok(c.get(f"/sandbox/v1/youtube/accounts/{acct}/health", headers=H(author)))
    assert health["healthy"] and health["readiness"] == "SANDBOX_PUBLISH_READY", health
    assert not any(t in str(health) for t in toks)

    # 2. mock production run: OpenAI-role tasks answered by the mock provider, script, narration stage, approval queue
    run = _run(c, A_YT, "shorts", 1)
    stages = {s["index"]: s for s in run["stages"]}
    assert run["run_status"] == "AWAITING_APPROVAL" and run["workflow_id"] == "W09", run["run_status"]
    assert run["ai"]["effective_mode"] == "mock" and run["ai"]["real_spent_microcredits"] == 0
    p6 = stages[6]["provenance"]
    assert stages[6]["status"] == "PASS" and p6["kind"] == "mock" and p6["synthetic"] is True, p6
    assert p6.get("ai_generated") is False, p6
    assert stages[13]["status"] == "PASS", stages[13]["reason"]
    assert stages[16]["status"] == "WAITING" and "AWAITING_INDEPENDENT_APPROVAL" in stages[16]["reason"]
    payload, payload_sha = _script_of(c, A_YT, run)
    item = next(i for i in _ok(c.get("/sandbox/v1/approvals", headers=H(f"{CA}:appr1@{A_YT}")))["items"]
                if i["approval_id"] == run["waiting_for"]["approval_id"])
    assert item["asset_hash"] == payload_sha  # the approval request is bound to the generated script

    # 3. narration (mock speech provider) -> Lane F composer youtube_short (small render profile)
    sections = _sections(payload, want=3)
    narr = _narrate(c, A_YT, sections, "a", "W09")
    req = {"format": "youtube_short", "scale": 8, "fps": 8,
           "script": {"script_id": f"m39e-a-{uuid.uuid4().hex[:8]}", "title": "Plan the trade before you place it",
                      "brand_name": "M39 E2E A", "cta": "Follow for more", "sections": sections,
                      "source_refs": [f"approval:{item['approval_id']}"]},
           "narration": [{k: n[k] for k in ("section_index", "asset_sha256", "provider_id")} for n in narr]}
    res = _render(c, A_YT, req)
    assert res["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS"), res.get("validation")
    assert res["publish"] == "BLOCKED" and res["approval_effect"] == "NONE" and res["synthetic"] is True
    v = res["validation"]["video"]
    assert v["probe"]["video_codec"] == "h264" and v["decoded"] is True and v["subtitle_sync"]["in_sync"] is True, v
    assert res["narration_aligned"] is True and res["cues"] >= len(sections)
    roles = {a["role"] for a in res["assets"]}
    assert {"video", "srt", "vtt", "thumbnail", "storyboard", "audio_mix"} <= roles, roles
    th = res["validation"]["thumbnail"]
    assert th["verdict"] != "FAIL", th
    from PIL import Image

    tok = _ok(c.post(f"/sandbox/v1/creative/production/artifacts/{_asset(res, 'thumbnail')['asset_sha256']}/access",
                     headers=H(author), json={"brand_id": A_YT, "ttl_s": 60}))["token"]
    img = c.get("/sandbox/v1/creative/production/artifacts/content", params={"token": tok})
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (1080, 1920)
    srt = c.get(f"/sandbox/v1/creative/assets/{_asset(res, 'srt')['asset_sha256']}/download?brand_id={A_YT}",
                headers=H(author))
    assert srt.status_code == 200 and "-->" in srt.text
    video = _asset(res, "video")
    assert video["asset_sha256"] == res["primary_sha256"]

    # 4-6. approval -> start on Temporal -> mock resumable upload -> receipt -> reconcile -> replay
    content = _yt_content("short_video", res["duration_ms"], "Plan the trade before you place it (synthetic)")
    out = _publish_chain(c, world, admin_engine, brand=A_YT, account=acct, run=run, video_sha=video["asset_sha256"],
                         content=content, tag="a-short")
    world["a"] = out


# ======================================================================================================================
# B. Long-form video + presenter path + analytics proposals
# ======================================================================================================================
def test_b_long_form_presenter_publish_and_analytics_proposals(c, world, admin_engine):
    acct = world["yt"][A_YT][3]
    author = f"{CA}:author@{A_YT}"
    _connect(c, acct, author)
    run = _run(c, A_YT, "longform", 2)
    assert run["run_status"] == "AWAITING_APPROVAL" and run["workflow_id"] == "W08", run["run_status"]
    payload, _sha = _script_of(c, A_YT, run)
    # presenter first, then points long enough for the 61 s long-form minimum (estimated at 2.5 words/s)
    sections = _sections(payload, want=6, min_words=32)
    sections[0] = {**sections[0], "kind": "presenter", "speaker": "Sandbox presenter", "speaker_title": "Synthetic"}
    narr = _narrate(c, A_YT, sections[:1], "b", "W08")
    # HeyGen (mock) driven by the stored narration (external audio, HeyGen v3 audio_asset_id route; mock only)
    pv = _ok(c.post("/sandbox/v1/creative/video/presenter", headers=H(author), json={
        "brand_id": A_YT, "provider_id": "mock", "workflow_id": "W08", "submit": True,
        "video": {"task_id": "m39e-b-presenter-0", "script": sections[0]["text"][:1400], "avatar_id": "mock-avatar",
                  "voice_id": "mock-voice", "aspect_ratio": "16:9", "use": "long_form_intro",
                  "audio_sha256": narr[0]["asset_sha256"], "audio_duration_ms": narr[0]["duration_ms"],
                  "audio_provider": "mock"}}))
    assert pv["decision"] == "ALLOW" and pv["synthetic"] is True and pv["provider_generated_video"] is False, pv
    clip = (pv.get("job") or {}).get("asset_sha256") or (pv.get("asset") or {}).get("sha256")
    assert clip, pv
    req = {"format": "presenter_long", "scale": 16, "fps": 4, "presenter_route": "external_audio_lipsync",
           "script": {"script_id": f"m39e-b-{uuid.uuid4().hex[:8]}", "title": "Risk management, step by step",
                      "brand_name": "M39 E2E A", "cta": "Subscribe for the next lesson", "sections": sections},
           "presenter_clips": [{"section_index": 0, "asset_sha256": clip, "provider_id": "mock",
                                "avatar_id": "mock-avatar"}]}
    res = _render(c, A_YT, req)
    assert res["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS"), res.get("validation")
    pres = res["presenter"]
    assert pres["route"] == "external_audio_lipsync" and pres["lip_sync_claimed"] is False, pres
    assert "NOT verified" in pres["lip_sync_note"]
    assert res["validation"]["video"]["decoded"] is True and res["duration_ms"] >= 61_000, res["duration_ms"]
    assert res["validation"]["thumbnail"]["verdict"] != "FAIL", res["validation"]["thumbnail"]
    thumb = _asset(res, "thumbnail")
    from PIL import Image

    tok = _ok(c.post(f"/sandbox/v1/creative/production/artifacts/{thumb['asset_sha256']}/access",
                     headers=H(author), json={"brand_id": A_YT, "ttl_s": 60}))["token"]
    img = c.get("/sandbox/v1/creative/production/artifacts/content", params={"token": tok})
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (1280, 720)
    content = _yt_content("long_video", res["duration_ms"], "Risk management, step by step (synthetic)",
                          thumbnail_sha256=thumb["asset_sha256"], thumbnail_mime=thumb["mime_type"])
    out = _publish_chain(c, world, admin_engine, brand=A_YT, account=acct, run=run, video_sha=res["primary_sha256"],
                         content=content, tag="b-long")
    assert out["receipt"]["thumbnail"] == "SET", out["receipt"]

    # analytics ingestion: PROPOSED proposals only, never applied; a missing metric is "not reported", never 0
    mock = world["mock"]
    mock.analytics_rows = {"views": 400, "likes": 12, "averageViewDuration": 70}
    snap = _ok(c.post(f"/sandbox/v1/youtube/accounts/{acct}/analytics/ingest", headers=H(author),
                      json={"start": "2026-11-01", "end": "2026-11-30"}), 201)
    assert snap["metrics"]["views"] == 400 and snap["metrics"]["comments"] is None
    assert snap["availability"]["comments"] == "NOT_REPORTED"
    mock.analytics_rows = {"views": 150, "likes": 13, "averageViewDuration": 40}
    _ok(c.post(f"/sandbox/v1/youtube/accounts/{acct}/analytics/ingest", headers=H(author),
               json={"start": "2026-12-01", "end": "2026-12-21"}), 201)
    q = {"current_start": "2026-12-01", "current_end": "2026-12-21", "previous_start": "2026-11-01",
         "previous_end": "2026-11-30"}
    pr = _ok(c.get(f"/sandbox/v1/youtube/accounts/{acct}/analytics/proposals", headers=H(author), params=q))
    assert pr["status"] == "PROPOSED" and pr["applied"] is False and pr["requires_human_approval"] is True, pr
    assert pr["proposals"] and "comments" in pr["not_reported"]
    with admin_engine.connect() as a:
        stored = a.execute(text("SELECT metrics->'comments' FROM youtube_analytics_snapshots s JOIN youtube_connections"
                                " y USING (connection_id) WHERE y.account_id=:a"), {"a": acct}).scalars().all()
    assert stored and all(x is None for x in stored)  # JSON null, never 0


# ======================================================================================================================
# C. WhatsApp
# ======================================================================================================================
def test_c_whatsapp_manual_work_order_is_the_default_and_reconciles(c, world, admin_engine):
    acct = world["wa"]["manual"]
    author, appr = f"{CA}:author@{A_WA}", f"{CA}:appr1@{A_WA}"
    wamock = world["wamock"]
    run = _run(c, A_WA, "whatsapp", 3)
    assert run["run_status"] == "AWAITING_APPROVAL", run["run_status"]
    payload, sha = _script_of(c, A_WA, run)
    assert hashlib.sha256(payload.encode("utf-8")).hexdigest() == sha
    aid = run["waiting_for"]["approval_id"]
    content = {"text": payload, "media_type": "none"}
    j0 = _ok(_submit(c, author, acct, sha, content, version=1), 201)
    held = _ok(c.post(f"/sandbox/v1/publishing/jobs/{j0['job_id']}/execute", headers=H(author)))
    assert held["state"] == "HELD" and held["last_code"] == "APPROVAL_REQUIRED", held
    _ok(c.post(f"/sandbox/v1/publishing/jobs/{j0['job_id']}/cancel", headers=H(author), json={"reason": "no approval"}))
    _err(_decide(c, author, aid, sha), 409, "SELF_APPROVAL")
    assert _ok(_decide(c, appr, aid, sha))["decision"] == "GO"  # single_independent brand: one human
    job = _ok(_submit(c, author, acct, sha, content, version=2, approval_id=aid), 201)
    ex = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)))
    assert ex["state"] == "RECONCILE_REQUIRED" and ex["last_code"] == "MANUAL_WORK_ORDER_ISSUED", ex
    led = _ok(c.get(f"/sandbox/v1/whatsapp/accounts/{acct}/ledger", headers=H(f"{CA}:badmin@{A_WA}")))["items"]
    assert led[0]["state"] == "MANUAL_WORK_ORDER" and led[0]["detail"]["work_order"]["sent"] is False
    assert not any(s["key"].startswith(f"wa:{job['job_id']}") for s in wamock.sent)  # nothing reached a gateway
    still = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)))
    assert still["state"] == "RECONCILE_REQUIRED"  # no receipt yet: never assumed published
    url = "https://whatsapp.com/channel/0029VaSyntheticM39E/7"
    body = {"placement_url": url, "observed_at": datetime.now(UTC).isoformat(), "asset_sha256": sha,
            "synthetic": True}
    _err(c.post(f"/sandbox/v1/whatsapp/jobs/{job['job_id']}/manual-receipt", headers=H(author),
                json={**body, "synthetic": False}), 409, "LIVE_PUBLISHING_OFF")
    assert c.post(f"/sandbox/v1/whatsapp/jobs/{job['job_id']}/manual-receipt", headers=H(f"{CA}:bot@{A_WA}"),
                  json=body).status_code == 403
    _ok(c.post(f"/sandbox/v1/whatsapp/jobs/{job['job_id']}/manual-receipt", headers=H(author), json=body))
    done = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)))
    assert done["state"] == "PUBLISHED" and done["platform_ref"] == url
    assert done["receipt"]["source"] == "MANUAL_ADMIN_ATTESTED" and done["receipt"]["synthetic"] is True
    assert done["receipt"]["verified"] == "MANUAL_RECEIPT_MATCHED"


def test_c_whatsapp_experimental_ambiguous_send_holds_and_is_sent_exactly_once(c, world, admin_engine):
    acct = world["wa"]["exp"]
    wamock = world["wamock"]
    admin, author = f"{CA}:badmin@{A_WA}", f"{CA}:author@{A_WA}"
    W = "/sandbox/v1/whatsapp"
    _ok(c.put(f"{W}/accounts/{acct}/settings", headers=H(admin), json={
        "mode": "experimental", "engine": "baileys", "test_account": True, "destination_id": WA_CH,
        "destination_type": "channel", "reason": "m39 e2e experimental test account"}))
    _ok(c.post(f"{W}/accounts/{acct}/connect", headers=H(admin)))
    wamock.pair(CA, acct)
    assert _ok(c.get(f"{W}/accounts/{acct}/status", headers=H(admin)))["connection_state"] == "connected"
    data = b"Synthetic M39 e2e channel update: plan each trade before you place it."
    sha = _upload(c, author, A_WA, data)
    job = _ok(_submit(c, author, acct, sha, {"text": data.decode(), "media_type": "none"}), 201)
    wamock.next_send.append({"outcome": "AMBIGUOUS", "code": "SEND_TIMEOUT"})
    ex = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)))
    assert ex["state"] == "RECONCILE_REQUIRED" and ex["last_code"] == "GATEWAY_SEND_TIMEOUT", ex
    _err(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)), 409,
         "RECONCILIATION_REQUIRED")
    _err(c.post(f"{W}/accounts/{acct}/lease/switch", headers=H(admin),
                json={"engine": "wwebjs", "reason": "operator switch during the ambiguity"}), 409,
         "AMBIGUOUS_SEND_UNRESOLVED")
    wamock.next_lookup.append({"found": None, "code": "NOT_FOUND_IN_RECENT_HISTORY"})
    hold = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)))
    assert hold["state"] == "RECONCILE_REQUIRED" and hold["last_code"].startswith("RECONCILE_UNRESOLVED:HOLD_FOR_HUMAN")
    wamock.next_lookup.append({"found": True, "message_id": "MSG-M39E-RECONCILED"})
    done = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)))
    assert done["state"] == "PUBLISHED" and done["platform_ref"] == "MSG-M39E-RECONCILED"
    assert done["receipt"]["synthetic"] is True
    assert len([s for s in wamock.sent if s["key"].startswith(f"wa:{job['job_id']}")]) == 1  # exactly once
    assert _ok(c.get(f"{W}/accounts/{acct}/lease", headers=H(admin)))["unresolved_ambiguous"] == []


@pytest.mark.parametrize("platform,code", [("instagram", "PLATFORM_DISABLED"), ("facebook", "PLATFORM_CLOSED"),
                                           ("telegram", "PLATFORM_CLOSED"), ("x", "PLATFORM_DISABLED"),
                                           ("website", "WEBSITE_SCOPE_PENDING")])
def test_c_disabled_platforms_provably_deny(c, world, platform, code):
    acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{CA}:admin"), json={
        "brand_id": A_WA, "platform": platform, "handle": f"m39e-{platform}", "display_name": f"m39e {platform}",
        "property_id": PROP[A_WA], "timezone": "UTC"}), 201)
    built = code == "PLATFORM_CLOSED"  # Mission 48: Telegram and Facebook have an adapter; a Super Admin has not opened them
    assert acc["status"] == ("draft" if built else "disabled"), acc
    author = f"{CA}:author@{A_WA}"
    sha = hashlib.sha256(f"m39e-{platform}".encode()).hexdigest()
    _err(_submit(c, author, acc["account_id"], sha, {"text": "x", "media_type": "none"}), 403, code)
    _err(c.post(f"/sandbox/v1/youtube/accounts/{acc['account_id']}/oauth/start", headers=H(author), json={}), 422 if built else 403,
         "NOT_A_YOUTUBE_ACCOUNT" if built else code)
    caps = _ok(c.get("/sandbox/v1/publishing/capabilities", headers=H(author)))
    assert platform in caps["disabled_platforms"]


# ======================================================================================================================
# D. Multi-client publishing isolation (three clients)
# ======================================================================================================================
def test_d_three_clients_publishing_isolation(c, world, admin_engine):
    jobs, approvals = {}, {}
    for brand in (A_YT, B_YT, C_YT):
        cid = TENANT[brand]
        author = f"{cid}:author@{brand}"
        acct = world["yt"][brand][0]
        _connect(c, acct, author)
        sha = _upload(c, author, brand, os.urandom(CHUNK_QUANTUM + 17))
        approvals[brand] = _fixture_approval(admin_engine, cid, brand, sha, author)
        jobs[brand] = _ok(_submit(c, author, acct, sha, _yt_content("long_video", 70_000, f"{cid} weekly notes"),
                                  approval_id=approvals[brand]), 201)
    ja, jb = jobs[A_YT]["job_id"], jobs[B_YT]["job_id"]
    a_pub, a_appr = f"{CA}:author@{A_YT}", f"{CA}:appr1@{A_YT}"
    # client A cannot read, start, cancel or approve client B's job/account (404 / zero rows)
    for path in (f"/sandbox/v1/publishing/jobs/{jb}", f"/sandbox/v1/publishing/jobs/{jb}/history",
                 f"/sandbox/v1/youtube/accounts/{world['yt'][B_YT][0]}/health"):
        assert c.get(path, headers=H(a_pub)).status_code == 404, path
    assert _start(c, a_pub, jb).status_code == 404
    assert c.post(f"/sandbox/v1/publishing/jobs/{jb}/execute", headers=H(a_pub)).status_code == 404
    assert c.post(f"/sandbox/v1/publishing/jobs/{jb}/cancel", headers=H(a_pub), json={"reason": "not mine"}
                  ).status_code == 404
    sha_b = jobs[B_YT]["asset_sha256"]
    _err(_decide(c, a_appr, approvals[B_YT], sha_b), 404, "NOT_FOUND")
    assert jb not in {j["job_id"] for j in _ok(c.get("/sandbox/v1/publishing/jobs", headers=H(a_pub)))["items"]}
    assert all(x["account_id"] not in (world["yt"][B_YT][0], world["yt"][C_YT][0])
               for x in _ok(c.get("/sandbox/v1/youtube/connections", headers=H(a_pub)))["items"])
    for cid in (CB, CC):  # forced RLS: client A's session sees zero rows of the others
        assert c.get(f"/sandbox/v1/clients/{cid}", headers=H(f"{CA}:admin")).status_code in (403, 404)
    # account scope inside one client: the scoped member acts on its account only
    scoped = f"{CA}:scoped"
    other_acct = world["yt"][A_YT][1]
    other_sha = _upload(c, a_pub, A_YT, os.urandom(CHUNK_QUANTUM + 19))
    j_other = _ok(_submit(c, a_pub, other_acct, other_sha, _yt_content("long_video", 70_000, "A second channel")),
                  201)
    _err(_submit(c, scoped, other_acct, _upload(c, a_pub, A_YT, os.urandom(901)),
                 _yt_content("long_video", 70_000, "not my channel")), 403, "ACCOUNT_SCOPE_DENIED")
    for path in ("", "/history"):
        _err(c.get(f"/sandbox/v1/publishing/jobs/{j_other['job_id']}{path}", headers=H(scoped)), 403,
             "ACCOUNT_SCOPE_DENIED")
    _err(_start(c, scoped, j_other["job_id"]), 403, "ACCOUNT_SCOPE_DENIED")
    assert {j["account_id"] for j in _ok(c.get("/sandbox/v1/publishing/jobs", headers=H(scoped)))["items"]} <= \
        {SCOPED_ACCOUNT}
    assert _ok(c.get(f"/sandbox/v1/publishing/jobs/{ja}", headers=H(scoped)))["job_id"] == ja
    # platform admin: audited reads and an authority-removing cancel only; never start or approve
    pa = "padmin"
    listed = _ok(c.get(f"/sandbox/v1/publishing/jobs?tenant_id={CB}", headers=H(pa)))["items"]
    assert jb in {j["job_id"] for j in listed} and all(j["account_id"] != world["yt"][A_YT][0] for j in listed)
    assert _ok(c.get("/sandbox/v1/publishing/jobs", headers=H(pa)))["items"] == []  # own (operator) tenant
    assert _start(c, pa, jb).status_code in (403, 404)
    assert c.post(f"/sandbox/v1/publishing/jobs/{jb}/execute?tenant_id={CB}", headers=H(pa)).status_code in (403, 404)
    assert _decide(c, pa, approvals[B_YT], sha_b).status_code in (403, 404)
    assert _q(admin_engine, "SELECT decision FROM approvals WHERE approval_id=:a", a=uuid.UUID(approvals[B_YT])) == \
        "PENDING"
    cancel = _ok(c.post(f"/sandbox/v1/publishing/jobs/{jb}/cancel?tenant_id={CB}", headers=H(pa),
                        json={"reason": "platform safety stop (m39 e2e)"}))
    assert cancel["state"] == "CANCELLED"
    with admin_engine.connect() as a:
        acts = a.execute(text("SELECT tenant_id, event->'detail'->>'action' FROM audit_log WHERE"
                              " event->'envelope'->>'event_type'='platform.publishing_access' AND tenant_id IN"
                              " (:op, :b)"), {"op": OP, "b": CB}).all()
    assert {"jobs.list", "jobs.cancel"} <= {x[1] for x in acts if x[0] == OP}
    assert {"jobs.list", "jobs.cancel"} <= {x[1] for x in acts if x[0] == CB}  # audited in both chains
    # zero rows across clients in the publication tables
    with admin_engine.connect() as a:
        mixed = a.execute(text("SELECT count(*) FROM publication_jobs j JOIN social_accounts s ON s.account_id ="
                               " j.account_id WHERE j.tenant_id <> s.tenant_id")).scalar()
    assert mixed == 0
    for brand in (A_YT, C_YT):
        assert _ok(c.get(f"/sandbox/v1/publishing/jobs/{jobs[brand]['job_id']}",
                         headers=H(f"{TENANT[brand]}:author@{brand}")))["state"] == "PENDING"


# ======================================================================================================================
# E. Failure and security
# ======================================================================================================================
def test_e_unauthorized_actor_denied(c, world):
    job = world["a"]["job"]["job_id"]
    assert c.get(f"/sandbox/v1/publishing/jobs/{job}").status_code == 401
    assert _start(c, f"{CA}:viewer@{A_YT}", job).status_code == 403  # client principal
    _err(_start(c, f"{CA}:bot@{A_YT}", job), 403, "HUMAN_REQUIRED")  # workload identity
    assert _start(c, f"{CA}:appr1@{A_YT}", job).status_code == 403  # approver is not a publisher
    assert _start(c, f"{CB}:author@{B_YT}", job).status_code == 404  # another client
    _err(c.post(f"/sandbox/v1/youtube/accounts/{world['yt'][A_YT][4]}/oauth/start", headers=H(f"{CA}:bot@{A_YT}"),
                json={}), 403, "HUMAN_REQUIRED")


def test_e_unapproved_paid_call_denied(c, world, db, settings, admin_engine):
    from datetime import date as _date

    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.connectors.adapters import elevenlabs_adapter as el

    assert os.environ.get("BN_PROVIDER_REAL_ENABLED", "0") in ("", "0")
    before = _q(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'")
    # the voiceover route asked for ElevenLabs: held before any request (no consent, no route, flag off)
    b = _ok(c.post("/sandbox/v1/creative/voiceover/prepare", headers=H(f"{CA}:author@{A_YT}"), json={
        "brand_id": A_YT, "task_id": "m39e-e-el", "segments": [{"text": "Plan every trade before you place it."}],
        "workflow_id": "W09", "provider_id": "elevenlabs", "language": "en", "submit": True}))
    assert b["checks"].get("placeholder") is True and b["checks"].get("voice_generated") is False, b["checks"]
    assert all(t.get("decision") != "ALLOW" for t in b["provider_tasks"]), b["provider_tasks"]
    # the sole gateway refuses a real provider request outright (nothing constructed, nothing sent)
    cfg = el.elevenlabs_config_from({"providers": {"elevenlabs": {"enabled": True, "voice_ids": {"en": "testVoiceEn"}}}},
                                    environ={})
    cons = {"testVoiceEn": vo.VoiceConsent(
        voice_id="testVoiceEn", consent_ref="consent-m39e-test-only", subject="provider_library",
        recorded_by="Synthetic Owner", brands=(A_YT,), languages=("en",), allowed_uses=("narration",),
        expires_on=_date.today() + timedelta(days=5))}
    prep = vo.prepare_narration(vo.NarrationTask(task_id="m39e-e-nar", script="Diversification spreads risk."),
                                tenant_id=CA, brand_id=A_YT, correlation_id="corr-m39e", config=cfg, consents=cons,
                                run_id="m39e-e")[0]
    assert prep.status == "PREPARED", prep.reason
    gw = ProviderGateway(db, settings)
    p = Principal(actor_id="m39e-a-author", roles=frozenset({"publisher", "brand_editor"}), human=True,
                  scope=Scope(tenant_id=CA, brand_id=A_YT, property_id=PROP[A_YT]))
    out = gw.execute(p, p.scope, prep.request)
    assert out.reason == "PROVIDER_NOT_APPROVED" and out.decision.value != "ALLOW", out
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {}
    # a production run asking for real AI execution falls back to deterministic output: zero real spend
    v = _run(c, A_WA, "whatsapp", 9, ai_mode="real")
    assert v["ai"]["requested_mode"] == "real" and v["ai"]["effective_mode"] == "deterministic", v["ai"]
    assert v["ai"]["real_spent_microcredits"] == 0 and v["ai"]["real_gate_refusals"]
    assert _q(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'") == before


def test_e_unapproved_production_action_and_synthetic_evidence_denied(c, world):
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Decision, Scope
    from brain_nexus.core.evidence import validate_gate_evidence
    from brain_nexus.core.production import HumanReleaseApproval, authorize_production_action

    rc = world["a"]["receipt"]
    sha = world["a"]["job"]["asset_sha256"]
    p = Principal(actor_id="m39e-a-author", roles=frozenset({"publisher"}), human=True,
                  scope=Scope(tenant_id=CA, brand_id=A_YT, property_id=PROP[A_YT]))
    # the scenario A receipt is synthetic: it can never satisfy a gate
    assert validate_gate_evidence([rc]) == (False, "SYNTHETIC_EVIDENCE")
    for action in ("release_go", "canary"):
        assert authorize_production_action(p, action, asset_sha256=sha, approval=None, evidence=[rc]) == (
            Decision.DENY, "APPROVAL_REQUIRED")
    # the scenario A approval is a synthetic sandbox sign-off: never a production release approval
    syn = HumanReleaseApproval(approval_ref=world["a"]["approval_id"], approver_id="m39e-a-appr2-m39e-a-yt",
                               approver_role="release_human", human=True, asset_sha256=sha, decision="GO",
                               synthetic=True, expires_at=datetime.now(UTC) + timedelta(hours=1))
    assert authorize_production_action(p, "release_go", asset_sha256=sha, approval=syn, evidence=[rc]) == (
        Decision.DENY, "SYNTHETIC_APPROVAL")
    named = dataclasses.replace(syn, synthetic=False)
    assert authorize_production_action(p, "canary", asset_sha256=sha, approval=named, evidence=[rc]) == (
        Decision.DENY, "SYNTHETIC_EVIDENCE")


def test_e_forged_and_self_approval_refused_and_content_change_invalidates(c, world, admin_engine):
    mock = world["mock"]
    author, a1, a2 = f"{CA}:author@{A_YT}", f"{CA}:appr1@{A_YT}", f"{CA}:appr2@{A_YT}"
    acct = world["yt"][A_YT][4]
    _connect(c, acct, author)
    actor = TABLE[TOK[author]]["actor_id"]
    sha = _upload(c, author, A_YT, os.urandom(CHUNK_QUANTUM + 31))
    aid = _fixture_approval(admin_engine, CA, A_YT, sha, actor)
    job = _ok(_submit(c, author, acct, sha, _yt_content("long_video", 70_000, "Forged approval drill"),
                      approval_id=aid), 201)
    before = mock.inserted
    _err(_decide(c, author, aid, sha), 409, "SELF_APPROVAL")  # the requester can never sign
    # forged: a GO written directly (bypassing the decision function), "approved" by one human only
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE approvals SET decision='GO', approver_id=:x, approver_human=true,"
                          " approver_role='sandbox_approver' WHERE approval_id=:a"),
                     {"x": TABLE[TOK[a1]]["actor_id"], "a": uuid.UUID(aid)})
    forged = _ok(_start(c, author, job["job_id"]))
    assert forged["status"] == "HELD" and forged["reason"] == "INDEPENDENT_APPROVAL_INCOMPLETE", forged
    assert forged["workflow_id"] is None and mock.inserted == before
    # forged GO naming the requester itself
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE approvals SET approver_id=:x WHERE approval_id=:a"),
                     {"x": actor, "a": uuid.UUID(aid)})
    selfgo = _ok(_start(c, author, job["job_id"]))
    assert selfgo["status"] == "HELD" and selfgo["reason"] in ("SELF_APPROVAL", "INDEPENDENT_APPROVAL_INCOMPLETE")
    assert mock.inserted == before
    # content changed after approval invalidates the sign-offs
    sha2 = _upload(c, author, A_YT, os.urandom(CHUNK_QUANTUM + 33))
    aid2 = _fixture_approval(admin_engine, CA, A_YT, sha2, actor)
    assert _ok(_decide(c, a1, aid2, sha2))["decision"] == "PENDING"
    assert _ok(_decide(c, a2, aid2, sha2))["decision"] == "GO"
    job2 = _ok(_submit(c, author, acct, sha2, _yt_content("long_video", 70_000, "Changed after approval"),
                       approval_id=aid2), 201)
    sha3 = hashlib.sha256(os.urandom(64)).hexdigest()
    rev = _ok(c.post(f"/sandbox/v1/approvals/{aid2}/revision", headers=H(author, True),
                     json={"asset_hash": sha3, "expected_content_version": 1, "reason": "copy changed after GO"}))
    assert rev["previous_decision"] == "GO" and rev["decision"] == "PENDING" and rev["voided_signoffs"] >= 2, rev
    after = _ok(_start(c, author, job2["job_id"]))
    assert after["status"] == "HELD" and after["reason"] in ("APPROVAL_NOT_GO", "ASSET_HASH_MISMATCH"), after
    assert mock.inserted == before
    view = _ok(c.get(f"/sandbox/v1/approvals/{aid2}/signoffs", headers=H(a1)))
    assert view["publish_authorization"]["authorized"] is False and view["requirement"]["collected"] == 0


def test_e_duplicate_execution_never_double_publishes(c, world, admin_engine):
    mock = world["mock"]
    a = world["a"]
    author = f"{CA}:author@{A_YT}"
    job = a["job"]
    before = mock.inserted
    for _ in range(2):
        assert _ok(_start(c, author, job["job_id"]))["status"] == "ALREADY_PUBLISHED"
        assert _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)))["state"] == \
            "PUBLISHED"
    # the same billable work under a new job is refused before anything runs
    dup = _submit(c, author, job["account_id"], job["asset_sha256"], job["content"],
                  version=job["content_version"], approval_id=a["approval_id"])
    _err(dup, 409, "DUPLICATE_PUBLICATION")
    assert mock.inserted == before
    assert sum(1 for v in mock.videos.values() if v["_sha256"] == job["asset_sha256"]) == 1


def test_e_ambiguous_delivery_recovers_per_contract_by_human_resolve(c, world, admin_engine):
    mock = world["mock"]
    author, a1 = f"{CB}:author@{B_YT}", f"{CB}:appr1@{B_YT}"
    acct = world["yt"][B_YT][0]
    sha = _upload(c, author, B_YT, os.urandom(CHUNK_QUANTUM + 41))
    aid = _fixture_approval(admin_engine, CB, B_YT, sha, TABLE[TOK[author]]["actor_id"])
    assert _ok(_decide(c, a1, aid, sha))["decision"] == "GO"
    job = _ok(_submit(c, author, acct, sha, _yt_content("long_video", 70_000, "Ambiguous upload drill"),
                      approval_id=aid), 201)
    before = mock.inserted
    mock.fail_final_response, mock.fail_status_queries = 1, 10  # the provider stores it; nobody can tell
    # direct human execution (the Temporal reconcile loop of an ambiguous upload is covered by test_m39_yt_api)
    out = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)))
    assert out["state"] == "RECONCILE_REQUIRED" and out["last_code"] == "UPLOAD_OUTCOME_UNKNOWN", out
    assert mock.inserted == before + 1
    _err(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H(author)), 409,
         "RECONCILIATION_REQUIRED")
    still = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H(author)))
    assert still["state"] == "RECONCILE_REQUIRED"  # unresolved: held for a human, never re-uploaded
    mock.fail_status_queries = 0
    ref = next(k for k, v in mock.videos.items() if v["_sha256"] == sha)
    _err(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/resolve", headers=H(f"{CB}:bot@{B_YT}"),
                json={"published": True, "platform_ref": ref, "reason": "bot tries to resolve"}), 403,
         "HUMAN_PUBLISHER_REQUIRED")
    _err(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/resolve", headers=H(author),
                json={"published": True, "platform_ref": "ZZZZZZZZZZZ", "reason": "wrong id"}), 409,
         "PLATFORM_REF_NOT_CONFIRMED")
    done = _ok(c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/resolve", headers=H(author),
                      json={"published": True, "platform_ref": ref, "reason": "checked the test channel"}))
    assert done["state"] == "PUBLISHED" and done["platform_ref"] == ref and done["receipt"]["synthetic"] is True
    assert mock.inserted == before + 1  # recovered without a second upload


def test_e_revoked_youtube_token_cascade_pauses_and_reconnect_resumes(c, world, admin_engine):
    author, appr = f"{CA}:author@{A_YT}", f"{CA}:appr1@{A_YT}"
    acct = world["yt"][A_YT][5]
    _connect(c, acct, author)
    a = _ok(c.post("/sandbox/v1/automations", headers=H(author), json={
        "brand_id": A_YT, "name": "M39 E2E shorts", "template_id": "youtube_short",
        "settings": {"account_ids": [acct], "topic_rotation": ["Position sizing basics", "Stop-loss discipline"]}}),
        201)
    aid = a["automation_id"]
    v = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(author)))
    assert v["valid"], v
    ap = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(appr),
                    json={"note": "synthetic independent review"}))
    _ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(author),
               json={"status": "active", "expected_version": ap["version"]}))
    s = _ok(c.post(f"/sandbox/v1/automations/{aid}/schedules", headers=H(author), json={
        "kind": "daily", "spec": {"times": ["06:15"]}, "timezone": "UTC", "account_id": acct}), 201)
    sid = s["schedule_id"]

    def status():
        with admin_engine.connect() as conn:
            return conn.execute(text("SELECT status, status_reason FROM automation_schedules WHERE schedule_id=:s"),
                                {"s": sid}).one()

    assert tuple(status()) == ("active", None)
    rv = _ok(c.post(f"/sandbox/v1/youtube/accounts/{acct}/revoke", headers=H(author), json={"reason": "token leak drill"}))
    assert rv["status"] == "revoked"
    assert tuple(status()) == ("paused", "CASCADE:YOUTUBE_REVOKED")
    api = _ok(c.get(f"/sandbox/v1/automations/schedules/{sid}", headers=H(author)))
    assert api["schedule"]["status"] == "paused", api["schedule"]
    h = _ok(c.get(f"/sandbox/v1/youtube/accounts/{acct}/health", headers=H(author)))
    assert not h["healthy"] and any(b["code"] == "REVOKED" for b in h["blockers"])
    _connect(c, acct, author)  # the same channel reconnects (mock seed is tenant:account)
    assert tuple(status()) == ("active", None)
    with admin_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                              " event->'envelope'->>'event_type'='automation.schedule_auto_resumed' AND"
                              " event->'detail'->>'schedule_id'=:s"), {"t": CA, "s": sid}).scalar()
    assert n == 1


# ======================================================================================================================
# Module end: nothing real happened
# ======================================================================================================================
def test_zz_zero_real_publication_requests_or_spend(world, admin_engine):
    tenants = [CA, CB, CC]
    real_pub = _q(admin_engine, "SELECT count(*) FROM publish_records WHERE synthetic = false"
                                " AND (decision = 'ALLOW' OR delivery_ref IS NOT NULL)")
    assert real_pub == 0
    assert _q(admin_engine, "SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t) AND decision = 'ALLOW'"
                            " AND synthetic = false", t=tenants) == 0
    ours = _q(admin_engine, "SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t) AND decision = 'ALLOW'",
              t=tenants)
    assert ours >= 4  # A, B, C (manual, experimental), E: every one synthetic
    assert _q(admin_engine, "SELECT count(*) FROM provider_requests WHERE tenant_id = ANY(:t) AND synthetic = false",
              t=tenants) == 0
    assert _q(admin_engine, "SELECT count(*) FROM provider_requests WHERE synthetic = false") == world["real_pr_before"]
    assert _q(admin_engine, "SELECT count(*) FROM provider_requests WHERE tenant_id = ANY(:t) AND"
                            " provider_id <> 'mock'", t=tenants) == 0
    assert _q(admin_engine, "SELECT count(*) FROM publication_jobs WHERE tenant_id = ANY(:t) AND synthetic = false",
              t=tenants) == 0
    with admin_engine.connect() as c:
        spend_cols = {r[0] for r in c.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name='spend_reservations'"))}
    if "synthetic" in spend_cols:
        assert _q(admin_engine, "SELECT count(*) FROM spend_reservations WHERE tenant_id = ANY(:t) AND"
                                " synthetic = false", t=tenants) == 0
    assert _q(admin_engine, "SELECT coalesce(sum(cost_microcredits), 0) FROM provider_requests WHERE"
                            " tenant_id = ANY(:t) AND synthetic = false", t=tenants) == 0
