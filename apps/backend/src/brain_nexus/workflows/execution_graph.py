"""Execution graphs from stored records (Mission 43, operator-approved, beyond RC4; sandbox, pre-T00).

Pure functions: rows in, graph out. Every node, state, time, agent and asset comes from a stored row (automation run,
production run, Central Brain execution, media job, approval, publication job). Nothing is estimated: a step that has not
reported anything is ``not_started`` / ``queued`` / ``waiting_dependency``. ``running`` is a step whose recorded start has
no recorded end yet (several at once when steps run in parallel, Mission 44); for rows stored before starts were recorded
it is the first unfinished step of an execution whose own row says it is running.

A client sees names, states, times, its own media and plain explanations. Agents, providers, costs, evidence, reasons
with internal detail and sub-executions are operator information and are not put in a client's graph at all.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from brain_nexus.core.redaction import redact
from brain_nexus.core.step_leases import KINDS as LEASES, lease

STATES = ("not_started", "queued", "running", "waiting_dependency", "waiting_approval", "completed", "failed",
          "retrying", "held", "skipped", "cancelled")
FINAL = frozenset({"completed", "failed", "held", "skipped", "cancelled"})
STALL_AFTER = timedelta(minutes=15)  # as the Content Command Center
_PRIVATE = re.compile(r"prompt|instruction|system|secret|token|credential|password|api_key|authorization|email", re.I)
_CODE = re.compile(r"^([A-Z][A-Z0-9_]{2,})\b")
_SHA = re.compile(r"^[0-9a-f]{64}$")

# stage key -> (category, plain name for everyone, what it does)
STAGE_INFO: dict[str, tuple[str, str, str]] = {
    "research": ("research", "Research", "Collects the permitted source records for the topic."),
    "opportunity_discovery": ("research", "Opportunities", "Looks for useful angles in the research."),
    "topic_selection": ("intelligence", "Topic choice", "Chooses the topic by fixed rules; repeats are refused."),
    "content_strategy": ("intelligence", "Content strategy", "Sets the goal, audience and message."),
    "agent_delegation": ("intelligence", "Agent plan", "The Central Brain plans which agents do which step."),
    "script_generation": ("generation", "Script", "Writes the words of the piece."),
    "brand_memory": ("research", "Brand knowledge", "Finds approved brand knowledge and similar earlier pieces."),
    "claim_extraction": ("control", "Claims found", "Lists every factual statement in the words."),
    "evidence_matching": ("control", "Evidence check", "Matches each statement to approved evidence."),
    "compliance": ("control", "Compliance check", "Applies the content and financial rules."),
    "creative_direction": ("generation", "Creative direction", "Decides the look and the picture brief."),
    "image_generation": ("generation", "Artwork", "Creates the picture."),
    "voiceover": ("generation", "Narration", "Creates the spoken narration."),
    "video_composition": ("media", "Composition", "Puts words, pictures and sound together."),
    "evaluation": ("control", "Quality review", "Scores the finished piece."),
    "approval": ("approval", "Human approval", "An independent person approves or rejects."),
    "scheduling": ("delivery", "Scheduling", "Prepares the slot; nothing is published here."),
    "performance": ("analytics", "Performance", "Reads recorded results."),
    "optimization": ("learning", "Improvement proposal", "Suggests changes; a person decides."),
}
# automation node type -> the production stages that execute it
NODE_STAGES: dict[str, tuple[str, ...]] = {
    "research": ("research",), "opportunity_scoring": ("opportunity_discovery",),
    "central_brain": ("topic_selection", "content_strategy", "agent_delegation", "brand_memory"),
    "script_generation": ("script_generation",), "image_generation": ("creative_direction", "image_generation"),
    "voice_generation": ("voiceover",), "presenter_generation": ("video_composition",),
    "media_rendering": ("video_composition",), "subtitle_generation": ("video_composition",),
    "financial_claim_validation": ("claim_extraction", "evidence_matching", "compliance"),
    "quality_assurance": ("evaluation",), "human_approval": ("approval",), "scheduling_preparation": ("scheduling",),
    "analytics": ("performance",), "optimization_proposals": ("optimization",),
    "generate_narration": ("voiceover",), "generate_presenter_video": ("video_composition",),
    "generate_b_roll": ("video_composition",), "generate_motion_graphics": ("video_composition",),
    "compose_video": ("video_composition",), "quality_review": ("evaluation",),
}
# a studio step that shows only its own part of a stage: its request role and the words in the roles of its files
PART_OF_STAGE = {"generate_narration": ("narration", ("narration", "voice", "audio", "speech")),
                 "generate_presenter_video": ("presenter", ("presenter",)), "generate_b_roll": ("b_roll", ("scene_video", "b_roll")),
                 "generate_motion_graphics": ("motion", ("motion",))}
NOT_MADE = {"generate_b_roll": "This piece has no moving scenes; its pictures are animated instead.",
            "generate_motion_graphics": "No separate motion graphic was made; charts and texts are part of the composition.",
            "generate_presenter_video": "Nobody presents in this piece."}
STUDIO_STEPS = ("select_avatar", "select_voice", "store_media", "preview_output")
JOB_STAGE = {"audio_voiceover": "voiceover", "image_static": "image_generation", "subtitles": "voiceover"}
JOB_NAME = {"audio_voiceover": "Narration audio", "image_static": "Picture render", "subtitles": "Subtitles",
            "carousel": "Carousel render", "video_render": "Video render", "voiced_video": "Voiced video",
            "production_render": "Production render", "creative_render": "Creative render",
            "presenter_timeline": "Presenter timeline", "presenter_clip": "Presenter clip",
            "delivery_transcode": "Delivery file", "content_package": "Content package",
            "media_validation": "Media validation"}
KIND_OF_NODE = {"trigger": "trigger", "research": "research", "intelligence": "intelligence", "generation": "generation",
                "media": "media", "control": "control", "delivery": "delivery", "analytics": "analytics"}
_STAGE_STATE = {"PASS": "completed", "HELD": "held", "BLOCKED": "skipped", "FAILED": "failed",
                "NOT_APPLICABLE": "skipped"}
_JOB_STATE = {"QUEUED": "queued", "RUNNING": "running", "SUCCEEDED": "completed", "FAILED": "failed",
              "CANCELLED": "cancelled"}
_PLAIN = {"held": "Stopped by a check. A person has to look at it.", "failed": "This step failed.",
          "skipped": "Not needed for this piece, or an earlier step stopped.",
          "waiting_approval": "Waiting for a person to approve.", "cancelled": "The run was cancelled."}


def iso(v: Any) -> str | None:
    """One form for every time. Older records hold the same time with an offset and more digits; the page refuses that form."""
    from brain_nexus.core.contracts import format_utc

    d = _dt(v)
    return format_utc(d if d.tzinfo else d.replace(tzinfo=timezone.utc)) if d else None


def _dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")) if v else None
    except ValueError:
        return None


@dataclass
class Node:
    id: str
    label: str
    kind: str
    state: str
    sub: str | None = None
    group: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    reason: str | None = None
    position: dict[str, float] | None = None
    child: dict[str, str] | None = None          # {"kind", "id"}: open this execution
    assets: int = 0
    detail: dict[str, Any] = field(default_factory=dict)  # the inspector; never part of the graph answer

    def __post_init__(self) -> None:
        self.started_at, self.finished_at = iso(self.started_at), iso(self.finished_at)

    def brief(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "kind": self.kind, "state": self.state, "sub": self.sub,
                "group": self.group, "started_at": self.started_at, "finished_at": self.finished_at,
                "duration_ms": duration_ms(self.started_at, self.finished_at), "reason": self.reason,
                "position": self.position, "child": self.child, "assets": self.assets, **self.glance()}

    def glance(self) -> dict[str, Any]:
        """What the box itself shows besides its state: who made the result, what it cost, and its first picture."""
        prov, files = self.detail.get("provider") or {}, self.detail.get("assets") or []
        uses = [u for u in prov.get("uses") or [] if u.get("real")]
        shown = next((a for a in files if str(a.get("mime_type") or "").startswith("image/") and a.get("in_content", True)), None)
        return {"origin": prov.get("mode") or "none",
                "made_with": ", ".join(dict.fromkeys(" · ".join(x for x in (u["provider"], u.get("model")) if x)
                                                    for u in uses)) or None,
                "cost_microcredits": real_cost(self.detail), "attempts": self.detail.get("attempts"),
                "preview_sha256": shown["sha256"] if shown else None}


@dataclass
class Graph:
    nodes: list[Node] = field(default_factory=list)
    edges: list[tuple[str, str]] = field(default_factory=list)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, Any] | None = None  # requests and money of the run; operator information

    def by_id(self) -> dict[str, Node]:
        return {n.id: n for n in self.nodes}

    def edge_views(self) -> list[dict[str, Any]]:
        by = self.by_id()
        out = []
        for a, b in dict.fromkeys(self.edges):
            if a not in by or b not in by:
                continue
            s, t = by[a].state, by[b].state
            state = ("active" if t in ("running", "retrying") and s in FINAL else
                     "taken" if s == "completed" and t in FINAL - {"cancelled"} | {"waiting_approval"} else "idle")
            out.append({"source": a, "target": b, "state": state})
        return out

    def mark(self, at: Any, node: str, state: str, text: str | None = None) -> None:
        when = iso(at)
        if when:
            self.timeline.append({"at": when, "node": node, "state": state, "text": text})

    def ordered_timeline(self) -> list[dict[str, Any]]:
        return sorted(self.timeline, key=lambda e: (_dt(e["at"]) or datetime.min.replace(tzinfo=timezone.utc)))


def duration_ms(a: Any, b: Any) -> int | None:
    x, y = _dt(a), _dt(b)
    return None if x is None or y is None or y < x else int((y - x).total_seconds() * 1000)


def real_cost(detail: dict[str, Any]) -> int | None:
    """Recorded real spend of a step: its text requests plus the media it ordered. ``None``: no real request, or a
    request whose cost nobody has confirmed."""
    cost, asked = detail.get("cost") or {}, [r for r in detail.get("requests") or [] if r["real"]]
    if any(r["cost_microcredits"] is None for r in asked) or not (asked or cost.get("real_requests")):
        return None
    return sum(int(r["cost_microcredits"]) for r in asked) + int(cost.get("actual_microcredits") or 0
                                                                 if cost.get("real_requests") else 0)


def totals(g: Graph) -> dict[str, Any]:
    """Requests and money of a whole run, from its stages. Costs without a figure are counted, not hidden."""
    by: dict[str, dict[str, Any]] = {}
    out = {"provider_requests": 0, "real_requests": 0, "cost_microcredits": None, "reserved_microcredits": None,
           "without_cost": 0}

    def add(provider: str, n: int, cost: int | None) -> None:
        x = by.setdefault(provider, {"provider": provider, "requests": 0, "cost_microcredits": None})
        x["requests"] += n
        if cost is not None:
            x["cost_microcredits"] = (x["cost_microcredits"] or 0) + cost
            out["cost_microcredits"] = (out["cost_microcredits"] or 0) + cost

    for n in g.nodes:
        c = n.detail.get("cost") or {}
        real = int(c.get("real_requests") or 0)
        out["provider_requests"] += int(c.get("provider_requests") or 0)
        if real:
            out["real_requests"] += real
            add(next((u["provider"] for u in (n.detail.get("provider") or {}).get("uses") or [] if u.get("real")),
                     "not reported"), real, int(c.get("actual_microcredits") or 0))
        if n.kind != "provider":
            continue
        for r in n.detail.get("requests") or []:
            out["provider_requests"] += 1
            if not r["real"]:
                continue
            out["real_requests"] += 1
            add(r["provider"], 1, r["cost_microcredits"])
            if r["cost_microcredits"] is None:
                out["without_cost"] += 1
                if r["reserved_microcredits"] is not None:
                    out["reserved_microcredits"] = (out["reserved_microcredits"] or 0) + r["reserved_microcredits"]
    return {**out, "by_provider": [by[k] for k in sorted(by)]}


def _text(v: Any, n: int = 300) -> str:
    return redact(str(v))[:n]


# Reasons a run stores for a program that reads it; the page says what a person has to do. The record stays as it is.
_FOR_PEOPLE = {"AWAITING_INDEPENDENT_APPROVAL": "Another person has to decide in Approvals. Whoever asked for the piece cannot approve it."}


def _why(reason: Any) -> str | None:
    said = _text(reason or "", 400)
    return _FOR_PEOPLE.get(said.partition(":")[0]) or said or None


def named(order: Any) -> str | None:
    """How a page names a run that was ordered in words: the first line is the subject, the rest is the wish."""
    return re.sub(r"^Topic:\s*", "", str(order or "").strip().partition("\n")[0]).strip() or None


def facts(d: Any, limit: int = 24) -> list[dict[str, str]]:
    """The scalar findings of a step, as readable pairs. Nested output is counted, not dumped; private keys are left
    out, and secret-like text is redacted."""
    out: list[dict[str, str]] = []
    for k, v in (d or {}).items() if isinstance(d, dict) else ():
        if _PRIVATE.search(str(k)) or v is None or v == "" or v == [] or v == {}:
            continue
        name = str(k).replace("_", " ")
        if isinstance(v, bool):
            out.append({"name": name, "value": "yes" if v else "no"})
        elif isinstance(v, (int, float, str)):
            out.append({"name": name, "value": _text(v)})
        elif isinstance(v, (list, tuple)):
            simple = [x for x in v if isinstance(x, (str, int, float))]
            out.append({"name": name, "value": ", ".join(_text(x, 60) for x in simple[:5]) + (
                f" (+{len(v) - 5} more)" if len(v) > 5 else "") if len(simple) == len(v) else f"{len(v)} entries"})
        elif isinstance(v, dict):
            flat = [(str(x), y) for x, y in v.items() if isinstance(y, (str, int, float)) and not _PRIVATE.search(str(x))]
            out.append({"name": name, "value": ", ".join(f"{x.replace('_', ' ')} {_text(y, 40)}" for x, y in flat[:8])
                        if len(flat) == len(v) <= 8 else f"{len(v)} fields"})
        if len(out) >= limit:
            break
    return out


def checks(d: Any) -> list[dict[str, Any]]:
    """Named yes/no results (``checks``, ``validation``) of a step."""
    out = []
    for src in ((d or {}).get("checks"), (d or {}).get("validation")) if isinstance(d, dict) else ():
        if isinstance(src, dict):
            out += [{"name": str(k).replace("_", " "), "ok": v} for k, v in src.items() if isinstance(v, bool)]
        elif isinstance(src, list):
            out += [{"name": _text(x.get("name") or x.get("check") or x.get("check_id"), 120),
                     "ok": bool(x.get("ok", x.get("passed")))} for x in src if isinstance(x, dict)
                    and isinstance(x.get("ok", x.get("passed")), bool)]
    return out[:40]


def assets_of(media: Any) -> list[dict[str, Any]]:
    seen, out = set(), []
    for m in media or []:
        sha = m.get("asset_sha256") if isinstance(m, dict) else None
        if isinstance(sha, str) and _SHA.match(sha) and sha not in seen:
            seen.add(sha)
            out.append({"sha256": sha, "mime_type": m.get("mime_type"), "role": m.get("role"),
                        "synthetic": bool(m.get("synthetic", True))})
    return out


def _provider(prov: dict[str, Any]) -> dict[str, Any]:
    """Which provider and model answered, and whether that was a real provider call."""
    rows = [prov, *[a for a in prov.get("advisory_tasks") or [] if isinstance(a, dict)]]
    uses: list[dict[str, Any]] = []
    for r in rows:
        pid = r.get("provider_id")
        if pid and pid not in ("none", "local") and not any(u["provider"] == pid and u["model"] == r.get("model_id") for u in uses):
            uses.append({"provider": pid, "model": r.get("model_id"), "real": r.get("origin") == "real_provider"
                         or r.get("kind") == "real"})
    mode = "real" if any(u["real"] for u in uses) else "simulated" if uses else "none"
    return {"mode": mode, "uses": uses[:10]}


def pending_states(order: list[str], done: dict[str, str], deps: dict[str, list[str]], *, moving: bool,
                   cancelled: bool, active: set[str]) -> dict[str, str]:
    """States of the steps that have not reported yet. ``active`` = the steps running now (empty when nothing runs)."""
    out = {}
    for k in order:
        if k in done:
            continue
        if cancelled:
            out[k] = "cancelled"
        elif not moving:
            out[k] = "not_started"
        elif k in active:
            out[k] = "running"
        else:
            out[k] = "queued" if all(d in done for d in deps.get(k, [])) else "waiting_dependency"
    return out


# ---- production run -------------------------------------------------------------------------------------------------
def stage_deps(knowledge_topic: bool = False) -> dict[str, list[str]]:
    from brain_nexus.agents.central_brain.production_b9c import stage_waits

    return {k: list(v) for k, v in stage_waits(knowledge_topic).items()}


def production_graph(row: dict[str, Any], *, children: list[dict[str, Any]] = (), jobs: list[dict[str, Any]] = (),
                     approvals: dict[str, dict[str, Any]] | None = None, publications: list[dict[str, Any]] = (),
                     registry: Any = None, client: bool = False, cancelled: bool = False, events: list[dict] = (),
                     explain: dict[str, str] | None = None) -> Graph:
    from brain_nexus.agents.central_brain.production_b9c import STAGE_COMPONENTS, STAGES

    g, res = Graph(), row.get("result") or {}
    by = {s["key"]: s for s in res.get("stages") or []}
    order = [k for _, k, _ in STAGES]
    deps = stage_deps((row.get("objective") or {}).get("topic_source") == "knowledge")
    waiting = res.get("waiting_for") or {}
    running = row["status"] == "RUNNING" and not cancelled
    moving = running and (res.get("run_status") in (None, "RUNNING")
                          or waiting.get("kind") == "presenter_pipeline")
    done: dict[str, str] = {}
    for k in order:
        st = (by.get(k) or {}).get("status")
        if st in _STAGE_STATE:
            done[k] = _STAGE_STATE[st]
        elif st == "WAITING":
            a = (approvals or {}).get(str(waiting.get("approval_id") or ""))
            if waiting.get("kind") == "presenter_pipeline":
                done[k] = "running"
            elif waiting.get("approval_id") and (a is None or a.get("decision") == "PENDING"):
                done[k] = "waiting_approval"
            else:
                done[k] = "waiting_dependency"
    active: set[str] = set()
    if moving and "running" not in done.values():
        active = {k for k in order if k not in done and (by.get(k) or {}).get("started_at")}
        if not active:  # stored before starts were recorded, or between two stages
            active = {next((k for k in order if k not in done), "")}
    states = {**done, **pending_states(order, done, deps, moving=running, cancelled=cancelled, active=active)}
    if waiting and running:  # nothing after a waiting step runs until it is answered
        states = {k: ("waiting_dependency" if v in ("queued", "running") and k not in done else v)
                  for k, v in states.items()}
    prev_end = iso(row.get("created_at"))
    seen_at = {(e.get("payload") or {}).get("production_stage"): e.get("created_at") for e in events}
    for k in order:
        s, (kind, name, what) = by.get(k) or {}, STAGE_INFO[k]
        state = states[k]
        n = Node(k, name, kind, state, started_at=s.get("started_at") if state != "not_started" else None,
                 finished_at=s.get("finished_at"))
        if state == "running" and n.started_at is None:
            n.started_at = prev_end
        prev_end = iso(s.get("finished_at")) or prev_end
        err = s.get("error") if isinstance(s.get("error"), dict) else {}
        code = err.get("code")
        media = assets_of(s.get("media"))
        n.assets = len(media)
        if client:
            n.reason = ((explain or {}).get(code or "") or _PLAIN.get(state)) if state != "completed" else None
            n.detail = {"purpose": what, "assets": media, "provider": {"mode": _provider(s.get("provenance") or {})["mode"]}}
        else:
            prov = s.get("provenance") or {}
            roles = ((s.get("evidence") or {}).get("plan_steps") or []) if k == "agent_delegation" else []
            use = _provider(prov)
            n.reason = _why(s.get("reason"))
            if state == "skipped" and (n.reason or "").startswith("needs "):
                n.reason = "Not run: an earlier step stopped before it delivered what this step needs."
            n.sub = ", ".join(u["provider"] for u in use["uses"] if u["provider"] != "mock") or (
                "simulated" if use["mode"] == "simulated" else None)
            comp = STAGE_COMPONENTS.get(k, ("", None))[0]
            n.detail = {"purpose": what, "component": comp, "inputs": list(s.get("inputs") or []),
                        "outputs": [_text(o, 160) for o in s.get("outputs") or []], "assets": media,
                        "provider": use, "cost": cost_view(s.get("cost")), "facts": facts(s.get("evidence")),
                        "checks": checks(s.get("evidence")), "error_code": code,
                        "recovery": err.get("recovery"), "agents": [agent_view(registry, r.get("role_id"),
                                                                               r.get("capability_id"))
                                                                    for r in roles if isinstance(r, dict)]}
        aid = str((s.get("evidence") or {}).get("approval_id") or waiting.get("approval_id") or "") \
            if k == "approval" else ""
        if aid and (approvals or {}).get(aid):
            n.detail["approval"] = approval_view((approvals or {})[aid], client)
        g.nodes.append(n)
        g.edges += [(d, k) for d in deps.get(k, [])]
        if s.get("started_at"):
            g.mark(s["started_at"], k, "running")
        if s.get("status") in _STAGE_STATE:
            g.mark(s.get("finished_at"), k, states[k], n.reason)
        elif s.get("status") == "WAITING":
            g.mark(seen_at.get(k) or s.get("started_at"), k, states[k], n.reason)
    if publications:
        g.nodes.append(publication_node(publications, client))
        g.edges.append(("scheduling", "publication"))
        g.edges.append(("publication", "performance"))
        for x in publications:
            g.mark(x.get("updated_at"), "publication", g.nodes[-1].state)
    if not client:
        _attach_children(g, row, children, jobs, registry)
    return g


def _attach_children(g: Graph, row: dict[str, Any], children: Any, jobs: Any, registry: Any) -> None:
    gen = str((((row.get("result") or {}).get("state") or {}).get("run") or {}).get("execution_id") or "")
    for c in children:
        cid, wf = str(c["execution_id"]), (c.get("plan") or {}).get("workflow_id") or c.get("spec_workflow_id") or "?"
        name = getattr((registry.workflows if registry else {}).get(wf), "name", None) or wf
        research = wf in ("W02", "W03")
        if research or (gen and cid != gen):
            target = "research" if research else "performance" if wf == "W16" else "optimization" if wf == "W18" \
                else "scheduling" if wf == "W14" else "agent_delegation"
            n = Node(f"x-{cid}", f"{name}", "agent", brain_state(c), sub=wf, group="Sub-workflows",
                     started_at=iso(c.get("created_at")), finished_at=iso(c.get("updated_at"))
                     if c["status"] not in ("RECEIVED", "PLANNED", "RUNNING") else None,
                     child={"kind": "workflow", "id": cid})
            n.detail = {"purpose": f"Runs workflow {wf} as part of this production.",
                        "facts": [{"name": "stored status", "value": c["status"]}]}
            g.nodes.append(n)
            g.edges.append((n.id, target))
            g.mark(n.started_at, n.id, "running")
            g.mark(n.finished_at, n.id, n.state)
            continue
        sub = brain_graph(c, registry=registry, events=c.get("events") or [], prefix="g-", group=f"Agents · {name}")
        g.nodes += sub.nodes
        g.edges += sub.edges
        g.timeline += sub.timeline
        ids = {n.id for n in sub.nodes}
        has_in, has_out = {b for _, b in sub.edges}, {a for a, _ in sub.edges}
        g.edges += [("agent_delegation", i) for i in ids - has_in]
        g.edges += [(i, "script_generation") for i in ids - has_out]
        if ids:
            g.edges = [e for e in g.edges if e != ("agent_delegation", "script_generation")]
    for j in jobs:
        jid = str(j["job_id"])
        state = _JOB_STATE.get(j["state"], "running")
        if state == "running" and int(j.get("activity_attempts") or 0) > 1:
            state = "retrying"
        n = Node(f"m-{jid}", JOB_NAME.get(j["job_type"], j["job_type"]), "media", state, sub="media worker",
                 group="Media worker", started_at=iso(j.get("started_at")), finished_at=iso(j.get("finished_at")),
                 reason=_text(f"{j['error_code']}: {j.get('error_detail') or ''}") if j.get("error_code") else None)
        shas = [a for a in j.get("output_assets") or [] if isinstance(a, str) and _SHA.match(a)]
        n.assets = len(shas)
        n.detail = {"purpose": "A render job on the separate media worker.", "error_code": j.get("error_code"),
                    "assets": [{"sha256": s, "mime_type": None, "role": None, "synthetic": True, "in_content": False}
                               for s in shas],
                    "attempts": int(j.get("activity_attempts") or 0) or None,
                    "facts": [{"name": "stage", "value": _text(j.get("stage"))},
                              {"name": "worker", "value": _text(j.get("worker_identity") or "not assigned yet")},
                              {"name": "reused an earlier result", "value": "yes" if j.get("reused_output") else "no"}]}
        g.nodes.append(n)
        g.edges.append((n.id, JOB_STAGE.get(j["job_type"], "video_composition")))
        g.mark(j.get("created_at"), n.id, "queued")
        g.mark(j.get("started_at"), n.id, "running")
        g.mark(j.get("finished_at"), n.id, state, n.reason)


def cost_view(c: Any) -> dict[str, Any] | None:
    if not isinstance(c, dict) or not c:
        return None
    return {"provider_requests": int(c.get("provider_requests") or 0), "real_requests": int(c.get("real_requests") or 0),
            "used_units": c.get("used_units"), "reserved_units": c.get("reserved_units"),
            # actual = recorded real spend; the bound is unknown (None) without an owner-verified rate
            "actual_microcredits": int(c.get("real_spent_microcredits") or 0),
            "estimated_bound_microcredits": c.get("estimated_upper_bound_microcredits"), "basis": c.get("basis")}


def add_costs(costs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The cost of a step that several stages carry out. A bound that one of them does not know is not known."""
    if not costs:
        return None

    def total(k: str) -> Any:
        have = [c[k] for c in costs]
        return None if any(x is None for x in have) else sum(have)

    bases = list(dict.fromkeys(c["basis"] for c in costs if c["basis"]))
    return {**{k: total(k) for k in ("provider_requests", "real_requests", "used_units", "reserved_units",
                                     "actual_microcredits", "estimated_bound_microcredits")},
            "basis": "; ".join(bases) or None}


def approval_view(a: dict[str, Any], client: bool) -> dict[str, Any]:
    return {"decision": a.get("decision"), "decided_at": None, "note": _text(a.get("decision_note") or "") or None,
            "approval_id": str(a["approval_id"]), "approver": None if client else a.get("approver_id"),
            "revoked": bool(a.get("revoked_reason"))}


def agent_view(registry: Any, role: str | None, cap: str | None) -> dict[str, Any]:
    a = registry.agents.get(role) if registry and role else None
    c = registry.capabilities.get(cap) if registry and cap else None
    return {"role_id": role, "role": getattr(a, "name", None), "capability_id": cap,
            "capability": getattr(c, "name", None)}


# publication_jobs.state (migration 0032); a delivery that must be reconciled or was denied waits for a person: held
_PUBLICATION = {"PENDING": "queued", "DELIVERING": "running", "PUBLISHED": "completed", "FAILED_RETRYABLE": "retrying",
                "FAILED_TERMINAL": "failed", "RECONCILE_REQUIRED": "held", "DENIED": "held", "HELD": "held",
                "CANCELLED": "cancelled"}


def publication_node(jobs: list[dict[str, Any]], client: bool) -> Node:
    states = [_PUBLICATION.get(str(j.get("state")), "held") for j in jobs]
    n = Node("publication", "Publishing", "publishing", combine(states), sub=f"{len(jobs)} destination(s)")
    n.detail = {"purpose": "Delivery to the connected accounts. Sandbox deliveries never reach a platform.",
                "facts": [{"name": f"{j.get('platform')} · {j.get('account_id')}",
                           "value": f"{j.get('state')}{', synthetic' if j.get('synthetic') else ''}"
                                    + (", receipt stored" if j.get("has_receipt") else "")
                                    + (f", {j.get('last_code')}" if j.get("last_code") and not client else "")}
                          for j in jobs[:20]]}
    if "held" in states:
        n.reason = "Publishing is held; nothing was sent."
    return n


def combine(states: list[str]) -> str:
    """One state for several steps that together do one job."""
    if not states:
        return "not_started"
    for s in ("failed", "held", "cancelled", "waiting_approval", "retrying", "running"):
        if s in states:
            return s
    rest = [s for s in states if s != "skipped"]
    if not rest:
        return "skipped"
    if all(s == "completed" for s in rest):
        return "completed"
    if any(s == "completed" for s in rest):
        return "running" if any(s in ("queued", "waiting_dependency") for s in rest) else "completed"
    return "queued" if "queued" in rest else rest[0]


AFTER_PUBLICATION = ("performance", "optimization")


def stage_owners(nodes: list[dict[str, Any]], stage: dict[str, Node]) -> dict[str, list[str]]:
    """Which production stages each step of a definition shows. Every production runs all stages, whatever the
    definition names: a stage no step names belongs to the step before it, so work in progress and failures are never
    invisible. What follows a publication (performance, optimization) is work of no other step: it waits for records
    that may never come, so only its failure is shown. Approval steps take a foreign stage only when it stopped (they must not look busy or undecided)."""
    own = {d["id"]: [k for k in NODE_STAGES.get(d["type"], ()) if k in stage] for d in nodes}
    approvals = {d["id"] for d in nodes if d["type"] == "human_approval"}
    named = {k: i for i, ks in own.items() for k in ks}
    rank = {d["id"]: i for i, d in enumerate(nodes)}
    before, order = None, list(STAGE_INFO)
    first = next((named[k] for k in order if k in named), None)
    for k in order:
        if k in named:
            before = max(before or named[k], named[k], key=rank.get)  # the furthest step reached so far
        elif k in stage and (before or first):
            i = before or first
            if k in AFTER_PUBLICATION and stage[k].state != "failed":
                continue
            if i not in approvals or stage[k].state in ("held", "failed"):
                own[i].append(k)
    return own


# steps that run outside the production and record their own outcome with the automation run
OWN_RECORD = ("conditional_branch", "error_handling", "brand_memory_storage", "sub_workflow")


def own_step(n: Node, kind: str, run: dict[str, Any], live: bool, client: bool, explain: dict[str, str]) -> None:
    from brain_nexus.workflows.automation.definition import EXECUTES

    detail, status = run.get("detail") or {}, run["status"]
    plan = detail.get("plan") or {}
    n.detail = {"purpose": EXECUTES[kind][1], "facts": []}
    if kind == "conditional_branch":  # decided once, as the run was created
        r = plan.get("routing") or {}
        n.state = "completed"
        n.started_at = n.finished_at = iso(run.get("created_at"))
        n.sub = _text(r["rule"], 60) if r.get("rule") else "no rule matched"
        n.detail["facts"] = [{"name": "rule", "value": n.sub}] + facts(r.get("then")) + (
            [{"name": "because", "value": ", ".join(_text(w, 120) for w in r["why"])}] if r.get("why") else [])
        return
    if kind == "error_handling":
        pol = plan.get("failure_policy") or {}
        used, most = int(run.get("attempt") or 1), int(pol.get("max_attempts") or 1)
        n.detail["facts"] = [{"name": "attempt", "value": f"{used} of at most {most}"}] + facts(pol)
        if status == "failed":
            n.state, n.sub = "completed", "another attempt follows" if used < most and run["trigger"] in (
                "schedule", "event") else "no further attempt"
        else:
            n.state = "waiting_dependency" if live else "cancelled" if status == "cancelled" else "skipped"
            n.reason = "Only used when a run fails." if n.state == "skipped" else None
        return
    out = next((o for o in detail.get("after_run") or [] if o.get("node") == n.id), None)
    if out is None:
        n.state = "cancelled" if status == "cancelled" else "waiting_dependency" if live else "not_started"
        return
    n.state = {"stored": "completed", "queued": "completed", "skipped": "skipped"}.get(out.get("status"), "held")
    n.finished_at = iso(run.get("finished_at"))
    code = out.get("reason")
    if code:
        n.reason = explain.get(code) or ("Nothing was stored or started." if client else code)
        if not client:
            n.detail["error_code"] = code
    if out.get("run_id"):
        n.child = {"kind": "automation", "id": str(out["run_id"])}
    if out.get("trust"):
        n.detail["facts"] = [{"name": "stored as", "value": "pending approval, not used as knowledge yet"}]


def only_part(n: Node, kind: str) -> None:
    """Narrow a step that shares its stage with others to its own files and orders."""
    role, words = PART_OF_STAGE[kind]
    d = n.detail
    asked = [r for r in d.get("requests") or [] if r.get("role") == role]
    shas = {r.get("asset_sha256") for r in asked}
    d["assets"] = [a for a in d.get("assets") or [] if a["sha256"] in shas or any(w in str(a.get("role") or "") for w in words)]
    n.assets = len(d["assets"])
    if "requests" in d:
        d["requests"] = asked
        uses = [{"provider": r["provider"], "model": r["model"], "real": r["real"]} for r in asked]
        if kind != "generate_narration":  # the stage's own cost belongs to the composition
            d["cost"] = None
            mode = "real" if any(u["real"] for u in uses) else "simulated" if d["assets"] else "none"
            d["provider"] = {"mode": mode, "uses": uses[:10]}
    if n.state == "completed" and not d["assets"] and not asked and kind in NOT_MADE:
        n.state, n.reason = "skipped", NOT_MADE[kind]


def studio_step(n: Node, kind: str, run: dict[str, Any], prod: Graph | None, live: bool, client: bool) -> None:
    """Selection of presenter and voice, storing and previewing: from the stored selection and the stored files."""
    from brain_nexus.media import asset_roles
    from brain_nexus.workflows.automation.definition import EXECUTES

    n.detail, pick = {"purpose": EXECUTES[kind][1], "facts": []}, run.get("studio")
    waiting = "cancelled" if run["status"] == "cancelled" else "waiting_dependency" if live else "not_started"
    if kind in ("store_media", "preview_output"):
        made = [a for p in (prod.nodes if prod else []) if p.id in STAGE_INFO for a in p.detail.get("assets") or []]
        have = list({a["sha256"]: a for a in made if kind == "store_media" or asset_roles.is_final(a.get("role"))}.values())
        end = (prod.by_id().get("video_composition") if prod else None)
        if end is None or end.state not in FINAL:
            n.state = waiting
            return
        n.state, n.started_at, n.finished_at = "completed" if have else "skipped", end.finished_at, end.finished_at
        n.reason = None if have else "The run delivered no file to store." if kind == "store_media" else "There is no finished file."
        n.assets, n.detail["assets"] = len(have), have
        n.detail["facts"] = [{"name": "files", "value": str(len(have))}, {"name": "simulated files", "value": str(
            sum(1 for a in have if a.get("synthetic")))}]
        return
    if not pick:
        n.state = waiting
        return
    res, part = pick["result"], "avatar" if kind == "select_avatar" else "voice"
    who = res.get(part)
    n.started_at = n.finished_at = iso(pick["created_at"])
    if who is None:
        open_ = bool((res.get("candidates") or {}).get(part))
        n.state = "skipped" if not open_ else "completed" if pick["simulated"] else "held"
        n.sub = "proposals only" if open_ else None
        n.reason = ("The simulated one stands in until a person picks one of the proposals." if pick["simulated"] else
                    "A person picks one of the proposals first.") if open_ else "Not needed for this piece."
    else:
        n.state, n.sub = "completed", _text(who["name"], 60)
    n.detail["facts"] = [{"name": "selection", "value": pick["mode"]}, *([] if who is None else [
        {"name": "chosen", "value": _text(who["name"], 120)}, {"name": "provider", "value": who["provider_id"]}]),
        {"name": "proposals", "value": str(len((res.get("candidates") or {}).get(part) or []))},
        {"name": "changed by a person", "value": "yes" if pick["status"] == "OVERRIDDEN" else "no"}]
    if kind == "select_avatar" and res.get("engine"):
        n.detail["facts"].append({"name": "engine", "value": _text(res["engine"].get("engine") or "none", 60)})
    n.detail["decision"] = {
        "selected_because": [_text(x) for x in (who or {}).get("reasons") or []][:6],
        "restrictions": [_text("Needed for real generation: " + x["message"]) for x in (who or {}).get("needed_for_real") or []][:6],
        "rejected": [{"role_id": None, "capability_id": None, "reason": _text(f"{x['name']}: {x['reason']}", 200)}
                     for x in res.get("passed_over") or [] if x["kind"] == part][:10]}


# ---- automation run -------------------------------------------------------------------------------------------------
def automation_graph(run: dict[str, Any], definition: dict[str, Any], prod: Graph | None, *,
                     fire: dict[str, Any] | None = None, publications: list[dict[str, Any]] = (), client: bool = False,
                     explain: dict[str, str] | None = None) -> Graph:
    """The automation's own steps (its published definition) with the states of the stages that execute them."""
    from brain_nexus.workflows.automation.definition import CATALOG

    g = Graph()
    stage = prod.by_id() if prod else {}
    status, code = run["status"], run.get("error_code")
    live = status in ("queued", "running")
    types = {}
    owned = stage_owners(definition.get("nodes") or [], stage)
    for d in definition.get("nodes") or []:
        spec = CATALOG.get(d["type"])
        label = d.get("label") or getattr(spec, "label", None) or d["type"].replace("_", " ")
        kind = "approval" if d["type"] == "human_approval" else "publishing" if d["type"] == "authorized_publication" \
            else KIND_OF_NODE.get(getattr(spec, "category", ""), "control")
        n = Node(d["id"], label, kind, "not_started", position=d.get("position"))
        types[n.id] = d["type"]
        parts = [stage[k] for k in owned[d["id"]]]
        if kind == "trigger":
            n.state, n.started_at = "completed", iso(run.get("created_at"))
            n.finished_at = iso(run.get("started_at") or run.get("created_at"))
            n.detail = {"purpose": "Starts the workflow.", "facts": trigger_facts(run, fire, client)}
            g.mark(run.get("created_at"), n.id, "completed")
        elif d["type"] == "authorized_publication":
            if publications:
                pub = publication_node(publications, client)
                n.state, n.sub, n.reason, n.detail = pub.state, pub.sub, pub.reason, pub.detail
            else:
                sch = stage.get("scheduling")
                n.state = "held" if sch and sch.state == "completed" else "cancelled" if status == "cancelled" else \
                    "waiting_dependency" if live or status == "awaiting_approval" else "not_started"
                n.reason = "Publishing is switched off; nothing was sent." if n.state == "held" else None
                n.detail = {"purpose": "Delivery to the connected accounts."}
        elif parts:
            n.state = combine([p.state for p in parts])
            n.started_at = min((p.started_at for p in parts if p.started_at), default=None)
            if n.state in FINAL:
                n.finished_at = max((p.finished_at for p in parts if p.finished_at), default=None)
            n.assets = sum(p.assets for p in parts)
            worst = next((p for p in parts if p.state == n.state and p.reason), None)
            n.reason = worst.reason if worst and n.state != "completed" else None
            n.sub = next((p.sub for p in parts if p.sub), None)
            n.detail = {"purpose": getattr(spec, "label", ""), "stages": [
                {"id": p.id, "label": p.label, "state": p.state, "reason": p.reason, "started_at": p.started_at,
                 "finished_at": p.finished_at} for p in parts], "assets": [a for p in parts
                                                                          for a in p.detail.get("assets") or []]}
            got = next((p.detail["approval"] for p in parts if p.detail.get("approval")), None)
            if got:
                n.detail["approval"] = got
            modes = {(p.detail.get("provider") or {}).get("mode") for p in parts}
            uses = [u for p in parts for u in (p.detail.get("provider") or {}).get("uses") or []]
            n.detail["provider"] = {"mode": "real" if "real" in modes else "simulated" if "simulated" in modes else "none",
                                    **({} if client else {"uses": uses[:10]})}
            if not client:
                n.detail["agents"] = [a for p in parts for a in p.detail.get("agents") or []][:20]
                n.detail["checks"] = [c for p in parts for c in p.detail.get("checks") or []][:40]
                n.detail["sources"] = [x for p in parts for x in p.detail.get("sources") or []][:50]
                n.detail["requests"] = [x for p in parts for x in p.detail.get("requests") or []]
                n.detail["cost"] = add_costs([p.detail["cost"] for p in parts if p.detail.get("cost")])
                n.detail["error_code"] = next((p.detail["error_code"] for p in parts if p.detail.get("error_code")), None)
            if d["type"] in PART_OF_STAGE:
                only_part(n, d["type"])
            for k in owned[d["id"]]:
                g.timeline += [{**e, "node": n.id} for e in (prod.timeline if prod else []) if e["node"] == k]
        elif d["type"] in STUDIO_STEPS:
            studio_step(n, d["type"], run, prod, live, client)
            if n.state in FINAL:
                g.mark(n.finished_at, n.id, n.state, n.reason)
        elif d["type"] in OWN_RECORD:
            own_step(n, d["type"], run, live, client, explain or {})
            if n.state in FINAL:
                g.mark(run.get("created_at") if d["type"] == "conditional_branch" else run.get("finished_at"), n.id,
                       n.state, n.reason)
        else:
            n.state = "cancelled" if status == "cancelled" else "waiting_dependency" if live else "not_started"
            if types[n.id] not in NODE_STAGES:
                n.reason = "This step has no stored execution record in this run."
        g.nodes.append(n)
    ids = {n.id for n in g.nodes}
    g.edges = [(e.get("from") or e.get("source"), e.get("to") or e.get("target"))
               for e in definition.get("edges") or []]
    g.edges = [e for e in g.edges if e[0] in ids and e[1] in ids]
    if prod is None:  # refused or stopped before any production started: say it on the first step after the trigger
        first = next((b for a, b in g.edges if types.get(a, "").endswith("_trigger")), None)
        if first and status in ("failed", "held", "skipped", "running", "queued"):
            n = g.by_id()[first]
            n.state = {"failed": "failed", "held": "held", "skipped": "skipped", "running": "running",
                       "queued": "queued"}[status]
            n.reason = (explain or {}).get(code or "") or (None if client else code) or _PLAIN.get(n.state)
            if not client:
                n.detail["error_code"] = code
            g.mark(run.get("finished_at") or run.get("started_at"), first, n.state, n.reason)
    if run.get("attempt", 1) > 1 and status == "running":
        for n in g.nodes:
            if n.state == "running":
                n.state = "retrying"
    return g


def trigger_facts(run: dict[str, Any], fire: dict[str, Any] | None, client: bool) -> list[dict[str, str]]:
    out = [{"name": "started by", "value": {"schedule": "its schedule", "manual": "a person", "test": "a test run",
                                             "event": "an event"}.get(run["trigger"], run["trigger"])},
           {"name": "attempt", "value": str(run.get("attempt") or 1)}]
    if run.get("scheduled_for"):
        out.append({"name": "scheduled for", "value": iso(run["scheduled_for"]) or ""})
    if fire and not client:
        out += [{"name": "scheduler", "value": str(fire.get("source"))},
                {"name": "scheduler attempts", "value": str(fire.get("attempts"))}]
    return out


# ---- a Central Brain execution (any registered workflow) ---------------------------------------------------------------
# Mission 45: a held run a person ended. "held" would say that somebody still has to do something. The SQL of
# ``executions.py`` and of the cockpit uses the same words.
PERSON_ENDED = "^PIECE_(STOPPED|EDITED)"
PERSON_ENDED_SQL = "coalesce(e.result @? '$.stages[*].reason ? (@ like_regex \"^PIECE_(STOPPED|EDITED)\")', false)"
# A production keeps the stored word RUNNING while it waits for a decision; nothing works on it then.
WAITS_FOR_A_PERSON_SQL = ("(e.status='RUNNING' AND e.objective->>'kind' = 'production_run_b9c'"
                          " AND coalesce(e.result->>'run_status', '') IN ('AWAITING_APPROVAL', 'AWAITING_REVIEW'))")


def person_ended(row: dict[str, Any]) -> bool:
    return any(isinstance(s, dict) and re.match(PERSON_ENDED, str(s.get("reason") or ""))
               for s in (row.get("result") or {}).get("stages") or [])


def brain_state(row: dict[str, Any]) -> str:
    st, run = row["status"], (row.get("result") or {}).get("run_status")
    if (row.get("objective") or {}).get("kind") == "production_run_b9c" and st == "RUNNING":
        return {"AWAITING_APPROVAL": "waiting_approval", "AWAITING_REVIEW": "waiting_approval",
                "AWAITING_EVIDENCE": "waiting_dependency"}.get(run or "", "running")
    if st == "HELD" and person_ended(row):
        return "cancelled"
    return {"RECEIVED": "queued", "PLANNED": "queued", "RUNNING": "running", "AWAITING_APPROVAL": "waiting_approval",
            "PREPARED": "completed", "HELD": "held", "DENIED": "failed", "FAILED": "failed",
            "CANCELLED": "cancelled"}.get(st, "held")


def _lease_facts(held: Any) -> list[dict[str, str]]:
    """Mission 45 (T03): in plain words who lost this step; which worker it was stands in the record K06 and in the event."""
    out = [{"name": f"attempt {x['attempt']}", "value": "its worker stopped without a result" + (
        f"; another one took over after {(duration_ms(x['taken_at'], x['noticed_at']) or 0) // 1000} s" if x["noticed_at"]
        else ", and the run ended")} for x in held.lost]
    if held.state == "expired":
        out.append({"name": f"attempt {held.attempt}", "value": "its worker has brought no result in its time; the step waits for another one"})
    return out


def brain_graph(row: dict[str, Any], *, registry: Any = None, events: list[dict[str, Any]] = (),
                approval: dict[str, Any] | None = None, prefix: str = "", group: str | None = None) -> Graph:
    g = Graph()
    plan = row.get("plan") or {}
    results = {s["step_id"]: s for s in row.get("steps") or [] if isinstance(s, dict) and s.get("step_id")}
    log: dict[str, list[dict[str, Any]]] = {}
    for e in events:
        if e.get("step_id"):
            log.setdefault(e["step_id"], []).append(e)
    steps = plan.get("steps") or []
    order = [s["step_id"] for s in steps]
    deps = {s["step_id"]: list(s.get("depends_on") or []) for s in steps}
    live = row["status"] in ("RUNNING", "PLANNED", "RECEIVED")
    done: dict[str, str] = {}
    for s in steps:
        r = results.get(s["step_id"])
        if s.get("disposition") != "EXECUTE":
            done[s["step_id"]] = "held" if s.get("disposition") == "BLOCKED_BY_POLICY" else "skipped"
        elif r:
            done[s["step_id"]] = {"HELD": "held", "FAILED": "failed"}.get(r.get("status"), "completed")
    begun: dict[str, list[str]] = {}  # real starts, one per attempt
    for e in events:
        if e["kind"] == "step_started" and e.get("step_id"):
            begun.setdefault(e["step_id"], []).append((e.get("payload") or {}).get("at") or iso(e["created_at"]))
    active: set[str] = set()
    if row["status"] == "RUNNING":
        active = {i for i in begun if i not in done} if begun else {i for i in order if i not in done and all(
            j in done for j in order[:order.index(i)])}
    states = {**done, **pending_states(order, done, deps, moving=live, cancelled=row["status"] == "CANCELLED",
                                       active=active)}
    base = iso(row.get("created_at"))
    context = (row.get("context") or {}).get("items") or []
    if context and not prefix:
        used = [i for i in context if i.get("ref_ids")]
        n = Node("context", "Knowledge retrieval", "data", "completed", sub=f"{len(used)} source(s) used",
                 started_at=base, finished_at=None)
        n.detail = {"purpose": "What the Central Brain looked up before planning.",
                    "sources": [{"key": i.get("key"), "status": i.get("status"), "source": _text(i.get("source"), 160),
                                 "trust": i.get("trust"), "references": [_text(r, 120) for r in i["ref_ids"]][:30]
                                 if i.get("ref_ids") else []} for i in context],
                    "facts": [{"name": "missing", "value": ", ".join((row.get("context") or {}).get("missing") or [])
                               or "nothing"}]}
        g.nodes.append(n)
        g.mark(base, "context", "completed")
    last = base
    for s in steps:
        i, r = s["step_id"], results.get(s["step_id"]) or {}
        role, cap = s.get("role_id"), s.get("capability_id")
        who = agent_view(registry, role, cap)
        tries = [int((e.get("payload") or {}).get("attempt") or 0) for e in log.get(i, []) if e["kind"] == "step"]
        held = lease([e for e in log.get(i, []) if e["kind"] in LEASES], timeout_s=int(s.get("timeout_s") or 0), run_status=row["status"])
        attempts = max([int(r.get("attempt") or 0), *tries, *(int(x["attempt"] or 0) for x in held.lost)], default=0)
        state = "retrying" if states[i] == "running" and attempts else states[i]
        ends = [e["created_at"] for e in log.get(i, []) if e["kind"] == "step"]
        fin = iso(ends[-1]) if ends else r.get("created_at")
        n = Node(prefix + i, _text(s.get("action"), 120), "agent", state, sub=who["role"] or role, group=group,
                 started_at=(begun.get(i) or [r.get("started_at") or last])[0]
                 if state in FINAL | {"running", "retrying"} and s.get("disposition") == "EXECUTE"
                 and (i in begun or not begun) else None, finished_at=fin if state in FINAL else None)
        if fin:
            last = fin
        out = r.get("output") if isinstance(r.get("output"), dict) else {}
        route = s.get("routing") or {}
        n.reason = (_text((r.get("warnings") or [None])[0] or f"stored status {r.get('status')}", 300)
                    if state in ("held", "failed") and r else
                    "Publishing is switched off, so this step does not run." if s.get("disposition") == "BLOCKED_BY_POLICY"
                    else "Not reached: it needs a result that only a published piece has."
                    if s.get("disposition") == "NOT_REACHED" else None)
        n.detail = {"purpose": _text(s.get("expected_output"), 300), "agents": [who], "attempts": attempts or None,
                    "inputs": [f"step {d}" for d in deps[i]] or ["objective and retrieved knowledge"],
                    "facts": _lease_facts(held) + facts(out), "checks": checks(out),
                    "confidence": r.get("confidence"), "tools": list(r.get("tools_used") or s.get("allowed_tools") or []),
                    "evidence_ids": list(r.get("evidence_ids") or [])[:20],
                    "provider": {"mode": "simulated", "uses": [{"provider": "mock", "model": None, "real": False}]}
                    if r.get("reservation_id") else {"mode": "none", "uses": []},
                    "decision": {"selected_because": [_text(x) for x in route.get("selected_because") or []][:6],
                                 "restrictions": [_text(x) for x in route.get("restrictions") or []][:6],
                                 "rejected": [{"role_id": x.get("role_id"), "capability_id": x.get("capability_id"),
                                               "reason": _text(x.get("reason"), 200)}
                                              for x in route.get("rejected") or []][:10]},
                    "gate": _text(s.get("gate"), 300)}
        g.nodes.append(n)
        g.edges += [(prefix + d, prefix + i) for d in deps[i]]
        if not deps[i] and not prefix and g.nodes and g.nodes[0].id == "context":
            g.edges.append(("context", i))
        g.mark(n.started_at, n.id, "running")
        g.mark(n.finished_at, n.id, state, n.reason)
    if row.get("approval_id") and not prefix:
        dec = (approval or {}).get("decision")
        state = {"PENDING": "waiting_approval", "GO": "completed"}.get(dec or "PENDING", "held")
        n = Node("approval", "Human approval", "approval", state, started_at=iso(row.get("updated_at")),
                 reason=None if state == "completed" else "Waiting for an independent person to decide."
                 if state == "waiting_approval" else f"Decision: {dec}")
        n.detail = {"purpose": "An independent person approves or rejects the result.",
                    "approval": approval_view(approval, False) if approval else None}
        g.nodes.append(n)
        g.edges += [(i, "approval") for i in order if i not in {a for a, _ in g.edges}]
        g.mark(row.get("updated_at"), "approval", state)
    return g


def origin(g: Graph) -> str:
    """``real_provider`` when a stored record says a real provider answered at least one step, else ``simulated``."""
    return "real_provider" if any((n.detail.get("provider") or {}).get("mode") == "real" for n in g.nodes) \
        else "simulated"


def revision(state: str, g: Graph) -> str:
    raw = json.dumps([state, [(n.id, n.state, n.assets, n.finished_at, real_cost(n.detail)) for n in g.nodes]], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


__all__ = ["FINAL", "Graph", "Node", "NODE_STAGES", "STAGE_INFO", "STALL_AFTER", "STATES", "automation_graph",
           "brain_graph", "brain_state", "checks", "combine", "facts", "origin", "production_graph", "revision"]
