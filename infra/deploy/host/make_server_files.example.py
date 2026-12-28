"""Fills the server configuration of Brain Nexus from the templates of the release, for one environment.

  python make_server_files.py production            (or: staging)

Reads  owner-values.<env>.env   what only the owner knows (names in the file say where each comes from)
Writes <env>/etc-brain-nexus/   the files as they belong into /etc/brain-nexus on the server
Keeps  <env>/internal-secrets.env   made once with a secure random source, never made again, never printed

Prints names only, never a value. Never reads or changes the .env of the application. Existing keys stay as they are.
"""
import os, re, secrets, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = next((p for p in HERE.parents if (p / "infra/deploy/compose.yml").is_file()), HERE.parents[2] / "Projects" / "brainnexus")
HERE = Path(os.environ.get("BN_SERVER_FILES_DIR") or HERE)
D = REPO / "infra" / "deploy"
LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def read(p):
    out = {}
    if p.is_file():
        for l in p.read_text(encoding="utf-8-sig").splitlines():
            m = LINE.match(l)
            if m and not l.lstrip().startswith("#"):
                out[m[1]] = m[2].strip()
    return out


def template(*names):
    return "\n".join((D / n).read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") for n in names) + "\n"


def fill(text, values, *, add=True):
    """Puts values into a template: a line NAME=... or a switched-off '# NAME=...' becomes NAME=value (first one only)."""
    lines, left = text.split("\n"), dict(values)
    for want in (r"^{}=", r"^#\s*{}="):
        for i, l in enumerate(lines):
            m = re.match(r"^(?:#\s*)?([A-Za-z_][A-Za-z0-9_]*)=", l)
            if m and m[1] in left and re.match(want.format(re.escape(m[1])), l):
                lines[i] = f"{m[1]}={left.pop(m[1])}"
    if left:
        if not add:
            raise SystemExit("not in the template: " + ", ".join(left))
        lines += ["# added for this server"] + [f"{k}={v}" for k, v in left.items()]
    return "\n".join(lines).rstrip("\n") + "\n"


def main(env):
    if env not in ("staging", "production"):
        raise SystemExit(__doc__)
    ov = HERE / f"owner-values.{env}.env"
    o = read(ov)
    root = HERE / env
    out = root / "etc-brain-nexus"
    (out / "secrets").mkdir(parents=True, exist_ok=True)
    (out / "proxy").mkdir(exist_ok=True)

    # ---- internal secrets: once
    f = root / "internal-secrets.env"
    s = read(f)
    want = ["BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_METRICS_TOKEN", "POSTGRES_PASSWORD",
            "TEMPORAL_POSTGRES_PWD", "KC_DB_PASSWORD", "KC_BOOTSTRAP_ADMIN_CLIENT_SECRET", "BN_IDP_CLIENT_SECRET_VALUE", "BN_YOUTUBE_TOKEN_KEY"]
    new = [k for k in want if not s.get(k)]
    if new:
        with f.open("a", encoding="utf-8", newline="\n") as h:
            if not s:
                h.write(f"# Internal secrets of the {env} server. Made on this computer. Never in Git, chat or mail.\n")
            for k in new:
                s[k] = secrets.token_hex(32)
                h.write(f"{k}={s[k]}\n")

    def v(k, default=""):
        return o.get(k) or default or f"REPLACE_{k}"
    host, auth = v("CONSOLE_HOST"), v("AUTH_HOST")
    led = v("LEDGER_S3_ENDPOINT")
    db = f"brain_nexus_{env}"

    # ---- deploy.env
    parts = ["deploy.production.env.example" if env == "production" else "deploy.env.example", "topology/topology.env.example",
             "topology/topology.production.env.example", "topology/idp.env.example"]
    deploy = fill(template(*parts), {
        "BN_DEPLOY_ENV": env, "BN_BACKEND_IMAGE": v("BACKEND_IMAGE"), "BN_FRONTEND_IMAGE": v("FRONTEND_IMAGE"), "BN_MEDIA_WORKER_IMAGE": v("MEDIA_IMAGE"),
        "BN_PG_HOST": "postgres", "BN_DB_NAME": db, "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": f"brain-nexus-{env}",
        "BN_OBJECTSTORE_ENDPOINT": re.sub(r"^https://", "", led).split("/")[0] + ("" if re.search(r":\d+$", led) else ":443"),
        "BN_TEMPORAL_TLS_SERVER_NAME": "temporal", "BN_TEMPORAL_RETENTION": v("TEMPORAL_RETENTION", "720h"),
        # caddy:2.11.9, digest read from Docker Hub on 28 December 2026
        "BN_CADDY_IMAGE": "caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7",
        "BN_PUBLIC_HOST": host, "BN_ACME_EMAIL": v("CERTIFICATE_EMAIL"), "BN_AUTH_HOST": auth, "BN_PUBLIC_ORIGIN": f"https://{host}",
        "BN_BACKUP_METRICS_HOST_DIR": "/var/lib/node_exporter/textfile",
        "BN_IDP_SMTP_HOST": o.get("SMTP_HOST", ""), "BN_IDP_SMTP_PORT": v("SMTP_PORT", "587"), "BN_IDP_SMTP_FROM": o.get("SMTP_FROM", "")})
    # ---- backend.config.env: the Keycloak block, the ledger of deletions, metrics
    cfg = template("backend.config.env.example")
    a, block, z = re.split(r"(?ms)^(# KEYCLOAK-BEGIN\n.*?^# KEYCLOAK-END\n)", cfg)
    block = re.sub(r"(?m)^# (BN_)", r"\1", block).replace("console.example.invalid", host).replace("auth.example.invalid", auth)
    cfg = a + block + fill(z, {
        "BN_TOMBSTONE_OFFHOST_BACKEND": "s3", "BN_TOMBSTONE_S3_ENDPOINT": led, "BN_TOMBSTONE_S3_BUCKET": v("LEDGER_S3_BUCKET"),
        "BN_TOMBSTONE_S3_REGION": v("LEDGER_S3_REGION"), "BN_METRICS_ENABLED": "1",
        "GOOGLE_REDIRECT_URI": f"https://{host}/oauth/youtube/callback", "BN_MANUAL_RELEASE_ENABLED": "0"})
    app = fill(template("secrets/app.env.example"), {
        **{k: s[k] for k in ("BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_METRICS_TOKEN", "BN_IDP_CLIENT_SECRET_VALUE")},
        "BN_PROTO_AUDIT_KEY_ID": f"audit-{env}-2026-12", "BN_TOMBSTONE_S3_ACCESS_KEY_ID": v("LEDGER_S3_KEY_ID"),
        "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY": v("LEDGER_S3_SECRET")}, add=False)
    # an administrator of its own: the owner of the tables has no login, and `provision` makes the application database itself
    pg = {"POSTGRES_USER": "brain_nexus_admin", "POSTGRES_PASSWORD": s["POSTGRES_PASSWORD"], "POSTGRES_DB": "postgres"}
    files = {
        "deploy.env": deploy, "backend.config.env": cfg, "secrets/app.env": app,
        "secrets/db-server.env": fill(template("secrets/db-server.env.example"), pg, add=False),
        "secrets/migration.env": fill(template("secrets/migration.env.example"), pg, add=False),
        "secrets/temporal.env": fill(template("secrets/temporal.env.example"), {"DB": "postgres12", "DB_PORT": "5432", "POSTGRES_USER": "temporal",
                                     "POSTGRES_PWD": s["TEMPORAL_POSTGRES_PWD"], "POSTGRES_SEEDS": "postgres"}, add=False),
        "secrets/idp.env": fill(template("secrets/idp.env.example"), {**{k: s[k] for k in ("KC_DB_PASSWORD", "KC_BOOTSTRAP_ADMIN_CLIENT_SECRET", "BN_IDP_CLIENT_SECRET_VALUE")},
                                "BN_IDP_SMTP_USER": o.get("SMTP_USER", ""), "BN_IDP_SMTP_PASSWORD": o.get("SMTP_PASSWORD", "")}, add=False),
        "secrets/frontend.env": template("secrets/frontend.env.example"),  # stays without values on purpose
        "secrets/metrics-token": s["BN_METRICS_TOKEN"] + "\n",
        # used by nothing until their gates are open; the owner's provider keys are NOT copied here
        "secrets/generation.env": template("secrets/generation.env.example"),
        "secrets/youtube-connect.env": fill(template("secrets/youtube-connect.env.example"), {"BN_YOUTUBE_TOKEN_KEY": s["BN_YOUTUBE_TOKEN_KEY"]}, add=False),
        "secrets/publisher.env": fill(template("secrets/publisher.env.example"), {"BN_YOUTUBE_TOKEN_KEY": s["BN_YOUTUBE_TOKEN_KEY"]}, add=False),
        "proxy/Caddyfile": template("proxy/Caddyfile.example"), "proxy/auth.caddy": template("proxy/auth.caddy.example"),
        "backup-recipients.txt": v("BACKUP_AGE_PUBLIC_KEY") + "\n",
        "backup.env": fill(template("backup/backup.env.example"), {
            "BN_DEPLOY_ENV": env, "BN_BACKUP_DRY_RUN": "0" if o.get("BACKUP_APPROVED_BY") else "1", "BN_BACKUP_PG_CONTAINER": f"brain-nexus-{env}-postgres-1",
            "BN_BACKUP_DATABASES": f'"{db} temporal temporal_visibility keycloak"', "BN_BACKUP_RCLONE_REMOTE": "offsite:" + v("BACKUP_BUCKET"),
            "BN_BACKUP_OBJECTSTORE_SOURCE": "", "BN_BACKUP_OBJECTSTORE_TARGET": "", "BN_BACKUP_APPROVED_BY": o.get("BACKUP_APPROVED_BY", ""),
            "BN_BACKUP_APPROVED_ON": o.get("BACKUP_APPROVED_ON", ""), "BN_BACKUP_REGION": o.get("BACKUP_REGION", ""), "BN_BACKUP_KEEP_DAYS": o.get("BACKUP_KEEP_DAYS", ""),
            "BN_BACKUP_VOLUMES": f'"brain-nexus-{env}-media brain-nexus-{env}-production-runs"'}),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    open_ = sorted({m for t in files.values() for l in t.split("\n") if not l.startswith("#") for m in re.findall(r"REPLACE_[A-Z0-9_]+", l)})
    print(f"{env}: {len(files)} files written to {out}")
    print("internal secrets made now: " + (", ".join(new) or "none, all kept"))
    print("still missing from the owner: " + (", ".join(x.removeprefix('REPLACE_') for x in open_) or "nothing"))
    if not o.get("SMTP_HOST"):
        print("no SMTP_HOST: allowed, but there are no invitation links by e-mail and no password recovery by e-mail")


main(sys.argv[1] if len(sys.argv) > 1 else "")
