"""The administration of Keycloak as far as ``core.sign_in_accounts`` uses it, in memory (Mission 47). It is not Keycloak: the real one is tried by
``tools/ci/idp_up_check.sh``. It answers only what the proxy lets through; every other address fails the test."""

from __future__ import annotations

import json
import re
import uuid
from urllib.parse import parse_qs

import httpx

REALM = "/admin/realms/test"
U = r"/users/([0-9a-f-]{36})"


class Keycloak:
    def __init__(self, groups: list[str], secret: str) -> None:
        self.groups = {g: str(uuid.uuid4()) for g in groups}
        self.secret, self.users, self.mails, self.calls = secret, {}, [], []
        self.down = False
        self.fail: str | None = None  # a part of an address that answers 500
        self.token = "t-" + uuid.uuid4().hex

    # ---- what a test looks at or does as somebody else
    def by(self, email: str) -> dict:
        return next(u for u in self.users.values() if u["email"] == email)

    def add(self, email: str, *groups: str, sub: str | None = None, enabled: bool = True, password: bool = True, otp: bool = False) -> dict:
        i = sub or str(uuid.uuid4())
        self.users[i] = {"id": i, "username": email, "email": email, "enabled": enabled, "emailVerified": True, "requiredActions": [],
                         "_groups": set(groups), "_cred": {**({str(uuid.uuid4()): "password"} if password else {}), **({str(uuid.uuid4()): "otp"} if otp else {})},
                         "_out": 0}
        return self.users[i]

    def finished(self, email: str, *, otp: bool = False) -> None:
        """The person opened the link, or used the password that works once, and did what was asked."""
        u = self.by(email)
        u["_cred"] = {str(uuid.uuid4()): "password", **({str(uuid.uuid4()): "otp"} if otp else {})}
        u["requiredActions"], u["emailVerified"] = [], True

    # ---- the service
    def __call__(self, r: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        path, m, q = r.url.path, r.method, {k: v[0] for k, v in parse_qs(r.url.query.decode()).items()}
        self.calls.append(f"{m} {path}")
        if self.fail and self.fail in f"{m} {path}":
            return httpx.Response(500, json={"errorMessage": "secret internal words"})
        if path == "/realms/test/protocol/openid-connect/token" and m == "POST":
            good = httpx.BasicAuth("brain-nexus-people", self.secret)._auth_header
            assert r.headers["authorization"] == good and parse_qs(r.content.decode()) == {"grant_type": ["client_credentials"]}
            return httpx.Response(200, json={"access_token": self.token, "expires_in": 60})
        if r.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        body = json.loads(r.content) if r.content else None
        if (m, path) == ("GET", f"{REALM}/groups"):
            return httpx.Response(200, json=[{"id": i, "name": g} for g, i in self.groups.items()])
        if path == f"{REALM}/users":
            if m == "GET":
                assert q["exact"] == "true"
                return httpx.Response(200, json=[self._show(u) for u in self.users.values() if u["email"] == q["email"]])
            if any(u["email"] == body["email"] for u in self.users.values()):
                return httpx.Response(409)
            assert "groups" not in body and "credentials" not in body
            u = self.add(body["email"], password=False)
            u.update({k: body[k] for k in ("enabled", "emailVerified", "requiredActions")})
            return httpx.Response(201)
        x = re.fullmatch(REALM + U + r"(?:/([a-z-]+)(?:/([0-9a-f-]{36}))?)?", path)
        assert x, f"an address the proxy does not let through: {m} {path}"
        u = self.users.get(x[1])
        if u is None:
            return httpx.Response(404)
        what = (m, x[2], bool(x[3]))
        if what == ("GET", None, False):
            return httpx.Response(200, json=self._show(u))
        if what == ("PUT", None, False):
            assert body["email"] == u["email"] and body["username"], "the whole record goes back"
            u.update({k: v for k, v in body.items() if not k.startswith("_")})
        elif what == ("GET", "groups", False):
            return httpx.Response(200, json=[{"id": self.groups.get(g, str(uuid.uuid4())), "name": g} for g in sorted(u["_groups"])])
        elif what in (("PUT", "groups", True), ("DELETE", "groups", True)):
            g = next(k for k, v in self.groups.items() if v == x[3])
            (u["_groups"].add if m == "PUT" else u["_groups"].discard)(g)
        elif what == ("GET", "credentials", False):
            return httpx.Response(200, json=[{"id": i, "type": t} for i, t in u["_cred"].items()])
        elif what == ("DELETE", "credentials", True):
            del u["_cred"][x[3]]
        elif what == ("POST", "logout", False):
            u["_out"] += 1
        elif what == ("PUT", "reset-password", False):
            assert body["temporary"] is True and len(body["value"]) == 20
            u["_cred"] = {**{i: t for i, t in u["_cred"].items() if t != "password"}, str(uuid.uuid4()): "password"}
            u["requiredActions"], u["_last"] = sorted({*u["requiredActions"], "UPDATE_PASSWORD"}), body["value"]
        elif what == ("PUT", "execute-actions-email", False):
            assert q == {"lifespan": "86400"}
            self.mails.append((u["email"], body))
        else:
            raise AssertionError(f"not used by the application: {m} {path}")
        return httpx.Response(204)

    @staticmethod
    def _show(u: dict) -> dict:
        return {k: v for k, v in u.items() if not k.startswith("_")} | {"access": {"manage": True}}
