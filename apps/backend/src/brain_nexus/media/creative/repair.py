"""Bounded, component-first repair (Mission 41 Lane C, operator-approved beyond RC4, OP-16; sandbox, pre-T00).

``plan`` turns the failing, repairable checks of a QC report into ONE repair attempt:

* component first: the failed typography layer (another, more compact type scale for that unit; the type and the
  surfaces holding it are re-rendered, background, artwork and chart layers are reused from the store), the chart
  layer, a single artwork layer (another seed), the caption timing or the audio level of a video (the joined scenes
  and storyboard are reused: no scene is re-rendered);
* full regeneration only when the failure is not component-level (wrong frame, preview scale, layer mismatch, a video
  scene's typography) or when the same check still fails after its component was repaired.

``run`` drives the attempts with deterministic limits: at most ``MAX_ATTEMPTS`` attempts and ``BUDGET_UNITS`` render
units reserved per item (each attempt reserves its estimated cost BEFORE it runs; an attempt that would exceed the cap
is refused). When the quality stays unacceptable the item is HELD with the reason. A repair never approves, accepts or
publishes anything; mandatory holds (financial accuracy, rights, compliance, authorization) are never "repaired".

* the assets that are there first: words that stand on the picture's subject, or cannot be read on it, leave the picture
  (the page shows them on the brand's colour, a video gives them a shot of their own); type that does not fit is set
  smaller; a cut subject gets another view of the same picture.

A repair never asks a provider. When only a new picture, recording or presenter clip would remove a defect,
``asset_requests`` returns that as a request (at most ``MAX_NEW_ASSETS`` per item over its whole life): a person or the
generation service decides, through the gateway with its activation and budget.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.media.creative.brief import StructuredCreativeBrief
from brain_nexus.media.creative.layouts import LAYOUT_VERSION
from brain_nexus.media.creative.qc import QcReport, report_digest

MAX_ATTEMPTS = 3
BUDGET_UNITS = 30  # render units one item's repairs may reserve in total (local renders; no paid call)
MAX_NEW_ASSETS = 2  # paid assets the repairs of one item may ask for in total
COMPACT = {"bold_display": "technical", "editorial": "technical", "humanist": "technical", "technical": "editorial"}
# the picture band is sized from the headline, so it is drawn again with the type
_TYPE_LAYERS = ("typography", "surface", "artwork", "chart")
Component = Literal["typography", "chart", "artwork", "layout", "subtitle", "audio", "full"]
WORDS_OFF = frozenset({"V-ON-SUBJECT", "V-CONTRAST"})  # solved without a new picture: the words leave it
TYPE_STEP = 0.88


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RepairAction(_M):
    component: Component
    targets: tuple[str, ...]
    checks: tuple[str, ...]
    detail: str
    cost_units: int


class RepairPlan(_M):
    attempt: int
    strategy: Literal["component", "full_regeneration"]
    actions: tuple[RepairAction, ...]
    render: dict[str, Any]  # keyword arguments of produce.dispatch / produce_brief
    cost_units: int


class NewAssetRequest(_M):
    """A new provider asset a defect needs. It authorizes nothing and has not been sent to anyone."""
    need: AssetNeed
    checks: tuple[str, ...]
    reason: str
    status: Literal["REQUESTED_NOT_AUTHORIZED"] = "REQUESTED_NOT_AUTHORIZED"


class RepairOutcome(_M):
    final: QcReport
    production: dict[str, Any]
    history: tuple[dict[str, Any], ...]
    reserved_units: int  # reserved by this run
    prior_units: int = 0  # reserved by earlier repair runs of the same item
    budget_units: int = BUDGET_UNITS
    attempts_used: int = 0  # attempts of the item so far (earlier runs included)
    max_attempts: int = MAX_ATTEMPTS
    reports: tuple[QcReport, ...] = ()
    asset_requests: tuple[NewAssetRequest, ...] = ()
    max_new_assets: int = MAX_NEW_ASSETS
    asset_requests_refused: tuple[str, ...] = ()  # check ids whose new asset would exceed the limit


def _unit_of(target: str, production: dict[str, Any]) -> str | None:
    """u01_4x5 -> u01; thumbnail_u01_9x16 -> u01; s03-presenter -> the scene's unit."""
    t = target.removeprefix("thumbnail_")
    if t.startswith("u") and "_" in t:
        return t.split("_")[0]
    for sc in (production.get("video") or {}).get("scenes") or []:
        if sc.get("scene_id") == target.split(".")[0]:  # "s02-point.b": the second shot of a scene
            return sc.get("unit_id")
    return None


def _page_layers(production: dict[str, Any]) -> dict[str, dict[str, str]]:
    return {pg["page_id"]: dict(pg.get("layers") or {}) for pg in production.get("pages") or []}


def plan(brief: StructuredCreativeBrief, production: dict[str, Any], report: QcReport, *, attempt: int,
         history: list[dict[str, Any]], overrides: dict[str, dict[str, Any]] | None = None) -> RepairPlan | None:
    failing = [c for c in report.checks if not c.passed and c.repairable]
    serious = [c for c in failing if c.severity in ("major", "blocker")]
    if serious:  # the strategy follows the serious failures; minor ones ride along on the same components
        comps = {c.component for c in serious}
        failing = serious + [c for c in failing if c.severity == "minor" and c.component in comps
                             and c.component not in ("render", "layout", "plan")]
    if not failing:
        return None
    tried = {cid for h in history for a in h.get("actions", []) for cid in a.get("checks", [])}
    # layers of an older layout version never mix with new ones
    stale = brief.format_kind != "text" and production.get("layout_version") != LAYOUT_VERSION
    video, script = brief.format_kind == "video", brief.format_kind == "text"
    groups: dict[str, list[Any]] = {}

    def words_off(c: Any) -> bool:
        """The words of this page can still leave its picture."""
        u = _unit_of(c.target, production) if c.target else None
        return bool(u and c.check_id.split(":")[0] in WORDS_OFF and production.get("provider_inputs")
                    and not (overrides or {}).get(u, {}).get("words_off"))

    for c in failing:
        comp = c.component
        if words_off(c) and not video and not stale and c.check_id not in tried:
            comp = "layout"
        elif comp in ("render", "layout", "plan") or c.check_id in tried or script or stale:
            comp = "full"
        elif video and comp in ("typography", "chart", "artwork"):
            comp = "full"  # a scene's type/chart/artwork is baked into its clip: the video is re-rendered
        groups.setdefault(comp, []).append(c)
    ov: dict[str, dict[str, Any]] = {k: dict(v) for k, v in (overrides or {}).items()}
    type_scale = brief.visual.design.type_scale

    def compact(unit: str) -> None:
        cur = ov.get(unit, {}).get("type_scale") or type_scale
        ov.setdefault(unit, {})["type_scale"] = COMPACT.get(cur, "technical")
        if production.get("provider_inputs"):  # pages around a picture size their own type
            ov[unit]["type_k"] = round(float(ov[unit].get("type_k") or 1.0) * TYPE_STEP, 3)

    scale = int(production.get("scale") or 1)
    aspects = list(production.get("aspects") or [])
    if "full" in groups:
        checks = [c for cs in groups.values() for c in cs]
        if any(c.check_id == "T-SCALE" for c in checks):
            scale = 1
        for c in checks:
            u = _unit_of(c.target, production) if c.target else None
            if c.component == "typography" and u:
                compact(u)
            if words_off(c) and u:
                ov.setdefault(u, {})["words_off"] = True
            elif c.component == "artwork":
                for unit in brief.units:
                    ov.setdefault(unit.unit_id, {})["art_seed"] = attempt
        n = len(production.get("pages") or []) or len(brief.units)
        cost = (2 * n + int((production.get("video") or {}).get("duration_ms", 0) / 15000)) if video else n + 1
        act = RepairAction(component="full", targets=(), checks=tuple(c.check_id for c in checks),
                           detail=f"full regeneration at 1/{scale} scale" + (
                               "; compact type for " + ", ".join(sorted(k for k, v in ov.items() if "type_scale" in v))
                               if any("type_scale" in v for v in ov.values()) else "") + (
                               f"; artwork seed {attempt}" if any("art_seed" in v for v in ov.values()) else "") + (
                               "; words off the picture for " + ", ".join(sorted(k for k, v in ov.items() if v.get("words_off")))
                               if any(v.get("words_off") for v in ov.values()) else ""),
                           cost_units=cost)
        return RepairPlan(attempt=attempt, strategy="full_regeneration", actions=(act,), cost_units=cost,
                          render={"aspects": aspects, "scale": scale, "overrides": ov})
    actions: list[RepairAction] = []
    render: dict[str, Any] = {"aspects": aspects, "scale": scale}
    if video:  # audio level and/or caption timing over the stored joined scenes
        comps, gain, cue = [], None, None
        prior_gain = float(((production.get("video") or {}).get("audio") or {}).get("music_gain_db") or -12.0)
        if "audio" in groups:
            comps.append("audio")
            gain = max(-30.0, prior_gain - 3.0 * attempt)
            actions.append(RepairAction(component="audio", targets=(), checks=tuple(c.check_id for c in groups["audio"]),
                                        detail=f"re-mix: music bed {prior_gain:g} -> {gain:g} dB, loudness "
                                               "normalised again", cost_units=2))
        if "subtitle" in groups:
            comps.append("subtitle")
            cue = 1000 + 200 * attempt
            actions.append(RepairAction(component="subtitle", targets=(),
                                        checks=tuple(c.check_id for c in groups["subtitle"]),
                                        detail=f"caption timing: every cue at least {cue} ms", cost_units=2))
        render["video_repair"] = {"components": comps, "prior_manifest_sha256": production.get("manifest_sha256"),
                                  "music_gain_db": gain, "min_cue_ms": cue}
        return RepairPlan(attempt=attempt, strategy="component", actions=tuple(actions),
                          cost_units=sum(a.cost_units for a in actions), render=render)
    pages = _page_layers(production)
    only: dict[str, list[str]] = {pid: [] for pid in pages}  # every page reuses all stored layers ...
    for comp in ("layout", "typography", "chart", "artwork"):
        cs = groups.get(comp) or []
        if not cs:
            continue
        targets = sorted({c.target for c in cs if c.target in pages}) or (
            sorted(pages) if comp == "artwork" else [])
        for pid in targets:  # ... except the failed layers of the failed pages
            u = str(_unit_of(pid, production) or pid.split("_")[0])
            if comp == "layout":  # the page is laid out again around the same picture; the other pages stay
                ov.setdefault(u, {})["words_off"] = True
                for same in (x for x in pages if _unit_of(x, production) == u):
                    only[same] = ["background", *_TYPE_LAYERS]
            elif comp == "typography":
                compact(u)
                only[pid] = sorted(set(only[pid]) | set(_TYPE_LAYERS))
            elif comp == "chart":
                only[pid] = sorted(set(only[pid]) | {"chart"})
            else:
                ov.setdefault(u, {})["art_seed"] = attempt
                only[pid] = sorted(set(only[pid]) | {"artwork"})
        if targets:
            actions.append(RepairAction(component=comp, targets=tuple(targets), checks=tuple(c.check_id for c in cs),
                                        detail={"typography": "re-render the type layer (and the surfaces sized "
                                                              "from it) with a more compact type scale",
                                                 "layout": "take the words off the picture: the same picture beside "
                                                           "them, nothing new is bought",
                                                 "chart": "re-render the chart layer from the verified calculation",
                                                 "artwork": f"re-render the artwork layer with seed {attempt}"}[comp],
                                        cost_units=len(targets)))
    if not actions:
        return None
    render.update({"overrides": ov, "reuse": pages, "only_layers": only})
    return RepairPlan(attempt=attempt, strategy="component", actions=tuple(actions),
                      cost_units=sum(a.cost_units for a in actions), render=render)


_NEEDS_ASSET = {"V-WORLD": "artwork", "V-BLANK": "artwork", "V-DUPLICATE": "artwork", "V-SUBJECT": "artwork", "V-CONTRAST": "artwork",
                "P-NARRATION-GAPS": "narration", "P-SPEECH-PACE": "narration"}
_AGAIN = {"V-BLANK": "The picture must clearly show its subject, not an empty field.",
          "V-DUPLICATE": "Choose a clearly different object, viewpoint and arrangement from the other pictures.",
          "V-SUBJECT": "Keep the whole subject small enough to stand complete inside the frame.",
          "V-CONTRAST": "Keep the empty area plain, even and dark."}


def asset_requests(brief: StructuredCreativeBrief, production: dict[str, Any], report: QcReport, *,
                   history: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (), prior_requests: int = 0,
                   limit: int = MAX_NEW_ASSETS) -> tuple[tuple[NewAssetRequest, ...], tuple[str, ...]]:
    """(requests, check ids refused by the limit). Only for a piece already made with provider assets: a sandbox draft
    needs its first generation, not a repair. A defect another view of the same picture may still fix (free) is only
    requested once that was tried."""
    if not production.get("provider_inputs"):
        return (), ()
    tried = {cid for h in history for a in h.get("actions", []) for cid in a.get("checks", [])}
    wants: dict[tuple[str, str], list[Any]] = {}
    for c in report.checks:
        base = c.check_id.split(":")[0]
        role = _NEEDS_ASSET.get(base) or (c.component if c.method == "external_review" and c.component in
                                          ("artwork", "narration", "presenter") else None)
        if c.passed or role is None or c.severity not in ("blocker", "major") or (c.repairable and c.check_id not in tried):
            continue
        unit = c.target if any(u.unit_id == c.target for u in brief.units) else _unit_of(c.target, production)
        wants.setdefault((role, unit or brief.units[0].unit_id), []).append(c)
    if not wants:
        return (), ()
    needs = {(n.role, n.unit_id): n for n in plan_assets(brief, max_images=len(brief.units))}
    out: list[NewAssetRequest] = []
    refused: list[str] = []
    for (role, unit), checks in wants.items():
        need = needs.get((role, unit)) or (needs.get(("presenter", unit)) if role == "narration" else None)
        ids = tuple(c.check_id for c in checks)
        n = prior_requests + len(out) + 1
        if need is None or n > limit:
            refused.extend(ids)
            continue
        told = " ".join(dict.fromkeys(_AGAIN[b] for c in checks if (b := c.check_id.split(":")[0]) in _AGAIN))
        # the words of a voice are fixed; a picture gets a new wording, and every request its own key
        text = f"{told} {need.text}"[:4000] if need.role == "artwork" and told else need.text
        out.append(NewAssetRequest(need=need.model_copy(update={"need_id": f"{need.need_id}_r{n}", "text": text,
                                                                "required": True}),
                                   checks=ids, reason="; ".join(c.detail for c in checks)[:400]))
    return tuple(out), tuple(refused)


def held(rep: QcReport, reason: str, attempt: int) -> QcReport:
    """The report HELD with ``reason`` appended (new report id: the original stays in the append-only history)."""
    rid = "qc-" + hashlib.sha256(f"{rep.report_id}|held|{attempt}|{reason}".encode()).hexdigest()[:16]
    r = rep.model_copy(update={"report_id": rid, "verdict": "HELD", "reasons": (*rep.reasons, reason),
                               "report_sha256": ""})
    return r.model_copy(update={"report_sha256": report_digest(r)})


def run(brief: StructuredCreativeBrief, production: dict[str, Any], report: QcReport, *,
        render: Callable[[dict[str, Any], int], dict[str, Any]],
        evaluate: Callable[[dict[str, Any], int], QcReport],
        max_attempts: int = MAX_ATTEMPTS, budget_units: int = BUDGET_UNITS, prior_attempts: int = 0,
        prior_units: int = 0, prior_history: tuple[dict[str, Any], ...] = (), prior_asset_requests: int = 0,
        on_attempt: Callable[[dict[str, Any], dict[str, Any], QcReport], None] | None = None) -> RepairOutcome:
    """Attempts until the item passes QC, is HELD, runs out of attempts or would exceed its budget.

    The limits are per ITEM: ``prior_attempts`` / ``prior_units`` / ``prior_history`` carry what earlier repair runs
    of the same brief already used, so a new production of it never resets them. ``on_attempt(entry, production,
    report)`` runs after every attempt (the caller records it before the next one starts)."""
    history: list[dict[str, Any]] = []
    reports: list[QcReport] = []
    cur_p, cur_r = production, report
    reserved = 0
    ov: dict[str, dict[str, Any]] = {}
    n = prior_attempts
    while cur_r.verdict == "REPAIR_REQUIRED":
        if n >= max_attempts:
            cur_r = held(cur_r, f"REPAIR_ATTEMPTS_EXHAUSTED: quality still unacceptable after {n} attempt(s) "
                                f"(at most {max_attempts} per item)", n)
            break
        attempt = n + 1
        p = plan(brief, cur_p, cur_r, attempt=attempt, history=[*prior_history, *history], overrides=ov)
        if p is None:
            cur_r = held(cur_r, "NOTHING_REPAIRABLE: no component or regeneration addresses the failing checks",
                         attempt)
            break
        if prior_units + reserved + p.cost_units > budget_units:
            history.append({"attempt": attempt, "refused": "REPAIR_BUDGET_EXHAUSTED", "cost_units": p.cost_units,
                            "reserved_units": prior_units + reserved, "budget_units": budget_units})
            cur_r = held(cur_r, f"REPAIR_BUDGET_EXHAUSTED: attempt {attempt} needs {p.cost_units} unit(s); "
                                f"{prior_units + reserved}/{budget_units} reserved for this item", attempt)
            break
        reserved += p.cost_units  # reserved before the render runs (deterministic)
        ov = dict(p.render.get("overrides") or ov)
        new_p = render(p.render, attempt)
        new_r = evaluate(new_p, attempt)
        reports.append(new_r)
        entry = {"attempt": attempt, "strategy": p.strategy, "cost_units": p.cost_units,
                 "reserved_units": prior_units + reserved, "budget_units": budget_units,
                 "actions": [a.model_dump(mode="json") for a in p.actions], "report_id": new_r.report_id,
                 "verdict": new_r.verdict, "score": new_r.score, "primary_sha256": new_p.get("primary_sha256")}
        history.append(entry)
        if on_attempt is not None:
            on_attempt(entry, new_p, new_r)
        cur_p, cur_r = new_p, new_r
        n = attempt
    asks, refused = asset_requests(brief, cur_p, cur_r, history=[*prior_history, *history],
                                   prior_requests=prior_asset_requests)
    if asks or refused:
        cur_r = held(cur_r, f"NEW_ASSET_NEEDED: {len(asks)} new provider asset(s) requested, not generated"
                            + (f"; {len(refused)} more over the limit of {MAX_NEW_ASSETS} per item" if refused else ""), n)
    return RepairOutcome(asset_requests=asks, asset_requests_refused=refused, final=cur_r, production=cur_p, history=tuple(history), reserved_units=reserved,
                         prior_units=prior_units, budget_units=budget_units, attempts_used=n,
                         max_attempts=max_attempts, reports=tuple(reports))


__all__ = ["BUDGET_UNITS", "MAX_ATTEMPTS", "MAX_NEW_ASSETS", "NewAssetRequest", "RepairAction", "RepairOutcome", "RepairPlan", "asset_requests", "held", "plan", "run"]
