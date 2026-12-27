"""What stands on a page a post leads to (Mission 46; T048, CA44-C120, CA44-C121, TR01-03, G46-08; PROPOSED, sandbox). No migration.

Read together with the check of the link (``core.guardian.destinations``), from the same answer: through the same outgoing guard, and
nothing of the page is run. What the page says is data. Three questions:

* the notice: do the words a person registered for this page, approved by another person, stand visibly on it;
* the buttons and links: does a button send visitors to another website that nobody registered;
* the forms: does the page ask for a payment, a sign-in or personal data that nobody registered, or is a consent given beforehand.

Every reading is a row in ``guardian_measurements``: what was found, the day and the digest of the page. It is judged again at every
question, because the registered pages and notices may have changed since. ``refusal`` holds a real release (``publishing.platform_rules``
asks it next to the official rules); a rehearsal is not asked. What the reading cannot see (parts made by scripts, style sheets, frames of
other websites) is named as unknown and never as fine.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core.guardian import measure as ME
from brain_nexus.publishing import destinations as PD

MEASURE = "page_content"
MAX_AGE = timedelta(hours=24)  # like the check of the link itself
FORMS = {"payment": "a payment", "sign_in": "a sign-in", "personal_data": "personal data"}
NOTICE_UNKNOWN, NOT_READ, NOTICE_MISSING = "PAGE_NOTICE_NOT_REGISTERED", "PAGE_NOT_READ", "PAGE_NOTICE_MISSING"
FORM, PRESET, SENDS_ON, BUTTON, PHONES = "PAGE_FORM_NOT_REGISTERED", "PAGE_CONSENT_PRESET", "PAGE_SENDS_ON", "PAGE_BUTTON_NOT_REGISTERED", "PAGE_NOT_FOR_PHONES"
SENTENCE = {
    NOTICE_UNKNOWN: "nobody has registered which notice stands on the page this piece leads to; record it with the page, another person approves it",
    NOT_READ: "the page this piece leads to was not read in the last 24 hours, so nobody knows what stands on it",
    NOTICE_MISSING: "the registered notice does not stand visibly on the page this piece leads to",
    FORM: "the page this piece leads to asks for a payment, a sign-in or personal data, and nobody registered that it may",
    PRESET: "on the page this piece leads to a consent is given beforehand; every visitor has to give it",
    SENDS_ON: "the page this piece leads to sends visitors on to a page that nobody registered",
    BUTTON: "a button on the page this piece leads to opens another website that nobody registered",
    PHONES: "the page this piece leads to is not laid out for phones"}
# Pages of the platforms themselves: nobody can put a notice, a button or a form there. The link check and the registry still count.
PLATFORM_PAGES = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "whatsapp.com", "www.whatsapp.com", "x.com",
                            "instagram.com", "www.instagram.com", "t.me"})
PAYMENT_HOSTS = ("stripe.com", "paypal.com", "paypal.me", "razorpay.com", "razorpay.me", "paytm.com", "paytm.in", "payu.in", "cashfree.com",
                 "phonepe.com", "instamojo.com", "checkout.com", "adyen.com", "braintreegateway.com", "squareup.com", "mollie.com")
MAX_BUTTONS, MAX_NAMED, FEW_WORDS = 60, 20, 200

_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})
_INLINE = frozenset({"a", "abbr", "b", "bdi", "bdo", "cite", "code", "em", "font", "i", "mark", "q", "s", "small", "span", "strong", "sub",
                     "sup", "u", "wbr"})
_NEVER_SHOWN = frozenset({"head", "script", "style", "template", "noscript", "title", "option", "textarea", "svg", "iframe", "object"})
_CLOSES = {"p": {"p"}, "li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"}, "th": {"td", "th"}}
_HIDING = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|(?:opacity|font-size)\s*:\s*0(?:\.0+)?(?:px|r?em|%)?\s*(?:;|$)", re.IGNORECASE)
_BUTTON = re.compile(r"(?:^|[-_])(?:btn|button|cta)(?:$|[-_])", re.IGNORECASE)
_HIDDEN_CLASS = frozenset({"hidden", "d-none", "sr-only", "visually-hidden", "invisible"})
_IN_HEAD = frozenset({"title", "meta", "link", "script", "style", "base", "noscript", "template"})
_PAY_FIELD = re.compile(r"card ?(number|no|num|holder)|\bcvv\b|\bcvc\b|\bcc (num|number|exp|csc|name)|\biban\b|\bupi( id)?\b|\bvpa\b|account number|sort code|\bifsc\b")
_PAY_WORDS = re.compile(r"\b(pay|payment|checkout|buy now|place order|deposit|donate)\b|भुगतान|खरीदें|जमा करें", re.IGNORECASE)
_PERSON = re.compile(r"\b(e ?mail|phone|mobile|tel|whatsapp|first name|last name|full name|fullname|firstname|lastname|surname|your name|address|"
                     r"contact name|customer name|birth ?date|date of birth|dob|passport|aadhaar|pan (no|number))\b|^name$|नाम|मोबाइल|फ़ोन|फोन|ईमेल", re.IGNORECASE)
_CONSENT = re.compile(r"\b(consent|agree|accept|terms|newsletter|subscribe|marketing|promotions?|offers?|opt ?in|privacy|updates)\b|सहमत|स्वीकार", re.IGNORECASE)
_YES = frozenset({"1", "true", "yes", "on", "y", "agree", "agreed", "accepted"})


def plain(s: str) -> str:
    """One spelling for the same words: capitals, kinds of spaces and signs without width do not matter."""
    s = unicodedata.normalize("NFKC", s).casefold()
    return re.sub(r"\s+", " ", re.sub("[\u00ad\u200b-\u200f\u2060\ufeff]", "", s)).strip()


def _digest(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _named(*names: str) -> str:
    """The names of a field as words, each once: ``cardNumber`` and ``card-number`` are the same."""
    said = (re.sub(r"[\s_.\-\[\]:/*]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)).strip().lower() for n in names)
    return " ".join(dict.fromkeys(x for x in said if x))


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _pays(host: str) -> bool:
    return any(host == h or host.endswith(f".{h}") for h in PAYMENT_HOSTS)


def _pay_page(url: str) -> bool:
    return _pays(_host(url)) or re.search(r"/(checkout|payments?|pay)(/|$|\?)", url, re.IGNORECASE) is not None


@dataclass
class Page:
    """What was read. ``shown`` and ``hidden``: the words of the page, never stored."""

    sha256: str
    shown: str
    hidden: str
    phone: bool
    scripts: bool
    sends_on: list[str] = field(default_factory=list)
    buttons: list[dict[str, Any]] = field(default_factory=list)
    more_buttons: int = 0
    links: list[str] = field(default_factory=list)
    forms: list[dict[str, Any]] = field(default_factory=list)
    frames: list[str] = field(default_factory=list)


class _Reader(HTMLParser):
    def __init__(self, url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.url = self.base = url
        self.stack: list[tuple[str, bool]] = []  # open parts, and whether a visitor sees them
        self.open: Counter[str] = Counter()
        self.shown: list[str] = []
        self.hidden: list[str] = []
        self.phone = self.scripts = False
        self.sends_on: list[str] = []
        self.links: list[str] = []
        self.buttons: list[dict[str, Any]] = []
        self.frames: list[str] = []
        self.forms: list[dict[str, Any]] = []
        self.loose: dict[str, Any] = self._form(None)  # fields outside a form: a script may send them
        self.form: dict[str, Any] | None = None
        self.words: list[tuple[str, list[str], dict[str, Any]]] = []  # what collects the words of an open <a>, <button> or <label>
        self.labels: list[dict[str, Any]] = []
        self.around: list[dict[str, Any]] = []  # the labels that are open now

    @staticmethod
    def _form(to: str | None) -> dict[str, Any]:
        return {"to": to, "fields": [], "submit": [], "boxes": []}

    # ---- where we are ----
    def _seen(self) -> bool:
        return not self.stack or self.stack[-1][1]

    def _pop(self) -> None:
        tag, _ = self.stack.pop()
        self.open[tag] -= 1
        if tag == "form":
            self.form = None
        if self.words and self.words[-1][0] == tag:
            _, said, what = self.words.pop()
            what["text"] = (" ".join("".join(said).split()) or what["text"])[:300]
            if tag == "label":
                self.around.pop()

    def _address(self, to: str | None) -> str | None:
        """The full address, ``None`` when it cannot be read (a script decides) and an empty one for the page itself or a call."""
        to = (to or "").strip()
        if not to or to.startswith("#"):
            return ""
        try:
            u = urlsplit(full := urljoin(self.base, to))
        except ValueError:
            return None
        if u.scheme in ("mailto", "tel", "sms"):
            return ""
        return full if u.scheme in ("https", "http") and u.hostname else None

    # ---- the parts ----
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a: dict[str, str] = {}
        for k, v in attrs:
            a.setdefault(k, v or "")  # the first one counts, as in a browser
        while self.stack and (self.stack[-1][0] in _CLOSES.get(tag, ()) or self.stack[-1][0] == "head" and tag not in _IN_HEAD):
            self._pop()
        seen = (self._seen() and tag not in _NEVER_SHOWN and "hidden" not in a and not _HIDING.search(a.get("style", ""))
                and _HIDDEN_CLASS.isdisjoint(a.get("class", "").split())
                and not (tag in ("details", "dialog") and "open" not in a))
        if tag not in _INLINE:
            (self.shown if self._seen() else self.hidden).append(" ")
        self._part(tag, a, seen)
        if tag not in _VOID:
            self.stack.append((tag, seen))
            self.open[tag] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)  # a browser ignores the slash; only a drawing knows it
        if tag not in _VOID and self.open["svg"]:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag not in _INLINE:
            (self.shown if self._seen() else self.hidden).append(" ")
        if self.open[tag]:
            while self.stack[-1][0] != tag:
                self._pop()
            self._pop()

    def handle_data(self, data: str) -> None:
        if self.stack and self.stack[-1][0] in ("script", "style"):
            return
        (self.shown if self._seen() else self.hidden).append(data)
        for _, said, _what in self.words[-3:]:
            said.append(data)

    def _part(self, tag: str, a: dict[str, str], seen: bool) -> None:
        if tag == "base" and a.get("href") and self.base == self.url:
            self.base = urljoin(self.url, a["href"])
        elif tag == "meta":
            if a.get("name", "").strip().lower() == "viewport":
                self.phone = True
            if a.get("http-equiv", "").strip().lower() == "refresh" and (m := re.search(r"url\s*=\s*['\"]?([^'\"\s]+)", a.get("content", ""), re.IGNORECASE)):
                self.sends_on.append(self._address(m[1]) or m[1][:300])
        elif tag == "script":
            self.scripts = True
            if a.get("src"):
                self._payment_part(self._address(a["src"]))
        elif tag in ("iframe", "frame", "embed", "object"):
            to = self._address(a.get("src") or a.get("data"))
            self.frames.append(_host(to or "") or "unknown")
            self._payment_part(to)
        elif tag in ("a", "area") and "href" in a and seen:
            to = self._address(a["href"])
            if to:
                self.links.append(to)
            if a.get("role", "").lower() == "button" or any(_BUTTON.search(c) for c in a.get("class", "").split()):
                self._button(tag, a, to)
        elif tag == "form":
            self.form = self._form(self._address(a.get("action")))
            self.forms.append(self.form)
        elif tag == "label":
            self.labels.append({"text": "", "for": a.get("for")})
            self.around.append(self.labels[-1])
            self.words.append((tag, [], self.labels[-1]))
        elif tag == "button":
            form = self.form
            if a.get("type", "submit").lower() == "submit" and (form is not None or a.get("formaction")):
                to = self._address(a["formaction"]) if a.get("formaction") else form["to"] if form else None
                self._button(tag, a, to, form)
            elif seen and ("onclick" in a or not self.open["form"]):
                self._button(tag, a, self._address("javascript:"))
        elif tag in ("input", "select", "textarea"):
            self._field(tag, a, seen)

    def _payment_part(self, to: str | None) -> None:
        if to and _pays(_host(to)):
            self.forms.append({**self._form(to), "fields": ["card number"]})

    def _button(self, tag: str, a: dict[str, str], to: str | None, form: dict[str, Any] | None = None) -> None:
        b = {"text": a.get("aria-label") or a.get("title") or a.get("value") or "", "to": to}
        self.buttons.append(b)
        if form is not None:
            form["submit"].append(b)
        if tag not in _VOID:
            self.words.append((tag, [], b))

    def _field(self, tag: str, a: dict[str, str], seen: bool) -> None:
        form, kind = self.form or self.loose, a.get("type", "text").lower() if tag == "input" else tag
        said = _named(a.get("name", ""), a.get("id", ""), a.get("placeholder", ""), a.get("aria-label", ""))
        if kind in ("submit", "image"):
            self._button("input", a, self._address(a["formaction"]) if a.get("formaction") else form["to"], form)
        elif kind == "hidden":
            if _CONSENT.search(said) and a.get("value", "").strip().lower() in _YES:
                form["boxes"].append({"said": said, "given": True, "label": None, "id": None})
        elif kind in ("checkbox", "radio"):
            around = self.around[-1] if self.around else None
            form["boxes"].append({"said": said, "given": "checked" in a and kind == "checkbox", "label": around, "id": a.get("id")})
        elif kind not in ("button", "reset", "search"):
            auto = a.get("autocomplete", "").strip().lower()
            around = self.around[-1] if self.around else None
            what = "card number" if auto.startswith("cc-") else "password" if kind == "password" else "email" if kind == "email" or auto == "email" else \
                "phone" if kind == "tel" or auto.startswith("tel") else said
            form["fields"].append({"said": what, "label": around, "id": a.get("id")})


def _asks(f: dict[str, Any], labels: Mapping[str, str]) -> dict[str, Any] | None:
    """What one form asks for. ``None``: nothing that matters here, for example a field for a search."""
    asks: set[str] = set()

    def words(x: dict[str, Any]) -> str:
        return " ".join(s for s in (x["said"], (x["label"] or {}).get("text", ""), labels.get(x["id"] or "", "")) if s)

    for x in f["fields"]:
        said = x if isinstance(x, str) else words(x)
        if _PAY_FIELD.search(plain(said)):
            asks.add("payment")
        elif isinstance(x, dict) and x["said"] == "password":
            asks.add("sign_in")
        elif _PERSON.search(plain(said)) or isinstance(x, dict) and _PERSON.search(plain(x["said"])):
            asks.add("personal_data")
    where = [f["to"] or "", *(b["to"] or "" for b in f["submit"])]
    if any(_pay_page(w) for w in where) or any(_PAY_WORDS.search(b["text"]) for b in f["submit"]):
        asks.add("payment")
    consents = [b for b in f["boxes"] if _CONSENT.search(words(b))]
    unclear = sum(1 for b in f["boxes"] if b["given"] and b not in consents)
    if not asks and not consents and not unclear:
        return None
    return {"asks": sorted(asks), "to": f["to"] if f["to"] is None else f["to"][:300], "consent": bool(consents), "preset": any(b["given"] for b in consents),
            "unclear_boxes": unclear}


def read(url: str, body: bytes, *, charset: str | None = None, sent_on: str | None = None) -> Page:
    """``url``: where the answer came from. ``sent_on``: that address, when the asked one sent us there."""
    try:
        words = body.decode(charset or "utf-8", "replace")
    except LookupError:
        words = body.decode("utf-8", "replace")
    p = _Reader(url)
    p.feed(words)
    p.close()
    while p.stack:
        p._pop()
    labels = {w["for"]: w["text"] for w in p.labels if w["for"]}
    ways = dict.fromkeys(to for to in [*p.links, *(b["to"] for b in p.buttons)] if to and _pay_page(to))
    forms = [x for f in [*p.forms, p.loose, *({**p._form(to), "fields": ["card number"]} for to in ways)] if (x := _asks(f, labels)) is not None]
    forms = [x for i, x in enumerate(forms) if x not in forms[:i]][:MAX_BUTTONS] if len(forms) < 500 else forms[:MAX_BUTTONS]
    buttons = list({(b["to"], b["text"][:80]): {"text": b["text"][:80], "to": b["to"] and b["to"][:300]} for b in p.buttons if b["to"] != ""}.values())
    buttons.sort(key=lambda b: _host(b["to"] or url) == _host(url))  # those that leave the website first: none of them is cut off unseen
    return Page(sha256=hashlib.sha256(body).hexdigest(), shown=plain("".join(p.shown)), hidden=plain("".join(p.hidden)), phone=p.phone, scripts=p.scripts,
                sends_on=list(dict.fromkeys([*([sent_on] if sent_on else []), *p.sends_on])), buttons=buttons[:MAX_BUTTONS],
                more_buttons=max(0, len(buttons) - MAX_BUTTONS), links=list(dict.fromkeys(p.links)), forms=forms, frames=sorted(set(p.frames)))


# ---- what is stored, and what follows from it ------------------------------------------------------------------------------
def _subject(brand: str, url: str) -> str:
    return _digest(f"{brand}|{PD.norm(url)}")[:32]


def _bare(url: str) -> str:
    """With or without ``www.`` it is the same page here."""
    return PD.norm(url).replace("://www.", "://", 1)


def facts(url: str, page: Page | str | None, notice: str | None) -> dict[str, Any]:
    """One reading as it is stored: what was found and the digest, not the page. ``page`` is a text when it could not be read: the reason."""
    if not isinstance(page, Page):
        return {"url": url, "read": False, "why": page or "UNREADABLE"}
    words = plain(notice) if notice else None
    where = None if not words else "visible" if words in page.shown else "hidden" if words in page.hidden else "missing"
    if where != "visible" and page.scripts and len(page.shown) < FEW_WORDS:
        return {"url": url, "read": False, "why": "SCRIPTS", "sha256": page.sha256}  # the page is made by scripts, which are never run
    return {"url": url, "read": True, "sha256": page.sha256, "notice": {"asked": _digest(words), "found": where} if words else None, "phone": page.phone,
            "scripts": page.scripts, "sends_on": [x[:300] for x in page.sends_on[:MAX_NAMED]], "buttons": page.buttons, "more_buttons": page.more_buttons,
            "links": list(dict.fromkeys(PD.norm(x)[:300] for x in page.links))[:100], "forms": page.forms, "frames": page.frames[:MAX_NAMED]}


def store(conn: Connection, tenant: str, brand: str, url: str, got: dict[str, Any], stand_in: bool) -> None:
    ME.store(conn, tenant, MEASURE, _subject(brand, url), 1.0 if got["read"] else None, "read", "ok", "check of the link", brand_id=brand,
             stand_in=stand_in, **got)


def newest(conn: Connection, tenant: str, brand: str, urls: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The newest reading of each page by its one spelling."""
    keys = {_subject(brand, u): PD.norm(u) for u in urls}
    return {keys[r["subject"]]: {**r["detail"], "read_at": r["measured_at"]} for r in conn.execute(text(
        "SELECT DISTINCT ON (subject) subject, detail, measured_at FROM guardian_measurements WHERE tenant_id=:t AND measure=:m AND"
        " subject = ANY(:s) ORDER BY subject, measured_at DESC, seq DESC"), {"t": tenant, "m": MEASURE, "s": list(keys)}).mappings()} if keys else {}


def own_sites(conn: Connection, tenant: str, brand: str) -> frozenset[str]:
    """The websites a property of the brand has itself. They inform; they never take a payment (G46-08)."""
    return frozenset(_host(u) for u in conn.execute(text(
        "SELECT url FROM property_destinations WHERE tenant_id=:t AND brand_id=:b AND state='approved' AND purpose IN ('website', 'article')"),
        {"t": tenant, "b": brand}).scalars())


def judge(url: str, got: Mapping[str, Any] | None, pages: Mapping[str, Mapping[str, Any]], now: datetime, own: frozenset[str] = frozenset()) -> list[str]:
    """Everything that holds a real release with a link to this page. ``pages``: the approved pages of the brand."""
    if (urlsplit(PD.norm(url)).hostname or "") in PLATFORM_PAGES:
        return []
    entry = pages.get(PD.norm(url)) or {}
    out = [] if entry.get("notice") else [NOTICE_UNKNOWN]
    if got is None or not got.get("read") or now - got["read_at"] > MAX_AGE:
        return [*out, NOT_READ]
    if entry.get("notice"):
        n = got.get("notice") or {}
        if n.get("asked") != _digest(plain(entry["notice"])):
            out.append(NOT_READ)  # read before this notice was registered: nobody looked for these words
        elif n["found"] != "visible":
            out.append(NOTICE_MISSING)
    known, here = {_bare(x["url"]) for x in pages.values()} | {_bare(url)}, _host(url)
    may = set(entry.get("forms") or ()) - ({"payment"} if here in own else set())
    if any(set(f["asks"]) - may for f in got["forms"]):
        out.append(FORM)
    if any(f["preset"] for f in got["forms"]):
        out.append(PRESET)

    def strange(to: str) -> bool:
        return _bare(to) not in known and (urlsplit(PD.norm(to)).hostname or "") not in PLATFORM_PAGES

    if any(strange(x) for x in got["sends_on"]):
        out.append(SENDS_ON)
    if any(b["to"] and _host(b["to"]) != here and strange(b["to"]) for b in got["buttons"]):
        out.append(BUTTON)
    if not got["phone"]:
        out.append(PHONES)
    return out


def refusal(conn: Connection, tenant: str, brand: str, links: Iterable[str], now: datetime | None = None) -> str | None:
    """Why a real release with these links waits, or ``None``. A text without a link asks nothing here."""
    urls = list(links)
    if not urls:
        return None
    at, pages, got, own = now or datetime.now(timezone.utc), PD.active(conn, tenant, brand), newest(conn, tenant, brand, urls), own_sites(conn, tenant, brand)
    codes = {c for u in urls for c in judge(u, got.get(PD.norm(u)), pages, at, own)}
    return next((c for c in SENTENCE if c in codes), None)


def view(url: str, got: Mapping[str, Any] | None, pages: Mapping[str, Mapping[str, Any]], now: datetime, own: frozenset[str] = frozenset()) -> dict[str, Any]:
    """What was found, for a person: open points stop a real release, unknown ones say what the reading cannot see."""
    if (urlsplit(PD.norm(url)).hostname or "") in PLATFORM_PAGES:
        return {"state": "not_asked", "holds": [], "found": ["This is a page of the platform itself: nobody can put a notice or a form there."], "unknown": [],
                "sha256": None, "read_at": None, "notice": None}
    entry, holds = pages.get(PD.norm(url)) or {}, judge(url, got, pages, now, own)
    found: list[str] = []
    unknown: list[str] = []
    if got is not None and got.get("read"):
        known = {_bare(x["url"]): x["url"] for x in pages.values() if _bare(x["url"]) != _bare(url)}
        buttons = list(dict.fromkeys(known[k] for b in got["buttons"] if b["to"] and (k := _bare(b["to"])) in known))
        links = list(dict.fromkeys(known[k] for x in got["links"] if (k := _bare(x)) in known and known[k] not in buttons))
        found += [f"A button leads to the registered page {x}" for x in buttons[:MAX_NAMED]] + [f"A link leads to the registered page {x}" for x in links[:MAX_NAMED]]
        if not buttons and not links:
            found.append("No button and no link leads to another registered page")
        other = list(dict.fromkeys(b["to"] for b in got["buttons"] if b["to"] and _bare(b["to"]) not in known and _bare(b["to"]) != _bare(url)))
        found += [f"A button leads to a page that is not registered: {x}" for x in other[:MAX_NAMED]]
        found += [f"The page sends visitors on to {x}" for x in got["sends_on"]]
        for f in got["forms"]:
            to = "" if f["to"] == "" else f", sent to {_host(f['to']) or 'an address nobody can read'}" if f["to"] else ", sent to an address nobody can read"
            if f["asks"]:
                found.append(f"A form asks for {' and '.join(FORMS[a] for a in f['asks'])}{to}")
            if f["preset"]:
                found.append("A consent is given beforehand")
            elif f["consent"]:
                found.append("A form asks for a consent, and the visitor gives it")
            elif "personal_data" in f["asks"]:
                found.append("A form asks for personal data without asking for a consent")
            if f["unclear_boxes"]:
                unknown.append("A box is ticked beforehand, and the reading cannot tell what it is for")
        if not got["forms"]:
            found.append("No form asks for a payment, a sign-in, a consent or personal data")
        if any(b["to"] is None for b in got["buttons"]):
            unknown.append("Where some of the buttons lead is decided by a script")
        if got["more_buttons"]:
            unknown.append(f"The page has {got['more_buttons']} more buttons than were noted")
        if got["frames"]:
            unknown.append(f"The page shows parts of other websites that were not read: {', '.join(got['frames'])}")
        if got["scripts"]:
            unknown.append("The page runs scripts; what they add or hide was not read")
    elif got is not None:
        unknown.append("The page is made by scripts, which are never run here: a person has to look at it" if got.get("why") == "SCRIPTS" else
                       f"The page answered, but it could not be read ({got.get('why')})")
    n = (got or {}).get("notice") or {}
    current = bool(entry.get("notice")) and n.get("asked") == _digest(plain(entry["notice"]))
    old = got is not None and now - got["read_at"] > MAX_AGE
    return {"state": "unknown" if NOT_READ in holds else "hold" if holds else "open" if unknown else "ok",
            "holds": [{"code": c, "text": SENTENCE[c]} for c in SENTENCE if c in holds], "found": list(dict.fromkeys(found)), "unknown": list(dict.fromkeys(unknown)),
            "sha256": (got or {}).get("sha256"), "read_at": got["read_at"].isoformat() if got else None,
            "notice": None if not entry.get("notice") else {"words": entry["notice"], "found": n["found"] if current and not old else "unknown"}}


__all__ = ["FORMS", "MAX_AGE", "MEASURE", "Page", "SENTENCE", "facts", "judge", "newest", "own_sites", "plain", "read", "refusal", "store", "view"]
