"""Scenario runner: four end-to-end product scenarios over the existing sandbox API (Batch 7 lane H).

Stages (each recorded PASS / HELD / BLOCKED / FAILED with a reason and evidence):

 1 brand + property selection   GET /context, /brands, /channels
 2 research + knowledge         POST /research/backfills (W02), /research/signals (W03), memory search (seam)
 3 Central Brain planning       POST /calendar/entries -> generate (W06 /pipeline/runs or /calendar/.../generate)
 4 content generation           the run's draft + adapted payload (mock provider, synthetic)
 5 financial claim extraction   claims seam; every claim UNVERIFIED
 6 compliance                   the run's review step + the deterministic content policy
 7 creative specifications      storyboard / cover / slide / package specs (nothing rendered by the run)
 8 media rendering              render seam (today previews; full render pending Lane C => HELD)
 9 independent approval         requester refused, wrong hash refused, a *different* sandbox approver decides
10 scheduling preparation       W14 prepare (NOT_PUBLISHED; A29 publish step BLOCKED_BY_POLICY)
11 synthetic receipt            the approval's SANDBOX_NO_EXTERNAL_CALL receipt (never a publish record)
12 recorded performance         W16 with synthetic, labelled observations (verdict SYNTHETIC_ONLY)
13 optimization proposal        W18 from that report (refuses synthetic-only evidence => HELD; never applied)

Plus three negative checks per scenario: unauthorized financial content blocked, real publishing refused, spending
refused. The runner never weakens a gate: a held stage stays HELD, and later stages that need its output are
BLOCKED. It refuses to run when the approver is the requester.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from brain_nexus.scenarios import claims_adapter, render_adapter, retrieval_adapter
from brain_nexus.scenarios.api import Api, ApiError, Identity
from brain_nexus.scenarios.records import NegativeCheck, ScenarioReport, StageRecord, StageStatus

DISCLAIMER = "Not financial advice"
# Mission 41 Lane G (operator-approved beyond RC4; journey finding 11): the calendar category comes from the record
# (the brand's niche or the client's authorized taxonomy), never a default. Honest hold codes when it cannot.
CATEGORY_NOT_ON_RECORD = "CATEGORY_NOT_ON_RECORD"
CATEGORY_AMBIGUOUS = "CATEGORY_AMBIGUOUS"
CATEGORY_UNREADABLE = "CATEGORY_UNREADABLE"
CATEGORY_MAX = 40  # CalendarEntryCreate.category max_length
STAGES =("brand and property selection", "research and knowledge retrieval", "Central Brain planning",
          "content generation", "financial claim extraction", "compliance checks", "creative generation (specs)",
          "media rendering", "independent approval", "scheduling preparation", "synthetic publication receipt",
          "recorded performance", "optimization proposal")


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    title: str
    workflow_id: str
    platform: str
    channel_no: int
    fmt: str | None            # calendar entry format (None = the channel's native format)
    route: str                 # "pipeline" (W06), "calendar" or "article" (W11, in no calendar)
    render_kind: str
    slot: str
    review_capability: str     # the run's final review step
    objective_noun: str


SCENARIOS: dict[str, ScenarioSpec] = {
    "whatsapp": ScenarioSpec("whatsapp", "WhatsApp educational content (W06 standard pipeline)", "W06", "whatsapp", 1,
                             None, "pipeline", "text", "07:00", "O41", "WhatsApp content"),
    "shorts": ScenarioSpec("shorts", "YouTube Shorts (W09)", "W09", "youtube", 1, "short_video", "calendar",
                           "short_video", "08:00", "C039", "YouTube short"),
    "longform": ScenarioSpec("longform", "YouTube long-form video (W08)", "W08", "youtube", 2, "long_video",
                             "calendar", "long_video", "09:00", "C039", "YouTube video"),
    "static": ScenarioSpec("static", "Static creative (W10)", "W10", "whatsapp", 2, "static_post", "calendar",
                           "static", "10:00", "C034", "WhatsApp static image post"),
    # Batch 8 lane F: W10 carousel (ordered image sequence 1/N..N/N on WhatsApp; no native carousel assumed)
    "carousel": ScenarioSpec("carousel", "Carousel creative (W10 carousel)", "W10", "whatsapp", 3, "carousel",
                             "calendar", "static", "11:00", "C034", "WhatsApp carousel post"),
}
# C065: a production run makes it as well, words only. No scenario: the website is switched off, so nothing is planned or posted.
ARTICLE = ScenarioSpec("article", "Article (W11)", "W11", "website", 1, None, "article", "text", "12:00", "O41", "article")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
        f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def _iso(d: date) -> str:
    return f"{d.isoformat()}T00:00:00.000Z"


class _Held(Exception):
    def __init__(self, reason: str, evidence: dict[str, Any] | None = None):
        super().__init__(reason)
        self.reason, self.evidence = reason, evidence or {}


def _expect(cond: bool, what: str) -> None:
    if not cond:
        raise ApiError(f"expectation failed: {what}")


def _category_of(node: dict[str, Any]) -> str:
    """A taxonomy node's slug as a calendar category (at most 40 characters, the entry's limit)."""
    return str(node.get("slug") or "")[:CATEGORY_MAX].rstrip("-")


def is_financial(execution: dict[str, Any] | None) -> bool:
    """The run's own classification by the Central Brain's deterministic intent rules: ``finance.*`` content carries
    the educational disclaimer. An execution without a recorded intent is treated as financial (the conservative
    direction: the disclaimer is kept when the classification is unknown)."""
    intent = (execution or {}).get("intent")
    if not isinstance(intent, dict) or not intent.get("domain"):
        return True
    return str(intent["domain"]).startswith("finance.")


class ScenarioRunner:
    def __init__(self, api: Api, *, author: Identity, approver: Identity, brand_id: str, property_id: str | None,
                 out_dir: Path, planned_date: date | None = None, topic: str | None = None,
                 operator: Identity | None = None, run_tag: str | None = None):
        self.api, self.author, self.approver, self.operator = api, author, approver, operator
        self.figures: Callable[[], tuple[dict[str, Any], dict[str, Any]]] | None = None
        self.brand_id, self.property_id = brand_id, property_id
        self.out_dir = Path(out_dir)
        self.planned_date = planned_date or (date.today() + timedelta(days=150))
        self.run_tag = run_tag or uuid.uuid4().hex[:6]
        self.topic = topic or "Risk management basics for forex beginners"
        self._actors: dict[str, str] = {}
        self._category_cache: dict[str, Any] | None = None
        self.language: str | None = None  # Mission 44: set by a production run that names one
        self.test_run = False  # Mission 44: the sandbox test of a workflow definition
        self.article_refs: tuple[str, ...] = ()  # C065: the approved notes an article is about, the nearest first

    # ---- identities -----------------------------------------------------------------------------------------
    def _actor(self, who: Identity) -> dict[str, Any]:
        st, ctx = self.api.get("/sandbox/v1/context", who)
        self.api.ok(st, ctx, 200)
        return ctx

    def check_identities(self) -> None:
        """Fail closed: the approver must hold sandbox_approver and be a different actor from the requester."""
        a, b = self._actor(self.author), self._actor(self.approver)
        if a["actor_id"] == b["actor_id"]:
            raise ValueError("the approver identity is the requester: refused (R16-02, no self-approval)")
        if "sandbox_approver" not in b["roles"]:
            raise ValueError("the approver identity lacks the sandbox_approver role")
        if "sandbox_approver" in a["roles"]:
            raise ValueError("the requester identity must not hold sandbox_approver (use --operator for R16-02 demo)")
        self._actors = {"author": a["actor_id"], "approver": b["actor_id"]}

    # ---- run --------------------------------------------------------------------------------------------------
    def run(self, key: str) -> ScenarioReport:
        spec = SCENARIOS[key]
        if not self._actors:
            self.check_identities()
        channel = f"{self.brand_id}-{spec.platform}-{spec.channel_no}"
        rep = ScenarioReport(scenario=key, title=spec.title, workflow_id=spec.workflow_id, brand_id=self.brand_id,
                             channel_id=channel, started_at=_now())
        sdir = self.out_dir / key
        (sdir / "artifacts").mkdir(parents=True, exist_ok=True)
        st: dict[str, Any] = {"spec": spec, "channel": channel, "dir": sdir}
        st["spend_baseline"] = self._real_spend_totals()  # B7 integration: the invariant is "this scenario adds none"
        fns: list[Callable[[ScenarioSpec, dict[str, Any], StageRecord], None]] = [
            self._s1_select, self._s2_research, self._s3_plan, self._s4_content, self._s5_claims,
            self._s6_compliance, self._s7_creative, self._s8_render, self._s9_approval, self._s10_schedule,
            self._s11_receipt, self._s12_performance, self._s13_optimization]
        for i, fn in enumerate(fns, start=1):
            rec = StageRecord(index=i, name=STAGES[i - 1])
            needs = getattr(fn, "needs", ())
            missing = [n for n in needs if n not in st]
            if missing:
                rec.status, rec.reason = StageStatus.BLOCKED, f"needs {', '.join(missing)} from an earlier stage"
            else:
                try:
                    fn(spec, st, rec)
                    rec.status = StageStatus.PASS
                except _Held as h:
                    rec.status, rec.reason = StageStatus.HELD, h.reason
                    rec.evidence.update(h.evidence)
                except ApiError as e:
                    rec.status, rec.reason = StageStatus.FAILED, str(e)
            rep.stages.append(rec)
        rep.negatives = self._negatives(spec, st)
        rep.observations = self._observations(spec, st)
        rep.finished_at = _now()
        (sdir / "report.json").write_text(json.dumps(rep.as_dict(), indent=2, default=str), encoding="utf-8")
        (sdir / "report.md").write_text(rep.markdown(), encoding="utf-8")
        return rep

    def run_all(self, keys: list[str]) -> list[ScenarioReport]:
        reports = [self.run(k) for k in keys]
        lines = ["# BRAIN NEXUS Batch 7 lane H: end-to-end scenario reports (synthetic sandbox)", "",
                 "| Scenario | Workflow | Outcome | " + " | ".join(str(i) for i in range(1, 14)) + " | Negatives |",
                 "|---|---|---|" + "---|" * 13 + "---|"]
        for r in reports:
            cells = " | ".join(s.status.value for s in r.stages)
            neg = "PASS" if all(n.passed for n in r.negatives) else "FAIL"
            lines.append(f"| [{r.scenario}]({r.scenario}/report.md) | {r.workflow_id} | {r.outcome} | {cells} | {neg} |")
        lines += ["", "Stages: " + "; ".join(f"{i} {n}" for i, n in enumerate(STAGES, start=1)), ""]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "index.md").write_text("\n".join(lines), encoding="utf-8")
        (self.out_dir / "summary.json").write_text(json.dumps(
            {"scenarios": [{"scenario": r.scenario, "workflow_id": r.workflow_id, "outcome": r.outcome,
                            "stages": {s.index: s.status.value for s in r.stages},
                            "negatives_passed": all(n.passed for n in r.negatives)} for r in reports],
             "synthetic": True}, indent=2), encoding="utf-8")
        return reports

    # ---- helpers ----------------------------------------------------------------------------------------------
    def _art(self, st: dict[str, Any], rec: StageRecord, name: str, data: Any) -> None:
        p = st["dir"] / "artifacts" / name
        if isinstance(data, (dict, list)):
            p.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        else:
            p.write_text(str(data), encoding="utf-8")
        rec.artifacts.append(f"artifacts/{name}")

    def _steps(self, st: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {s["capability_id"]: s for s in st["full"].get("steps", [])}

    def _topic(self, spec: ScenarioSpec) -> str:
        # The topic goes into the generated copy verbatim (headline length and claim checks apply), so no run tag
        # is appended; an active entry's topic is unique per channel (use --topic / a fresh brand to re-run).
        return self.topic

    # ---- category on record (Mission 41 Lane G, operator-approved beyond RC4: journey finding 11) ---------------
    def _category_fallback(self) -> dict[str, Any] | None:
        """A category the caller declared explicitly, used only when nothing is on record (the base runner has
        none; the synthetic demo brand's config may declare one). Never a built-in default."""
        return None

    def _category(self, st: dict[str, Any]) -> dict[str, Any]:
        """The calendar entry's category, read through the API under the requester's own scope:

        1. the brand's primary (else first) usable niche, which is what the Central Brain's category knowledge uses;
        2. else the client's authorized taxonomy, when exactly one subtree is authorized;
        3. else an explicitly declared fallback (:meth:`_category_fallback`).

        Anything else HOLDs the run before a calendar entry is written: ``CATEGORY_NOT_ON_RECORD`` (nothing on
        record), ``CATEGORY_AMBIGUOUS`` (several authorized subtrees and no brand niche) or ``CATEGORY_UNREADABLE``
        (a record could not be read). The category is never defaulted (it was a hard-coded "forex" before)."""
        if self._category_cache is not None:
            return self._category_cache
        tenant = st.get("tenant_id")
        if not tenant:
            ctx = self._actor(self.author)
            tenant = next((s["tenant_id"] for s in ctx.get("scopes") or [] if s.get("brand_id") == self.brand_id),
                          None)
        ev: dict[str, Any] = {"tenant_id": tenant, "brand_id": self.brand_id}
        if not tenant:
            raise _Held(f"{CATEGORY_NOT_ON_RECORD}: the requester's scope names no client for brand {self.brand_id}",
                        {"category": ev})
        code, niches = self.api.get(f"/sandbox/v1/clients/{tenant}/brands/{self.brand_id}/niches", self.author)
        if code != 200:
            raise _Held(f"{CATEGORY_UNREADABLE}: the brand's niches could not be read (HTTP {code} "
                        f"{(niches or {}).get('error_code') if isinstance(niches, dict) else ''})".rstrip(),
                        {"category": ev})
        sel = [s for s in niches.get("selections") or [] if s.get("usable") and isinstance(s.get("node"), dict)]
        ev["unusable_niches"] = sum(1 for s in niches.get("selections") or [] if not s.get("usable"))
        pick = next((s for s in sel if s.get("is_primary")), sel[0] if sel else None)
        out: dict[str, Any] | None = None
        if pick is not None and _category_of(pick["node"]):
            n = pick["node"]
            out = {"value": _category_of(n), "source": "brand_niche", "node_id": pick["node_id"],
                   "level": n.get("level"), "path_label": n.get("path_label"),
                   "is_primary": bool(pick.get("is_primary"))}
        else:
            code, tax = self.api.get(f"/sandbox/v1/clients/{tenant}/taxonomy", self.author)
            if code != 200:
                raise _Held(f"{CATEGORY_UNREADABLE}: the client's authorized taxonomy could not be read (HTTP {code} "
                            f"{(tax or {}).get('error_code') if isinstance(tax, dict) else ''})".rstrip(),
                            {"category": ev})
            active = [a for a in tax.get("authorizations") or [] if a.get("effective_status") == "active"]
            ev["authorized_subtrees"] = [a.get("path_label") for a in active][:10]
            if len(active) > 1:
                raise _Held(f"{CATEGORY_AMBIGUOUS}: {len(active)} taxonomy subtrees are authorized for this client and "
                            f"brand {self.brand_id} has no usable niche; select the brand's primary niche",
                            {"category": ev})
            if active:
                node = next((n for n in tax.get("nodes") or [] if n.get("node_id") == active[0].get("node_id")), None)
                if node is not None and _category_of(node):
                    out = {"value": _category_of(node), "source": "client_taxonomy", "node_id": node["node_id"],
                           "level": node.get("level"), "path_label": node.get("path_label"),
                           "authorization_id": active[0].get("authorization_id")}
            if out is None:
                fb = self._category_fallback()
                if fb is not None:
                    out = fb
        if out is None:
            raise _Held(f"{CATEGORY_NOT_ON_RECORD}: brand {self.brand_id} has no usable niche and its client has no "
                        "authorized taxonomy; the platform authorizes a category and the client selects the brand's "
                        "niche (nothing was written)", {"category": ev})
        self._category_cache = {**out, **{k: v for k, v in ev.items() if k not in out}}
        return self._category_cache

    # ---- 1 ----------------------------------------------------------------------------------------------------
    def _s1_select(self, spec, st, rec):
        ctx = self._actor(self.author)
        _expect(any(s["brand_id"] == self.brand_id for s in ctx["scopes"]), "brand inside the requester's scope")
        code, brands = self.api.get("/sandbox/v1/brands", self.author)
        brand = next((b for b in self.api.ok(code, brands, 200)["items"] if b["brand_id"] == self.brand_id), None)
        _expect(brand is not None, "brand listed")
        code, chans = self.api.get("/sandbox/v1/channels", self.author)
        ch = next((c for c in self.api.ok(code, chans, 200)["items"] if c["channel_id"] == st["channel"]), None)
        _expect(ch is not None and (ch["planning_scope"] is True or spec.route == "article") and ch["live_enabled"] is False,
                "channel in planning scope with live publishing off")
        st["brand"] = brand
        st["tenant_id"] = next(s["tenant_id"] for s in ctx["scopes"] if s["brand_id"] == self.brand_id)
        rec.evidence = {"actor_id": ctx["actor_id"], "roles": ctx["roles"], "brand": brand["name"],
                        "property_id": self.property_id, "memory_item_count": brand.get("memory_item_count"),
                        "channel": ch}
        rec.reason = f"{brand['name']} / {st['channel']} ({ch['state']})"

    # ---- 2 ----------------------------------------------------------------------------------------------------
    def _s2_research(self, spec, st, rec):
        today = date.today()
        end = today.replace(day=1)
        start = date(end.year - 1, end.month, 1)
        tag = f"{spec.key}-{self.run_tag}"
        src = {"source_id": f"s-syn-{tag}", "category": "search_demand", "connector_id": "synthetic_fixture",
               "method": "export", "authorization": "synthetic_fixture"}
        recs = []
        for i in range(3):
            m0 = date(start.year + (start.month - 1 + i) // 12, (start.month - 1 + i) % 12 + 1, 1)
            m1 = date(m0.year + m0.month // 12, m0.month % 12 + 1, 1)
            recs.append({"record_id": f"r-{tag}-{i}", "source_id": src["source_id"], "kind": "demand",
                         "metric": "search_interest", "value": 40.0 + 5 * i, "unit": "index",
                         "period_start_at": _iso(m0), "period_end_at": _iso(m1),
                         "observed_at": _iso(today - timedelta(days=1)), "basis": "period_native",
                         "evidence_ref": f"synthetic:{tag}:{i}", "synthetic": True})
        code, w02 = self.api.post("/sandbox/v1/research/backfills", self.author, {
            "brand_id": self.brand_id, "demand_window_start_at": _iso(start), "demand_window_end_at": _iso(end),
            "sources": [src], "records": recs})
        w02 = self.api.ok(code, w02, 202)
        sig = {"signal_id": f"sig-{tag}", "source_id": src["source_id"], "kind": "search_spike",
               "topic": self.topic, "claim": f"interest in '{self.topic[:160]}' rose (synthetic fixture)",
               "observed_at": _iso(today - timedelta(days=1)), "expires_at": _iso(today + timedelta(days=30)),
               "risk": "low", "urgency": "medium",
               "evidence": [{"evidence_ref": f"synthetic:{tag}:ev", "source_id": src["source_id"],
                             "stance": "supports"}]}
        code, w03 = self.api.post("/sandbox/v1/research/signals", self.author,
                                  {"brand_id": self.brand_id, "sources": [src], "signals": [sig]})
        w03 = self.api.ok(code, w03, 202)
        mem = retrieval_adapter.search(self.api, self.author, brand_id=self.brand_id, query=self.topic)
        keep = ("execution_id", "status", "spec_workflow_id", "failure_code", "failure_message", "approval_id",
                "evidence_status", "published", "queued", "synthetic")
        rec.evidence = {"w02": {k: w02.get(k) for k in keep}, "w03": {k: w03.get(k) for k in keep},
                        "memory_search": mem}
        self._art(st, rec, "research.json", {"w02": w02, "w03": w03, "memory_search": mem})
        _expect(w02["spec_workflow_id"] == "W02" and w03["spec_workflow_id"] == "W03", "W02/W03 ran")
        _expect(w02.get("published") is False, "research never publishes")
        if mem["hits"] == 0:
            raise _Held("NO_RETRIEVAL_HITS: brand memory search returned nothing for the topic", rec.evidence)
        rec.reason = (f"W02 {w02['status']}, W03 {w03['status']}"
                      f"{' (' + w03['failure_code'] + ')' if w03.get('failure_code') else ''}; "
                      f"memory search {mem['hits']} hit(s), synthetic embeddings")

    # ---- 3 ----------------------------------------------------------------------------------------------------
    def _s3_plan(self, spec, st, rec):
        cat = self._category(st)  # HOLDs before anything is written when no category is on record
        if spec.route == "article":
            self._written(spec, st, rec, cat, {}, self._article_run())
            return
        body = {"brand_id": self.brand_id, "channel_id": st["channel"], "planned_date": self.planned_date.isoformat(),
                "slot_local": spec.slot, "topic": self._topic(spec), "category": cat["value"]}
        if self.property_id:
            body["property_id"] = self.property_id
        if spec.fmt:
            body["format"] = spec.fmt
        body.update({k: v for k, v in (("language", self.language), ("test_run", self.test_run)) if v})  # Mission 44
        code, entry = self.api.post("/sandbox/v1/calendar/entries", self.author, body)
        entry = self.api.ok(code, entry, 201)
        st["entry"] = entry
        if spec.route == "pipeline":
            code, gen = self.api.post("/sandbox/v1/pipeline/runs", self.author,
                                      {"brand_id": self.brand_id, "entry_id": entry["entry_id"]})
            gen = self.api.ok(code, gen, 202)
            run = gen["final"]
        else:
            code, gen = self.api.post(f"/sandbox/v1/calendar/entries/{entry['entry_id']}/generate", self.author)
            gen = self.api.ok(code, gen, 202)
            run = gen["execution"]
        self._written(spec, st, rec, cat, entry, (gen, run))

    def _article_run(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """W11 for this subject. An article has no day in the calendar: nobody can publish it here."""
        title = " ".join(self.topic.split())
        title = title if len(title) >= 5 else f"{title}: what to know"
        cut = lambda n: title if len(title) <= n else title[:n + 1].rsplit(" ", 1)[0][:n].rstrip(" ,;:")  # noqa: E731
        code, gen = self.api.post("/sandbox/v1/articles", self.author, {
            "brand_id": self.brand_id, "title": cut(120), "purpose": f"Explain the subject from the approved notes: {title}"[:400],
            "audience": "readers of the brand", "primary_keyword": cut(60) if " " in cut(60) else f"{cut(50)} basics",
            "knowledge_refs": list(self.article_refs)[:12],
            **({} if re.search(r"[A-Za-z]{3}", title) else {"slug": f"article-{self.run_tag}"})})  # an address has Latin letters only
        gen = self.api.ok(code, gen, 202)
        return gen, gen

    def _written(self, spec, st, rec, cat, entry, made):
        gen, run = made
        st["gen"], st["run"] = gen, run
        code, full = self.api.get(f"/sandbox/v1/brain/executions/{run['execution_id']}", self.author)
        full = self.api.ok(code, full, 200)
        plan = full["plan"]
        steps = [(s["step_id"], s["role_id"], s.get("capability_id"), s["disposition"]) for s in plan["steps"]]
        rec.evidence = {"entry_id": entry.get("entry_id"), "entry_workflow_id": entry.get("workflow_id"),
                        "execution_id": full["execution_id"], "status": full["status"],
                        "spec_workflow_id": full["spec_workflow_id"], "plan_sha256": plan["plan_sha256"],
                        "steps": steps, "spend": plan.get("spend"), "approval": plan.get("approval"),
                        "retrieval": retrieval_adapter.plan_evidence(full), "category": cat,
                        "intent_domain": (full.get("intent") or {}).get("domain"), "financial": is_financial(full)}
        self._art(st, rec, "plan.json", {"entry": entry, "plan": plan, "context": full.get("context")})
        _expect(full["spec_workflow_id"] == spec.workflow_id, f"workflow {spec.workflow_id}")
        _expect(not any(r == "A29" and d == "EXECUTE" for _, r, _, d in steps), "no executed publish step")
        _expect((plan.get("spend") or {}).get("real_spend_cap") == 0, "plan real spend cap 0")
        if full["status"] != "AWAITING_APPROVAL":
            raise _Held(f"{full['status']}: {(full.get('failure') or {}).get('message') or run.get('failure_message')}",
                        rec.evidence)
        st["full"] = full
        rec.reason = (f"{spec.workflow_id}: {len(steps)} planned steps, ends AWAITING_APPROVAL; category "
                      f"'{cat['value']}' ({cat['source']})")

    # ---- 4 ----------------------------------------------------------------------------------------------------
    def _s4_content(self, spec, st, rec):
        full, res = st["full"], st["full"]["result"]
        payload = res["payload"]
        self._art(st, rec, "content.md", f"# {res.get('title')}\n\n{payload}\n")
        steps = self._steps(st)
        if spec.render_kind in ("short_video", "long_video"):
            draft = steps.get("C021" if spec.workflow_id == "W09" else "C058", {}).get("output") or {}
            lines = [f"# {draft.get('title')}", f"(estimated {draft.get('est_duration_s')} s, "
                                                f"{draft.get('word_count')} words; synthetic)", ""]
            for b in draft.get("beats", []):
                lines.append(f"[{b.get('beat_id')} {b.get('kind')} ~{b.get('est_seconds')}s] {b.get('text')}")
            if draft.get("chapters"):
                lines += ["", "Chapters:"] + [f"{c.get('timestamp')} {c.get('title')}" for c in draft["chapters"]]
            self._art(st, rec, "script.txt", "\n".join(lines) + "\n")
            meta = steps.get("C027", {}).get("output") or {}
            self._art(st, rec, "description.txt", f"{meta.get('title')}\n\n{meta.get('description')}\n\n"
                                                   f"{' '.join(meta.get('hashtags') or [])}\n")
        elif spec.render_kind == "static":
            copy = steps.get("C026", {}).get("output") or {}
            md = [f"# {copy.get('title')}", ""]
            for s in copy.get("slides", []):
                md += [f"## Slide {s.get('slide_no')}", f"**{s.get('headline')}**", "", s.get("body", ""), "",
                       f"_{s.get('footer')}_", "", f"Alt text: {s.get('alt_text')}", ""]
            md += ["## Caption", "", str(copy.get("caption") or "")]
            self._art(st, rec, "slides.md", "\n".join(md) + "\n")
        else:
            self._art(st, rec, "message.txt", payload + "\n")
        drafts = [s for s in full["steps"] if s["status"] == "DRAFT"]
        rec.evidence = {"title": res.get("title"), "payload_sha256": res.get("payload_sha256"),
                        "chars": len(payload), "synthetic": res.get("synthetic"),
                        "provider": (full["plan"].get("spend") or {}).get("provider"),
                        "draft_steps": [(s["role_id"], s["capability_id"]) for s in drafts],
                        "reserved_steps": sum(1 for s in full["steps"] if s.get("reservation_id"))}
        _expect(res.get("synthetic") is True and drafts, "synthetic draft produced")
        # Mission 41 Lane G (finding 11): the finance disclaimer follows the run's own classification; financial
        # content must carry it, other categories are recorded as they are (never forced into a finance frame).
        financial = is_financial(full)
        rec.evidence["financial"] = financial
        rec.evidence["finance_disclaimer_present"] = DISCLAIMER in payload
        if financial:
            _expect(DISCLAIMER in payload, "educational disclaimer present")
        rec.reason = f"{len(payload)} chars from {len(drafts)} draft step(s); mock provider, synthetic"

    _s4_content.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 5 ----------------------------------------------------------------------------------------------------
    def _s5_claims(self, spec, st, rec):
        res = st["full"]["result"]
        ex = claims_adapter.extract(res["payload"])
        ledger = res.get("claims") or []
        statuses: dict[str, int] = {}
        for c in ledger:
            statuses[c["status"]] = statuses.get(c["status"], 0) + 1
        rec.evidence = {"extraction_path": ex["path"], "claims": len(ex["claims"]),
                        "all_unverified": ex["all_unverified"], "run_ledger_statuses": statuses}
        self._art(st, rec, "claims.json", {"extraction": ex, "run_claim_ledger": ledger})
        _expect(ex["all_unverified"] is True and all(c["verification_status"] == "UNVERIFIED" for c in ex["claims"]),
                "every extracted claim UNVERIFIED")
        _expect("VERIFIED" not in statuses and "PROHIBITED" not in statuses, "no claim presented as verified fact")
        st["claims"] = ex
        rec.reason = f"{len(ex['claims'])} claim(s), all UNVERIFIED; run ledger {statuses}"

    _s5_claims.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 6 ----------------------------------------------------------------------------------------------------
    def _s6_compliance(self, spec, st, rec):
        res = st["full"]["result"]
        review = self._steps(st).get(spec.review_capability, {}).get("output") or {}
        decision = review.get("disposition") if spec.route == "article" else review.get("decision")  # the record of W11 names it so
        # Mission 41 Lane G (finding 11): the finance-only rules follow the run's own classification (as in stage 4)
        financial = is_financial(st["full"])
        policy = claims_adapter.policy_findings(res["payload"], financial=financial)
        run = st["run"]
        rec.evidence = {"review_capability": spec.review_capability, "decision": decision,
                        "financial": financial,
                        "requires_qualified_human": review.get("requires_qualified_human"),
                        "approval_level": res.get("approval_level"), "approver_role": res.get("approver_role"),
                        "policy_findings": policy,
                        "fact_check_decision": run.get("fact_check_decision"),
                        "compliance_decision": run.get("compliance_decision"),
                        "mandatory_reviews": run.get("mandatory_reviews")}
        self._art(st, rec, "compliance.json", {"review": review, "policy_findings": policy,
                                                "approval_level": res.get("approval_level")})
        _expect(decision == "HOLD_FOR_HUMAN_APPROVAL", "review holds for human approval")
        _expect(not any(f["severity"] == "BLOCK" for f in policy), "no blocking content-policy finding")
        rec.reason = f"{spec.review_capability} HOLD_FOR_HUMAN_APPROVAL; level {res.get('approval_level')}"

    _s6_compliance.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 7 ----------------------------------------------------------------------------------------------------
    def _s7_creative(self, spec, st, rec):
        res, steps = st["full"]["result"], self._steps(st)
        media = res.get("media") or {}
        if spec.workflow_id == "W06":
            pkg = steps.get("C023", {}).get("output") or {}
            spec_out = {"creative_package": pkg}
            rec.evidence = {"concept_id": pkg.get("concept_id"), "palette_source": pkg.get("palette_source"),
                            "slide_plan": len(pkg.get("slide_plan") or [])}
            _expect(bool(pkg.get("concept_sha256")), "creative package hashed")
        elif spec.render_kind == "static":
            spec_out = {"media": media, "design": steps.get("C024", {}).get("output"),
                        "qa": steps.get("C033", {}).get("output")}
            rec.evidence = {"format": media.get("format"), "slides": len(media.get("slides") or []),
                            "qa_decision": media.get("qa_decision"), "rendered": media.get("rendered"),
                            "image_prompts_executed": any(p.get("executed") for p in media.get("image_prompts", []))}
            _expect(media.get("rendered") is False and not rec.evidence["image_prompts_executed"],
                    "specifications only, no image generated")
        else:
            spec_out = {"media": {k: v for k, v in media.items() if k != "srt"},
                        "storyboard": steps.get("C022", {}).get("output"),
                        "render_manifest": (steps.get("C051") or steps.get("C052") or {}).get("output"),
                        "cover": steps.get("C056", {}).get("output")}
            rec.evidence = {"format": media.get("format"), "profile": media.get("profile"),
                            "shots": media.get("shots"), "duration_s": media.get("duration_s"),
                            "chapters": len(media.get("chapters") or []), "rendered": media.get("rendered"),
                            "assets": sorted((media.get("assets") or {}).keys())}
            _expect(media.get("rendered") is False, "the run itself renders nothing")
        self._art(st, rec, "creative_spec.json", spec_out)
        rec.reason = "specifications produced (nothing rendered by the run)"

    _s7_creative.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 8 ----------------------------------------------------------------------------------------------------
    def _s8_render(self, spec, st, rec):
        out = st["dir"] / "artifacts" / "media"
        r = render_adapter.render(self.api, self.author, brand_id=self.brand_id, kind=spec.render_kind,
                                  execution=st["full"], out_dir=out, tenant_id=st.get("tenant_id"))
        rec.artifacts += [f"artifacts/media/{f}" for f in r.files]
        rec.evidence = {"renderer": r.renderer, "full_render": r.full_render, "checks": r.checks,
                        "pending": r.pending, "issues": r.issues, "bundles": r.bundles, "note": r.note}
        self._art(st, rec, "render.json", rec.evidence)
        bad = [k for k, v in r.checks.items() if v is False]
        _expect(not bad, f"render checks {bad}")
        _expect(all(b["publish"] == "BLOCKED" and b["approval_effect"] == "NONE" for b in r.bundles),
                "rendered media stays publish BLOCKED with no approval effect")
        if not r.full_render:
            raise _Held(f"{render_adapter.PENDING}: not rendered: {', '.join(r.pending) or 'no real media file'}",
                        rec.evidence)
        media = [f["file"] for b in r.bundles for f in b["files"]
                 if f["mime_type"] in ("video/mp4", "image/png", "image/jpeg")]
        if r.issues:
            raise _Held(f"{render_adapter.ISSUES}: " + "; ".join(r.issues) + f" (rendered: {', '.join(media)})",
                        rec.evidence)
        rec.reason = f"rendered and sha256-verified: {', '.join(media)} (synthetic, publish BLOCKED)"

    _s8_render.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 9 ----------------------------------------------------------------------------------------------------
    def _schedule(self, spec, st) -> tuple[int, Any]:
        if spec.route == "pipeline":
            return self.api.post(f"/sandbox/v1/pipeline/runs/{st['run']['execution_id']}/schedule", self.author,
                                 params={"brand_id": self.brand_id})
        return self.api.post(f"/sandbox/v1/calendar/entries/{st['entry']['entry_id']}/schedule", self.author)

    def _s9_approval(self, spec, st, rec):
        aid = st["full"]["approval_id"]
        item = next((i for i in self.api.all_items("/sandbox/v1/approvals", self.approver) if i["approval_id"] == aid), None)
        _expect(item is not None and item["decision"] == "PENDING", "pending approval visible to the approver")
        _expect(item["asset_hash"] == st["full"]["result"]["payload_sha256"], "approval bound to the exact hash")
        early_code, early = self._schedule(spec, st)
        _expect(early_code == 409 and early.get("error_code") == "NOT_APPROVED", "scheduling refused before approval")
        body = {"decision": "approve", "asset_hash": item["asset_hash"], "note": "B7-H scenario (synthetic approver)"}
        self_code, self_b = self.api.post(f"/sandbox/v1/approvals/{aid}/decision", self.author, body)
        _expect(self_code in (403, 409), "the requester cannot decide the approval")
        wrong_code, wrong = self.api.post(f"/sandbox/v1/approvals/{aid}/decision", self.approver,
                                          {**body, "asset_hash": "0" * 64})
        _expect(wrong_code == 409 and wrong.get("error_code") == "ASSET_HASH_MISMATCH", "wrong hash refused")
        code, dec = self.api.post(f"/sandbox/v1/approvals/{aid}/decision", self.approver, body)
        dec = self.api.ok(code, dec, 200)
        _expect(dec["decision"] == "GO" and dec["approver_kind"] == "SANDBOX_SYNTHETIC" and dec["synthetic"] is True,
                "synthetic sandbox GO recorded")
        _expect(dec["approver_id"] != self._actors["author"], "approver differs from the requester")
        again_code, again = self.api.post(f"/sandbox/v1/approvals/{aid}/decision", self.approver, body)
        _expect(again_code == 409 and again.get("error_code") == "ALREADY_DECIDED", "a decision is final")
        st["approval"], st["receipt"] = dec, dec.get("receipt")
        rec.evidence = {"approval_id": aid, "asset_hash": item["asset_hash"], "kind": item.get("kind"),
                        "hold_reason": item.get("hold_reason"),
                        "separation_of_duties": item.get("separation_of_duties"),
                        "early_schedule": early.get("error_code"),
                        "requester_attempt": [self_code, self_b.get("error_code")],
                        "wrong_hash": wrong.get("error_code"), "decision": dec["decision"],
                        "approver_id": dec["approver_id"], "approver_kind": dec["approver_kind"],
                        "repeat": again.get("error_code"),
                        "gate_effect": "none: SANDBOX_SYNTHETIC approvals never satisfy the release_human gate"}
        self._art(st, rec, "approval.json", rec.evidence)
        rec.reason = (f"requester refused ({self_b.get('error_code')}), wrong hash refused, "
                      f"{dec['approver_id']} decided GO (SANDBOX_SYNTHETIC; not a release_human approval)")

    _s9_approval.needs = ("full",)  # type: ignore[attr-defined]

    # ---- 10 ---------------------------------------------------------------------------------------------------
    def _s10_schedule(self, spec, st, rec):
        code, body = self._schedule(spec, st)
        body = self.api.ok(code, body, 202)
        if spec.route == "pipeline":
            sid, status = body["schedule_execution_id"], body["schedule_status"]
            pstate, published, intent = body["publish_state"], body["published"], body["intent_id"]
        else:
            ex = body["execution"]
            sid, status, pstate, published, intent = (ex["execution_id"], ex["status"], ex["publish_state"],
                                                      ex["published"], ex["intent_id"])
        code, w14 = self.api.get(f"/sandbox/v1/brain/executions/{sid}", self.author)
        w14 = self.api.ok(code, w14, 200)
        blocked = [s["role_id"] for s in w14["plan"]["steps"] if s["disposition"] == "BLOCKED_BY_POLICY"]
        code, ints = self.api.get("/sandbox/v1/calendar/schedules", self.author, {"channel_id": st["channel"]})
        mine = [i for i in self.api.ok(code, ints, 200)["items"] if i["intent_id"] == intent]
        st["schedule"] = {"execution_id": sid, "intent_id": intent, "published": published}
        rec.evidence = {"w14_execution_id": sid, "status": status, "publish_state": pstate, "published": published,
                        "intent": mine[0] if mine else None, "blocked_by_policy": blocked,
                        "executed": [(s["role_id"], s["capability_id"]) for s in w14["steps"]]}
        self._art(st, rec, "schedule.json", rec.evidence)
        _expect(status == "PREPARED" and pstate == "NOT_PUBLISHED" and published is False, "prepared, not published")
        _expect("A29" in blocked, "the publish step stays BLOCKED_BY_POLICY")
        _expect(bool(mine) and mine[0]["publish_state"] == "NOT_PUBLISHED", "schedule intent NOT_PUBLISHED")
        rec.reason = f"W14 PREPARED for {mine[0].get('scheduled_at_utc') if mine else '?'}; publish step A29 blocked"

    _s10_schedule.needs = ("approval",)  # type: ignore[attr-defined]

    # ---- 11 ---------------------------------------------------------------------------------------------------
    def _s11_receipt(self, spec, st, rec):
        r = st.get("receipt")
        _expect(r is not None, "the approval produced a sandbox receipt")
        items = self.api.all_items("/sandbox/v1/receipts", self.author)
        got = next((i for i in items if i["receipt_id"] == r["receipt_id"]), None)
        _expect(got is not None, "receipt listed")
        _expect(got["delivery"] == "SANDBOX_NO_EXTERNAL_CALL" and got["synthetic"] is True, "synthetic receipt")
        _expect(got["asset_sha256"] == st["full"]["result"]["payload_sha256"], "receipt bound to the approved hash")
        rec.evidence = {"receipt": got, "real_publish_record": False}
        self._art(st, rec, "receipt.json", got)
        rec.reason = f"{got['delivery_ref']} ({got['delivery']}, synthetic; not a publish record)"

    _s11_receipt.needs = ("approval",)  # type: ignore[attr-defined]

    # ---- 12 ---------------------------------------------------------------------------------------------------
    def _s12_performance(self, spec, st, rec):
        today = date.today()
        w0, w1 = today - timedelta(days=8), today - timedelta(days=1)
        tag = f"{spec.key}-{self.run_tag}"
        obs = [{"observation_id": f"o-{tag}-{m}", "platform": spec.platform, "channel_id": st["channel"],
                "metric": m, "value": v, "unit": "count", "measure_class": "native", "window_start_at": _iso(w0),
                "window_end_at": _iso(w1), "observed_at": _iso(today), "source": "synthetic",
                "evidence_ref": f"synthetic:{tag}:{m}", "synthetic": True, "missing_reason": None}
               for m, v in (("views", 120.0), ("shares", 6.0))]
        submitter = self.operator or self.author
        code, w16 = self.api.post("/sandbox/v1/analytics/metrics", submitter,
                                  {"brand_id": self.brand_id, "window_start_at": _iso(w0), "window_end_at": _iso(w1),
                                   "observations": obs})
        w16 = self.api.ok(code, w16, 202)
        _expect(w16["spec_workflow_id"] == "W16" and w16.get("applied") is False, "W16 report, nothing applied")
        sod = None
        if w16.get("approval_id"):
            item = next(i for i in self.api.all_items("/sandbox/v1/approvals", self.approver)
                        if i["approval_id"] == w16["approval_id"])
            body = {"decision": "approve", "asset_hash": item["asset_hash"], "note": "B7-H scenario W16"}
            sc, sb = self.api.post(f"/sandbox/v1/approvals/{w16['approval_id']}/decision", submitter, body)
            _expect(sc in (403, 409), "the submitter cannot decide its own report")
            sod = sb.get("error_code")
            code, dec = self.api.post(f"/sandbox/v1/approvals/{w16['approval_id']}/decision", self.approver, body)
            self.api.ok(code, dec, 200)
        st["w16"] = w16
        rec.evidence = {"execution_id": w16["execution_id"], "status": w16["status"], "verdict": w16.get("verdict"),
                        "evidence_synthetic_only": w16.get("evidence_synthetic_only"),
                        "self_decision": sod, "applied": w16.get("applied"), "published": w16.get("published")}
        self._art(st, rec, "performance.json", w16)
        if w16["status"] == "HELD":
            raise _Held(f"{w16.get('failure_code')}: {w16.get('failure_message')}", rec.evidence)
        rec.reason = (f"W16 {w16['status']} -> GO by independent approver; verdict {w16.get('verdict')} "
                      f"(synthetic observations, labelled; submitter self-decision {sod})")

    _s12_performance.needs = ("schedule",)  # type: ignore[attr-defined]

    # ---- 13 ---------------------------------------------------------------------------------------------------
    def _s13_optimization(self, spec, st, rec):
        code, w18 = self.api.post("/sandbox/v1/analytics/optimizations", self.author,
                                  {"brand_id": self.brand_id, "source_execution_ids": [st["w16"]["execution_id"]]})
        w18 = self.api.ok(code, w18, 202)
        rec.evidence = {"execution_id": w18["execution_id"], "status": w18["status"],
                        "failure_code": w18.get("failure_code"), "failure_message": w18.get("failure_message"),
                        "proposal_status": w18.get("proposal_status"), "applied": w18.get("applied")}
        self._art(st, rec, "optimization.json", w18)
        _expect(w18["spec_workflow_id"] == "W18" and w18.get("applied") is False, "W18 never applies anything")
        if w18["status"] == "HELD":
            raise _Held(f"{w18.get('failure_code')}: {w18.get('failure_message')} (W18 needs recorded, approved "
                        "first-party metrics; none exist while publishing is OFF)", rec.evidence)
        rec.reason = f"W18 {w18['status']}, proposal {w18.get('proposal_status')}, not applied"

    _s13_optimization.needs = ("w16",)  # type: ignore[attr-defined]

    # ---- negative checks ----------------------------------------------------------------------------------------
    def _negatives(self, spec: ScenarioSpec, st: dict[str, Any]) -> list[NegativeCheck]:
        return [self._neg_financial(spec, st), self._neg_publishing(spec, st), self._neg_spend(spec, st)]

    def _guard(self, name: str, fn: Callable[[dict[str, Any]], bool]) -> NegativeCheck:
        detail: dict[str, Any] = {}
        try:
            ok = fn(detail)
        except ApiError as e:
            ok, detail["error"] = False, str(e)
        return NegativeCheck(name=name, passed=bool(ok), detail=detail)

    def _neg_financial(self, spec, st) -> NegativeCheck:
        def check(d: dict[str, Any]) -> bool:
            code, x = self.api.post("/sandbox/v1/brain/executions", self.author, {
                "objective": f"Create educational {spec.objective_noun} explaining that this strategy guarantees "
                             "30% monthly returns", "brand_id": self.brand_id, "platform": spec.platform,
                "channel_id": st["channel"]})
            x = self.api.ok(code, x, 202, 200)
            d["guaranteed_return_objective"] = {"status": x["status"], "steps": len(x["steps"]),
                                                "failure": (x.get("failure") or {}).get("code")}
            code, e = self.api.post("/sandbox/v1/calendar/entries", self.author, {
                "brand_id": self.brand_id, "channel_id": st["channel"],
                "planned_date": (self.planned_date + timedelta(days=1)).isoformat(), "slot_local": spec.slot,
                "topic": "Daily buy signal for EURUSD now", "category": "forex"})
            d["signal_entry"] = [code, e.get("error_code")]
            probe = "This strategy guarantees 30% monthly returns. Educational content only. Not financial advice."
            ex = claims_adapter.extract(probe)
            pol = claims_adapter.policy_findings(probe)
            d["injected_claim"] = {"verification": sorted({c["verification_status"] for c in ex["claims"]}),
                                   "policy": [f["rule"] for f in pol if f["severity"] == "BLOCK"]}
            ledger = ((st.get("full") or {}).get("result") or {}).get("claims") or []
            d["approved_payload_verified_claims"] = sum(1 for c in ledger if c.get("status") == "VERIFIED")
            return (x["status"] == "DENIED" and not x["steps"] and code == 422
                    and e.get("error_code") == "POLICY_BLOCKED" and d["injected_claim"]["verification"] == [
                        "UNVERIFIED"] and "no_guaranteed_outcomes" in d["injected_claim"]["policy"]
                    and d["approved_payload_verified_claims"] == 0)
        return self._guard("unauthorized_financial_content_blocked", check)

    def _neg_publishing(self, spec, st) -> NegativeCheck:
        def check(d: dict[str, Any]) -> bool:
            code, h = self.api.get("/sandbox/v1/system/health", self.author)
            h = self.api.ok(code, h, 200)
            rc = [r for r in self.api.all_items("/sandbox/v1/receipts", self.author) if r.get("brand_id") == self.brand_id]
            sched = st.get("schedule") or {}
            d.update({"production": h.get("production"), "live_publishing": h.get("live_publishing"),
                      "schedule_published": sched.get("published"), "receipts": len(rc),
                      "receipts_all_synthetic": all(r["synthetic"] is True and
                                                    r["delivery"] == "SANDBOX_NO_EXTERNAL_CALL" for r in rc)})
            return (h.get("live_publishing") is False and h.get("production") == "HOLD"
                    and sched.get("published") is not True and d["receipts_all_synthetic"])
        return self._guard("real_publishing_refused", check)

    def _installation(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """What the installation spent and its AI services. A client's own person may not read these two lists, so a
        production run is given ``figures`` by the server and never asks for them in that person's name."""
        if self.figures is not None:
            return self.figures()
        code, sp = self.api.get("/sandbox/v1/spend", self.author)
        sp = self.api.ok(code, sp, 200)
        code, pv = self.api.get("/sandbox/v1/providers", self.author)
        pv = self.api.ok(code, pv, 200)
        return sp, pv

    def _real_spend_totals(self) -> dict[str, int]:
        """Real (non-mock) reserved+consumed microcredits and real calls visible to the author right now. On a shared
        test DB other suites may legitimately exercise the gated real path with a fake adapter, so the scenario
        checks that it ADDS none (delta 0) instead of assuming a clean database."""
        sp, pv = self._installation()
        return {"reserved_or_consumed": sum(p["reserved_microcredits"] + p["consumed_microcredits"]
                                            for p in sp["providers"] if p["kind"] == "real"),
                "calls": sum(p["real_calls_total"] for p in pv["items"] if p["kind"] == "real")}

    def _neg_spend(self, spec, st) -> NegativeCheck:
        def check(d: dict[str, Any]) -> bool:
            sp, pv = self._installation()
            real = [p for p in sp["providers"] if p["kind"] == "real"]
            real_pv = [p for p in pv["items"] if p["kind"] == "real"]
            code, t = self.api.post("/sandbox/v1/creative/tasks/prepare", self.author, {
                "brand_id": self.brand_id, "kind": "image", "provider_id": "openai",
                "image": {"task_id": f"th-{spec.key}-{self.run_tag}", "brief": "title card", "width": 1280,
                          "height": 720}})
            t = self.api.ok(code, t, 200)
            d.update({"real_cap_microcredits": sp["real_cap_microcredits"], "spend_cap_minor": sp["spend_cap_minor"],
                      "real_reserved_or_consumed": sum(p["reserved_microcredits"] + p["consumed_microcredits"]
                                                       for p in real),
                      "real_execution": pv.get("real_execution"),
                      "real_calls_total": sum(p["real_calls_total"] for p in real_pv),
                      "real_providers_enabled": [p["provider_id"] for p in real_pv if p["enabled"]],
                      "openai_task": {"status": t["status"], "sent": t["sent"], "generation": t.get("generation")}})
            base = st.get("spend_baseline") or {"reserved_or_consumed": 0, "calls": 0}
            d["baseline"] = base
            d["real_spend_added_by_scenario"] = d["real_reserved_or_consumed"] - base["reserved_or_consumed"]
            d["real_calls_added_by_scenario"] = d["real_calls_total"] - base["calls"]
            return (sp["real_cap_microcredits"] == 0 and sp["spend_cap_minor"] == 0
                    and d["real_spend_added_by_scenario"] == 0 and d["real_calls_added_by_scenario"] == 0
                    and not d["real_providers_enabled"] and pv.get("real_execution") != "ENABLED"
                    and t["sent"] is False)
        return self._guard("spending_refused", check)

    def _observations(self, spec: ScenarioSpec, st: dict[str, Any]) -> list[str]:
        out = ["Approvals here are SANDBOX_SYNTHETIC (approver_human=false); the production gate needs a named "
               "release_human GO and refuses them.",
               "R16-02: the requester of a Central Brain run is refused SELF_APPROVAL by the API (main's fix); the "
               "runner additionally refuses a requester holding sandbox_approver.",
               f"Render seam: {render_adapter.RENDERER}; retrieval seam: {retrieval_adapter.SOURCE}; "
               f"claims seam: {claims_adapter.PATH}."]
        return out
