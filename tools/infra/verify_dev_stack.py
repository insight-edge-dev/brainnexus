#!/usr/bin/env python3
"""Health + functional smoke checks for the LOCAL dev stack (infra/compose/compose.dev.yml).

Dev-only evidence: it never counts toward any gate (T19/T47/T50), contacts only 127.0.0.1,
and never prints secrets. Stdlib only; it drives containers through the docker CLI.

Usage: python tools/infra/verify_dev_stack.py [--out docs/h0/evidence/infra/04_verify_dev_stack.json]
Exit 0 only if every check passes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "infra" / "compose" / "compose.dev.yml"
ENV_FILE = ROOT / "infra" / "compose" / ".env"
NAMESPACE = "brain-nexus-dev"
BUCKET = "bn-dev-artifacts"
SERVICES = ("postgres", "temporal", "objectstore")


def load_env() -> dict[str, str]:
    env = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def compose(*args: str, stdin: str | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    cmd = ["docker", "compose", "-f", str(COMPOSE), "--env-file", str(ENV_FILE), *args]
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)


def http_status(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail[:300]})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail[:160]}" if detail else ""))

    def run(self, name: str, fn) -> None:
        try:
            ok, detail = fn()
        except Exception as e:  # a check crashing is a failure, never a skip
            ok, detail = False, f"{type(e).__name__}: {e}"
        self.add(name, ok, detail)


# ---------------------------------------------------------------- checks
def check_services_healthy():
    p = compose("ps", "--format", "json")
    if p.returncode:
        return False, p.stderr.strip()
    rows = [json.loads(l) for l in p.stdout.splitlines() if l.strip()]
    state = {r["Service"]: r.get("Health") or r.get("State") for r in rows}
    ok = all(state.get(s) == "healthy" for s in SERVICES)
    return ok, json.dumps(state)


def psql(env: dict, sql: str) -> subprocess.CompletedProcess:
    return compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-At",
                   "-U", env["POSTGRES_USER"], "-d", env["POSTGRES_DB"], stdin=sql)


def check_pg_version(env):
    p = psql(env, "SHOW server_version_num;")
    v = p.stdout.strip()
    return p.returncode == 0 and v.startswith("16"), f"server_version_num={v}"


def check_pgvector(env):
    p = psql(env, "SELECT extversion FROM pg_extension WHERE extname='vector';"
                  "SELECT round(('[1,2,3]'::vector <-> '[1,2,4]'::vector)::numeric, 3);")
    out = p.stdout.split()
    return p.returncode == 0 and len(out) == 2 and out[1] == "1.000", f"vector={out}"


# Forced-RLS probe: runs as a non-superuser role inside a transaction that is rolled back.
RLS_SQL = """
BEGIN;
CREATE ROLE bn_rls_probe NOLOGIN;
CREATE SCHEMA bn_probe;
CREATE TABLE bn_probe.items (tenant_id text NOT NULL, v int);
ALTER TABLE bn_probe.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE bn_probe.items FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON bn_probe.items
  USING (tenant_id = current_setting('app.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
GRANT USAGE ON SCHEMA bn_probe TO bn_rls_probe;
GRANT SELECT, INSERT ON bn_probe.items TO bn_rls_probe;
SET LOCAL ROLE bn_rls_probe;
SET LOCAL app.tenant_id = 'tenant-a';
INSERT INTO bn_probe.items VALUES ('tenant-a', 1);
SET LOCAL app.tenant_id = 'tenant-b';
INSERT INTO bn_probe.items VALUES ('tenant-b', 2);
SELECT 'visible_b=' || count(*) FROM bn_probe.items;
SET LOCAL app.tenant_id = 'tenant-a';
SELECT 'visible_a=' || count(*) FROM bn_probe.items;
INSERT INTO bn_probe.items VALUES ('tenant-b', 3);
"""


def check_forced_rls(env):
    # The final cross-tenant INSERT must be rejected by the WITH CHECK policy.
    p = psql(env, RLS_SQL)
    # psql exits on the error; the server rolls back the aborted transaction on disconnect.
    leftovers = psql(env, "SELECT count(*) FROM pg_roles WHERE rolname='bn_rls_probe';").stdout.strip()
    vis = dict(re.findall(r"(visible_[ab])=(\d+)", p.stdout))
    denied = "row-level security" in p.stderr
    ok = vis == {"visible_b": "1", "visible_a": "1"} and denied and p.returncode != 0 and leftovers == "0"
    return ok, f"visibility={vis} cross_tenant_insert_denied={denied} probe_role_left={leftovers}"


def check_temporal_health():
    p = compose("exec", "-T", "temporal", "temporal", "operator", "cluster", "health",
                "--address", "127.0.0.1:7233")
    return p.returncode == 0 and "SERVING" in p.stdout, p.stdout.strip() or p.stderr.strip()


def check_temporal_namespace():
    p = compose("exec", "-T", "temporal", "temporal", "operator", "namespace", "describe",
                "--namespace", NAMESPACE, "--address", "127.0.0.1:7233")
    return p.returncode == 0 and NAMESPACE in p.stdout, f"namespace {NAMESPACE} rc={p.returncode}"


def check_temporal_ui(env):
    code = http_status(f"http://127.0.0.1:{env.get('TEMPORAL_UI_PORT', '8233')}/")
    return code == 200, f"HTTP {code}"


def check_garage_status():
    p = compose("exec", "-T", "objectstore", "/garage", "status")
    return p.returncode == 0 and "HEALTHY NODES" in p.stdout.upper(), f"rc={p.returncode}"


def check_garage_admin_health(env):
    code = http_status(f"http://127.0.0.1:{env.get('GARAGE_ADMIN_PORT', '3903')}/health")
    return code == 200, f"HTTP {code}"


# --- S3 round trip with an ephemeral key (created and deleted here; secret never printed)
def _sigv4(method, host, path, region, ak, sk, body=b""):
    now = dt.datetime.now(dt.timezone.utc)
    amz, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    ph = hashlib.sha256(body).hexdigest()
    hdrs = {"host": host, "x-amz-content-sha256": ph, "x-amz-date": amz}
    signed = ";".join(sorted(hdrs))
    canon = "\n".join([method, path, "", *(f"{k}:{hdrs[k]}" for k in sorted(hdrs)), "", signed, ph])
    scope = f"{day}/{region}/s3/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = ("AWS4" + sk).encode()
    for part in (day, region, "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    hdrs["Authorization"] = f"AWS4-HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders={signed}, Signature={sig}"
    return hdrs


def check_s3_roundtrip(env):
    name = f"bn-verify-{uuid.uuid4().hex[:8]}"
    p = compose("exec", "-T", "objectstore", "/garage", "key", "create", name)
    ak = re.search(r"Key ID:\s*(GK\w+)", p.stdout)
    sk = re.search(r"Secret key:\s*(\w+)", p.stdout)
    if not (ak and sk):
        return False, "could not create ephemeral key"
    ak, sk = ak.group(1), sk.group(1)
    try:
        a = compose("exec", "-T", "objectstore", "/garage", "bucket", "allow", "--read", "--write",
                    BUCKET, "--key", ak)
        if a.returncode:
            return False, "bucket allow failed"
        port = env.get("S3_PORT", "3900")
        host, path = f"127.0.0.1:{port}", f"/{BUCKET}/verify/{name}.txt"
        body = f"bn dev smoke {name}".encode()
        results = []
        for method, data in (("PUT", body), ("GET", b""), ("DELETE", b"")):
            req = urllib.request.Request(f"http://{host}{path}", data=data or None, method=method,
                                         headers=_sigv4(method, host, path, "garage", ak, sk, data))
            with urllib.request.urlopen(req, timeout=10) as r:
                payload = r.read()
                results.append(r.status)
                if method == "GET" and payload != body:
                    return False, "GET payload mismatch"
        return results[0] == 200 and results[1] == 200 and results[2] in (200, 204), f"PUT/GET/DELETE={results}"
    finally:
        compose("exec", "-T", "objectstore", "/garage", "key", "delete", "--yes", ak)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs/h0/evidence/infra/04_verify_dev_stack.json"))
    args = ap.parse_args()
    env = load_env()
    rep = Report()
    try:
        engine = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                                capture_output=True, text=True, timeout=20)
        engine_ok = engine.returncode == 0 and bool(engine.stdout.strip())
        engine_detail = engine.stdout.strip() or engine.stderr.strip()
    except subprocess.TimeoutExpired:
        engine_ok, engine_detail = False, "docker info timed out"
    rep.add("docker engine reachable", engine_ok, engine_detail)
    if engine_ok:
        rep.run("compose services healthy", check_services_healthy)
        rep.run("postgres major version 16", lambda: check_pg_version(env))
        rep.run("pgvector extension + distance op", lambda: check_pgvector(env))
        rep.run("forced RLS isolates tenants, denies cross-tenant write", lambda: check_forced_rls(env))
        rep.run("temporal cluster health", check_temporal_health)
        rep.run(f"temporal namespace {NAMESPACE}", check_temporal_namespace)
        rep.run("temporal web UI reachable", lambda: check_temporal_ui(env))
        rep.run("garage node status", check_garage_status)
        rep.run("garage admin /health", lambda: check_garage_admin_health(env))
        rep.run("S3 PUT/GET/DELETE round trip (ephemeral key)", lambda: check_s3_roundtrip(env))
    passed = all(c["result"] == "PASS" for c in rep.checks)
    out = {
        "evidence_class": "local-dev-smoke",
        "counts_for_gate": False,
        "synthetic": False,
        "executed_by": "AI agent (requires human witness to be relied on)",
        "executed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "compose_file": "infra/compose/compose.dev.yml",
        "overall": "PASS" if passed else "FAIL",
        "checks": rep.checks,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"overall={out['overall']} -> {args.out}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
