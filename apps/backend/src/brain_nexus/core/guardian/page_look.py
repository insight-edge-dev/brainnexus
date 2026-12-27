"""A person looked at a page on a phone (Mission 46, CA44-C121; PROPOSED, sandbox). Migration 0113.

No script of a foreign page is run here, so nobody but a person can say how the page behaves: whether buttons and fields are large enough
for a finger, whether a form refuses wrong input and whether the page after sending appears. An entry of the registry ``page_look``: the
page, the day, the phone and the digest of what a visitor sees (``page_content``: words, buttons, forms, style sheets). Another person
approves it. It counts as long as the newest reading of the page has the same digest; the newest entry decides, and taking it back
counts at once. The requirement asks for a hold when this evidence is missing or old, so a real release waits for it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.publishing import destinations as PD

REGISTRY = "page_look"
MISSING, OLD, PROBLEM = "PAGE_NOT_LOOKED_AT", "PAGE_LOOK_OUT_OF_DATE", "PAGE_LOOK_FOUND_PROBLEM"
SENTENCE = {MISSING: "no person has looked at the page this piece leads to on a phone, or nobody has approved that look yet",
            OLD: "the page this piece leads to changed since a person looked at it on a phone; somebody has to look again",
            PROBLEM: "a person looked at the page this piece leads to on a phone and found a problem"}
# question: (what may be said, what counts as a problem)
ASKED = {"notice": (("seen", "not_seen"), "not_seen"), "touch": (("easy", "too_small"), "too_small"),
         "form": (("refuses_wrong_input", "accepts_wrong_input", "no_form"), "accepts_wrong_input"),
         "thanks": (("appears", "does_not_appear", "no_form"), "does_not_appear")}
MAX_DAYS_BACK = 7  # an older look is no look at the page as it was read


def value(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    from brain_nexus.publishing.registries.growth import _https, words

    if not _https(subject):
        raise ValueError("name the page by its https address")
    try:
        day = date.fromisoformat(str(v.get("looked_on")))
    except ValueError:
        raise ValueError("give the day somebody looked at the page (YYYY-MM-DD)") from None
    today = datetime.now(timezone.utc).date() + timedelta(days=1)  # the day may have begun already where the person is
    if not today - timedelta(days=MAX_DAYS_BACK + 1) <= day <= today:
        raise ValueError(f"the day of the look is within the last {MAX_DAYS_BACK} days and not in the future")
    digest = v.get("page_sha256")
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
        raise ValueError("give the digest of the page as it was read")
    for name, (known, _) in ASKED.items():
        if v.get(name) not in known:
            raise ValueError(f"{name}: say one of {', '.join(known)}")
    if (v["form"] == "no_form") != (v["thanks"] == "no_form"):
        raise ValueError("a page without a form has no page after sending, and a form has one")
    out = {"looked_on": day.isoformat(), "page_sha256": digest, "device": words(v, "device", 3, 100, "the phone and the browser"), **{k: v[k] for k in ASKED}}
    if (more := words(v, "remark", 3, 500, "what else was seen", True)):
        out["remark"] = more
    return out


def refusal(conn: Connection, tenant: str, brand: str, subject: str, v: Mapping[str, Any]) -> tuple[str, str] | None:
    """Asked when a look is recorded and again when it is approved: it is about the page as it was read last."""
    from brain_nexus.core.guardian import page_content

    if PD.unregistered(conn, tenant, brand, [subject]):
        return PD.NOT_REGISTERED, "the page is not registered and approved for this brand"
    got = page_content.newest(conn, tenant, brand, [subject]).get(PD.norm(subject))
    if got is None or not got.get("read"):
        return "PAGE_NOT_READ", "the page was not read yet: check its link first"
    if got.get("look") != v["page_sha256"]:
        return "PAGE_CHANGED", "the page was read again and is not the one you looked at: look at it once more"
    if v["form"] == "no_form" and any(f["asks"] or f["consent"] for f in got["forms"]):
        return "FORM_ON_PAGE", "the reading found a form on this page: try it and say what happened"
    return None


def looks(conn: Connection, tenant: str, brand: str, urls: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The newest look at each page by its one spelling, whatever became of it. One that was taken back is none."""
    want = {PD.norm(u) for u in urls}
    if not want:
        return {}
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    rows = conn.execute(text(
        "SELECT e.entry_id, e.subject_key, e.action, e.value, e.author_id, e.created_at, r.decision, r.reviewer_id, r.created_at AS reviewed_at"
        " FROM registry_entries e LEFT JOIN registry_reviews r ON r.entry_id = e.entry_id WHERE e.tenant_id=:t AND e.brand_id=:b AND"
        " e.registry='page_look' AND NOT e.synthetic ORDER BY e.created_at DESC, e.entry_id DESC"), {"t": tenant, "b": brand}).mappings().all()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if (k := PD.norm(r["subject_key"])) in want:
            out.setdefault(k, dict(r))
    return {k: r for k, r in out.items() if r["action"] == "RECORD"}


def state(look: Mapping[str, Any] | None, digest: str | None) -> str | None:
    """``None``: a person looked at the page as it is now and everything was in order. Otherwise the code of what is missing."""
    if look is None or look["decision"] != "APPROVED":
        return MISSING
    if digest is None or look["value"]["page_sha256"] != digest:
        return OLD
    return PROBLEM if any(look["value"][k] == bad for k, (_, bad) in ASKED.items()) else None


__all__ = ["ASKED", "MISSING", "OLD", "PROBLEM", "REGISTRY", "SENTENCE", "looks", "refusal", "state", "value"]
