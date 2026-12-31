"""Mission 39 lane I: deploy templates carry the new hardening (sandbox, pre-T00; templates only, nothing deployed).

* P10: a production application host whose backend or workers lack Temporal mTLS is refused by topology_check
  (rendered with docker compose; the committed production combination with compose.workers-mtls.yml passes).
* The tombstone ledger has its own volume on backend + migrate, outside the DB backup set, owned by the image user.
* The monitoring overlay's metrics agent publishes no port, reads the token from a file, and Prometheus stays on
  loopback; the Alloy scrape job names match the alert rules.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[5]
DEPLOY = REPO / "infra" / "deploy"


def _tc():
    spec = importlib.util.spec_from_file_location("bn_topology_m39i", REPO / "tools" / "ci" / "topology_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_p10_pure_rule_flags_missing_backend_mtls():
    tc = _tc()
    tls = {k: "/run/brain-nexus/temporal-tls/x" for k in ("BN_TEMPORAL_TLS_CA_FILE", "BN_TEMPORAL_TLS_CERT_FILE",
                                                       "BN_TEMPORAL_TLS_KEY_FILE")}
    cfg = {"services": {"backend": {"environment": {"BN_PROVIDER_REAL_ENABLED": "0"}}}, "networks": {}}
    found = [x for x in tc.check_project(cfg, kind="app", env_name="production") if x.startswith("P10")]
    assert found and "backend" in found[0]
    assert not [x for x in tc.check_project(cfg, kind="app", env_name="staging") if x.startswith("P10")]
    cfg["services"]["backend"]["environment"].update(tls)
    assert not [x for x in tc.check_project(cfg, kind="app", env_name="production") if x.startswith("P10")]


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker compose needed to render the templates")
def test_p10_rendered_production_without_mtls_overlay_is_refused(tmp_path):
    tc = _tc()
    env = tc.render_env(DEPLOY / "deploy.production.env.example", tmp_path,
                        [tc.TOPO / "topology.env.example", tc.TOPO / "topology.production.env.example"])
    profiles = ["migrate", "bundled-db", "bundled-temporal"]
    bad = tc.compose_config([DEPLOY / "compose.yml", tc.TOPO / "compose.workers.yml"], env, profiles)
    found = [x for x in tc.check_project(bad, kind="app", env_name="production") if x.startswith("P10")]
    assert {x.split()[1] for x in found} == {"backend", "worker-core", "worker-media"}
    good = tc.compose_config([DEPLOY / "compose.yml", tc.TOPO / "compose.workers.yml",
                              tc.TOPO / "compose.workers-mtls.yml"], env, profiles)
    assert not [x for x in tc.check_project(good, kind="app", env_name="production") if x.startswith("P10")]
    assert good["services"]["backend"]["environment"]["BN_TOMBSTONE_LEDGER_PATH"].startswith(
        "/var/lib/brainnexus/tombstones/")


def test_the_publisher_worker_template_is_off_and_has_no_way_out():
    """Mission 44: its own overlay and profile, no egress network, the vault key in a file no other service loads."""
    tc = _tc()
    f = yaml.safe_load((tc.TOPO / "compose.publisher.yml").read_text(encoding="utf-8"))
    base = yaml.safe_load((tc.TOPO / "compose.workers.yml").read_text(encoding="utf-8"))
    pub = f["services"]["worker-publisher"]
    watched = {"environment": {"BN_WATCH_WORKER_PUBLISHER": "${BN_PUBLISHER_WORKER_ENABLED:-0}"}}  # Mission 48: whether it should run, for the alert; no right
    assert f["services"] == {"backend": watched, "worker-core": watched, "worker-publisher": pub} and pub["profiles"] == ["publisher"]
    assert pub["environment"]["BN_PUBLISHER_WORKER_ENABLED"] == "${BN_PUBLISHER_WORKER_ENABLED:-0}"
    others = [p.read_text(encoding="utf-8") for p in (*tc.TOPO.glob("compose*.yml"), DEPLOY / "compose.yml")
              if p.name != "compose.publisher.yml"]
    assert not [t for t in others if "PUBLISHER" in t or "BN_YOUTUBE_TOKEN_KEY" in t]
    cfg = {"services": {"worker-publisher": {**pub, "networks": {n: None for n in pub["networks"]}}},
           "networks": base["networks"]}
    assert not [x for x in tc.check_project(cfg, kind="app", env_name="staging") if x.startswith("P11")]
    pub["environment"]["BN_YOUTUBE_REAL_TRANSPORT"] = "1"
    pub["profiles"] = []
    cfg["services"]["worker-publisher"].update(profiles=[], networks={"edge": None})
    found = [x for x in tc.check_project(cfg, kind="app", env_name="staging") if x.startswith("P11")]
    assert len(found) == 3, found


def test_tombstone_ledger_volume_and_image_directory():
    c = yaml.safe_load((DEPLOY / "compose.yml").read_text(encoding="utf-8"))
    for svc in ("backend", "migrate"):
        assert "tombstones:/var/lib/brainnexus/tombstones" in c["services"][svc]["volumes"]
    assert "tombstones" in c["volumes"]
    assert "tombstones" not in str(c["services"]["postgres"].get("volumes"))  # not in the DB data/backup set
    for df in (REPO / "apps/backend/Dockerfile", REPO / "docs/operations/evaluations/backend-slim-trixie.Dockerfile"):
        assert "/var/lib/brainnexus/tombstones" in df.read_text(encoding="utf-8")


def test_metrics_agent_is_unpublished_and_matches_alert_jobs():
    m = yaml.safe_load((DEPLOY / "monitoring/compose.monitoring.yml").read_text(encoding="utf-8"))
    agent = m["services"]["metrics-agent"]
    assert agent["profiles"] == ["metrics-agent"] and not agent.get("ports")
    assert any(v.endswith(":/run/secrets/bn-metrics-token:ro") for v in agent["volumes"])
    assert m["services"]["prometheus"]["ports"] == ["127.0.0.1:9090:9090"]
    assert "--web.enable-remote-write-receiver" in m["services"]["prometheus"]["command"]
    alloy = (DEPLOY / "monitoring/metrics.alloy.example").read_text(encoding="utf-8")
    rules = (DEPLOY / "monitoring/alert-rules.yml.example").read_text(encoding="utf-8")
    assert 'job_name          = "bn-backend"' in alloy and 'bearer_token_file = "/run/secrets/bn-metrics-token"' in alloy
    assert 'job_name        = "bn-workers"' in alloy and 'up{job="bn-workers"}' in rules
    assert "BN_METRICS_TOKEN=\n" in (DEPLOY / "secrets/app.env.example").read_text(encoding="utf-8")  # name only


def test_backend_image_owns_every_named_volume_mount_point():
    """A named volume mounted where the image has no directory is created root-owned; the non-root (uid 10001)
    service then cannot write it (found by the M39 image smoke test for the watchdog state volume). Docker seeds a
    NEW named volume from the image directory, ownership included, so each mount point must exist in the image."""
    c = yaml.safe_load((DEPLOY / "compose.yml").read_text(encoding="utf-8"))
    named = set(c.get("volumes") or {})
    targets = set()
    for svc in c["services"].values():
        if "BN_BACKEND_IMAGE" not in str(svc.get("image")):
            continue
        for v in svc.get("volumes") or []:
            src, _, rest = str(v).partition(":")
            if src in named and not rest.endswith(":ro"):
                targets.add(rest.split(":")[0])
    assert targets >= {"/var/lib/brainnexus/watchdog", "/var/lib/brainnexus/tombstones"}
    for df in (REPO / "apps/backend/Dockerfile", REPO / "docs/operations/evaluations/backend-slim-trixie.Dockerfile"):
        text = df.read_text(encoding="utf-8")
        for t in targets:
            assert t in text, f"{df.name} does not create {t} for the image user"
