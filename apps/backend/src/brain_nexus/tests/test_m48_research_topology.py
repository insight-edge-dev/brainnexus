"""Deployment files of the worker that reads approved websites (B-16) and of alerts to people (B-21), Mission 48. No network.

The rule with real packets and the installer itself: tools/ci/collection_switch_check.sh and tools/ci/install_walk.sh."""

from __future__ import annotations

import copy
import re

import pytest
import yaml

from brain_nexus.tests.test_home_d_topology import REPO, TOPO, _minimal_app, _tc
from brain_nexus.tests.test_m45_generation_activation import form  # noqa: F401 (fixture)

OVERLAY, HOST = TOPO / "compose.research.yml", REPO / "infra/deploy/host"
ON = {"BN_CONNECTOR_EGRESS_ENABLED": "1", "BN_RESEARCH_WORKER_ENABLED": "1"}


def test_the_overlay_is_off_and_gives_the_way_out_to_one_worker():
    f = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert set(f["services"]) == {"backend", "worker-core", "worker-research"} and set(f["networks"]) == {"research-egress"}
    w = f["services"]["worker-research"]
    assert w["profiles"] == ["research"] and w["read_only"] and w["cap_drop"] == ["ALL"] and w["restart"] == "unless-stopped"
    assert w["networks"] == ["db", "temporal-rpc", "research-egress"] and {w["environment"][k] for k in ON} == {"${BN_RESEARCH_COLLECTION:-0}"}
    for other in ("backend", "worker-core"):  # they learn that it is on, and nothing more
        assert set(f["services"][other]) == {"environment", "volumes"}
        assert set(f["services"][other]["environment"]) == {"BN_RESEARCH_COLLECTION", "BN_RESEARCH_QUEUE", "BN_CONNECTOR_EGRESS_CONFIG"}
        assert f["services"][other]["volumes"] == ["${BN_CONNECTOR_HOSTS_DIR:-/etc/brain-nexus/connectors}:/run/brain-nexus/connectors:ro"] == w["volumes"][:1]
    named = [p.name for p in (*TOPO.glob("compose*.yml"), REPO / "infra/deploy/compose.yml") if "BN_CONNECTOR_EGRESS_ENABLED:" in p.read_text(encoding="utf-8")]
    assert named == [OVERLAY.name]


def _open(on: bool = True) -> dict:
    cfg = _minimal_app()
    core = cfg["services"]["worker-core"]
    cfg["networks"]["research-egress"] = {"driver_opts": {"com.docker.network.bridge.name": "bnr-staging"}, "enable_ipv6": False}
    cfg["services"]["worker-research"] = {
        **copy.deepcopy(core), "profiles": ["research"], "networks": {"db": None, "rpc": None, "research-egress": None},
        "environment": {**core["environment"], **(ON if on else dict.fromkeys(ON, "0")), "BN_LIVE_PUBLISHING": "0", "BN_YOUTUBE_REAL_TRANSPORT": "0"}}
    return cfg


def _found(cfg: dict, research: bool | None) -> list[str]:
    return [x for x in _tc().check_project(cfg, kind="app", research=research) if x.startswith("P19") and " guard: " not in x]


def test_the_checker_accepts_the_open_form_only_when_it_is_asked_for():
    assert _found(_open(), True) == [] == _found(_open(False), False)
    assert _found(_open(), False) and _found(_open(), None) and _found(_open(False), True)


@pytest.mark.parametrize("mutate", [
    lambda c: c["services"]["backend"]["networks"].__setitem__("research-egress", None),
    lambda c: c["services"]["worker-core"]["networks"].__setitem__("research-egress", None),
    lambda c: c["services"]["worker-research"]["networks"].__setitem__("edge", None),
    lambda c: c["services"]["worker-research"].__setitem__("profiles", []),
    lambda c: c["services"]["backend"]["environment"].__setitem__("BN_CONNECTOR_EGRESS_ENABLED", "1"),
    lambda c: c["services"]["worker-core"]["environment"].__setitem__("BN_CONNECTOR_EGRESS_ENABLED", "0"),
    lambda c: c["services"]["worker-media"]["environment"].__setitem__("BN_RESEARCH_WORKER_ENABLED", "1"),
    lambda c: c["services"]["worker-research"]["environment"].__setitem__("OPENAI_API_KEY", "x"),
    lambda c: c["services"]["worker-research"]["environment"].__setitem__("BN_YOUTUBE_TOKEN_KEY", "x"),
    lambda c: c["services"]["worker-research"]["environment"].__setitem__("BN_MEDIA_ACCESS_SIGNING_KEY", "x"),
    lambda c: c["services"]["worker-research"]["environment"].__setitem__("BN_LIVE_PUBLISHING", "1"),
    lambda c: c["services"]["worker-research"].__setitem__("volumes", [{"type": "volume", "source": "media", "target": "/m"}]),
    lambda c: c["networks"]["research-egress"].pop("driver_opts"),
    lambda c: c["networks"]["research-egress"].__setitem__("enable_ipv6", True),
])
def test_the_checker_refuses_every_wider_opening(mutate):
    cfg = _open()
    mutate(cfg)
    assert _found(cfg, True)


def test_the_bridges_have_a_name_that_linux_takes_and_the_rule_looks_for():
    rule = (HOST / "egress_firewall.example.sh").read_text(encoding="utf-8")
    for overlay, net in (("compose.research.yml", "research-egress"), ("compose.guardian-egress.yml", "guardian-egress")):
        name = yaml.safe_load((TOPO / overlay).read_text(encoding="utf-8"))["networks"][net]["driver_opts"]["com.docker.network.bridge.name"]
        prefix = name.split("$")[0]
        assert name == prefix + "${BN_DEPLOY_ENV}" and len(prefix + "production") <= 15 and f'{prefix}+' in rule
    body = rule[rule.index("rules() {"):rule.index("apply() {")]
    assert body.index("-j REJECT") < body.index("--dport 443 -j RETURN") < body.rindex("-j REJECT") and "Before=docker.service" in rule


def test_one_value_of_the_form_and_a_form_without_the_line_means_off(form):  # noqa: F811
    rc, env, out = form()
    assert rc == 0 and env["BN_RESEARCH_COLLECTION"] == env["BN_ALERT_DELIVERY_ENABLED"] == "0"
    rc, env, out = form(BN_RESEARCH_COLLECTION="1")
    assert rc == 0 and env["BN_RESEARCH_COLLECTION"] == "1" and "BN_RESEARCH_COLLECTION" in out and env["BN_GENERATION_WORKER_ENABLED"] == "0"
    assert form(BN_RESEARCH_COLLECTION="yes")[0] == "must be 0 or 1: BN_RESEARCH_COLLECTION"
    make, f = __import__("importlib.util", fromlist=["util"]), form.dir / "server.env"
    f.write_text(re.sub(r"(?m)^BN_(RESEARCH_COLLECTION|ALERT_\w+)=.*\n", "", f.read_text(encoding="utf-8")), encoding="utf-8")
    spec = make.spec_from_file_location("bn_make_again", HOST / "make_server_files.example.py")
    mod = make.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(str(f)) == 0 and mod.read(form.root / "deploy.env")["BN_RESEARCH_COLLECTION"] == "0"


def test_alerts_need_a_receiver_before_they_are_switched_on(form):  # noqa: F811
    assert "needs BN_ALERT_SENDER and BN_ALERT_CHAT" in form(BN_ALERT_DELIVERY_ENABLED="1", BN_ALERT_SENDER="x")[0]
    rc, env, out = form(BN_ALERT_DELIVERY_ENABLED="1", BN_ALERT_WEBHOOK="https://alerts.example.invalid/hook-secret-part")
    kept = (form.root / "secrets/guardian.env").read_text(encoding="utf-8")
    assert rc == 0 and env["BN_ALERT_DELIVERY_ENABLED"] == "1" and "hook-secret-part" in kept and "hook-secret-part" not in out + str(env)


def test_the_installer_has_one_command_and_starts_nothing_without_the_rule():
    text = (HOST / "install.example.sh").read_text(encoding="utf-8")
    step = text[text.index('if [ "$step" = switch ]'):text.index('if [ "$step" = files ]')]
    assert 'files "${2:' in step and "for s in check start health" in step
    assert "compose.research.yml --profile research" in text and "com.docker.compose.service=worker-research" in text
    start = text[text.index("  start)"):text.index("  health)")]
    assert start.index("brain-nexus-egress-firewall check || die") < start.index("bn up -d --wait --wait-timeout 420 idp")
    assert "worker_main check --role research" in text and "off   automatic collection" in text


def test_the_new_worker_gets_a_certificate_of_its_own():
    text = (HOST / "internal_certs.example.sh").read_text(encoding="utf-8")
    assert re.search(r'^ROLES="backend worker-core worker-media worker-publisher worker-generation worker-research"', text, re.M) and text.count("for role in $ROLES") == 2
