"""One person's browser for tools/ci/idp_up_check.sh; runs inside the throwaway project, on the network of the proxy.

  python idp_up_check.py STEP [args]      state (throwaway passwords, authenticator secrets, cookies) in /tmp/state.json
  python idp_up_check.py mailsink         SMTP on :2525 that keeps the messages, HTTP on :8026 that shows them

Everything goes through the public https names, as a browser would, with normal certificate checks. No fake token anywhere:
the forms of the provider are filled in and its real tokens are what the API gets. Prints no password, code or token."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sys
import time
from email import message_from_string, policy
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

CONSOLE, AUTH = "https://console.bn.test", "https://auth.bn.test"
ISSUER = AUTH + "/realms/brain-nexus"
CALLBACK = CONSOLE + "/auth/callback"
STATE = Path("/tmp/state.json")
S: dict = json.loads(STATE.read_text()) if STATE.exists() else {}


def save() -> None:
    STATE.write_text(json.dumps(S))


def check(ok: object, what: str) -> None:
    if not ok:
        sys.exit(f"idp: FAILED: {what}")
    print(f"idp: {what}", flush=True)


def client(cookies: dict | None = None):
    import httpx

    return httpx.Client(timeout=60, trust_env=False, follow_redirects=False, cookies=cookies, headers={"Accept-Language": "en"})


def person(who: str) -> dict:
    return S.setdefault(who, {"email": f"{who}@bn.test"})


def code_now(secret_b32: str, who: dict) -> str:
    """The authenticator app. A code is used once only (the provider refuses a repeat), so wait for the next one."""
    while True:
        n = int(time.time()) // 30
        if n > who.get("last_code", 0):
            break
        time.sleep(1)
    who["last_code"] = n
    save()
    mac = hmac.new(base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8)), n.to_bytes(8, "big"), hashlib.sha1).digest()
    o = mac[-1] & 15
    return f"{(int.from_bytes(mac[o:o + 4], 'big') & 0x7FFFFFFF) % 10 ** 6:06d}"


def form(page: str) -> tuple[str, dict]:
    m = re.search(r"<form[^>]*\baction=\"([^\"]+)\"", page)
    if not m:
        return "", {}
    hidden = {}
    for tag in re.findall(r"<input[^>]*>", page):
        if 'type="hidden"' in tag:
            n, v = re.search(r'name="([^"]*)"', tag), re.search(r'value="([^"]*)"', tag)
            if n:
                hidden[n.group(1)] = html.unescape(v.group(1)) if v else ""
    return html.unescape(m.group(1)), hidden


def said(page: str) -> str:
    t = re.findall(r'(?:id="input-error[^"]*"|class="[^"]*(?:alert__title|kc-feedback-text|instruction)[^"]*")[^>]*>\s*([^<]+)', page)
    return " / ".join(html.unescape(x).strip() for x in t if x.strip())[:200]


def follow(c, r):
    """Redirects inside the provider; stops at the console's callback and returns its query."""
    for _ in range(12):
        if r.status_code not in (302, 303):
            return r, None
        to = urljoin(str(r.request.url), r.headers["location"])
        if to.startswith(CALLBACK):
            return r, parse_qs(urlsplit(to).query)
        if not to.startswith(AUTH):
            sys.exit(f"idp: FAILED: the provider sends the browser to {urlsplit(to).netloc}")
        r = c.get(to)
    sys.exit("idp: FAILED: endless redirects")


def walk(c, r, who: dict, *, password: str | None = None, otp: str | None = "real") -> tuple[dict | None, list[str], str]:
    """Fill in whatever the provider asks until it returns to the console or refuses. -> (callback query, pages, message)"""
    seen: list[str] = []
    for _ in range(12):
        r, back = follow(c, r)
        if back is not None:
            return back, seen, ""
        page = r.text
        action, data = form(page)
        if "totpSecret" in data:
            seen.append("set up authenticator")
            who.pop("last_code", None)
            who["totp"] = base64.b32encode(data["totpSecret"].encode()).decode().rstrip("=")
            data |= {"totp": code_now(who["totp"], who), "userLabel": "check " + secrets.token_hex(3)}
        elif 'name="password-new"' in page:
            seen.append("choose password")
            who["password"] = "Check " + secrets.token_urlsafe(18)
            data |= {"password-new": who["password"], "password-confirm": who["password"]}
        elif 'name="otp"' in page:
            if "authenticator code" in seen:
                return None, seen, said(page)
            seen.append("authenticator code")
            if otp is None:
                return None, seen, "stopped at the authenticator code"
            data["otp"] = "000000" if otp == "wrong" else code_now(who["totp"], who)
        elif 'name="password"' in page:
            if "password" in seen:
                return None, seen, said(page)
            seen.append("password")
            data |= {"username": who["email"], "password": password or who["password"]}
        else:
            nxt = re.search(r'<a[^>]*href="([^"]*/login-actions/[^"]*)"', page)
            if nxt and "one-time link" not in seen:
                seen.append("one-time link")
                r = c.get(urljoin(str(r.request.url), html.unescape(nxt.group(1))))
                continue
            return None, seen, said(page) or f"HTTP {r.status_code}"
        save()
        r = c.post(urljoin(str(r.request.url), action), data=data)
    sys.exit(f"idp: FAILED: endless forms {seen}")


def mail(to: str, word: str) -> str:
    import httpx

    for _ in range(30):
        for m in reversed(httpx.get("http://mailsink:8026/", trust_env=False).json()):
            msg = message_from_string(m["data"], policy=policy.default)
            if to in m["to"] and not m.get("used") and word.lower() in msg["subject"].lower():
                link = re.search(r"https://auth\.bn\.test/\S+", msg.get_body(("plain",)).get_content())
                if link and link.group(0) not in S.setdefault("links", []):
                    S["links"].append(link.group(0))
                    save()
                    return link.group(0)
        time.sleep(1)
    sys.exit(f"idp: FAILED: no e-mail about {word!r}")


ORIGIN = {"Origin": CONSOLE}


def sign_in(name: str, tenant: str, brand: str | None = None, **kw) -> tuple[int, dict, list[str], str]:
    """The website's own steps: ask the API, go to the provider, return with the code, get a session cookie."""
    who = person(name)
    c = client()
    st = c.post(CONSOLE + "/api/auth/login", headers=ORIGIN,
                json={"redirect_uri": CALLBACK, "tenant_id": tenant, "brand_id": brand, "property_id": None})
    check(st.status_code == 200, "the API starts a sign-in") if st.status_code != 200 else None
    back, seen, why = walk(c, c.get(st.json()["authorization_url"]), who, **kw)
    if back is None:
        return 0, {}, seen, why
    r = c.post(CONSOLE + "/api/auth/callback", headers=ORIGIN,
               json={"state": back["state"][0], "code": back["code"][0], "redirect_uri": CALLBACK})
    tok = c.cookies.get("__Host-bn_session")
    if r.status_code == 200:
        ck = r.headers.get("set-cookie", "").lower()
        if not (tok and "secure" in ck and "httponly" in ck and "samesite=lax" in ck):
            sys.exit("idp: FAILED: session cookie attributes")
        who["cookie"] = tok
        save()
    return r.status_code, r.json(), seen, ""


def api(name: str, method: str, path: str, body: dict | None = None, **kw):
    with client({"__Host-bn_session": person(name)["cookie"]}) as c:
        return c.request(method, CONSOLE + "/api/" + path, json=body, headers=ORIGIN | kw)


def real_claims(name: str, **kw) -> dict:
    part = real_tokens(name, **kw)["id_token"].split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def real_tokens(name: str, *, pages: list[str] | None = None, **kw) -> dict:
    """The tokens themselves, for the claim checks: the same client and secret as the API, a sign-in of its own."""
    v, who = secrets.token_urlsafe(48), person(name)
    c = client()
    q = {"response_type": "code", "client_id": "brain-nexus-console", "redirect_uri": CALLBACK, "scope": "openid", "state": "s", "nonce": "n",
         "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"}
    back, seen, why = walk(c, c.get(ISSUER + "/protocol/openid-connect/auth?" + urlencode(q)), who, **kw)
    if pages is not None:
        pages += seen
    if back is None:
        sys.exit(f"idp: FAILED: no code for {name}: {why}")
    data = {"grant_type": "authorization_code", "code": back["code"][0], "redirect_uri": CALLBACK, "code_verifier": v}
    r = c.post(ISSUER + "/protocol/openid-connect/token", data=data, auth=("brain-nexus-console", os.environ["CHECK_CLIENT_SECRET"]))
    body = r.json()
    if "refresh_token" in body:
        sys.exit("idp: FAILED: a refresh token was issued")
    return body


# ---- steps ------------------------------------------------------------------------------------------------------
def public() -> None:
    with client() as c:
        d = c.get(ISSUER + "/.well-known/openid-configuration").json()
        base = ISSUER + "/protocol/openid-connect"
        check(d["issuer"] == ISSUER and (d["authorization_endpoint"], d["token_endpoint"], d["jwks_uri"], d["end_session_endpoint"])
              == (base + "/auth", base + "/token", base + "/certs", base + "/logout"), "issuer and the four written-out addresses are the provider's own")
        for h in ({"Host": "evil.test"}, {"X-Forwarded-Host": "evil.test"}):
            r = c.get(ISSUER + "/.well-known/openid-configuration", headers=h)
            check(r.status_code != 200 or "evil.test" not in r.text, f"a forged {next(iter(h))} changes no address")
        closed = ["/", "/admin/", "/admin/master/console/", "/admin/realms/brain-nexus/users", "/realms/master", "/metrics", "/health",
                  "/realms/master/protocol/openid-connect/auth", "/realms/brain-nexus", "/realms/brain-nexus/account/",
                  "/realms/brain-nexus/clients-registrations/default", "/realms/brain-nexus/protocol/openid-connect/registrations",
                  "/realms/brain-nexus/protocol/openid-connect/userinfo", "/realms/brain-nexus/protocol/openid-connect/token/introspect"]
        tricks = ["/realms/brain-nexus/login-actions/../../../admin/", "/realms/brain-nexus/login-actions/..%2f..%2f..%2fadmin/",
                  "/realms/brain-nexus/login-actions/..;/..;/..;/admin/", "/realms/brain-nexus/login-actions/%2e%2e/%2e%2e/%2e%2e/admin/",
                  "//admin/", "/ADMIN/", "/resources/x/login/../../../admin/", "/realms/brain-nexus/login-actions/..%252f..%252f..%252fadmin/"]
        import httpx

        for p in closed + tricks:
            r = c.send(httpx.Request("GET", httpx.URL(AUTH).copy_with(raw_path=p.encode())))
            if r.status_code not in (400, 404):
                sys.exit(f"idp: FAILED: {p} answers {r.status_code} from outside")
        check(True, f"from outside: console, master realm, account pages, registration, metrics closed ({len(closed)} addresses, {len(tricks)} tricks)")
        check(c.get(CONSOLE + "/api/auth/status").json().get("login_available") is True, "the website reports sign-in as available")
        r = c.get(base + "/auth", params={"response_type": "code", "client_id": "brain-nexus-console", "redirect_uri": CONSOLE + "/other",
                                          "scope": "openid", "code_challenge": "x" * 43, "code_challenge_method": "S256"})
        check(r.status_code == 400, "another return address is refused")
        r = c.get(base + "/auth", params={"response_type": "code", "client_id": "brain-nexus-console", "redirect_uri": CALLBACK, "scope": "openid"})
        check("error=invalid_request" in r.headers.get("location", "") or r.status_code == 400, "a sign-in without PKCE is refused")


def owner_first_time() -> None:
    who = person("owner")
    who["password"] = sys.stdin.readline().strip()
    save()
    pages: list[str] = []
    cl = real_claims("owner", pages=pages)
    check(set(pages) == {"password", "choose password", "set up authenticator"}, f"first sign-in with the one-time password: the owner had to do: {', '.join(pages)}")
    check(cl["amr"] == ["pwd"], f"setting up an authenticator is no second factor yet: amr={cl['amr']} in the real token of that first sign-in")


def owner_mfa() -> None:
    cl = real_claims("owner")
    check(cl["amr"] == ["pwd", "mfa"] or set(cl["amr"]) == {"pwd", "mfa"}, f"real token after password and authenticator: amr={cl['amr']} groups={cl['groups']}")
    check(cl["aud"] == "brain-nexus-console" and cl["iss"] == ISSUER, "its audience is the application alone, its issuer the public name")
    S["owner_sub"] = cl["sub"]
    save()


def denied(name: str, tenant: str, reason: str, brand: str | None = None) -> None:
    code, body, _s, why = sign_in(name, tenant, brand)
    check(code == 403 and body.get("reason") == reason, f"{name} -> {tenant}: refused by the API ({code} {body.get('reason')}{why})")


def owner_in() -> None:
    code, body, seen, why = sign_in("owner", "platform-operator")
    check(code == 200 and body["roles"] == ["platform_admin"] and body["mfa"] is True,
          f"Super Admin signed in: asked for {' and '.join(seen)}; roles {body.get('roles')}, mfa {body.get('mfa')} {why}{body.get('reason', '')}")


def tokens() -> None:
    """The API's own check of a token, with its settings and the provider's real keys: the real token passes, and the same
    token fails as soon as one thing about it is wrong. Then the real tokens as a bearer token, past the sign-in."""
    from dataclasses import replace

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    from brain_nexus.config.environment import resolve_sources
    from brain_nexus.core.oidc import InMemoryMembershipStore, OidcError, TokenValidator, build_authenticator

    real = real_tokens("owner")
    app = build_authenticator(resolve_sources(), memberships=InMemoryMembershipStore(), environ=os.environ).tokens
    token = real["id_token"]
    claims = app.validate_id_token(token, nonce="n")
    check(claims["iss"] == ISSUER, "the API's own check accepts the real token, signature included")
    head, body, sig = token.split(".")
    enc = lambda x: base64.urlsafe_b64encode(x if isinstance(x, bytes) else json.dumps(x).encode()).rstrip(b"=").decode()  # noqa: E731
    dec = lambda x: json.loads(base64.urlsafe_b64decode(x + "=" * (-len(x) % 4)))  # noqa: E731
    h = dec(head)
    mine = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signed = lambda a, b: f"{a}.{b}." + enc(mine.sign(f"{a}.{b}".encode(), padding.PKCS1v15(), hashes.SHA256()))  # noqa: E731
    other = lambda **kw: TokenValidator(replace(app.config, **kw), app.verifier, jwks_source=app.jwks_source)  # noqa: E731
    later = TokenValidator(app.config, app.verifier, clock=lambda: claims["exp"] + 3600, jwks_source=app.jwks_source)
    hs = f"{enc(h | {'alg': 'HS256'})}.{body}"
    cases = [("without a signature (alg none)", app, f"{enc({'alg': 'none', 'typ': 'JWT'})}.{body}.", "ALG_NOT_ALLOWED"),
             ("alg none, with the key's name", app, f"{enc(h | {'alg': 'none'})}.{body}.{sig}", "ALG_NOT_ALLOWED"),
             ("signed with a shared secret (HS256)", app, f"{hs}.{enc(hmac.new(b'x', hs.encode(), hashlib.sha256).digest())}", "ALG_NOT_ALLOWED"),
             ("with another group written into it", app, f"{head}.{enc(claims | {'groups': ['bn-platform-admins', 'x']})}.{sig}", "BAD_SIGNATURE"),
             ("signed by a key of the attacker, under the real key's name", app, signed(head, body), "BAD_SIGNATURE"),
             ("signed by an unknown key", app, signed(enc(h | {"kid": "attacker"}), body), "UNKNOWN_KEY"),
             ("of another issuer", other(issuer=AUTH + "/realms/other"), token, "BAD_ISSUER"),
             ("for another application", other(client_id="another-application"), token, "BAD_AUDIENCE"),
             ("that has expired", later, token, "EXPIRED"),
             ("of another sign-in (nonce)", app, token, "BAD_NONCE")]
    for what, judge, tok, reason in cases:
        try:
            judge.validate_id_token(tok, nonce="other" if reason == "BAD_NONCE" else "n")
            got = "accepted"
        except OidcError as e:
            got = e.reason
        check(got == reason, f"a token {what} is refused ({got})")
    import httpx

    for kind in ("id_token", "access_token"):
        for base in (CONSOLE + "/api/sandbox/context", "http://backend:8000/sandbox/v1/context", "http://backend:8000/sandbox/v1/platform/clients"):
            r = httpx.get(base, headers={"Authorization": f"Bearer {real[kind]}"}, trust_env=False)
            if r.status_code != 401:
                sys.exit(f"idp: FAILED: {base} answers {r.status_code} to a bearer {kind}")
    check(True, "even the real tokens open nothing as a bearer token, at the website or at the API itself: only a session does")


def no_role(name: str, tenant: str) -> None:
    """A member of the client whose account at the provider is in no group."""
    cl = real_claims(name)
    check(not cl.get("groups"), f"{name}'s real token names no group: {cl.get('groups')}")
    code, body, _s, why = sign_in(name, tenant)
    check(code == 403 and body.get("reason") == "NO_ROLES", f"{name} is a member of {tenant} and has no role: no session ({code} {body.get('reason')}{why})")


def owner_same_person() -> None:
    cl = real_claims("owner")
    check(cl["sub"] == S["owner_sub"] and set(cl["amr"]) == {"pwd", "mfa"},
          "after a new password AND a new authenticator the owner has the same `sub`, so the Super Admin membership still fits")


def no_second_factor() -> None:
    code, _b, seen, why = sign_in("owner", "platform-operator", otp=None)
    check(code == 0 and seen == ["password", "authenticator code"], "the right password alone gives no code: the provider asks for the authenticator")
    code, _b, seen, why = sign_in("owner", "platform-operator", otp="wrong")
    check(code == 0, f"a wrong authenticator code gives nothing ({why})")


def one_factor_admin() -> None:
    """The account was put, on purpose, in a state where the provider asks for the password only."""
    cl = real_claims("owner")
    check(cl["amr"] == ["pwd"] and "bn-platform-admins" in cl["groups"], f"real token with the password only: amr={cl['amr']}, groups still {cl['groups']}")
    code, body, _s, _w = sign_in("owner", "platform-operator")
    check(code == 403 and body.get("reason") == "NO_ROLES", f"the API itself refuses an administrator without a second factor ({code} {body.get('reason')})")


def clients() -> None:
    for t in ("client-a", "client-b"):
        r = api("owner", "POST", "sandbox/platform/clients", {"tenant_id": t, "display_name": t, "brands": [{"brand_id": t + "-brand", "name": t}]},
                **{"Idempotency-Key": secrets.token_hex(12)})
        check(r.status_code == 201, f"Super Admin made {t} ({r.status_code} {r.json().get('error_code', '')})")


def invite(name: str, tenant: str, role: str) -> None:
    who = person(name)
    r = api("owner", "POST", f"sandbox/clients/{tenant}/invitations",
            {"actor_id": name, "display_name": name, "roles": [role], "email": who["email"]}, **{"Idempotency-Key": secrets.token_hex(12)})
    check(r.status_code == 201, f"Super Admin invited {name} to {tenant} as {role} ({r.status_code} {r.json().get('error_code', '')})")
    who["invite"] = r.json()["token"]
    save()


# ---- people made by the application itself (Mission 47, ADR-0086 PROPOSED) ------------------------------------------
DOOR, REALM = AUTH + ":8443", "/admin/realms/brain-nexus"


def _people_token(c, base: str, secret: str, **headers):
    return c.post(base + "/realms/brain-nexus/protocol/openid-connect/token", data={"grant_type": "client_credentials"},
                  auth=("brain-nexus-people", secret), headers=headers)


def door() -> None:
    """The inner address on which the API manages people: open for exactly what it needs, and only with the API's account."""
    with client() as c:
        check(_people_token(c, DOOR, "x" * 64).status_code == 401, "the inner address gives nobody a token without the right secret")
        t = _people_token(c, DOOR, os.environ["CHECK_PEOPLE_SECRET"])
        check(t.status_code == 200, f"the API's own account signs in there ({t.status_code})")
        h = {"Authorization": "Bearer " + t.json()["access_token"]}
        users = c.get(DOOR + REALM + "/users", headers=h)
        groups = c.get(DOOR + REALM + "/groups", headers=h)
        part = t.json()["access_token"].split(".")[1]
        has = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        check(users.status_code == 200 and groups.status_code == 200, f"it reads people and groups ({users.status_code} {groups.status_code}"
              f"{'' if users.status_code == 200 else ' ' + users.text[:200] + ' token: ' + str(sorted(has)) + str(has.get('resource_access'))})")
        check(c.get(DOOR + REALM + "/users").status_code == 401, "without a token it answers nothing")
        u = f"{REALM}/users/{users.json()[0]['id']}"
        shut = [("DELETE", u), ("GET", u + "/role-mappings"), ("POST", u + "/role-mappings/realm"), ("POST", u + "/impersonation"), ("GET", REALM), ("PUT", REALM),
                ("GET", REALM + "/clients"), ("POST", REALM + "/clients"), ("GET", REALM + "/keys"), ("GET", REALM + "/roles"), ("POST", REALM + "/groups"),
                ("GET", "/admin/realms/master/users"), ("GET", "/admin/realms"), ("GET", "/admin/"), ("GET", "/realms/master"), ("GET", "/metrics"),
                ("POST", "/realms/master/protocol/openid-connect/token"), ("GET", REALM + "/users/../clients"), ("GET", REALM + "/users/%2e%2e/clients"),
                ("GET", REALM + "/users/..%2fclients"), ("GET", REALM + "/clients/../users/../clients")]
        import httpx

        for m, p in shut:
            r = c.send(httpx.Request(m, httpx.URL(DOOR).copy_with(raw_path=p.encode()), headers=h))
            if r.status_code not in (400, 404):
                sys.exit(f"idp: FAILED: {m} {p} answers {r.status_code} on the inner address")
        check(True, f"everything else is closed there, also with the token: accounts are not deleted, no roles, clients, keys or realm ({len(shut)} tries)")


def door_behind() -> None:
    """The same account asked directly at the provider, past the proxy: what the provider itself refuses."""
    with client() as c:
        fwd = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "auth.bn.test"}
        t = _people_token(c, "http://idp:8080", os.environ["CHECK_PEOPLE_SECRET"], **fwd)
        h = fwd | {"Authorization": "Bearer " + t.json()["access_token"]}
        got = {f"{m} {p}": c.request(m, "http://idp:8080" + p, headers=h, json=b).status_code for m, p, b in (
            ("PUT", REALM, {"registrationAllowed": True}), ("GET", REALM + "/clients", None), ("POST", REALM + "/clients", {"clientId": "x"}),
            ("GET", REALM + "/events", None), ("POST", REALM + "/roles", {"name": "x"}), ("GET", "/admin/realms/master/users", None),
            ("POST", "/admin/realms", {"realm": "x"}))}
        check(set(got.values()) <= {401, 403} and c.get("http://idp:8080" + REALM + "/users", headers=h).status_code == 200,
              f"the provider itself lets this account manage people and nothing else of the realm: {got}")


def app_invite(name: str, tenant: str, role: str, by: str = "owner") -> None:
    who = person(name)
    r = api(by, "POST", f"sandbox/clients/{tenant}/invitations", {"actor_id": name, "display_name": name, "roles": [role], "email": who["email"],
                                                                  "address_checked": True}, **{"Idempotency-Key": secrets.token_hex(12)})
    b = r.json()
    check(r.status_code == 201 and b["sign_in"]["done"], f"{by} invited {name} to {tenant} as {role}, the account was made in the same step"
          f" ({r.status_code} {b.get('error_code', '')} {(b.get('sign_in') or {}).get('text')})")
    who["invite"] = b["token"]
    if b["sign_in"]["one_time_password"]:
        who["password"] = b["sign_in"]["one_time_password"]
    save()


def app_refused(by: str, tenant: str, role: str, code: str) -> None:
    r = api(by, "POST", f"sandbox/clients/{tenant}/invitations", {"actor_id": "nobody", "display_name": "nobody", "roles": [role], "email": "nobody@bn.test"},
            **{"Idempotency-Key": secrets.token_hex(12)})
    check(r.status_code == 403 and r.json()["error_code"] == code, f"{by} cannot give {role} in {tenant} ({r.status_code} {r.json().get('error_code')})")


def app_orders(name: str, tenant: str, other: str) -> None:
    """Orders whose cost is unclear: this person may settle those of this organization (there is none here), somebody else may not."""
    def ask(who: str, at: str) -> int:
        return api(who, "POST", f"sandbox/guardian/open-orders/00000000-0000-4000-8000-000000000001/settle", {"tenant_id": at, "charged_usd": None, "evidence": "bill, line 1"},
                   **{"Idempotency-Key": secrets.token_hex(12)}).status_code
    got = (api(name, "GET", "sandbox/guardian/open-orders").status_code, ask(name, tenant), ask(name, "client-b"), ask(other, tenant), ask("owner", tenant))
    check(got[:4] == (200, 404, 403, 403) and got[4] in (403, 404), f"{name} may settle unclear orders of {tenant} and no other organization's; {other} may not {got}")


def app_first(name: str) -> None:
    pages: list[str] = []
    cl = real_claims(name, pages=pages)
    check(set(pages) == {"password", "choose password", "set up authenticator"}, f"{name} used the one-time password and had to do: {', '.join(pages)}")
    check(cl["email_verified"] is True, f"groups in the real token: {cl.get('groups')}")


def app_in(name: str, tenant: str, role: str, mfa: str = "") -> None:
    code, body, seen, why = sign_in(name, tenant)
    check(code == 200 and body["roles"] == [role] and (not mfa or (body["mfa"] is True and "authenticator code" in seen)),
          f"{name} signed in to {tenant} ({' and '.join(seen)}): roles {body.get('roles')}, second step {body.get('mfa')} {why}{body.get('reason', '')}")
    r = api("owner", "GET", f"sandbox/clients/{tenant}/team/{name}/sign-in").json()
    check(r["account"] == "ready" and r["fits"] and r["second_step"] is bool(mfa), f"the page says of {name}: {r['text']}")


def _version(name: str, tenant: str) -> int:
    return next(m["version"] for m in api("owner", "GET", f"sandbox/clients/{tenant}/team").json()["items"] if m["actor_id"] == name)


def app_roles(name: str, tenant: str, role: str) -> None:
    r = api("owner", "POST", f"sandbox/clients/{tenant}/team/{name}/roles", {"roles": [role], "expected_version": _version(name, tenant)})
    check(r.status_code == 200 and r.json()["sign_in"]["done"], f"{name} is {role} now, on both sides ({r.status_code} {r.json().get('error_code', '')})")


def app_life(name: str, tenant: str, to: str, there: str = "yes") -> None:
    r = api("owner", "POST", f"sandbox/clients/{tenant}/team/{name}/lifecycle", {"to": to, "expected_version": _version(name, tenant), "reason": "check"},
            **{"Idempotency-Key": secrets.token_hex(12)})
    b = r.json()
    check(r.status_code == 200 and b["sign_in"]["done"] is (there == "yes"), f"{name} is {to}; the sign-in service: {(b.get('sign_in') or {}).get('text')} {b.get('error_code', '')}")


def app_ended(name: str) -> None:
    r = api(name, "GET", "auth/session")
    check(r.status_code == 401, f"{name}'s open session ended at once ({r.status_code})")


def app_again(name: str, tenant: str, action: str) -> None:
    r = api("owner", "POST", f"sandbox/clients/{tenant}/team/{name}/sign-in", {"action": action, "spoke_with_person": True, "address_checked": True})
    b = r.json()
    check(r.status_code == 200 and b["done"], f"{action} for {name}: {b.get('text')} {b.get('error_code', '')}")
    if b["one_time_password"]:
        who = person(name)
        who["old"], who["password"] = who["password"], b["one_time_password"]
        save()


def app_never(name: str) -> None:
    """Nobody becomes a platform administrator on this way, and the owner's account is not touched."""
    r = api("owner", "POST", "sandbox/clients/platform-operator/invitations", {"actor_id": name, "display_name": name, "roles": ["platform_admin"],
                                                                                "email": f"{name}@bn.test", "address_checked": True})
    check(r.status_code in (403, 409, 422), f"a platform administrator is not made by an invitation ({r.status_code} {r.json().get('error_code')})")
    r = api("owner", "POST", "sandbox/clients/platform-operator/invitations", {"actor_id": "second", "display_name": "second", "roles": ["financial_reviewer"],
                                                                                "email": "owner@bn.test", "address_checked": True})
    check(r.status_code == 409, f"the address of a platform administrator gets no other role ({r.status_code} {r.json().get('error_code')})")


def by_link(name: str, word: str) -> None:
    who = person(name)
    link = mail(who["email"], word)
    c = client()
    back, seen, why = walk(c, c.get(link), who)
    check(back is None and "choose password" in seen, f"{name} used the e-mailed one-time link: {', '.join(seen)} ({why})")
    with client() as c2:
        _b, again, why = walk(c2, c2.get(link), dict(who))
    check("choose password" not in again and "set up authenticator" not in again, f"the same link does nothing a second time ({why})")


def accept(name: str, tenant: str) -> None:
    who, c = person(name), client()
    base = "http://backend:8000/sandbox/v1"  # the API's own two calls; the website's page for them is tested elsewhere
    r = c.post(base + "/invitations/accept/start", headers=ORIGIN, json={"tenant_id": tenant, "redirect_uri": CALLBACK})
    back, _seen, why = walk(c, c.get(r.json()["authorization_url"]), who)
    check(back, f"{name} signed in at the provider for the invitation {why}")
    r = c.post(base + "/invitations/accept/complete", headers=ORIGIN,
               json={"tenant_id": tenant, "token": who["invite"], "state": back["state"][0], "code": back["code"][0], "redirect_uri": CALLBACK})
    check(r.status_code == 200, f"{name} accepted the invitation to {tenant} at the API ({r.status_code} {r.json().get('error_code', '')})")


def member(name: str, tenant: str, role: str, other: str) -> None:
    code, body, seen, why = sign_in(name, tenant)
    check(code == 200 and body["roles"] == [role] and body["scope"]["tenant_id"] == tenant,
          f"{name} signed in to {tenant}: {' and '.join(seen)}; roles {body.get('roles')} {why}{body.get('reason', '')}")
    own, foreign = api(name, "GET", f"sandbox/clients/{tenant}"), api(name, "GET", f"sandbox/clients/{other}")
    print(f"idp:   own client {own.status_code}, other client {foreign.status_code} {foreign.json().get('error_code')}, "
          f"list of all clients {api(name, 'GET', 'sandbox/platform/clients').status_code}")
    check(own.status_code == 200 and own.json()["tenant_id"] == tenant and foreign.status_code in (403, 404)
          and other not in foreign.text.replace(f"/{other}", "") and api(name, "GET", "sandbox/platform/clients").status_code == 403,
          f"{name} sees {tenant} and nothing of {other}")
    denied(name, other, "NO_MEMBERSHIP")


def portal(name: str, tenant: str, other: str) -> None:
    code, body, seen, why = sign_in(name, tenant)
    check(code == 200 and body["roles"] == ["client_viewer"] and body["audience"] == "client", f"{name} signed in to {tenant} as {body.get('roles')} ({', '.join(seen)}) {why}")
    cl = real_claims(name)
    check(cl["amr"] == ["pwd"] and cl["email_verified"] is True, f"real token of a viewer without an authenticator: amr={cl['amr']}, address checked")
    foreign = api(name, "GET", f"sandbox/clients/{other}")
    everyone = api(name, "GET", "sandbox/platform/clients")
    check(foreign.status_code in (403, 404) and everyone.status_code == 403, f"{name} gets nothing of {other} ({foreign.status_code}) and no list of clients ({everyone.status_code})")
    denied(name, other, "NO_MEMBERSHIP")


def disabled_only(name: str) -> None:
    r = api(name, "GET", "auth/session")
    check(r.status_code == 200, f"known limit: switched off at the provider alone, {name}'s open session still works until it ends")


def suspension(name: str, tenant: str):
    team = api("owner", "GET", f"sandbox/clients/{tenant}/team").json()["items"]
    v = next(m["version"] for m in team if m["actor_id"] == name)
    return api("owner", "POST", f"sandbox/clients/{tenant}/team/{name}/lifecycle", {"to": "suspended", "expected_version": v, "reason": "check"},
               **{"Idempotency-Key": secrets.token_hex(12)})


def only_admin(name: str, tenant: str) -> None:
    r = suspension(name, tenant)
    check(r.status_code == 409 and r.json()["error_code"] == "LAST_ADMIN", f"known limit: the only administrator of a client cannot be suspended, a second one comes first ({r.status_code})")


def suspend(name: str, tenant: str) -> None:
    r = suspension(name, tenant)
    check(r.status_code == 200 and r.json()["effects"]["revoked_sessions"] >= 1, f"Super Admin suspended {name}: {r.json().get('effects')} {r.json().get('error_code', '')}")
    r = api(name, "GET", "auth/session")
    check(r.status_code == 401, f"{name}'s open session ended at once ({r.status_code})")


def locked_out(name: str) -> None:
    code, _b, _s, why = sign_in(name, "client-b")
    check(code == 0, f"{name} can no longer sign in at the provider ({why})")


def recover(name: str, tenant: str) -> None:
    who, c = person(name), client()
    old = who["password"]
    st = c.post(CONSOLE + "/api/auth/login", headers=ORIGIN, json={"redirect_uri": CALLBACK, "tenant_id": tenant, "brand_id": None, "property_id": None}).json()
    page = c.get(st["authorization_url"])
    m = re.search(r'href="([^"]*reset-credentials[^"]*)"', page.text)
    check(m, "the sign-in page offers password recovery")
    page = c.get(urljoin(AUTH, html.unescape(m.group(1))))
    action, data = form(page.text)
    r, _ = follow(c, c.post(action, data=data | {"username": who["email"]}))
    known = said(r.text)
    c3 = client()
    page = c3.get(urljoin(AUTH, html.unescape(re.search(r'href="([^"]*reset-credentials[^"]*)"', c3.get(st["authorization_url"]).text).group(1))))
    action, data = form(page.text)
    r, _ = follow(c3, c3.post(action, data=data | {"username": "nobody@bn.test"}))
    check(known and said(r.text) == known, "the page says the same for a known and an unknown address")
    back, seen, why = walk(c, c.get(mail(who["email"], "reset")), who)
    if "choose password" not in seen or old == who["password"]:
        sys.exit(f"idp: FAILED: recovery {seen} {why}")
    asked = ["password", "authenticator code"] if "totp" in who else ["password"]
    if back is None and seen != ["choose password"]:
        asked = seen[seen.index("choose password") + 1:]
    code, body, seen2, why = sign_in(name, tenant)
    check(code == 200 and seen2 == (["password", "authenticator code"] if "totp" in who else ["password"]),
          f"{name} recovered the password by e-mail and signed in with it (asked for {' and '.join(seen2)}): the authenticator stays as it was")
    if "totp" in who:
        check(back is None or "authenticator code" in seen, "the recovery link itself signs nobody in past the authenticator")
    code, _b, _s, why = sign_in(name, tenant, password=old)
    check(code == 0, f"the old password no longer works ({why})")


def guessing(name: str) -> None:
    for _ in range(5):
        sign_in(name, "client-a", password="wrong password " + secrets.token_hex(4))
    code, _b, _s, why = sign_in(name, "client-a")
    check(code == 0, f"after five wrong passwords even the right one waits ({why})")


def mailsink() -> None:
    import socketserver
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    box: list[dict] = []

    class Smtp(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            say = lambda t: self.wfile.write((t + "\r\n").encode())  # noqa: E731
            say("220 sink")
            to: list[str] = []
            while line := self.rfile.readline().decode("utf-8", "replace").strip():
                w = line[:4].upper()
                if w == "RCPT":
                    to.append(line)
                if w == "DATA":
                    say("354 go")
                    data = ""
                    while (x := self.rfile.readline().decode("utf-8", "replace")) not in (".\r\n", ""):
                        data += x[1:] if x.startswith("..") else x
                    box.append({"to": " ".join(to), "data": data})
                say("221 bye" if w == "QUIT" else "250 ok")
                if w == "QUIT":
                    return

    class Show(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(box).encode())

        def log_message(self, *_a) -> None:
            pass

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    threading.Thread(target=socketserver.ThreadingTCPServer(("0.0.0.0", 2525), Smtp).serve_forever, daemon=True).start()
    HTTPServer(("0.0.0.0", 8026), Show).serve_forever()


if __name__ == "__main__":
    globals()[sys.argv[1]](*sys.argv[2:])
    save()
