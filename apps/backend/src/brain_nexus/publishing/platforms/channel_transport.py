"""The one way out to Telegram and to Facebook (Mission 48, T07; PROPOSED, beyond RC4; switched off as shipped).

It follows ``youtube.transport`` and uses its HTTP client (``exchange``). A platform says which exact addresses it needs and what each of them does
(``Way.act``): ``connect`` (somebody connects a channel), ``read``, ``send`` (it can make a post exist, or hands over a file for one). An address that
is not named is refused. The guarded way refuses before anything leaves unless all of this holds at the moment of the request:

* the switch of this platform is 1: ``connect`` needs ``BN_<PLATFORM>_CONNECT_ENABLED``, ``send`` needs ``BN_<PLATFORM>_PUBLISH_ENABLED``, ``read``
  one of the two;
* this is a staging or production server, and not a test with the real client;
* ``send``: this program is the publisher worker (``youtube.transport.uploads_here``);
* the record that two administrators keep about this connector allows it (``core.connector_records``).

Whether a job may be sent at all is decided by ``publishing.live_upload`` through the gate, never here. Without a switch the stand-in of the platform
answers and everything it makes is marked as made up. The key of a Telegram bot is a part of the address: an address never goes into a message or a log.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env
from brain_nexus.publishing.youtube.transport import (
    Record,
    TransportDisabled,
    TransportError,
    TransportResponse,
    exchange,
    uploads_here,
)

Act = Literal["connect", "read", "send"]


def _get_setting() -> Callable[[str], str | None]:
    from brain_nexus.connectors import (
        app_secrets,  # what a Super Admin entered on the page counts first (Mission 47)
    )

    try:
        from brain_nexus.config.environment import bootstrap_environment

        src = bootstrap_environment()
    except Exception:  # noqa: BLE001 - configuration errors surface through load_settings, not here
        src = {}
    return lambda k: app_secrets.value(k, lambda: src.get(k) or os.environ.get(k))


@dataclass(frozen=True)
class ChannelConfig:
    """The switches of one platform and, for Facebook, its app at Meta. Secrets are read when they are needed and never kept here."""

    platform: str
    connect_flag: bool = False
    publish_flag: bool = False
    redirect_uris: tuple[str, ...] = ()
    get: Callable[[str], str | None] = field(repr=False, compare=False, default=lambda k: None)

    def allowed(self, act: Act, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
        env, P = os.environ if environ is None else environ, self.platform.upper()
        on = {"connect": self.connect_flag, "send": self.publish_flag, "read": self.connect_flag or self.publish_flag}[act]
        if not on:
            return False, {"connect": f"BN_{P}_CONNECT_ENABLED is not 1", "send": f"BN_{P}_PUBLISH_ENABLED is not 1"}.get(
                act, f"neither BN_{P}_CONNECT_ENABLED nor BN_{P}_PUBLISH_ENABLED is 1")
        try:
            deployed = canonical_env(env.get("BN_ENV")) in DEPLOYED
        except ConfigError:
            deployed = False
        return (True, "allowed") if deployed else (False, "it is possible only on a staging or production server")


def load_channel_config(platform: str, get: Callable[[str], str | None] | None = None) -> ChannelConfig:
    get, P = get or _get_setting(), platform.upper()
    uris = tuple(dict.fromkeys(u.strip() for u in (get(f"BN_{P}_REDIRECT_URIS") or "").split(",") if u.strip()))
    return ChannelConfig(platform, connect_flag=(get(f"BN_{P}_CONNECT_ENABLED") or "0").strip() == "1",
                         publish_flag=(get(f"BN_{P}_PUBLISH_ENABLED") or "0").strip() == "1", redirect_uris=uris, get=get)


class ChannelTransport(Protocol):
    name: str
    synthetic: bool

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
                form: Mapping[str, str] | None = None, json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse: ...


@dataclass
class GuardedTransport:
    """The real addresses of one platform. ``act``: what a request does, ``None``: it is not one we make. ``send``: the way out; a test gives its own,
    the real one is never used under test. ``uploads``: this program may send (``None``: only the publisher worker)."""

    config: ChannelConfig
    label: str
    act: Callable[[str, str], Act | None]
    environ: Mapping[str, str] | None = None
    send: Any = exchange
    record: Record | None = None
    uploads_flag: bool | None = None
    name: str = "real"
    synthetic: bool = False

    @property
    def uploads(self) -> bool:
        return uploads_here() if self.uploads_flag is None else self.uploads_flag

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
                form: Mapping[str, str] | None = None, json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        act = self.act(method, url)
        if act is None:
            raise TransportDisabled(f"this is no request the application makes to {self.label}; nothing was sent")
        ok, why = self.config.allowed(act, self.environ)
        if ok and self.send is exchange and "PYTEST_CURRENT_TEST" in os.environ:
            ok, why = False, f"the real way to {self.label} is never used under test"
        if ok and act == "send" and not self.uploads:
            ok, why = False, "only the publisher worker sends"
        if not ok:
            raise TransportDisabled(f"{self.label} is off for this: {why}; nothing was sent")
        no = self.record(self.config.platform, "send" if act == "send" else "read") if self.record else (
            "", "nobody said which approved record allows this connector")
        if no is not None:
            raise TransportDisabled(f"{self.label} is refused: {no[1]}; nothing was sent")
        return self.send(method, url, headers=headers, params=params, form=form, json_body=json_body, body=body, timeout_s=timeout_s)


def multipart(fields: Mapping[str, str], files: Mapping[str, tuple[str, str, bytes]], boundary: str) -> tuple[bytes, str]:
    """(body, content type) of ``multipart/form-data``. ``files``: field -> (file name, type, bytes); the names are ours, never typed by a person."""
    out = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode() + v.encode("utf-8") + b"\r\n" for k, v in fields.items()]
    out += [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{n}"\r\nContent-Type: {t}\r\n\r\n'.encode() + data + b"\r\n"
            for k, (n, t, data) in files.items()]
    return b"".join(out) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


class ChannelApiError(Exception):
    """What went wrong at the platform, in our own words. ``code``:

    ``RATE_LIMITED`` (with the seconds to wait when the platform named them), ``UNAUTHENTICATED`` (the key does not count any more), ``FORBIDDEN``,
    ``REJECTED`` (it said no to this content), ``BLOCKED`` (the platform blocked the account for its rules), ``DUPLICATE``, ``NOT_FOUND``,
    ``TEMPORARY`` (its own trouble), ``NO_ANSWER`` and ``UNREADABLE`` (nobody knows what happened), ``OFF`` (we did not send it)."""

    def __init__(self, code: str, *, retry_after_s: float | None = None, said: Any = None):
        super().__init__(code)
        self.code, self.retry_after_s = code, retry_after_s
        self.said = said  # the number of the platform's own error for the record, never its text; with ``OFF`` our own reason


UNSURE = frozenset({"TEMPORARY", "NO_ANSWER", "UNREADABLE"})  # after a request that counts the post may exist


def ask(transport: ChannelTransport, method: str, url: str, **kw: Any) -> TransportResponse:
    """One request. An address with a key in it never gets into an error."""
    try:
        return transport.request(method, url, **kw)
    except TransportDisabled as e:
        raise ChannelApiError("OFF", said=str(e)) from None
    except TransportError:
        raise ChannelApiError("NO_ANSWER") from None


__all__ = ["UNSURE", "Act", "ChannelApiError", "ChannelConfig", "ChannelTransport", "GuardedTransport", "ask", "load_channel_config", "multipart"]
