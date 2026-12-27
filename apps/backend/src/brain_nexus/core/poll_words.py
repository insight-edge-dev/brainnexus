"""The words of a poll in a channel (Mission 45, C098; the limits here are PROPOSED and our own, the platform publishes none).

A poll asks for a wish, never for something about the person who answers. The rules find the plain cases: a request for private
facts, a question that already gives its answer, too many words. They cannot prove that a question is fair, so the person who
approves the poll reads it, and also looks whether the channel offers polls at all (``LOOK``).
"""

from __future__ import annotations

import re

ASK = {"en": "Which of these would you like to hear more about?", "hi": "इनमें से किस विषय पर आप और जानना चाहेंगे?"}
LOOK = ("Look in the channel whether it offers polls; that is not known here. Read whether the question is neutral, the answers are useful and"
        " nothing private is asked.")
NO_ROOM = "A poll has no place for the notice and the line about AI of this piece. Approve it only when question and answers need neither."
MAX_QUESTION, MAX_ANSWER, MAX_ANSWERS = 150, 80, 12
_PRIVATE = re.compile(
    r"\byour (?:full |real |own |exact |monthly |yearly |annual |current |home |mobile |bank )*(?:name|age|birthday|date of birth|phone|mobile|number|e-?mail|address|"
    r"password|pin|otp|salary|income|savings|wealth|debts?|loans?|balance|religion|caste|faith|health|illness|disease|disability|diagnosis|medication|"
    r"sexuality|sexual orientation|ethnicity|nationality|party|vote|aadhaar|pan card|passport|account (?:number|balance|size)|portfolio (?:size|value))\b"
    r"|\bhow old are you\b|\bwhere do you live\b|\bwho (?:do|did|will) you vote\b"
    r"|\bhow much (?:money )?(?:do|did|have) you (?:earn|make|own|owe|have|lose|lost|save|saved|invest|invested)\b"
    r"|\bare you (?:married|single|divorced|pregnant|ill|sick|disabled|gay|religious|hindu|muslim|christian|sikh|jewish)\b"
    r"|(?:आपका|आपकी|आपके) (?:नाम|उम्र|आयु|फ़ोन|फोन|मोबाइल|पता|ईमेल|पासवर्ड|वेतन|आय|कमाई|कर्ज|धर्म|जाति|बीमारी|स्वास्थ्य|वोट)", re.I)
_LEADING = re.compile(r"\b(?:don't|do not|doesn't|isn't|aren't|wouldn't|won't|shouldn't) (?:you|it|this|we|they)\b|\bobviously\b|\bof course\b|\bsurely\b"
                      r"|\beveryone knows\b|\bdo you (?:also )?agree\b|\bright\?$|क्या आप सहमत", re.I)


def problems(question: str | None, answers: list[str]) -> list[str]:
    """Why these words are no fair and short poll, one sentence each."""
    q, a = (question or "").strip(), [str(x).strip() for x in answers]
    out = []
    if not q:
        out.append("The poll has no question.")
    elif not q.endswith("?"):
        out.append("The question of a poll ends with a question mark.")
    if len(a) < 2 or not all(a) or len({x.casefold() for x in a}) < len(a):
        out.append("A poll needs at least two different answers.")
    if len(a) > MAX_ANSWERS:
        out.append(f"A poll has at most {MAX_ANSWERS} answers here.")
    if len(q) > MAX_QUESTION or any(len(x) > MAX_ANSWER for x in a):
        out.append(f"A poll is short: at most {MAX_QUESTION} characters for the question and {MAX_ANSWER} for an answer.")
    if any(_PRIVATE.search(x) for x in (q, *a)):
        out.append("A poll never asks for something private: no name, contact, age, health, faith, vote or money of a person.")
    if _LEADING.search(q):
        out.append("The question already gives its answer. Ask it so that every answer is equally welcome.")
    return out


def draft(headings: list[str], language: str | None) -> tuple[str, list[str]]:
    """A poll about what people want to hear next: a fixed neutral question, and the points of the piece as answers."""
    answers: dict[str, str] = {}
    for h in headings:
        if h.strip():
            answers.setdefault(h.strip().casefold(), h.strip())
    return ASK.get(language or "en", ASK["en"]), list(answers.values())[:MAX_ANSWERS]


__all__ = ["ASK", "LOOK", "MAX_ANSWER", "MAX_ANSWERS", "MAX_QUESTION", "NO_ROOM", "draft", "problems"]
