"""Fills the server configuration of Brain Nexus from the templates of this release.

  python3 make_server_files.example.py /root/brain-nexus-setup/server.env      (install.example.sh files does this for you)

  python3 make_server_files.example.py /root/brain-nexus-setup/server.env --take-keys /root/brain-nexus-setup/old.env
     (install.example.sh keys): copies only the keys of outside services from an existing .env into empty lines of the form

Reads  the filled form: a copy of infra/deploy/server.env.example OUTSIDE the repository
Writes <folder of the form>/<env>/etc-brain-nexus/   the files as they belong into /etc/brain-nexus
Keeps  <folder of the form>/<env>/internal-secrets.env   made once with a secure random source, never made again

Prints names only, never a value. A value in the form wins over a made one. Ends with 3 while a required value is missing.
"""
import json, os, re, secrets, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
D = REPO / "infra" / "deploy"
LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def read(p):
    out = {}
    if p.is_file():
        for l in p.read_text(encoding="utf-8-sig").splitlines():
            m = LINE.match(l)
            if m and not l.lstrip().startswith("#"):
                v = m[2].strip()
                out[m[1]] = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v
    return out


def quoted(v):
    """Docker Compose reads $ and # in a value as commands: such a value goes between single quotes."""
    if not re.search(r"[\s$#'\"`\\]", v):
        return v
    if "'" in v:
        raise SystemExit("a value contains the sign ' which the settings files cannot hold: choose another password")
    return f"'{v}'"


def keybox_public(secret):
    """The public half of a box for provider keys: the web backend closes with it, only the program with the secret half opens (X25519, by OpenSSL)."""
    der = bytes.fromhex("302e020100300506032b656e04220420" + secret)
    try:
        r = subprocess.run(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"], input=der, capture_output=True)
    except FileNotFoundError:
        raise SystemExit("openssl is missing: install it (1.1.1 or newer)")
    if r.returncode or len(r.stdout) != 44:
        raise SystemExit("openssl could not make the public half of a box for provider keys: version 1.1.1 or newer is needed")
    return r.stdout[-32:].hex()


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


# What of a development .env has a place on a server. Everything else in it is a development value and stays behind.
KEYS = ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY", "HEYGEN_WEBHOOK_SECRET", "ELEVENLABS_VOICE_ID_EN", "ELEVENLABS_VOICE_ID_HI",
        "ELEVENLABS_MODEL_ID", "GOOGLE_PROJECT_ID", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "YOUTUBE_API_KEY",
        "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")


SWITCHES = ("BN_REAL_CONTENT_ENABLED", "BN_CLIENT_SPENDING_ENABLED", "BN_MANUAL_RELEASE_ENABLED", "BN_YOUTUBE_CONNECT_ENABLED", "BN_YOUTUBE_PUBLISH_ENABLED",
            "BN_TELEGRAM_CONNECT_ENABLED", "BN_TELEGRAM_PUBLISH_ENABLED", "BN_FACEBOOK_CONNECT_ENABLED", "BN_FACEBOOK_PUBLISH_ENABLED",
            "BN_CLOUDINARY_ENABLED", "BN_SUPER_ADMIN_PASSWORD_ONLY", "BN_RESEARCH_COLLECTION", "BN_ALERT_DELIVERY_ENABLED")
ALERTS = ("BN_ALERT_SENDER", "BN_ALERT_CHAT", "BN_ALERT_CHAT_SECOND", "BN_ALERT_WEBHOOK", "BN_ALERT_WEBHOOK_SECOND")
CLOUDINARY = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
# One box each for the generation worker, the web backend and the publisher worker (PROPOSED ADR-0085)
BOXES = ("PROVIDER", "WEB", "PUBLISHER")
# For real AI content, neither of them secret: the price list that people compare with the pages of the providers, and which providers are used
ACTIVATION = ("providers.json", "provider_gateway.json")
MANIFEST = ("release-manifest.json", "release-manifest.json.sig")   # for publishing and for the checks of a release on production


def activation(form, out, real):
    """Takes the files of <folder of the form>/activation. The two files stay for every update; a manifest of another release is not installed."""
    src, commit = form.parent / "activation", subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def load(name):
        try:
            return json.loads((src / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except ValueError:
            raise SystemExit(f"activation/{name} is not readable")
    m = load("release-manifest.json")
    fits = bool(m) and (m.get("source") or {}).get("commit") == commit
    if m and not fits:
        print("activation/release-manifest.json is of another release: not used")
    if real:
        if gone := [n for n in ACTIVATION if load(n) is None]:
            raise SystemExit("BN_REAL_CONTENT_ENABLED=1 needs in " + str(src) + ": " + ", ".join(gone))
    to = out / "generation"
    shutil.rmtree(to, ignore_errors=True)
    to.mkdir()
    for n in (*(ACTIVATION if real else ()), *(MANIFEST if fits else ())):
        if (src / n).is_file():
            shutil.copyfile(src / n, to / n)
    return fits, fits and (src / "release-manifest.json.sig").is_file()


def take_keys(form, old):
    f, src = Path(form), Path(old)
    if not f.is_file() or not src.is_file():
        raise SystemExit("needs the form and the existing .env")
    if any(REPO in p.resolve().parents for p in (f, src)):
        raise SystemExit("both files must lie outside the repository, or they could be committed")
    have, now, lines, took = read(src), read(f), f.read_text(encoding="utf-8-sig").splitlines(), []
    for k in KEYS:
        if have.get(k) and not now.get(k):
            at = [i for i, x in enumerate(lines) if x.startswith(k + "=")]
            if not at:
                raise SystemExit(f"the form has no line {k}=: take a new copy of infra/deploy/server.env.example")
            lines[at[-1]] = f"{k}={have[k]}"
            took.append(k)
    os.umask(0o077)
    tmp = f.with_name(f.name + ".new")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, f)
    print("taken into the form: " + (", ".join(took) or "nothing"))
    print("already filled, kept: " + (", ".join(k for k in KEYS if have.get(k) and k not in took) or "nothing"))
    print("empty in the existing .env: " + (", ".join(k for k in KEYS if k in have and not have[k]) or "nothing"))
    print("left behind (development values, or made new for this server): " + (", ".join(k for k in have if k not in KEYS) or "nothing"))
    return 0


def main(form):
    ov = Path(form).resolve()
    if not form or not ov.is_file():
        raise SystemExit(__doc__)
    if REPO in ov.parents:
        raise SystemExit("the filled form must lie outside the repository, or it could be committed")
    o = {k: x for k, x in read(ov).items() if x and "REPLACE_" not in x}
    known = set(read(D / "server.env.example"))
    if set(o) - known:
        raise SystemExit("not a name of the form: " + ", ".join(sorted(set(o) - known)))
    env = o.get("BN_DEPLOY_ENV", "")
    if env not in ("staging", "production"):
        raise SystemExit("BN_DEPLOY_ENV must be staging or production")
    if bad := [k for k in SWITCHES if o.get(k, "0") not in ("0", "1")]:
        raise SystemExit("must be 0 or 1: " + ", ".join(bad))
    on = {k: o.get(k, "0") for k in SWITCHES}
    for switch, three in (("BN_YOUTUBE_CONNECT_ENABLED", ("GOOGLE_PROJECT_ID", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")), ("BN_CLOUDINARY_ENABLED", CLOUDINARY)):
        if on[switch] == "1" and 0 < len(gone := [k for k in three if not o.get(k)]) < 3:  # all here, or all on the page Providers
            raise SystemExit("belong together, fill all three or none: missing " + ", ".join(gone))
    if on["BN_YOUTUBE_PUBLISH_ENABLED"] == "1" and on["BN_YOUTUBE_CONNECT_ENABLED"] != "1":
        raise SystemExit("BN_YOUTUBE_PUBLISH_ENABLED=1 needs BN_YOUTUBE_CONNECT_ENABLED=1: only a connected channel can receive a video")
    for x in ("TELEGRAM", "FACEBOOK"):
        if on[f"BN_{x}_PUBLISH_ENABLED"] == "1" and on[f"BN_{x}_CONNECT_ENABLED"] != "1":
            raise SystemExit(f"BN_{x}_PUBLISH_ENABLED=1 needs BN_{x}_CONNECT_ENABLED=1: only a connected channel can receive a post")
    publishes = "1" if any(on[f"BN_{x}_PUBLISH_ENABLED"] == "1" for x in ("YOUTUBE", "TELEGRAM", "FACEBOOK")) else "0"
    if on["BN_ALERT_DELIVERY_ENABLED"] == "1" and not (o.get("BN_ALERT_WEBHOOK") or (o.get("BN_ALERT_SENDER") and o.get("BN_ALERT_CHAT"))):
        raise SystemExit("BN_ALERT_DELIVERY_ENABLED=1 needs BN_ALERT_SENDER and BN_ALERT_CHAT (Telegram), or BN_ALERT_WEBHOOK")
    os.umask(0o077)
    staging, root = env == "staging", ov.parent / env
    out = root / "etc-brain-nexus"
    (out / "secrets").mkdir(parents=True, exist_ok=True)
    (out / "proxy").mkdir(exist_ok=True)

    manifest, signature = activation(ov, out, on["BN_REAL_CONTENT_ENABLED"] == "1")

    # ---- internal secrets: once
    f = root / "internal-secrets.env"
    s = read(f)
    want = ["BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_METRICS_TOKEN", "POSTGRES_PASSWORD",
            "POSTGRES_PWD", "KC_DB_PASSWORD", "KC_BOOTSTRAP_ADMIN_CLIENT_SECRET", "BN_IDP_CLIENT_SECRET_VALUE", "BN_YOUTUBE_TOKEN_KEY",
            "BN_IDP_PEOPLE_SECRET",
            *(f"BN_{x}_KEYBOX_SECRET" for x in BOXES)]
    for k in ("BN_PROTO_AUDIT_HMAC_KEY", "BN_YOUTUBE_TOKEN_KEY"):
        if o.get(k) and not re.fullmatch(r"(?:[0-9a-fA-F]{2}){32,}", o[k]):
            raise SystemExit(f"{k} must be 64 or more hexadecimal characters")
    if bool(o.get("BN_PROTO_AUDIT_HMAC_KEY")) != bool(o.get("BN_PROTO_AUDIT_KEY_ID")):
        raise SystemExit("BN_PROTO_AUDIT_HMAC_KEY and BN_PROTO_AUDIT_KEY_ID belong together: fill both or none")
    new = [k for k in want if not s.get(k) and not o.get(k)]
    if new:
        with f.open("a", encoding="utf-8", newline="\n") as h:
            if not s:
                h.write(f"# Internal secrets of the {env} server. Never in Git, chat or mail. Keep a copy in a password manager.\n")
            for k in new:
                s[k] = secrets.token_hex(32)
                h.write(f"{k}={s[k]}\n")
        f.chmod(0o600)
    s.update({k: o[k] for k in want if o.get(k)})
    # promote.example.sh: the key id of the staging installation goes along, or nobody could check its audit trail
    audit_id = o.get("BN_PROTO_AUDIT_KEY_ID") or s.get("BN_PROTO_AUDIT_KEY_ID") or f"audit-{env}-2026-12"

    # and what kind of server it was: the keys and media that were stored then keep their name (config/environment.py, installed_as)
    began = {"BN_INSTALLED_AS": s["BN_INSTALLED_AS"]} if s.get("BN_INSTALLED_AS") and not staging else {}

    missing = []

    def v(k, default=""):
        if not (o.get(k) or default):
            missing.append(k)
        return o.get(k) or default or f"REPLACE_{k}"
    images = {k: "" for k in ("BN_BACKEND_IMAGE", "BN_FRONTEND_IMAGE", "BN_MEDIA_WORKER_IMAGE")}
    if staging:  # built on that server, one name per release: the images of the release before stay for the way back
        rev = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True).stdout.strip()
        images = {k: f"brain-nexus-{n}:{rev or 'rc'}" for k, n in zip(images, ("backend", "frontend", "media"))}
    host, auth = v("BN_PUBLIC_HOST"), v("BN_AUTH_HOST")
    ledger = not staging or bool(o.get("BN_TOMBSTONE_S3_ENDPOINT"))  # production refuses to start without it
    led = v("BN_TOMBSTONE_S3_ENDPOINT") if ledger else "https://none.invalid"
    db = f"brain_nexus_{env}"

    # ---- deploy.env
    parts = ["deploy.production.env.example" if env == "production" else "deploy.env.example", "topology/topology.env.example",
             "topology/topology.production.env.example", "topology/idp.env.example"]
    deploy = fill(template(*parts), {
        "BN_DEPLOY_ENV": env, **{k: v(k, d) for k, d in images.items()},
        "BN_PG_HOST": "postgres", "BN_DB_NAME": db, "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": f"brain-nexus-{env}",
        "BN_OBJECTSTORE_ENDPOINT": re.sub(r"^https://", "", led).split("/")[0] + ("" if re.search(r":\d+$", led) else ":443"),
        "BN_TEMPORAL_TLS_SERVER_NAME": "temporal", "BN_TEMPORAL_RETENTION": v("BN_TEMPORAL_RETENTION", "720h"),
        # caddy:2.11.9, digest read from Docker Hub on 28 December 2026
        "BN_CADDY_IMAGE": "caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7",
        "BN_PUBLIC_HOST": host, "BN_ACME_EMAIL": v("BN_ACME_EMAIL"), "BN_AUTH_HOST": auth, "BN_PUBLIC_ORIGIN": f"https://{host}",
        "BN_BACKUP_METRICS_HOST_DIR": "/var/lib/node_exporter/textfile",
        "BN_GENERATION_WORKER_ENABLED": on["BN_REAL_CONTENT_ENABLED"], "BN_GENERATION_REAL_ENABLED": on["BN_REAL_CONTENT_ENABLED"],
        "BN_CLIENT_SPENDING_ENABLED": on["BN_CLIENT_SPENDING_ENABLED"], "BN_YOUTUBE_CONNECT_ENABLED": on["BN_YOUTUBE_CONNECT_ENABLED"],
        "BN_YOUTUBE_PUBLISH_ENABLED": on["BN_YOUTUBE_PUBLISH_ENABLED"], "BN_PUBLISHER_WORKER_ENABLED": publishes,
        **{k: on[k] for k in ("BN_TELEGRAM_CONNECT_ENABLED", "BN_TELEGRAM_PUBLISH_ENABLED", "BN_FACEBOOK_CONNECT_ENABLED", "BN_FACEBOOK_PUBLISH_ENABLED")},
        "BN_FACEBOOK_REDIRECT_URIS": f"https://{host}/oauth/facebook/callback",
        "BN_CLOUDINARY_ENABLED": on["BN_CLOUDINARY_ENABLED"],
        "BN_RESEARCH_COLLECTION": on["BN_RESEARCH_COLLECTION"], "BN_ALERT_DELIVERY_ENABLED": on["BN_ALERT_DELIVERY_ENABLED"],
        **({"BN_RELEASE_MANIFEST": "/run/brain-nexus/release-manifest.json",
            "BN_RELEASE_MANIFEST_FILE": "/etc/brain-nexus/generation/release-manifest.json"} if manifest else {}),
        **({"BN_RELEASE_MANIFEST_SIG_FILE": "/etc/brain-nexus/generation/release-manifest.json.sig"} if signature else {}),
        "BN_IDP_SMTP_HOST": o.get("BN_IDP_SMTP_HOST", ""), "BN_IDP_SMTP_PORT": v("BN_IDP_SMTP_PORT", "587"),
        "BN_IDP_SMTP_FROM": quoted(o.get("BN_IDP_SMTP_FROM", ""))})

    def given(*names):
        return {k: quoted(o[k]) for k in names if o.get(k)}
    # ---- backend.config.env: the Keycloak block, the ledger of deletions, metrics
    cfg = template("backend.config.env.example")
    a, block, z = re.split(r"(?ms)^(# KEYCLOAK-BEGIN\n.*?^# KEYCLOAK-END\n)", cfg)
    block = re.sub(r"(?m)^# (BN_)", r"\1", block).replace("console.example.invalid", host).replace("auth.example.invalid", auth)
    cfg = a + block + fill(z, {
        **({"BN_TOMBSTONE_OFFHOST_BACKEND": "s3", "BN_TOMBSTONE_S3_ENDPOINT": led, "BN_TOMBSTONE_S3_BUCKET": v("BN_TOMBSTONE_S3_BUCKET"),
            "BN_TOMBSTONE_S3_REGION": v("BN_TOMBSTONE_S3_REGION")} if ledger else {"BN_TOMBSTONE_OFFHOST_BACKEND": "off"}), "BN_METRICS_ENABLED": "1", **began,
        **({"BN_OIDC_MFA_EXEMPT_ROLES": '["platform_admin"]'} if on["BN_SUPER_ADMIN_PASSWORD_ONLY"] == "1" else {}),
        **{f"BN_{x}_KEYBOX_PUBLIC": keybox_public(s[f"BN_{x}_KEYBOX_SECRET"]) for x in BOXES},
        **given("GOOGLE_PROJECT_ID", "ELEVENLABS_VOICE_ID_EN", "ELEVENLABS_VOICE_ID_HI", "ELEVENLABS_MODEL_ID"),
        "GOOGLE_REDIRECT_URI": f"https://{host}/oauth/youtube/callback", "BN_MANUAL_RELEASE_ENABLED": on["BN_MANUAL_RELEASE_ENABLED"]})
    app = fill(template("secrets/app.env.example"), {
        **{k: s[k] for k in ("BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_METRICS_TOKEN", "BN_IDP_CLIENT_SECRET_VALUE")},
        "BN_PROTO_AUDIT_KEY_ID": audit_id, **given("HEYGEN_WEBHOOK_SECRET", "YOUTUBE_API_KEY"),
        **({k: quoted(v(k)) for k in ("BN_TOMBSTONE_S3_ACCESS_KEY_ID", "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY")} if ledger else {})}, add=False)
    # an administrator of its own: the owner of the tables has no login, and `provision` makes the application database itself
    pg = {"POSTGRES_USER": "brain_nexus_admin", "POSTGRES_PASSWORD": s["POSTGRES_PASSWORD"], "POSTGRES_DB": "postgres"}
    files = {
        "deploy.env": deploy, "backend.config.env": cfg, "secrets/app.env": app,
        "secrets/db-server.env": fill(template("secrets/db-server.env.example"), pg, add=False),
        "secrets/migration.env": fill(template("secrets/migration.env.example"), pg, add=False),
        "secrets/temporal.env": fill(template("secrets/temporal.env.example"), {"DB": "postgres12", "DB_PORT": "5432", "POSTGRES_USER": "temporal",
                                     "POSTGRES_PWD": s["POSTGRES_PWD"], "POSTGRES_SEEDS": "postgres"}, add=False),
        "secrets/idp.env": fill(template("secrets/idp.env.example"), {**{k: s[k] for k in ("KC_DB_PASSWORD", "KC_BOOTSTRAP_ADMIN_CLIENT_SECRET", "BN_IDP_CLIENT_SECRET_VALUE", "BN_IDP_PEOPLE_SECRET")},
                                **given("BN_IDP_SMTP_USER", "BN_IDP_SMTP_PASSWORD")}, add=False),
        "secrets/people.env": fill(template("secrets/people.env.example"), {"BN_IDP_PEOPLE_SECRET": s["BN_IDP_PEOPLE_SECRET"]}, add=False),
        "secrets/web.env": fill(template("secrets/web.env.example"), {"BN_WEB_KEYBOX_SECRET": s["BN_WEB_KEYBOX_SECRET"]}, add=False),
        "secrets/frontend.env": template("secrets/frontend.env.example"),  # stays without values on purpose
        "secrets/metrics-token": s["BN_METRICS_TOKEN"] + "\n",
        # read by nothing until their gates are open and their overlay is added to `bn`
        "secrets/generation.env": fill(template("secrets/generation.env.example"), {"BN_PROVIDER_KEYBOX_SECRET": s["BN_PROVIDER_KEYBOX_SECRET"],
                                       **given("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY")}, add=False),
        "secrets/media.env": fill(template("secrets/media.env.example"), given(*CLOUDINARY), add=False),
        "secrets/guardian.env": fill(template("secrets/guardian.env.example"), given(*ALERTS), add=False),
        "secrets/youtube-connect.env": fill(template("secrets/youtube-connect.env.example"), {"BN_YOUTUBE_TOKEN_KEY": s["BN_YOUTUBE_TOKEN_KEY"],
                                            **given("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")}, add=False),
        "secrets/publisher.env": fill(template("secrets/publisher.env.example"), {"BN_YOUTUBE_TOKEN_KEY": s["BN_YOUTUBE_TOKEN_KEY"],
                                      "BN_PUBLISHER_KEYBOX_SECRET": s["BN_PUBLISHER_KEYBOX_SECRET"],
                                      **(given("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET") if on["BN_YOUTUBE_PUBLISH_ENABLED"] == "1" else {})}, add=False),
        "proxy/Caddyfile": template("proxy/Caddyfile.example"), "proxy/auth.caddy": template("proxy/auth.caddy.example"),
        "backup-recipients.txt": v("BN_BACKUP_AGE_PUBLIC_KEY") + "\n",
        "backup.env": fill(template("backup/backup.env.example"), {
            "BN_DEPLOY_ENV": env, "BN_BACKUP_DRY_RUN": "0", "BN_BACKUP_PG_CONTAINER": f"brain-nexus-{env}-postgres-1",
            "BN_BACKUP_DATABASES": f'"{db} temporal temporal_visibility keycloak"', "BN_BACKUP_OBJECTSTORE_SOURCE": "", "BN_BACKUP_OBJECTSTORE_TARGET": "",
            **{k: v(k) for k in ("BN_BACKUP_RCLONE_REMOTE", "BN_BACKUP_APPROVED_BY", "BN_BACKUP_APPROVED_ON", "BN_BACKUP_REGION", "BN_BACKUP_KEEP_DAYS")},
            "BN_RESTORE_DRILL_REPO": str(REPO),
            "BN_BACKUP_VOLUMES": f'"brain-nexus-{env}-media brain-nexus-{env}-production-runs"'}),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"{env}: {len(files)} files written to {out}")
    print("internal secrets made now: " + (", ".join(new) or "none, all kept"))
    print("taken from the form: " + (", ".join(k for k in want if o.get(k)) or "no internal secret"))
    if not o.get("BN_IDP_SMTP_HOST"):
        print("no BN_IDP_SMTP_HOST: allowed, but there are no invitation links by e-mail and no password recovery by e-mail")
    if on["BN_YOUTUBE_CONNECT_ENABLED"] == "1" and not o.get("GOOGLE_CLIENT_ID"):
        print("no Google client in the form: a Super Admin enters it in the application (Guardian, Providers)")
    if on["BN_CLOUDINARY_ENABLED"] == "1" and not o.get(CLOUDINARY[0]):
        print("no Cloudinary keys in the form: a Super Admin enters them in the application (Guardian, Providers)")
    if not ledger:
        print("no BN_TOMBSTONE_S3_ENDPOINT: allowed with staging rules, required in production")
    print("switched on: " + (", ".join(k for k in SWITCHES if on[k] == "1") or "nothing: no real content, no spending, no publishing"))
    print("still missing: " + (", ".join(dict.fromkeys(missing)) or "nothing"))
    return 3 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[2] == "--take-keys":
        sys.exit(take_keys(sys.argv[1], sys.argv[3]))
    sys.exit(main(sys.argv[1] if len(sys.argv) == 2 else ""))
