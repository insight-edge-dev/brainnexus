"""What a piece of media is and whether it may be published (Mission 44, owner requirement of 2026-12-26; beyond RC4;
sandbox, pre-T00). Read-only.

Two answers for every file, piece, run and publication, always made here and only from stored records:

origin   ``TEST_FIXTURE``        a stand-in, a mock or a drawn fixture is in it, or it is recorded as synthetic
         ``REAL_AI_GENERATED``   every provider part comes from a real provider and carries its request (the receipt)
         ``OWN_RENDER``          made by this system alone from approved data, without an AI part
         ``UPLOADED``            a person of the client added it
         ``UNKNOWN``             the records do not say: never counted as real
release  ``APPROVED_FOR_PUBLICATION``  a person with an account of their own approved exactly this version, its words and
                                       these files, for publication
         ``NOT_APPROVED``              everything else, with the reason

A test fixture, a development test, a piece with draft wording and one of unknown origin can never be approved for
publication (``problem``): the approval route and the publish gate ask here. A sandbox approval stays what it is, a
rehearsal, and is named so.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.media import output_class

Origin = Literal["TEST_FIXTURE", "REAL_AI_GENERATED", "OWN_RENDER", "UPLOADED", "UNKNOWN"]
Release = Literal["NOT_APPROVED", "APPROVED_FOR_PUBLICATION"]
ORIGINS = ("TEST_FIXTURE", "UNKNOWN", "REAL_AI_GENERATED", "OWN_RENDER", "UPLOADED")  # the first that is true of a part
RELEASES = ("NOT_APPROVED", "APPROVED_FOR_PUBLICATION")
PUBLICATION_KIND = "HUMAN_PUBLICATION"  # approvals.approver_kind of an approval for publication
NAME_PREFIX = "TEST-FIXTURE_"           # the name of a downloaded test fixture starts with it
TEXT_ONLY = "text_only"                 # result.state of a run that was meant to make words and no file (Mission 45)

FIXTURE, TEST, DRAFT, UNKNOWN, WORDS = ("TEST_FIXTURE_NOT_PUBLISHABLE", "DEVELOPMENT_TEST_OUTPUT", "DRAFT_WORDING",
                                        "ORIGIN_NOT_RECORDED", "OTHER_WORDS")
WHY = {
    FIXTURE: "This is a test fixture: it contains a stand-in. It can never be approved for publication.",
    TEST: "Development test, not approved for publication: a real provider made it for an internal test client.",
    DRAFT: "It contains draft wording that no named person has approved.",
    UNKNOWN: "The records do not say how it was made.",
    WORDS: "The approval request is not about the words and files of the finished piece. Make the piece again.",
}
REHEARSED = "Approved in the rehearsal. This is not an approval for publication."
WAITING = "Nobody has approved this version for publication."
CHANGED = "The approval does not cover this file: it was added after the decision."


class MediaStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Origin
    release: Release
    reason: str | None           # why it is not approved for publication
    code: str | None             # the rule that forbids it, when one does
    rehearsed: bool              # approved in the rehearsal
    development_test: bool
    approved_by: str | None
    approved_at: str | None


_LINEAGE = """
WITH RECURSIVE up AS (
  SELECT a.sha256 AS root, a.sha256, a.source, a.synthetic, a.provenance, a.asset_role, 0 AS n FROM media_assets a
   WHERE a.tenant_id = :t AND a.brand_id = :b AND a.sha256 = ANY(:s)
  UNION
  SELECT up.root, p.sha256, p.source, p.synthetic, p.provenance, p.asset_role, up.n + 1 FROM up
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(up.provenance->'derived_from') = 'array'
                                                      THEN up.provenance->'derived_from' ELSE '[]'::jsonb END) d(ref)
    JOIN media_assets p ON p.tenant_id = :t AND p.brand_id = :b AND p.sha256 = d.ref
   WHERE up.n < 12
), lost AS (
  SELECT up.root, bool_or(d.ref ~ '^[0-9a-f]{64}$' AND NOT EXISTS (SELECT 1 FROM media_assets p WHERE p.tenant_id = :t
                          AND p.brand_id = :b AND p.sha256 = d.ref)) AS part_missing
    FROM up CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(up.provenance->'derived_from') = 'array'
                                                      THEN up.provenance->'derived_from' ELSE '[]'::jsonb END) d(ref)
   GROUP BY up.root
)
SELECT up.root,
       -- a layer that an earlier sandbox render also used may carry its flag; a render with a stand-in carries its own
       -- (the same bytes are stored once: a drawn text, chart or plain layer that names no provider is this system's own work,
       -- also when a test render made it first; a picture, a presenter or a voice never is)
       bool_or((source = 'synthetic' AND NOT (n > 0 AND coalesce(provenance->>'provider_id', '') = '' AND coalesce(asset_role, '') IN
                ('layer:chart', 'layer:surface', 'layer:background', 'layer:typography'))) OR (synthetic AND (n = 0 OR source NOT IN ('sandbox_rendered', 'synthetic')))
               OR coalesce(provenance->>'provider_id', '') ~ '^(mock|fixture)') AS fixture,
       bool_or(source = 'provider_generated') AS ai,
       bool_or(source = 'provider_generated' AND (coalesce(provenance->>'provider_id', '') = ''
               OR coalesce(provenance->>'request_id', '') = '')) AS no_receipt,
       bool_or(n = 0 AND source IN ('manual_upload', 'third_party')) AS own,
       coalesce((SELECT part_missing FROM lost WHERE lost.root = up.root), false) OR max(n) >= 12 AS part_missing
  FROM up GROUP BY up.root
"""

# the production runs that list a file, with their approval: the words and the files belong to one run
_RUNS = r"""
SELECT m.sha, e.execution_id, e.draft, ap.decision, ap.approver_kind,
       ap.approver_human, ap.approver_id, ap.asset_sha256 = e.words AS same_words,
       (ap.expires_at IS NULL OR ap.expires_at > now()) AS live,
       (SELECT max(s.created_at) FROM approval_signoffs s WHERE s.tenant_id = ap.tenant_id
          AND s.approval_id = ap.approval_id AND s.decision = 'approve' AND s.content_version = ap.content_version) AS at,
       (SELECT max(a.created_at) FROM media_assets a WHERE a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id
          AND a.sha256 = m.sha) AS stored
  FROM (SELECT x.tenant_id, x.brand_id, x.execution_id, x.created_at, x.result, x.result->'state'->'draft_wording' AS draft,
               x.result->'state'->>'payload_sha256' AS words, x.result->'state'->>'approval_id' AS approval
          FROM brain_executions x
         WHERE x.tenant_id = :t AND x.brand_id = :b AND x.objective->>'kind' = 'production_run_b9c'
           AND (CAST(:r AS text) IS NULL OR x.execution_id::text = :r)
        OFFSET 0) e  -- each large result is read once per run, not once per approval of the client
  CROSS JOIN LATERAL (SELECT jsonb_path_query(e.result, '$.stages[*].media[*].asset_sha256') #>> '{}' AS sha
                      UNION SELECT jsonb_path_query(e.result, '$.state.package.files[*].sha256') #>> '{}') m
  LEFT JOIN approvals ap ON ap.tenant_id = e.tenant_id AND ap.brand_id = e.brand_id AND ap.approval_id::text = e.approval
 WHERE m.sha = ANY(:s)
 ORDER BY e.created_at DESC
"""


def _origin(r: Mapping[str, Any]) -> Origin:
    if r["fixture"]:
        return "TEST_FIXTURE"
    if r["no_receipt"] or r["part_missing"]:
        return "UNKNOWN"
    return "REAL_AI_GENERATED" if r["ai"] else "UPLOADED" if r["own"] else "OWN_RENDER"


def barred(origin: str | None, *, development_test: bool = False, draft: bool = False) -> str | None:
    """The rule that forbids an approval for publication whatever a person decides; ``None``: a person may decide."""
    return (FIXTURE if origin == "TEST_FIXTURE" else TEST if development_test else DRAFT if draft
            else UNKNOWN if origin in (None, "UNKNOWN") else None)


def make(origin: Origin, *, development_test: bool = False, draft: bool = False, approval: Mapping[str, Any] | None = None
         ) -> dict[str, Any]:
    """The one derivation. ``approval``: decision, approver_kind, approver_human, approver_id, same_words, live, at,
    stored of the approval of exactly this version."""
    code = barred(origin, development_test=development_test, draft=draft)
    a = approval or {}
    go = a.get("decision") == "GO"
    person = go and a.get("approver_kind") == PUBLICATION_KIND and bool(a.get("approver_human"))
    at, stored = a.get("at"), a.get("stored")
    late = bool(isinstance(at, datetime) and isinstance(stored, datetime) and stored > at)
    ok = code is None and person and bool(a.get("same_words")) and bool(a.get("live")) and at is not None and not late
    reason = None if ok else WHY[code] if code else CHANGED if person and late else (
        "The approval no longer covers this version: its words changed or it expired." if person else
        REHEARSED if go else WAITING)
    return {"origin": origin, "release": "APPROVED_FOR_PUBLICATION" if ok else "NOT_APPROVED", "reason": reason, "code": code,
            "rehearsed": go and not ok, "development_test": development_test,
            "approved_by": a.get("approver_id") if ok else None, "approved_at": format_utc(at) if ok and at else None}


def of(conn: Any, tenant: str, brand: str, shas: Iterable[str | None], *, recorded: Mapping[str, bool] | None = None,
       run_id: str | None = None) -> dict[str, dict[str, Any]]:
    """``{sha256: status}`` for every file asked about. ``recorded``: what a run says about a file the library does not
    know (synthetic or not); such a file is a test fixture or of unknown origin, never real. ``conn`` is in the scope of
    the tenant and brand. ``run_id``: judge the approval of this version only."""
    want = sorted({s for s in shas if s})
    parts, runs = _facts(conn, tenant, brand, want, run_id)
    return {sha: _judge(sha, parts, runs.get(sha, []), recorded or {}) for sha in want}


def _facts(conn: Any, tenant: str, brand: str, want: list[str], run_id: str | None = None
           ) -> tuple[dict[str, dict[str, Any]], dict[str, list[Any]]]:
    if not want:
        return {}, {}
    known = {r["root"]: r for r in conn.execute(text(_LINEAGE), {"t": tenant, "b": brand, "s": want}).mappings()}
    test = any(r["ai"] and not r["fixture"] for r in known.values()) and output_class.is_test_client(conn, tenant)
    runs: dict[str, list[Any]] = {}
    for r in conn.execute(text(_RUNS), {"t": tenant, "b": brand, "s": want, "r": run_id}).mappings():
        runs.setdefault(r["sha"], []).append(r)
    return {k: {"origin": _origin(r), "development_test": bool(test and r["ai"])} for k, r in known.items()}, runs


def _judge(sha: str, parts: Mapping[str, dict[str, Any]], uses: list[Any], recorded: Mapping[str, bool]) -> dict[str, Any]:
    k = parts.get(sha) or {"origin": "TEST_FIXTURE" if recorded.get(sha) else "UNKNOWN", "development_test": False}
    options = [make(k["origin"], development_test=k["development_test"], draft=bool(u["draft"]), approval=u) for u in uses] or [
        make(k["origin"], development_test=k["development_test"])]
    # a file of several versions: the approval of any of them covers it, a rehearsal is named, else the newest speaks
    return next((o for o in options if o["release"] == "APPROVED_FOR_PUBLICATION"), None) or next(
        (o for o in options if o["rehearsed"]), options[0])


def of_versions(conn: Any, tenant: str, brand: str, versions: list[tuple[str | None, Mapping[str, bool]]]
                ) -> list[dict[str, dict[str, Any]]]:
    """``of`` for several versions at once, each with its run and its files (sha256: recorded as synthetic). A file that
    two versions share is judged by the approval of the version it is shown in."""
    recorded: dict[str, bool] = {}
    for _run, files in versions:
        for sha, syn in files.items():
            recorded[sha] = recorded.get(sha, False) or bool(syn)
    parts, runs = _facts(conn, tenant, brand, sorted(recorded))
    return [{sha: _judge(sha, parts, [r for r in runs.get(sha, []) if str(r["execution_id"]) == run], recorded)
             for sha in files} for run, files in versions]


def overall(found: Iterable[Mapping[str, Any] | None]) -> dict[str, Any] | None:
    """One status for several files: the strictest origin that is true of any part; approved only when every file is."""
    have = [f for f in found if f]
    if not have:
        return None
    origin = next(o for o in ORIGINS if any(f["origin"] == o for f in have))
    worst = [f for f in have if f["release"] == "NOT_APPROVED"]
    first = next((f for f in worst if f["origin"] == origin), None) or (worst or have)[0]
    if not worst:
        first = max(have, key=lambda f: f["approved_at"] or "")
    return {**first, "origin": origin, "development_test": any(f["development_test"] for f in have),
            "rehearsed": any(f["rehearsed"] for f in have)}


def _of_words(conn: Any, tenant: str, brand: str, approval_id: Any) -> dict[str, Any] | None:
    """A piece that is words only. The run says so itself and its words were written by a real provider; a run that has no
    file for any other reason stays without a status and so without a publication."""
    r = conn.execute(text(
        "SELECT e.result->'state'->'draft_wording' AS draft, ap.decision, ap.approver_kind, ap.approver_human, ap.approver_id,"
        " ap.asset_sha256 = e.result->'state'->>'payload_sha256' AS same_words, NULL AS stored,"
        " (ap.expires_at IS NULL OR ap.expires_at > now()) AS live, (SELECT max(s.created_at) FROM approval_signoffs s WHERE"
        "  s.tenant_id = ap.tenant_id AND s.approval_id = ap.approval_id AND s.decision = 'approve'"
        "  AND s.content_version = ap.content_version) AS at"
        " FROM brain_executions e JOIN approvals ap ON ap.tenant_id = e.tenant_id AND ap.brand_id = e.brand_id"
        "  AND ap.approval_id::text = e.result->'state'->>'approval_id'"
        " WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c'"
        " AND ap.approval_id::text = :a AND e.result->'state'->>:x = 'true' AND NOT jsonb_path_exists(e.result,"
        " '$.stages[*].media[*].asset_sha256') AND jsonb_path_exists(e.result, '$.stages[*] ? (@.key =="
        " \"script_generation\").provenance ? (@.kind == \"real\")') ORDER BY e.created_at DESC LIMIT 1"),
        {"t": tenant, "b": brand, "a": str(approval_id), "x": TEXT_ONLY}).mappings().first()
    return None if r is None else make("REAL_AI_GENERATED", development_test=output_class.is_test_client(conn, tenant),
                                       draft=bool(r["draft"]), approval=r)


def of_approval(conn: Any, tenant: str, brand: str | None, approval_id: Any) -> dict[str, Any] | None:
    """The status of the version an approval is about: all files of its production run. ``None``: it has no files. A run
    that recorded itself as a test fixture (its design's ``media_origin``) is one whatever its files say; its word that it
    is real never outweighs them."""
    if brand is None or approval_id is None:
        return None
    from brain_nexus.core import native_versions

    if (native := native_versions.status(conn, tenant, brand, approval_id)) is not None:  # Mission 45: a version for another platform
        return native
    r = conn.execute(text(
        "SELECT execution_id, result->'state'->'draft_wording' AS draft, (SELECT jsonb_object_agg(sha, syn) FROM ("
        " SELECT x->>'asset_sha256' AS sha, bool_or(coalesce(x->>'synthetic', 'true') = 'true') AS syn"
        "  FROM jsonb_path_query(result, '$.stages[*].media[*]') x WHERE x->>'asset_sha256' IS NOT NULL GROUP BY 1) y)"
        " AS files, jsonb_path_exists(result, '$.stages[*].evidence.design.media_origin ? (@ == \"TEST_FIXTURE\")') AS stand_in"
        " FROM brain_executions WHERE tenant_id = :t AND brand_id = :b AND objective->>'kind' ="
        " 'production_run_b9c' AND result->'state'->>'approval_id' = :a ORDER BY created_at DESC LIMIT 1"),
        {"t": tenant, "b": brand, "a": str(approval_id)}).mappings().first()
    if r is None or not r["files"]:
        return _of_words(conn, tenant, brand, approval_id)
    found = overall(of(conn, tenant, brand, r["files"], recorded=r["files"], run_id=str(r["execution_id"])).values())
    return {**found, **make("TEST_FIXTURE"), "rehearsed": found["rehearsed"]} if found and r["stand_in"] else found


def of_entries(conn: Any, tenant: str, brand: str, entry_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """``{entry_id: status}`` of the newest production run of each calendar entry; an entry without files is left out."""
    want = sorted({str(e) for e in entry_ids if e})
    rows = conn.execute(text(
        "SELECT DISTINCT ON (e.result->'state'->'entry'->>'entry_id') e.result->'state'->'entry'->>'entry_id' AS entry,"
        " e.execution_id, (SELECT jsonb_object_agg(sha, syn) FROM (SELECT x->>'asset_sha256' AS sha,"
        " bool_or(coalesce(x->>'synthetic', 'true') = 'true') AS syn FROM jsonb_path_query(e.result, '$.stages[*].media[*]') x"
        " WHERE x->>'asset_sha256' IS NOT NULL GROUP BY 1) y) AS files FROM brain_executions e"
        " WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c'"
        " AND e.result->'state'->'entry'->>'entry_id' = ANY(:e)"
        " ORDER BY e.result->'state'->'entry'->>'entry_id', e.created_at DESC"),
        {"t": tenant, "b": brand, "e": want}).mappings().all() if want else []
    have = [r for r in rows if r["files"]]
    found = of_versions(conn, tenant, brand, [(str(r["execution_id"]), r["files"]) for r in have])
    return {r["entry"]: s for r, f in zip(have, found, strict=True) if (s := overall(f.values())) is not None}


def problem(conn: Any, tenant: str, brand: str | None, approval_id: Any) -> tuple[str, str] | None:
    """Why this piece can never be approved for publication as it is; ``None``: a person may decide."""
    s = of_approval(conn, tenant, brand, approval_id)
    code = UNKNOWN if s is None else s["code"]
    if code is None and (r := conn.execute(text(
            "SELECT e.result #>> '{state,script,sha256}' AS words, a.asset_sha256 AS approved, jsonb_path_query_first(e.result,"
            " '$.stages[*].evidence.design.main_sha256') AS files FROM brain_executions e JOIN approvals a ON a.tenant_id ="
            " e.tenant_id AND a.approval_id::text = e.result->'state'->>'approval_id' WHERE e.tenant_id = :t AND e.brand_id = :b"
            " AND e.objective->>'kind' = 'production_run_b9c' AND a.approval_id::text = :a AND e.result #>> '{state,script}'"
            " IS NOT NULL ORDER BY e.created_at DESC LIMIT 1"), {"t": tenant, "b": brand, "a": str(approval_id)}
            ).mappings().first()) is not None:
        from brain_nexus.agents.central_brain.production_script import piece_sha

        if r["approved"] != piece_sha(str(r["words"]), [str(x) for x in r["files"] or []]):
            code = WORDS  # a request made before D-08 names the sample words of the simulated draft
    return (code, WHY[code]) if code else None


def instead_of_approval(conn: Any, status: Mapping[str, Any] | None, approval_id: Any, sha: str) -> bool:
    """Mission 47: nothing but the decision of a person is missing, and a standing authorization takes its place (``publishing.routine``)."""
    from brain_nexus.publishing import routine

    return status is not None and status["code"] is None and routine.covered(conn, approval_id, sha)


def publication_refusal(conn: Any, tenant: str, brand: str | None, sha: str, approval_id: Any) -> str | None:
    """The publish gate's question for a real publication: only an approved version, and only its own words or files."""
    s = of_approval(conn, tenant, brand, approval_id)
    if s is None or s["release"] != "APPROVED_FOR_PUBLICATION":
        if instead_of_approval(conn, s, approval_id, sha):
            return None
        return (s or {}).get("code") or "NOT_APPROVED_FOR_PUBLICATION"
    own = conn.execute(text("SELECT asset_sha256 = :s FROM approvals WHERE approval_id = CAST(:a AS uuid)"),
                       {"s": sha, "a": str(approval_id)}).scalar()
    if own:
        return None
    f = of(conn, tenant, str(brand), [sha])[sha]
    return None if f["release"] == "APPROVED_FOR_PUBLICATION" else f["code"] or "NOT_APPROVED_FOR_PUBLICATION"


def file_name(name: str, status: Mapping[str, Any] | None, *, synthetic: bool = False) -> str:
    """The name of a downloaded file says when it is a test fixture."""
    fixture = synthetic or (status or {}).get("origin") == "TEST_FIXTURE"
    return NAME_PREFIX + name if fixture and not name.startswith(NAME_PREFIX) else name


__all__ = ["MediaStatus", "NAME_PREFIX", "ORIGINS", "Origin", "PUBLICATION_KIND", "RELEASES", "Release", "TEXT_ONLY", "WHY", "barred",
           "file_name", "instead_of_approval", "make", "of", "of_approval", "of_entries", "of_versions", "overall", "problem", "publication_refusal"]
