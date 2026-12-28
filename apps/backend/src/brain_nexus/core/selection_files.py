"""The selection file: what a client would like to have, taken out as a file and read in again (docs/guides/SELECTION_FILES.md).

A file is one JSON object with four parts: ``format``, ``version``, ``content`` and ``checksum``. The checksum shows that the content is
the one that was written; it is no signature and proves no author. So nothing in a file is a right or a price: who may read it in is
decided by the sign-in, and what it costs by the prices stored here (``selection_costs``). This module knows no database.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from brain_nexus.core.content_items import ContentError

FORMAT, VERSION = "brain-nexus.selection-file", 1
MAX_BYTES = 100_000
CLOCKS, OLD_DAYS = timedelta(minutes=5), 90  # how far two computers may differ; from when on the age of a file is said
MOST_PIECES, MOST_EXTRAS, MOST_BRANDS = 1_000, 100, 50  # pieces of one kind a month, of one extra, brands in one file
MONEY = 10**15  # paisa; far above every real amount and still exact in a browser
_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
_TIME = "%Y-%m-%dT%H:%M:%SZ"


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SelectionExtra(_Part):
    extra: str = Field(pattern=_ID)
    count: int = Field(description=f"1 to {MOST_EXTRAS}")


class SelectionWanted(_Part):
    channel: str = Field(pattern=_ID)
    format: str = Field(pattern=_ID)
    pieces_per_month: int = Field(description=f"1 to {MOST_PIECES}")


class SelectionBrand(_Part):
    brand: str | None = Field(pattern=_ID, description="null: a brand that is not set up yet")
    pieces: list[SelectionWanted] = Field(max_length=50)


class SelectionChoice(_Part):
    """What somebody would like to have. No name, no address, no free text: only ids of this application and amounts."""

    plan: str = Field(pattern=_ID)
    pay_every: Literal["month", "year"]
    extras: list[SelectionExtra] = Field(max_length=200)
    brands: list[SelectionBrand] = Field(max_length=200)


class UsedPrices(_Part):
    plan_terms_version: int | None = Field(ge=1, le=10**9, description="null: no approved terms of the plan existed")
    credit_price_version: int | None = Field(ge=1, le=10**9, description="null: no approved price of a credit existed")


class FileCosts(_Part):
    """For the reader of the file. Never used for a calculation."""

    currency: Literal["INR"]
    before_tax: Literal[True]
    total_paisa: int | None = Field(ge=0, le=MONEY, description="null: it could not be calculated")


class Content(_Part):
    file_id: str = Field(pattern=_UUID)
    client: str = Field(pattern=_ID)
    made_at: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
    choice: SelectionChoice
    prices: UsedPrices
    costs: FileCosts

    def when(self) -> datetime:
        return datetime.strptime(self.made_at, _TIME).replace(tzinfo=timezone.utc)


def checksum(content: dict[str, Any]) -> str:
    """SHA-256 of format, version and content: keys sorted, no spaces, UTF-8."""
    whole = {"format": FORMAT, "version": VERSION, "content": content}
    return hashlib.sha256(json.dumps(whole, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def write(client: str, choice: SelectionChoice, prices: dict[str, Any], total_paisa: int | None, *, now: datetime | None = None) -> tuple[Content, str]:
    """The content and the text of a new file."""
    c = Content(file_id=str(uuid.uuid4()), client=client, made_at=(now or datetime.now(timezone.utc)).strftime(_TIME), choice=choice,
                prices=UsedPrices(**prices), costs=FileCosts(currency="INR", before_tax=True, total_paisa=total_paisa))
    body = c.model_dump()
    text = json.dumps({"format": FORMAT, "version": VERSION, "content": body, "checksum": checksum(body)}, indent=2, ensure_ascii=False) + "\n"
    if len(text.encode()) > MAX_BYTES:  # what this application writes it can also read
        raise ContentError(422, "OUTSIDE_LIMITS", "This selection is too large for one file. Choose fewer brands or kinds of content.")
    return c, text


def age(made: datetime, now: datetime) -> list[str]:
    """A file from the future is refused: its time was not written here. One from long ago is marked for the person who decides."""
    if made > now + CLOCKS:
        raise ContentError(422, "FILE_FROM_FUTURE", "The time in this file lies in the future, so it was not made by this application like this. Take it out again.")
    days = (now - made).days
    return [f"This file is from {made:%Y-%m-%d}, {days:,} days ago. Ask whether it is still what is wanted."] if days > OLD_DAYS else []


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a field is there twice")
    return out


def _no_number(value: str) -> Any:
    raise ValueError(f"{value} is no number")


def read(raw: str) -> tuple[Content, str]:
    """The content and its checksum, or a refusal with a code and a plain sentence. Nothing of the file is repeated in a refusal."""
    unreadable = ContentError(422, "FILE_NOT_READABLE", "This file cannot be read as a selection. Take it out of the application again.")
    try:
        size = len(raw.encode())
    except UnicodeEncodeError:
        raise unreadable from None
    if size > MAX_BYTES:
        raise ContentError(413, "FILE_TOO_LARGE", f"This file is too large. A selection has at most {MAX_BYTES // 1000} kilobytes.")
    try:
        doc = json.loads(raw.removeprefix("\ufeff"), object_pairs_hook=_once, parse_constant=_no_number)
        if isinstance(doc, dict):
            json.dumps(doc, ensure_ascii=False).encode()  # half a character inside a text
    except (ValueError, RecursionError):  # a UnicodeError is a ValueError
        raise unreadable from None
    if not isinstance(doc, dict):
        raise unreadable
    if doc.get("format") != FORMAT:
        raise ContentError(422, "FILE_WRONG_FORMAT", "This is not a selection file of this application.")
    if type(doc.get("version")) is not int or doc["version"] != VERSION:
        raise ContentError(422, "FILE_WRONG_VERSION", f"This file has another version than {VERSION}, the one that can be read here.")
    if set(doc) != {"format", "version", "content", "checksum"} or not isinstance(doc["content"], dict):
        raise unreadable
    sha = checksum(doc["content"])
    if doc["checksum"] != sha:
        raise ContentError(422, "FILE_CHANGED", "The checksum does not fit: the file was changed or damaged after it was made.")
    try:
        c = Content.model_validate(doc["content"])
        c.when()
    except (ValidationError, ValueError):
        raise unreadable from None
    return c, sha


__all__ = ["SelectionChoice", "Content", "FORMAT", "MAX_BYTES", "MONEY", "MOST_BRANDS", "MOST_EXTRAS", "MOST_PIECES", "OLD_DAYS", "VERSION", "age", "checksum", "read", "write"]
