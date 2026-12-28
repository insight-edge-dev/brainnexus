"""/sandbox/v1/provider-keys: the Super Admin's keys of the providers (Mission 47, PROPOSED ADR-0085; sandbox, pre-T00).
The rules are in ``core.provider_keys``; the database holds them (migration 0132).

* ``GET  ""``                   which key counts for each provider, its last check, what it can do; at most its last four characters
* ``POST /{provider}``          a new key, the platform app at Google or the account at Cloudinary: sealed for the programs that need it, in use after a free check
* ``POST /{provider}/check``    ask the worker for a free check
* ``POST /{provider}/revoke``   nothing is ordered with this provider until a person sets a key or chooses the file
* ``POST /{provider}/use-file`` the key of the server's settings file counts again

No answer holds a key, and nothing here orders anything.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Path
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.provider_keys import ProviderKeys
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.client_spending_router import call


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ProviderKeyIn(_In):
    values: dict[str, SecretStr] = Field(min_length=1, max_length=8, description="by the names of ``fields``")


class ProviderKeyReason(_In):
    reason: str = Field(min_length=3, max_length=300)


class ProviderKeyVersion(BaseModel):
    version: int
    last4: str | None
    label: str | None = Field(description="what is no secret: the project or the number of the app")
    by: str
    at: AnswerTimestamp


class ProviderKeyCheck(BaseModel):
    ok: bool
    code: str
    at: AnswerTimestamp
    can: list[str]
    plan: str | None
    missing_models: list[str] = Field(description="models of the confirmed price list that this key does not reach")


class ProviderKeyEvent(BaseModel):
    kind: Literal["SET", "REVOKE", "USE_FILE"]
    version: int | None
    last4: str | None
    by: str
    at: AnswerTimestamp
    reason: str
    destroyed: bool


class ProviderKeyField(BaseModel):
    name: str
    label: str
    secret: bool
    required: bool
    hint: str


class ProviderKeyState(BaseModel):
    provider_id: str
    name: str
    app: bool = Field(description="the platform's own app or account, which the API reads itself; it counts at once")
    what: Literal["key", "app", "keys"] = Field(description="what a person calls it")
    can_ask: bool = Field(description="false: this server may not speak to the provider now, so what is entered stays unchecked")
    fields: list[ProviderKeyField]
    source: Literal["page", "file", "closed"]
    state: Literal["works", "not_checked", "problem", "no_key", "closed"]
    file_has_key: bool | None = Field(description="as the worker saw its settings file; null: it did not say yet")
    in_use: ProviderKeyVersion | None = Field(description="null: the key of the settings file, or none")
    check: ProviderKeyCheck | None
    waiting: ProviderKeyVersion | None = Field(description="a newer key that did not pass its check yet; the one before stays in use")
    waiting_check: ProviderKeyCheck | None
    open_since: AnswerTimestamp | None = Field(description="a check nobody answered yet")
    no_answer: bool
    may_check: bool
    may_revoke: bool
    may_use_file: bool
    history: list[ProviderKeyEvent]


class ProviderKeyNotYet(BaseModel):
    provider_id: str
    name: str
    text: str


class ProviderKeyList(BaseModel):
    can_store: bool = Field(description="false: this installation has no key box yet")
    worker_running: bool
    items: list[ProviderKeyState]
    not_yet: list[ProviderKeyNotYet]


def build_provider_keys_router(svc: Any, keys: ProviderKeys | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/provider-keys", tags=["provider-keys"], responses=STANDARD_ERRORS)
    k = keys or ProviderKeys(svc)
    which = Path(pattern=r"^[a-z][a-z0-9_]{1,31}$")

    @r.get("", response_model=ProviderKeyList)
    def view(authorization: str | None = Header(default=None)):
        return call(k.view, svc.principal(authorization))

    @r.post("/{provider}", status_code=201, response_model=ProviderKeyList)
    def put(body: ProviderKeyIn, provider: str = which, authorization: str | None = Header(default=None)):
        return call(k.put, svc.principal(authorization), provider, {n: v.get_secret_value() for n, v in body.values.items()})

    @r.post("/{provider}/check", status_code=201, response_model=ProviderKeyList)
    def check(provider: str = which, authorization: str | None = Header(default=None)):
        return call(k.ask, svc.principal(authorization), provider)

    @r.post("/{provider}/revoke", status_code=201, response_model=ProviderKeyList)
    def revoke(body: ProviderKeyReason, provider: str = which, authorization: str | None = Header(default=None)):
        return call(k.revoke, svc.principal(authorization), provider, body.reason)

    @r.post("/{provider}/use-file", status_code=201, response_model=ProviderKeyList)
    def use_file(body: ProviderKeyReason, provider: str = which, authorization: str | None = Header(default=None)):
        return call(k.use_file, svc.principal(authorization), provider, body.reason)

    return r
