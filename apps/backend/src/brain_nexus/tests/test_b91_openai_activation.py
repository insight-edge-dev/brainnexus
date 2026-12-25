"""Batch 9 lane 1 (DB-free): generated AI_DOCS_READ provider config, readiness with remaining human actions, image
cost ceilings, the human-only CLI guard and the billing-approval limits. No network, no DB, no secret."""

from __future__ import annotations

import importlib.util
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors.provider_types import (
    Complexity,
    ContentPart,
    Message,
    Operation,
    ProviderRequest,
    RateSnapshot,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
ENV = {"BN_ENV": "dev"}  # no key, no flag


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"b91_{name}", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


prep = _load("prepare_provider_config")
cli = _load("openai_activation")


def generated() -> dict:
    return prep.build_config(json.loads(prep.TEMPLATE.read_text(encoding="utf-8")),
                             json.loads(prep.MODELS.read_text(encoding="utf-8")), "20261220T000000Z")


# ---- generated config ---------------------------------------------------------------------------------------------
def test_generated_config_is_ai_docs_read_disabled_and_never_routable():
    cfg = generated()
    assert cfg["providers"]["openai"]["enabled"] is False
    assert cfg["_generated"]["owner_verified"] is False and cfg["_generated"]["registry_decision"] == "NOT_APPROVED"
    assert all(s.startswith("https://developers.openai.com/") or s.startswith("https://pypi.org/")
               for s in cfg["_generated"]["sources"])
    assert {r["source"] for r in cfg["rates"]} == {"AI_DOCS_READ"}
    routed = {(r["operation"], r["complexity"]): r["model_id"] for r in cfg["routes"] if r["source"] == "AI_DOCS_READ"}
    assert routed[("text", "simple")] == "gpt-6-luna" and routed[("embedding", "simple")] == "text-embedding-3-small"
    assert not any(r["operation"] == "image" and r.get("model_id") for r in cfg["routes"])
    # Final mission fm-2-ai (intentional): speech proposes the Realtime model (still AI_DOCS_READ = never routed)
    assert routed[("speech", "standard")] == "gpt-realtime-2.1-mini"
    pr = {p["purpose"]: p for p in cfg["purpose_routes"]}
    assert pr["advanced_reasoning"]["model_id"] == "gpt-6.2-sol"
    assert pr["speech_generation"]["model_id"] == "gpt-realtime-2.1-mini"
    assert pr["speech_generation"]["source"] == "AI_DOCS_READ"
    # Mission 44: the current image model is proposed with its published price per picture; still never routed or paid
    assert pr["image_generation"]["model_id"] == "gpt-image-2.6-sunburst"
    assert pr["image_generation"]["source"] == "AI_DOCS_READ"
    # the real loaders accept it, but nothing is routable or admissible
    assert all(r.model_id is None for r in mr.routes_from(cfg))
    assert not any(p.usable for p in mr.purpose_routes_from(cfg))
    assert not any(mr.rate_known(r) for r in mr.rates_from(cfg).values())
    ceilings = mr.image_ceilings_from(cfg)
    assert ceilings and all(0 < c.max_microcredits_per_image <= 75_000 for c in ceilings.values())
    plan = se.smoke_plan(cfg, None, "tenant-x")
    assert plan["worst_case_status"] == "UNKNOWN" and not plan["local_checks_pass"]


def test_prepare_config_is_idempotent_never_overwrites_without_force_and_backs_up(tmp_path, capsys):
    out, gw = tmp_path / "providers.json", tmp_path / "gw.json"
    argv = ["--out", str(out), "--gateway-out", str(gw)]
    assert prep.main(argv) == 0
    first = out.read_text(encoding="utf-8")
    assert json.loads(gw.read_text(encoding="utf-8"))["registry_decision_overrides"] == {}
    assert prep.main(argv) == 0 and out.read_text(encoding="utf-8") == first  # UNCHANGED
    out.write_text('{"schema_version": 1, "owner": "edited"}', encoding="utf-8")
    capsys.readouterr()
    assert prep.main(argv) == 2  # EXISTS: refused without --force
    assert json.loads(out.read_text(encoding="utf-8"))["owner"] == "edited"
    assert '"EXISTS"' in capsys.readouterr().out
    assert prep.main([*argv, "--force"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["_generated"]["verification"] == "AI_DOCS_READ"
    assert [p.name for p in tmp_path.glob("providers.json.bak-*")]


def test_readiness_shows_config_present_but_owner_verification_pending_with_human_actions():
    rep = se.consolidated_readiness(generated(), None, tenant="t", environ=ENV)
    st = {c["check"]: c for c in rep["checks"]}
    assert [c["check"] for c in rep["checks"]] == list(se.READINESS_CHECKS)
    assert st["model_config"]["status"] == "PASS" and st["pricing"]["status"] == "PASS"
    assert st["owner_verification"]["codes"] == ["OWNER_VERIFICATION_PENDING"]
    codes = {m["code"] for m in rep["missing"]}
    assert "ROUTE_PENDING_OWNER" not in codes and "PROVIDER_CONFIG_MISSING" not in codes and not rep["ready"]
    cmds = [a["command"] for a in rep["remaining_human_actions"]]
    for verb in ("owner-verify", "authorize", "billing-approve", "go"):
        assert any(c.startswith(f"./dev.sh openai {verb} ") for c in cmds), verb
    assert cmds.index(next(c for c in cmds if "owner-verify" in c)) < cmds.index(next(c for c in cmds if "go " in c))
    # no config at all: the technical step comes first
    missing = se.consolidated_readiness(None, "PROVIDER_CONFIG_MISSING", tenant="t", environ=ENV)
    assert missing["remaining_human_actions"][0]["command"] == "./dev.sh openai prepare-config"


def test_owner_verified_config_routes_and_bounds_the_smoke():
    cfg, models = cli.verify_config(generated(), full_name="Ada Owner", today="2026-12-20")
    assert "gpt-6-luna" in models and cfg["providers"]["openai"]["enabled"] is True
    plan = se.smoke_plan(cfg, None, "t")
    # home lane A (2026-12-21), intentional change: the strict bound prices input at the cache-write rate (125 > 100)
    # and adds 2 input buckets of 1k-rounding headroom; still within the default 2,000 µcr smoke GO
    assert plan["worst_case_status"] == "KNOWN" and plan["worst_case_total_microcredits"] == 2 * ((1 + 2) * 125 + 500)
    assert plan["worst_case_total_microcredits"] <= 2000
    rep = se.consolidated_readiness(cfg, None, tenant="t", environ=ENV)
    st = {c["check"]: c["status"] for c in rep["checks"]}
    assert st["model_config"] == st["pricing"] == "PASS" and st["owner_verification"] == "NOT_CHECKED"


# ---- image ceilings -------------------------------------------------------------------------------------------------
def _img(**opts) -> ProviderRequest:
    return ProviderRequest(idempotency_key="img-request-0001", correlation_id="c", tenant_id="t", brand_id=None,
                           provider_id="openai", model_id="gpt-image-2.6-flare", operation=Operation.IMAGE,
                           complexity=Complexity.STANDARD, options=opts,
                           messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="x"),)),))


def test_image_requests_are_bounded_by_owner_verified_ceilings_or_refused():
    rate = RateSnapshot(provider_id="openai", model_id="gpt-image-2.6-flare", version="v", unit="image",
                        input_microcredits_per_unit=0, output_microcredits_per_unit=60_000, source="OWNER_VERIFIED")
    rates = {("openai", "gpt-image-2.6-flare"): rate}
    unknown = mr.image_ceilings_from(generated())
    assert mr.image_ceiling_problem(_img(size="1024x1024", quality="low"), unknown, rates) == "IMAGE_CEILING_UNKNOWN"
    assert mr.image_ceiling_problem(_img(size="auto", quality="low"), unknown, rates) == "IMAGE_SIZE_QUALITY_REQUIRED"
    assert mr.image_ceiling_problem(_img(quality="low"), unknown, rates) == "IMAGE_SIZE_QUALITY_REQUIRED"
    cfg = {"image_cost_ceilings": [
        {"model_id": "gpt-image-2.6-flare", "size": "1024x1024", "quality": "low", "max_microcredits_per_image": 50_000,
         "source": "OWNER_VERIFIED"},
        {"model_id": "gpt-image-2.6-flare", "size": "1024x1024", "quality": "high", "max_microcredits_per_image": 90_000,
         "source": "OWNER_VERIFIED"},
        {"model_id": "gpt-image-2.6-flare", "size": "1536x1024", "quality": "low", "max_microcredits_per_image": 1,
         "source": "AI_DOCS_READ"}]}
    ceil = mr.image_ceilings_from(cfg)
    assert mr.image_ceiling_problem(_img(size="1024x1024", quality="low"), ceil, rates) is None
    assert mr.image_ceiling_problem(_img(size="1024x1024", quality="high"), ceil, rates) == "IMAGE_CEILING_EXCEEDS_RATE"
    assert mr.image_ceiling_problem(_img(size="1536x1024", quality="low"), ceil, rates) == "IMAGE_CEILING_UNKNOWN"
    assert mr.image_ceiling_problem(_img(size="1024x1024", quality="low", n=9), ceil, rates) == "IMAGE_COUNT_INVALID"
    token_rate = {("openai", "gpt-image-2.6-flare"): rate.model_copy(update={"unit": "1k_tokens"})}
    assert mr.image_ceiling_problem(_img(size="1024x1024", quality="low"), ceil, token_rate) == "IMAGE_RATE_UNKNOWN"
    with pytest.raises(mr.ProviderConfigError):
        mr.image_ceilings_from({"image_cost_ceilings": [{"model_id": "m", "size": "s", "quality": "q",
                                                          "max_microcredits_per_image": -1}]})


def test_ai_docs_read_rate_is_never_admissible():
    from brain_nexus.connectors import gateway_policy as gp

    r = RateSnapshot(provider_id="openai", model_id="m", version="v", unit="token", input_microcredits_per_unit=1,
                     output_microcredits_per_unit=1, source="AI_DOCS_READ")
    assert not gp.rate_admissible(r, real=True) and not gp.rate_admissible(r, real=False) and not mr.rate_known(r)


# ---- the human-only CLI guard -----------------------------------------------------------------------------------------
class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def _io(typed: str | None = None, *, tty: bool = True, environ: dict | None = None):
    calls: list[str] = []

    def db_factory():
        calls.append("db")
        raise AssertionError("the DB must not be touched before a confirmed human action")

    out = _Tty() if tty else io.StringIO()
    shown: dict = {}

    def input_fn(prompt: str) -> str:
        line = next(x for x in out.getvalue().splitlines() if x.startswith("    I "))
        shown["phrase"] = line.strip()
        return shown["phrase"] if typed is None else typed

    return {"stdin": _Tty() if tty else io.StringIO(), "stdout": out, "environ": environ or {},
            "input_fn": input_fn, "db_factory": db_factory}, calls


ARGS = ["billing-approve", "--name", "Bea Billing", "--actor-id", "billing-1", "--evidence-ref", "doc-1",
        "--operator-id", "op-1", "--operator-name", "Otto Operator"]


@pytest.mark.parametrize("cmd", [
    ARGS,
    ["owner-verify", "--name", "Ada Owner", "--actor-id", "owner-1", "--evidence-ref", "doc-1"],
    ["authorize", "--name", "Ada Owner", "--actor-id", "owner-1", "--evidence-ref", "doc-1"],
    ["go", "--name", "Ada Owner", "--actor-id", "owner-1", "--evidence-ref", "doc-1", "--operator-id", "op-1"],
])
def test_human_commands_refuse_non_interactive_sessions_and_agents(cmd, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "p.json"))
    (tmp_path / "p.json").write_text(json.dumps(generated()), encoding="utf-8")
    for kw in ({"tty": False}, {"environ": {"CLAUDECODE": "1"}}, {"environ": {"CI": "true"}}):
        iox, calls = _io(**kw)
        assert cli.main(cmd, io=iox) == 2 and calls == []
        out = capsys.readouterr().out
        assert '"refused"' in out and ("INTERACTIVE_TERMINAL_REQUIRED" in out or "AGENT_OR_CI_SESSION" in out)
    iox, calls = _io("I Bea Billing APPROVE SOMETHING ELSE")
    assert cli.main(cmd, io=iox) == 2 and calls == []
    assert "CONFIRMATION_MISMATCH" in capsys.readouterr().out


def test_confirmation_phrase_contains_name_action_and_fresh_code():
    iox, _ = _io()
    kw = {k: iox[k] for k in ("stdin", "stdout", "environ", "input_fn")}
    assert cli.confirm("APPROVE X", "  Bea   Billing ", code="ABC123", **kw) is None
    assert "I Bea Billing APPROVE X ABC123" in iox["stdout"].getvalue()
    iox2, _ = _io("I Bea Billing APPROVE X ABC123")
    kw2 = {k: iox2[k] for k in ("stdin", "stdout", "environ", "input_fn")}
    assert cli.confirm("APPROVE X", "Bea Billing", **kw2) == "CONFIRMATION_MISMATCH"  # a fresh random code


def test_confirmed_billing_approval_reaches_the_recorder_with_proposal_limits(monkeypatch, capsys):
    seen: dict = {}

    def fake_billing(db, settings, p, h, **kw):
        seen.update(p=p, h=h, **kw)
        return 7

    monkeypatch.setattr(act, "billing_approve", fake_billing)
    iox, _ = _io()
    iox["db_factory"] = lambda: (object(), object())
    assert cli.main(ARGS, io=iox) == 0
    b = act.PROPOSED_BUDGET
    assert seen["max_microcredits"] == b.max_microcredits == 10_000_000  # Mission 44: the owner's test budget
    assert (seen["per_request_max_microcredits"], seen["per_run_max_microcredits"], seen["daily_max_microcredits"]) \
        == (100_000, 5_000_000, 5_000_000)
    assert seen["h"].attestation == "TTY_TYPED_PHRASE" and seen["p"].human and seen["p"].roles == {"billing_approver"}
    assert seen["expires_at"] - datetime.now(timezone.utc) <= timedelta(days=7)


# ---- billing approval rules (checked before any DB access) -----------------------------------------------------------
def _p(actor: str, role: str, human: bool = True) -> Principal:
    return Principal(actor_id=actor, roles=frozenset({role}), scope=Scope(tenant_id="t", brand_id=None,
                                                                          property_id=None), human=human)


def _ba(**over):
    kw = dict(provider_id="openai", operator_actor_id="op-1", operator_name="Otto Operator",
              max_microcredits=5_000_000, per_request_max_microcredits=50_000, per_run_max_microcredits=500_000,
              daily_max_microcredits=1_000_000, expires_at=datetime.now(timezone.utc) + timedelta(days=7),
              evidence_ref="doc-1")
    kw.update(over)
    h = kw.pop("h", act.Human("billing-1", "Bea Billing", "billing_approver", "TTY_TYPED_PHRASE"))
    p = kw.pop("p", _p("billing-1", "billing_approver"))
    return act.billing_approve(None, None, p, h, **kw)


@pytest.mark.parametrize("over,code", [
    ({"max_microcredits": 10_000_001}, "LIMIT_ABOVE_PROPOSAL"),
    ({"daily_max_microcredits": 5_000_001}, "LIMIT_ABOVE_PROPOSAL"),
    ({"per_request_max_microcredits": 0}, "LIMIT_INVALID"),
    ({"per_request_max_microcredits": 50_000, "per_run_max_microcredits": 40_000}, "LIMIT_INVALID"),
    ({"operator_actor_id": "BILLING-1"}, "SELF_APPROVAL"),
    ({"operator_name": "bea  billing"}, "SELF_APPROVAL"),
    ({"expires_at": datetime.now(timezone.utc) + timedelta(days=8)}, "EXPIRY_INVALID"),
    ({"h": act.Human("billing-1", "Bea", "billing_approver", "TTY_TYPED_PHRASE")}, "FULL_NAME_REQUIRED"),
    ({"h": act.Human("billing-1", "Bea Billing", "billing_approver", "NONE")}, "HUMAN_REQUIRED"),
    ({"p": _p("billing-1", "billing_approver", human=False)}, "HUMAN_REQUIRED"),
    ({"p": _p("billing-1", "account_owner")}, "ROLE_REQUIRED"),
    ({"p": _p("someone-else", "billing_approver")}, "ACTOR_MISMATCH"),
    ({"operator_name": "Otto"}, "OPERATOR_REQUIRED"),
])
def test_billing_approval_refusals(over, code):
    with pytest.raises(act.ActivationError) as e:
        _ba(**over)
    assert e.value.code == code


def test_identity_helpers():
    assert act.same_person("A-1", None, "a-1", None) and act.same_person(None, "José  Núñez", None, "jose nunez")
    assert not act.same_person("a", "Ann Lee", "b", "Bob Lee")
    assert act.valid_full_name("Ann Lee") and act.valid_full_name("Jean-Luc O'Neil")
    assert not act.valid_full_name("ann") and not act.valid_full_name("R2 D2") and not act.valid_full_name("x" * 200)


def test_configure_gateway_requires_activation_records_and_bounds_images(tmp_path):
    import hashlib
    from types import SimpleNamespace

    from brain_nexus.connectors.provider_setup import configure_gateway

    cfg, _ = cli.verify_config(generated(), full_name="Ada Owner", today="2026-12-20")
    path = tmp_path / "p.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    gw = SimpleNamespace(rates={}, register_adapter_factory=lambda *a, **k: None)
    configure_gateway(gw, {"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(path),
                           "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "absent.json")})
    assert gw.activation_required is True
    assert gw.provider_config_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    text_req = se.probe_request("t", None, Operation.TEXT, Complexity.SIMPLE, None)
    assert gw.route_resolver(text_req).model_id == "gpt-6-luna"
    from brain_nexus.connectors.provider_types import ProviderError

    with pytest.raises(ProviderError):  # image route PENDING_OWNER, ceilings UNKNOWN
        gw.route_resolver(_img(size="1024x1024", quality="low").model_copy(update={"model_id": None}))
