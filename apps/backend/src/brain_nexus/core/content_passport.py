"""The content passport (Mission 45, T08): one numbered record per finished piece that says exactly what it consists of.

A passport holds a hash of every component (words, title, text under it, picture or video, cover, voice, captions, sources,
claims, rights, the line about AI, the call to action, the destination) and seven checks. Nothing here is a second truth:
every component is read again from the record it lives in (production run, rights decisions, knowledge references, relations)
each time somebody asks, and the hash over the components is compared with the recorded one.

* An approval counts for exactly one passport. The first signature binds it; a later signature on other components, and every
  use of the approval afterwards (``approval_decision.publish_authorization``), is refused when the piece has changed.
* A changed piece gets the next version (``record``), and the signatures of the old one are void. The approval keeps its id.
* The checks cannot make up for each other: one ``fail`` and the piece cannot be approved for publication. ``open`` means that
  the records cannot answer: the person who approves says so for each open check by name.

An approval from before passports existed has no binding. It stays valid for the words and files it names, as before, and the
page says so.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.check_words import said
from brain_nexus.core.compliance_notices import is_draft

LABELS = {"words": "Words", "title": "Title", "description": "Text under the piece", "media": "Picture or video",
          "thumbnail": "Cover picture", "voice": "Voice", "captions": "Captions", "sources": "Sources",
          "claims": "Statements and their proof", "rights": "Rights to the files", "ai_disclosure": "Note about AI",
          "cta": "What the viewer should do next", "destination": "Where it goes", "metadata": "Details for the platform"}
CHECKS = {"facts": "Facts", "words": "Words and quality", "picture": "Picture and sound", "technical": "Files",
          "platform": "Fits the platform", "rules": "Rules and rights", "delivery": "Ready to hand over"}
ABSENT = hashlib.sha256(b"null").hexdigest()
CHANGED = "PASSPORT_CHANGED"
ENDED = "NEWS_RAN_OUT"
LISTEN = "Listen to it from start to end: are names, figures and special terms said clearly and correctly? If not, ask for a new version."
# these findings of the render only repeat what the rights decisions say today, and those are asked live
RIGHTS_FINDINGS = ("R-MANIFEST", "R-ARTWORK")
REPEATED = {"design_quality", "render_qa"}


_NAMES = {"youtube": "YouTube", "whatsapp": "WhatsApp", "telegram": "Telegram", "facebook": "Facebook"}
_RIGHTS = {  # what the records of the rights say (``media.rights``, ``media.rights_records``), in words for everybody
    "synthetic sandbox media: never publishable": "it is test material, which can never be published",
    "synthetic sandbox asset: never publishable": "it is test material, which can never be published",
    "no real source asset with a rights decision": "no original file with a decision about its rights is recorded",
    "too many source assets to check": "it is made of too many files to check",
    "the sources are not cleared for a common platform": "its files are not cleared for the same platform",
    "no provenance record (licence UNKNOWN)": "it is not recorded where a file comes from",
    "CLEARED without licence evidence reference": "the proof of a licence is missing",
    "licence uses not recorded": "it is not recorded what a file may be used for",
    "licence expiry unreadable": "the date on which a licence ends cannot be read",
    "licence expired": "a licence has ended",
    "provider-generated asset without provider and request id": "the receipt of a file made with AI is missing"}


def platform_name(platform: str) -> str:
    return _NAMES.get(platform, platform.capitalize())


def rights_words(reasons: list[str], platform: str) -> list[str]:
    """The recorded reasons in plain words, each one once. A reason without words of its own is shown as it is recorded."""
    out: dict[str, None] = {}
    for reason in reasons:
        head, _, rest = reason.partition(": ")
        for x in rest.split("; ") if re.fullmatch(r"source [0-9a-f]{12}", head) else [reason]:
            gone = re.fullmatch(r"(\d+) source asset\(s\) are not registered \(rights unknown\)", x)
            out[f"{gone[1]} of the files it is made of are not recorded" if gone else
                "a licence has ended" if x == "licence status EXPIRED" else
                "the rights of a file are not cleared" if x.startswith("licence status ") else
                f"a licence does not cover {platform_name(platform)}" if x.startswith("licence does not cover use ") else _RIGHTS.get(x, x)] = None
    return list(out)


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def component(key: str, value: Any, summary: str, **detail: Any) -> dict[str, Any]:
    """``value`` is what is hashed; ``None`` means that the piece has no such part."""
    return {"key": key, "label": LABELS[key], "sha256": digest(value), "present": value is not None,
            "summary": summary[:400], "detail": detail}


def check(key: str, state: str, *reasons: str) -> dict[str, Any]:
    return {"key": key, "label": CHECKS[key], "state": state, "reasons": [r[:300] for r in reasons][:12]}


@dataclass
class Live:
    """What a piece consists of right now."""

    content_id: str
    platform: str
    format: str
    brand_id: str
    property_id: str | None
    run_id: str | None
    components: list[dict[str, Any]]
    checks: list[dict[str, Any]] = field(default_factory=list)
    offers: list[str] = field(default_factory=list)  # what a new version could use; the recorded one does not change by it
    ended: str | None = None  # the news it reports ran out or is not approved any more: it may not go out, also with an approval
    ended_code: str = ENDED

    @property
    def sha256(self) -> str:
        return digest([[c["key"], c["sha256"]] for c in self.components])

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if c["state"] == "fail"]

    def open(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if c["state"] == "open"]


@contextmanager
def brand_claim(conn: Connection, brand: str | None) -> Iterator[None]:
    """The records of a piece belong to its brand. A person of the whole client works without a brand in the transaction, where
    row security shows none of them: name the brand for as long as it takes. The caller has checked the scope."""
    before = conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand or ""})
    yield
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})  # after an error the transaction is over


def _obj(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


# ---- the production run of a piece -------------------------------------------------------------------------------------
_RUN = ("SELECT execution_id, brand_id, property_id, idempotency_key, objective, result FROM brain_executions WHERE"
        " tenant_id = :t AND objective->>'kind' = 'production_run_b9c'")


def run_of_approval(conn: Connection, tenant: str, approval_id: Any) -> dict[str, Any] | None:
    r = conn.execute(text(_RUN + " AND result->'state'->>'approval_id' = :a ORDER BY created_at DESC LIMIT 1"),
                     {"t": tenant, "a": str(approval_id)}).mappings().first()
    return dict(r) if r else None


def run_of_id(conn: Connection, tenant: str, run_id: Any) -> dict[str, Any] | None:
    r = conn.execute(text(_RUN + " AND execution_id = :e"), {"t": tenant, "e": uuid.UUID(str(run_id))}).mappings().first()
    return dict(r) if r else None


def content_id_of(conn: Connection, tenant: str, run: dict[str, Any]) -> str:
    """The content item a production run is a version of (the rule of ``content_items``)."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX, run_root

    of = conn.execute(text("SELECT content_id FROM content_revisions WHERE tenant_id = :t AND new_run_id = :e AND"
                           " kind IN ('regeneration', 'manual_edit') LIMIT 1"), {"t": tenant, "e": run["execution_id"]}).scalar()
    if of:
        return str(of)
    key = run["idempotency_key"] or ""
    first = None
    if key.startswith(AUTOMATION_PREFIX):
        first = conn.execute(text("SELECT idempotency_key FROM automation_runs WHERE tenant_id = :t AND run_id::text = :r"),
                             {"t": tenant, "r": key[len(AUTOMATION_PREFIX):]}).scalar()
    first = first or conn.execute(text("SELECT idempotency_key FROM automation_runs WHERE tenant_id = :t AND"
                                       " detail->'result'->>'run_id' = :r LIMIT 1"),
                                  {"t": tenant, "r": str(run["execution_id"])}).scalar()
    if first:
        root = conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id = :t AND idempotency_key = :k"),
                            {"t": tenant, "k": run_root(first)}).scalar()
        if root:
            return f"ar-{root}"
    return f"pr-{run['execution_id']}"


@dataclass
class _Run:
    """A production run, read once."""

    row: dict[str, Any]
    state: dict[str, Any]
    stages: dict[str, dict[str, Any]]
    script: dict[str, Any] | None
    real_words: bool  # written for this piece from approved knowledge, by the model or by our own rules
    design: dict[str, Any]
    files: list[dict[str, Any]]  # every file of the run: sha256, role, mime_type

    def role(self, *names: str) -> list[dict[str, Any]]:
        return [f for f in self.files if any(n in str(f["role"] or "") for n in names)]


def _read(row: dict[str, Any]) -> _Run:
    result = _obj(row["result"]) or {}
    state = result.get("state") or {}
    stages = {str(s.get("key")): s for s in result.get("stages") or [] if isinstance(s, dict)}
    design = next((d for s in reversed(list(stages.values())) if isinstance(d := (s.get("evidence") or {}).get("design"), dict)
                   and d.get("main_sha256")), None) or {}
    files: dict[str, dict[str, Any]] = {}
    for m in [*((state.get("package") or {}).get("files") or []), *(m for s in stages.values() for m in s.get("media") or [])]:
        sha = isinstance(m, dict) and (m.get("asset_sha256") or m.get("sha256"))
        if sha:
            files.setdefault(str(sha), {"sha256": str(sha), "role": m.get("role"), "mime_type": m.get("mime_type")})
    script = state.get("script") if isinstance(state.get("script"), dict) else None
    said = (stages.get("script_generation") or {}).get("provenance") or {}
    return _Run(row, state, stages, script, bool(script) and said.get("kind") in ("real", "local"), design, list(files.values()))


def _words(run: _Run, link_line: str | None) -> dict[str, Any]:
    """The words of the piece exactly as a publication job makes them; ``None`` for a sample whose text is not kept here."""
    from brain_nexus.agents.central_brain.production_script import MADE_WITH_AI, text_of
    from brain_nexus.publishing.youtube.from_approved import words

    s = run.script
    if not s:
        return {"text": None, "title": run.state.get("title"), "description": None, "ai": None, "language": None}
    body = text_of(s)
    marks = [(int(a), str(t)) for a, t in run.design.get("chapters") or []]
    under = words({"script": s, "text": body, "chapters": marks, "link_line": link_line})["description"]
    language = str(s.get("language") or "en")
    note = MADE_WITH_AI.get(language, MADE_WITH_AI["en"])
    return {"text": body, "title": s.get("title"), "description": under, "ai": note if note in under else None, "language": language}


def _main(run: _Run) -> list[str]:
    return sorted(str(x) for x in run.design.get("main_sha256") or []) or sorted(
        f["sha256"] for f in run.role("video", "static", "slide_", "creative") if "thumbnail" not in str(f["role"]))


def _voices(conn: Connection, tenant: str, brand: str, run: _Run, rights: dict[str, dict[str, Any]]) -> list[str]:
    made_from = [s["sha256"] for r in rights.values() for s in r["sources"]]
    own = [f["sha256"] for f in run.files if str(f["mime_type"] or "").startswith("audio/")]
    rows = conn.execute(text("SELECT DISTINCT sha256 FROM media_assets WHERE tenant_id = :t AND brand_id = :b AND sha256 ="
                             " ANY(:s) AND mime_type LIKE 'audio/%'"), {"t": tenant, "b": brand, "s": made_from}).scalars()
    return sorted({*own, *rows})


def _destination(conn: Connection, tenant: str, run: _Run, platform: str, fmt: str) -> dict[str, Any]:
    """The channel the piece was made for: the account of its automation, else the channel of its plan."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    key, account = run.row["idempotency_key"] or "", None
    if key.startswith(AUTOMATION_PREFIX):
        account = conn.execute(text("SELECT account_id FROM automation_runs WHERE tenant_id = :t AND run_id::text = :r"),
                               {"t": tenant, "r": key[len(AUTOMATION_PREFIX):]}).scalar()
    return {"platform": platform, "format": fmt, "account_id": account,
            "channel_id": run.state.get("channel") if isinstance(run.state.get("channel"), str) else None}


def of_run(conn: Connection, tenant: str, row: dict[str, Any], *, bound: dict[str, Any] | None = None,
           regulated: frozenset[str] = frozenset()) -> Live:
    """The passport of a production run as its records are now. ``bound``: the passport its approval is about. A link that
    could be added since then is an offer, not a change: nobody's approved words change by themselves."""
    from brain_nexus.core import related_content
    from brain_nexus.core.content_items import PIECE_PLATFORM
    from brain_nexus.media import rights_records

    run, brand = _read(row), str(row["brand_id"])
    fmt = str((_obj(row["objective"]) or {}).get("pipeline") or "piece")
    platform = str(PIECE_PLATFORM.get(fmt) or "unknown")
    cid = content_id_of(conn, tenant, row)
    link, offers = related_content.next_step(conn, tenant, brand, cid), []
    was = next((c["detail"] for c in (bound or {}).get("components") or [] if c["key"] == "cta"), None)
    if was is not None and link["link"] and not was.get("link"):
        offers.append(f"{link['label']} can be linked now. Record a new version to use the link; it needs a new approval.")
        link = {**link, "link": None}
    # YouTube shows no clickable link under a Short: there a person sets the related video by hand
    by_hand = f"Set the related video of this Short to {link['link']}" if fmt == "shorts" and link["link"] else None
    line = None if by_hand else related_content.link_line(link["kind"], link["link"], ((run.script or {}).get("language")))
    w = _words(run, line)
    main = _main(run)
    covers = [f["sha256"] for f in run.role("thumbnail", "cover") if f["sha256"] not in main]
    captions = sorted(f["sha256"] for f in run.files if str(f["mime_type"] or "").split(";")[0] in (
        "text/vtt", "application/x-subrip", "text/srt"))
    rights = {s: rights_records.effective(conn, tenant, brand, s) for s in [*main, *covers][:20]}
    voices = _voices(conn, tenant, brand, run, rights)
    cited = [dict(r) for r in conn.execute(text(
        "SELECT DISTINCT item_ref, item_id FROM knowledge_references WHERE tenant_id = :t AND brand_id = :b AND execution_id ="
        " ANY(:e) AND usage = 'cited' ORDER BY item_ref LIMIT 100"), {"t": tenant, "b": brand, "e": [u for u in (
            row["execution_id"], _uuid((run.state.get("run") or {}).get("execution_id"))) if u]}).mappings()]
    memory = sorted({str(x) for x in (run.script or {}).get("sources") or []} | {
        str(x) for p in (run.script or {}).get("points") or [] for x in p.get("sources") or []} | {
        str(c["item_id"]) for c in cited if not run.script})
    proof = (run.stages.get("evidence_matching") or {}).get("evidence") or {}
    closing = (run.script or {}).get("closing")
    dest = _destination(conn, tenant, run, platform, fmt)
    parts = [
        component("words", w["text"] or run.state.get("payload_sha256"), f"{len(w['text'].split())} words" if w["text"] else
                  "Sample text of a practice run", real=run.real_words, language=w["language"]),
        component("title", w["title"], str(w["title"] or "No title")),
        component("description", w["description"], f"{len(w['description'])} characters" if w["description"] else "None"),
        component("media", main or None, f"{len(main)} finished file{'' if len(main) == 1 else 's'}" if main else "No finished file",
                  files=main),
        component("thumbnail", covers or None, "Own cover picture" if covers else "None", files=covers),
        component("voice", voices or None, f"{len(voices)} voice recording{'' if len(voices) == 1 else 's'}" if voices else "No voice",
                  files=voices[:40]),
        component("captions", captions or None, f"{len(captions)} caption file{'' if len(captions) == 1 else 's'}" if captions
                  else "None", files=captions),
        component("sources", {"items": memory, "facts": (run.script or {}).get("facts_sha256")} if memory else None,
                  f"{len(memory)} approved knowledge entr{'y' if len(memory) == 1 else 'ies'}" if memory else "No source is recorded",
                  memory_ids=memory[:100]),
        component("claims", {"report": proof["report_sha256"]} if proof.get("report_sha256") else None,
                  _verdicts(proof.get("verdicts")), verdicts=proof.get("verdicts") or {}, report_sha256=proof.get("report_sha256"),
                  claims=[c for c in proof.get("claims") or [] if isinstance(c, dict)][:60] or None),
        component("rights", {s: [r["status"], r["uses"], sorted(str(x["decision_id"]) for x in r["sources"] if x["decision_id"])]
                             for s, r in rights.items()} or None, _rights(rights, platform),
                  files=[{"sha256": s, "status": r["status"], "uses": r["uses"], "expires_at": r["expires_at"],
                          "decisions": sorted({str(x["decision_id"]) for x in r["sources"] if x["decision_id"]})[:40]}
                         for s, r in rights.items()]),
        component("ai_disclosure", w["ai"], w["ai"] or "The text has no note that it was made with AI"),
        # a relation without a link changes nothing that anybody sees, so only the link is part of the hash
        component("cta", {"closing": closing, "link": link["link"]} if closing or link["link"] else None,
                  link["label"] if link["to"] else "The last sentence of the piece" if closing else "None",
                  to=link["to"], link=link["link"], line=line, by_hand=by_hand, closing=closing),
        component("destination", dest, f"{platform_name(platform)}, {fmt}", **dest)]
    code, why = _news(conn, tenant, row) or (ENDED, None)
    live = Live(cid, platform, fmt, brand, row["property_id"], str(row["execution_id"]), parts, offers=offers,
                ended=why, ended_code=code)
    live.checks = _checks(conn, tenant, run, live, w, rights, regulated)
    return live


def _news(conn: Connection, tenant: str, run: dict[str, Any]) -> tuple[str, str] | None:
    """Why the news a piece reports lets it not go out any more: it has no approval that holds, or it ran out."""
    from brain_nexus.agents.central_brain import signal_piece

    objective = _obj(run["objective"])
    if (no := signal_piece.unapproved(conn, tenant, str(run["brand_id"]), objective)) is not None:
        return no
    why = signal_piece.ended(objective)
    return (ENDED, why) if why else None


def _uuid(v: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        return None


def _verdicts(v: Any) -> str:
    names = {"SUPPORTED": "backed by approved knowledge", "UNVERIFIED": "not checked", "UNSUPPORTED": "without a source",
             "CONTRADICTED": "against approved knowledge", "PROHIBITED": "not allowed"}
    return "; ".join(f"{n} {names.get(k, k.lower())}" for k, n in sorted((v or {}).items())) or "No statement was checked"


def _rights(rights: dict[str, dict[str, Any]], platform: str) -> str:
    if not rights:
        return "No file"
    ok = sum(platform in r["uses"] for r in rights.values())
    return f"{ok} of {len(rights)} files cleared for {platform_name(platform)}"


# ---- the seven checks --------------------------------------------------------------------------------------------------
def _checks(conn: Connection, tenant: str, run: _Run, live: Live, w: dict[str, Any], rights: dict[str, dict[str, Any]],
            regulated: frozenset[str]) -> list[dict[str, Any]]:
    from brain_nexus.core import corrections, quality_calibration, related_content
    from brain_nexus.publishing.platforms.descriptors import ENABLED

    part = {c["key"]: c for c in live.components}
    holds = [str(h) for h in run.design.get("holds") or [] if not str(h).startswith(RIGHTS_FINDINGS)]
    off_topic, holds = [h for h in holds if h.startswith("TOPIC_NOT_COVERED")], [h for h in holds if not h.startswith("TOPIC_NOT_COVERED")]
    out = []

    # facts
    verdicts = part["claims"]["detail"]["verdicts"]
    unclear = [f"{verdicts[k]} statement{'' if verdicts[k] == 1 else 's'} {said}." for k, said in (
        ("CONTRADICTED", "may contradict approved knowledge"), ("UNSUPPORTED", "without a source"), ("UNVERIFIED", "not checked"))
        if verdicts.get(k)] + ["No approved knowledge is about exactly this topic."] * bool(off_topic)
    if verdicts.get("PROHIBITED"):
        out.append(check("facts", "fail", "The words contain a statement that is not allowed."))
    elif run.script and any(not p.get("sources") for p in run.script.get("points") or []):
        out.append(check("facts", "fail", "One of the points has no source."))
    elif not verdicts:
        out.append(check("facts", "open", "The statements of this piece were not compared with approved knowledge."))
    elif unclear:
        out.append(check("facts", "open", *unclear))
    else:
        out.append(check("facts", "pass", "Every statement is backed by approved knowledge."))

    # words and quality
    limit = quality_calibration.judge(conn, tenant, live.brand_id, live.content_id, content_type=live.format,
                                      platform=live.platform, language=w["language"] or "en", piece=piece_key(live))
    if not run.real_words:
        out.append(check("words", "fail", "The words are sample text of a practice run."))
    elif is_draft(conn, run.state):
        out.append(check("words", "fail", "The wording of a required sentence is not approved (any more)."))
    else:
        out.append(check("words", limit["state"], *limit["reasons"]))

    # picture and sound. Level and timing are measured; whether a name or a figure is said right, only a person hears
    speaks = part["voice"]["present"] or part["captions"]["present"]
    if not part["media"]["present"] and run.state.get("text_only") is True:
        out.append(check("picture", "pass", "This piece is text only."))
    elif not part["media"]["present"]:
        out.append(check("picture", "fail", "There is no finished picture or video."))
    elif holds:
        out.append(check("picture", "fail", *(said(h.split(": ", 1)[-1]) for h in holds)))
    elif "holds" not in run.design:
        out.append(check("picture", "open", "No automatic picture check is recorded. Look at the piece yourself.", *([LISTEN] if speaks else [])))
    elif speaks:
        out.append(check("picture", "open", LISTEN))
    else:
        out.append(check("picture", "pass", "The automatic picture and sound checks found nothing."))

    # files
    package = run.state.get("package") if isinstance(run.state.get("package"), dict) else None
    want = [f for k in ("media", "thumbnail", "captions") for f in part[k]["detail"].get("files") or []]
    have = set(conn.execute(text("SELECT sha256 FROM media_assets WHERE tenant_id = :t AND brand_id = :b AND sha256 = ANY(:s)"),
                            {"t": tenant, "b": live.brand_id, "s": want}).scalars())
    lost = [f for f in part["media"]["detail"].get("files") or [] if f not in have]
    short = [*((package or {}).get("missing") or []), *(x for x in (package or {}).get("failing") or [] if x not in REPEATED)]
    if lost:
        out.append(check("technical", "fail", f"{len(lost)} finished file(s) are not in the library."))
    elif short:
        out.append(check("technical", "fail", *(f"Missing or not right: {str(x).replace('_', ' ')}." for x in short)))
    elif package is None:
        out.append(check("technical", "open", "The record does not say whether every file of this format was made."))
    else:
        out.append(check("technical", "pass", "Every file of this format is there."))

    # platform
    from brain_nexus.core import native_versions

    wrong = native_versions.wrong_words(live.platform, {"title": w["title"], "description": w["description"], "text": w["text"]})
    if live.platform not in ENABLED:
        out.append(check("platform", "fail", f"{platform_name(live.platform)} is switched off here."))
    elif wrong:
        out.append(check("platform", "fail", *wrong))
    else:
        out.append(check("platform", "pass", f"The words keep to the limits of {platform_name(live.platform)}."))

    # rules and rights
    out.append(_rules(conn, tenant, run, live, part, rights, regulated))

    # delivery
    dest = part["destination"]["detail"]
    broken = related_content.broken(conn, tenant, live.brand_id, live.content_id)
    if live.ended:
        out.append(check("delivery", "fail", f"{live.ended} Make a new update from what is true now."))
    elif corrections.open_for(conn, tenant, live.brand_id, live.content_id):
        out.append(check("delivery", "fail", "A correction is open for this piece."))
    elif broken:
        out.append(check("delivery", "fail", broken))
    elif again := corrections.look_again(conn, tenant, run.state.get("approval_id")):
        out.append(check("delivery", "open", again))
    elif not (dest["account_id"] or dest["channel_id"]):
        out.append(check("delivery", "open", "No channel is named yet. It is chosen when the publication is planned."))
    else:
        out.append(check("delivery", "pass", "The channel is known and nothing is in the way."))
    return out


def _rules(conn: Connection, tenant: str, run: _Run, live: Live, part: dict[str, Any], rights: dict[str, dict[str, Any]],
           regulated: frozenset[str]) -> dict[str, Any]:
    bad = []
    stage = (run.stages.get("compliance") or {}).get("status")
    if stage in ("FAILED", "BLOCKED"):
        bad.append("The check of the rules did not pass.")
    if run.script and not part["ai_disclosure"]["present"]:
        bad.append("The text does not say that the piece was made with AI.")
    risk = conn.execute(text("SELECT slug, risk_class FROM properties WHERE tenant_id = :t AND property_id = :p"),
                        {"t": tenant, "p": live.property_id}).first() if live.property_id else None
    if run.script and risk and (risk[1] == "REGULATED" or risk[0] in regulated) and not run.script.get("notice"):
        bad.append("The required notice for this subject is missing.")
    blocked = [s for s, r in rights.items() if live.platform not in r["uses"]]
    if blocked:
        why = rights_words([x for s in blocked for x in rights[s]["reasons"]], live.platform)[:3]
        bad.append(f"The rights of {len(blocked)} file(s) are not cleared for {platform_name(live.platform)}"
                   + (f": {'; '.join(why)}" if why else "") + ".")
    if bad:
        return check("rules", "fail", *bad)
    if stage != "PASS":
        return check("rules", "open", "The check of the rules is not recorded.")
    return check("rules", "pass", "The rules were checked and the rights are cleared.")


_JUDGED = ("words", "title", "media")


def piece_key(live: Live) -> str:
    """What people judge when they rate: the words and the finished files, whatever its rights or destination."""
    return digest([[c["key"], c["sha256"]] for c in live.components if c["key"] in _JUDGED])


def judged(row: dict[str, Any]) -> dict[str, Any]:
    """The same from a production run alone, with what a person needs to see to rate it."""
    run = _read(row)
    w, main = _words(run, None), _main(run)
    values = {"words": w["text"] or run.state.get("payload_sha256"), "title": w["title"], "media": main or None}
    return {"key": digest([[k, digest(values[k])] for k in _JUDGED]), "title": w["title"], "text": w["text"], "language": w["language"] or "en",
            "real": run.real_words, "files": [{"sha256": s, "mime_type": next((f["mime_type"] for f in run.files if f["sha256"] == s), None)}
                                              for s in main]}


# ---- records -----------------------------------------------------------------------------------------------------------
_COLS = ("passport_id, content_id, platform, format, version, run_id, passport_sha256, components, checks, changed, recorded_by,"
         " created_at, brand_id")


def latest(conn: Connection, tenant: str, content_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {_COLS} FROM content_passports WHERE tenant_id = :t AND content_id = :c ORDER BY version DESC"
                          " LIMIT 1"), {"t": tenant, "c": content_id}).mappings().first()
    return {**r, "components": _obj(r["components"]), "checks": _obj(r["checks"]), "changed": _obj(r["changed"])} if r else None


def history(conn: Connection, tenant: str, content_id: str) -> list[dict[str, Any]]:
    return [{**r, "components": _obj(r["components"]), "checks": _obj(r["checks"]), "changed": _obj(r["changed"])}
            for r in conn.execute(text(f"SELECT {_COLS} FROM content_passports WHERE tenant_id = :t AND content_id = :c"
                                       " ORDER BY version DESC LIMIT 100"), {"t": tenant, "c": content_id}).mappings()]


def differences(old: dict[str, Any] | None, live: Live) -> list[str]:
    """The components that differ, by key; for a first passport nothing changed."""
    was = {c["key"]: c["sha256"] for c in (old or {}).get("components") or []}
    return [c["key"] for c in live.components if was.get(c["key"]) != c["sha256"]] if was else []


def record(conn: Connection, tenant: str, live: Live, actor: str) -> tuple[dict[str, Any], bool]:
    """``(passport, made)``: the recorded passport of exactly these components; a new version when they changed."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"passport:{tenant}:{live.content_id}"})
    old = latest(conn, tenant, live.content_id)
    if old is not None and old["passport_sha256"] == live.sha256:
        return old, False
    conn.execute(text(
        "INSERT INTO content_passports (passport_id, tenant_id, brand_id, property_id, content_id, platform, format, version, run_id,"
        " passport_sha256, components, checks, changed, recorded_by) VALUES (:i, :t, :b, :pr, :c, :pl, :f, :v, :r, :s,"
        " CAST(:co AS jsonb), CAST(:ch AS jsonb), CAST(:d AS jsonb), :by)"),
        {"i": uuid.uuid4(), "t": tenant, "b": live.brand_id, "pr": live.property_id, "c": live.content_id, "pl": live.platform,
         "f": live.format, "v": (old["version"] if old else 0) + 1, "r": _uuid(live.run_id) if live.run_id else None,
         "s": live.sha256, "co": json.dumps(live.components, ensure_ascii=False), "ch": json.dumps(live.checks, ensure_ascii=False),
         "d": json.dumps(differences(old, live)), "by": actor[:200]})
    got = latest(conn, tenant, live.content_id)
    assert got is not None
    return got, True


def bound(conn: Connection, tenant: str, approval_id: Any, content_version: int) -> dict[str, Any] | None:
    """The passport an approval is about, or ``None``: nobody signed since passports exist."""
    r = conn.execute(text(
        "SELECT p.passport_id, p.version, p.passport_sha256, p.components, p.checks, b.confirmed, b.created_at FROM"
        " content_passport_approvals b JOIN content_passports p ON p.passport_id = b.passport_id AND p.tenant_id = b.tenant_id"
        " WHERE b.tenant_id = :t AND b.approval_id = :a AND b.content_version = :v"),
        {"t": tenant, "a": uuid.UUID(str(approval_id)), "v": content_version}).mappings().first()
    return {**r, "components": _obj(r["components"]), "checks": _obj(r["checks"]), "confirmed": _obj(r["confirmed"])} if r else None


def of_approval(conn: Connection, row: dict[str, Any], *, have: dict[str, Any] | None = None,
                regulated: frozenset[str] = frozenset()) -> Live | None:
    """The live passport of the piece an approval is about; ``None``: the approval is not about a finished piece."""
    subject = str(row.get("subject_ref") or "")
    if subject.startswith("native:"):
        from brain_nexus.core import native_versions

        return native_versions.passport_of(conn, row["tenant_id"], subject, have)
    run = run_of_approval(conn, row["tenant_id"], row["approval_id"])
    return of_run(conn, row["tenant_id"], run, bound=have, regulated=regulated) if run else None


def _no(code: str, message: str, details: dict[str, Any]) -> Exception:
    from brain_nexus.core.approval_decision import DecisionRefused

    return DecisionRefused((409, code), message, details)


def before_decision(conn: Connection, row: dict[str, Any], *, for_publication: bool, expected: str | None, confirmed: list[str],
                    regulated: frozenset[str] = frozenset()) -> Live | None:
    """The passport a signature will be about, or a refusal: the piece is not the one that was read, not the one an earlier
    signature is about, or not fit for publication."""
    if not row.get("brand_id"):
        return None
    with brand_claim(conn, row["brand_id"]):
        have = bound(conn, row["tenant_id"], row["approval_id"], int(row.get("content_version") or 1))
        live = of_approval(conn, row, have=have, regulated=regulated)
    if live is None:
        return None
    if expected and expected != live.sha256:
        raise _no("CONTENT_CHANGED", "The piece changed since you opened it. Look at it again.", {"passport_sha256": live.sha256})
    if have and have["passport_sha256"] != live.sha256:
        raise _no("CONTENT_CHANGED", "The piece changed after the first approval. Record the new version; everybody approves it again.",
                  {"changed": [LABELS[k] for k in differences(have, live)]})
    if for_publication and (bad := live.failed()):
        raise _no("PASSPORT_CHECKS_FAILED", "This piece cannot be approved for publication yet. " + " ".join(
            f"{c['label']}: {c['reasons'][0]}" for c in bad), {"checks": [c["key"] for c in bad]})
    if for_publication and (left := [c for c in live.open() if c["key"] not in confirmed]):
        raise _no("PASSPORT_CHECKS_OPEN", "Confirm each open point first. " + " ".join(f"{c['label']}: {c['reasons'][0]}" for c in left),
                  {"checks": [c["key"] for c in left]})
    return live


def seal(conn: Connection, row: dict[str, Any], live: Live, actor: str, confirmed: list[str]) -> None:
    """Bind the approval to this passport. Called with the first signature, in its transaction."""
    with brand_claim(conn, row.get("brand_id")):
        p, _ = record(conn, row["tenant_id"], live, actor)
        conn.execute(text(
            "INSERT INTO content_passport_approvals (tenant_id, brand_id, approval_id, content_version, passport_id, passport_sha256,"
            " confirmed) VALUES (:t, :b, :a, :v, :p, :s, CAST(:c AS jsonb)) ON CONFLICT (tenant_id, approval_id, content_version)"
            " DO NOTHING"), {"t": row["tenant_id"], "b": row["brand_id"], "a": uuid.UUID(str(row["approval_id"])),
                             "v": int(row.get("content_version") or 1), "p": p["passport_id"], "s": p["passport_sha256"],
                             "c": json.dumps(sorted(set(confirmed) & {c["key"] for c in live.open()}))})
        if not live.content_id.startswith("nv-"):
            from brain_nexus.core.related_content import propose

            propose(conn, row["tenant_id"], row["brand_id"], live.content_id, "system:planner")  # proposals only; people decide


def stopped(conn: Connection, row: dict[str, Any], regulated: frozenset[str] = frozenset()) -> str | None:
    """Why an approval that says GO may not be used now: the piece is not the approved one any more, or a mistake is being
    corrected on the same property (``corrections``)."""
    from brain_nexus.core import corrections

    if not row.get("brand_id"):
        return None
    with brand_claim(conn, row["brand_id"]):
        if (why := corrections.holds(conn, row)) is not None:
            return why
        have = bound(conn, row["tenant_id"], row["approval_id"], int(row.get("content_version") or 1))
        if have is None:  # signed without a passport: nothing to compare, but its news must hold all the same
            if str(row.get("subject_ref") or "").startswith("native:"):
                live = of_approval(conn, row, regulated=regulated)
                return live.ended_code if live and live.ended else None
            run = run_of_approval(conn, row["tenant_id"], row["approval_id"])
            return no[0] if run and (no := _news(conn, row["tenant_id"], run)) else None
        live = of_approval(conn, row, have=have, regulated=regulated)
        return CHANGED if live is None or live.sha256 != have["passport_sha256"] else live.ended_code if live.ended else None


__all__ = ["ABSENT", "CHANGED", "CHECKS", "ENDED", "LABELS", "Live", "before_decision", "bound", "brand_claim", "check", "component",
           "content_id_of", "differences", "digest", "history", "judged", "latest", "of_approval", "of_run", "piece_key", "record", "run_of_approval",
           "run_of_id", "seal", "stopped"]
