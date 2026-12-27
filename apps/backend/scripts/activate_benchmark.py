"""One guided command for the real benchmark (Mission 44, operator OP-11/OP-13, beyond RC4). Sends nothing, costs nothing.

  ./dev.sh activate-benchmark --new      copy the empty approval file to .local/benchmark_approval.json
  ./dev.sh activate-benchmark --read-accounts   HUMAN ONLY, free: read plan, voices, avatar list and HeyGen's own prices
  ./dev.sh activate-benchmark --presenters      offline: the three recommended presenters again
  ./dev.sh activate-benchmark --previews        offline: a local page with the pictures (.local/presenter-previews.html)
      --root PATH   with one of these three, from a worktree: use the .env and the .local folder of the main project
  ./dev.sh activate-benchmark --check    read only, offline: what is still missing, and what the stage can cost
  ./dev.sh activate-benchmark --missing-clip FILM --scene u02 --most-usd 0.90 [--show]
                                         HUMAN ONLY (--show: reads only): one missing presenter clip (scripts/missing_clip.py)
  ./dev.sh activate-benchmark --stop     anyone: stop all paid orders of this client now
  ./dev.sh activate-benchmark            HUMAN ONLY: record every decision, in order, each with a typed sentence

``mode`` in the approval file (PROPOSED ADR-0072):

* ``development``  paid tests on this computer for an internal test client. The owner alone decides, with ONE typed
                 sentence, after the rights, prices, models and limits are shown; the owner may also be the operator. At
                 most USD 10 per provider and USD 40 together over all development tests ever made here. It stops by itself.
                 The prices are verified by the owner only (independent verification PENDING): no result is gate evidence.
* ``staging``      the independent three-person walk below, unchanged.

The approval file holds the answers (no key, no password) and approves nothing by itself. The command refuses with ONE
full list while an answer is missing. In ``staging`` mode it then writes the local configuration once and records, with the
same functions as ``./dev.sh openai|elevenlabs|heygen|cloudinary owner-verify|authorize|billing-approve|go``:

  1. the owner: the right to use the voices and the avatar;
  2. the owner: the prices are checked, the four providers may be used for this test;
  3. the independent billing approver: the spending limits (never the owner, never the operator);
  4. the owner: GO for one stage (24 hours), given to the operator.

A decision that is already recorded and still valid is not asked again, so the billing approver can come later. An AI or CI
session is refused by the same guard as the single commands. The keys in .env are only checked for presence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

EXIT_OK, EXIT_REFUSED = 0, 2
TEMPLATE = BACKEND / "config" / "benchmark_approval.example.json"
PROVIDERS = ("openai", "elevenlabs", "heygen", "cloudinary")
KEYS = {"openai": ("OPENAI_API_KEY",), "elevenlabs": ("ELEVENLABS_API_KEY",), "heygen": ("HEYGEN_API_KEY",),
        "cloudinary": ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")}
MICRO = Decimal(1_000_000)
# engine -> (model id, pinned resolution, routing purpose, field of the approval file, units per priced unit)
HEYGEN = {"avatar_6": ("heygen-avatar-6", "1080p", "presenter_premium", "avatar_6_per_second", 1),
          "avatar_3": ("avatar_iii", "1080p", "presenter_economy", "avatar_3_per_second", 1),
          "video_1": ("heygen-video-1", "768p", "generated_clip", "video_1_per_second", 1),
          "hyperframes": ("hyperframes-render", "1080p", "motion_graphics", "hyperframes_per_minute", 60)}
PIECE_STEPS = {"presenter_engine": ("avatar_3", "avatar_6"), "broll": ("picture", "video_1"), "motion": ("hyperframes", "own")}
NEEDED = {"smoke": ("avatar_6",), "full": ("avatar_6", "avatar_3", "video_1", "hyperframes")}
# the language model that writes the scripts: field of the approval file -> published price in USD
TEXT_PRICES = {"openai_script_input_per_million_tokens": 2.00, "openai_script_output_per_million_tokens": 10.00}
MODES = ("development", "staging")
KEPT_KEYS = "existing keys kept, owner decision 2026-12-25; exposure risk known"
SCRIPT = "script_writing"
NO_MONEY = 1  # Cloudinary's free plan costs nothing; a limit has to be positive, so it is one millionth of a dollar


class Incomplete(Exception):
    def __init__(self, missing: list[str]):
        super().__init__("; ".join(missing))
        self.missing = missing


def _local(name: str) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return REPO_ROOT / ".local" / name


def approval_path(environ: Any) -> Path:
    raw = environ.get("BN_BENCHMARK_APPROVAL")
    return Path(raw) if raw else _local("benchmark_approval.json")


def _micro(v: Any, per: int = 1) -> int | None:
    """USD -> microcredits per unit, rounded up. None: not given or not a sensible price."""
    if v is None or isinstance(v, bool) or v == "":
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    if not d.is_finite() or not 0 < d <= 100:
        return None
    return int((d * MICRO / per).to_integral_value(rounding="ROUND_CEILING"))


# ---- the answers -----------------------------------------------------------------------------------------------------
def prices_of(a: dict[str, Any]) -> tuple[dict[str, int], int]:
    p = a.get("prices") or {}
    out = {"openai_text": _script_most(p), "openai_image": _micro(p.get("openai_most_per_picture")),
           "elevenlabs": _micro(p.get("elevenlabs_per_1000_characters"), 1000),
           **{e: _micro(p.get(f), per) for e, (_m, _r, _p, f, per) in HEYGEN.items()}}
    step = p.get("heygen_billing_step_seconds")
    ok = isinstance(step, int) and not isinstance(step, bool) and 1 <= step <= 60
    return {k: v for k, v in out.items() if v is not None}, step if ok else 60


def script_model() -> str:
    from brain_nexus.media.benchmark.costs import PRICES

    return str(PRICES["openai_text"]["model_id"])


def _script_rate(p: dict[str, Any]) -> dict[str, Any] | None:
    """The owner's two prices of the script model as a rate for 1,000 tokens; ``None`` while one is missing."""
    per = [_micro(p.get(f), 1000) for f in TEXT_PRICES]
    if None in per:
        return None
    return {"provider_id": "openai", "model_id": script_model(), "version": f"owner-{p.get('checked_on') or 'undated'}",
            "unit": "1k_tokens", "source": "OWNER_VERIFIED", "input_microcredits_per_unit": per[0],
            "output_microcredits_per_unit": per[1]}


def _script_most(p: dict[str, Any]) -> int | None:
    from brain_nexus.connectors.gateway_policy import RateSnapshot
    from brain_nexus.media.benchmark.real import script_price

    r = _script_rate(p)
    return script_price(RateSnapshot(**r)) if r else None


def plan_of(a: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media.benchmark import costs

    prices, step = prices_of(a)
    lim = a.get("limits_usd") or {}
    caps = {k: v for k in ("openai", "elevenlabs", "heygen") if (v := _micro(lim.get(k))) is not None}
    return costs.benchmark_plan(a.get("stage") or "smoke", prices=prices, increment_s=step, ceilings=caps,
                                max_requests=costs.MAX_REQUESTS if a.get("mode") != "staging" else costs.GO_MAX_REQUESTS)


def most_line(a: dict[str, Any]) -> str:
    """The highest cost while answers are still missing: the figure the questions lead to. How HeyGen counts seconds is one
    of them; until it is answered every second counts here, and the line says so. The decision itself assumes nothing."""
    p = a.get("prices") or {}
    open_step = not p.get("heygen_billing_step_seconds")
    plan = plan_of({**a, "prices": {**p, "heygen_billing_step_seconds": 1}} if open_step else a)
    unsure = sorted(set(plan["unconfirmed_prices"]))
    return (f"Stage {plan['stage']}: at most USD {plan['max_usd']}"
            + (". This holds if HeyGen counts every second, which you still confirm" if open_step else "")
            + (f". Our own estimate stands in for the missing price of: {', '.join(unsure)}" if unsure else ""))


def problems(a: dict[str, Any], environ: Any, *, today: date | None = None, stage_order: bool = True) -> list[str]:
    """Everything that is still missing or wrong, in plain words. Reads no database and sends nothing. ``stage_order``:
    a whole stage is ordered; one missing clip is held against the wallet by its own price."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.core.redaction import scan
    from brain_nexus.media.video_tasks import recorder_is_ai

    today = today or datetime.now(timezone.utc).date()
    out: list[str] = []
    stage = a.get("stage")
    if a.get("mode") not in MODES:
        out.append('mode: write "development" (the owner alone, internal test client) or "staging" (independent billing '
                   'approver)')
    dev_mode = a.get("mode") != "staging"
    if stage not in NEEDED:
        out.append('stage: write "smoke" (first) or "full"')
    for k in ("client_id", "brand_id", "decision_reference"):
        if not str(a.get(k) or "").strip():
            out.append(f"{k}: empty")
    if scan({k: v for k, v in a.items() if k != "_comment"}):
        out.append("the file holds something that looks like a key or password: remove it")
    if a.get("existing_keys") != KEPT_KEYS:
        out.append(f'existing_keys: keep the sentence "{KEPT_KEYS}"')
    who = a.get("people") or {}
    seen: list[tuple[str, str, str]] = []
    for role in ("owner", "operator") if dev_mode else ("owner", "billing_approver", "operator"):
        x = who.get(role) or {}
        name, aid = " ".join(str(x.get("full_name") or "").split()), str(x.get("actor_id") or "").strip()
        if not act.valid_full_name(name) or recorder_is_ai(name):
            out.append(f"people.{role}.full_name: the first and last name of a person")
        if not aid:
            out.append(f"people.{role}.actor_id: empty")
        if name and aid and not dev_mode:  # in a development test the owner may also be the operator
            out += [f"people.{role}: must be another person than the {r}" for r, i, n in seen if act.same_person(aid, name, i, n)]
            seen.append((role, aid, name))
    p = a.get("prices") or {}
    prices, _step = prices_of(a)
    if not _day(p.get("checked_on")) or not (  # a day ahead of UTC is still today here
            today - timedelta(days=7) <= _day(p.get("checked_on")) <= today + timedelta(days=1)):  # type: ignore[operator]
        out.append("prices.checked_on: the day you checked the prices (YYYY-MM-DD, not older than a week)")
    if p.get("accepted_by_owner") is not True:
        out.append("prices.accepted_by_owner: the figures are proposals; true, once you accept them as the most to pay")
    need = {"openai_image": "openai_most_per_picture", "elevenlabs": "elevenlabs_per_1000_characters",
            **{e: HEYGEN[e][3] for e in NEEDED.get(str(stage), ())}}
    out += [f"prices.{f}: the price in your account, in USD" for e, f in need.items() if e not in prices]
    out += [f"prices.{f}: the price of {script_model()} in your account, in USD (published: {usd})"
            for f, usd in TEXT_PRICES.items() if _micro(p.get(f)) is None]
    step = p.get("heygen_billing_step_seconds")
    if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 60:
        out.append("prices.heygen_billing_step_seconds: 1 when every second is billed, 60 when whole minutes are billed")
    published = max((c["max_microcredits_per_image"] or 0) for c in _generated()["image_cost_ceilings"])
    if 0 < prices.get("openai_image", 0) < published:
        out.append(f"prices.openai_most_per_picture: at least {Decimal(published) / MICRO} (the published price of the "
                   "dearest picture with its longest prompt)")
    lim = a.get("limits_usd") or {}
    for prov in ("openai", "elevenlabs", "heygen"):
        v = _micro(lim.get(prov))
        cap = act.proposed_budget(prov).max_microcredits
        if v is None or v > cap:
            out.append(f"limits_usd.{prov}: more than 0 and at most {Decimal(cap) / MICRO}")
    if (a.get("cloudinary") or {}).get("free_plan") is not True:
        out.append("cloudinary.free_plan: true, when the account is on the free plan (a paid plan has no price here yet)")
    r = a.get("rights") or {}
    for k in ("we_may_use_the_voices_commercially", "we_may_use_the_voices_for_a_speaking_avatar",
              "we_may_use_the_stock_avatar_commercially", "heygen_api_credit_counts_as_a_paid_plan"):
        if r.get(k) is not True:
            out.append(f"rights.{k}: true, once you have confirmed it")
    for k in ("avatar_id", "licence_reference"):
        if not str(r.get(k) or "").strip():
            out.append(f"rights.{k}: empty")
    have = configured_voices(a, environ)
    out += [f"rights.{f}: the voice ID; no {name} voice is chosen in the settings either"
            for k, f, name in (("en", "english_voice_id", "English"), ("hi", "hindi_voice_id", "Hindi")) if k not in have]
    until = _day(r.get("valid_until"))
    if until is None or until <= today:
        out.append("rights.valid_until: a day in the future (YYYY-MM-DD)")
    days = a.get("approval_valid_days")
    if not isinstance(days, (int, float)) or isinstance(days, bool) or not 0 < days <= 7:
        out.append("approval_valid_days: 1 to 7")
    out += [f".env: {k} is not set" for ks in KEYS.values() for k in ks if not environ.get(k)]
    out += account_problems(a, environ, prices, stage_order=stage_order)
    if not out and stage_order:
        out += [f"the plan does not fit: {c['detail']}" for c in plan_of(a)["conflicts"]]
    return out


def account_problems(a: dict[str, Any], environ: Any, prices: dict[str, int], *, stage_order: bool = True) -> list[str]:
    """The plans, voices and prices the accounts named when a person last read them, against the answers in the file."""
    from brain_nexus.media import provider_accounts as pa
    from brain_nexus.media.benchmark import costs

    facts = pa.load(pa.path_of(environ))
    if facts is None:
        return ["accounts: not read yet. A person runs ./dev.sh activate-benchmark --read-accounts (free, orders nothing)"]
    voices = list(configured_voices(a, environ).values())
    out = [f"accounts ({p}): {t}" for _c, p, t in pa.problems(facts, ["elevenlabs", "heygen"], voice_ids=voices)]
    usual = costs.PRICES["elevenlabs"]["upper"]
    for v in (facts.elevenlabs.voices.values() if facts.elevenlabs else ()):
        if v.voice_id in voices and (v.rate or 1) > 1 and prices.get("elevenlabs", 0) < usual * v.rate * 0.999:
            out.append(f"prices.elevenlabs_per_1000_characters: the voice {v.name or v.voice_id} costs {v.rate:g} times the usual "
                       f"price; write what it costs in your account, at least {usual * v.rate / 1000:.4g}")
    for engine in ("avatar_6", "video_1"):
        got = pa.per_second(facts, engine)
        if got and engine in prices and prices[engine] < int(got[0] * 1_000_000 * 0.999):
            out.append(f"prices.{HEYGEN[engine][3]}: HeyGen calculated USD {got[0]:.4g} a second in your account, which is more "
                       "than the price in the file")
    h = facts.heygen
    if stage_order and h is not None and h.balance is not None and a.get("stage") in NEEDED:
        most = next((x["max_microcredits"] for x in plan_of(a)["by_provider"] if x["provider_id"] == "heygen"), 0)
        if h.balance * 1_000_000 < most:
            out.append(f"accounts (heygen): the balance of {h.balance:g} {(h.currency or 'usd').upper()} does not cover this "
                       f"stage (at most USD {most / 1_000_000:.2f})")
    return out


def take_in_lists(io: dict[str, Any], actor: str, db: Any, settings: Any, *, ids: list[tuple[str, str]] = ()) -> list[str]:
    """The avatar list and the voices a person has read, taken into the product's own library (no request): from then on they
    can be chosen in both dashboards. Returns those of ``ids`` ((provider, id)) that the library does not know or offers no more."""
    import openai_activation as cli
    from sqlalchemy import text

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.media.studio_catalogue import Reader

    Reader(db, settings, environ=io["environ"]).import_files(cli._principal(actor, "platform_admin", operator_tenant()))
    with db.scoped(operator_tenant()) as conn:
        have = {(r[0], r[1]) for r in conn.execute(text("SELECT provider_id, person_id FROM provider_people WHERE available"))}
    return [i for p, i in ids if (p, i) not in have]


def chosen_people(a: dict[str, Any], io: dict[str, Any], db: Any, settings: Any) -> dict[str, str]:
    """The voices by language: the form's, else the one chosen in the studio, else the settings'. Refuses a presenter or voice
    the last reading does not hold."""
    from brain_nexus.connectors.activation_b91 import ActivationError
    from brain_nexus.media import provider_pipeline as pp

    r = a["rights"]
    sel, _problem = pp.resolve_safe(a["brand_id"], tenant_id=a["client_id"], db=db)
    for lang, f in (("en", "english_voice_id"), ("hi", "hindi_voice_id")):
        r[f] = r.get(f) or sel.voices.get(lang) or configured_voices(a, io["environ"])[lang]
    voices = configured_voices(a, io["environ"])
    if wrong := account_problems(a, io["environ"], prices_of(a)[0]):
        raise Incomplete(wrong)
    faces = {r["avatar_id"], r.get("avatar_3_avatar_id") or r["avatar_id"]}
    if absent := take_in_lists(io, a["people"]["owner"]["actor_id"], db, settings, ids=[
            *(("heygen", x) for x in sorted(faces)), *(("elevenlabs", x) for x in voices.values())]):
        raise ActivationError("PERSON_NOT_IN_THE_LIST", "the last reading of the accounts does not hold: " + ", ".join(absent)
                              + ". Run ./dev.sh activate-benchmark --read-accounts again")
    return voices


def keep_choice(a: dict[str, Any], db: Any, settings: Any) -> None:
    """The presenter, the voices and their providers as the preference of this brand, where both dashboards show and change
    them. It comes after the platform's preferences, so the order gets exactly what the person has just confirmed."""
    import openai_activation as cli

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.media.studio_preferences import Preferences

    r, at = a["rights"], {"tenant_id": a["client_id"], "brand_id": a["brand_id"]}
    who, prefs = cli._principal(a["people"]["owner"]["actor_id"], "platform_admin", operator_tenant()), Preferences(db, settings)
    now = prefs.get(who, **at)
    want = {"mode": "manual", "narration": "elevenlabs", "presenter": "heygen", "presenter_audio": "external_audio_lipsync",
            "presenter_engine": "avatar_6", "avatar": r["avatar_id"], "voice_en": r["english_voice_id"],
            "voice_hi": r["hindi_voice_id"]}
    # which engine makes which part differs by piece (Avatar 3, moving scenes, motion graphics): the brand may choose these
    old = ((prefs._rule(a["client_id"], a["brand_id"], None, None) or {}).get("selection") or {}).get("client_may") or {}
    may = {**old, **{k: sorted({*old.get(k, ()), *PIECE_STEPS[k]}) for k in PIECE_STEPS}}
    if {s["key"]: s["set_here"] for s in now["settings"] if s["key"] in want} != want or may != old:
        prefs.put(who, changes=want, client_may=may, expected_version=now["version"], reason=f"chosen for the test: {a['decision_reference']}"[:200],
                  **at)


def _day(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


# ---- the local configuration ------------------------------------------------------------------------------------------
def _generated() -> dict[str, Any]:
    import prepare_provider_config as gen

    return gen.build_config(json.loads(gen.TEMPLATE.read_text(encoding="utf-8")),
                            json.loads(gen.MODELS.read_text(encoding="utf-8")), gen.VERIFIED_AT)


def provider_config(a: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    """The one routing and price file of the three AI providers, with exactly the owner's figures. The same answers give
    the same bytes, so the hash every owner verification records stays valid. Text models are left as they are, except the
    one that writes scripts. ``a["facts"]`` (item id -> hash, set by the command once a person has been shown them) goes in too:
    a changed fact therefore ends the authorization."""
    import elevenlabs_tool
    import heygen_tool

    prices, step = prices_of(a)
    day, version = a["prices"]["checked_on"], f"owner-{a['prices']['checked_on']}"
    ok = {"source": "OWNER_VERIFIED", "verified_at": day}
    fresh = _generated()
    out = json.loads(json.dumps(existing)) if existing else _generated()
    image = next(p for p in fresh["purpose_routes"] if p["purpose"] == "image_generation")
    model = image["model_id"]
    writer = script_model()
    out["purpose_routes"] = [p for p in out.get("purpose_routes") or [] if p["purpose"] not in (
        "image_generation", SCRIPT, *(x[2] for x in HEYGEN.values()))] + [{**image, **ok, "candidates": []}, {
            "purpose": SCRIPT, "provider_id": "openai", "operation": "structured", "complexity": "complex", "model_id": writer,
            "candidates": [], **ok}]
    out["image_cost_ceilings"] = [{**c, "source": "OWNER_VERIFIED"} for c in fresh["image_cost_ceilings"]]
    openai = out.setdefault("providers", {}).setdefault("openai", fresh["providers"]["openai"])
    openai["enabled"] = True
    openai["text_reasoning_effort"] = {**(openai.get("text_reasoning_effort") or {}), writer: "low"}
    out, _ = elevenlabs_tool.merge_section(out, force=True)
    out, _ = heygen_tool.merge_heygen_section(out, force=True)
    voice = out["providers"]["elevenlabs"]
    voice["enabled"] = True
    chosen = {k: v for k, f in (("en", "english_voice_id"), ("hi", "hindi_voice_id")) if (v := a["rights"].get(f))}
    if chosen:
        voice["voice_ids"] = chosen
    engines = {e: x for e, x in HEYGEN.items() if e in prices}
    out["providers"]["heygen"].update(enabled=True, billing_increment_s=step,
                                      engine_resolutions={m: res for m, res, *_ in engines.values()})
    out["routes"] = [r for r in out["routes"] if r["provider_id"] not in ("elevenlabs", "heygen")] + [
        {"provider_id": "elevenlabs", "operation": "speech", "complexity": c, "model_id": voice["model_id"], **ok}
        for c in ("simple", "standard", "complex")] + [
        {"provider_id": "heygen", "operation": "video", "complexity": "standard", "model_id": HEYGEN["avatar_6"][0], **ok}]
    out["purpose_routes"] += [{"purpose": purpose, "provider_id": "heygen", "operation": "video", "model_id": m, **ok}
                              for m, _res, purpose, *_ in engines.values()]

    def rate(prov: str, mid: str, unit: str, inp: int, outp: int) -> dict[str, Any]:
        return {"provider_id": prov, "model_id": mid, "version": version, "unit": unit, "source": "OWNER_VERIFIED",
                "input_microcredits_per_unit": inp, "output_microcredits_per_unit": outp}

    out["rates"] = [r for r in out["rates"] if r["provider_id"] not in ("elevenlabs", "heygen")
                    and r["model_id"] not in (model, writer)] + [
        _script_rate(a["prices"]),
        rate("openai", model, "image", 0, prices["openai_image"]),
        rate("elevenlabs", voice["model_id"], "character", prices["elevenlabs"], 0),
        *(rate("heygen", m, "second", 0, prices[e]) for e, (m, *_x) in engines.items())]
    name = " ".join(a["people"]["owner"]["full_name"].split())
    g = out.setdefault("_generated", {})
    g.update(benchmark_prices_verified_by=name, benchmark_prices_verified_at=day, existing_keys=KEPT_KEYS)
    if a.get("facts"):
        g["benchmark_facts"] = a["facts"]
    for prov in ("elevenlabs", "heygen"):
        g[prov] = {**g[prov], "added_at": day, "verification": "OWNER_VERIFIED"}
    return out


def voices_of(a: dict[str, Any], cfg: dict[str, Any], environ: Any) -> dict[str, str]:
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from

    v = elevenlabs_config_from(cfg, environ=environ).voice_ids
    return {k: v[k] for k in ("en", "hi")}


def consent_files(a: dict[str, Any], voices: dict[str, str], old_voices: dict[str, Any] | None,
                  old_avatars: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The owner's voice and avatar records. A record for another voice, avatar or brand is kept as it is."""
    r = a["rights"]
    base = {"consent_ref": r["licence_reference"], "recorded_by": " ".join(a["people"]["owner"]["full_name"].split()),
            "expires_on": r["valid_until"]}
    langs: dict[str, list[str]] = {}
    for lang, vid in voices.items():
        langs.setdefault(vid, []).append(lang)

    def brands(old: list[dict[str, Any]], key: str, vid: str) -> list[str]:
        return sorted({a["brand_id"], *(b for x in old if x.get(key) == vid for b in x.get("brands") or [])})

    ov = list((old_voices or {}).get("voices") or [])
    oa = list((old_avatars or {}).get("avatars") or [])
    nv = [{"voice_id": v, **base, "subject": "provider_library", "brands": brands(ov, "voice_id", v), "languages": ls,
           "allowed_uses": ["narration", "short_narration", "presenter_audio"]} for v, ls in sorted(langs.items())]
    ids = sorted({r["avatar_id"], r.get("avatar_3_avatar_id") or r["avatar_id"]})
    na = [{"avatar_id": i, **base, "subject": "stock", "brands": brands(oa, "avatar_id", i), "voice_ids": sorted(langs),
           "allowed_uses": ["presenter_segment", "short_presenter"]} for i in ids]
    return ({"voices": [x for x in ov if x.get("voice_id") not in langs] + nv},
            {"avatars": [x for x in oa if x.get("avatar_id") not in ids] + na})


def _read(p: Path) -> dict[str, Any] | None:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _write(p: Path, data: dict[str, Any]) -> bool:
    """Only when something changed; the old file is kept as a backup."""
    from openai_activation import _backup

    body = json.dumps(data, indent=2) + "\n"
    if p.is_file() and json.loads(p.read_text(encoding="utf-8")) == data:
        return False
    _backup(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8", newline="\n")
    return True


def write_files(a: dict[str, Any], environ: Any) -> dict[str, str]:
    """Write the local files once and return the hash each provider's owner verification has to record."""
    from brain_nexus.connectors import gateway_policy as gp
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors.provider_setup import provider_config_path
    from brain_nexus.media import cloudinary_store as cs
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.media.render import presenter_video as pv

    path = provider_config_path(environ)
    cfg = provider_config(a, _read(path))
    mr.routes_from(cfg), mr.rates_from(cfg), mr.purpose_routes_from(cfg), mr.image_ceilings_from(cfg)  # refuse before writing
    import prepare_provider_config as gen

    gpath = Path(environ.get(gp.CONFIG_ENV) or gp.DEFAULT_CONFIG_PATH)
    settings = {**gen.GATEWAY_SETTINGS, **(_read(gpath) or {})}
    settings["registry_decision_overrides"] = {**(settings.get("registry_decision_overrides") or {}),
                                               **{p: "APPROVED" for p in ("openai", "elevenlabs", "heygen")}}
    for k in ("timeouts", "total_deadline_s"):  # a shorter wait would turn a paid clip into an unclear charge
        settings[k] = gen.GATEWAY_SETTINGS[k]
    voices, avatars = consent_files(a, voices_of(a, cfg, environ), _read(vo.consents_path()), _read(pv.consents_path()))
    for x in voices["voices"]:
        vo.VoiceConsent.model_validate(x)
    for x in avatars["avatars"]:
        vt.AvatarConsent.model_validate(x)
    cpath = cs.default_config_path(environ)
    store = _read(cpath) or cs.template_config([a["client_id"]])
    store["allowed_tenants"] = sorted({*store["allowed_tenants"], a["client_id"]})
    store["cost_basis"] = "OWNER_ATTESTED_FREE_PLAN"
    s = cs.StoreSettings.model_validate(store)
    if probs := cs.settings_problems(s):
        raise Incomplete([f"Cloudinary store settings: {x}" for x in probs])
    ppath = Path(environ.get("BN_PROVIDER_PIPELINES") or _local("provider_pipelines.json"))
    pipes = _read(ppath) or {}
    mine = pipes.setdefault("brands", {}).setdefault(a["brand_id"], {})
    # the brand's setting, not a default of the product; the dashboard's choices come after it
    mine.update(text="openai", narration="elevenlabs", presenter="heygen", presenter_audio="external_audio_lipsync",
                presenter_engine="avatar_6", mode="manual", avatar=a["rights"]["avatar_id"],
                voices={**(mine.get("voices") or {}), **voices_of(a, cfg, environ)})
    for p, data in ((path, cfg), (gpath, settings), (vo.consents_path(), voices), (pv.consents_path(), avatars),
                    (cpath, store), (ppath, pipes)):
        _write(p, data)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return {**{p: sha for p in ("openai", "elevenlabs", "heygen")}, "cloudinary": s.config_sha256()}


# ---- the decisions ----------------------------------------------------------------------------------------------------
def limits_of(a: dict[str, Any], plan: dict[str, Any]) -> dict[str, dict[str, int]]:
    """What the billing approver approves (both stages) and what one GO allows (this stage only)."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.media.benchmark import costs

    full = {x["provider_id"]: x for x in plan_of({**a, "stage": "full"})["by_provider"]}
    out: dict[str, dict[str, int]] = {}
    for x in plan["by_provider"]:
        prov, b = x["provider_id"], act.proposed_budget(x["provider_id"])
        total = min(_micro(a["limits_usd"][prov]) or 0, b.max_microcredits)
        each = max(x["max_per_request_microcredits"], full[prov]["max_per_request_microcredits"])
        out[prov] = {"total": total, "per_request": min(each, b.per_request_max_microcredits, total),
                     "per_run": min(total, b.per_run_max_microcredits), "daily": min(total, b.daily_max_microcredits),
                     "go_requests": x["max_requests"], "go_microcredits": max(1, x["max_microcredits"])}
    up = costs.store_uploads(plan["stage"], "cloudinary") or {}
    out["cloudinary"] = {"total": NO_MONEY, "per_request": NO_MONEY, "per_run": NO_MONEY, "daily": NO_MONEY,
                         "go_requests": up["planned_uploads"], "go_microcredits": NO_MONEY}
    return out


def development_limits(conn: Any, a: dict[str, Any], plan: dict[str, Any]) -> dict[str, dict[str, int]]:
    """What the owner authorizes: this stage on top of what development tests have already used, never above the owner's own
    limit in the file. More than USD 10 per provider is never recorded, whatever is written here."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.media.benchmark import costs

    lim, out = limits_of(a, plan), {}
    for x in plan["by_provider"]:
        prov, most = x["provider_id"], max(1, x["max_microcredits"])
        total = min(lim[prov]["total"], dev.PROVIDER_CAP, dev.committed(conn, prov) + most)
        out[prov] = {"total": total, "per_request": min(x["max_per_request_microcredits"] or most, most, total),
                     "per_run": min(most, total), "daily": min(total, dev.committed(conn, prov, today=True) + most),
                     "requests": max(1, x["max_requests"])}
    # one decision for the full stage covers the small one that is started first: room for the files of both
    ups = [costs.store_uploads(s, "cloudinary") or {} for s in (("smoke", "full") if plan["stage"] == "full" else ("smoke",))]
    out["cloudinary"] = {"total": 0, "per_request": 0, "per_run": 0, "daily": 0,
                         "requests": sum(u["planned_uploads"] for u in ups),
                         "bytes": min(dev.STORAGE_CAP, dev.stored_bytes(conn) + sum(u["max_bytes"] for u in ups))}
    return out


def with_facts(db: Any, a: dict[str, Any], stage: str) -> tuple[dict[str, Any], list[str]]:
    """The answers with the brand's facts as they are now, and the lines that show them to the person who decides."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.media.benchmark import pieces as P

    who = Principal(actor_id=a["people"]["owner"]["actor_id"], roles=frozenset({"account_owner"}), human=True,
                    scope=Scope(tenant_id=a["client_id"], brand_id=a["brand_id"], property_id=None))
    now = P.facts_of(db, who, a["brand_id"])
    have = {f["title"] for f in now}
    if absent := sorted({t for p in P.pieces_of(stage) for t in p.knowledge} - have):
        raise act.ActivationError("FACTS_MISSING", "the brand has no active fact for: " + ", ".join(absent))
    lines = ["\nThe facts the scripts may use, and nothing else. With your sentence you confirm that they are correct (for this "
             "test only):"]
    lines += [f"   {i}. {f['title']}: {' '.join(f['text'].split())}\n      ({f['sha256'][:12]})" for i, f in enumerate(now, 1)]
    return {**a, "facts": {f["item_id"]: f["sha256"] for f in now}}, lines


def table(a: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    from brain_nexus.media.benchmark import costs
    from brain_nexus.media.benchmark import pieces as P

    lim = limits_of(a, plan)
    out = [f"Stage: {plan['stage']}. Nothing is published. The most it can cost:"]
    for x in plan["by_provider"]:
        out.append(f"  {x['provider_id']:<11} {x['requests']:>3} orders + {x['repairs']} replacements   at most USD "
                   f"{costs.usd(x['max_per_request_microcredits'])} each   at most USD {x['max_usd']} in total")
    up = plan["store_uploads"] or {}
    out.append(f"  cloudinary  {up.get('planned_uploads')} private files, at most {(up.get('max_bytes') or 0) // 1_000_000} MB"
               "   no charge on the free plan")
    out.append(f"  Together: at most USD {plan['max_usd']}")
    out += ["  These are fixed maxima for each piece. The texts are written later, by the language model from the facts below; an",
            "  order above its maximum is refused, and a piece that lacks anything real is not made."]
    anew = again_of(a, plan)
    out += [f"    {p.piece_id}  {p.title}" + ("  (made anew; the earlier version is kept)" if p.piece_id in anew else "")
            for p in P.pieces_of(plan["stage"])]
    if a.get("mode") != "staging":
        return out
    out.append("Spending limits for the billing approver (both stages together): " + ", ".join(
        f"{p} USD {costs.usd(lim[p]['total'])}" for p in ("openai", "elevenlabs", "heygen")))
    return out


def allowed_models(a: dict[str, Any]) -> dict[str, list[str]]:
    from brain_nexus.media import cloudinary_store as cs

    return {"openai": [next(p["model_id"] for p in _generated()["purpose_routes"] if p["purpose"] == "image_generation"),
                       script_model()],
            "elevenlabs": ["eleven_multilingual_v2"], "cloudinary": [cs.CAPABILITY],
            "heygen": [HEYGEN[e][0] for e in HEYGEN if e in prices_of(a)[0]]}


def price_lines(a: dict[str, Any], models: dict[str, list[str]]) -> list[str]:
    from brain_nexus.media.benchmark import costs

    prices, step = prices_of(a)
    return [*(f"   {e:<13} USD {Decimal(v) / MICRO} per {costs.PRICES[e]['unit']}"
              + (" (your stated maximum: HeyGen names only a starting price)" if e in costs.STARTING_ONLY else "")
              for e, v in sorted(prices.items())),
            f"   HeyGen bills in steps of {step} second(s). Allowed models: "
            + "; ".join(f"{p}: {', '.join(models[p])}" for p in PROVIDERS)]


def run_development(a: dict[str, Any], io: dict[str, Any]) -> int:
    """The owner's one decision for a development test (``connectors.development_mode``)."""
    import openai_activation as cli

    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.connectors import staging_usage as su
    from brain_nexus.media import provider_accounts as pa
    from brain_nexus.media.benchmark import costs

    say = lambda *x: print(*x, file=io["stdout"], flush=True)  # noqa: E731
    if (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return cli._refused(why)
    plan, ppl, tenant = plan_of(a), a["people"], a["client_id"]
    owner, operator = (" ".join(ppl[k]["full_name"].split()) for k in ("owner", "operator"))
    db, settings = io["db_factory"]()
    if (why := dev.environment_problem(io["environ"], settings)) is not None:
        raise act.ActivationError("DEVELOPMENT_ENVIRONMENT_REQUIRED", f"development testing is closed here: {why}")
    with db.scoped(tenant) as conn:
        if not dev.is_internal(conn, tenant):
            raise act.ActivationError("DEVELOPMENT_CLIENT_NOT_INTERNAL", dev.TEXTS["DEVELOPMENT_CLIENT_NOT_INTERNAL"])
        if other := [p for p in PROVIDERS if act.billing_limit(conn, tenant, p) is not None]:
            raise act.ActivationError("STAGING_APPROVAL_IN_FORCE", f"{', '.join(other)}: a staging billing approval is in "
                                      "force for this client and decides; let it end or revoke it first")
        lim = development_limits(conn, a, plan)
        used = {p: dev.committed(conn, p) for p in ("openai", "elevenlabs", "heygen")}
        stopped = su.shutdown_active(conn, tenant, io["environ"])
    voices = chosen_people(a, io, db, settings)
    a, facts = with_facts(db, a, plan["stage"])
    models, days = allowed_models(a), a["approval_valid_days"]
    say("DEVELOPMENT TEST: on this computer only, for the internal test client " + tenant + ".")
    say("\n".join(table(a, plan)))
    say("Already used by earlier development tests: " + ", ".join(f"{p} USD {costs.usd(v)}" for p, v in used.items())
        + f". Fixed limit for all of them together: USD {costs.usd(dev.PROVIDER_CAP)} per provider, USD "
        f"{costs.usd(dev.TOTAL_CAP)} in total.")
    say(f"\nPrices you checked on {a['prices']['checked_on']} (nobody else has verified them yet):")
    say("\n".join(price_lines(a, models)))
    say("\n".join(facts))
    r = a["rights"]
    for w in pa.warnings(pa.load(pa.path_of(io["environ"])), list(voices.values())):
        say(f"\nPLEASE NOTE  {w} Pieces made before stay as they are; another voice can be named in the approval file.")
    say(f"\nVoices and avatar: licence reference {r['licence_reference']}, valid until {r['valid_until']}, for the brand "
        f"{a['brand_id']} only. Avatar {r['avatar_id']}. English voice {voices['en']}, Hindi voice {voices['hi']}.")
    say(f"Keys: {KEPT_KEYS}.")
    say(f"Started by {operator}. Valid for {days:g} day(s). It ends by itself when the {plan['stage']} stage is finished, a limit is reached, a "
        "charge is unclear,\na provider fails three times, an order costs more than planned, or the prices, the models or the "
        "account change.\nThe results are test material: they cannot be published and are no evidence for an acceptance.")
    if (why := cli.confirm(f"CONFIRM THE FACTS, RIGHTS AND PRICES ABOVE AND AUTHORIZE A DEVELOPMENT TEST UP TO USD {plan['max_usd']}",
                           owner, **{k: io[k] for k in ("stdin", "stdout", "environ", "input_fn")})) is not None:
        return cli._refused(why)
    shas = write_files(a, io["environ"])
    keep_choice(a, db, settings)
    p = cli._principal(ppl["owner"]["actor_id"], "account_owner", tenant)
    human = act.Human(ppl["owner"]["actor_id"], owner, "account_owner", "TTY_TYPED_PHRASE")
    seqs = dev.authorize(db, settings, p, human, environ=io["environ"], operator_actor_id=ppl["operator"]["actor_id"],
                         operator_name=operator, limits=lim, models=models, config_sha256=shas,
                         expires_at=cli._expires(days=days), evidence_ref=a["decision_reference"],
                         facts=pa.load(pa.path_of(io["environ"])))
    if stopped == "tenant":  # stopped earlier with --stop: the owner has just decided again
        su.resume(db, settings, p, reason="the owner authorized a development test")
    say("\nRecorded. Nothing was sent and nothing was paid.")
    small = {**a, "stage": "smoke"}
    steps = [("The operator starts the stage", a, plan)] if plan["stage"] == "smoke" else [
        ("1. The operator starts the small stage first", small, plan_of(small)),
        ("2. Look at its results at /benchmark. Only when they are good, the operator starts the full stage. It uses the "
         "small stage's\n   results again. To end the test instead: ./dev.sh activate-benchmark --stop\n   Start", a, plan)]
    for head, aa, pl in steps:
        cmdline = start_command(aa, pl)
        say(f"\n{head}, in a new terminal that is closed afterwards.\n\nPowerShell:\n    {powershell(cmdline)}"
            f"\n\nGit Bash:\n    {cmdline}\n")
    cli.emit({"event": "development-test-authorized", "stage": plan["stage"], "providers": sorted(seqs),
              "max_usd": plan["max_usd"], "rate_verification": dev.RATES, "network_calls": 0})
    return EXIT_OK


def run(a: dict[str, Any], io: dict[str, Any]) -> int:
    import openai_activation as cli

    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.media.benchmark import costs

    say = lambda *x: print(*x, file=io["stdout"], flush=True)  # noqa: E731
    ask = {k: io[k] for k in ("stdin", "stdout", "environ", "input_fn")}
    if (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return cli._refused(why)
    plan = plan_of(a)
    lim, ppl = limits_of(a, plan), a["people"]
    names = {k: " ".join(ppl[k]["full_name"].split()) for k in ("owner", "billing_approver", "operator")}
    tenant, ref = a["client_id"], a["decision_reference"]
    say("\n".join(table(a, plan)))
    say(f"\nKeys: {KEPT_KEYS}. Replacing them later is recommended, not required.")
    db, settings = io["db_factory"]()
    owner = cli._principal(ppl["owner"]["actor_id"], "account_owner", tenant)
    h_owner = act.Human(ppl["owner"]["actor_id"], names["owner"], "account_owner", "TTY_TYPED_PHRASE")
    models = allowed_models(a)
    chosen_people(a, io, db, settings)
    a, facts = with_facts(db, a, plan["stage"])
    done: list[str] = []

    def live() -> dict[str, dict[str, Any]]:
        with db.scoped(tenant) as conn:
            return {p: act.status(conn, tenant, p) for p in PROVIDERS}

    say(f"\n1. {names['owner']}, the owner: the voices and the avatar.\n   Licence reference: {a['rights']['licence_reference']}"
        f". Valid until {a['rights']['valid_until']}. For the brand {a['brand_id']} only.")
    from brain_nexus.media import voice_tasks as vo
    from brain_nexus.media.render import presenter_video as pv

    cfg = provider_config(a, _read(_providers(io["environ"])))
    want = consent_files(a, voices_of(a, cfg, io["environ"]), _read(vo.consents_path()), _read(pv.consents_path()))
    if want != (_read(vo.consents_path()), _read(pv.consents_path())):
        if (why := cli.confirm("CONFIRM THAT WE MAY USE THESE VOICES AND THIS AVATAR", names["owner"], **ask)) is not None:
            return cli._refused(why)
        done.append("rights")
    else:
        say("   Already recorded.")

    st = live()
    from brain_nexus.media.cloudinary_store import StoreSettings  # noqa: F401 - the loader refuses a broken file early

    say(f"\n2. {names['owner']}, the owner: the prices you checked on {a['prices']['checked_on']}, the four providers, and the "
        "facts.")
    say("\n".join([*price_lines(a, models), *facts]))
    stale = _stale(a, io["environ"], st, models)
    if stale:
        if (why := cli.confirm("CONFIRM THESE FACTS AND PRICES AND APPROVE THESE PROVIDERS FOR THE TEST", names["owner"], **ask)) is not None:
            return cli._refused(why)
        shas = write_files(a, io["environ"])
        keep_choice(a, db, settings)
        exp = cli._expires(days=a["approval_valid_days"])
        for p in PROVIDERS:
            if p in stale:
                act.owner_verify(db, settings, owner, h_owner, provider_id=p, config_sha256=shas[p], models=models[p],
                                 expires_at=exp, evidence_ref=ref)
                act.provider_approve(db, settings, owner, h_owner, provider_id=p, allowed_models=models[p], expires_at=exp,
                                     evidence_ref=ref)
        done += ["prices", "providers"]
        st = live()
    else:
        write_files(a, io["environ"])
        say("   Already recorded.")

    def approved(p: str) -> bool:
        r = st[p]["BILLING_APPROVE"]
        return bool(r) and r["operator_actor_id"] == ppl["operator"]["actor_id"] and all(
            r[k] == lim[p][f] for k, f in (("max_microcredits", "total"), ("per_request_max_microcredits", "per_request"),
                                           ("per_run_max_microcredits", "per_run"), ("daily_max_microcredits", "daily")))

    todo = [p for p in PROVIDERS if not approved(p)]
    say(f"\n3. {names['billing_approver']}, the independent billing approver: the spending limits.")
    for p in PROVIDERS:
        x = lim[p]
        say(f"   {p:<11} USD {costs.usd(x['total'])} in total, USD {costs.usd(x['per_request'])} for one order, USD "
            f"{costs.usd(x['daily'])} a day" if p != "cloudinary" else "   cloudinary  no money (free plan)")
    if todo:
        say("   Please hand the keyboard to this person. They are not the owner and not the operator.")
        usd = sum(lim[p]["total"] for p in ("openai", "elevenlabs", "heygen"))
        if (why := cli.confirm(f"APPROVE SPENDING UP TO USD {Decimal(usd) / MICRO:.2f} FOR THE TEST",
                               names["billing_approver"], **ask)) is not None:
            return cli._refused(why)
        bp = cli._principal(ppl["billing_approver"]["actor_id"], "billing_approver", tenant)
        hb = act.Human(ppl["billing_approver"]["actor_id"], names["billing_approver"], "billing_approver", "TTY_TYPED_PHRASE")
        for p in todo:
            act.billing_approve(db, settings, bp, hb, provider_id=p, operator_actor_id=ppl["operator"]["actor_id"],
                                operator_name=names["operator"], max_microcredits=lim[p]["total"],
                                per_request_max_microcredits=lim[p]["per_request"], per_run_max_microcredits=lim[p]["per_run"],
                                daily_max_microcredits=lim[p]["daily"], expires_at=cli._expires(days=a["approval_valid_days"]),
                                evidence_ref=ref)
        done.append("limits")
    else:
        say("   Already recorded.")

    say(f"\n4. {names['owner']}, the owner: GO for the {plan['stage']} stage, started by {names['operator']} within 24 hours.")
    st = live()
    go = [p for p in PROVIDERS if not _go_ok(st[p]["GO"], lim[p], ppl["operator"]["actor_id"])]
    if go:
        if (why := cli.confirm(f"GIVE GO FOR THE {plan['stage'].upper()} STAGE UP TO USD {plan['max_usd']}", names["owner"],
                               **ask)) is not None:
            return cli._refused(why)
        for p in go:
            act.go(db, settings, owner, h_owner, provider_id=p, operator_actor_id=ppl["operator"]["actor_id"],
                   max_requests=lim[p]["go_requests"], max_microcredits=lim[p]["go_microcredits"],
                   expires_at=cli._expires(hours=24), evidence_ref=ref)
        done.append("go")
    else:
        say("   Already recorded.")
    say("\nEverything is recorded. Nothing was sent and nothing was paid.\nThe operator starts the stage, in a terminal "
        "opened by that person:\n\n    " + start_command(a, plan) + "\n")
    cli.emit({"event": "benchmark-activated", "stage": plan["stage"], "recorded": done, "max_usd": plan["max_usd"],
              "network_calls": 0})
    return EXIT_OK


# ---- the accounts (free reads, a person runs them) --------------------------------------------------------------------
def _clients(cfg: dict[str, Any], environ: Any) -> tuple[Any, Any]:  # pragma: no cover - real network, human only
    from brain_nexus.connectors.adapters.elevenlabs_adapter import ElevenLabsClient, elevenlabs_config_from
    from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from

    return (ElevenLabsClient(elevenlabs_config_from(cfg, environ=environ), environ=environ),
            HeyGenClient(heygen_config_from(cfg), environ=environ))


LOCAL_FILES = {"BN_PROVIDER_CONFIG": "providers.json", "BN_PROVIDER_ACCOUNTS": "provider_accounts.json",
               "BN_HEYGEN_CATALOG": "heygen_catalog.json", "BN_BENCHMARK_APPROVAL": "benchmark_approval.json"}


def load_settings(environ: Any, root: Path | None = None) -> dict[str, Any]:
    """Read the settings file into ``environ`` and remember where every value came from (names only, never a value).
    ``root``: the main project, when the command runs from a worktree; its .env and .local are used, nothing is copied."""
    from brain_nexus.config.environment import REPO_ROOT, ROOT_ENV_FILE, bootstrap_environment

    inherited = {k for k in environ if environ.get(k)}
    if root is not None:
        for k, name in LOCAL_FILES.items():
            raw = Path(environ.get(k) or Path(".local") / name)
            environ[k] = str(raw if raw.is_absolute() else root / raw)
    src = bootstrap_environment(environ, root, refresh=True)
    origin: dict[str, str] = {}
    for layer in reversed(src.layers[1:]):
        if layer.exported:
            origin |= {k: layer.name for k, v in layer.values.items() if v and k not in inherited}
    return {"file": (root or REPO_ROOT) / ROOT_ENV_FILE, "read": ROOT_ENV_FILE in src.files_read, "origin": origin,
            "inherited": inherited}


def effective_speech(a: dict[str, Any] | None, environ: Any, seen: dict[str, Any] | None = None) -> dict[str, tuple[str, str]]:
    """{"en" | "hi" | "model": (value, where it comes from)}. Voice and model ids only."""
    from brain_nexus.connectors.adapters.elevenlabs_adapter import MODEL_ENV, VOICE_ENV, elevenlabs_config_from

    seen = seen or {"origin": {}, "inherited": set()}
    data = _read(_providers(environ)) or {}
    cfg, sec = elevenlabs_config_from(data, environ=environ), (data.get("providers") or {}).get("elevenlabs") or {}

    def where(var: str, filed: Any) -> str:
        if environ.get(var):
            name = seen["origin"].get(var)
            return ("settings file" if name == "root .env" else f"{name}, NOT the settings file" if name else
                    "inherited from this terminal window, NOT from the settings file")
        return ("provider configuration file (providers.json)" if filed else "built-in default" if var == MODEL_ENV else
                "nowhere") + f"; {var} is not set"

    out = {k: (cfg.voice_ids.get(k, ""), where(VOICE_ENV[k], (sec.get("voice_ids") or {}).get(k))) for k in ("en", "hi")}
    out["model"] = (cfg.model_id, where(MODEL_ENV, sec.get("model_id")))
    for k, f in (("en", "english_voice_id"), ("hi", "hindi_voice_id")):
        if v := ((a or {}).get("rights") or {}).get(f):
            other = f"; {out[k][1]}: {out[k][0]}" if out[k][0] and out[k][0] != v else ""
            out[k] = (str(v), f"approval file (rights.{f}) overrides the settings{other}")
    return out


def settings_lines(seen: dict[str, Any] | None, used: dict[str, tuple[str, str]]) -> list[str]:
    """What this command really uses, before anything is asked. No key, only whether one is inherited."""
    out = []
    if seen is not None:
        f = seen["file"]
        if seen["read"]:
            out += [f"Settings file: {f}", f"  Last saved: {datetime.fromtimestamp(f.stat().st_mtime):%d %b %Y %H:%M:%S}. An "
                    "unsaved editor tab is not read: save the file first (Ctrl+S)."]
        else:
            out.append(f"Settings file: none was read at {f}. From a worktree, add --root with the folder of the main project.")
    for k, label in (("en", "English voice"), ("hi", "Hindi voice"), ("model", "Speech model")):
        v, src = used[k]
        out.append(f"  {label}: {v or 'NONE CHOSEN'}   <- {src}")
    out += [f"  {k}: the key is inherited from this terminal window, NOT from the settings file"
            for k in ("ELEVENLABS_API_KEY", "HEYGEN_API_KEY") if seen is not None and k in seen["inherited"]]
    return out


def configured_voices(a: dict[str, Any] | None, environ: Any) -> dict[str, str]:
    """English and Hindi: the approval file's voice, else the one already configured. A language without a voice is left out."""
    return {k: v for k, (v, _src) in effective_speech(a, environ).items() if k != "model" and v}


def planned_clips() -> list[tuple[str, int, str]]:
    """HeyGen requests of the planned size that HeyGen can price, each also one second shorter: that shows how it rounds."""
    from brain_nexus.media.benchmark.pieces import PIECES

    out = set()
    for m in (p.most for p in PIECES):
        if m.scenes:
            out |= {("video_1", s, "9:16") for s in (m.scene_seconds // m.scenes - 1, m.scene_seconds // m.scenes - 2)}
        if m.clips:
            out |= {("avatar_6", s, "") for s in (m.longest_clip, m.longest_clip - 1)}
    return sorted(out)


def read_accounts(io: dict[str, Any], a: dict[str, Any] | None) -> int:
    import openai_activation as cli

    from brain_nexus.connectors.provider_types import ProviderError
    from brain_nexus.media import presenter_catalog as pc
    from brain_nexus.media import provider_accounts as pa
    from brain_nexus.media.presenter_recommend import recommend

    say = lambda *x: print(*x, file=io["stdout"], flush=True)  # noqa: E731
    if (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return cli._refused(why)
    used = effective_speech(a, io["environ"], io.get("settings"))
    say("\n".join(settings_lines(io.get("settings"), used)) + "\n")
    cfg = _read(_providers(io["environ"])) or {}
    cfg.setdefault("providers", {}).setdefault("heygen", {"enabled": False})
    speech, video = io["clients"](cfg, io["environ"])
    if absent := [n for n, c in (("ELEVENLABS_API_KEY", speech), ("HEYGEN_API_KEY", video)) if not c.configured]:
        cli.emit({"event": "refused", "codes": ["CREDENTIAL_ABSENT"], "missing": absent, "network_calls": 0})
        return EXIT_REFUSED
    avatars, note, more, old = [], "", None, 0
    try:
        looks, bad, more = video.read_avatar_looks(ownership="public", progress=lambda page, n: say(
            f"  HeyGen stock avatars: {n:,} looks read ...") if page % 20 == 0 else None)
        avatars, odd = pc.keep_valid("avatars", [vars(x) for x in looks])
        if avatars:
            old = pc.write_cache("avatars", avatars, scope="public", complete=not more).get("kept_from_earlier", 0)
        note = (f"{len(avatars):,} stock looks read" + (f", {bad + odd} rows could not be used" if bad + odd else "")
                + (", THE LIST IS NOT COMPLETE: HeyGen has more" if more else ", the whole list")
                + (f"; the {old:,} others of the earlier list were kept" if old else ""))
    except ProviderError as e:
        note = f"the avatar list could not be read ({e.kind.value}); an earlier list stays as it is"
    best = recommend(avatars, complete=not more)
    image = next((x["preview_image_url"] for x in best["items"] if x["preview_image_url"]), None)
    facts = pa.read(speech, video, voices={k: used[k][0] for k in ("en", "hi") if used[k][0]}, clips=planned_clips(), reference_image=image,
                    sources={k: src for k, (_v, src) in used.items()}, model_id=used["model"][0])
    pa.save(facts, pa.path_of(io["environ"]))
    if (h := facts.heygen) is not None:
        pc.write_cache("wallet", [{"billing_type": h.billing, "remaining_balance": h.balance, "currency": h.currency,
                                   "plan": h.plan}], scope=None)
    say("\n".join([*account_lines(facts), f"\nHeyGen avatars: {note}.", *presenter_lines(best)]))
    if avatars:
        say(f"\nPictures to choose from (open in a browser): {write_previews(avatars, not more, preview_page(io['environ']))}")
    try:
        take_in_lists(io, ((a or {}).get("people") or {}).get("owner", {}).get("actor_id") or "operator-cli", *io["db_factory"]())
        say("The presenters and voices can now be chosen in the Avatar & Voice Studio.")
    except Exception as e:  # noqa: BLE001 - the reading itself is saved; the database may be off or not migrated yet
        say(f"The lists are saved. They are not in the Avatar & Voice Studio yet ({type(e).__name__}: "
            f"{(str(e).splitlines() or [''])[0][:200]}).\nThe services may be off or not up to date. "
            "The activation command takes them in by itself; so does the import in the studio.")
    cli.emit({"event": "accounts-read", "avatars": len(avatars), "not_read": sorted(facts.not_read), "cost": 0})
    return EXIT_OK if avatars and not facts.not_read else EXIT_REFUSED


def account_lines(f: Any) -> list[str]:
    from brain_nexus.media import provider_accounts as pa

    out = [f"Accounts read on {f.read_at:%Y-%m-%d %H:%M} UTC. Free reads; nothing was ordered."]
    if (e := f.elevenlabs) is not None:
        out.append(f"\nElevenLabs plan: {e.plan or 'not named'} ({e.status or 'status not named'}). Commercial use needs a paid "
                   "plan.")
        out.append("  Credits: not named by the account." if e.credits_used is None or e.credits_allowed is None else
                   f"  Credits: {e.credits_used:,} of {e.credits_allowed:,} used"
                   + (f", counted anew on {datetime.fromtimestamp(e.credits_reset_unix, timezone.utc):%Y-%m-%d}"
                      if e.credits_reset_unix else "") + ".")
        for lang, v in sorted(e.voices.items()):
            until = f". {end.note}" if (end := pa.end_of(v, f)) else ""
            shared = (f"from the Voice Library, can be withdrawn with {v.notice_days} days' notice"
                      if v.shared and v.notice_days is not None else
                      "from the Voice Library, notice period not named" if v.shared else "no Voice Library sharing named")
            out.append(f"  {lang}: {v.voice_id}, {v.name or v.voice_id} ({v.category or 'category not named'}), {shared}{until or '.'}")
    if (m := f.model) is not None:
        out.append(f"Speech model {m.model_id}: " + ("; ".join(m.problems) if m.problems else
                                                     "listed, makes speech, lists English and Hindi") + ".")
    if (h := f.heygen) is not None:
        money = f"{h.balance:g} {(h.currency or '').upper()}".strip() if h.balance is not None else "not named"
        out.append(f"\nHeyGen billing: {h.billing or 'not named'}" + (f", plan {h.plan}" if h.plan else "") + f", balance {money}.")
    for engine, title in (("avatar_6", "Avatar 6"), ("video_1", "HeyGen Video 1")):
        if (p := pa.per_second(f, engine)) is None:
            continue
        rows = [x for x in f.estimates if x.engine == engine]
        out.append(f"{title}: HeyGen calculates at most USD {p[0]:.4g} a second"
                   + (", billed by the second" if p[1] else ", and not evenly by the second: please check the billing step")
                   + " (" + ", ".join(f"{x.seconds} s = USD {x.usd:.4g}" for x in rows) + ")"
                   + ("" if rows[0].same_call else ". This is the price of the model API for the same model; HeyGen does not "
                      "calculate our own avatar call, so compare it with your price list") + ".")
    for engine in f.not_estimable:
        out.append(f"{'Avatar 6' if engine == 'avatar_6' else 'HeyGen Video 1'}: NOT ESTIMABLE. HeyGen accepted the request but "
                   "cannot price it in advance for this account (documented for several kinds of billing). The upper bounds of "
                   "the plan stay in force. Not known is not zero: an order runs only when you type the most you accept per "
                   "second into the approval file.")
    out.append("HeyGen does not calculate Avatar 3 or HyperFrames: take both from your price list, and where it only says "
               "'from', type the most you accept.")
    out += [f"NOT READ {k}: {v}" for k, v in f.not_read.items()]
    for code, prov, text in pa.problems(f, ["elevenlabs", "heygen"], voice_ids=[
            v.voice_id for v in (f.elevenlabs.voices.values() if f.elevenlabs else ())]):
        out.append(f"PROBLEM {code} ({prov}): {text}")
    return out


def presenter_lines(best: dict[str, Any]) -> list[str]:
    out = ["Recommended presenters (from HeyGen's own tags and names; please choose from the previews):"] if best["items"] else []
    for i, x in enumerate(best["items"], 1):
        out += [f"\n  {i}. {x['name'] or x['avatar_id']}   avatar_id: {x['avatar_id']}",
                f"     Works with Avatar 6{' and Avatar 3' if x['avatar_3'] else ' only'}. Described by HeyGen as: "
                + ", ".join(dict.fromkeys(x["business_evidence"] + x["indian_evidence"])),
                f"     Picture: {x['preview_image_url'] or 'none'}", f"     Video:   {x['preview_video_url'] or 'none'}"]
    out += ["", *best["notes"]]
    if best["items"]:
        out.append("Put the chosen avatar_id into .local/benchmark_approval.json (rights.avatar_id).")
    return out


def database_problem(io: dict[str, Any], tenant: str) -> str | None:
    """Asked before the first question, so that nobody answers everything and then learns that nothing can be recorded."""
    from sqlalchemy.exc import SQLAlchemyError

    from brain_nexus.config.environment import ConfigError
    from brain_nexus.config.settings import SettingsError

    where = ""
    try:
        db, settings = io["db_factory"]()
        where = f" at {getattr(settings, 'pg_host', '?')}:{getattr(settings, 'pg_port', '?')}"
        with db.scoped(tenant):
            return None
    except (ConfigError, SettingsError) as e:
        return f"the settings cannot be used: {e}"
    except SQLAlchemyError as e:
        return f"the database{where} does not answer ({str(getattr(e, 'orig', None) or e).splitlines()[0]})"


def preview_page(environ: Any) -> Path:
    from brain_nexus.media import provider_accounts as pa

    return pa.path_of(environ).with_name("presenter-previews.html")


def write_previews(avatars: list[dict[str, Any]], complete: bool | None, path: Path) -> Path:
    """A local page with the providers' own pictures, to choose a presenter. It loads nothing but HeyGen's previews."""
    from html import escape as e

    from brain_nexus.media.presenter_recommend import recommend

    best = recommend(avatars, complete=complete)

    def card(x: Any) -> str:
        pic, vid = (e(str(x.get(k) or ""), quote=True) for k in ("preview_image_url", "preview_video_url"))
        two = "avatar_iii" in (x.get("supported_api_engines") or ()) or x.get("avatar_3")
        look = (f'<video controls preload="none" poster="{pic}" src="{vid}"></video>' if vid else
                f'<img alt="" loading="lazy" src="{pic}">')
        return (f"<figure>{look}<figcaption><b>{e(str(x.get('name') or ''))}</b><br>Avatar 6{' and Avatar 3' if two else ''}"
                f"<br><code>{e(x['avatar_id'])}</code></figcaption></figure>")

    seen = f"{len(avatars):,} looks read" + (", the whole list" if complete else
                                             "; HeyGen has more" if complete is False else "; whether HeyGen has more is not known")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Presenter previews</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src https:; media-src https:; style-src 'unsafe-inline'">
<meta name="referrer" content="no-referrer"><style>
body{{font:16px/1.5 system-ui;margin:32px;color:#1c2430;background:#f6f7f9}}h2{{margin-top:36px}}
div{{display:flex;flex-wrap:wrap;gap:18px}}figure{{margin:0;width:270px;background:#fff;border-radius:10px;overflow:hidden;
box-shadow:0 1px 4px #0002}}video,img{{width:100%;height:270px;object-fit:cover;background:#dde}}figcaption{{padding:12px}}
code{{font-size:11px;word-break:break-all}}</style><h1>Choose a presenter</h1>
<p>Stock presenters of your HeyGen account ({seen}). Note the ID of the one you want.</p>
<h2>Recommended for business and finance</h2><div>{"".join(map(card, best["items"])) or "None."}</div>
<ul>{"".join(f"<li>{e(n)}</li>" for n in best["notes"])}</ul></html>
""", encoding="utf-8", newline="\n")
    return path


def show_presenters(io: dict[str, Any], *, page: bool = False) -> int:
    import openai_activation as cli

    from brain_nexus.media import presenter_catalog as pc
    from brain_nexus.media.presenter_recommend import recommend

    try:
        cache = pc.load_cache()
    except pc.CatalogError:
        cache = None
    if not cache or "avatars" not in cache:
        cli.emit({"event": "refused", "codes": ["AVATARS_NOT_READ"], "next": "./dev.sh activate-benchmark --read-accounts",
                  "network_calls": 0})
        return EXIT_REFUSED
    rows, complete = cache["avatars"]["items"], cache["avatars"]["complete"]
    if page:
        print(f"Pictures to choose from (open in a browser): {write_previews(rows, complete, preview_page(io['environ']))}",
              file=io["stdout"])
        return EXIT_OK
    print("\n".join(presenter_lines(recommend(rows, complete=complete))), file=io["stdout"])
    return EXIT_OK


def powershell(command: str) -> str:
    """The same command for Windows PowerShell, which has no ``NAME=value command`` form."""
    env, rest = command.split("./dev.sh ", 1)
    return "".join(f"$env:{k}='{v}'; " for k, v in (x.split("=", 1) for x in env.split())) + r".\dev.ps1 " + rest


def start_command(a: dict[str, Any], plan: dict[str, Any]) -> str:
    return ("BN_PROVIDER_REAL_ENABLED=1 BN_MEDIA_STORE_BACKEND=cloudinary ./dev.sh benchmark run --mode live --stage "
            f"{plan['stage']} --tenant {a['client_id']} --brand {a['brand_id']} --operator-id "
            f"{a['people']['operator']['actor_id']} --avatar-id {a['rights']['avatar_id']} --confirm-spend "
            f"--max-microcredits {plan['max_microcredits']}" + "".join(f" --retake {k}={n}" for k, n in sorted(again_of(a, plan).items())))


def again_of(a: dict[str, Any], plan: dict[str, Any]) -> dict[str, int]:
    """The pieces of this stage a person wants made anew (``--again D01,D06``); every other finished piece is used again."""
    from brain_nexus.media.benchmark import pieces as P

    here = {p.piece_id for p in P.pieces_of(plan["stage"])}
    return {k: n for k, n in (a.get("again") or {}).items() if k in here}


def _providers(environ: Any) -> Path:
    from brain_nexus.connectors.provider_setup import provider_config_path

    return provider_config_path(environ)


def _stale(a: dict[str, Any], environ: Any, st: dict[str, Any], models: dict[str, list[str]]) -> list[str]:
    """The providers whose verification does not cover exactly this configuration and these models."""
    from brain_nexus.media import cloudinary_store as cs

    path = _providers(environ)
    same = path.is_file() and _read(path) == provider_config(a, _read(path))
    sha = hashlib.sha256(path.read_bytes()).hexdigest() if same else None
    try:
        s = cs.StoreSettings.load(cs.default_config_path(environ))
        store = s.config_sha256() if a["client_id"] in s.allowed_tenants and s.cost_basis != "PENDING_OWNER" else None
    except cs.CloudinaryNotConfigured:
        store = None
    out = []
    for p in PROVIDERS:
        ov, pa, now = st[p]["OWNER_VERIFY"], st[p]["PROVIDER_APPROVE"], store if p == "cloudinary" else sha
        if not (ov and pa and now and ov["config_sha256"] == now and set(models[p]) <= set(pa["allowed_models"])):
            out.append(p)
    return out


def _go_ok(r: dict[str, Any] | None, lim: dict[str, int], operator: str) -> bool:
    return bool(r) and r["operator_actor_id"] == operator and r["max_requests"] == lim["go_requests"] and \
        r["max_microcredits"] == lim["go_microcredits"]  # type: ignore[index]


def guided(a: dict[str, Any] | None, io: dict[str, Any], path: Path, stage: str | None) -> dict[str, Any] | None:
    """Everything before the sentence: read the accounts, then ask the owner what only the owner can say. ``None``: it ends here."""
    import activation_questions as ask

    say = lambda *x: print(*x, file=io["stdout"], flush=True)  # noqa: E731
    a = ask.prefill(a or _read(TEMPLATE), new=a is None)
    if a.get("mode") == "staging":
        say("The questions are for a development test. For staging, fill in the file and start without --guided.")
        return None
    a["stage"] = stage or a["stage"]
    ask.save(path, a)
    say("STEP 1 of 3  Your accounts are read. This is free and orders nothing.\n")
    read_accounts(io, a)
    asked_later = {**a["prices"], "heygen_billing_step_seconds": a["prices"].get("heygen_billing_step_seconds") or 1}
    if wrong := account_problems({**a, "prices": asked_later}, io["environ"], {}):
        say("\nThis has to be solved first:\n" + "\n".join(f"  - {x}" for x in wrong))
        return None
    say("\nSTEP 2 of 3  A few questions. Your answers are kept in .local/benchmark_approval.json; \"no\" or an empty answer ends here.")
    try:
        why = ask.ask_all(a, say=say, read=io["input_fn"], today=datetime.now(timezone.utc).date(), keep=lambda x: ask.save(path, x))
    except EOFError:
        why = "no answer was typed"
    if why is not None:
        say(f"\nStopped: {why}. Nothing was authorized. Start the same command again to go on.")
        return None
    say("\nSTEP 3 of 3  Read this, then decide with one sentence.\n")
    return a


def main(argv: list[str] | None = None, *, io: dict[str, Any] | None = None) -> int:
    import openai_activation as cli

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", choices=("smoke", "full"), help="instead of the stage in the approval file")
    ap.add_argument("--again", nargs="+", default=[], metavar="D01,D06", help="make these finished pieces anew (paid again); without it, "
                                                                   "a finished piece is used again. D01=2 for the second time")
    ap.add_argument("--check", action="store_true", help="read only and offline: what is missing, what it can cost")
    ap.add_argument("--new", action="store_true", help="create the approval file with our proposals; nothing is accepted yet")
    ap.add_argument("--guided", action="store_true", help="human only, everything in one go: accounts, questions, one sentence")
    ap.add_argument("--read-accounts", action="store_true", help="human only, free reads: plans, voices, avatars, prices")
    ap.add_argument("--stop", action="store_true", help="anyone, at any time: stop all paid orders of this client now")
    ap.add_argument("--presenters", action="store_true", help="offline: the recommended presenters from the last reading")
    ap.add_argument("--previews", action="store_true", help="offline: a local page with the pictures from the last reading")
    ap.add_argument("--missing-clip", metavar="FILM", help="human only: one missing presenter clip for this finished film (its brief id)")
    ap.add_argument("--scene", metavar="u02", help="with --missing-clip: the scene that gets the presenter")
    ap.add_argument("--most-usd", metavar="0.90", help="with --missing-clip: your limit for the order; never more than USD 1.00")
    ap.add_argument("--show", action="store_true", help="with --missing-clip: only show scene, seconds, prices and wallet")
    ap.add_argument("--root", type=Path, help="with a reading command, from a worktree: the folder of the main project")
    args = ap.parse_args(argv)
    if bool(args.missing_clip) != bool(args.scene) or (not args.missing_clip and (args.most_usd or args.show)):
        ap.error("--missing-clip and --scene go together; --most-usd and --show only go with them")
    if args.root is not None and not (args.read_accounts or args.presenters or args.previews):
        ap.error("--root only goes with --read-accounts, --presenters or --previews")
    if args.root is not None and not (args.root / ".env").is_file():
        cli.emit({"event": "refused", "codes": ["SETTINGS_FILE_NOT_FOUND"], "looked_for": str(args.root / ".env"),
                  "network_calls": 0})
        return EXIT_REFUSED
    if io is None or args.root is not None:
        environ = (io or {}).get("environ", os.environ)
        io = {**(io or {}), "environ": environ,
              "settings": load_settings(environ, args.root.resolve() if args.root is not None else None)}
    io = {"stdin": sys.stdin, "stdout": sys.stdout, "environ": os.environ, "input_fn": input,
          "db_factory": cli._db_and_settings, "clients": _clients, **(io or {})}
    if args.presenters or args.previews:
        return show_presenters(io, page=args.previews)
    import activation_questions as ask

    def no_database(why: str) -> int:
        cli.emit({"event": "refused", "codes": ["DATABASE_NOT_REACHABLE"], "reasons": [why], "network_calls": 0,
                  "next": "start the services (./dev.sh up), then the same command again; saved answers are kept"})
        return EXIT_REFUSED

    path = approval_path(io["environ"])
    if args.new:
        if path.exists():
            cli.emit({"event": "refused", "codes": ["APPROVAL_FILE_EXISTS"], "network_calls": 0})
            return EXIT_REFUSED
        path.parent.mkdir(parents=True, exist_ok=True)
        ask.save(path, ask.prefill(_read(TEMPLATE)))
        print("Created .local/benchmark_approval.json with our proposals. Nothing is accepted yet. Fill in the rest yourself, or let\n"
              "./dev.sh activate-benchmark --guided ask you.", file=io["stdout"])
        return EXIT_OK
    try:
        a = _read(path)
    except ValueError:
        cli.emit({"event": "refused", "codes": ["APPROVAL_FILE_INVALID"], "network_calls": 0,
                  "reasons": ["the approval file is not valid JSON (a comma or a quote is missing)"]})
        return EXIT_REFUSED
    if args.read_accounts:
        return read_accounts(io, a)
    if args.guided:
        if (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
            return cli._refused(why)
        if (why := database_problem(io, (a or {}).get("client_id") or ask.TEST_CLIENT["client_id"])) is not None:
            return no_database(why)
        a = guided(a, io, path, args.stage)
        if a is None:
            return EXIT_REFUSED
    if a is None:
        cli.emit({"event": "refused", "codes": ["APPROVAL_FILE_MISSING"], "next": "./dev.sh activate-benchmark --new",
                  "network_calls": 0})
        return EXIT_REFUSED
    if args.stop:
        from brain_nexus.connectors import development_mode as dev
        from brain_nexus.connectors import staging_usage as su

        db, settings = io["db_factory"]()
        who = cli._principal("operator-cli", "operator", a["client_id"], human=False)
        su.shutdown(db, settings, who, reason="stopped with activate-benchmark --stop")
        dev.stop_now(db, settings, who, "STOPPED_BY_PERSON", detail="activate-benchmark --stop")
        dev.revoke(db, settings, who, reason="stopped with activate-benchmark --stop")
        print(f"All paid orders of {a['client_id']} are stopped. An authorised person can allow them again in the dashboard.",
              file=io["stdout"])
        return EXIT_OK
    if args.stage:
        a["stage"] = args.stage
    if args.again:
        from brain_nexus.media.benchmark.real import retake_problem

        try:  # PowerShell turns D01,D06 into separate words, so both ways of writing are read
            a["again"] = {k.strip(): int(n or 1) for k, _, n in (x.partition("=") for x in ",".join(args.again).split(",") if x.strip())}
            wrong = retake_problem(a["again"], a["stage"])
        except (ValueError, KeyError):
            wrong = "write the pieces like this: --again D01,D06"
        if wrong:
            cli.emit({"event": "refused", "codes": ["RETAKE_NOT_ALLOWED"], "reasons": [wrong], "network_calls": 0})
            return EXIT_REFUSED
    missing = problems(a, io["environ"], stage_order=not args.missing_clip)
    if args.check:
        if a.get("stage") in NEEDED:
            print("\n".join(table(a, plan_of(a)) if not missing else [most_line(a)]), file=io["stdout"])
        print("\n".join(["Still missing:", *(f"  - {m}" for m in missing)]) if missing else
              "The file is complete. Next: ./dev.sh activate-benchmark", file=io["stdout"])
        cli.emit({"event": "benchmark-activation-check", "ready": not missing, "missing": missing, "network_calls": 0})
        return EXIT_REFUSED if missing else EXIT_OK
    if not args.show and (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return cli._refused(why)
    if missing:
        cli.emit({"event": "refused", "codes": ["APPROVAL_FILE_INCOMPLETE"], "missing": missing, "network_calls": 0})
        return EXIT_REFUSED
    if not args.guided and (why := database_problem(io, a["client_id"])) is not None:
        return no_database(why)
    from brain_nexus.connectors.activation_b91 import ActivationError
    from brain_nexus.connectors.staging_usage import StagingUsageError

    try:
        if args.missing_clip:
            import missing_clip

            return missing_clip.authorize(a, io, film=args.missing_clip, scene=args.scene, typed_limit=args.most_usd, show=args.show)
        return run(a, io) if a["mode"] == "staging" else run_development(a, io)
    except (ActivationError, StagingUsageError) as e:
        cli.emit({"event": "refused", "codes": [e.code], "reasons": [e.message], "network_calls": 0})
    except Incomplete as e:
        cli.emit({"event": "refused", "codes": ["CONFIGURATION_INCOMPLETE"], "missing": e.missing, "network_calls": 0})
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
