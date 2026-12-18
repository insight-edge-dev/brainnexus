"""Central Brain W05 (opportunity scoring + editorial portfolio) skills and planning. No DB, no network."""

from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills_portfolio as sp
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    PortfolioParams,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

TAGS = ("forex", "trading", "risk", "risk-management", "forex-trading")
K = tuple(sp.KnowledgeItem(item_id=f"k{i}", title=t, text=x, tags=TAGS) for i, (t, x) in enumerate((
    ("Risk per trade", "Decide in advance how much of your capital you can lose on a single trade."),
    ("Stop-loss orders", "A stop-loss order closes a position at a pre-set level to limit a loss."),
    ("Position size", "Position size follows from the stop-loss distance and the risk you accept."),
    ("Leverage", "Leverage increases both potential gains and potential losses."),
    ("Trading plan", "A written trading plan and a journal help you review decisions."),
), start=1))
START = "2027-01-04"


class FakeRT:
    def __init__(self, tools):
        self.tools = set(tools)

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)

    def generate(self, prompt):  # W05 handlers never call the provider
        raise AssertionError("no provider use expected")


def _rt(cap):
    return FakeRT(next(i.tools for i in sp.PORTFOLIO_IMPLEMENTATIONS if i.capability_id == cap))


def _disc(**over):
    base = dict(brand_id="b", start_date=START, knowledge=K, audience=(), history=(), planned_topic_keys=(),
                research=())
    base.update(over)
    return sp.discover_opportunities(_rt("C011"), sp.DiscoveryInput(**base))


def _channels(wa=2, yt=1, ppw_wa=7, ppw_yt=3):
    out = [sp.ChannelPlan(channel_id=f"b-whatsapp-{i}", platform="whatsapp", label=f"WA {i}", timezone="Asia/Kolkata",
                          posts_per_week=ppw_wa, slots=("09:00",)) for i in range(1, wa + 1)]
    out += [sp.ChannelPlan(channel_id=f"b-youtube-{i}", platform="youtube", label=f"YT {i}", timezone="Asia/Kolkata",
                           posts_per_week=ppw_yt, slots=("18:00",)) for i in range(1, yt + 1)]
    return tuple(out)


def _portfolio(opps, **over):
    base = dict(opportunities=opps, channels=_channels(), occupied=(), start_date=START, horizon_days=7)
    base.update(over)
    return sp.portfolio_balance(_rt("C016"), sp.PortfolioInput(**base))


def _chain():
    d = _disc().output
    p = _portfolio(d.opportunities).output
    a = sp.brand_alignment(_rt("C017"), sp.AlignInput(brand_id="b", allocations=p.allocations,
                                                     guidelines=("Plain, calm; no promises.",))).output
    dec = sp.decision_record(_rt("O04"), sp.DecisionInput(allocations=p.allocations, aligned=a.aligned,
                                                          excluded=d.excluded, regulated_property=False)).output
    return d, p, a, dec


def test_discovery_scores_and_excludes():
    r = _disc(history=(sp.HistoryItem(title="Leverage", review="approved"),),
              planned_topic_keys=("position size",),
              research=(sp.ResearchNote(input_id="r1", kind="topic_request", text="Send a buy signal for gold today",
                                        source_ref="caller"),))
    o = r.output
    assert r.status is ResultStatus.COMPLETED
    topics = {x.topic for x in o.opportunities}
    assert {"risk per trade", "stop-loss orders", "trading plan"} <= topics
    reasons = {e.topic: e.reason for e in o.excluded}
    assert reasons["leverage"].startswith("duplicate of prior content")
    assert reasons["position size"].startswith("duplicate: already on the calendar")
    assert any("ineligible" in v for v in reasons.values())  # the signal request
    for x in o.opportunities:
        assert x.financial and x.category == "forex" and x.knowledge_item_ids
        assert "not a promised result" in x.hypothesis
        s = x.scores
        assert s.total == round(sum(sp.WEIGHTS[k] * getattr(s, k) for k in sp.WEIGHTS), 4)
    assert [x.scores.total for x in o.opportunities] == sorted((x.scores.total for x in o.opportunities), reverse=True)
    assert any("market research MISSING" in n for n in o.notes) and any("audience context MISSING" in n for n in o.notes)


def test_discovery_research_is_hypothesis_only():
    r = _disc(research=(
        sp.ResearchNote(input_id="old", kind="topic_request", text="What is a stop-loss order", source_ref="c",
                        observed_on="2026-01-01"),
        sp.ResearchNote(input_id="q1", kind="audience_question", text="How do I size a position after a stop-loss?",
                        source_ref="c", observed_on="2026-12-30"),
        sp.ResearchNote(input_id="t1", kind="trend_note", text="Crypto memecoins are trending", source_ref="c"),
    ))
    o = r.output
    reasons = {e.origin: e.reason for e in o.excluded}
    assert "stale" in reasons["research:old"]
    assert reasons["research:t1"].startswith("unsupported hypothesis")  # no approved knowledge: never invented
    q = next(x for x in o.opportunities if x.origin == "research:q1")
    assert q.knowledge_item_ids and q.scores.evidence > 0 and not q.trend_origin
    assert set(o.research_used) == {"q1", "t1"}
    none = _disc(knowledge=())
    assert none.status is ResultStatus.HELD and none.output.opportunities == ()


def test_portfolio_balances_channels_and_formats():
    d = _disc().output
    r = _portfolio(d.opportunities)
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    by_ch = {}
    for a in o.allocations:
        by_ch.setdefault(a.channel_id, []).append(a)
        assert a.format == ("text_post" if a.platform == "whatsapp" else "short_video")
        assert a.stream == "generic_awareness"
    assert len(by_ch["b-youtube-1"]) == 3  # 3 posts/week configured
    for ch, items in by_ch.items():  # no topic repeated on a channel
        assert len({a.topic_key for a in items}) == len(items)
    for a in by_ch["b-youtube-1"]:  # shorts need >= 2 approved points
        assert len(a.knowledge_item_ids) >= 2
    assert "no forced CTA" in o.conversion_stream


def test_portfolio_never_invents_filler():
    d = _disc().output
    r = _portfolio(d.opportunities[:2], channels=_channels(wa=1, yt=0, ppw_wa=7))
    o = r.output
    assert len(o.allocations) == 2
    assert sum(1 for u in o.unfilled if u["slot_id"] != "*") == 5
    assert all("never filled with invented content" in u["reason"] for u in o.unfilled if u["slot_id"] != "*")
    taken = _portfolio(d.opportunities, channels=_channels(wa=1, yt=0, ppw_wa=1),
                       occupied=(f"b-whatsapp-1|{START}|09:00",))
    assert taken.output.allocations == ()  # the only slot is already on the calendar
    assert taken.status is ResultStatus.HELD


def test_alignment_angles_and_missing_guidelines():
    d = _disc().output
    p = _portfolio(d.opportunities).output
    a = sp.brand_alignment(_rt("C017"), sp.AlignInput(brand_id="b", allocations=p.allocations, guidelines=("calm",)))
    assert a.status is ResultStatus.COMPLETED and a.output.cross_brand_learning_used is False
    assert {x.alignment for x in a.output.aligned} == {"ALIGNED"}
    wa = [x.angle for x, al in zip(a.output.aligned, p.allocations) if al.platform == "whatsapp"]
    assert len(set(wa)) > 1  # angles rotate
    u = sp.brand_alignment(_rt("C017"), sp.AlignInput(brand_id="b", allocations=p.allocations, guidelines=()))
    assert {x.alignment for x in u.output.aligned} == {"UNVERIFIED"}
    with pytest.raises(Exception):
        sp.AlignInput(brand_id="b", allocations=p.allocations, guidelines=(), cross_brand_sharing=True)


def test_decision_record_levels_and_digest():
    d, p, a, dec = _chain()
    assert dec.recommendation_only is True and len(dec.decision_sha256) == 64
    assert dec.decision_level == "L4"  # forex topics are high risk -> L4
    assert [r.rank for r in dec.recommendations] == list(range(1, len(p.allocations) + 1))
    assert {r.priority for r in dec.recommendations} <= {1, 2, 3}
    with pytest.raises(ValueError):
        sp.decision_record(_rt("O04"), sp.DecisionInput(allocations=p.allocations, aligned=a.aligned[:-1],
                                                        excluded=(), regulated_property=False))


def test_assign_ids_skips_conflicts():
    d, p, a, dec = _chain()
    first = p.allocations[0]
    r = sp.assign_ids(_rt("O03"), sp.AssignInput(
        allocations=p.allocations, aligned=a.aligned, recommendations=dec.recommendations,
        decision_sha256=dec.decision_sha256, occupied=(f"{first.channel_id}|{first.planned_date}|{first.slot_local}",),
        planned_topic_keys=()))
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    assert len(o.entries) == len(p.allocations) - 1 and len(o.skipped) == 1
    assert {e.workflow_id for e in o.entries} == {"W12", "W09"}
    again = sp.assign_ids(_rt("O03"), sp.AssignInput(
        allocations=p.allocations, aligned=a.aligned, recommendations=dec.recommendations,
        decision_sha256=dec.decision_sha256, occupied=(), planned_topic_keys=()))
    ids = {e.entry_id for e in again.output.entries}
    assert {e.entry_id for e in o.entries} <= ids  # deterministic IDs: a replay proposes the same entries


# ---- planning --------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _ctx(ok=True):
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE if ok else ContextStatus.NOT_AUTHORIZED,
                         value={"channels": []}, source="config", trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj(text="Plan the content portfolio and calendar for next week"):
    return normalize(ObjectiveRequest(objective=text, brand_id="b", platform="portfolio", channel_id="portfolio",
                                      portfolio=PortfolioParams(start_date=START)))


def test_w05_plan_routes_five_steps(reg):
    plan = Planner(reg).plan(_obj(), _ctx())
    assert plan.workflow_id == "W05" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A10", "C011"), ("A12", "C016"), ("A13", "C017"), ("A04", "O04"), ("A03", "O03")]
    assert all(s.disposition is StepDisposition.EXECUTE for s in plan.steps)
    assert sum(s.timeout_s * s.max_attempts for s in plan.steps) <= plan.limits.total_timeout_s


def test_w05_refusals(reg):
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(_obj("Plan our buy signals calendar for gold today"), _ctx())
    assert e.value.decision is Decision.DENY
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(_obj(), _ctx(ok=False))
    assert e.value.code == "PLATFORM_DISABLED"
    with pytest.raises(ValueError):  # a portfolio request must use the portfolio platform, and vice versa
        ObjectiveRequest(objective="Plan", brand_id="b", platform="whatsapp", channel_id="c",
                         portfolio=PortfolioParams(start_date=START))
    _ = SimpleNamespace  # keep import used
