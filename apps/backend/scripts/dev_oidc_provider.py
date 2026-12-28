"""DEVELOPMENT-ONLY loopback OpenID Connect provider for the local sandbox login demonstration (batch 8 lane D).

NOT an identity provider for any real use: no passwords, synthetic identities only, a fresh RSA key per process.
It exists so the vendor-neutral OIDC login (``core.oidc``) can be demonstrated end to end on one machine without
contacting any external service.

Refuses to start when ``BN_ENV`` is staging/production, and refuses any bind address that is not loopback
(127.0.0.1, localhost). Endpoints: discovery, JWKS, ``/authorize`` (authorization code + PKCE S256 only; an HTML
page lists the synthetic users, or ``login_hint=<user id>`` selects one), ``/token`` (public client, single-use
codes, verifier checked), ``/logout`` (RP-initiated logout; only allowlisted post-logout URIs are followed).

Synthetic users (ids are also the ``login_hint`` values; subjects are fixed, synthetic strings):

  dev-admin           groups bn-admins                   amr pwd+mfa  -> tenant_admin (tenant-wide membership)
  dev-operator        groups bn-publishers,bn-approvers  amr pwd+mfa  -> operator; may approve others' items only
  dev-approver        groups bn-approvers                amr pwd+mfa  -> independent approver with MFA
  dev-approver-nomfa  groups bn-approvers                amr pwd      -> approver role withheld (no MFA)
  dev-suspended       groups bn-publishers               amr pwd+mfa  -> seeded as suspended: login refused
  dev-platform-admin  groups bn-platform-admins          amr pwd+mfa  -> platform_admin (Super Admin portal; operator
                                                                         tenant, tenant-wide; Mission 41 lane I)
  dev-client-viewer   groups bn-client-viewers           amr pwd+mfa  -> client_viewer (read-only Client portal;
                                                                         client membership; Mission 41 lane I)

Usage (``./dev.sh idp up`` runs this in the background):
  python scripts/dev_oidc_provider.py [--host 127.0.0.1] [--port 8189] [--client-id bn-dev-web]
         [--redirect-uri http://127.0.0.1:3100/auth/callback]... [--post-logout-uri http://127.0.0.1:3100/session]...
  python scripts/dev_oidc_provider.py --print-env    # backend env for pointing the sandbox at it (no secrets)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
DEPLOYED_ENVS = frozenset({"staging", "stage", "production", "prod"})
DEFAULT_PORT = 8189
DEFAULT_CLIENT_ID = "bn-dev-web"
DEFAULT_REDIRECTS = ("http://127.0.0.1:3100/auth/callback",)
DEFAULT_POST_LOGOUT = ("http://127.0.0.1:3100/session", "http://127.0.0.1:3100/admin")
CODE_TTL_S = 120
TOKEN_TTL_S = 300

SYNTHETIC_USERS: dict[str, dict] = {
    "dev-admin": {"sub": "dev-sub-admin-0001", "groups": ["bn-admins"], "amr": ["pwd", "mfa"],
                  "label": "Tenant admin (MFA)"},
    "dev-operator": {"sub": "dev-sub-operator-0002", "groups": ["bn-publishers", "bn-approvers"],
                     "amr": ["pwd", "mfa"], "label": "Operator (MFA; cannot approve own items)"},
    "dev-approver": {"sub": "dev-sub-approver-0003", "groups": ["bn-approvers"], "amr": ["pwd", "mfa"],
                     "label": "Independent approver (MFA)"},
    "dev-approver-nomfa": {"sub": "dev-sub-approver-nomfa-0004", "groups": ["bn-approvers"], "amr": ["pwd"],
                           "label": "Approver without MFA (role withheld)"},
    "dev-suspended": {"sub": "dev-sub-suspended-0005", "groups": ["bn-publishers"], "amr": ["pwd", "mfa"],
                      "label": "Suspended user (login refused)"},
    # Mission 41 lane I (operator instruction 2026-12-24: working Super Admin and Client portal sign-in; development
    # only). Sign in to the operator tenant (tenant-wide) as the platform admin, to the client brand as the viewer.
    "dev-platform-admin": {"sub": "dev-sub-platform-admin-0006", "groups": ["bn-platform-admins"],
                           "amr": ["pwd", "mfa"], "label": "Super Admin: platform admin (MFA; operator tenant)"},
    "dev-client-viewer": {"sub": "dev-sub-client-viewer-0007", "groups": ["bn-client-viewers"], "amr": ["pwd", "mfa"],
                          "label": "Client viewer (read-only Client portal)"},
}
# Mission 43: the people of the three synthetic demo clients (``./dev.sh demo clients``), one per role and client.
DEMO_CLIENTS = {"demo-forex": "Northlight FX School (synthetic demo)",
                "demo-bakery": "Hearth and Crumb Bakery (synthetic demo)",
                "demo-fitness": "Steady Home Fitness (synthetic demo)"}
DEMO_PEOPLE: dict[str, dict] = {
    "owner": {"groups": ["bn-admins"], "roles": ("tenant_admin",), "wide": True, "kind": "internal",
              "label": "Client administrator"},
    "manager": {"groups": ["bn-admins"], "roles": ("tenant_admin",), "wide": True, "kind": "internal",
                "label": "Second administrator (reviews the owner's notes)"},
    "editor": {"groups": ["bn-editors", "bn-publishers"], "roles": ("brand_editor", "publisher"), "wide": False,
               "kind": "internal", "label": "Editor: automations and content"},
    "reviewer": {"groups": ["bn-editors"], "roles": ("brand_editor",), "wide": False, "kind": "internal",
                 "label": "Second editor (reviews knowledge)"},
    "approver": {"groups": ["bn-approvers"], "roles": ("sandbox_approver",), "wide": False, "kind": "internal",
                 "label": "Independent approver"},
    "viewer": {"groups": ["bn-client-viewers"], "roles": ("client_viewer",), "wide": False, "kind": "client",
               "label": "Read-only client user"},
}
SYNTHETIC_USERS |= {f"{c}-{p}": {"sub": f"dev-sub-{c}-{p}", "groups": s["groups"], "amr": ["pwd", "mfa"],
                                 "label": f"{n.split(' (')[0]}: {s['label']}"}
                    for c, n in DEMO_CLIENTS.items() for p, s in DEMO_PEOPLE.items()}
ROLE_MAP = {"bn-admins": ["tenant_admin"], "bn-publishers": ["publisher"], "bn-approvers": ["sandbox_approver"],
            "bn-platform-admins": ["platform_admin"],  # Mission 41 lane I
            "bn-editors": ["brand_editor"]}  # Mission 43: the demo clients' editors
CLIENT_ROLE_MAP = {"bn-client-viewers": ["client_viewer"]}  # Mission 41 lane I: client roles only


class RefusedToStart(RuntimeError):
    pass


def check_allowed(host: str, environ: dict | None = None) -> None:
    env = (environ if environ is not None else os.environ).get("BN_ENV", "") or ""
    if env.strip().lower() in DEPLOYED_ENVS:
        raise RefusedToStart(f"the development OIDC provider refuses to run with BN_ENV={env.strip().lower()}")
    if host not in LOOPBACK_HOSTS:
        raise RefusedToStart("the development OIDC provider only binds a loopback address (127.0.0.1 or localhost)")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _Key:
    def __init__(self) -> None:
        from cryptography.hazmat.primitives.asymmetric import rsa

        self._priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = f"dev-{secrets.token_hex(6)}"

    def jwk(self) -> dict:
        n = self._priv.public_key().public_numbers()
        return {"kty": "RSA", "kid": self.kid, "use": "sig", "alg": "RS256",
                "n": _b64(n.n.to_bytes((n.n.bit_length() + 7) // 8, "big")),
                "e": _b64(n.e.to_bytes((n.e.bit_length() + 7) // 8, "big"))}

    def sign(self, claims: dict) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        head = _b64(json.dumps({"alg": "RS256", "kid": self.kid, "typ": "JWT"}, separators=(",", ":")).encode())
        body = _b64(json.dumps(claims, separators=(",", ":")).encode())
        sig = self._priv.sign(f"{head}.{body}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{body}.{_b64(sig)}"


class DevOidcProvider:
    """In-process server (also used by the backend tests on an ephemeral port)."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, *, client_id: str = DEFAULT_CLIENT_ID,
                 redirect_uris: tuple[str, ...] = DEFAULT_REDIRECTS,
                 post_logout_uris: tuple[str, ...] = DEFAULT_POST_LOGOUT, environ: dict | None = None,
                 users: dict[str, dict] | None = None):
        check_allowed(host, environ)
        self.client_id = client_id
        self.redirect_uris = frozenset(redirect_uris)
        self.post_logout_uris = frozenset(post_logout_uris)
        self.users = dict(users or SYNTHETIC_USERS)
        self.key = _Key()
        self.codes: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.server = ThreadingHTTPServer((host, port), self._handler())
        bound = self.server.server_address[1]
        self.issuer = f"http://{host}:{bound}"
        self.thread: threading.Thread | None = None

    # ---- protocol ------------------------------------------------------------------------------------------
    def discovery(self) -> dict:
        i = self.issuer
        return {"issuer": i, "authorization_endpoint": f"{i}/authorize", "token_endpoint": f"{i}/token",
                "jwks_uri": f"{i}/jwks", "end_session_endpoint": f"{i}/logout",
                "response_types_supported": ["code"], "grant_types_supported": ["authorization_code"],
                "subject_types_supported": ["public"], "id_token_signing_alg_values_supported": ["RS256"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                "scopes_supported": ["openid"], "claims_supported": ["sub", "groups", "amr", "nonce", "email", "email_verified"]}

    def issue_code(self, q: dict[str, str], user_id: str) -> str:
        code = secrets.token_urlsafe(24)
        with self.lock:
            now = time.time()
            self.codes = {k: v for k, v in self.codes.items() if now - v["t"] < CODE_TTL_S}
            self.codes[code] = {"t": now, "user": user_id, "challenge": q["code_challenge"], "nonce": q.get("nonce"),
                                "redirect_uri": q["redirect_uri"]}
        return code

    def redeem(self, form: dict[str, str]) -> tuple[int, dict]:
        with self.lock:
            grant = self.codes.pop(form.get("code", ""), None)  # single use, even on failure
        if (grant is None or time.time() - grant["t"] >= CODE_TTL_S or form.get("grant_type") != "authorization_code"
                or form.get("redirect_uri") != grant["redirect_uri"] or form.get("client_id") != self.client_id):
            return 400, {"error": "invalid_grant"}
        verifier = form.get("code_verifier", "")
        if not verifier or _b64(hashlib.sha256(verifier.encode("ascii")).digest()) != grant["challenge"]:
            return 400, {"error": "invalid_grant"}
        u = self.users[grant["user"]]
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": self.client_id, "sub": u["sub"], "iat": now, "auth_time": now,
                  "exp": now + TOKEN_TTL_S, "groups": list(u["groups"]), "amr": list(u["amr"])}
        if grant["nonce"]:
            claims["nonce"] = grant["nonce"]
        if u.get("email"):  # Mission 39 lane H: optional synthetic e-mail claims (invitation acceptance tests)
            claims["email"] = u["email"]
            claims["email_verified"] = bool(u.get("email_verified", True))
        return 200, {"token_type": "Bearer", "id_token": self.key.sign(claims), "expires_in": TOKEN_TTL_S}

    def _handler(self):
        idp = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "bn-dev-oidc"

            def log_message(self, fmt, *args):  # request lines only; never query strings (codes, state)
                sys.stderr.write(f"dev-oidc {self.command} {urlsplit(self.path).path}\n")

            def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status: int, obj: dict) -> None:
                self._send(status, json.dumps(obj).encode(), "application/json")

            def _redirect(self, url: str) -> None:
                self._send(302, b"", "text/plain", {"Location": url})

            def do_GET(self):  # noqa: N802
                u = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path == "/.well-known/openid-configuration":
                    return self._json(200, idp.discovery())
                if u.path == "/jwks":
                    return self._json(200, {"keys": [idp.key.jwk()]})
                if u.path == "/authorize":
                    return self._authorize(q)
                if u.path == "/logout":
                    target = q.get("post_logout_redirect_uri")
                    if target and target in idp.post_logout_uris:
                        return self._redirect(target)
                    return self._send(200, b"<!doctype html><title>Signed out</title><p>Signed out of the"
                                      b" development identity provider.</p>", "text/html; charset=utf-8")
                return self._json(404, {"error": "not_found"})

            def _authorize(self, q: dict[str, str]) -> None:
                if (q.get("response_type") != "code" or q.get("client_id") != idp.client_id
                        or q.get("code_challenge_method") != "S256" or not q.get("code_challenge")
                        or "openid" not in (q.get("scope") or "").split()):
                    return self._json(400, {"error": "invalid_request"})
                if q.get("redirect_uri") not in idp.redirect_uris:  # never redirect to an unregistered URI
                    return self._json(400, {"error": "invalid_request", "error_description": "redirect_uri"})
                hint = q.get("login_hint")
                if hint in idp.users:
                    code = idp.issue_code(q, hint)
                    back = {"code": code}
                    if q.get("state"):
                        back["state"] = q["state"]
                    return self._redirect(f"{q['redirect_uri']}?{urlencode(back)}")
                rows = []
                for uid, user in idp.users.items():
                    link = "/authorize?" + urlencode({**q, "login_hint": uid})
                    rows.append(f'<li><a data-user="{html.escape(uid)}" href="{html.escape(link)}">'
                                f'{html.escape(uid)}</a> &mdash; {html.escape(user["label"])}</li>')
                page = ("<!doctype html><meta charset=utf-8><title>BRAIN NEXUS dev identity provider</title>"
                        "<h1>DEVELOPMENT ONLY &mdash; synthetic identities</h1>"
                        "<p>No passwords. Choose a synthetic user to sign in as.</p><ul>" + "".join(rows) + "</ul>")
                return self._send(200, page.encode(), "text/html; charset=utf-8",
                                  {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

            def do_POST(self):  # noqa: N802
                u = urlsplit(self.path)
                if u.path != "/token":
                    return self._json(404, {"error": "not_found"})
                n = int(self.headers.get("Content-Length") or 0)
                if n > 16 * 1024:
                    return self._json(413, {"error": "invalid_request"})
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode("utf-8", "replace")).items()}
                status, body = idp.redeem(form)
                return self._json(status, body)

        return Handler

    # ---- lifecycle -----------------------------------------------------------------------------------------
    def start(self) -> "DevOidcProvider":
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> "DevOidcProvider":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


def backend_env(issuer: str, client_id: str = DEFAULT_CLIENT_ID, redirects: tuple[str, ...] = DEFAULT_REDIRECTS,
                post_logout: tuple[str, ...] = DEFAULT_POST_LOGOUT) -> dict[str, str]:
    """Backend configuration pointing the sandbox at this provider (no secrets: public PKCE client)."""
    return {"BN_OIDC_ISSUER": issuer, "BN_OIDC_CLIENT_ID": client_id, "BN_OIDC_DISCOVERY": "true",
            "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(list(redirects)),
            "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST": json.dumps(list(post_logout)),
            "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_ROLE_MAP": json.dumps(ROLE_MAP),
            "BN_OIDC_CLIENT_ROLE_MAP": json.dumps(CLIENT_ROLE_MAP)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="DEVELOPMENT-ONLY loopback OIDC provider (synthetic users)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--client-id", default=DEFAULT_CLIENT_ID)
    ap.add_argument("--redirect-uri", action="append", default=None)
    ap.add_argument("--post-logout-uri", action="append", default=None)
    ap.add_argument("--print-env", action="store_true", help="print the backend env lines and exit")
    a = ap.parse_args(argv)
    redirects = tuple(a.redirect_uri or DEFAULT_REDIRECTS)
    post = tuple(a.post_logout_uri or DEFAULT_POST_LOGOUT)
    try:
        check_allowed(a.host)
    except RefusedToStart as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    if a.print_env:
        for k, v in backend_env(f"http://{a.host}:{a.port}", a.client_id, redirects, post).items():
            print(f"{k}={v}")
        return 0
    try:
        idp = DevOidcProvider(a.host, a.port, client_id=a.client_id, redirect_uris=redirects, post_logout_uris=post)
    except RefusedToStart as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(f"dev OIDC provider (DEVELOPMENT ONLY, synthetic users) at {idp.issuer}", flush=True)
    try:
        idp.server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        idp.server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
