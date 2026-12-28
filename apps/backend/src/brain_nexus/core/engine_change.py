"""A cheaper engine that people judged as good as the one in use becomes the setting of the brand, after a second person
approved it (Mission 45, CA44-V4C27, T46, W33; PROPOSED rules).

``options`` compares the engine in force with the others that did the same work for this brand: real orders only, enough
pieces decided by people on both sides, a confirmed charge on both sides. The monitoring run (W33) puts the first usable one
forward. When its approval is given by somebody else, ``on_decision`` writes the brand's own choice, provided that everything
still stands as it was measured. ``back`` takes it back. After a change the
pieces ordered since are compared with the engine used before (``_since``): when people approve fewer of them, going back is
proposed, and an administrator decides. ``compared`` says for every other engine what came out and why it is not put forward;
each monitoring run keeps that in its record. It holds for the voice, the pictures and the moving scenes of a piece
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
_OF_BRAND = "r.brand_id = :b)"
LATER = {q: text(q.text.replace(_OF_BRAND, "r.brand_id = :b AND r.created_at > CAST(:since AS timestamptz))")) for q in (LINES, BY_ENGINE)}  # only orders after a change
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


def _reviewed(x: dict[str, Any]) -> int:
    return int(x["approved"] + x["rejected"] + x["sent_back"])


def _judge(setting: str, a: dict[str, Any], b: dict[str, Any], to: str, frm: str, is_open: bool) -> dict[str, Any] | None:
    """One other engine against the one in force. None: there is nothing to say about it yet, or it is not cheaper."""
    seen = [_reviewed(x) for x in (a, b)]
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
            "approved_after_pct": round(100 * share[1]), "reviewed_before": seen[0], "reviewed_after": seen[1],
            "usual_before_ms": a.get("usual_ms"), "usual_after_ms": b.get("usual_ms")}


# an engine without a single real order
NONE = {"approved": 0, "rejected": 0, "sent_back": 0, "charged_orders": 0, "charged_microcredits": None, "charged_seconds": None, "usual_ms": None}


def _delivered(conn: Connection, tenant: str, brand: str, setting: str, since: Any = None) -> dict[str, dict[str, Any]]:
    """What each engine of this setting did for the brand with real orders: value of the setting -> its line."""
    model = setting == "speech_model"
    q, at = LINES if model else BY_ENGINE, {"t": tenant, "b": brand}
    if not model:
        at["scenes"] = _scenes()
    if since is not None:
        q, at["since"] = LATER[q], since
    rows = [dict(r) for r in conn.execute(q, at).mappings() if not r["practice"]]
    if model:
        return {r["model_id"]: r for r in rows if r["operation"] == "speech" and r["provider_id"] == "elevenlabs" and r["model_id"]}
    operation, mark, names = WORK[setting]
    return {names[r["provider_id"]] if names else r["provider_id"]: r for r in rows if (r["operation"], r["model_id"]) == (operation, mark)
            and (names is None or r["provider_id"] in names)}


def _pairs(conn: Connection, tenant: str, brand: str) -> list[tuple[str, dict[str, Any], dict[str, Any], str, str, bool]]:
    """The engine in force beside each other one that did the same work: what ``_judge`` takes."""
    sel, may = _selection(conn, tenant, brand)
    out = []
    for setting in (*WORK, "speech_model"):
        engine = _engine_now(sel, setting)
        if engine == "picture" or (setting == "speech_model" and not (sel.narration == "elevenlabs" and sel.speech_model)):
            continue  # economy quality has no moving scenes; only ElevenLabs lets a brand choose the model of the voice
        real = _delivered(conn, tenant, brand, setting)
        out += [(setting, real.get(engine, NONE), x, k, str(getattr(sel, setting)), k in may.get(setting, ())) for k, x in real.items() if k != engine]
    return out


def options(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Cheaper engines for work this brand can choose the engine of, the largest saving first."""
    out = [_judge(*x) for x in _pairs(conn, tenant, brand)]
    sel = _selection(conn, tenant, brand)[0]
    failed = {(c["setting"], c["to_value"]) for c in history(conn, tenant, brand)
              if c["applied"] and c["taken_back"] and _since(conn, tenant, brand, sel, c)["state"] == "fewer_approved"}
    for x in out:
        if x and x["state"] == "ready" and (x["setting"], x["to_value"]) in failed:
            x["state"] = "tried_and_worse"  # it was in use here and people approved less: not put forward again
    return sorted((x for x in out if x), key=lambda x: (x["state"] != "ready", -x["saving_pct"], x["id"]))


RESULT = {"ready": "cheaper and as good", "fewer_approved": "cheaper, but fewer pieces were approved", "not_open": "cheaper and as good, but not open to this client",
          "tried_and_worse": "cheaper, but it was in use here, people approved fewer pieces and it was taken back"}


def _said(setting: str, a: dict[str, Any], b: dict[str, Any], x: dict[str, Any] | None) -> tuple[str, str]:
    """What came out of one comparison: a word for the record and the figures in a sentence."""
    if x is not None:
        time = [x["usual_before_ms"], x["usual_after_ms"]]
        return x["state"], (f"{RESULT[x['state']]}. {x['saving_pct']} percent less per {x['per']}; approved {x['approved_after_pct']} percent of"
                            f" {x['reviewed_after']} pieces, before {x['approved_before_pct']} percent of {x['reviewed_before']}"
                            + ("" if None in time else f"; usual time {time[1] / 1000:.1f} s, before {time[0] / 1000:.1f} s"))
    seen, charged = [_reviewed(y) for y in (b, a)], [y["charged_orders"] for y in (b, a)]
    if min(*seen, *charged) < ENOUGH:
        return "not_enough_runs", (f"not enough runs. People decided about {seen[0]} and {seen[1]} pieces, and {charged[0]} and {charged[1]} orders"
                                   f" have a confirmed charge; {ENOUGH} of each are needed")
    if setting == "broll" and not (a.get("charged_seconds") and b.get("charged_seconds")):
        return "not_measured", "the length of the scenes is not on record, so the charges cannot be compared"
    return "not_cheaper", "not cheaper"


def compared(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Every other engine that did the same work with real orders, what came out, and why it is not put forward. The monitoring run
    stores it, so that later everybody can read what was known on that day."""
    out = [worse] if (worse := _back_advice(conn, tenant, brand)) else []
    known = {x["id"]: x for x in options(conn, tenant, brand)}
    for setting, a, b, to, frm, _open in _pairs(conn, tenant, brand):
        cid, what = f"{PREFIX}:{setting}:{frm}>{to}", NAMES[setting]
        state, said = _said(setting, a, b, known.get(cid))
        out.append({"comparison_id": cid, "state": state,
                    "text": f"{what[:1].upper()}{what[1:]}, {SAY.get(to, to)} beside {SAY.get(frm, frm)}: {said}."})
    return out or [{"comparison_id": "engine:none", "state": "nothing_to_compare",
                    "text": "No other engine did the same work for this brand with real orders, so there is nothing to compare."}]


def _since(conn: Connection, tenant: str, brand: str, sel: Any, c: dict[str, Any]) -> dict[str, Any]:
    """What people decided about the pieces ordered after a change, beside the engine used before it."""
    setting = c["setting"]
    was = _engine_now(SimpleNamespace(**{setting: c["from_value"]}, quality=sel.quality), setting)
    old = _delivered(conn, tenant, brand, setting).get(was, NONE)
    new = _delivered(conn, tenant, brand, setting, c["at"]).get(c["to_value"], NONE)
    seen = [_reviewed(x) for x in (old, new)]
    share = [x["approved"] / n if n else 0.0 for x, n in zip((old, new), seen, strict=True)]
    return {"reviewed": seen[1], "approved_pct": round(100 * share[1]) if seen[1] else None,
            "reviewed_before": seen[0], "approved_before_pct": round(100 * share[0]) if seen[0] else None,
            "state": "not_enough_runs" if min(seen) < ENOUGH else "fewer_approved" if share[1] < share[0] else "as_good"}


def _back_advice(conn: Connection, tenant: str, brand: str) -> dict[str, Any] | None:
    """Going back is proposed when people approve fewer pieces since the change. An administrator does it, never the program."""
    c = next((x for x in view(conn, tenant, brand)["changes"] if x["can_go_back"] and x["since"]["state"] == "fewer_approved"), None)
    if c is None:
        return None
    now = c["since"]
    frm, to = (SAY.get(c[k], c[k]) for k in ("from_value", "to_value"))
    return {"comparison_id": f"{PREFIX}-back:{c['setting']}:{c['to_value']}>{c['from_value']}", "state": "worse_since_the_change", "text":
            f"Going back from {to} to {frm} is proposed: since the change people approved {now['approved_pct']} percent of {now['reviewed']} pieces,"
            f" with the engine before it {now['approved_before_pct']} percent of {now['reviewed_before']}. An administrator of the client decides."}


def candidates(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """What the monitoring run puts forward: one change at a time, and going back before anything new. The check is independent:
    people who judged the pieces did not choose the engine from a list of prices."""
    who = {"regression_run_by": "the people who decided about the pieces", "proposed_by": "the stored orders of the brand"}
    if worse := _back_advice(conn, tenant, brand):  # the change failed; no saving is counted for it
        return [{"candidate_id": worse["comparison_id"], "baseline_units": 0, "candidate_units": 0, "independent_regression": "FAIL", **who}]
    first = next((x for x in options(conn, tenant, brand) if x["state"] == "ready"), None)
    return [] if first is None else [{
        "candidate_id": first["id"], "baseline_units": first["charged_before_microcredits"] / 1e6,
        "candidate_units": first["charged_after_microcredits"] / 1e6, "independent_regression": "PASS", **who}]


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


def on_decision(db: Any, settings: Any, exec_row: dict[str, Any], decision: str, actor: str, *, person: bool) -> dict[str, Any] | None:
    """None: the run proposed no change of an engine. ``person``: a human decided; nobody else changes a setting."""
    from brain_nexus.media.provider_selection import ClientChoices, in_use

    c = (exec_row.get("result") or {}).get("engine_change")
    if not c:
        return None
    base = {k: c[k] for k in ("id", "setting", "from_value", "to_value", "saving_pct")} | {"applied": False}
    if decision != "GO":
        return {**base, "why": "Refused: the engine stays."}
    if not person:
        return {**base, "why": "Not changed: only a person can approve another engine."}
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
    """The options and the changes. Of each setting the last change that is still in force can be taken back; ``since``
    says how people judged the pieces ordered after it."""
    from brain_nexus.media.provider_selection import in_use

    sel = _selection(conn, tenant, brand)[0]
    done = history(conn, tenant, brand)
    last: dict[str, dict[str, Any]] = {}
    for x in done:
        if x["applied"] and x["taken_back"] is None:
            last.setdefault(x["setting"], x)
        x["can_go_back"] = x is last.get(x["setting"]) and in_use(sel, x["setting"]) == x["to_value"]
        x["since"] = _since(conn, tenant, brand, sel, x) if x["can_go_back"] else None
    return {"options": options(conn, tenant, brand), "changes": done[:20]}


def back(db: Any, settings: Any, store: Any, p: Principal, tenant: str, brand: str, execution_id: str, reason: str) -> None:
    """The brand's own choice as it was before the change; a choice made since is never overwritten. Had it none and the administrators
    chose another engine for it since, the engine from before becomes its own choice: going back never leaves the new one in use."""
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
        why = {"taken_back": c["id"], "reason": reason}
        ClientChoices(db, settings).write(conn, p.actor_id, tenant, brand, r, new, why=why)
        sel, may = _selection(conn, tenant, brand)
        was = _engine_now(SimpleNamespace(**{c["setting"]: c["from_value"]}, quality=sel.quality), c["setting"])
        if _engine_now(sel, c["setting"]) != was:
            if c["from_value"] not in may.get(c["setting"], ()):
                raise ClientError(409, "OLD_ENGINE_NOT_OPEN", "the engine from before is no longer open to this client; choose another one in its settings")
            ClientChoices(db, settings).write(conn, p.actor_id, tenant, brand, ClientChoices.stored(conn, tenant, brand, lock=True),
                                              {**new, c["setting"]: c["from_value"]}, why=why)
        store.note(conn, execution_id, "approval", {"engine_back": {"by": p.actor_id, "reason": reason}})


__all__ = ["back", "candidates", "compared", "history", "on_decision", "options", "proposed", "view"]
