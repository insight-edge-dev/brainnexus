"""The keys of the providers, managed by the Super Admin in the application (PROPOSED ADR-0085; beyond RC4, pre-T00).

The web backend can only write: it seals a new key for the worker that needs it (``connectors.keybox``) and stores the sealed form, the
last four characters, the version, who and when. It cannot open what it stored, and no answer, log or audit record holds a key. The
worker (``connectors.keyring``) opens it, asks the provider one free question and says what came out.

The platform's own app at Google and Meta (its id and secret) and its account at Cloudinary stand on the same page. The web backend itself and
one worker need them (the publisher worker the app, the generation worker the account), so they are sealed for these two, once for each; both
read them through ``connectors.app_secrets``. They count at once: the provider is asked before they are stored when this server may reach it, else
the page says that nobody checked them. The tokens of single accounts are not here.

Which key counts (``standing``): the newest version that passed its check. A newer one that did not pass yet changes nothing. A withdrawn
key closes the provider: the file of the server counts again only after a person says so.

Budgets, approvals and what was used so far belong to the provider, not to the key: another key changes none of them.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

ENV_NAME = {"openai": "OPENAI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY", "heygen": "HEYGEN_API_KEY"}


@dataclass(frozen=True)
class Field:
    name: str      # the setting it stands for
    label: str
    look: str      # what a complete value looks like
    secret: bool = True
    required: bool = True
    hint: str = ""


@dataclass(frozen=True)
class Kind:
    name: str
    receivers: tuple[str, ...]
    fields: tuple[Field, ...]
    app: bool = False  # read by the web backend itself: it counts at once
    what: str = "key"  # what the page calls it: key | app | keys


_ANY = r"[\x21-\x7e]{16,1024}"
KINDS: dict[str, Kind] = {
    **{p: Kind(n, ("generation",), (Field(ENV_NAME[p], "Key", _ANY),)) for p, n in (("openai", "OpenAI"), ("elevenlabs", "ElevenLabs"), ("heygen", "HeyGen"))},
    "google": Kind("Google and YouTube", ("web", "publisher"), (
        Field("GOOGLE_PROJECT_ID", "Project ID", r"[a-z][a-z0-9-]{4,28}[a-z0-9]", secret=False),
        Field("GOOGLE_CLIENT_ID", "Client ID", r"\d{6,}-[a-z0-9]{8,}\.apps\.googleusercontent\.com", secret=False, hint="It ends in .apps.googleusercontent.com"),
        Field("GOOGLE_CLIENT_SECRET", "Client secret", _ANY),
        Field("YOUTUBE_API_KEY", "API key", _ANY, required=False, hint="May stay empty: nothing in the application uses it yet")), app=True, what="app"),
    "meta": Kind("Meta (Instagram and Facebook)", ("web", "publisher"), (
        Field("META_APP_ID", "App ID", r"\d{8,20}", secret=False), Field("META_APP_SECRET", "App secret", r"[0-9a-f]{32}")), app=True, what="app"),
    "cloudinary": Kind("Cloudinary", ("web", "generation"), (
        Field("CLOUDINARY_CLOUD_NAME", "Cloud name", r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", secret=False),
        Field("CLOUDINARY_API_KEY", "API key", r"\d{10,20}", secret=False, hint="Digits only"),
        Field("CLOUDINARY_API_SECRET", "API secret", _ANY)), app=True, what="keys"),
}
APP_FIELDS = {f.name: p for p, k in KINDS.items() if k.app for f in k.fields}
# A provider whose key no program reads yet: the page offers no field for it. Mission 48: "meta" is read by ``publishing.facebook.connections``.
WAITS_FOR_READER: frozenset[str] = frozenset()
UNCHECKED = "TAKEN_UNCHECKED"
NO_ANSWER_AFTER = timedelta(minutes=2)
# Shown without a field to type into: no program of this release would read a key entered here.
NOT_YET = (
    ("whatsapp", "WhatsApp", "There is no integration that uses a key yet."),
    ("market_data", "Market data", "There is no integration that uses a key yet."),
)
# What a key of one provider looks like, only to catch one that was pasted into the wrong place before it is sent anywhere.
_LOOKS = (("openai", re.compile(r"^sk-")), ("elevenlabs", re.compile(r"^sk_[0-9a-f]{20}")))


@dataclass(frozen=True)
class Standing:
    source: str                 # page | file | closed
    use: dict[str, Any] | None  # the version in use (source page)
    waiting: dict[str, Any] | None  # a newer version that has not passed: not checked yet, or refused
    since: datetime | None


@dataclass(frozen=True)
class Records:
    versions: dict[str, list[dict[str, Any]]]       # provider -> newest first, without the ciphertext
    passed: frozenset[int]
    results: dict[tuple[str, int | None], dict[str, Any]]  # (provider, version record) -> its newest result
    asked: dict[str, dict[str, Any]]
    files: dict[str, dict[str, Any]]


def read(conn: Connection) -> Records:
    """The caller's transaction is scoped to the platform's organization."""
    versions: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute(text("SELECT seq, provider_id, kind, version, last4, label, reason, actor_id, created_at, destroyed_at"
                               " FROM provider_credentials ORDER BY seq DESC")).mappings():
        versions.setdefault(r["provider_id"], []).append(dict(r))
    results = {(r["provider_id"], r["credential_seq"]): dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (provider_id, credential_seq) provider_id, credential_seq, seq, ok, code, facts, created_at FROM provider_credential_checks"
        " WHERE kind = 'RESULT' ORDER BY provider_id, credential_seq, seq DESC")).mappings()}
    last = [dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (provider_id, kind) provider_id, kind, seq, ok, facts, created_at FROM provider_credential_checks WHERE kind <> 'RESULT'"
        " ORDER BY provider_id, kind, seq DESC")).mappings()]
    passed = frozenset(conn.execute(text("SELECT DISTINCT credential_seq FROM provider_credential_checks WHERE kind = 'RESULT' AND ok"
                                         " AND credential_seq IS NOT NULL")).scalars())
    return Records(versions, passed, results, {r["provider_id"]: r for r in last if r["kind"] == "ASK"},
                   {r["provider_id"]: r for r in last if r["kind"] == "FILE"})


def standing(provider: str, rec: Records) -> Standing:
    waiting = None
    for v in rec.versions.get(provider, ()):
        if v["kind"] == "REVOKE":
            return Standing("closed", None, waiting, v["created_at"])
        if v["kind"] == "USE_FILE":
            return Standing("file", None, waiting, v["created_at"])
        if v["seq"] in rec.passed:
            return Standing("page", v, waiting, v["created_at"])
        if waiting is None and v["destroyed_at"] is None:
            waiting = v
    return Standing("file", None, waiting, None)


def target(provider: str, rec: Records) -> tuple[str, int | None] | None:
    """What a check is about: the newest version that waits, else the key in use. ``None``: the provider is closed."""
    s = standing(provider, rec)
    if s.waiting is not None:
        return "page", s.waiting["seq"]
    return None if s.source == "closed" else (s.source, s.use["seq"] if s.use else None)


def newest_result(provider: str, rec: Records) -> int:
    return max((r["seq"] for (p, _c), r in rec.results.items() if p == provider), default=0)


def asked(provider: str, rec: Records) -> dict[str, Any] | None:
    """A person's question that the worker did not answer yet."""
    a = rec.asked.get(provider)
    return a if a is not None and a["seq"] > newest_result(provider, rec) else None


def changed_at(conn: Connection) -> datetime | None:
    """When another key began to count for the last time. It may belong to another account: plan and credits are read again."""
    return conn.execute(text(
        "SELECT max(at) FROM (SELECT min(created_at) AS at FROM provider_credential_checks WHERE kind = 'RESULT' AND ok AND credential_seq IS NOT NULL"
        " AND provider_id = ANY(:p) GROUP BY credential_seq UNION ALL SELECT created_at FROM provider_credentials WHERE kind = 'USE_FILE'"
        " AND provider_id = ANY(:p)) x"), {"p": [k for k, v in KINDS.items() if not v.app]}).scalar()


def offered() -> dict[str, Kind]:
    return {p: k for p, k in KINDS.items() if p not in WAITS_FOR_READER}


def ask_google(db: Any, values: dict[str, str]) -> Any:
    """Does Google know this client? A grant that cannot exist is sent: "no such grant" means that the client is right. ``None``: this server may
    not reach Google (the switch for connecting channels, the approved record of the connector, an AI or test session)."""
    from brain_nexus.connectors.key_check import Checked
    from brain_nexus.core.connector_records import asker
    from brain_nexus.core.human_session import is_agent_session
    from brain_nexus.publishing.youtube.config import load_youtube_config
    from brain_nexus.publishing.youtube.google_api import GoogleApi, GoogleApiError
    from brain_nexus.publishing.youtube.transport import (
        ConnectOnlyTransport,
        connect_allowed,
    )

    flag = load_youtube_config().connect_flag
    if not connect_allowed(flag)[0] or is_agent_session(os.environ):
        return None
    try:
        GoogleApi(ConnectOnlyTransport(flag, record=asker(db)), values["GOOGLE_CLIENT_ID"], values["GOOGLE_CLIENT_SECRET"]).refresh("no-grant-only-a-check")
    except GoogleApiError as e:
        if e.code == "TRANSPORT_DISABLED":
            return None
        code = {"INVALID_GRANT": "OK", "INVALID_CLIENT": "KEY_REJECTED", "UNAUTHENTICATED": "KEY_REJECTED", "UNKNOWN_OUTCOME": "PROVIDER_NOT_REACHED",
                "RATE_LIMITED": "RATE_LIMITED"}.get(e.code, "PROVIDER_ERROR")
        return Checked(code == "OK", code)
    return Checked(False, "ANSWER_NOT_READABLE")


def ask_meta(db: Any, values: dict[str, str]) -> Any:
    """Does Meta know this app and its secret? One request for a token of the app itself; it changes nothing and the token is dropped. ``None``: this
    server may not reach Meta (the switch for connecting Pages, the approved record of the connector, an AI or test session)."""
    from brain_nexus.connectors.key_check import Checked
    from brain_nexus.core.connector_records import asker
    from brain_nexus.core.human_session import is_agent_session
    from brain_nexus.publishing.facebook.api import FacebookApi, act
    from brain_nexus.publishing.platforms.channel_transport import (
        ChannelApiError,
        GuardedTransport,
        load_channel_config,
    )

    cfg = load_channel_config("facebook")
    if not _meta_on() or is_agent_session(os.environ):
        return None
    try:
        FacebookApi(GuardedTransport(cfg, "Facebook", act, record=asker(db)), values["META_APP_ID"], values["META_APP_SECRET"]).check_app()
    except ChannelApiError as e:
        if e.code == "OFF":
            return None
        return Checked(False, {"REJECTED": "KEY_REJECTED", "UNAUTHENTICATED": "KEY_REJECTED", "FORBIDDEN": "KEY_REJECTED", "NO_ANSWER": "PROVIDER_NOT_REACHED",
                               "RATE_LIMITED": "RATE_LIMITED", "UNREADABLE": "ANSWER_NOT_READABLE"}.get(e.code, "PROVIDER_ERROR"))
    return Checked(True, "OK")


def ask_cloudinary(_db: Any, values: dict[str, str]) -> Any:
    """Does Cloudinary know this account? One free ``GET /ping`` that reads and changes nothing. ``None``: not from this server (the switch for
    storing media there, an AI or test session)."""
    from brain_nexus.connectors.key_check import Checked
    from brain_nexus.core.human_session import is_agent_session
    from brain_nexus.media import cloudinary_store as cs

    if not cs.on_server() or is_agent_session(os.environ):
        return None
    try:
        status = cs.admin_ping(cs.CloudinaryCredentials.of(values))["http_status"]
    except cs.CloudinaryNotConfigured:
        return Checked(False, "KEY_REJECTED")
    except cs.CloudinaryError:
        return Checked(False, "PROVIDER_NOT_REACHED")
    code = {200: "OK", 401: "KEY_REJECTED", 404: "KEY_REJECTED", 403: "NOT_PERMITTED", 420: "RATE_LIMITED", 429: "RATE_LIMITED"}.get(status, "PROVIDER_ERROR")
    return Checked(code == "OK", code)


def _google_on() -> bool:
    from brain_nexus.publishing.youtube.config import load_youtube_config
    from brain_nexus.publishing.youtube.transport import connect_allowed

    return connect_allowed(load_youtube_config().connect_flag)[0]


def _meta_on() -> bool:
    from brain_nexus.publishing.platforms.channel_transport import load_channel_config

    return load_channel_config("facebook").allowed("connect")[0]


def _cloudinary_on() -> bool:
    from brain_nexus.media.cloudinary_store import on_server

    return on_server()


# May this server speak to the provider at all? Its own switch says it: connecting accounts, storing media.
SWITCHED_ON = {"google": _google_on, "meta": _meta_on, "cloudinary": _cloudinary_on}


class ProviderKeys:
    """``checks``: how what this program reads itself is checked; a test gives its own."""

    def __init__(self, svc: Any, checks: dict[str, Any] | None = None):
        from brain_nexus.core.clients import ClientStore

        self.db, self.settings = svc.db, svc.settings
        self._clients = ClientStore(svc.db, svc.settings)
        self._checks = {"google": lambda db, v: ask_google(db, v), "meta": lambda db, v: ask_meta(db, v),
                        "cloudinary": lambda db, v: ask_cloudinary(db, v)} if checks is None else checks

    # ---- who -------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _writer(p: Any) -> None:
        """A person who is Super Admin (the role needs a second factor on every request, ``core.oidc``); never an AI or test session."""
        from brain_nexus.core.clients import ClientError, require_platform_admin
        from brain_nexus.core.human_session import is_agent_session

        require_platform_admin(p)
        if is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody changes a key")

    @staticmethod
    def _known(provider: str) -> Kind:
        from brain_nexus.core.clients import ClientError

        k = offered().get(provider)
        if k is None:
            raise ClientError(404, "PROVIDER_KEY_NOT_SUPPORTED", "a key of this provider cannot be managed here yet")
        return k

    # ---- reading ---------------------------------------------------------------------------------------------------------------
    def view(self, p: Any) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.production_b9c_handover import (
            generation_ready,
        )
        from brain_nexus.core.clients import operator_tenant, require_platform_admin

        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            rec = read(conn)
        now, there = datetime.now(timezone.utc), offered()
        return {"can_store": all(self._public(r) is not None for k in there.values() for r in k.receivers), "worker_running": generation_ready(),
                "items": [self._item(k, there[k], rec, now) for k in there],
                "not_yet": [*({"provider_id": k, "name": KINDS[k].name, "text": "Accounts of it cannot be connected yet."} for k in sorted(WAITS_FOR_READER)),
                            *({"provider_id": k, "name": n, "text": t} for k, n, t in NOT_YET)]}

    @staticmethod
    def _public(receiver: str) -> bytes | None:
        from brain_nexus.connectors import keybox

        try:
            return keybox.public_half(os.environ, receiver)
        except keybox.KeyboxError:
            return None

    def _can_ask(self, provider: str, kind: Kind) -> bool:
        """The key of an AI service is checked by the worker, whatever is switched on here."""
        return not kind.app or (provider in self._checks and SWITCHED_ON[provider]())

    @staticmethod
    def _version(v: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if v is None else {"version": v["version"], "last4": v["last4"], "label": v["label"], "by": v["actor_id"], "at": v["created_at"]}

    @staticmethod
    def _check(r: dict[str, Any] | None) -> dict[str, Any] | None:
        if r is None or r["code"] == UNCHECKED:
            return None
        f = r["facts"]
        return {"ok": r["ok"], "code": r["code"], "at": r["created_at"], "can": f.get("can") or [], "plan": f.get("plan"),
                "missing_models": f.get("missing_models") or []}

    @staticmethod
    def _file_has(provider: str, kind: Kind, rec: Records) -> bool | None:
        """The AI services: as the worker saw its own file. An app: as this program sees its own settings, by name only."""
        if not kind.app:
            f = rec.files.get(provider)
            return f["ok"] if f else None
        return all((os.environ.get(f.name) or "").strip() for f in kind.fields if f.required)

    def _item(self, provider: str, kind: Kind, rec: Records, now: datetime) -> dict[str, Any]:
        s, ask, has = standing(provider, rec), asked(provider, rec), self._file_has(provider, kind, rec)
        in_use = None if s.source == "closed" else rec.results.get((provider, s.use["seq"] if s.use else None))
        if in_use is not None and s.source == "file" and s.since is not None and in_use["created_at"] < s.since:
            in_use = None  # the check was before the file was chosen again
        can_ask = self._can_ask(provider, kind)
        in_use, new = self._check(in_use), self._check(rec.results.get((provider, s.waiting["seq"]))) if s.waiting else None
        open_since = ask["created_at"] if ask else s.waiting["created_at"] if s.waiting and new is None else None
        state = "closed" if s.source == "closed" else "no_key" if s.source == "file" and has is False else \
            "not_checked" if in_use is None else "works" if in_use["ok"] else "problem"
        return {"provider_id": provider, "name": kind.name, "app": kind.app, "what": kind.what, "can_ask": can_ask,
                "fields": [{"name": f.name, "label": f.label, "secret": f.secret, "required": f.required, "hint": f.hint} for f in kind.fields],
                "source": s.source, "state": state, "file_has_key": has, "in_use": self._version(s.use), "check": in_use,
                "waiting": self._version(s.waiting), "waiting_check": new, "open_since": open_since,
                "no_answer": open_since is not None and now - open_since > NO_ANSWER_AFTER,
                "may_check": s.source == "page" and can_ask if kind.app else
                s.waiting is not None or s.source == "page" or (s.source == "file" and has is not False),
                "may_revoke": s.source != "closed" or s.waiting is not None, "may_use_file": s.source != "file" or s.waiting is not None,
                "history": [{"kind": v["kind"], "version": v["version"], "last4": v["last4"], "by": v["actor_id"], "at": v["created_at"], "reason": v["reason"],
                             "destroyed": v["destroyed_at"] is not None} for v in rec.versions.get(provider, [])[:20]]}

    # ---- changing --------------------------------------------------------------------------------------------------------------
    def _add(self, p: Any, provider: str, event: str, table: str = "provider_credentials", values: dict[str, str] | None = None, result: Any = None,
             **v: Any) -> dict[str, Any]:
        from brain_nexus.connectors import keybox
        from brain_nexus.core.approval_decision import human_key
        from brain_nexus.core.clients import operator_tenant

        op, row = operator_tenant(), {"tenant_id": operator_tenant(), "provider_id": provider, "actor_id": p.actor_id, **v}
        self._clients.ensure_operator()
        with self.db.scoped(op) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('provider_credentials|' || :t || '|' || :p, 0))"), {"t": op, "p": provider})
            if table == "provider_credentials":
                row["user_id"] = human_key(conn, op, p.actor_id, p.user_id)
            if values is not None:
                kind = KINDS[provider]
                n = conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM provider_credentials WHERE provider_id = :p"), {"p": provider}).scalar_one()
                boxes = {}
                for r in kind.receivers:
                    public = self._public(r)
                    assert public is not None  # ``put`` asked
                    boxes[r] = {"key_id": keybox.key_id(public), "box": keybox.seal(public, values, where=keybox.installation(self.settings), receiver=r,
                                                                                   provider=provider, version=n).hex()}
                secret = next(values[f.name] for f in kind.fields if f.secret)
                row |= {"version": n, "last4": secret[-4:], "sealed": json.dumps(boxes),
                        "label": next((values[f.name] for f in kind.fields if not f.secret), None)}
            seq = conn.execute(text(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(f'CAST(:{k} AS jsonb)' if k == 'sealed' else f':{k}' for k in row)})"
                                    " RETURNING seq"), row).scalar_one()
            self._clients._audit(conn, op, p.actor_id, f"provider_key.{event}", provider, {
                "seq": seq, "provider": provider, **{k: row[k] for k in ("version", "last4", "label", "reason") if row.get(k)}})
            if result is not None:
                self._result(conn, p, provider, seq, result)
        return self.view(p)

    def _result(self, conn: Connection, p: Any, provider: str, seq: int, result: Any) -> None:
        from brain_nexus.core.clients import operator_tenant

        conn.execute(text("INSERT INTO provider_credential_checks (tenant_id, provider_id, kind, credential_seq, ok, code, actor_id)"
                          " VALUES (:t, :p, 'RESULT', :s, :o, :c, :a)"),
                     {"t": operator_tenant(), "p": provider, "s": seq, "o": result.ok, "c": result.code, "a": p.actor_id})
        self._clients._audit(conn, operator_tenant(), p.actor_id, "provider_key.checked", provider,
                             {"provider": provider, "record": seq, "ok": result.ok, "code": result.code}, ok=result.ok)

    def put(self, p: Any, provider: str, values: dict[str, str]) -> dict[str, Any]:
        """A new version. The key of an AI service counts after the worker's free check, the one before it stays in use until then."""
        from brain_nexus.connectors.key_check import Checked
        from brain_nexus.core.clients import ClientError

        self._writer(p)
        kind = self._known(provider)
        got = {k: v.strip() for k, v in values.items() if v.strip()}
        if set(got) - {f.name for f in kind.fields}:
            raise ClientError(422, "PROVIDER_KEY_FORM", "this form has a field that this provider does not have")
        for f in kind.fields:
            if (f.required or f.name in got) and not re.fullmatch(f.look, got.get(f.name, "")):
                raise ClientError(422, "PROVIDER_KEY_FORM", f"{f.label}: this is not complete. Copy it once more, without spaces or line ends")
        if other := next((k for k, look in _LOOKS if k != provider and any(look.search(got[f.name]) for f in kind.fields if f.secret and f.name in got)), None):
            raise ClientError(422, "PROVIDER_KEY_OF_ANOTHER", f"this looks like a key of {KINDS[other].name}, not of {kind.name}")
        if any(self._public(r) is None for r in kind.receivers):
            raise ClientError(409, "KEYBOX_MISSING", "this installation cannot seal keys yet: run the installer of this release once")
        result = None
        if kind.app:
            ask = self._checks.get(provider)
            result = ask(self.db, got) if ask else None
            if result is not None and result.code == "KEY_REJECTED":
                raise ClientError(422, "PROVIDER_APP_REFUSED", f"{kind.name} does not know what was entered. Nothing was stored; what was there before stays in use")
            if result is None or not result.ok:
                result = Checked(True, UNCHECKED)
        return self._add(p, provider, "set", values=got, result=result, kind="SET")

    def revoke(self, p: Any, provider: str, reason: str) -> dict[str, Any]:
        self._writer(p)
        self._known(provider)
        return self._add(p, provider, "revoked", kind="REVOKE", reason=reason.strip())

    def use_file(self, p: Any, provider: str, reason: str) -> dict[str, Any]:
        self._writer(p)
        self._known(provider)
        return self._add(p, provider, "file_chosen", kind="USE_FILE", reason=reason.strip())

    def ask(self, p: Any, provider: str) -> dict[str, Any]:
        """One free question to the provider: by the worker, for an app by this program. Nothing is ordered."""
        from brain_nexus.core.clients import ClientError, operator_tenant

        self._writer(p)
        kind = self._known(provider)
        with self.db.scoped(operator_tenant()) as conn:
            rec = read(conn)
        what = target(provider, rec)
        if what is None:
            raise ClientError(409, "PROVIDER_KEY_CLOSED", "there is no key in use to check")
        if kind.app:
            return self._ask_app(p, provider, what[1])
        a = asked(provider, rec)
        if a is not None and datetime.now(timezone.utc) - a["created_at"] < NO_ANSWER_AFTER:
            return self.view(p)  # asked already
        return self._add(p, provider, "check_asked", table="provider_credential_checks", kind="ASK")

    def _ask_app(self, p: Any, provider: str, seq: int | None) -> dict[str, Any]:
        from brain_nexus.connectors.app_secrets import AppSecrets
        from brain_nexus.connectors.key_check import Checked
        from brain_nexus.core.clients import ClientError, operator_tenant

        ask = self._checks.get(provider)
        if seq is None or ask is None or not self._can_ask(provider, KINDS[provider]):
            raise ClientError(409, "PROVIDER_CHECK_OFF", "this server cannot check it: this provider is switched off here, or it stands in the settings file")
        values = AppSecrets(self.db, self.settings, "web", os.environ).current(provider)
        result = ask(self.db, values) if values else Checked(False, "KEY_NOT_READABLE")
        if result is None:
            raise ClientError(409, "PROVIDER_CHECK_OFF", "this server may not reach the provider at the moment")
        with self.db.scoped(operator_tenant()) as conn:
            self._result(conn, p, provider, seq, result)
        return self.view(p)


__all__ = ["APP_FIELDS", "ENV_NAME", "KINDS", "NOT_YET", "UNCHECKED", "WAITS_FOR_READER", "ProviderKeys", "Records", "Standing", "asked", "changed_at", "newest_result",
           "offered", "read", "standing", "target"]
