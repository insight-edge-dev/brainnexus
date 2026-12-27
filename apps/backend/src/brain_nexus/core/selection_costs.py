"""What a selection would cost with the prices that are stored at this moment, and what somebody can choose (docs/guides/SELECTION_FILES.md).

Only entries that count are used: those a second named person approved (migration 0089, ``commercial.second``). Without one the costs
"cannot be calculated": the total is ``None`` with a sentence for each reason, never zero and never a guess. Amounts are before tax,
because no tax rate is stored. Our own cost basis of a credit is not read here.

One period (a month or a year) has: the plan, its extras, and the credits the chosen pieces use beyond those of the plan and of the
chosen credit extras, at the stored price of a credit.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import PLAN_LIMIT_MAX
from brain_nexus.core.commercial import prices
from brain_nexus.core.commercial.common import now_utc
from brain_nexus.core.content_items import FORMAT_LABELS, FORMAT_PLATFORM, ContentError
from brain_nexus.core.selection_files import MONEY, MOST_BRANDS, MOST_EXTRAS, MOST_PIECES, SelectionChoice

CHANNELS = {"whatsapp": "WhatsApp", "youtube": "YouTube"}  # where the application makes content for today
NO_TERMS = "The plan has no price that a second person approved."
NO_CREDIT = "There is no price of a credit that a second person approved."


def rupees(paisa: int) -> str:
    """₹12,34,567.80, in the way the pages write it."""
    whole, rest = divmod(abs(paisa), 100)
    s = str(whole)
    head, tail = s[:-3], s[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return f"₹{','.join([*parts, tail])}.{rest:02d}"


def _refuse(code: str, why: str) -> ContentError:
    return ContentError(422, code, why)


def brands_of(conn: Connection, tenant: str) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id = :t AND status <> 'archived' ORDER BY name, brand_id"),
                                             {"t": tenant})}


def _amount(n: int, most: int, what: str) -> None:
    if not 1 <= n <= most:
        raise _refuse("OUTSIDE_LIMITS", f"{what}: the amount must be between 1 and {most:,}.")


def _check(conn: Connection, tenant: str, c: SelectionChoice, plan: Any, terms: dict[str, Any] | None) -> list[tuple[dict[str, Any], int]]:
    """Every id is known and every amount allowed, or a refusal. Gives the chosen extras with their count."""
    offered = {a["add_on_id"]: a for a in (terms or {}).get("add_ons") or []}
    if len({x.extra for x in c.extras}) != len(c.extras):
        raise _refuse("CHOSEN_TWICE", "The same extra is chosen twice. Use one line with the whole amount.")
    extras = []
    for x in c.extras:
        if (a := offered.get(x.extra)) is None:
            raise _refuse("UNKNOWN_EXTRA", "The selection has an extra that this plan does not offer today.")
        _amount(x.count, MOST_EXTRAS, a["name"])
        extras.append((a, x.count))
    own, named = brands_of(conn, tenant), [b.brand for b in c.brands if b.brand is not None]
    if len(set(named)) != len(named):
        raise _refuse("CHOSEN_TWICE", "The same brand is chosen twice.")
    if len(c.brands) > MOST_BRANDS:
        raise _refuse("OUTSIDE_LIMITS", f"A selection has at most {MOST_BRANDS} brands.")
    places = 0
    for b in c.brands:
        if b.brand is not None and b.brand not in own:
            raise _refuse("UNKNOWN_BRAND", "The selection has a brand that this client does not have.")
        if len({(x.channel, x.format) for x in b.pieces}) != len(b.pieces):
            raise _refuse("CHOSEN_TWICE", "A brand has the same kind of content twice. Use one line with the whole amount.")
        for x in b.pieces:
            if x.channel not in CHANNELS:
                raise _refuse("UNKNOWN_CHANNEL", "The selection has a channel that the application makes no content for.")
            if FORMAT_PLATFORM.get(x.format) != x.channel:
                raise _refuse("UNKNOWN_FORMAT", f"The selection has a kind of content that does not exist for {CHANNELS[x.channel]}.")
            if terms and ((terms.get("pipelines") is not None and x.format not in terms["pipelines"])
                          or (terms.get("platforms") is not None and x.channel not in terms["platforms"])):
                raise _refuse("NOT_IN_PLAN", f"The plan does not include: {FORMAT_LABELS[x.format]} on {CHANNELS[x.channel]}.")
            _amount(x.pieces_per_month, MOST_PIECES, FORMAT_LABELS[x.format])
        places += len({x.channel for x in b.pieces})
    for key, chosen, what in (("max_brands", len(c.brands), "brands"), ("max_accounts", places, "channels")):
        if key in plan.limits:
            most = int(plan.limits[key]) + sum(int(a["amount"]) * n for a, n in extras if a["kind"] == key)
            if chosen > min(most, PLAN_LIMIT_MAX[key]):
                raise _refuse("OUTSIDE_LIMITS", f"The plan with the chosen extras allows {most} {what}. The selection has {chosen}.")
    for a, n in extras:
        if (most := PLAN_LIMIT_MAX.get(a["kind"])) is not None and int(plan.limits.get(a["kind"], 0)) + int(a["amount"]) * n > most:
            raise _refuse("OUTSIDE_LIMITS", f"{a['name']}: this is more than the application allows.")
    return extras


def calculate(conn: Connection, tenant: str, c: SelectionChoice) -> dict[str, Any]:
    """The transaction is scoped to the client. Refuses a selection that cannot be had; nothing is stored."""
    plan = conn.execute(text("SELECT name, limits FROM subscription_plans WHERE plan_id = :p AND active"), {"p": c.plan}).first()
    if plan is None:
        raise _refuse("UNKNOWN_PLAN", "The selection has a plan that is not offered today.")
    of_plan, credit = prices.terms_of(conn, c.plan), prices.in_force(conn, now_utc())
    terms = of_plan["terms"] if of_plan else None
    extras = _check(conn, tenant, c, plan, terms)
    word, months = ("month", 1) if c.pay_every == "month" else ("year", 12)
    lines: list[dict[str, Any]] = []
    missing: list[str] = []

    def line(kind: str, ref: str | None, label: str, count: int, unit: int | None, amount: int | None, why: str) -> None:
        lines.append({"kind": kind, "ref": ref, "text": label, "count": count, "unit_paisa": unit, "amount_paisa": amount})
        if amount is None and why not in missing:
            missing.append(why)

    price = terms and terms.get(f"price_{word}_paisa")
    line("plan", c.plan, f"{plan.name}, one {word}", 1, price, price, NO_TERMS if terms is None else f"The price of the plan for one {word} is not decided.")
    for a, n in extras:
        p = a.get("price_paisa")
        line("extra", a["add_on_id"], a["name"], n, p, None if p is None else p * n, f"The price of the extra \"{a['name']}\" is not decided.")
    wanted = [x for b in c.brands for x in b.pieces]
    needed = included = None
    if wanted and credit is None:
        missing.append(NO_CREDIT)
    if wanted and credit is not None and terms is not None:
        needed = months * sum(int(credit["charges"][x.format]) * x.pieces_per_month for x in wanted)
        included = int(terms[f"credits_{word}_microcredits"]) + sum(int(a["amount"]) * n for a, n in extras if a["kind"] == "credits")
        if (more := needed - included) > 0:  # microcredits times micropaisa, rounded once to a whole paisa
            line("credits", None, "Credits beyond those of the plan", 1, None, (more * int(credit["credit_price_micropaisa"]) + 5 * 10**11) // 10**12, "")
    total = None if missing else sum(x["amount_paisa"] for x in lines)
    if total is not None and total > MONEY:
        raise _refuse("OUTSIDE_LIMITS", "The costs of this selection are larger than the application can count.")
    used = [x for x in (of_plan, credit if wanted else None) if x]
    return {"currency": "INR", "before_tax": True, "period": word, "total_paisa": total, "lines": lines, "missing": missing,
            "example": any(x["status"] == "EXAMPLE" for x in used), "needed_microcredits": needed, "included_microcredits": included,
            "plan_terms_version": of_plan and of_plan["version"], "credit_price_version": credit["version"] if credit and wanted else None}


def difference(in_file: int | None, versions: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """What is different from the file, in plain words. Empty: nothing is."""
    total, out = now["total_paisa"], []
    if in_file != total:
        if total is None:
            out.append(f"The file says {rupees(in_file or 0)}. Today the costs cannot be calculated.")
        elif in_file is None:
            out.append(f"When the file was made, the costs could not be calculated. Today they are {rupees(total)}.")
        else:
            out.append(f"The file says {rupees(in_file)}. With the prices stored today it is {rupees(total)}: {rupees(total - in_file)}"
                       f" {'more' if total > in_file else 'less'}.")
    moved = [what for key, what in (("plan_terms_version", "the terms of the plan"), ("credit_price_version", "the price of a credit"))
             if versions[key] != now[key]]
    if moved:
        out.append(f"Changed since the file was made: {' and '.join(moved)}.")
    elif out:
        out.append("The stored prices are the same as when the file was made, so the figure in the file is wrong. Only the calculated figure counts.")
    return out


def offer(conn: Connection, tenant: str) -> dict[str, Any]:
    """What this client can choose from today."""
    credit, plans = prices.in_force(conn, now_utc()), []
    for r in conn.execute(text("SELECT plan_id, name, limits FROM subscription_plans WHERE active ORDER BY name, plan_id LIMIT 100")).all():
        of_plan = prices.terms_of(conn, r.plan_id)
        t = of_plan["terms"] if of_plan else {}
        kinds, places = t.get("pipelines"), t.get("platforms")
        plans.append({
            "plan": r.plan_id, "name": r.name, "priced": of_plan is not None, "example": bool(of_plan) and of_plan["status"] == "EXAMPLE",
            "price_month_paisa": t.get("price_month_paisa"), "price_year_paisa": t.get("price_year_paisa"),
            "most_brands": r.limits.get("max_brands"), "most_channels": r.limits.get("max_accounts"),
            "formats": [f for f, ch in FORMAT_PLATFORM.items() if (kinds is None or f in kinds) and (places is None or ch in places)],
            "extras": [{"extra": a["add_on_id"], "name": a["name"], "price_paisa": a.get("price_paisa")} for a in t.get("add_ons") or []]})
    return {"plans": plans, "brands": [{"brand": k, "name": v} for k, v in brands_of(conn, tenant).items()],
            "formats": [{"format": f, "label": FORMAT_LABELS[f], "channel": ch, "channel_label": CHANNELS[ch],
                         "microcredits": int(credit["charges"][f]) if credit else None} for f, ch in FORMAT_PLATFORM.items()],
            "most_pieces": MOST_PIECES, "most_extras": MOST_EXTRAS}


__all__ = ["calculate", "difference", "offer", "rupees"]
