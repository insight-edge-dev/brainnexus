"""A website builder in memory, for tests of the contract (Mission 45, G46-09). It keeps its side of the contract exactly, never opens a
connection, and every receipt of it says ``synthetic``. ``next`` names what goes wrong with the next hand-over."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from brain_nexus.publishing.website import contract as C


@dataclass
class _Version:
    number: int
    digest: str | None
    page: C.Page | None


@dataclass
class StandInBuilder:
    sites: dict[str, str]  # {origin: the client it belongs to}
    name: str = "website_stand_in"
    synthetic: bool = True
    next: list[str] = field(default_factory=list)  # busy | silent_before | silent_after | draft
    wrong: dict[str, Any] = field(default_factory=dict)  # what a look shows differently from what is stored
    pages: dict[tuple[str, str], list[_Version]] = field(default_factory=dict)
    keys: dict[tuple[str, str], tuple[Any, C.Receipt]] = field(default_factory=dict)
    changes: int = 0

    def __post_init__(self) -> None:
        self._lock = threading.RLock()

    def _site(self, tenant: str, origin: str) -> None:
        if self.sites.get(origin) != tenant:
            raise C.BuilderRefused("SITE_NOT_KNOWN")

    def _now(self, origin: str, path: str) -> _Version:
        return (self.pages.get((origin, path)) or [_Version(0, None, None)])[-1]

    def _fault(self, *names: str) -> str | None:
        return self.next.pop(0) if self.next and self.next[0] in names else None

    def _known(self, origin: str, key: str, asked: Any) -> C.Receipt | None:
        known = self.keys.get((origin, key))
        if known is None:
            return None
        if known[0] != asked:
            raise C.BuilderRefused("OTHER_PAGE_SAME_KEY")
        return known[1]

    def _put(self, origin: str, path: str, key: str, asked: Any, new: _Version, state: str) -> C.Receipt:
        old = self._now(origin, path)
        r = C.Receipt(ref=f"stand-in-{uuid.uuid4().hex}", key=key, digest=new.digest, version=new.number, state=state, address=origin + path,
                      before_version=old.number, before_digest=old.digest, at=datetime.now(timezone.utc), synthetic=True)
        if state == "LIVE":
            self.pages.setdefault((origin, path), []).append(new)
        self.changes += 1
        self.keys[(origin, key)] = (asked, r)
        return r

    def hand_over(self, h: C.HandOver) -> C.Receipt:
        with self._lock:
            if (f := self._fault("busy", "silent_before")) is not None:
                raise C.BuilderBusy("busy") if f == "busy" else C.BuilderSilent("no answer")
            self._site(h.tenant_id, h.origin)
            if h.contract != C.CONTRACT:
                raise C.BuilderRefused("CONTRACT_NOT_KNOWN")
            if h.digest != C.digest(h.page):
                raise C.BuilderRefused("DIGEST_WRONG")
            asked = (h.page.path, h.page.expected_version, h.digest)
            if (known := self._known(h.origin, h.key, asked)) is not None:
                return known
            if self._now(h.origin, h.page.path).number != h.page.expected_version:
                raise C.BuilderRefused("PAGE_CHANGED_SINCE")
            f = self._fault("silent_after", "draft")
            r = self._put(h.origin, h.page.path, h.key, asked, _Version(h.page.expected_version + 1, h.digest, h.page),
                          "DRAFT" if f == "draft" else "LIVE")
            if f == "silent_after":
                raise C.BuilderSilent("no answer")
            return r

    def find(self, tenant_id: str, origin: str, key: str) -> C.Receipt | None:
        with self._lock:
            if self._fault("silent_find"):
                raise C.BuilderSilent("no answer")
            self._site(tenant_id, origin)
            known = self.keys.get((origin, key))
            return known[1] if known else None

    def look(self, tenant_id: str, origin: str, path: str) -> C.Look:
        with self._lock:
            if self._fault("silent_look"):
                raise C.BuilderSilent("no answer")
            self._site(tenant_id, origin)
            v = self._now(origin, path)
            if v.page is None:
                seen: dict[str, Any] = {"status": 404 if v.number == 0 else 410}
            else:
                seen = {"status": 200, "title": v.page.search.title, "description": v.page.search.description, "index": v.page.search.index,
                        "links": tuple(x.url for x in v.page.links), "files": tuple(v.page.files()), "shown_at": C.WIDTHS}
            return C.Look(**{"address": origin + path, "version": v.number, "digest": v.digest, **seen, **self.wrong})

    def release(self, origin: str, key: str, page: C.Page) -> None:
        """What the people of the site do with a draft: they make it visible."""
        with self._lock:
            asked, r = self.keys[(origin, key)]
            self.pages.setdefault((origin, page.path), []).append(_Version(r.version, r.digest, page))
            self.keys[(origin, key)] = (asked, r.model_copy(update={"state": "LIVE"}))

    def edited(self, origin: str, path: str) -> None:
        """Somebody else changed the page."""
        with self._lock:
            v = self._now(origin, path)
            self.pages.setdefault((origin, path), []).append(_Version(v.number + 1, "e" * 64, v.page))

    def restore(self, tenant_id: str, origin: str, path: str, *, key: str, now_version: int, to_version: int) -> C.Receipt:
        with self._lock:
            if (f := self._fault("busy", "silent_before")) is not None:
                raise C.BuilderBusy("busy") if f == "busy" else C.BuilderSilent("no answer")
            self._site(tenant_id, origin)
            asked = (path, now_version, to_version)
            if (known := self._known(origin, key, asked)) is not None:
                return known
            if self._now(origin, path).number != now_version:
                raise C.BuilderRefused("PAGE_CHANGED_SINCE")
            old = next((v for v in self.pages[(origin, path)] if v.number == to_version), _Version(0, None, None))
            if to_version and old.number != to_version:
                raise C.BuilderRefused("VERSION_NOT_KNOWN")
            f = self._fault("silent_after")
            r = self._put(origin, path, key, asked, _Version(now_version + 1, old.digest, old.page), "LIVE")
            if f:
                raise C.BuilderSilent("no answer")
            return r


__all__ = ["StandInBuilder"]
