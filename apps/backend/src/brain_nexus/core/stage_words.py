"""What a step of a run noted, in words for the people of a client (Mission 46). A run writes its notes for programs: numbers of
its parts, states in capitals, names of engines. Here each known note becomes a sentence; a note that is only technical is
left out, and a note that is a plain sentence already stays. The stored record keeps every word of it."""

from __future__ import annotations

import re
from collections.abc import Callable

Say = str | Callable[[re.Match[str]], str]


def _n(count: str, one: str, many: str) -> str:
    return one if count == "1" else f"{count} {many}"


def _supported(m: re.Match[str]) -> str:
    counts = {k: int(v) for k, v in re.findall(r"'([A-Z_]+)': (\d+)", m[2])}
    return f"{counts.get('SUPPORTED', 0)} of {m[1]} statements have an approved note behind them."


_KNOWN: tuple[tuple[str, Say], ...] = (
    (r"(\w+) trigger, attempt (\d+)$", lambda m: {"schedule": "Started by its schedule", "manual": "Started by hand", "test": "Started as a test"}
        .get(m[1], "Started by an event") + (f", try {m[2]}." if m[2] != "1" else ".")),
    (r"research plan (\d+) question", lambda m: _n(m[1], "One question for the research was planned.", "questions for the research were planned.")),
    (r"(\d+) opportunity\(ies\)", lambda m: _n(m[1], "One idea for a subject was found.", "ideas for subjects were found.")),
    (r"Selected '(.+?)'(?: \(|:|$)", lambda m: f"Subject chosen: {m[1]}."),
    (r"(\d+) pillar\(s\)", lambda m: _n(m[1], "One main theme was suggested.", "main themes were suggested.")),
    (r"the brand has no approved content strategy", "The brand has no approved content strategy yet."),
    (r"W\d{2}: (\d+) planned steps", lambda m: _n(m[1], "The work was planned in one step.", "steps of work were planned.")),
    (r"(\d+) chars from", lambda m: f"The text was written ({m[1]} characters)."),
    (r"mock provider", "A simulation wrote it, no real AI service."),
    (r"Script (?:of the earlier try .*)?written by \S+ from (\d+) approved fact",
     lambda m: f"An AI service wrote the text from {_n(m[1], 'one approved fact', 'approved facts')}. A person has to read every statement."),
    (r"Memory search (\d+) hit", lambda m: _n(m[1], "One fitting note was found in the memory of the brand.", "fitting notes were found in the memory of the brand.")),
    (r"(\d+) approved knowledge item\(s\) used", lambda m: _n(m[1], "One approved note was used.", "approved notes were used.")),
    (r"(\d+) claim\(s\) mapped (\{.*?\})", _supported),
    (r"(\d+) claim\(s\), all UNVERIFIED", lambda m: _n(m[1], "The text makes one statement; nobody has checked it yet.",
                                                       "statements are in the text; nobody has checked them yet.")),
    (r"SUPPORTED means", "That is a match with a note, not a proof that it is true."),
    (r"human approval still required|.*\bHOLD_FOR_HUMAN_APPROVAL\b", "A person still has to approve it."),
    (r"Specifications produced", "The plan for the pictures or the film was made. Nothing is drawn in this step."),
    (r"Image task .*", "A drawing of our own was used, no AI picture."),
    (r"Voiceover prepared .*", "A stand-in for the voice was prepared; it is no AI voice."),
    (r"(?:Static|Carousel|WhatsApp): no voi", "This format has no voice."),
    (r"TOPIC_NOT_COVERED: .*?about \"(.+)\"", lambda m: f"No approved note is about “{m[1]}”."),
    (r"add and approve knowledge on it, or choose another topic", "Add and approve a note on it, or choose another subject."),
    (r"V-STANDS\b", "The picture stands still for too long in one part."),
    (r"V-FIT\b", "A text does not fit its place."),
    (r"R-MANIFEST\b", "The rights of some files are not cleared yet."),
    (r"R-ARTWORK\b", "A person has to confirm the rights of the artwork."),
    (r"A-SYNTHETIC\b", "The origin of some files is not proven."),
    (r"Advisory scores", "The text was scored. Scores are advice and approve nothing."),
    (r"An independent approver decides via", "Another person has to approve this piece."),
    (r"live publishing is OFF", "Publishing is switched off. Nothing goes out."),
    (r"Real media are ord", "The real files are ordered once, in a later step."),
    (r"Needs .+ from an earlier stage", "An earlier step gave no result, so this one could not work."),
    (r"(?:REAL_ASSET_MISSING: )?artwork \S+ .*PAID_BUT_NOT_STORED", "A picture was ordered but could not be stored, so nothing further was ordered."),
    (r"a new purchase needs a person", "Ordering it again needs a person."),
    (r"(?:REAL_SCRIPT_MISSING: )?OUTPUT_INVALID_AFTER_REPAIRS\b", "The text of the AI service did not keep to the rules, so it was not used."),
    (r"(?:Designed and rendered|Rendered and sha256-verified)\b", "The files were made."),
    (r"quality (\d+(?:\.\d+)?)/100", lambda m: f"Quality: {m[1]} of 100."),
    (r"the sandbox's placeholder voice or presenter must be replaced", "The stand-in for the voice or the presenter has to be replaced before it may go out."),
    (r"presenter video ready", "The film with the presenter waits for approval."),
    (r"GO by .*SANDBOX_SYNTHETIC", "Approved in a rehearsal. That opens no real publication."),
    (r"Start a new run\b", "Remove the cause, then start again."),
    (r"Resolve the earlier stage", "Solve what stopped the earlier step, then start again."),
    (r"artwor\w*(?: u\d*)?$", ""),  # the beginning of a note that was cut
    (r"(?:last problems|never a gate)\b", ""),  # said by the note before it
    (r"content version (\d+)$", lambda m: f"Version {m[1]}."),
)
KNOWN = tuple((re.compile(p, re.I | re.S), say) for p, say in _KNOWN)
#: a note with one of these is written for programs
TECHNICAL = re.compile(r"[A-Z]{2,}_[A-Z]|\b[AWOT]\d{2}\b|\bC\d{3}\b|[{}\[\]]|\w_\w|/v1/|[0-9a-f]{16}|HTTP \d|\b[A-Z]-[A-Z]{3,}|\bgpt-|\(ies\)"
                       r"|\btask ALLOW\b|\b(?:mock|synthetic|deterministic|deterministically|sandbox|advisory|stage task|sha256|UNVERIFIED|openai|heygen|elevenlabs)\b", re.I)
ONLY_TECHNICAL = "This step left technical notes only. The platform's people can read them."
CUT = 290  # a run cuts long notes: their last words are only half of something
_PARTS = re.compile(r"; (?![^{\[(]*[}\])])")  # not inside brackets


def words(note: str) -> str:
    """The note of a step for the people of a client."""
    if not TECHNICAL.search(note) and not any(p.match(note) for p, _ in KNOWN):
        return note
    out: list[str] = []
    parts = [x.strip() for x in _PARTS.split(note)]
    for i, part in enumerate(parts):
        hit = next(((say, m) for p, say in KNOWN if (m := p.match(part))), None)
        if hit:
            said = hit[0] if isinstance(hit[0], str) else hit[0](hit[1])
        elif part and not TECHNICAL.search(part) and not (i and i == len(parts) - 1 and len(note) >= CUT):
            said = part[:1].upper() + part[1:].rstrip(".") + "."
        else:
            continue
        if said and said not in out:  # the notes of several steps are often the same
            out.append(said)
    return " ".join(out) or ONLY_TECHNICAL


__all__ = ["ONLY_TECHNICAL", "words"]
