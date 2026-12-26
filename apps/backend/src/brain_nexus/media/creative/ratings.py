"""People rate finished pieces without seeing what the machine said (Mission 45; PROPOSED beyond RC4; sandbox, pre-T00).

The quality check measures; whether a piece looks professional only people can say. A person sees a finished piece without
its score and answers the same few questions every time; the first answer counts and is never changed. ``compare`` then
sets the answers beside the machine's score, per kind of piece, platform and language, and says where the machine passes
what people refuse. It proposes a pass mark once enough people have answered; it changes no rule: that a person does.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from typing import Any

QUESTIONS: dict[str, str] = {
    "start": "Does the first moment make you want to go on?",
    "clear": "Do you understand it at once?",
    "look": "Does it look like the work of a professional studio?",
    "fit": "Does it suit this brand and its subject?",
    "trust": "Would you believe this brand after it?",
}
PROMISE = ("kept", "partly", "broken", "none")  # does the piece give what its title and cover promise
ENOUGH = 10  # answers before a pass mark is proposed


class RatingError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def compare(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``rows``: format_key, platform, language, score (0-100 or None), passed, answers, publish, promise."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[(r["format_key"], r["platform"], r["language"])].append(r)
    out = []
    for (fmt, plat, lang), got in sorted(groups.items()):
        n = len(got)
        means = {q: round(sum(r["answers"][q] for r in got) / n, 2) for q in QUESTIONS}
        yes = [r for r in got if r["publish"]]
        out.append({"format_key": fmt, "platform": plat, "language": lang, "answers": n, "people": round(sum(means.values()) / len(means), 2),
                    "questions": means, "would_publish": round(len(yes) / n, 2), "promise_broken": sum(r["promise"] == "broken" for r in got),
                    "machine_passed_people_refused": sum(r["passed"] and not r["publish"] for r in got),
                    "machine_held_people_accepted": sum(not r["passed"] and r["publish"] for r in got),
                    "weakest": min(means, key=lambda q: (means[q], q)), "proposed_pass_mark": pass_mark(got)})
    return out


def pass_mark(rows: list[dict[str, Any]]) -> int | None:
    """The lowest machine score from which at least nine of ten pieces would be published; None without enough answers of
    both kinds, because one-sided answers say nothing about where the line runs."""
    known = [(float(r["score"]), bool(r["publish"])) for r in rows if r["score"] is not None]
    if len(known) < ENOUGH or len({p for _s, p in known}) < 2:
        return None
    for mark in sorted({s for s, _p in known}):
        above = [p for s, p in known if s >= mark]
        if len(above) >= 3 and sum(above) / len(above) >= 0.9:
            return int(-(-mark // 1))
    return None


_PIECE = ("q.report_id, q.brief_id, q.score, q.verdict, q.synthetic, b.format_key, b.platform, coalesce(b.brief->'audience'->>'language', 'en') AS language, "
          "b.brief->'units'->0->>'headline' AS headline")
_NEWEST = ("NOT EXISTS (SELECT 1 FROM creative_qc_reports n WHERE n.tenant_id = q.tenant_id AND n.brand_id = q.brand_id AND n.brief_id = q.brief_id "
           "AND (n.created_at, n.report_id) > (q.created_at, q.report_id))")
_JOIN = "creative_qc_reports q JOIN creative_briefs b ON b.tenant_id = q.tenant_id AND b.brand_id = q.brand_id AND b.brief_id = q.brief_id"


class Ratings:
    def __init__(self, db: Any):
        self.db = db

    def next(self, t: str, b: str, who: str) -> dict[str, Any]:
        """The oldest finished piece this person has not rated, and how many are left. Its score is not in the answer."""
        from sqlalchemy import text

        from brain_nexus.media.asset_roles import is_final

        todo = (f"q.tenant_id=:t AND q.brand_id=:b AND {_NEWEST} AND NOT EXISTS (SELECT 1 FROM creative_ratings r WHERE r.tenant_id = q.tenant_id "
                "AND r.brand_id = q.brand_id AND r.report_id = q.report_id AND r.rater = :w)")
        with self.db.scoped(t, b) as conn:
            left = int(conn.execute(text(f"SELECT count(*) FROM {_JOIN} WHERE {todo}"), {"t": t, "b": b, "w": who}).scalar() or 0)
            r = conn.execute(text(f"SELECT {_PIECE}, q.report->'production'->'assets' AS assets FROM {_JOIN} WHERE {todo} ORDER BY q.created_at, q.report_id LIMIT 1"),
                             {"t": t, "b": b, "w": who}).mappings().first()
        if r is None:
            return {"left": 0, "piece": None}
        raw = json.loads(r["assets"]) if isinstance(r["assets"], str) else r["assets"] or []
        assets = [a for a in raw if is_final(a.get("role")) and str(a.get("mime_type") or "").startswith(("image/", "video/"))]
        return {"left": left, "piece": {"report_id": r["report_id"], "format_key": r["format_key"], "platform": r["platform"], "language": r["language"],
                                        "headline": r["headline"] or "", "synthetic": r["synthetic"], "assets": assets[:40]}}

    def add(self, t: str, b: str, who: str, *, report_id: str, answers: dict[str, int], promise: str, publish: bool, note: str) -> None:
        from sqlalchemy import text
        from sqlalchemy.exc import IntegrityError

        if set(answers) != set(QUESTIONS) or not all(1 <= v <= 5 for v in answers.values()):
            raise RatingError("ANSWERS_NOT_COMPLETE", "every question has an answer from 1 to 5")
        if not publish and len(note) < 3:
            raise RatingError("REASON_MISSING", "say what has to change before it could be published")
        with self.db.scoped(t, b) as conn:
            if conn.execute(text("SELECT 1 FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND report_id=:r"), {"t": t, "b": b, "r": report_id}).first() is None:
                raise RatingError("NOT_FOUND", "this piece does not exist", 404)
        try:
            with self.db.scoped(t, b) as conn:
                conn.execute(text("INSERT INTO creative_ratings (rating_id, tenant_id, brand_id, report_id, rater, answers, promise, publish, note) VALUES "
                                  "(:i, :t, :b, :r, :w, CAST(:a AS jsonb), :p, :y, :n)"),
                             {"i": uuid.uuid4(), "t": t, "b": b, "r": report_id, "w": who[:200], "a": json.dumps(answers), "p": promise, "y": publish, "n": note})
        except IntegrityError:
            raise RatingError("ALREADY_RATED", "you have rated this piece already: the first answer counts", 409) from None

    def summary(self, t: str, b: str) -> dict[str, Any]:
        from sqlalchemy import text

        with self.db.scoped(t, b) as conn:
            rows = [dict(r) for r in conn.execute(text(
                f"SELECT {_PIECE}, r.answers, r.promise, r.publish, r.note, r.rater, r.created_at FROM creative_ratings r JOIN {_JOIN} "
                "ON q.tenant_id = r.tenant_id AND q.brand_id = r.brand_id AND q.report_id = r.report_id "
                "WHERE r.tenant_id=:t AND r.brand_id=:b ORDER BY r.created_at DESC LIMIT 2000"), {"t": t, "b": b}).mappings()]
        for r in rows:
            r["answers"] = json.loads(r["answers"]) if isinstance(r["answers"], str) else r["answers"]
            r["passed"] = r["verdict"] == "QC_PASSED_PENDING_HUMAN_REVIEW"
            r["score"] = None if r["score"] is None else float(r["score"])
        return {"groups": compare(rows), "notes": [{"report_id": r["report_id"], "headline": r["headline"] or "", "note": r["note"], "publish": r["publish"], "at": r["created_at"]}
                                                    for r in rows if r["note"]][:20], "answers": len(rows), "enough": ENOUGH}


__all__ = ["ENOUGH", "PROMISE", "QUESTIONS", "RatingError", "Ratings", "compare", "pass_mark"]
