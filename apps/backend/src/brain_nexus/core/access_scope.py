"""Which part of a client one request may read (Mission 45, tasks T17 and T42; sandbox, pre-T00). No imports from the app.

``READING`` holds the granted brands and properties while a reading request of a person with chosen access runs.
``infra.db.Database.scoped`` hands it to PostgreSQL in every transaction (``app.access_*``), where the policy
``access_scope`` (migration 0067) hides every other row of the client: lists, totals and exports cannot count them.

``ASKED`` is the brand and property the request names (address, query, or the ``X-BN-Brand`` / ``X-BN-Property`` header of
the page). It is what the person asks for, never a right.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

SEP = chr(31)
IDENT = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_IN_PATH = re.compile(r"/(?:brands|takeovers)/([^/]+)(?:/|$)")
SAFE = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class Reading:
    brands: frozenset[str]  # every row of these brands
    properties: frozenset[str]  # only the rows of these properties
    named: frozenset[str]  # brands whose name may be shown (either of the two)

    def settings(self) -> dict[str, str]:
        return {"app.access_scope": "on", "app.access_brands": SEP.join(sorted(self.brands)),
                "app.access_properties": SEP.join(sorted(self.properties)), "app.access_named": SEP.join(sorted(self.named))}


@dataclass(frozen=True)
class Asked:
    brand: str | None = None
    prop: str | None = None
    method: str = "GET"
    path: str = ""
    by_address: bool = False  # False: the brand comes from the page's header only
    conflict: bool = False  # the address names two different brands

    @property
    def reads(self) -> bool:
        return self.method in SAFE


READING: ContextVar[Reading | None] = ContextVar("bn_access_reading", default=None)
ASKED: ContextVar[Asked | None] = ContextVar("bn_access_asked", default=None)


def asked_of(method: str, path: str, query: Any, headers: Any) -> Asked:
    """The address decides; the page's header only says which brand is open when the address names none."""
    m = _IN_PATH.search(path)
    named = {x for x in ((m.group(1) if m else None), *query.getlist("brand_id")) if x}
    head, prop = headers.get("x-bn-brand"), query.get("property_id") or headers.get("x-bn-property")
    brand = next(iter(named), None) or (head if head and IDENT.match(head) else None)
    return Asked(brand, prop if prop and IDENT.match(prop) else None, method.upper(), path, bool(named), len(named) > 1)


@contextmanager
def whole_client() -> Iterator[None]:
    """For a control of the platform itself (the audit chain's own check) and for a person's own entry in the team list,
    never for anything else that is shown."""
    tok = READING.set(None)
    try:
        yield
    finally:
        READING.reset(tok)


__all__ = ["ASKED", "Asked", "IDENT", "READING", "Reading", "SAFE", "asked_of", "whole_client"]
