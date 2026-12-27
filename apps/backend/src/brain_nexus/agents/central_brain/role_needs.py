"""What each agent role has to know before it works (Mission 45, owner's addendum parts 13 and 21; PROPOSED beyond RC4).

The written list. ``role_context`` reads it for every step and model task, and the page "Agents & work" shows it. A role that
works on the system's own records (servers, access, recovery, the agents themselves) needs no knowledge of a client, and gets
none: that is written down as well, with the reason.
"""

from __future__ import annotations

from dataclasses import dataclass

SOURCES = {
    "category": "What is known about the industry",
    "client": "The client's own knowledge",
    "brand": "Memory of the brand",
    "voice": "Tone, audience and wishes",
    "market": "Competitors and market signals",
    "learning": "Learning that people approved",
    "results": "Measured results of earlier pieces",
    "rules": "The brand's approved rules",
    "plans": "Calendar, seasons and search words",
}
KNOWLEDGE = {"category": "shared", "client": "client", "brand": "brand"}  # source -> level of the one retrieval


@dataclass(frozen=True)
class Need:
    sources: tuple[str, ...]
    why: str


def _each(roles: str, sources: str, why: str) -> dict[str, Need]:
    return {r: Need(tuple(sources.split()), why) for r in roles.split()}


NEEDS: dict[str, Need] = {
    **_each("A01 A02 A03 A04", "category brand voice learning results rules",
            "Goals, plans and decisions start from what the brand is, what was approved and what worked."),
    **_each("A05 A06 A07 A08 A09", "category client brand market", "Research starts from what is already known and what was observed."),
    **_each("A10 A11 A12 A13", "category client brand voice market learning results plans",
            "A strategy rests on the industry, the audience, the competition and earlier results."),
    **_each("A14", "category client brand voice learning plans", "The brief chooses facts, angle and tone."),
    **_each("A15", "category client brand voice learning", "A script uses approved facts and terms, in the brand's tone."),
    **_each("A16", "category client brand rules", "A statement is compared with the approved sources."),
    **_each("A17 A48", "category client brand", "Keeps the knowledge of a brand in order."),
    **_each("A18", "category brand voice learning", "The look and the story follow the brand, its feedback and its subject."),
    **_each("A19 A20 A21", "brand voice learning", "Scenes, design and voice follow the brand's preferences."),
    **_each("A22", "category client brand voice", "A draft is judged against the approved knowledge and the brand's tone."),
    **_each("A23 A24 A25 A26", "category brand market results plans", "Search work starts from the subject, the market and measured results."),
    **_each("A27 A28 A29 A30", "brand voice learning results rules plans", "Where, when and how a piece goes out follows the brand's rules and results."),
    **_each("A31 A32 A33", "category brand voice results rules", "Answers and journeys follow the brand's tone and rules."),
    **_each("A34 A35", "brand voice results rules", "What the viewer should do next follows the brand's rules and results."),
    **_each("A36 A37 A38 A39 A40", "brand learning results", "Figures are compared with the brand's own earlier figures."),
    **_each("A41 A42 A43 A44", "category client brand rules", "A check reads the rules in force and the approved sources."),
    **_each("A45 A46 A47", "", "Works on the system's own records (servers, access, recovery). It gets no client knowledge."),
    **_each("A49 A50 A51 A52 A53 A54 A55 A56 A57 A58 A59 A60", "",
            "Works on the instructions of the agents and their tests. It gets no client knowledge."),
    **_each("A61 A62 A63 A64 A65", "", "Works on the definitions and the load of the agents. It gets no client knowledge."),
}


def of(role_id: str) -> Need:
    return NEEDS.get(role_id, Need((), "This role has no written list yet and gets no knowledge."))


__all__ = ["KNOWLEDGE", "NEEDS", "Need", "SOURCES", "of"]
