"""A finished piece in another language, and a Short cut from a long video (Mission 45; official capabilities C032 and C051).

Both work on the stored words of the finished version, never on text somebody pastes in, and both keep every revision.

* A **translation** is written by a person, line by line. No model translates here. The rules of the localization capability check it
  (every line there, agreed words used, subtitles readable), and every number has to be the same. Another person who reads the
  language accepts it. An accepted translation gives subtitle files and can be used for a platform version in that language.
* A **Short plan** keeps the first question, whole points in their order and the notice, up to the length of a Short. A point is taken
  or left out, never cut in the middle. An accepted plan becomes an ordinary content request; making the Short, its cost and its
  approval follow the usual way.

A changed piece makes both out of date: they say so and cannot be accepted or used until they are made again.
"""

from __future__ import annotations

import json
import re
import uuid
from types import SimpleNamespace
from typing import Any, cast

from sqlalchemy import Connection, text

from brain_nexus.core import content_passport as CP
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import LANGUAGES, ContentError
from brain_nexus.core.native_versions import _source
from brain_nexus.core.piece_store import TEAM, Piece, PieceStore, uid

_COLS = ("derived_id, revision, content_id, content_version, piece_sha256, kind, language, body, problems, state, made_by, created_at, decided_by, decided_at,"
         " decision_note, request_id")
LOCALE = {"en": "en-IN", "hi": "hi-IN"}
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
OUTDATED = "The piece changed after this was made. Make it again."


def lines_of(src: dict[str, Any]) -> list[dict[str, str]]:
    """The words of the piece, one entry for each line that is spoken or shown."""
    out = [("title", "Title", src.get("title")), ("hook", "First sentence", src.get("hook")), ("key_message", "Main message", src.get("key_message"))]
    for i, x in enumerate(src.get("points") or [], 1):
        out += [(f"point_{i}_heading", f"Point {i}, heading", x.get("heading")), (f"point_{i}_text", f"Point {i}", x.get("text"))]
    out += [("closing", "Last sentence", src.get("closing")), ("notice", "Notice", src.get("notice"))]
    return [{"key": k, "label": name, "text": str(v)} for k, name, v in out if v]


def numbers(s: str) -> list[str]:
    return sorted(x.replace(",", "") for x in _NUMBER.findall(s.translate(_DIGITS)))


def check_translation(lines: list[dict[str, str]], got: dict[str, str], language: str, terms: list[dict[str, str]], translator: str) -> tuple[list[str], str | None]:
    """(what is wrong, the subtitles). The rules are those of the localization capability."""
    from brain_nexus.agents.central_brain.skills_media_b6 import LocalizationInput, localization

    bad = [f"{x['label']} is not translated." for x in lines if not got.get(x["key"], "").strip()]
    bad += [f"{x['label']}: the numbers are not the same." for x in lines if got.get(x["key"]) and numbers(x["text"]) != numbers(got[x["key"]])]
    if bad:
        return bad, None
    loc = LOCALE[language]
    # the title stands above the video and is not a subtitle
    spoken = [x for x in lines if x["key"] != "title"] or lines
    inp = LocalizationInput.model_validate({
        "source_segments": [{"text": x["text"][:2000]} for x in spoken], "target_locales": [loc], "glossary": [{"source": t["source"], "target": {loc: t["target"]}} for t in terms],
        "translations": [{"locale": loc, "lines": [got[x["key"]] for x in spoken], "translator": translator, "method": "human"}]})
    out = cast(Any, localization(cast(Any, SimpleNamespace(use_tool=lambda *_: None)), inp).output)
    (t,) = out.tracks
    return [r[:1].upper() + r[1:] + "." for r in t.reasons], t.vtt


def seconds(s: str, language: str) -> float:
    from brain_nexus.agents.central_brain.skills_video import SPEECH_WPS

    return round(len(s.split()) / SPEECH_WPS.get(language, SPEECH_WPS["en"]), 1)


def short_plan(src: dict[str, Any], points: list[int] | None = None) -> dict[str, Any]:
    """The parts of a Short from a long piece. ``points``: what a person chose (numbers from 1); ``None``: as many whole points as fit."""
    from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE

    most, lang = float(SHORTS_PROFILE["max_duration_s"]), str(src.get("language") or "en")
    def part(key: str, label: str, words: str | None) -> list[dict[str, Any]]:
        return [{"key": key, "label": label, "text": words, "seconds": seconds(words, lang)}] if words else []
    first, last = part("hook", "First sentence", src.get("hook") or src.get("title")), part("notice", "Notice", src.get("notice"))
    each = [{"number": i, "heading": str(x.get("heading") or f"Point {i}"), "text": str(x.get("text") or ""), "seconds": seconds(f"{x.get('heading') or ''} {x.get('text') or ''}", lang)}
            for i, x in enumerate(src.get("points") or [], 1)]
    used = sum(x["seconds"] for x in [*first, *last])
    if points is None:
        points = []
        for x in each:
            if used + x["seconds"] <= most:
                points.append(x["number"])
                used += x["seconds"]
    chosen = [x for x in each if x["number"] in points]
    middle = [{"key": f"point_{x['number']}", "label": f"Point {x['number']}", "text": f"{x['heading']}. {x['text']}".strip(), "seconds": x["seconds"]} for x in chosen]
    parts = [*first, *middle, *last]
    total = round(sum(x["seconds"] for x in parts), 1)
    bad = ([] if first else ["There is no first sentence that makes people stay."]) + ([] if chosen else ["No point is chosen, so the Short says nothing."]) + (
        [f"It takes about {total:g} seconds; a Short here has at most {most:g}. Leave a point out."] if total > most else [])
    return {"parts": parts, "points": [x["number"] for x in chosen], "choices": [{k: x[k] for k in ("number", "heading", "seconds")} for x in each],
            "seconds": total, "most_seconds": most, "problems": bad}


def accepted_translation(conn: Connection, tenant: str, brand: str, content_id: str, language: str, piece_sha256: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        f"SELECT {_COLS} FROM (SELECT DISTINCT ON (derived_id) * FROM content_derived WHERE tenant_id = :t AND brand_id = :b AND content_id = :c AND kind ="
        " 'translation' AND language = :l ORDER BY derived_id, revision DESC) d WHERE state = 'accepted' AND piece_sha256 = :h LIMIT 1"),
        {"t": tenant, "b": brand, "c": content_id, "l": language, "h": piece_sha256}).mappings().first()
    return dict(r) if r else None


def translated(src: dict[str, Any], words: dict[str, str], language: str) -> dict[str, Any]:
    """The words of the piece with an accepted translation in their place, for a platform version."""
    from brain_nexus.agents.central_brain.production_script import MADE_WITH_AI

    out = {**src, **{k: words[k] for k in ("title", "hook", "key_message", "closing", "notice") if k in words}, "language": language, "ai": MADE_WITH_AI.get(language, MADE_WITH_AI["en"])}
    out["points"] = [{**x, "heading": words.get(f"point_{i}_heading", x.get("heading")), "text": words.get(f"point_{i}_text", x.get("text"))} for i, x in enumerate(src["points"], 1)]
    return out


class DerivedVersions(PieceStore):
    def _now(self, conn: Connection, it: Piece) -> tuple[str, dict[str, Any], str]:
        """(hash, words, format) of the finished version."""
        run = CP.run_of_id(conn, it.tid, it.runs[-1]) if it.runs[-1] else None
        if run is None or not ((run["result"] or {}).get("state") or {}).get("approval_id"):
            raise ContentError(409, "NOT_FINISHED", "This piece is not finished yet.")
        return CP.judged(run)["key"], _source(conn, it.tid, run), str((run["objective"] or {}).get("pipeline") or "")

    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            return self._view(conn, p, it)

    def _view(self, conn: Connection, p: Principal, it: Piece) -> dict[str, Any]:
        why = self.may(p)
        try:
            sha, src, fmt = self._now(conn, it)
        except ContentError as e:
            sha, src, fmt, why = "", {}, "", why or e.message
        items = []
        for r in conn.execute(text(f"SELECT DISTINCT ON (derived_id) {_COLS} FROM content_derived WHERE tenant_id = :t AND brand_id = :b AND content_id = :c"
                                   " ORDER BY derived_id, revision DESC"), {"t": it.tid, "b": it.brand, "c": it.cid}).mappings():
            old = r["piece_sha256"] != sha
            mine = p.actor_id == r["made_by"] or self.key(conn, it.tid, p) == self._person(conn, it.tid, r["made_by"])
            d = self.may(p, TEAM)
            items.append({**row({k: v for k, v in dict(r).items() if k not in ("body", "problems")}), "derived_id": str(r["derived_id"]),
                          "request_id": str(r["request_id"]) if r["request_id"] else None, "body": r["body"], "problems": r["problems"], "outdated": old,
                          "language_label": LANGUAGES.get(r["language"], r["language"]),
                          "decide_blocked": None if r["state"] != "draft" else OUTDATED if old else d or ("Another person decides about it." if mine else
                                                                                                          "First correct what is listed." if r["problems"] else None)})
        lang = str(src.get("language") or "en")
        lines = lines_of(src) if src and not src.get("sample") else []
        no_short = None if fmt == "longform" and src.get("points") and not src.get("sample") else "A Short is cut from a finished long video with points of its own."
        return {"content_id": it.cid, "language": lang, "lines": lines, "sample": bool(src.get("sample")),
                "languages": [{"key": k, "label": v} for k, v in LANGUAGES.items() if k != lang],
                "translations": [x for x in items if x["kind"] == "translation"], "shorts": [x for x in items if x["kind"] == "short"],
                "word_lists": self._word_lists(conn, it), "short_choices": short_plan(src)["choices"] if not no_short else [], "short_reason": no_short, "can_change": why is None, "why_not": why}

    @staticmethod
    def _word_lists(conn: Connection, it: Piece) -> dict[str, list[dict[str, str]]]:
        """The terms of a brand in each language, from its accepted translations. A later acceptance replaces an earlier one."""
        out: dict[str, dict[str, dict[str, str]]] = {}
        for r in conn.execute(text("SELECT language, body->'terms' AS terms FROM content_derived WHERE tenant_id = :t AND brand_id = :b AND kind = 'translation'"
                                   " AND state = 'accepted' ORDER BY decided_at DESC LIMIT 200"), {"t": it.tid, "b": it.brand}).mappings():
            known = out.setdefault(r["language"], {})
            for t in r["terms"] or []:
                known.setdefault(t["source"].casefold(), {"source": t["source"], "target": t["target"]})
        return {lang: sorted(terms.values(), key=lambda t: t["source"].casefold())[:100] for lang, terms in out.items()}

    @staticmethod
    def _person(conn: Connection, tid: str, actor: str) -> str | None:
        from brain_nexus.core.approval_decision import human_key

        return human_key(conn, tid, actor)

    def _last(self, conn: Connection, it: Piece, kind: str, language: str) -> dict[str, Any] | None:
        r = conn.execute(text(f"SELECT {_COLS} FROM content_derived WHERE tenant_id = :t AND brand_id = :b AND content_id = :c AND kind = :k AND language = :l"
                              " ORDER BY revision DESC LIMIT 1"), {"t": it.tid, "b": it.brand, "c": it.cid, "k": kind, "l": language}).mappings().first()
        return dict(r) if r else None

    def _write(self, conn: Connection, p: Principal, it: Piece, kind: str, language: str, sha: str, body: dict[str, Any], bad: list[str]) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('derived:' || :t || ':' || :c || ':' || :k || ':' || :l, 0))"),
                     {"t": it.tid, "c": it.cid, "k": kind, "l": language})
        old = self._last(conn, it, kind, language)
        if old and old["piece_sha256"] == sha and old["body"] == body:
            raise ContentError(409, "NOTHING_CHANGED", "Nothing changed.")
        i, n = (old["derived_id"], old["revision"] + 1) if old else (uuid.uuid4(), 1)
        conn.execute(text(
            "INSERT INTO content_derived (derived_id, revision, tenant_id, brand_id, content_id, content_version, piece_sha256, kind, language, body, problems,"
            " made_by) VALUES (:i, :n, :t, :b, :c, :v, :h, :k, :l, CAST(:bo AS jsonb), CAST(:pr AS jsonb), :by)"),
            {"i": i, "n": n, "t": it.tid, "b": it.brand, "c": it.cid, "v": it.version, "h": sha, "k": kind, "l": language,
             "bo": json.dumps(body, ensure_ascii=False), "pr": json.dumps(bad, ensure_ascii=False), "by": p.actor_id})
        self.audit(conn, p, it.tid, it.brand, f"content.{kind}_written", str(i), {"content_id": it.cid, "language": language, "revision": n, "problems": len(bad)})

    def translate(self, p: Principal, content_id: str, language: str, words: dict[str, str], terms: list[dict[str, str]], translator: str) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            sha, src, _ = self._now(conn, it)
            if src.get("sample"):
                raise ContentError(409, "NO_WORDS", "This is a practice run without words of its own, so there is nothing to translate.")
            if language not in LANGUAGES or language == src["language"]:
                raise ContentError(422, "VALIDATION_FAILED", "Choose another language.")
            lines = lines_of(src)
            got = {x["key"]: str(words.get(x["key"]) or "").strip() for x in lines}
            if unknown := sorted(set(words) - set(got)):
                raise ContentError(422, "VALIDATION_FAILED", f"{unknown[0]} is not a line of this piece")
            bad, vtt = check_translation(lines, got, language, terms, translator)
            self._write(conn, p, it, "translation", language, sha, {"words": got, "terms": terms, "translator": translator, "subtitles": vtt}, bad)
            return self._view(conn, p, it)

    def cut(self, p: Principal, content_id: str, points: list[int] | None) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            sha, src, fmt = self._now(conn, it)
            if fmt != "longform" or not src.get("points") or src.get("sample"):
                raise ContentError(409, "FORMAT_NOT_POSSIBLE", "A Short is cut from a finished long video with points of its own.")
            plan = short_plan(src, sorted(set(points)) if points is not None else None)
            if points is not None and len(plan["points"]) != len(set(points)):
                raise ContentError(422, "VALIDATION_FAILED", "This point does not exist.")
            bad = plan.pop("problems")
            self._write(conn, p, it, "short", src["language"], sha, plan, bad)
            return self._view(conn, p, it)

    def decide(self, p: Principal, content_id: str, derived_id: str, revision: int, accept: bool, note: str) -> dict[str, Any]:
        """Another person accepts exactly this revision or sends it back. An accepted Short plan becomes one content request."""
        it = self.acts(p, content_id, TEAM)
        with self.db.scoped(it.tid, it.brand) as conn:
            r = conn.execute(text(f"SELECT {_COLS} FROM content_derived WHERE tenant_id = :t AND brand_id = :b AND content_id = :c AND derived_id = :i ORDER BY revision"
                                  " DESC LIMIT 1 FOR UPDATE"), {"t": it.tid, "b": it.brand, "c": it.cid, "i": uid(derived_id, "version")}).mappings().first()
            if r is None:
                raise ContentError(404, "NOT_FOUND", "this version was not found")
            if r["revision"] != revision:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed this version. Open it again.")
            if r["state"] != "draft":
                raise ContentError(409, "ALREADY_DECIDED", "Somebody decided this already.")
            if p.actor_id == r["made_by"] or self.key(conn, it.tid, p) == self._person(conn, it.tid, r["made_by"]):
                raise ContentError(409, "SECOND_PERSON", "Another person decides about it.")
            sha, src, _ = self._now(conn, it)
            if accept and r["piece_sha256"] != sha:
                raise ContentError(409, "CONTENT_CHANGED", OUTDATED)
            if accept and r["problems"]:
                raise ContentError(409, "NOT_FINISHED", "First correct what is listed.")
            request = self._request(conn, p, it, dict(r), src) if accept and r["kind"] == "short" else None
            conn.execute(text("UPDATE content_derived SET state = :s, decided_by = :by, decided_at = clock_timestamp(), decision_note = :n, request_id = :q WHERE"
                              " tenant_id = :t AND derived_id = :i AND revision = :r"),
                         {"s": "accepted" if accept else "rejected", "by": p.actor_id, "n": note.strip(), "q": request, "t": it.tid, "i": r["derived_id"], "r": revision})
            self.audit(conn, p, it.tid, it.brand, f"content.{r['kind']}_{'accepted' if accept else 'rejected'}", derived_id, {
                "content_id": it.cid, "revision": revision, "request_id": str(request) if request else None})
            return self._view(conn, p, it)

    @staticmethod
    def _request(conn: Connection, p: Principal, it: Piece, r: dict[str, Any], src: dict[str, Any]) -> uuid.UUID:
        """The ordinary request for the Short, in this transaction: an accepted plan without its request cannot exist."""
        import hashlib

        topic = str(src["title"])[:200]
        details = ("A Short from the long video. Use these parts in this order:\n\n" + "\n\n".join(f"{x['label']}: {x['text']}" for x in r["body"]["parts"]))[:4000]
        i, key = uuid.uuid4(), f"short-plan:{r['derived_id']}:{r['revision']}"
        conn.execute(text(
            "INSERT INTO client_content_requests (request_id, tenant_id, brand_id, topic, details, format, wanted_by, language, requested_by, requested_human,"
            " idempotency_key, request_sha256) VALUES (:r, :t, :b, :to, :d, 'shorts', NULL, :l, :by, true, :k, :h)"),
            {"r": i, "t": it.tid, "b": it.brand, "to": topic, "d": details, "l": r["language"], "by": p.actor_id[:200], "k": key,
             "h": hashlib.sha256(json.dumps([key, topic, details], ensure_ascii=False).encode()).hexdigest()})
        return i


__all__ = ["DerivedVersions", "accepted_translation", "check_translation", "lines_of", "numbers", "short_plan", "translated"]
