"""What Brain Nexus and a website builder agree on (Mission 45; G46-09, D47-13; PROPOSED).

One page is handed over as a whole and counts by its digest: the words in their order, what search engines are told, the claims with their
source, the files with their right, and the exact links. A person approves exactly this digest; anything that changes makes another page.

* ``version``: every change of a page has a number. The hand-over names the number it was made for, so it never covers up what somebody
  else changed in between.
* ``key``: one job has one key, in every attempt. The same key with the same page gives the same receipt again; with another page it is refused.
* ``Receipt``: what the builder says it did. ``DRAFT`` means it has the page and nobody can see it: that is not published.
* ``Look``: what is really there, read apart from the receipt. Only this decides that a page is published, or taken back.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from brain_nexus.publishing.destinations import links as links_in
from brain_nexus.publishing.destinations import norm

CONTRACT = "1"
FORMAT = "web_page"
WIDTHS = (390, 1440)  # a phone and a desk
SHA = r"^[0-9a-f]{64}$"
_PART = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Words(_M):
    kind: Literal["heading", "paragraph", "quote"]
    text: str = Field(min_length=1, max_length=5000)


class Points(_M):
    kind: Literal["list"]
    items: tuple[Annotated[str, Field(min_length=1, max_length=1000)], ...] = Field(min_length=1, max_length=50)


class Picture(_M):
    kind: Literal["picture"]
    file: str = Field(pattern=SHA)
    alt: str = Field(min_length=3, max_length=300)


class Search(_M):
    """What search engines are told. The address of the page is its only canonical address."""
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=20, max_length=320)
    index: bool


class Claim(_M):
    text: str = Field(min_length=3, max_length=1000)
    source_ref: str = Field(min_length=3, max_length=200)
    checked_on: date


class Link(_M):
    url: str = Field(pattern=r"^https://", max_length=500)
    purpose: Literal["call_to_action", "further_reading"]


class Need(_M):
    """Something the page stands on, and the last day it counts. ``None``: it has no end."""
    ref: str = Field(min_length=3, max_length=200)
    until: date | None


class Page(_M):
    site: str = Field(min_length=1, max_length=128)  # the account of the site, so that an approval counts for one site only
    path: str = Field(min_length=1, max_length=300)
    expected_version: int = Field(ge=0)  # 0: there is no such page yet
    language: str = Field(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
    search: Search
    blocks: tuple[Annotated[Words | Points | Picture, Field(discriminator="kind")], ...] = Field(min_length=1, max_length=400)
    claims: tuple[Claim, ...] = Field(max_length=100)
    links: tuple[Link, ...] = Field(max_length=50)
    needs: tuple[Need, ...] = Field(max_length=50)

    @model_validator(mode="after")
    def _whole(self) -> Page:
        if self.path != "/" and not all(_PART.fullmatch(x) for x in self.path.removeprefix("/").split("/")) or not self.path.startswith("/"):
            raise ValueError("the path starts with / and has small letters, digits and hyphens only")
        if self.blocks[0].kind != "heading":
            raise ValueError("a page starts with its heading")
        said, named = self.words(), {norm(x.url) for x in self.links}
        if loose := [u for u in links_in([*said, self.search.title, self.search.description]) if norm(u) not in named]:
            raise ValueError(f"name every link of the text in the list of links: {loose[0][:120]}")
        if len(named) != len(self.links):
            raise ValueError("a link is named once")
        body = " ".join(said)
        if any(c.text not in body for c in self.claims):
            raise ValueError("a claim stands in the page word by word")
        return self

    def words(self) -> list[str]:
        out: list[str] = []
        for b in self.blocks:
            out += [b.text] if isinstance(b, Words) else list(b.items) if isinstance(b, Points) else [b.alt]
        return out

    def files(self) -> list[str]:
        return list(dict.fromkeys(b.file for b in self.blocks if isinstance(b, Picture)))


def digest(page: Page) -> str:
    """The digest a person approves. One page has one digest, however the caller wrote it."""
    return hashlib.sha256(json.dumps({"contract": CONTRACT, "page": page.model_dump(mode="json")}, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def read(content: Any) -> tuple[Page | None, list[str]]:
    """The page, or what is wrong with it in plain words."""
    try:
        return Page.model_validate_json(json.dumps(content, default=str)), []
    except ValidationError as e:
        return None, [f"{'.'.join(str(x) for x in i['loc'] if x not in ('heading', 'paragraph', 'quote')) or 'page'}: {i['msg'].removeprefix('Value error, ')}"
                      for i in e.errors()]


class HandOver(_M):
    contract: str
    key: str
    correlation_id: str
    tenant_id: str
    brand_id: str
    property_id: str
    origin: str  # https://host, from the record of the site; never from the page
    digest: str
    approval_id: str
    page: Page


class Receipt(_M):
    ref: str
    key: str
    digest: str | None  # None: the page is gone
    version: int
    state: Literal["DRAFT", "LIVE"]
    address: str
    before_version: int
    before_digest: str | None
    at: datetime
    synthetic: bool


class Look(_M):
    address: str
    status: int
    version: int
    digest: str | None
    title: str | None = None
    description: str | None = None
    index: bool | None = None
    links: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    shown_at: tuple[int, ...] = ()  # the widths at which the whole page was really shown
    draft_public: bool = False  # somebody without a key could see a draft of this page


class BuilderRefused(RuntimeError):
    """The builder says no. Nothing changed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class BuilderBusy(RuntimeError):
    """Not now. Nothing changed."""


class BuilderSilent(RuntimeError):
    """No answer. What was asked for may have happened or not."""


class WebsiteBuilder(Protocol):
    name: str
    synthetic: bool

    def hand_over(self, h: HandOver) -> Receipt: ...

    def find(self, tenant_id: str, origin: str, key: str) -> Receipt | None:
        """What became of a key; ``None``: it never arrived."""

    def look(self, tenant_id: str, origin: str, path: str) -> Look: ...

    def restore(self, tenant_id: str, origin: str, path: str, *, key: str, now_version: int, to_version: int) -> Receipt:
        """Put back an earlier version as a new one; 0: the page was not there before and goes away."""


def ended(page: Page, today: date | None = None) -> str | None:
    """Something the page stands on that counts no longer."""
    day = today or datetime.now(timezone.utc).date()
    return next((n.ref for n in page.needs if n.until is not None and n.until < day), None)


def differs(page: Page, r: Receipt, origin: str, seen: Look) -> str | None:
    """The first thing that is not as it was approved, or ``None``: the approved page is what people see."""
    checks = {"DRAFT_IS_PUBLIC": seen.draft_public, "PAGE_NOT_THERE": seen.status != 200, "OTHER_ADDRESS": not seen.address == r.address == origin + page.path,
              "OTHER_VERSION": seen.version != r.version, "OTHER_CONTENT": not seen.digest == r.digest == digest(page),
              "SEARCH_DATA_DIFFERS": (seen.title, seen.description, seen.index) != (page.search.title, page.search.description, page.search.index),
              "LINKS_DIFFER": sorted(map(norm, seen.links)) != sorted(norm(x.url) for x in page.links),
              "PICTURES_DIFFER": sorted(set(seen.files)) != sorted(page.files()), "NOT_SHOWN_AT_EVERY_WIDTH": not set(WIDTHS) <= set(seen.shown_at)}
    return next((code for code, wrong in checks.items() if wrong), None)


__all__ = ["BuilderBusy", "BuilderRefused", "BuilderSilent", "CONTRACT", "FORMAT", "HandOver", "Look", "Page", "Receipt", "WIDTHS", "WebsiteBuilder",
           "differs", "digest", "ended", "read"]
