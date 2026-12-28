"""Mission 41 Lane C (operator-approved beyond RC4, OP-16): bounded, component-first repair.

Pure unit tests over a real structured brief and a recorded production shape; the render and the evaluation are
fakes, so the planning and the per-item limits (attempts, reserved units, HELD) are tested without a renderer.
"""

from __future__ import annotations

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import repair as rp
from brain_nexus.media.creative.layouts import LAYOUT_VERSION

T, BR = "tenant-a", "brand-a1"
LAYERS = ("background", "artwork", "chart", "surface", "typography")


def _brief(fmt: str = "carousel", topic: str = "SIP compounding basics", platform: str = "whatsapp", **kw):
    req = B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed="repair").briefs[0]


def _production(brief, scale: int = 1, tag: str = "0") -> dict:
    aspect = brief.visual.aspects[0]
    pages = [{"page_id": f"{u.unit_id}_{aspect.replace(':', 'x')}", "unit_id": u.unit_id,
              "layers": {name: f"{tag}{i}{name[:2]}".ljust(64, "a") for name in LAYERS}}
             for i, u in enumerate(brief.units)]
    return {"brief_sha256": brief.brief_sha256, "layout_version": LAYOUT_VERSION, "scale": scale, "aspects": [aspect], "pages": pages,
            "manifest_sha256": f"m{tag}".ljust(64, "0"), "primary_sha256": f"p{tag}".ljust(64, "0")}


def _video_production(brief, gain: float = -12.0) -> dict:
    return {"brief_sha256": brief.brief_sha256, "layout_version": LAYOUT_VERSION, "scale": 1, "aspects": list(brief.visual.aspects[:1]),
            "manifest_sha256": "v".ljust(64, "0"), "primary_sha256": "w".ljust(64, "0"),
            "video": {"duration_ms": 30000, "audio": {"music_gain_db": gain},
                      "scenes": [{"scene_id": f"s{i:02d}", "unit_id": u.unit_id} for i, u in enumerate(brief.units)]}}


def _check(cid, criterion="visual_design", severity="major", component="typography", target="", passed=False,
           repairable=True):
    return qc.Check(check_id=cid, criterion=criterion, passed=passed, severity=severity, component=component,
                    target=target, detail="test", repairable=repairable and not passed)


def _report(brief, checks, verdict="REPAIR_REQUIRED", attempt=0, manifest="m0") -> qc.QcReport:
    rep = qc.QcReport(report_id=f"qc-{attempt:016x}", tenant_id=T, brand_id=BR, brief_id=brief.brief_id,
                      brief_sha256=brief.brief_sha256, batch_id=brief.batch_id, format_key=brief.format_key,
                      production_manifest_sha256=manifest.ljust(64, "0"), primary_sha256="p".ljust(64, "0"),
                      attempt=attempt, criteria=(), checks=tuple(checks), score=80.0, mandatory_holds=(),
                      verdict=verdict, reasons=("test",),
                      repairable=tuple(c.check_id for c in checks if not c.passed and c.repairable),
                      advisory=qc.Advisory(kind="not_run", provider_id="none", synthetic=True))
    return rep.model_copy(update={"report_sha256": qc.report_digest(rep)})


def test_a_typography_failure_rerenders_only_that_pages_type_layers():
    br = _brief()
    prod = _production(br)
    pid = prod["pages"][1]["page_id"]
    p = rp.plan(br, prod, _report(br, [_check(f"V-FIT:{pid}", target=pid)]), attempt=1, history=[])
    assert p is not None and p.strategy == "component" and p.cost_units == 1
    assert [a.component for a in p.actions] == ["typography"] and p.actions[0].targets == (pid,)
    only = p.render["only_layers"]
    assert only[pid] == ["artwork", "chart", "surface", "typography"]  # the picture band is sized from the type
    assert all(v == [] for k, v in only.items() if k != pid)  # every other page reuses every stored layer
    assert p.render["reuse"] == {pg["page_id"]: pg["layers"] for pg in prod["pages"]}
    unit = pid.split("_")[0]
    assert p.render["overrides"] == {unit: {"type_scale": rp.COMPACT[br.visual.design.type_scale]}}


def test_chart_and_artwork_failures_are_single_layer_repairs():
    br = _brief("financial_infographic", "Why a SIP rewards starting early")
    prod = _production(br)
    pid = prod["pages"][0]["page_id"]
    p = rp.plan(br, prod, _report(br, [_check("O-VISUAL", "originality", component="artwork", target=pid),
                                       _check(f"F-LAYOUT:{pid}", component="chart", target=pid)]),
                attempt=2, history=[])
    assert p.strategy == "component" and {a.component for a in p.actions} == {"chart", "artwork"}
    assert p.render["only_layers"][pid] == ["artwork", "chart"]
    assert p.render["overrides"][pid.split("_")[0]]["art_seed"] == 2


def test_render_level_failures_and_retried_checks_regenerate_in_full():
    br = _brief()
    prod = _production(br, scale=4)
    p = rp.plan(br, prod, _report(br, [_check("T-SCALE", "technical_platform", component="render")]), attempt=1,
                history=[])
    assert p.strategy == "full_regeneration" and p.render["scale"] == 1 and "reuse" not in p.render
    pid = prod["pages"][0]["page_id"]
    tried = [{"actions": [{"checks": [f"V-FIT:{pid}"]}]}]
    again = rp.plan(br, prod, _report(br, [_check(f"V-FIT:{pid}", target=pid)]), attempt=2, history=tried)
    assert again.strategy == "full_regeneration"  # its component repair did not fix it


def test_video_audio_and_caption_repairs_remix_the_stored_scenes():
    br = _brief("faceless_short", "Fund costs and expense ratio", "youtube")
    prod = _video_production(br, gain=-12.0)
    checks = [_check("T-LOUDNESS", "technical_platform", component="audio"),
              _check("S-CAPTIONS", "readability_storytelling", component="subtitle")]
    p = rp.plan(br, prod, _report(br, checks), attempt=1, history=[])
    assert p.strategy == "component" and p.cost_units == 4
    vr = p.render["video_repair"]
    assert vr == {"components": ["audio", "subtitle"], "prior_manifest_sha256": prod["manifest_sha256"],
                  "music_gain_db": -15.0, "min_cue_ms": 1200}
    full = rp.plan(br, prod, _report(br, [_check("V-FIT:s01", target="s01")]), attempt=1, history=[])
    assert full.strategy == "full_regeneration"  # a scene's typography is baked into its clip


def test_nothing_repairable_plans_nothing():
    br = _brief()
    assert rp.plan(br, _production(br), _report(br, [_check("P-PRESENTER", repairable=False)]), attempt=1,
                   history=[]) is None


class _Loop:
    """Fake render + evaluate: the item passes QC at attempt ``pass_at`` (never when None)."""

    def __init__(self, br, pass_at: int | None):
        self.br, self.pass_at, self.renders, self.recorded = br, pass_at, [], []

    def render(self, kw: dict, attempt: int) -> dict:
        self.renders.append((attempt, kw))
        return _production(self.br, scale=int(kw.get("scale") or 1), tag=str(attempt))

    def evaluate(self, prod: dict, attempt: int) -> qc.QcReport:
        ok = self.pass_at is not None and attempt >= self.pass_at
        pid = prod["pages"][0]["page_id"]
        checks = [_check(f"V-FIT:{pid}", target=pid, passed=ok)]
        return _report(self.br, checks, "QC_PASSED_PENDING_HUMAN_REVIEW" if ok else "REPAIR_REQUIRED", attempt,
                       manifest=prod["manifest_sha256"][:8])

    def on_attempt(self, entry: dict, prod: dict, rep: qc.QcReport) -> None:
        self.recorded.append((entry["attempt"], rep.report_id, prod["manifest_sha256"]))


def _start(br):
    prod = _production(br)
    pid = prod["pages"][0]["page_id"]
    return prod, _report(br, [_check(f"V-FIT:{pid}", target=pid)])


def test_repair_stops_when_qc_passes_and_records_every_attempt():
    br = _brief()
    prod, rep = _start(br)
    loop = _Loop(br, pass_at=2)
    out = rp.run(br, prod, rep, render=loop.render, evaluate=loop.evaluate, on_attempt=loop.on_attempt)
    assert out.final.verdict == "QC_PASSED_PENDING_HUMAN_REVIEW" and out.final.human_acceptance == "NOT_ACCEPTED"
    assert [h["attempt"] for h in out.history] == [1, 2] and out.attempts_used == 2
    assert out.history[0]["strategy"] == "component" and out.history[1]["strategy"] == "full_regeneration"
    assert out.reserved_units == sum(h["cost_units"] for h in out.history)
    assert [r[0] for r in loop.recorded] == [1, 2] and loop.recorded[1][1] == out.final.report_id


def test_quality_that_stays_unacceptable_is_held_after_the_attempt_limit():
    br = _brief()
    prod, rep = _start(br)
    loop = _Loop(br, pass_at=None)
    out = rp.run(br, prod, rep, render=loop.render, evaluate=loop.evaluate, budget_units=1000)
    assert len(loop.renders) == rp.MAX_ATTEMPTS == out.attempts_used
    assert out.final.verdict == "HELD" and out.final.reasons[-1].startswith("REPAIR_ATTEMPTS_EXHAUSTED")
    assert out.final.report_id not in {r.report_id for r in out.reports}  # the hold is its own record


def test_an_attempt_that_would_exceed_the_items_budget_is_refused_before_it_renders():
    br = _brief()
    prod, rep = _start(br)
    loop = _Loop(br, pass_at=None)
    out = rp.run(br, prod, rep, render=loop.render, evaluate=loop.evaluate, budget_units=3, prior_units=2,
                 prior_attempts=1)
    # attempt 2 (component, 1 unit) fits 2+1 <= 3; attempt 3 (full regeneration) would not
    assert [a for a, _kw in loop.renders] == [2]
    assert out.final.verdict == "HELD" and out.final.reasons[-1].startswith("REPAIR_BUDGET_EXHAUSTED")
    assert out.history[-1]["refused"] == "REPAIR_BUDGET_EXHAUSTED" and out.prior_units == 2


def test_limits_are_per_item_across_repair_runs():
    br = _brief()
    prod, rep = _start(br)
    loop = _Loop(br, pass_at=1)
    out = rp.run(br, prod, rep, render=loop.render, evaluate=loop.evaluate, prior_attempts=rp.MAX_ATTEMPTS)
    assert loop.renders == [] and out.final.verdict == "HELD"
    assert out.final.reasons[-1].startswith("REPAIR_ATTEMPTS_EXHAUSTED") and out.reserved_units == 0


@pytest.mark.parametrize("verdict", ["HELD", "QC_PASSED_PENDING_HUMAN_REVIEW"])
def test_only_repair_required_is_ever_repaired(verdict):
    br = _brief()
    prod, rep = _start(br)
    rep = rep.model_copy(update={"verdict": verdict})
    loop = _Loop(br, pass_at=1)
    out = rp.run(br, prod, rep, render=loop.render, evaluate=loop.evaluate)
    assert loop.renders == [] and out.final == rep and out.history == ()


def test_a_production_of_an_older_layout_is_rendered_in_full():
    br = _brief()
    prod = {**_production(br), "layout_version": "older"}
    pid = prod["pages"][1]["page_id"]
    p = rp.plan(br, prod, _report(br, [_check(f"V-FIT:{pid}", target=pid)]), attempt=1, history=[])
    assert p is not None and p.strategy == "full_regeneration", "layers of two layout versions never mix"
