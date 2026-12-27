"""Mission 45 (G46-03): what a property says about who runs it, compared with who is on record.

A page or channel may say in its own words who runs it or to whom it belongs. Here those words are compared with the record: the name of the
client, the name of the brand the property belongs to, and the people of the client who have access to that brand. There are four results:

* ``nothing``      nothing is said (a branded property need not say it);
* ``agrees``       the client, the brand or one of its people is named;
* ``contradicts``  somebody else is named as the one who runs it, or a connection that is on record is denied: the property is held and the
                   contradiction is named;
* ``unknown``      the words cannot be compared (a partner, "our team", another language, a name that is only similar): nobody guesses; the
                   administrator who activates reads the words and confirms them by hand.

Only names the client itself has on record are used. That another client of the platform has the same name is never said.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

State = Literal["nothing", "agrees", "contradicts", "unknown"]
FIELDS = {"name": "The name", "description": "The description", "niche": "The subject", "disclosure": "The sentence about who runs it"}
_LEGAL = frozenset("ltd limited llc llp inc incorporated corp corporation co company plc gmbh ag kg sa sas sarl bv nv ab oy as pvt private pte pty".split())
_BEFORE = re.compile(r"^(?:(?:the|our|your|its|team|editors?|people|staff|company|firm|brand|of|by|at|from|a|an)\s+)+", re.I)
_WHO = r"(?P<who>.{2,160})"
_THING = r"(?:page|channel|site|website|blog|account|profile|shop|store|project|service|publication|newsletter|group)"
_RUNS = re.compile(rf"\b(?:run|operated|owned|managed|maintained)\s+(?:and\s+\w+\s+)?by\s+{_WHO}|\bon\s+behalf\s+of\s+{_WHO.replace('who', 'who2')}"
                   rf"|\bofficial\s+(?:\w+\s+)?{_THING}\s+(?:of|by|for)\s+{_WHO.replace('who', 'who3')}|\bbelongs?\s+to\s+{_WHO.replace('who', 'who4')}", re.I)
_OFFICIAL = re.compile(rf"\bofficial\s+(?P<who>(?-i:[^\W\d_a-z][\w&'’.-]*)(?:\s+(?-i:[^\W\d_a-z][\w&'’.-]*))*)\s+{_THING}\b", re.I)
_SAYS = re.compile(rf"(?:\b{_THING}\s+(?:of|by)|\b(?:published|provided|made|created|edited|written|hosted)\s+by|\bpart\s+of|^\s*by)\s+{_WHO}", re.I)
_WITH = re.compile(rf"\b(?:(?:affiliated|associated|partnered|connected|partnership|cooperation|collaboration|links?|connections?|affiliations?|relations?|relationships?|ties)"
                   rf"\s+(?:with|to)|(?:sponsored|powered|supported|endorsed|authori[sz]ed|approved|funded)\s+by|(?:partner|member|subsidiary)\s+of|independent\s+(?:of|from))\s+{_WHO}", re.I)
_NOT = re.compile(r"\b(?:not|never|no|nor|neither|without|isn['’]t|un)\W*(?:\w+\W+){0,4}$|\bun$", re.I)
_NOBODY = re.compile(r"^(?:any|anyone|anybody|nobody|no\s+one|no|other|another|a|an)\b(?!.*\b(?-i:[A-Z]))|^(?:compan(?:y|ies)|brands?|firms?|business(?:es)?|organi[sz]ations?)$", re.I)
_SENTENCE = re.compile(r"[.;:!?,\n]\s+")
_END = re.compile(r"[;:!?\n()\"“”|]|(?<!\b[A-Za-z])(?<!\b[A-Za-z]{2})(?<!\b[A-Za-z]{3})\.(?=\s|$)|\.$|,|\s[-–—]\s|\s(?:for|in|since|to|that|which|who|is|are|has|have|where|but|not|as|under|from|on|at|with)\s", re.I)


@dataclass(frozen=True)
class Recorded:
    client: tuple[str, ...]
    brand: tuple[str, ...]
    other_brands: tuple[str, ...] = ()
    people: tuple[str, ...] = ()  # they have access to the brand
    people_without: tuple[str, ...] = ()  # in the team, and not (any more) for this brand


@dataclass(frozen=True)
class Finding:
    state: State
    said: tuple[str, ...]  # the words it rests on
    detail: str


def _tokens(name: str) -> tuple[str, ...]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c)).casefold()
    t = re.findall(r"[^\W_]+", plain.replace("'s ", " ").replace("’s ", " "))
    return tuple(x for x in t if x not in _LEGAL) or tuple(t)


def _party(raw: str) -> str:
    return _BEFORE.sub("", _END.split(raw.strip(), maxsplit=1)[0].strip()).strip(" .,'’")


def _parts(party: str, known: set[tuple[str, ...]]) -> list[str]:
    """"A and B" are two, unless exactly that is a name on record."""
    if _tokens(party) in known:
        return [party]
    return [x.strip() for x in re.split(r"\s+(?:and|&|/)\s+|/", party) if x.strip()] or [party]


def judge(kind: str, words: Mapping[str, str | None], on: Recorded) -> Finding:
    """``words``: name, description, niche and disclosure of the property as they are written."""
    def names(xs: Iterable[str]) -> set[tuple[str, ...]]:
        return {t for x in xs if x for y in (x, x.split("(")[0]) if (t := _tokens(y))}

    own, others = names((*on.client, *on.brand)), names(on.other_brands)
    people, gone = names(on.people), names(on.people_without) - names(on.people)
    others -= own
    owner = next((x for x in (*on.client, *on.brand) if x), "the client")
    brand = next((x for x in on.brand if x), "this brand")
    wrong: list[tuple[str, str]] = []
    open_: list[tuple[str, str]] = []
    agreed: dict[str, str] = {}

    def stands_for(party: str) -> str:
        t = _tokens(party)
        if t in own or t in people:
            return "own"
        if t in others:
            return "other_brand"
        if t in gone:
            return "gone"
        if any(set(t) <= set(o) or set(o) <= set(t) for o in own | people):
            return "similar"
        return "stranger" if re.search(r"[^\W\d_a-z]", party) and party.upper() != party.lower() else "unclear"

    for field, label in FIELDS.items():
        text = " ".join((words.get(field) or "").split())
        if not text:
            continue
        found = [(m, "runs") for m in _RUNS.finditer(text)] + [(m, "runs") for m in _OFFICIAL.finditer(text)] + [(m, "with") for m in _WITH.finditer(text)]
        if field == "disclosure":
            found += [(m, "says") for m in _SAYS.finditer(text) if not any(m.start() < x.end() and x.start() < m.end() for x, _ in found)]
        for m, how in found:
            party = _party(next(v for v in m.groupdict().values() if v))
            if not party:
                continue
            start = max((x.end() for x in _SENTENCE.finditer(text, 0, m.start())), default=0)  # the sentence it stands in
            quote = f"{label} says: “{text[start:m.start()]}{m.group(0)[:m.group(0).find(party) + len(party)]}”."
            denied = bool(_NOT.search(text[start:m.start()])) or m.group(0).lower().startswith("independent")
            for one in _parts(party, own | others | people | gone):
                who = stands_for(one)
                if denied:
                    if who == "own" or _NOBODY.match(one):
                        wrong.append((quote, f"On record {owner} runs it, for the brand {brand}. A connection that exists is not denied."))
                    elif who in ("similar", "gone", "other_brand"):
                        open_.append((quote, "It cannot be compared with the record."))
                elif who == "own":
                    agreed.setdefault(field, quote)
                elif _NOBODY.match(one) and one.lower().startswith(("nobody", "no ")):
                    wrong.append((quote, f"On record {owner} runs it, for the brand {brand}."))
                elif who == "other_brand" and how != "with":
                    wrong.append((quote, f"This property belongs to the brand {brand}; the one named is another brand of the same client."))
                elif who == "gone" and how != "with":
                    wrong.append((quote, f"{one} has no access to the brand {brand}."))
                elif who == "stranger" and how == "runs":
                    wrong.append((quote, f"On record {owner} runs it, for the brand {brand}. {one} is not on record for it."))
                else:
                    open_.append((quote, "It cannot be compared with the record."))
        if field == "disclosure" and not found and stands_for(_party(text) or text) == "own":
            agreed[field] = f"{label} says: “{text}”."
    if wrong:
        return Finding("contradicts", tuple(dict.fromkeys(q for q, _ in wrong)), " ".join(dict.fromkeys(x for pair in wrong for x in pair)))
    if open_:
        return Finding("unknown", tuple(dict.fromkeys(q for q, _ in open_)), " ".join(dict.fromkeys(x for pair in open_ for x in pair)))
    sentence = " ".join((words.get("disclosure") or "").split())
    if kind != "branded" and sentence and "disclosure" not in agreed:
        q = f"{FIELDS['disclosure']} says: “{sentence}”."
        return Finding("unknown", (q,), f"{q} It names neither {owner} nor the brand {brand} in words that can be compared.")
    if agreed:
        return Finding("agrees", tuple(agreed.values()), "What is said about who runs it agrees with the record.")
    return Finding("nothing", (), "Nothing is said about who runs it.")


__all__ = ["FIELDS", "Finding", "Recorded", "State", "judge"]
