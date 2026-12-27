"""A cheaper engine that people judged as good as the one in use becomes the setting of the brand, after a second person
approved it (Mission 45, CA44-V4C27; PROPOSED rules).

``options`` compares the engine in force with the others that did the same work for this brand: real orders only, enough
pieces decided by people on both sides, a confirmed charge on both sides. The monitoring run (W33) puts the first usable one
forward. When its approval is given by somebody else, ``on_decision`` writes the brand's own choice, provided that everything
still stands as it was measured. ``back`` takes it back. It holds for the voice, the pictures and the moving scenes of a piece
(``WORK``). Scenes have no fixed length, so they are compared by the second; a presenter's clip is no scene and never counts.
The writer of the script (``script``) is a setting of the brand too, but our own rules place no order that could be compared,
so nothing is put forward for it. A choice authorizes nothing: no provider is called here, and a
paid order still needs its own approval, budget and consent.
"""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, require_client_admin, row
from brain_nexus.core.engine_results import ENOUGH, LINES

PREFIX = "engine"
# the same count per engine instead of per model, with the seconds that were charged; scenes apart from every other clip
BY_ENGINE = text(LINES.text.replace(
    "coalesce(o.model_id, '') AS model_id", "CASE WHEN o.model_id = ANY(:scenes) THEN 'scene' ELSE '' END AS model_id").replace(
    " AS charged_orders,", " AS charged_orders, (sum(o.output_units) FILTER (WHERE o.charge_status = 'CONFIRMED' AND"
                           " o.cost_microcredits IS NOT NULL))::bigint AS charged_seconds,"))
NAMES = {"narration": "the engine of the voice", "speech_model": "the model of the voice", "pictures": "the engine of the pictures",
         "broll": "the engine of the moving scenes"}
# setting -> (kind of order, its mark in ``BY_ENGINE``, provider -> value of the setting; None: the provider is the value)
WORK: dict[str, tuple[str, str, dict[str, str] | None]] = {
    "narration": ("speech", "", None),
    "pictures": ("image", "", {"openai": "openai_image", "elevenlabs": "elevenlabs_image"}),
    "broll": ("video", "scene", {"heygen": "video_1", "elevenlabs": "elevenlabs_clip"})}
SAY = {"openai_image": "OpenAI pictures", "elevenlabs_image": "ElevenLabs pictures", "video_1": "HeyGen scenes",
       "elevenlabs_clip": "ElevenLabs scenes", "auto": "the automatic choice (HeyGen scenes)"}
CHANGES = text(
    "SELECT e.execution_id, e.created_at AS at, e.payload #> '{b6f,engine_change}' AS change, e.payload -> 'engine_back' AS back"
    " FROM brain_execution_events e JOIN brain_executions x ON x.execution_id = e.execution_id AND x.tenant_id = e.tenant_id"
    " WHERE e.tenant_id = :t AND x.brand_id = :b AND e.kind = 'approval' AND (e.payload #> '{b6f,engine_change}' IS NOT NULL"
    " OR e.payload -> 'engine_back' IS NOT NULL) ORDER BY e.created_at, e.event_id")


def _same(conn: Connection) -> Any:
    """The open transaction in the place of the database: everything is read as it stands in it."""
    return SimpleNamespace(scoped=lambda *_a: nullcontext(conn))


def _selection(conn: Connection, tenant: str, brand: str) -> tuple[Any, dict[str, tuple[str, ...]]]:
    from brain_nexus.media import provider_pipeline as pp
    from brain_nexus.media import provider_selection as ps

    sel = pp.resolve_safe(brand, tenant_id=tenant, db=_same(conn))[0]
    return sel, ps.open_options(conn, tenant, pp.in_reach(sel.client_may, sel.avatar, sel.voices))


def _scenes() -> list[str]:
    """The models that make moving scenes; the presenter's and the motion graphics' are others."""
    from brain_nexus.connectors.adapters.elevenlabs_flows import CLIP_MODELS
    from brain_nexus.media.benchmark.costs import PRICES

    return [str(PRICES["video_1"]["model_id"]), *sorted(CLIP_MODELS)]


def _engine_now(sel: Any, setting: str) -> str:
    """The engine behind the setting: automatic scenes are HeyGen's, except in economy quality (``provider_routing``)."""
    v = str(getattr(sel, setting))
    return v if (setting, v) != ("broll", "auto") else "picture" if sel.quality == "economy" else "video_1"


def _judge(setting: str, a: dict[str, Any], b: dict[str, Any], to: str, frm: str, is_open: bool) -> dict[str, Any] | None:
    """One other engine against the one in force. None: there is nothing to say about it yet, or it is not cheaper."""
    seen = [x["approved"] + x["rejected"] + x["sent_back"] for x in (a, b)]
    if min(seen) < ENOUGH or min(x["charged_orders"] for x in (a, b)) < ENOUGH:
        return None
    by = "charged_seconds" if setting == "broll" else "charged_orders"
    if not all(x.get(by) for x in (a, b)):  # a length nobody stored: not comparable
        return None
    cost = [x["charged_microcredits"] / x[by] for x in (a, b)]
    share = [x["approved"] / n for x, n in zip((a, b), seen, strict=True)]
    if cost[1] >= cost[0]:
        return None
    state = "fewer_approved" if share[1] < share[0] else "ready" if is_open else "not_open"
    return {"id": f"{PREFIX}:{setting}:{frm}>{to}", "setting": setting, "from_value": frm, "to_value": to, "state": state,
            "per": "second" if setting == "broll" else "order",
            "charged_before_microcredits": round(cost[0]), "charged_after_microcredits": round(cost[1]),
            "saving_pct": round(100 * (1 - cost[1] / cost[0])), "approved_before_pct": round(100 * share[0]),
            "approved_after_pct": round(100 * share[1]), "reviewed_before": seen[0], "reviewed_after": seen[1]}


def options(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Cheaper engines for work this brand can choose the engine of, the largest saving first."""
    sel, may = _selection(conn, tenant, brand)
    out: list[dict[str, Any] | None] = []
    at = {"t": tenant, "b": brand}
    rows = [dict(r) for r in conn.execute(BY_ENGINE, {**at, "scenes": _scenes()}).mappings() if not r["practice"]]
    for setting, (operation, mark, names) in WORK.items():
        real = {names[r["provider_id"]] if names else r["provider_id"]: r for r in rows if (r["operation"], r["model_id"]) == (operation, mark)
                and (names is None or r["provider_id"] in names)}
        engine = _engine_now(sel, setting)
        if (now := real.get(engine)) is not None:
            out += [_judge(setting, now, x, k, str(getattr(sel, setting)), k in may.get(setting, ())) for k, x in real.items() if k != engine]
    if sel.narration == "elevenlabs" and sel.speech_model:
        by = {r["model_id"]: dict(r) for r in conn.execute(LINES, at).mappings()
              if r["operation"] == "speech" and not r["practice"] and r["provider_id"] == "elevenlabs" and r["model_id"]}
        if (now := by.get(sel.speech_model)) is not None:
            out += [_judge("speech_model", now, x, k, sel.speech_model, k in may.get("speech_model", ())) for k, x in by.items() if k != sel.speech_model]
    return sorted((x for x in out if x), key=lambda x: (x["state"] != "ready", -x["saving_pct"], x["id"]))


def candidates(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """What the monitoring run puts forward: one change at a time. The check is independent: people who judged the pieces
    did not choose the engine from a list of prices."""
    first = next((x for x in options(conn, tenant, brand) if x["state"] == "ready"), None)
    return [] if first is None else [{
        "candidate_id": first["id"], "baseline_units": first["charged_before_microcredits"] / 1e6,
        "candidate_units": first["charged_after_microcredits"] / 1e6, "independent_regression": "PASS",
        "regression_run_by": "the people who decided about the pieces", "proposed_by": "the stored orders of the brand"}]


def _parts(cid: str) -> tuple[str, str, str] | None:
    head, _, rest = cid.partition(":")
    setting, _, both = rest.partition(":")
    frm, _, to = both.partition(">")
    return (setting, frm, to) if head == PREFIX and setting in NAMES and frm and to else None


def proposed(w33: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The change a finished run proposes. Only of a run the server filled itself: typed figures never change a setting."""
    if not w33.get("from_records"):
        return None
    for o in steps:
        for r in o.get("rows") or [] if o.get("capability_id") == "V4C27" else ():
            if r.get("decision") == "PROMOTION_PROPOSED" and (p := _parts(str(r.get("candidate_id")))):
                pct = round(100 * (r.get("estimated_saving_ratio") or 0))
                a, b = (SAY.get(v, v) for v in p[1:])
                return {"id": r["candidate_id"], "setting": p[0], "from_value": p[1], "to_value": p[2], "saving_pct": pct,
                        "title": f"Cheaper engine for this brand: {a} to {b}",
                        "text": f"Approving this changes {NAMES[p[0]]} of this brand from {a} to {b}, about {pct} percent"
                                f" cheaper per {'second' if p[0] == 'broll' else 'order'}. It calls no provider and can be taken back."}
    return None


def on_decision(db: Any, settings: Any, exec_row: dict[str, Any], decision: str, actor: str) -> dict[str, Any] | None:
    """None: the run proposed no change of an engine."""
    from brain_nexus.media.provider_selection import ClientChoices, in_use

    c = (exec_row.get("result") or {}).get("engine_change")
    if not c:
        return None
    base = {k: c[k] for k in ("id", "setting", "from_value", "to_value", "saving_pct")} | {"applied": False}
    if decision != "GO":
        return {**base, "why": "Refused: the engine stays."}
    t, b, key = exec_row["tenant_id"], exec_row["brand_id"], c["setting"]
    with db.scoped(t, b) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('engine-change:' || :t || :b))"), {"t": t, "b": b})
        sel, may = _selection(conn, t, b)
        if (now := in_use(sel, key)) != c["from_value"]:
            return {**base, "why": f"Not changed: {SAY.get(str(now), now) or 'another setting'} is in use since it was measured."}
        if c["to_value"] not in may.get(key, ()):
            return {**base, "why": "Not changed: this engine is no longer open to the client."}
        if c["id"] not in {x["id"] for x in options(conn, t, b) if x["state"] == "ready"}:
            return {**base, "why": "Not changed: the figures no longer say that it is cheaper and as good."}
        r = ClientChoices.stored(conn, t, b, lock=True)
        old = dict(r["choice"]) if r else {}
        try:
            with conn.begin_nested():
                ClientChoices(db, settings).write(conn, actor, t, b, r, {**old, key: c["to_value"]},
                                                  why={"approval_id": str(exec_row["approval_id"]), "engine_change": c["id"]})
        except ClientError as e:
            return {**base, "why": f"Not changed: {e.message}."}
    return {**base, "applied": True, "own_before": old.get(key), "why": "Changed from {} to {} for this brand.".format(*(SAY.get(c[k], c[k]) for k in ("from_value", "to_value")))}


def history(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Newest first: what was decided, whether it took effect, and who took it back why."""
    out: dict[str, dict[str, Any]] = {}
    for r in (row(x) for x in conn.execute(CHANGES, {"t": tenant, "b": brand}).mappings()):
        if r["change"]:
            out[r["execution_id"]] = {**r["change"], "execution_id": r["execution_id"], "at": r["at"], "taken_back": None}
        elif r["execution_id"] in out:
            out[r["execution_id"]]["taken_back"] = {**r["back"], "at": r["at"]}
    return list(reversed(out.values()))


def view(conn: Connection, tenant: str, brand: str) -> dict[str, Any]:
    """The options and the changes. Only the last change that is still in force can be taken back."""
    from brain_nexus.media.provider_selection import in_use

    sel = _selection(conn, tenant, brand)[0]
    done = history(conn, tenant, brand)
    last = next((x for x in done if x["applied"] and x["taken_back"] is None), None)
    for x in done:
        x["can_go_back"] = x is last and in_use(sel, x["setting"]) == x["to_value"]
    return {"options": options(conn, tenant, brand), "changes": done[:20]}


def back(db: Any, settings: Any, store: Any, p: Principal, tenant: str, brand: str, execution_id: str, reason: str) -> None:
    """The brand's own choice as it was before the change; a choice made since is never overwritten."""
    from brain_nexus.media.provider_selection import ClientChoices

    require_client_admin(p, tenant)
    with db.scoped(tenant, brand) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('engine-change:' || :t || :b))"), {"t": tenant, "b": brand})
        c = next((x for x in view(conn, tenant, brand)["changes"] if x["execution_id"] == execution_id), None)
        if c is None:
            raise ClientError(404, "NOT_FOUND", "no change of an engine is on record here")
        r = ClientChoices.stored(conn, tenant, brand, lock=True)
        if not c["can_go_back"] or r is None or r["choice"].get(c["setting"]) != c["to_value"]:
            raise ClientError(409, "NOTHING_TO_TAKE_BACK", "this change is no longer in force")
        new = {k: v for k, v in r["choice"].items() if k != c["setting"]} | (
            {c["setting"]: c["own_before"]} if c.get("own_before") else {})
        ClientChoices(db, settings).write(conn, p.actor_id, tenant, brand, r, new, why={"taken_back": c["id"], "reason": reason})
        store.note(conn, execution_id, "approval", {"engine_back": {"by": p.actor_id, "reason": reason}})


__all__ = ["back", "candidates", "history", "on_decision", "options", "proposed", "view"]
