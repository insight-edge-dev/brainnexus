"""The words of a real production run come from the language model, or the run stops (Mission 44, OP-11).

A run in ``real`` mode asks once for the script of its piece (``intelligence.script_task``): approved knowledge in, the
finished words and one picture idea per scene out. When it cannot be written (a closed gate, no verified price, an answer
that is still wrong after one repair, a claim without a source) the run ends BLOCKED; the sample words of the simulated run
are never used instead. The claim ledger, the claim check, the content policy and the language check then read these words.

Mission 45 (V4C04, PROPOSED): where a person chose the second writer for this piece (setting ``script``), our own rules put it
together from whole approved sentences (``intelligence.own_script``). It is never taken by itself when the model is away.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from brain_nexus.agents.central_brain import brand_voice

MADE_WITH_AI = {"en": "Made with AI.", "hi": "AI की मदद से बनाया गया।"}  # the last line under every real piece
ASSET_GONE = "REAL_ASSET_MISSING"
ARTICLE = "article"  # the format of an article for the website (C065)
HOLD = "real_hold"  # state: why this real run stopped; every later stage is BLOCKED with it


def text_of(s: dict[str, Any]) -> str:
    if s.get("post_text"):  # Mission 45: a person wrote the words that go out with the piece
        return "\n\n".join(x for x in (s["title"], s["post_text"], s.get("cta"), s.get("notice")) if x)
    if s.get("format") == ARTICLE:  # read on a page: every heading stands on its own line
        return "\n\n".join([s["title"], s["hook"], s["key_message"], *(f"{p['heading']}\n{p['text']}" for p in s["points"]),
                            s["closing"], *(s[k] for k in ("cta", "notice") if s.get(k))])
    return "\n\n".join([s["title"], s["hook"], s["key_message"], *(f"{p['heading']}. {p['text']}" for p in s["points"]),
                        s["closing"], *(s[k] for k in ("cta", "notice") if s.get(k))])


def piece_sha(script_sha256: str, files: list[str]) -> str:
    """What a person approves for a real piece: exactly the words of its script and exactly its finished files."""
    return hashlib.sha256(json.dumps({"files": sorted(files), "script_sha256": script_sha256}, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def notice_in(language: str | None, tenant: str | None, brand: str | None) -> str:
    """The financial notice under a piece: the version in force in its language and the English sentence every check looks for."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media.creative.language import approved, for_brand

    with for_brand(tenant, brand):
        own = approved(str(language or "en").split("-")[0], FINANCE_DISCLAIMER)
    return FINANCE_DISCLAIMER if own in (None, FINANCE_DISCLAIMER) else f"{own}\n{FINANCE_DISCLAIMER}"


def overlay(full: dict[str, Any], s: dict[str, Any] | None) -> dict[str, Any]:
    """The generation run as the checks read it: with the words of the real script."""
    if not s:
        return full
    return {**full, "result": {**(full.get("result") or {}), "title": s["title"], "payload": text_of(s),
                               "payload_sha256": s["sha256"], "claims": []}}


def copy_of(s: dict[str, Any], run_id: str) -> dict[str, Any]:
    """The Creative Lab's copy: exactly these words."""
    return {"exact": True, "script_ref": f"production-run:{run_id}", "headline": s["title"][:140], "hook": s["hook"],
            "key_message": s["key_message"], "points": [f"{p['heading']}: {p['text']}" for p in s["points"]],
            "takeaway": s["closing"], "pictures": s["pictures"], "place": s.get("place") or "", "scenes": s.get("scenes") or []}


def description(s: dict[str, Any], chapters: list[tuple[int, str]]) -> str:
    """The text under the piece: its message, its chapters or steps, the notice and the line that it was made with AI. The
    reviewer reads it in the package before the approval; a publication job makes it again from the approved script."""
    ai = MADE_WITH_AI.get(str(s.get("language") or "en"), MADE_WITH_AI["en"])
    if s.get("post_text"):  # Mission 45
        return "\n\n".join(x for x in (s["post_text"], s.get("cta"), s.get("notice"), ai) if x)
    rows = [f"{a // 60}:{a % 60:02d} {t}" for a, t in chapters] if len(chapters) >= 3 else [f"• {p['heading']}" for p in s["points"]]
    return "\n\n".join(x for x in (s["key_message"], "\n".join(rows), s["closing"], s.get("cta"), s.get("notice"), ai) if x)


def search_view(s: dict[str, Any]) -> dict[str, str]:
    """Title, text and address of an article for a search engine, from its own words. The limits are those of W11; an address
    has Latin letters only, so a Hindi title gets a neutral one that a person may change with the website."""
    from brain_nexus.agents.central_brain.skills_article import META_DESCRIPTION_MAX, META_TITLE_MAX, _clip, slugify

    slug = slugify(s["title"]) if str(s.get("language") or "en") == "en" else ""
    return {"title": _clip(s["title"], META_TITLE_MAX), "description": _clip(s["key_message"], META_DESCRIPTION_MAX),
            "slug": slug or f"article-{hashlib.sha256(s['title'].encode('utf-8')).hexdigest()[:8]}"}


def outgoing(s: dict[str, Any], chapters: list[tuple[int, str]], *, video: bool) -> str:
    """What a person edits: the text of the post without its title, its link, the notice and the line about AI."""
    if s.get("post_text"):
        return s["post_text"]
    plain = {**s, "notice": None, "cta": None}
    whole = description(plain, chapters).rsplit("\n\n", 1)[0] if video else text_of(plain)
    return whole if video else whole.removeprefix(s["title"]).strip()


def stated(s: dict[str, Any] | None, words: str) -> str:
    """The words that state something: without the one line the fixed rule added (a fixed label and a registered page). A line
    a person wrote is a statement like any other and stays."""
    if s and s.get("cta") and not s.get("edited_by") and (s.get("link") or {}).get("code") == "ADDED":
        return words.replace(f"\n\n{s['cta']}", "", 1)
    return words


def _linked(ctx: Any, s: dict[str, Any], platform: str) -> dict[str, Any]:
    """The words with the piece's own measured link, or with the reason why they have none, and their hash. It happens before
    the words are stored: whoever approves them approves the link."""
    from brain_nexus.agents.central_brain.production_package import _limits
    from brain_nexus.publishing import measured_link

    s = {k: v for k, v in s.items() if k not in ("cta", "link", "sha256")}  # words of an earlier try carry its link
    if platform == "website":  # the links of an article belong to its page, and no website is connected
        got = measured_link.none("WEBSITE")
        return {**s, "link": {k: got[k] for k in ("code", "text", "page")}, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}
    with ctx.co.svc.db.scoped(ctx.p.scope.tenant_id, ctx.runner.brand_id) as conn:
        got = measured_link.choose(conn, ctx.p.scope.tenant_id, ctx.runner.brand_id, platform=platform, topic=str(ctx.req["topic"]),
                                   piece=ctx.runner.out_dir.name, language=str(s.get("language") or "en"),
                                   property_id=ctx.runner.property_id)
    if got["line"]:
        new = {**s, "cta": got["line"]}
        video = platform == "youtube"  # its chapters get their times later: up to eight characters each
        size = len(description(new, [])) + 8 * len(s["points"]) if video else len(text_of(new))
        if size > _limits()["youtube_description_max" if video else "whatsapp_text_max"]:
            got = measured_link.none("TOO_LONG")
        else:
            s = new
    return {**s, "link": {k: got[k] for k in ("code", "text", "page")}, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}


def unused(ctx: Any, facts: list[dict[str, str]], *, format_key: str, language: str,
           said: list[str] | None = None, engine: str = "openai_text") -> tuple[dict[str, Any], str] | None:
    """The newest script that was paid for the same piece and never became one, because a picture, voice or clip was missing
    (Mission 44, D-56). Only for the same topic, format, language, the same words of the client about its content and exactly
    the facts as they are approved now. A script of our own rules is used again only where they are chosen again."""
    from brain_nexus.agents.central_brain.intelligence import own_script

    store = getattr(getattr(ctx, "co", None), "store", None)
    if store is None:
        return None
    now = {f["item_id"]: hashlib.sha256(f["text"].encode()).hexdigest() for f in facts}
    for row in store.list(ctx.p.scope.tenant_id, ctx.runner.brand_id, limit=200):
        o, st = row.get("objective") or {}, (row.get("result") or {}).get("state") or {}
        s = st.get("script")
        if not isinstance(s, dict) or not str(st.get(HOLD) or "").startswith(ASSET_GONE) or o.get("ai_mode") != "real" \
                or str(row["execution_id"]) == ctx.runner.out_dir.name:
            continue
        if s.get("model_id") == own_script.MODEL_ID and engine != own_script.ENGINE:
            continue
        if o.get("topic") == ctx.req["topic"] and (s.get("format"), s.get("language")) == (format_key, language) \
                and s.get("facts_sha256") == now and (s.get("client_said") or []) == (said or []) and s.get("sha256") == hashlib.sha256(text_of(s).encode()).hexdigest():
            return s, str(row["execution_id"])
    return None


def written_by(s: dict[str, Any]) -> dict[str, Any]:
    """Who wrote these words, as the stage records it."""
    from brain_nexus.agents.central_brain.intelligence import own_script

    if s.get("model_id") == own_script.MODEL_ID:
        return {"kind": "local", "provider_id": "local", "model_id": own_script.MODEL_ID, "synthetic": False, "ai_generated": False,
                "origin": "own_rules"}
    return {"kind": "real", "provider_id": "openai", "model_id": s.get("model_id"), "synthetic": False, "ai_generated": True}


def _writer(ctx: Any) -> str:
    """The writer in force for this piece. A selection that cannot be read is a hold: no other writer is taken instead."""
    from brain_nexus.agents.central_brain.production_b9c import _studio_layers
    from brain_nexus.media import provider_pipeline as pp
    from brain_nexus.scenarios.runner import _Held

    sel, why = pp.resolve_safe(ctx.runner.brand_id, ctx.req.get("automation_id"), tenant_id=ctx.p.scope.tenant_id, db=ctx.co.svc.db,
                               language=ctx.req.get("language") or "en", content_type=ctx.spec.key, **_studio_layers(ctx.req))
    if why:
        raise _Held(f"PROVIDER_SELECTION_UNREADABLE: {why[:120]}", {"asset": "script"})
    return sel.script


def write(ctx: Any, rec: Any, *, format_key: str, platform: str, language: str) -> dict[str, Any]:
    """Ask for the script; ``rec`` is filled. Raises ``_Held``; the caller remembers why for the later stages."""
    from brain_nexus.agents.central_brain import topic_choice
    from brain_nexus.agents.central_brain.intelligence import own_script
    from brain_nexus.agents.central_brain.intelligence.script_task import SHAPES
    from brain_nexus.agents.central_brain.model_tasks import ModelTaskHeld
    from brain_nexus.scenarios.runner import _Held, is_financial

    facts, own = ctx._facts(), _writer(ctx) == own_script.ENGINE
    if ctx.ai.effective_mode != "real" and not own:
        why = ", ".join(sorted({r["code"] for r in ctx.ai.refusals})) or "the model is not available"
        raise _Held(f"REAL_SCRIPT_MISSING: the script cannot be ordered now ({why})",
                    {"provider_id": "openai", "asset": "script", "refusals": ctx.ai.refusals[:20]})
    if format_key not in SHAPES:
        raise _Held(f"REAL_SCRIPT_MISSING: no script is written for the format {format_key}", {"asset": "script"})
    if not facts:
        raise _Held(f"NO_APPROVED_FACTS: nothing approved is known about '{str(ctx.req['topic'])[:80]}'; add and approve "
                    "knowledge on it" + topic_choice.also_waiting(ctx.co.svc.db, ctx.p.scope.tenant_id, ctx.runner.brand_id), {"asset": "script"})
    said = brand_voice.lines_for_model(brand_voice.of_execution(ctx.st["full"]))  # Mission 45: tone, audience, wishes
    if (old := unused(ctx, facts, format_key=format_key, language=language, said=said,
                      engine=own_script.ENGINE if own else "openai_text")) is not None:
        s, run = _linked(ctx, {**old[0], "first_run": old[0].get("first_run") or old[1]}, platform), old[1]  # its design follows from the first try
        prov = {**written_by(s), "written_for_run": run, "note": "written in an earlier try of this piece; not ordered again"}
        return _take(ctx, rec, s, prov, f"script of the earlier try {run[:8]}, not ordered again: ")
    ask = {"topic": str(ctx.req["topic"])[:200], "format": format_key, "platform": platform, "language": language, "knowledge": facts,
           **({"client_said": said} if said else {}), "category": str((ctx.st["full"].get("intent") or {}).get("domain") or "")}
    try:
        out, prov = own_script.write(ask, {k["item_id"]: k.get("title") or "" for k in ctx._kn_full()}) if own else ctx.ai.run("script", ask)
    except own_script.NotEnough as e:
        raise _Held(f"REAL_SCRIPT_MISSING: {e}"[:400], {"asset": "script"}) from e
    except ModelTaskHeld as e:
        raise _Held(f"REAL_SCRIPT_MISSING: {str(e.reason)[:300]}", {"provider_id": "openai", "asset": "script",
                                                                    "model_task": e.record()}) from e
    if prov["kind"] not in ("real", "local"):
        raise _Held(f"REAL_SCRIPT_MISSING: {prov.get('fallback_reason') or 'no answer of the provider'}",
                    {"provider_id": "openai", "asset": "script"})
    pics = out["pictures"]
    s = {"title": out["title"], "hook": out["hook"], "key_message": out["key_message"]["text"],
         "points": [{"heading": p["heading"], "text": p["text"], "sources": p["evidence_ids"]} for p in out["points"]],
         "closing": out["closing"], "pictures": [pics["opening"], *pics["points"], pics["closing"]],
         "place": pics.get("place") or "", "scenes": [{"treatment": x["treatment"], "diagram": x["diagram"]} for x in out.get("scenes") or ()],
         "language": language, "format": format_key, "model_id": prov.get("model_id"),
         "sources": sorted({x for p in out["points"] for x in p["evidence_ids"]} | set(out["key_message"]["evidence_ids"])),
         "facts_sha256": {f["item_id"]: hashlib.sha256(f["text"].encode()).hexdigest() for f in facts},
         **({"client_said": said} if said else {})}
    if is_financial(ctx.st["full"]):  # the notice the engine puts on every page of a financial piece belongs to its words
        s["notice"] = notice_in(language, ctx.p.scope.tenant_id, ctx.runner.brand_id)
    return _take(ctx, rec, _linked(ctx, s, platform), prov, "")


def _take(ctx: Any, rec: Any, s: dict[str, Any], prov: dict[str, Any], head: str) -> dict[str, Any]:
    """These are the words of the run, if the content policy lets them through."""
    from brain_nexus.media.creative.language import prohibited
    from brain_nexus.scenarios import claims_adapter
    from brain_nexus.scenarios.runner import _Held, is_financial

    ctx.runner._art(ctx.st, rec, "script.json", {"script": s, "provenance": prov})
    bad = [f for f in claims_adapter.policy_findings(text_of(s), financial=is_financial(ctx.st["full"]))
           if f["severity"] == "BLOCK"]
    if bad or (hi := prohibited(text_of(s))):
        raise _Held("REAL_SCRIPT_REFUSED: the content policy refuses these words: " + ", ".join(
            [f["rule_id"] if "rule_id" in f else json.dumps(f)[:80] for f in bad] or hi)[:300],
            {"provider_id": prov["provider_id"], "asset": "script", "policy": bad})
    rec.evidence.update(script={k: v for k, v in s.items() if k != "facts_sha256"}, title=s["title"],
                        payload_sha256=s["sha256"], sources=s["sources"])
    rec.reason = (f"{head}script written by {s['model_id']} from {len(s['sources'])} approved fact(s): {len(s['points'])} points, "
                  f"one picture idea per scene; every claim UNVERIFIED until a person has read it")
    ctx.remember("script", s)
    return prov


__all__ = ["HOLD", "MADE_WITH_AI", "copy_of", "description", "outgoing", "overlay", "piece_sha", "search_view", "text_of", "unused", "write", "written_by"]
