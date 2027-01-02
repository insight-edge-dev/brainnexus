"""Distributed-topology validator (home lane D, sandbox, pre-T00). Nothing starts, nothing is pulled, no secret is read.

  python -I tools/ci/topology_check.py            # render every topology combination and check the invariants
  python -I tools/ci/topology_check.py --json     # machine-readable report

Renders, with ``docker compose config --format json`` and placeholder files for every *_FILE / *_DIR path (as
tools/ci/deploy_check.sh does), the deployment combinations of infra/deploy (application host with the role-separated
workers, the containerized proxy and the DB TLS overlay; the SV03 media host; the external watchdog host) for the
staging and production templates, then checks statically:

  P1  only the proxy publishes a non-loopback port; the frontend only loopback (without proxy) or nothing (with);
      host-role projects publish only on the private mesh address (never 0.0.0.0) or loopback
  P2  DATA services (postgres, temporal) publish nothing and sit only on internal networks
  P3  the media worker shares no network with postgres, backend, frontend, proxy or watchdog; all its networks are
      internal on the application host; no env_file; its environment passes worker_main.guard("media")
  P4  the core worker shares no network with backend/frontend/proxy (it cannot reach the API's publish routes), holds
      no migration/admin credentials (env_file list) and passes worker_main.guard("core")
  P5  every long-running service: healthcheck, cpu+memory limits, no-new-privileges, cap_drop ALL, read-only rootfs,
      non-root (explicit, reasoned exceptions in EXCEPTIONS only)
  P6  secrets only by file/reference: no literal value for a secret-like environment name; env_file paths come from
      variables (templates point outside the repository: /etc/brain-nexus/...)
  P7  BN_PROVIDER_REAL_ENABLED is "0" wherever the backend image runs; images are digest-pinned
  P8  no Docker socket mount in an application/worker project
  P12 a service that verifies the database certificate has the CA mounted
  P13 with every name of secrets/app.env.example filled in, the workers still pass their role guard
  P9  production workers on another host (media host) carry Temporal mTLS settings
  P11 the publisher worker (Mission 44; compose.publisher.yml): only with the profile, off unless switched on, no egress,
      no network shared with backend/frontend/proxy, real transport pinned off, and its secrets file loaded by it alone
  P14 media also at Cloudinary (compose.cloudinary.yml, with real AI content also compose.cloudinary-generation.yml; in no default
      command): the API and the worker for real AI content get the three keys, nobody else; the core and the media worker learn only
      that the store is in use; no new way out for anybody (P3 holds unchanged); the publisher worker gets nothing of it
  P16 the overlay for connecting YouTube channels (compose.youtube-connect.yml, PROPOSED, in no default command): the switch,
      the key for the stored grants and its file reach the API alone; off unless switched on; publishing stays pinned off
  P17 the overlay for link checks and alert receivers (compose.guardian-egress.yml, PROPOSED, in no default command): only the
      core worker gets its way out, only it, the API and the watchdog load the receivers file, both switches off unless switched on;
      the external watchdog has a file of its own on its own computer
  P15 the sign-in provider overlay (compose.idp.yml, PROPOSED, in no default command): the provider publishes its console
      on loopback only and shares networks with nothing but the proxy (`idp-web`) and PostgreSQL (`idp-db`, internal);
      its host name is fixed and https, and the proxy answers for that name inside the server
  P16 the worker for real AI content (Mission 45, PROPOSED ADR-0076, ADR-0078; compose.generation.yml, in no default command): only
      with its profile, every switch 0 in the template, a way out of its own that no other service joins, no network shared with
      backend/frontend/proxy, the three provider keys and the way to write the account reading for it alone. Whether it may order
      anything is asked in the database (two people, then a budget), not here
  P18 uploads by the application (Mission 47, PROPOSED; compose.youtube-publish.yml): off by default; the publisher worker alone has the
      network with a way out, reads the videos without changing them, and passes its guard with keys and switches filled in
  P19 the worker that reads approved websites (Mission 48, B-16, PROPOSED; compose.research.yml): only with its profile, off by default; it alone
      may read outside addresses (BN_CONNECTOR_EGRESS_ENABLED) and has a way out of its own that no other service joins; no network shared with
      backend/frontend/proxy; no key of a provider, a publishing platform, the token vault or the media, and no media volume. Both networks with a way
      out to the open web (P17, P19) carry the fixed name of the bridge that host/egress_firewall.example.sh limits, without IPv6
  P10 production application host: the backend (API Temporal client) and both workers carry Temporal mTLS settings
      (Mission 39 lane I; compose.workers-mtls.yml)
  D1  Dockerfiles: digest-pinned bases, final-stage non-root USER, HEALTHCHECK, package managers removed
Exit 0 = every invariant holds; 1 = violations (listed); 2 = docker compose unavailable or a render failed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "infra" / "deploy"
TOPO = DEPLOY / "topology"
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from brain_nexus.workflows import worker_main  # noqa: E402  (stdlib-only module; guard is pure)

DATA_SERVICES = {"postgres", "temporal"}
EDGE_SERVICES = {"backend", "frontend", "proxy", "watchdog"}
JOBS = {"migrate", "temporal-schema", "temporal-namespace"}  # one-shot jobs: no healthcheck/limits requirement beyond hardening
# Reasoned exceptions (service -> {check: reason}). Anything not listed must comply.
EXCEPTIONS: dict[str, dict[str, str]] = {
    "postgres": {
        "read_only": "the official entrypoint writes PGDATA/run files; data volume + checksums instead",
        "cap_drop": "entrypoint needs CHOWN/SETUID/SETGID/DAC_OVERRIDE/FOWNER to drop to the postgres user (gosu)",
        "non_root": "entrypoint starts as root and drops to uid 999 (postgres) before the server starts",
    },
}
# with or without a registry address in front (ghcr.io/<owner>/brain-nexus-backend@sha256:...)
OWN_IMAGES = re.compile(r"^(?:[a-z0-9.-]+(?::\d+)?/)?(?:[a-z0-9._-]+/)*brain-nexus-(backend|frontend|media)@sha256:")
PUBLISHER_EGRESS = "publisher-egress"  # the way out of worker-publisher, of nobody else (compose.youtube-publish.yml only)
GENERATION_EGRESS = "generation-egress"  # the way out of worker-generation, of nobody else (compose.generation.yml only)
STORE_MODE = ("BN_CLOUDINARY_ENABLED", "BN_MEDIA_STORE_BACKEND")  # what a program learns of the managed media store (compose.cloudinary.yml only)
KEY_HOLDERS = ("backend", "worker-generation")  # of the three Cloudinary keys
GUARDIAN_EGRESS = "guardian-egress"  # the way out of the core worker for its checks (compose.guardian-egress.yml only)
RESEARCH_EGRESS = "research-egress"  # the way out of worker-research, of nobody else (compose.research.yml only)
RESEARCH_SWITCHES = ("BN_CONNECTOR_EGRESS_ENABLED", "BN_RESEARCH_WORKER_ENABLED")
BRIDGES = {GUARDIAN_EGRESS: "bng-", RESEARCH_EGRESS: "bnr-"}  # what host/egress_firewall.example.sh looks for
GUARDIAN_SWITCHES = ("BN_DESTINATION_CHECKS_ENABLED", "BN_ALERT_DELIVERY_ENABLED")
# the switch for connecting a channel and the key for the stored grants: the API alone (compose.youtube-connect.yml)
CONNECT_ONLY = ("BN_YOUTUBE_CONNECT_ENABLED", "BN_YOUTUBE_TOKEN_KEY")
PUBLISH_SWITCH = "BN_YOUTUBE_PUBLISH_ENABLED"
CHANNEL_CONNECT, CHANNEL_PUBLISH = worker_main.CONNECT_ENVS[1:], worker_main.CHANNEL_PUBLISH_ENVS  # Telegram and Facebook (Mission 48): the same rules
# the account with which the API manages people at the sign-in provider (compose.idp.yml)
PEOPLE_ONLY, PEOPLE_PORT = ("BN_IDP_PEOPLE_URL", "BN_IDP_PEOPLE_SECRET"), "8443"
# the halves that open what a Super Admin entered on the page Providers: each in one program (PROPOSED ADR-0085)
KEYBOX_OWNER = {worker_main.KEYBOX: "worker-generation", worker_main.PUBLISHER_KEYBOX: "worker-publisher", worker_main.WEB_KEYBOX: "backend"}
# what the program that reads foreign pages never holds, also with every secret of the server filled in
RESEARCH_NEVER = (*worker_main.GENERATION_CREDENTIALS, *worker_main.PUBLISHER_CREDENTIALS, *worker_main.MEDIA_CLOUDINARY_CREDENTIALS, *worker_main.MEDIA_S3_CREDENTIALS,
                  *KEYBOX_OWNER, *PEOPLE_ONLY, "YOUTUBE_API_KEY", "HEYGEN_WEBHOOK_SECRET", "BN_IDP_CLIENT_SECRET_VALUE", "BN_MEDIA_ACCESS_SIGNING_KEY",
                  "BN_METRICS_TOKEN", "BN_TOMBSTONE_S3_ACCESS_KEY_ID", "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY")
SECRET_NAME = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|PRIVATE_KEY|API_KEY|HMAC_KEY|_PWD)$")
SECRET_NAME_OK = re.compile(r"(_FILE|_KEY_ID|_DIR|_REF)$")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _nets(svc: dict[str, Any]) -> set[str]:
    n = svc.get("networks") or {}
    return set(n) if isinstance(n, dict) else set(n)


def _published(svc: dict[str, Any]) -> list[tuple[str, str]]:
    out = []
    for p in svc.get("ports") or []:
        if isinstance(p, dict):
            if p.get("published") in (None, ""):
                continue
            out.append(((p.get("host_ip") or "0.0.0.0"), str(p.get("published"))))
        else:
            out.append(("0.0.0.0", str(p)))
    return out


def _limits(svc: dict[str, Any]) -> dict[str, Any]:
    return (((svc.get("deploy") or {}).get("resources") or {}).get("limits") or {})


def _exc(name: str, check: str) -> bool:
    return check in EXCEPTIONS.get(name, {})


def check_project(cfg: dict[str, Any], *, kind: str, mesh_addr: str | None = None,
                  env_name: str = "staging", cloudinary: bool = False, connect: bool = False,
                  guardian: bool | None = None, publish: bool | None = None, research: bool | None = None) -> list[str]:
    """Pure invariant check of one rendered compose project (``docker compose config --format json``).

    ``kind``: ``app`` (application host: compose.yml + overlays), ``media-host`` or ``watchdog-host``."""
    v: list[str] = []
    services: dict[str, Any] = cfg.get("services") or {}
    networks: dict[str, Any] = cfg.get("networks") or {}
    internal = {k for k, n in networks.items() if (n or {}).get("internal")}
    has_proxy = "proxy" in services

    for name, s in sorted(services.items()):
        # P1 published ports
        for host_ip, port in _published(s):
            if name == "proxy":
                continue
            if kind == "app" and name == "frontend" and not has_proxy and host_ip in LOOPBACK:
                continue
            if kind == "media-host" and mesh_addr and host_ip == mesh_addr and host_ip not in ("0.0.0.0", "::"):
                continue
            if kind == "watchdog-host" and host_ip in LOOPBACK:
                continue
            if kind == "app" and name == "idp" and host_ip in LOOPBACK:  # its console, for an SSH tunnel (P15)
                continue
            v.append(f"P1 {name} publishes {host_ip}:{port} (only the proxy may publish; others loopback/mesh only)")
        # P2 data services
        if name in DATA_SERVICES:
            if _published(s):
                v.append(f"P2 {name} publishes a port")
            outside = _nets(s) - internal
            if outside:
                v.append(f"P2 {name} is on non-internal network(s) {sorted(outside)}")
        # P5 hardening
        long_running = name not in JOBS
        user = str(s.get("user") or "")
        image = str(s.get("image") or "")
        # An image HEALTHCHECK (D1) counts only for the service the image was built for: the backend image's check
        # probes :8000, so every other service running that image (watchdog, workers) must declare its own.
        own = OWN_IMAGES.match(image)
        image_check = bool(own) and own.group(1) == name
        if long_running and not s.get("healthcheck") and not image_check and not _exc(name, "healthcheck"):
            v.append(f"P5 {name} has no healthcheck (its image's check does not probe this service)")
        if long_running and s.get("healthcheck", {}).get("disable"):
            v.append(f"P5 {name} disables its healthcheck")
        lim = _limits(s)
        if long_running and not (lim.get("cpus") and lim.get("memory")):
            v.append(f"P5 {name} has no cpu+memory limits")
        if "no-new-privileges:true" not in (s.get("security_opt") or []):
            v.append(f"P5 {name} lacks no-new-privileges")
        if "ALL" not in (s.get("cap_drop") or []) and not _exc(name, "cap_drop"):
            v.append(f"P5 {name} does not drop all capabilities")
        if s.get("cap_add"):
            v.append(f"P5 {name} adds capabilities {s['cap_add']}")
        if s.get("privileged"):
            v.append(f"P5 {name} is privileged")
        if not s.get("read_only") and not _exc(name, "read_only"):
            v.append(f"P5 {name} root filesystem is writable")
        if user in ("0", "root") or user.startswith(("0:", "root:")):
            v.append(f"P5 {name} runs as root")
        elif not user and not OWN_IMAGES.match(image) and not _exc(name, "non_root"):
            v.append(f"P5 {name} sets no non-root user and is not a project image (USER verified by D1)")
        # P6 secrets by reference only
        env = s.get("environment") or {}
        for k, val in env.items():
            if SECRET_NAME.search(k) and not SECRET_NAME_OK.search(k) and (val or "") != "":
                v.append(f"P6 {name} sets secret-like {k} inline (use an env_file written by the secret manager)")
        # P7 provider flag + digests
        if (own and own.group(1) == "backend") or name.startswith("worker"):
            if env.get("BN_PROVIDER_REAL_ENABLED") != "0":
                v.append(f"P7 {name} does not pin BN_PROVIDER_REAL_ENABLED=0")
        if image and "@sha256:" not in image:
            v.append(f"P7 {name} image is not digest-pinned")
        # P12 database TLS: verify-* without a mounted CA can never connect
        if str(env.get("PGSSLMODE") or "").startswith("verify-"):
            ca = str(env.get("PGSSLROOTCERT") or "")
            mounted = {str(vol.get("target")): str(vol.get("source")) for vol in s.get("volumes") or []
                       if isinstance(vol, dict)}
            if not ca or mounted.get(ca, "/dev/null").replace("\\", "/").endswith("/dev/null"):
                v.append(f"P12 {name} verifies the database certificate but mounts no CA at PGSSLROOTCERT")
        # P8 docker socket
        for vol in s.get("volumes") or []:
            src = vol.get("source", "") if isinstance(vol, dict) else str(vol)
            if src.endswith("docker.sock"):
                v.append(f"P8 {name} mounts the Docker socket")

    # P3 media worker
    m = services.get("worker-media")
    if m is not None:
        mnets = _nets(m)
        for other in ("postgres", "backend", "frontend", "proxy", "watchdog", "migrate"):
            if other in services and mnets & _nets(services[other]):
                v.append(f"P3 worker-media shares network(s) {sorted(mnets & _nets(services[other]))} with {other}")
        if kind == "app" and mnets - internal:
            v.append(f"P3 worker-media is on non-internal network(s) {sorted(mnets - internal)} (egress)")
        if m.get("env_file"):
            v.append("P3 worker-media loads an env_file (it must hold no secret)")
        for g in worker_main.guard("media", {k: str(x) for k, x in (m.get("environment") or {}).items()}):
            v.append(f"P3 worker-media guard: {g}")
        # P9 cross-host workers need mTLS in production
        if kind == "media-host" and env_name == "production":
            missing = [k for k in worker_main.TLS_FILES if not (m.get("environment") or {}).get(k)]
            if missing:
                v.append(f"P9 worker-media (media host, production) lacks {missing}")
    # P14 media also at Cloudinary: who learns of it, and who holds the keys
    for name, s in sorted(services.items()):
        senv = s.get("environment") or {}
        knows = {str(senv.get(k) or "") for k in STORE_MODE}
        makes_media = name in ("backend", "worker-core", "worker-media", "worker-generation")
        if cloudinary and makes_media and knows != {"1", "cloudinary"}:
            v.append(f"P14 {name} does not learn that the managed store is in use: its files would not be sent, or not be found")
        if knows != {""} and not (cloudinary and makes_media):
            v.append(f"P14 {name} is told to use the managed store")
        held = [k for k in worker_main.MEDIA_CLOUDINARY_CREDENTIALS if senv.get(k)]
        if held and not (cloudinary and name in KEY_HOLDERS):
            v.append(f"P14 {name} holds {held}")
        if cloudinary and name in KEY_HOLDERS and len(held) != 3:
            v.append(f"P14 {name} does not receive all three Cloudinary keys")
    # P4 core worker
    c = services.get("worker-core")
    if c is not None:
        cnets = _nets(c)
        for other in ("backend", "frontend", "proxy"):
            if other in services and cnets & _nets(services[other]):
                v.append(f"P4 worker-core shares network(s) {sorted(cnets & _nets(services[other]))} with {other}")
        for f in c.get("env_file") or []:
            path = f.get("path", "") if isinstance(f, dict) else str(f)
            if "MIGRATION" in path.upper():
                v.append("P4 worker-core loads the migration (admin) secrets file")
        for g in worker_main.guard("core", {k: str(x) for k, x in (c.get("environment") or {}).items()}):
            v.append(f"P4 worker-core guard: {g}")
    # P11 publisher worker (Mission 44)
    pub = services.get("worker-publisher")
    if pub is not None:
        pnets, penv = _nets(pub), pub.get("environment") or {}
        for other in ("backend", "frontend", "proxy"):
            if other in services and pnets & _nets(services[other]):
                v.append(f"P11 worker-publisher shares network(s) {sorted(pnets & _nets(services[other]))} with {other}")
        if pnets - internal != (set() if publish is None else {PUBLISHER_EGRESS}):
            v.append(f"P11 worker-publisher is on non-internal network(s) {sorted(pnets - internal)} (egress)")
        if "publisher" not in (pub.get("profiles") or []):
            v.append("P11 worker-publisher is not behind the profile 'publisher'")
        for k in ("BN_YOUTUBE_REAL_TRANSPORT", "BN_LIVE_PUBLISHING"):
            if str(penv.get(k)) != "0":
                v.append(f"P11 worker-publisher does not pin {k}=0")
    # P18 uploads by the application (Mission 47, PROPOSED). ``publish``: None = without the overlay, else switched on or off
    joined = sorted(n for n, s in services.items() if PUBLISHER_EGRESS in _nets(s))
    if joined != ([] if publish is None else ["worker-publisher"]) or (publish is None and PUBLISHER_EGRESS in networks):
        v.append(f"P18 {PUBLISHER_EGRESS} belongs to the publisher worker in its own overlay, found {joined}")
    for name, svc in sorted(services.items()):
        senv = svc.get("environment") or {}
        for k in (PUBLISH_SWITCH, *CHANNEL_PUBLISH):
            if k in senv and (publish is None or name not in ("backend", "worker-publisher")):
                v.append(f"P18 {name} receives {k}")
            elif k in senv and str(senv[k]) != ("1" if publish else "0"):
                v.append(f"P18 {name}: {k} is not off by default")
    if publish is not None and pub is not None:
        for k in ("BN_YOUTUBE_REAL_TRANSPORT", "BN_LIVE_PUBLISHING", "BN_PROVIDER_REAL_ENABLED"):
            for name in ("backend", "worker-publisher"):
                if str(((services.get(name) or {}).get("environment") or {}).get(k)) != "0":
                    v.append(f"P18 {name} does not pin {k}=0 beside the upload switch")
        for vol in pub.get("volumes") or []:
            if isinstance(vol, dict) and str(vol.get("target")).startswith("/var/lib/brainnexus/media") and not vol.get("read_only"):
                v.append("P18 worker-publisher can change the finished videos (mount them read-only)")
    # P16 the worker for real AI content (Mission 45, PROPOSED)
    gen = services.get("worker-generation")
    if gen is not None:
        gnets, genv = _nets(gen), gen.get("environment") or {}
        for other in ("backend", "frontend", "proxy"):
            if other in services and gnets & _nets(services[other]):
                v.append(f"P16 worker-generation shares network(s) {sorted(gnets & _nets(services[other]))} with {other}")
        if gnets - internal != {GENERATION_EGRESS}:
            v.append(f"P16 worker-generation must have {GENERATION_EGRESS} as its only way out, found {sorted(gnets - internal)}")
        if "generation" not in (gen.get("profiles") or []):
            v.append("P16 worker-generation is not behind the profile 'generation'")
        for k in (worker_main.GENERATION_ENABLED_ENV, "BN_PROVIDER_REAL_ENABLED", "BN_LIVE_PUBLISHING", "BN_YOUTUBE_REAL_TRANSPORT"):
            if str(genv.get(k)) != "0":
                v.append(f"P16 worker-generation: {k} is not 0 in the template")
        for name, s in sorted(services.items()):
            on = str((s.get("environment") or {}).get("BN_CLIENT_SPENDING_ENABLED") or "0")
            if on != "0":
                v.append(f"P16 {name}: BN_CLIENT_SPENDING_ENABLED is not 0 in the template")
    joined = sorted(n for n, s in services.items() if GENERATION_EGRESS in _nets(s))
    if joined not in ([], ["worker-generation"]):
        v.append(f"P16 {GENERATION_EGRESS} must hold worker-generation only, found {joined}")
    # P15 the sign-in provider (PROPOSED)
    idp = services.get("idp")
    if idp is not None:
        for other, allowed in ((o, {"proxy": {"idp-web"}, "postgres": {"idp-db"}}.get(o, set())) for o in services):
            shared = _nets(idp) & _nets(services[other])
            if other != "idp" and shared - allowed:
                v.append(f"P15 idp shares network(s) {sorted(shared - allowed)} with {other}")
        if "idp-db" not in internal:
            v.append("P15 idp-db is not an internal network")
        host = str((idp.get("environment") or {}).get("KC_HOSTNAME") or "")
        edge = ((services.get("proxy") or {}).get("networks") or {}).get("edge") or {}
        if not host.startswith("https://") or host[8:] not in (edge.get("aliases") or []):
            v.append("P15 idp has no fixed https host name that the proxy answers for on the edge network")
        if "sslmode=verify-full" not in str((idp.get("environment") or {}).get("KC_DB_URL")):
            v.append("P15 idp does not verify the certificate of its database")
        # the way on which the API manages people (Mission 47, PROPOSED): over the proxy, on a port nobody can reach from outside
        url = str(((services.get("backend") or {}).get("environment") or {}).get("BN_IDP_PEOPLE_URL") or "")
        if url != f"{host}:{PEOPLE_PORT}":
            v.append("P15 the API does not manage people over the inner https address of the proxy")
        if any(str(p.get("target") if isinstance(p, dict) else str(p).rsplit(":", 1)[-1]).split("/")[0] == PEOPLE_PORT
               for s in services.values() for p in s.get("ports") or []):
            v.append(f"P15 port {PEOPLE_PORT}, which manages people, is published")
    for name, svc in services.items():
        if name not in ("backend", "idp") and (held := [k for k in PEOPLE_ONLY if k in (svc.get("environment") or {})]):
            v.append(f"P15 {name} receives {held}, which only the API may hold")
    # P16 connecting YouTube channels: the API alone (Mission 45, PROPOSED)
    for name, svc in services.items():
        senv = svc.get("environment") or {}
        if name != "backend" and (
                held := [k for k in (*CONNECT_ONLY, *CHANNEL_CONNECT) if k in senv and (name, k) != ("worker-publisher", worker_main.VAULT_KEY)]):
            v.append(f"P16 {name} receives {held}, which only the API may hold")
        v += [f"P16 {name} receives {k}, which only {own} may hold" for k, own in KEYBOX_OWNER.items() if k in senv and name != own]
    benv = (services.get("backend") or {}).get("environment") or {}
    if CONNECT_ONLY[0] in benv:
        if str(benv[CONNECT_ONLY[0]]) != ("1" if connect else "0"):
            v.append("P16 connecting YouTube channels is not off by default")
        v += [f"P16 {k} is not off by default" for k in CHANNEL_CONNECT if str(benv.get(k)) != ("1" if connect else "0")]
        for k in ("BN_YOUTUBE_REAL_TRANSPORT", "BN_LIVE_PUBLISHING", "BN_PROVIDER_REAL_ENABLED"):
            if str(benv.get(k)) != "0":
                v.append(f"P16 backend does not pin {k}=0 beside the connection switch")
    # P17 link checks and alert receivers (Mission 45, PROPOSED). ``guardian``: None = without the overlay, else switched on or off
    on = sorted(n for n, s in services.items() if GUARDIAN_EGRESS in _nets(s))
    if on != ([] if guardian is None or kind != "app" else ["worker-core"]) or (guardian is None and GUARDIAN_EGRESS in networks):
        v.append(f"P17 {GUARDIAN_EGRESS} belongs to the core worker in its own overlay, found {on}")
    for name, svc in services.items():
        senv = svc.get("environment") or {}
        if held := sorted(k for k in senv if k.startswith("BN_ALERT_")):
            if name not in ("backend", "worker-core", "watchdog", "watchdog-external") or guardian is None:
                v.append(f"P17 {name} receives {held}")
        if guardian is False and any(str(senv.get(k) or "0") != "0" for k in GUARDIAN_SWITCHES):
            v.append(f"P17 {name}: link checks or alerts are not off by default")
    # P19 the worker that reads approved websites (Mission 48, B-16, PROPOSED). ``research``: None = without the overlay, else on or off
    joined = sorted(n for n, s in services.items() if RESEARCH_EGRESS in _nets(s))
    if joined != ([] if research is None else ["worker-research"]) or (research is None and RESEARCH_EGRESS in networks):
        v.append(f"P19 {RESEARCH_EGRESS} belongs to the research worker in its own overlay, found {joined}")
    for name, svc in sorted(services.items()):
        senv = svc.get("environment") or {}
        for k in RESEARCH_SWITCHES:
            if k in senv and (research is None or name != "worker-research"):
                v.append(f"P19 {name} receives {k}")
    for net, prefix in BRIDGES.items():
        n = networks.get(net)
        if n is not None and ((n.get("driver_opts") or {}).get("com.docker.network.bridge.name") != f"{prefix}{env_name}" or n.get("enable_ipv6")):
            v.append(f"P19 {net} does not have the bridge {prefix}{env_name} without IPv6: the firewall rule would not find it")
    res = services.get("worker-research")
    if res is not None:
        rnets, renv = _nets(res), res.get("environment") or {}
        for other in ("backend", "frontend", "proxy"):
            if other in services and rnets & _nets(services[other]):
                v.append(f"P19 worker-research shares network(s) {sorted(rnets & _nets(services[other]))} with {other}")
        if rnets - internal != {RESEARCH_EGRESS}:
            v.append(f"P19 worker-research must have {RESEARCH_EGRESS} as its only way out, found {sorted(rnets - internal)}")
        if "research" not in (res.get("profiles") or []):
            v.append("P19 worker-research is not behind the profile 'research'")
        v += [f"P19 worker-research: {k} is not {int(bool(research))}" for k in RESEARCH_SWITCHES if str(renv.get(k)) != ("1" if research else "0")]
        v += [f"P19 worker-research does not pin {k}=0" for k in ("BN_LIVE_PUBLISHING", "BN_YOUTUBE_REAL_TRANSPORT") if str(renv.get(k)) != "0"]
        v += [f"P19 worker-research holds {k}" for k in RESEARCH_NEVER if renv.get(k)]
        if any(isinstance(x, dict) and x.get("type") == "volume" for x in res.get("volumes") or []):
            v.append("P19 worker-research has a volume of the application")
        if "research" in worker_main.ROLES and research:
            v += [f"P19 worker-research guard: {g}" for g in worker_main.guard("research", {k: str(x or "") for k, x in renv.items()})]
    # P10 production app host: every Temporal client presents its mTLS identity (Mission 39 lane I)
    if kind == "app" and env_name == "production":
        for name in ("backend", "worker-core", "worker-media", "worker-publisher", "worker-generation", "worker-research"):
            if name in services:
                env = services[name].get("environment") or {}
                missing = [k for k in worker_main.TLS_FILES if not env.get(k)]
                if missing:
                    v.append(f"P10 {name} (production) lacks Temporal mTLS settings {missing}")
    return v


def check_dockerfiles(root: Path = ROOT) -> list[str]:
    v: list[str] = []
    for rel, removed in (("apps/backend/Dockerfile", ("pip",)), ("apps/frontend/Dockerfile", ("npm", "corepack", "yarn"))):
        text = (root / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
        for m in re.finditer(r"^ARG (\w+_IMAGE)=(\S+)$", text, re.M):
            if "@sha256:" not in m.group(2):
                v.append(f"D1 {rel}: {m.group(1)} not pinned by digest")
        stages = set(re.findall(r"^FROM \S+ AS (\S+)$", text, re.M))  # another stage of the same file
        for m in re.finditer(r"^FROM (\S+)", text, re.M):
            ref = m.group(1)
            if ref != "scratch" and ref not in stages and not ref.startswith("${") and "@sha256:" not in ref:
                v.append(f"D1 {rel}: FROM {ref} not pinned by digest")
        final = text[text.rfind("\nFROM "):]
        # the second image of this file: what worker-media runs (deployment gap B2)
        media = re.search(r"^FROM \S+ AS media\n.*?(?=^FROM )", text, re.M | re.S)
        if rel.startswith("apps/backend/"):
            m = media.group(0) if media else ""
            if not re.search(r"^USER [1-9]\d*:[1-9]\d*$", m, re.M) or "HEALTHCHECK" not in m or "/usr/local/bin/pip*" not in m:
                v.append(f"D1 {rel}: the media stage needs a non-root USER, a HEALTHCHECK and no pip")
        users = re.findall(r"^USER (\S+)", final, re.M)
        if not users or users[-1].split(":")[0] in ("root", "0"):
            v.append(f"D1 {rel}: final stage has no non-root USER")
        if "HEALTHCHECK" not in final:
            v.append(f"D1 {rel}: final stage has no HEALTHCHECK")
        run_lines = " ".join(re.findall(r"^RUN ((?:[^\n]*\\\n)*[^\n]*)", final, re.M))
        # A distroless runtime base (digest-pinned, checked above) ships no package manager and no shell: there is
        # nothing to remove (Mission 37 lane A1, frontend on gcr.io/distroless/nodejs24-debian13).
        args = dict(re.findall(r"^ARG (\w+)=(\S+)$", text, re.M))
        base = re.match(r"\nFROM (\S+)", final)
        ref = base.group(1) if base else ""
        ref = args.get(ref[2:-1], ref) if ref.startswith("${") and ref.endswith("}") else ref
        if ref.startswith("gcr.io/distroless/") and "@sha256:" in ref:
            continue
        for pm in removed:
            if f"/usr/local/bin/{pm}" not in run_lines:
                v.append(f"D1 {rel}: runtime stage does not remove {pm}")
    return v


# ---- rendering ------------------------------------------------------------------------------------------------
def render_env(template: Path, tmp: Path, extra: list[Path] = ()) -> Path:
    """Template(s) -> env file with placeholder files/dirs for every *_FILE / *_DIR / file path variable."""
    out = tmp / (template.name + ".rendered")
    lines: list[str] = []
    for tpl in (template, *extra):
        for line in tpl.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            k, _, val = line.partition("=")
            if k.endswith("_FILE") or k in ("BN_CADDYFILE",):
                p = tmp / f"{k}.placeholder"
                p.write_text("", encoding="utf-8")
                lines.append(f"{k}={p.as_posix()}")
            elif k.endswith("_DIR"):
                d = tmp / f"{k}.d"
                d.mkdir(exist_ok=True)
                lines.append(f"{k}={d.as_posix()}")
            else:
                lines.append(f"{k}={val}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def compose_config(files: list[Path], env_file: Path, profiles: list[str]) -> dict[str, Any]:
    cmd = ["docker", "compose"]
    for f in files:
        cmd += ["-f", str(f)]
    cmd += ["--env-file", str(env_file)]
    for p in profiles:
        cmd += ["--profile", p]
    cmd += ["config", "--format", "json"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"compose render failed for {[f.name for f in files]}: {r.stderr.strip()[:500]}")
    return json.loads(r.stdout)


def filled_secrets_violations(files: list[Path], env_file: Path, profiles: list[str], tmp: Path) -> list[str]:
    """P13: with EVERY name of app.env.example filled in (fake values), each worker that loads the file still passes its
    role guard, and the API still gets the names that are withheld from the workers. One render per media store."""
    text = (DEPLOY / "secrets" / "app.env.example").read_text(encoding="utf-8")
    names = sorted(set(re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=$", text, re.M)))
    app, conf = tmp / "BN_APP_SECRETS_FILE.placeholder", tmp / "BN_BACKEND_CONFIG_FILE.placeholder"
    web = tmp / "BN_WEB_SECRETS_FILE.placeholder"  # the API's own file: a worker that got it would fail its guard below
    v: list[str] = [] if len(names) >= 10 else [f"P13 app.env.example names not recognised ({len(names)})"]
    try:
        for store, other in (("s3", "CLOUDINARY_"), ("cloudinary", "BN_MEDIA_S3_")):
            held = [n for n in names if not n.startswith(other)]
            app.write_text("".join(f"{n}={'x' * 40}\n" for n in held), encoding="utf-8")
            web.write_text(f"{worker_main.WEB_KEYBOX}={'x' * 40}\n", encoding="utf-8")
            conf.write_text(f"BN_MEDIA_STORE_BACKEND={store}\nBN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts\n",
                            encoding="utf-8")
            services = compose_config(files, env_file, profiles)["services"]
            for name, role in (("worker-core", "core"), ("worker-publisher", "publisher"), ("worker-research", "research")):
                if name not in services:
                    continue
                env = {k: str(x or "") for k, x in (services[name].get("environment") or {}).items()}
                if role == "research":
                    v += [f"P13 {name} receives {n}, which it must not hold" for n in RESEARCH_NEVER if env.get(n)]
                    if role not in worker_main.ROLES:
                        continue  # the check of a tree that holds only the deployment files
                    env.update(dict.fromkeys(RESEARCH_SWITCHES, "1"))
                v += [f"P13 {name} receives {n}, which it must not hold" for n in held if env.get(n)
                      and n.startswith(("BN_TOMBSTONE_", "BN_IDP_", "CLOUDINARY_", "OPENAI_",
                                         "ELEVENLABS_", "HEYGEN_", "YOUTUBE_"))]
                if role == "publisher":  # its own switch and key are off in the template on purpose
                    env.update({worker_main.PUBLISHER_ENABLED_ENV: "1", worker_main.VAULT_KEY: "x" * 40})
                v += [f"P13 {name} ({store}, secrets filled in): {g}" for g in worker_main.guard(role, env)]
            api = services["backend"].get("environment") or {}
            v += [f"P13 backend does not receive {n}" for n in (*held, worker_main.WEB_KEYBOX) if not api.get(n)]
    finally:
        for f in (app, conf, web):
            f.write_text("", encoding="utf-8")
    return v


def generation_key_violations(files: list[Path], env_file: Path, profiles: list[str], tmp: Path) -> list[str]:
    """P16 with fake values in the worker's own secrets file and every switch on: only this worker receives the keys, and it
    accepts them. It orders nothing by that: the database asks for the approval of two people and for a budget."""
    text = (DEPLOY / "secrets" / "generation.env.example").read_text(encoding="utf-8")
    names = re.findall(r"^([A-Z][A-Z0-9_]+)=$", text, re.M)
    v = [] if sorted(names) == sorted((*worker_main.GENERATION_CREDENTIALS, worker_main.KEYBOX)) else [f"P16 generation.env.example names {names}"]
    own, on = tmp / "BN_GENERATION_SECRETS_FILE.placeholder", tmp / "generation-on.env"
    from brain_nexus.connectors import keybox

    fake = {worker_main.KEYBOX: "11" * 32}
    own.write_text("".join(f"{n}={fake.get(n, 'x' * 40)}\n" for n in names), encoding="utf-8")
    on.write_text(env_file.read_text(encoding="utf-8") + "BN_GENERATION_WORKER_ENABLED=1\nBN_GENERATION_REAL_ENABLED=1\n"
                  "BN_CLIENT_SPENDING_ENABLED=1\n", encoding="utf-8")
    try:
        services = compose_config(files, on, profiles)["services"]
    finally:
        own.write_text("", encoding="utf-8")
    for name, s in sorted(services.items()):
        env = {k: str(x or "") for k, x in (s.get("environment") or {}).items()}
        got = [n for n in names if env.get(n)]
        if name != "worker-generation":
            v += [f"P16 {name} receives {n}" for n in got]
            if (env.get("BN_PROVIDER_REAL_ENABLED") or "0") != "0":
                v.append(f"P16 {name} is switched to real calls together with the generation worker")
            continue
        v += [f"P16 {name} does not receive {n}" for n in names if n not in got]
        refused = worker_main.guard("generation", {**env, keybox.PUBLIC_ENV["generation"]: keybox.public_of(bytes.fromhex(fake[worker_main.KEYBOX])).hex()})
        if refused:
            v.append(f"P16 {name} refuses its own settings: {refused}")
    return v


def template_paths_outside_repo() -> list[str]:
    v = []
    for tpl in [DEPLOY / "deploy.env.example", DEPLOY / "deploy.production.env.example",
                *sorted(TOPO.glob("*.env.example"))]:
        for line in tpl.read_text(encoding="utf-8").splitlines():
            k, _, val = line.partition("=")
            if (k.endswith("_FILE") or k.endswith("_DIR")) and not line.startswith("#"):
                if not val.startswith(("/etc/", "/var/", "/run/", "/srv/")):
                    v.append(f"P6 {tpl.name}: {k} must point outside the repository (/etc, /var, /run, /srv)")
    return v


def run_all() -> dict[str, Any]:
    report: dict[str, Any] = {"combinations": [], "violations": []}
    if shutil.which("docker") is None:
        raise RuntimeError("docker is not available")
    with tempfile.TemporaryDirectory(prefix="bn-topology-") as t:
        tmp = Path(t)
        base = DEPLOY / "compose.yml"
        workers, proxy, dbtls = TOPO / "compose.workers.yml", TOPO / "compose.proxy.yml", TOPO / "compose.db-tls.yml"
        profiles = ["migrate", "bundled-db", "bundled-temporal", "temporal-setup"]
        for env_tpl, env_name in (("deploy.env.example", "staging"), ("deploy.production.env.example", "production")):
            extra = [TOPO / "topology.env.example"]
            if env_name == "production":
                extra.append(TOPO / "topology.production.env.example")
            env = render_env(DEPLOY / env_tpl, tmp, extra)
            mtls = [TOPO / "compose.workers-mtls.yml"] if env_name == "production" else []
            for label, files in (("app: compose + workers", [base, workers, *mtls]),
                                 ("app: compose + workers + proxy + db-tls", [base, workers, *mtls, proxy, dbtls])):
                cfg = compose_config(files, env, profiles)
                found = check_project(cfg, kind="app", env_name=env_name)
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                               "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # the publishing worker (Mission 44): rendered with its profile, which no default command names
            label = "app: compose + workers + publisher (profile)"
            cfg = compose_config([base, workers, *mtls, TOPO / "compose.publisher.yml"], env, [*profiles, "publisher"])
            found = check_project(cfg, kind="app", env_name=env_name)
            if "worker-publisher" not in cfg["services"]:
                found.append("P11 worker-publisher is not in the rendered project")
            found += filled_secrets_violations([base, workers, *mtls, TOPO / "compose.publisher.yml"], env,
                                               [*profiles, "publisher"], tmp)
            report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                           "violations": found})
            report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # uploads by the application (opt-in overlay, PROPOSED), together with connecting: off as rendered, then on with its keys filled in
            for on in (False, True):
                label = f"app: compose + workers + YouTube uploads (opt-in, {'on' if on else 'off'})"
                penv, text, filled = tmp / f"pub-{env_name}.env", env.read_text(encoding="utf-8"), {}
                for var, tpl in (("BN_PUBLISHER_SECRETS_FILE", "publisher.env.example"), ("BN_YOUTUBE_CONNECT_SECRETS_FILE", "youtube-connect.env.example")):
                    names = filled[var] = re.findall(r"^([A-Z][A-Z0-9_]+)=$", (DEPLOY / "secrets" / tpl).read_text(encoding="utf-8"), re.M)
                    keys = tmp / f"{var}.uploads"
                    keys.write_text("".join(f"{n}={('7' * 64) if n.endswith('_KEYBOX_SECRET') else 'x' * 40}\n" for n in names) if on else "", encoding="utf-8")
                    text += f"{var}={keys.as_posix()}\n"
                penv.write_text(text + ("".join(f"{k}=1\n" for k in (*worker_main.CONNECT_ENVS, PUBLISH_SWITCH, *CHANNEL_PUBLISH, "BN_PUBLISHER_WORKER_ENABLED")) if on else ""), encoding="utf-8")
                pfiles = [base, workers, *mtls, TOPO / "compose.publisher.yml", TOPO / "compose.youtube-connect.yml", TOPO / "compose.youtube-publish.yml"]
                cfg = compose_config(pfiles, penv, [*profiles, "publisher"])
                # P6 looks for values written into the compose files; these come from their own files
                found = [x for x in check_project(cfg, kind="app", env_name=env_name, connect=on, publish=on)
                         if not (x.startswith("P6 ") and any(f"secret-like {n} " in x for ns in filled.values() for n in ns))]
                got = {n: cfg["services"].get(n, {}).get("environment") or {} for n in ("backend", "worker-publisher")}
                found += [f"P18 {n} does not get the switch" for n, e in got.items() if not {PUBLISH_SWITCH, *CHANNEL_PUBLISH} <= e.keys()]
                found += [f"P18 worker-publisher does not receive {n}" for n in filled["BN_PUBLISHER_SECRETS_FILE"] if on and not got["worker-publisher"].get(n)]
                if on:
                    from brain_nexus.connectors import keybox

                    pair = {keybox.PUBLIC_ENV["publisher"]: keybox.public_of(bytes.fromhex("7" * 64)).hex()}  # both halves come from make_server_files.example.py
                    found += [f"P18 worker-publisher guard: {g}" for g in worker_main.guard("publisher", {**{k: str(x) for k, x in got["worker-publisher"].items()}, **pair})]
                if "worker-publisher" in compose_config(pfiles, penv, profiles)["services"]:
                    found.append("P18 worker-publisher starts without its profile")
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]), "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # automatic collection (Mission 48, B-16, PROPOSED): off as rendered, then on; alone, and beside everything else that may be on
            rfiles = [base, workers, *mtls, TOPO / "compose.research.yml"]
            for on in (False, True):
                label = f"app: compose + workers + research (opt-in, {'on' if on else 'off'})"
                renv = tmp / f"research-{env_name}.env"
                renv.write_text(env.read_text(encoding="utf-8") + (f"BN_RESEARCH_COLLECTION={int(on)}\n"), encoding="utf-8")
                cfg = compose_config(rfiles, renv, [*profiles, "research"])
                found = check_project(cfg, kind="app", env_name=env_name, research=on)
                if "worker-research" not in cfg["services"]:
                    found.append("P19 worker-research is not in the rendered project")
                if "worker-research" in compose_config(rfiles, renv, profiles)["services"]:
                    found.append("P19 worker-research starts without its profile")
                found += [f"P19 {n} does not learn whether collection is on" for n in ("backend", "worker-core", "worker-research")
                          if (cfg["services"].get(n, {}).get("environment") or {}).get("BN_RESEARCH_COLLECTION") != str(int(on))]
                found += filled_secrets_violations(rfiles, renv, [*profiles, "research"], tmp)
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]), "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # the worker for real AI content (Mission 45, PROPOSED): its profile is in no default command
            label = "app: compose + workers + generation (profile)"
            gfiles = [base, workers, *mtls, TOPO / "compose.generation.yml"]
            cfg = compose_config(gfiles, env, [*profiles, "generation"])
            found = check_project(cfg, kind="app", env_name=env_name)
            if "worker-generation" not in cfg["services"]:
                found.append("P16 worker-generation is not in the rendered project")
            if "worker-generation" in compose_config(gfiles, env, profiles)["services"]:
                found.append("P16 worker-generation starts without its profile")
            found += generation_key_violations(gfiles, env, [*profiles, "generation"], tmp)
            report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                           "violations": found})
            report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # the managed media store (opt-in overlay), with its three keys filled in (fake values)
            menv, keys = tmp / f"media-{env_name}.env", tmp / "BN_MEDIA_SECRETS_FILE.placeholder"
            keys.write_text("".join(f"{n}={'x' * 40}\n" for n in worker_main.MEDIA_CLOUDINARY_CREDENTIALS), encoding="utf-8")
            menv.write_text(env.read_text(encoding="utf-8") + f"BN_MEDIA_SECRETS_FILE={keys.as_posix()}\n", encoding="utf-8")
            names = worker_main.MEDIA_CLOUDINARY_CREDENTIALS
            cl, pub = TOPO / "compose.cloudinary.yml", TOPO / "compose.publisher.yml"
            clgen = [TOPO / "compose.generation.yml", cl, TOPO / "compose.cloudinary-generation.yml"]  # the order of install.example.sh
            for label, files, prof in (("app: compose + workers + publisher + Cloudinary (opt-in)", [base, workers, *mtls, pub, cl], "publisher"),
                                       ("app: compose + workers + generation + Cloudinary (opt-in)", [base, workers, *mtls, *clgen], "generation")):
                cfg = compose_config(files, menv, [*profiles, prof])
                # P6 looks for values written into the compose files; these three come from their own file
                found = [x for x in check_project(cfg, kind="app", env_name=env_name, cloudinary=True)
                         if not (x.startswith("P6 ") and any(f"secret-like {n} " in x for n in names))]
                if prof == "generation":
                    found += generation_key_violations(files, menv, [*profiles, prof], tmp)
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                               "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            keys.write_text("", encoding="utf-8")
            # connecting YouTube channels (opt-in overlay, PROPOSED): off as rendered, then switched on with its keys filled in
            for on in (False, True):
                label = f"app: compose + workers + YouTube connection (opt-in, {'on' if on else 'off'})"
                yenv, keys = tmp / f"yt-{env_name}.env", tmp / "BN_YOUTUBE_CONNECT_SECRETS_FILE.placeholder"
                text = (DEPLOY / "secrets" / "youtube-connect.env.example").read_text(encoding="utf-8")
                names = re.findall(r"^([A-Z][A-Z0-9_]+)=$", text, re.M)
                keys.write_text("".join(f"{n}={'x' * 40}\n" for n in names) if on else "", encoding="utf-8")
                yenv.write_text(env.read_text(encoding="utf-8") + f"BN_YOUTUBE_CONNECT_SECRETS_FILE={keys.as_posix()}\n"
                                + ("".join(f"{k}=1\n" for k in worker_main.CONNECT_ENVS) if on else ""), encoding="utf-8")
                cfg = compose_config([base, workers, *mtls, TOPO / "compose.youtube-connect.yml"], yenv, profiles)
                # P6 looks for values written into the compose files; these come from their own file
                found = [x for x in check_project(cfg, kind="app", env_name=env_name, connect=on)
                         if not (x.startswith("P6 ") and any(f"secret-like {n} " in x for n in names))]
                got = cfg["services"]["backend"].get("environment") or {}
                if CONNECT_ONLY[0] not in got:
                    found.append("P16 the backend does not get the switch")
                found += [f"P16 backend does not receive {n}" for n in names if on and not got.get(n)]
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                               "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # link checks and alert receivers (opt-in overlay, PROPOSED): off as rendered, then switched on with values filled in
            for on in (False, True):
                label = f"app: compose + workers + Guardian way out (opt-in, {'on' if on else 'off'})"
                genv, keys = tmp / f"guardian-{env_name}.env", tmp / "BN_GUARDIAN_SECRETS_FILE.placeholder"
                text = (DEPLOY / "secrets" / "guardian.env.example").read_text(encoding="utf-8")
                names = re.findall(r"^([A-Z][A-Z0-9_]+)=$", text, re.M)
                keys.write_text("".join(f"{n}={'x' * 40}\n" for n in names) if on else "", encoding="utf-8")
                genv.write_text(env.read_text(encoding="utf-8") + f"BN_GUARDIAN_SECRETS_FILE={keys.as_posix()}\n"
                                + ("".join(f"{n}=1\n" for n in GUARDIAN_SWITCHES) if on else ""), encoding="utf-8")
                cfg = compose_config([base, workers, *mtls, TOPO / "compose.guardian-egress.yml"], genv, profiles)
                found = check_project(cfg, kind="app", env_name=env_name, guardian=on)
                for name in ("backend", "worker-core"):
                    got = cfg["services"][name].get("environment") or {}
                    found += [f"P17 {name} does not receive {n}" for n in (*GUARDIAN_SWITCHES, *(names if on else ())) if not got.get(n)]
                got = cfg["services"]["watchdog"].get("environment") or {}  # it tells people itself when the application is gone
                found += [f"P17 watchdog does not receive {n}" for n in (GUARDIAN_SWITCHES[1], *(names if on else ())) if not got.get(n)]
                if _nets(cfg["services"]["watchdog"]) != {"edge"}:
                    found.append("P17 the watchdog left its network")
                report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                               "violations": found})
                report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            # the sign-in provider (opt-in overlay, PROPOSED), on top of the full application host
            label = "app: compose + workers + proxy + db-tls + sign-in provider (opt-in)"
            ienv = render_env(TOPO / "idp.env.example", tmp)
            keys = tmp / "BN_IDP_PEOPLE_SECRETS_FILE.placeholder"  # its one secret filled in (fake value)
            keys.write_text(f"BN_IDP_PEOPLE_SECRET={'x' * 40}\n", encoding="utf-8")
            ienv.write_text(env.read_text(encoding="utf-8") + ienv.read_text(encoding="utf-8")
                            + f"BN_IDP_PEOPLE_SECRETS_FILE={keys.as_posix()}\n", encoding="utf-8")
            cfg = compose_config([base, workers, *mtls, proxy, dbtls, TOPO / "compose.idp.yml"], ienv, profiles)
            # P6 looks for values written into the compose files; this one comes from its own file
            found = [x for x in check_project(cfg, kind="app", env_name=env_name)
                     if not (x.startswith("P6 ") and "secret-like BN_IDP_PEOPLE_SECRET " in x)]
            if not (cfg["services"]["backend"].get("environment") or {}).get("BN_IDP_PEOPLE_SECRET"):
                found.append("P15 the API does not receive the secret of its account that manages people")
            if "idp" not in cfg["services"]:
                found.append("P15 idp is not in the rendered project")
            realm = [str(x.get("source")) for x in cfg["services"].get("idp", {}).get("volumes") or []
                     if str(x.get("target")).endswith("/import/realm.json")]
            if len(realm) != 1 or not Path(realm[0]).is_file():  # Docker would mount an empty directory instead
                found.append("P15 idp does not mount the committed realm (infra/deploy/idp/realm.json)")
            report["combinations"].append({"name": f"{label} ({env_name})", "services": sorted(cfg["services"]),
                                           "violations": found})
            report["violations"] += [f"[{label} ({env_name})] {x}" for x in found]
            if env_name == "staging":
                # compose.yml alone (single host, no overlays): every service running the backend image other than
                # the backend must declare its own healthcheck on its own port (watchdog: :8090, Mission 37 lane A1).
                cfg = compose_config([base], env, profiles)
                found = []
                wd = cfg["services"].get("watchdog", {})
                probe = " ".join(map(str, (wd.get("healthcheck") or {}).get("test") or []))
                if ":8090" not in probe:
                    found.append("P5 watchdog healthcheck does not probe its own :8090 status page")
                report["combinations"].append({"name": "app: compose only, watchdog check (staging)",
                                               "services": sorted(cfg["services"]), "violations": found})
                report["violations"] += [f"[compose only (staging)] {x}" for x in found]
        for env_name in ("staging", "production"):
            env = render_env(TOPO / "media-host.env.example", tmp)
            text = env.read_text(encoding="utf-8").replace("BN_DEPLOY_ENV=staging", f"BN_DEPLOY_ENV={env_name}")
            env.write_text(text, encoding="utf-8")
            mesh = next(x.split("=", 1)[1] for x in text.splitlines() if x.startswith("BN_MESH_BIND_ADDR="))
            cfg = compose_config([TOPO / "compose.media-host.yml"], env, [])
            found = check_project(cfg, kind="media-host", mesh_addr=mesh, env_name=env_name)
            report["combinations"].append({"name": f"media host ({env_name})", "services": sorted(cfg["services"]),
                                           "violations": found})
            report["violations"] += [f"[media host ({env_name})] {x}" for x in found]
        for on in (False, True):  # messages to people: off as rendered, then switched on with values filled in
            label = f"watchdog host{', alerts on' if on else ''}"
            env, keys = render_env(TOPO / "watchdog-host.env.example", tmp), tmp / "watchdog-alerts.placeholder"
            names = re.findall(r"^([A-Z][A-Z0-9_]+)=$", (DEPLOY / "secrets" / "watchdog-alerts.env.example").read_text(encoding="utf-8"), re.M)
            keys.write_text("".join(f"{n}={'x' * 40}\n" for n in names) if on else "", encoding="utf-8")
            text = re.sub(r"(?m)^BN_WATCHDOG_ALERTS_FILE=.*$", lambda _: f"BN_WATCHDOG_ALERTS_FILE={keys.as_posix()}", env.read_text(encoding="utf-8"))
            env.write_text(text.replace("BN_ALERT_DELIVERY_ENABLED=0", f"BN_ALERT_DELIVERY_ENABLED={int(on)}"), encoding="utf-8")
            cfg = compose_config([TOPO / "compose.watchdog-host.yml"], env, [])
            found = check_project(cfg, kind="watchdog-host", guardian=on)
            got = cfg["services"]["watchdog-external"].get("environment") or {}
            found += [f"P17 watchdog-external does not receive {n}" for n in (GUARDIAN_SWITCHES[1], *(names if on else ())) if not got.get(n)]
            report["combinations"].append({"name": label, "services": sorted(cfg["services"]), "violations": found})
            report["violations"] += [f"[{label}] {x}" for x in found]
    for x in check_dockerfiles() + template_paths_outside_repo():
        report["violations"].append(x)
    report["dockerfiles_checked"] = ["apps/backend/Dockerfile", "apps/frontend/Dockerfile"]
    report["exceptions"] = EXCEPTIONS
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        rep = run_all()
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"topology check: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(rep, indent=2))
    else:
        for c in rep["combinations"]:
            status = "OK" if not c["violations"] else f"{len(c['violations'])} violation(s)"
            print(f"topology: {c['name']}: {len(c['services'])} services, {status}")
        for x in rep["violations"]:
            print(f"  VIOLATION {x}")
        print(f"topology: {'OK' if not rep['violations'] else 'FAILED'} "
              f"({len(rep['combinations'])} combinations, Dockerfiles checked, "
              f"{sum(len(x) for x in EXCEPTIONS.values())} documented exceptions)")
    return 0 if not rep["violations"] else 1


if __name__ == "__main__":
    sys.exit(main())
