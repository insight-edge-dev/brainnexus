"""Quality calibration (Mission 45, T12): what people think of the pieces, against a rubric, and the limits a person sets.

* A **rubric** says for one kind of content what is looked at, on a scale from 1 to 5. ``PROPOSED`` holds a proposal; nothing applies
  until a person adopts it (changed or not). Every change is a new version, and a rating always names the version it used.
* Ratings are **blind**: who rates sees the piece, never the automatic scores, who made it or what others gave. Those appear after the
  own rating. Nobody rates a piece they asked for. Only a person signed in with an own account can rate, once per piece.
* **Agreement** says how far the raters are apart. It is shown next to every average.
* A **limit** (per kind of content, platform and language) is set by a named person and applies to the check "Words and quality" of the
  passport. Without one the check says that no limit is set. This system never proposes or changes a limit.
"""

from __future__ import annotations

import json
import uuid
from itertools import combinations
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope, why_not_property
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import FORMAT_LABELS, LANGUAGES, PIECE_PLATFORM, ContentError
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.piece_store import TEAM, PieceStore

SCALE = (1, 5)
_COMMON = [
    ("promise", "Keeps its promise", "Does the piece answer what the title and the first line promise?", "Another subject than the title", "Exactly what the title says"),
    ("clear", "Easy to follow", "Would somebody new to the subject understand it at once?", "Confusing or full of special words", "Clear in one pass"),
    ("useful", "Worth the time", "Does the audience learn or can do something afterwards?", "Nothing new", "One clear thing to take away"),
    ("own_voice", "Sounds like the brand", "Do the words sound like this brand and not like a template?", "Could be from anybody", "Clearly this brand")]
_SEEN = [("look", "Looks professional", "Is the picture clean, readable and made for this subject?", "Generic or hard to read", "I would post it as it is")]
_HEARD = [("opening", "The first seconds hold", "Would you keep watching after the first three seconds?", "I would swipe away", "I want to see the rest"),
          ("sound", "Voice and rhythm", "Do voice, picture and captions fit together?", "Out of step or monotone", "Natural and in step")]
PROPOSED: dict[str, list[tuple[str, str, str, str, str]]] = {
    "shorts": [*_HEARD[:1], *_COMMON, *_SEEN, *_HEARD[1:]], "longform": [*_HEARD[:1], *_COMMON, *_SEEN, *_HEARD[1:]],
    "whatsapp": [*_COMMON, *_SEEN], "static": [*_COMMON, *_SEEN], "carousel": [*_COMMON, *_SEEN], "article": _COMMON}
NOT_PERSONAL = "Only a person signed in with an own account can do this."


def proposed(content_type: str) -> list[dict[str, str]]:
    return [dict(zip(("key", "label", "question", "low", "high"), c, strict=True)) for c in PROPOSED.get(content_type, _COMMON)]


# ---- figures (pure) ---------------------------------------------------------------------------------------------------------
def summary(ratings: list[dict[str, Any]], criteria: list[str]) -> dict[str, Any]:
    """Average per criterion and how far the raters are apart. No number is made up: without ratings everything is ``None``."""
    n = len(ratings)
    means = {c: round(sum(r["scores"][c] for r in ratings) / n, 2) if n else None for c in criteria}
    pairs = [abs(a["scores"][c] - b["scores"][c]) for a, b in combinations(ratings, 2) for c in criteria]
    return {"raters": n, "means": means, "use_it": sum(bool(r["use_it"]) for r in ratings) if n else None,
            "promise_kept": sum(bool(r["promise_kept"]) for r in ratings) if n else None,
            "agreement": None if not pairs else {"within_one_point": round(sum(d <= 1 for d in pairs) / len(pairs), 2),
                                                 "average_distance": round(sum(pairs) / len(pairs), 2), "compared": len(pairs)}}


# ---- records on an open connection ----------------------------------------------------------------------------------------------
def rubric(conn: Connection, tenant: str, brand: str, content_type: str, rubric_id: Any = None) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT rubric_id, content_type, version, criteria, created_by, created_at FROM quality_rubrics WHERE tenant_id = :t AND brand_id ="
        " :b AND content_type = :c AND (CAST(:i AS uuid) IS NULL OR rubric_id = :i) ORDER BY version DESC LIMIT 1"),
        {"t": tenant, "b": brand, "c": content_type, "i": rubric_id}).mappings().first()
    return {**row(r), "rubric_id": str(r["rubric_id"]), "criteria": r["criteria"]} if r else None


def threshold(conn: Connection, tenant: str, brand: str, content_type: str, platform: str, language: str) -> dict[str, Any] | None:
    """The limit that applies now; ``None``: nobody set one, or it was lifted."""
    r = conn.execute(text(
        "SELECT threshold_id, rubric_id, min_scores, min_raters, version, reason, set_by_name, created_at FROM quality_thresholds WHERE"
        " tenant_id = :t AND brand_id = :b AND content_type = :c AND platform = :p AND language = :l ORDER BY version DESC LIMIT 1"),
        {"t": tenant, "b": brand, "c": content_type, "p": platform, "l": language}).mappings().first()
    return dict(r) if r and r["rubric_id"] is not None else None


def ratings(conn: Connection, tenant: str, brand: str, piece: str, rubric_id: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT rating_id, scores, promise_kept, use_it, note, rater_id, rater_key, created_at FROM quality_ratings WHERE tenant_id = :t AND"
        " brand_id = :b AND piece_sha256 = :s AND rubric_id = :r ORDER BY created_at"),
        {"t": tenant, "b": brand, "s": piece, "r": rubric_id}).mappings()]


def judge(conn: Connection, tenant: str, brand: str, content_id: str, *, content_type: str, platform: str, language: str, piece: str
          ) -> dict[str, Any]:
    """What the limit says about this piece, for the passport."""
    th = threshold(conn, tenant, brand, content_type, platform, language)
    name = f"{FORMAT_LABELS.get(content_type, content_type)}, {LANGUAGES.get(language, language)}"
    if th is None:
        return {"state": "pass", "reasons": [f"Nobody has set a quality limit for {name}, so only the words were checked."]}
    ru = rubric(conn, tenant, brand, content_type, th["rubric_id"])
    assert ru is not None  # the foreign key keeps it
    got = ratings(conn, tenant, brand, piece, th["rubric_id"])
    if len(got) < th["min_raters"]:
        return {"state": "fail", "reasons": [f"{len(got)} of {th['min_raters']} needed ratings are there."]}
    means = summary(got, [c["key"] for c in ru["criteria"]])["means"]
    low = [f"{c['label']}: {means[c['key']]:g} of at least {th['min_scores'][c['key']]:g}." for c in ru["criteria"]
           if c["key"] in th["min_scores"] and means[c["key"]] < th["min_scores"][c["key"]]]
    return {"state": "fail" if low else "pass", "reasons": low or [f"{len(got)} people rated it above the limit {th['set_by_name']} set."]}


# ---- what people do ----------------------------------------------------------------------------------------------------------------
class Calibration(PieceStore):
    def _person(self, conn: Connection, tid: str, p: Principal) -> str:
        """The key of the human behind the account. A token or a workload has none: nobody's rating is simulated."""
        key = self.key(conn, tid, p) or ""
        if not p.human or not key.startswith("user:"):
            raise ContentError(403, "SIGNED_IN_PERSON_REQUIRED", NOT_PERSONAL)
        return key

    def view(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self.brand(p, brand_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            return self._view(conn, p, tid, brand)

    def _pieces(self, conn: Connection, tid: str, brand: str) -> list[dict[str, Any]]:
        """The newest version of the finished pieces of the brand."""
        from brain_nexus.core import content_passport as CP

        out: dict[str, dict[str, Any]] = {}
        for r in conn.execute(text(
                CP._RUN.replace("objective, result", "objective, result, actor_id, created_at") + " AND brand_id = :b AND NOT (objective ? 'test') AND"
                " result->'state'->>'approval_id' IS NOT NULL ORDER BY created_at DESC LIMIT 100"), {"t": tid, "b": brand}).mappings():
            cid = CP.content_id_of(conn, tid, dict(r))
            if cid not in out:
                fmt = str((r["objective"] or {}).get("pipeline") or "piece")
                out[cid] = {"content_id": cid, "content_type": fmt, "platform": PIECE_PLATFORM.get(fmt, "unknown"), "by": r["actor_id"], "made_at": format_utc(r["created_at"]),
                            "property_id": r["property_id"],
                            **CP.judged(dict(r))}
        return [x for x in out.values() if x["files"] or x["text"]]

    def _view(self, conn: Connection, p: Principal, tid: str, brand: str) -> dict[str, Any]:
        pieces = self._pieces(conn, tid, brand)
        me = self.key(conn, tid, p) or ""
        why = self.may(p, TEAM) or (None if me.startswith("user:") else NOT_PERSONAL)
        types = sorted({x["content_type"] for x in pieces} | {str(c) for c in conn.execute(text(
            "SELECT DISTINCT content_type FROM quality_rubrics WHERE tenant_id = :t AND brand_id = :b"), {"t": tid, "b": brand}).scalars()})
        rubrics = {t: rubric(conn, tid, brand, t) for t in types}
        to_rate, results = [], []
        for x in pieces:
            ru = rubrics[x["content_type"]]
            if ru is None:
                continue
            got = ratings(conn, tid, brand, x["key"], ru["rubric_id"])
            mine = any(r["rater_key"] == me for r in got)
            own = me and me == self.key_of(conn, tid, x["by"]) or x["by"] == p.actor_id
            if why is None and not mine and not own and why_not_property(p, x["property_id"]) is None:
                to_rate.append({"content_id": x["content_id"], "content_type": x["content_type"], "title": x["title"] or "Untitled",
                                "text": x["text"], "files": x["files"], "practice": not x["real"], "piece_sha256": x["key"]})
            elif got:
                results.append({"content_id": x["content_id"], "content_type": x["content_type"], "title": x["title"] or "Untitled",
                                "practice": not x["real"], **summary(got, [c["key"] for c in ru["criteria"]]),
                                "notes": [r["note"] for r in got if r["note"]][:20]})
        examples = [{**row(r), "example_id": str(r["example_id"])} for r in conn.execute(text(
            "SELECT example_id, content_type, content_id, label, why, labelled_by, created_at FROM quality_examples WHERE tenant_id = :t AND"
            " brand_id = :b ORDER BY created_at DESC LIMIT 100"), {"t": tid, "b": brand}).mappings()]
        name = {x["content_id"]: x["title"] for x in pieces}
        limits = []
        for r in conn.execute(text(
                "SELECT DISTINCT content_type, platform, language FROM quality_thresholds WHERE tenant_id = :t AND brand_id = :b"),
                {"t": tid, "b": brand}).mappings().all():
            if th := threshold(conn, tid, brand, r["content_type"], r["platform"], r["language"]):
                limits.append({**dict(r), "min_scores": th["min_scores"], "min_raters": th["min_raters"], "reason": th["reason"],
                               "set_by_name": th["set_by_name"], "set_at": row(th)["created_at"], "version": th["version"]})
        manage = self.may(p, frozenset({"tenant_admin", "brand_editor"})) or (None if me.startswith("user:") else NOT_PERSONAL) or (
            None if property_in_scope(p, None) else WHOLE_BRAND)
        return {"brand_id": brand, "types": [{"content_type": t, "label": FORMAT_LABELS.get(t, t), "platform": PIECE_PLATFORM.get(t, "unknown"),
                                              "rubric": rubrics[t], "proposal": proposed(t)} for t in types],
                "to_rate": to_rate[:50], "results": results[:50], "examples": [{**e, "title": name.get(e["content_id"]) or "A piece"} for e in examples],
                "limits": limits, "pieces": [{"content_id": x["content_id"], "title": x["title"] or "Untitled", "content_type": x["content_type"],
                                                 "made_at": x["made_at"]} for x in pieces if why_not_property(p, x["property_id"]) is None],
                "languages": [{"key": k, "label": v} for k, v in LANGUAGES.items()],
                "can_rate": why is None, "why_not_rate": why, "can_manage": manage is None, "why_not_manage": manage}

    def key_of(self, conn: Connection, tid: str, actor: str | None) -> str | None:
        from brain_nexus.core.approval_decision import human_key

        return human_key(conn, tid, actor) if actor else None

    def _manage(self, p: Principal) -> None:
        self.require(p, frozenset({"tenant_admin", "brand_editor"}))
        if not property_in_scope(p, None):
            raise ContentError(403, "SCOPE_DENIED", WHOLE_BRAND)

    def adopt(self, p: Principal, brand_id: str, content_type: str, criteria: list[dict[str, str]]) -> dict[str, Any]:
        self._manage(p)
        tid, brand = self.brand(p, brand_id)
        if content_type not in FORMAT_LABELS:
            raise ContentError(422, "VALIDATION_FAILED", "Unknown kind of content.")
        keys = [c["key"] for c in criteria]
        if len(set(keys)) != len(keys):
            raise ContentError(422, "VALIDATION_FAILED", "Each point of the rubric needs its own name.")
        with self.db.scoped(tid, brand) as conn:
            self._person(conn, tid, p)
            old = rubric(conn, tid, brand, content_type)
            if old and old["criteria"] == criteria:
                raise ContentError(409, "NOTHING_CHANGED", "This rubric applies already.")
            try:
                conn.execute(text("INSERT INTO quality_rubrics (rubric_id, tenant_id, brand_id, content_type, version, criteria, created_by) VALUES"
                                  " (:i, :t, :b, :c, :v, CAST(:cr AS jsonb), :by)"),
                             {"i": uuid.uuid4(), "t": tid, "b": brand, "c": content_type, "v": (old["version"] if old else 0) + 1,
                              "cr": json.dumps(criteria, ensure_ascii=False), "by": p.actor_id})
            except IntegrityError:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed the rubric. Open the page again.") from None
            self.audit(conn, p, tid, brand, "quality.rubric_adopted", brand, {"content_type": content_type, "criteria": keys})
            return self._view(conn, p, tid, brand)

    def _piece(self, conn: Connection, p: Principal, tid: str, brand: str, content_id: str) -> dict[str, Any]:
        x = next((x for x in self._pieces(conn, tid, brand) if x["content_id"] == content_id), None)
        if x is None:
            raise ContentError(404, "NOT_FOUND", "this piece is not in the list")
        if (no := why_not_property(p, x["property_id"])) is not None:  # Mission 46: judged by people of its property
            raise ContentError(403, "SCOPE_DENIED", no)
        return x

    def rate(self, p: Principal, brand_id: str, content_id: str, piece_sha256: str, scores: dict[str, int], *, promise_kept: bool, use_it: bool,
             note: str | None) -> dict[str, Any]:
        self.require(p, TEAM)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            me = self._person(conn, tid, p)
            x = self._piece(conn, p, tid, brand, content_id)
            ru = rubric(conn, tid, brand, x["content_type"])
            if ru is None:
                raise ContentError(409, "NO_RUBRIC", "Nobody has adopted a rubric for this kind of content.")
            if x["key"] != piece_sha256:
                raise ContentError(409, "CONTENT_CHANGED", "The piece changed since you opened it. Look at it again.")
            if x["by"] == p.actor_id or self.key_of(conn, tid, x["by"]) == me:
                raise ContentError(409, "OWN_PIECE", "You asked for this piece, so somebody else rates it.")
            if set(scores) != {c["key"] for c in ru["criteria"]} or any(not SCALE[0] <= v <= SCALE[1] for v in scores.values()):
                raise ContentError(422, "SCORES_MISSING", "Give every point of the rubric a number from 1 to 5.")
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO quality_ratings (rating_id, tenant_id, brand_id, content_id, content_type, platform, language, piece_sha256,"
                        " rubric_id, scores, promise_kept, use_it, note, rater_id, rater_key) VALUES (:i, :t, :b, :c, :ct, :p, :l, :s, :r,"
                        " CAST(:sc AS jsonb), :pk, :u, :n, :by, :k)"),
                        {"i": uuid.uuid4(), "t": tid, "b": brand, "c": content_id, "ct": x["content_type"], "p": x["platform"], "l": x["language"][:2],
                         "s": x["key"], "r": uuid.UUID(ru["rubric_id"]), "sc": json.dumps(scores), "pk": promise_kept, "u": use_it,
                         "n": (note or "").strip() or None, "by": p.actor_id, "k": me})
            except IntegrityError:
                raise ContentError(409, "ALREADY_RATED", "You have rated this piece already.") from None
            self.audit(conn, p, tid, brand, "quality.rated", content_id, {"rubric_id": ru["rubric_id"], "piece_sha256": x["key"]})
            return self._view(conn, p, tid, brand)

    def example(self, p: Principal, brand_id: str, content_id: str, label: str, why: str) -> dict[str, Any]:
        self.require(p, TEAM)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            me = self._person(conn, tid, p)
            x = self._piece(conn, p, tid, brand, content_id)
            conn.execute(text("INSERT INTO quality_examples (example_id, tenant_id, brand_id, content_type, content_id, piece_sha256, label, why,"
                              " labelled_by, labelled_key) VALUES (:i, :t, :b, :ct, :c, :s, :l, :w, :by, :k)"),
                         {"i": uuid.uuid4(), "t": tid, "b": brand, "ct": x["content_type"], "c": content_id, "s": x["key"], "l": label,
                          "w": why.strip(), "by": p.actor_id, "k": me})
            self.audit(conn, p, tid, brand, "quality.example", content_id, {"label": label})
            return self._view(conn, p, tid, brand)

    def limit(self, p: Principal, brand_id: str, content_type: str, platform: str, language: str, *, min_scores: dict[str, float] | None,
              min_raters: int | None, reason: str, name: str) -> dict[str, Any]:
        """Set a limit, or lift it (``min_scores`` is ``None``). It applies to every later look at a passport."""
        self._manage(p)
        tid, brand = self.brand(p, brand_id)
        if platform != PIECE_PLATFORM.get(content_type) or language not in LANGUAGES:
            raise ContentError(422, "VALIDATION_FAILED", "This kind of content does not exist for this platform or language.")
        with self.db.scoped(tid, brand) as conn:
            me = self._person(conn, tid, p)
            ru = rubric(conn, tid, brand, content_type)
            if min_scores is not None:
                if ru is None:
                    raise ContentError(409, "NO_RUBRIC", "Adopt a rubric for this kind of content first.")
                if not min_scores or set(min_scores) - {c["key"] for c in ru["criteria"]} or not min_raters or any(
                        not SCALE[0] <= v <= SCALE[1] for v in min_scores.values()):
                    raise ContentError(422, "VALIDATION_FAILED", "Name at least one point of the rubric with a limit from 1 to 5, and how many people must rate.")
            now = conn.execute(text("SELECT coalesce(max(version), 0) FROM quality_thresholds WHERE tenant_id = :t AND brand_id = :b AND content_type ="
                                    " :c AND platform = :p AND language = :l"),
                               {"t": tid, "b": brand, "c": content_type, "p": platform, "l": language}).scalar_one()
            if min_scores is None and threshold(conn, tid, brand, content_type, platform, language) is None:
                raise ContentError(409, "NO_LIMIT", "There is no limit to lift.")
            try:
                conn.execute(text(
                    "INSERT INTO quality_thresholds (threshold_id, tenant_id, brand_id, content_type, platform, language, version, rubric_id, min_scores,"
                    " min_raters, reason, set_by, set_by_key, set_by_name) VALUES (:i, :t, :b, :c, :p, :l, :v, :r, CAST(:m AS jsonb), :n, :w, :by, :k, :nm)"),
                    {"i": uuid.uuid4(), "t": tid, "b": brand, "c": content_type, "p": platform, "l": language, "v": now + 1,
                     "r": uuid.UUID(ru["rubric_id"]) if ru and min_scores is not None else None, "m": json.dumps(min_scores) if min_scores is not None else None,
                     "n": min_raters if min_scores is not None else None, "w": reason.strip(), "by": p.actor_id, "k": me, "nm": name.strip()})
            except IntegrityError:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed the limit. Open the page again.") from None
            self.audit(conn, p, tid, brand, "quality.limit_set" if min_scores is not None else "quality.limit_lifted", brand,
                       {"content_type": content_type, "platform": platform, "language": language, "min_scores": min_scores, "min_raters": min_raters})
            return self._view(conn, p, tid, brand)


__all__ = ["Calibration", "PROPOSED", "judge", "proposed", "summary", "threshold"]
