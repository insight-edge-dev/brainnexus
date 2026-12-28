"""What an approval is about (Mission 44, beyond RC4; sandbox, pre-T00). Read-only.

``content``       a content item: the production run that waits for this approval names it; or its version for another platform (Mission 45)
``draft``         words or a package of a content workflow that is not a content item (Content Studio, earlier drafts)
``working_step``  anything else the Central Brain put before a person: a source import, an onboarding record, a report

The stored reference of the approval stays what it is; this adds the title a person knows, a picture and the way there.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import text

from brain_nexus.core.redaction import redact

CONTENT_WORKFLOWS = frozenset({"W06", "W07", "W08", "W09", "W10", "W11", "W12"})
_REF = re.compile(r"^(brain|task|sandbox):(?:content:)?(?:([0-9a-f]{8}-[0-9a-f-]{27})(?::|$))?(.*)$", re.S)
_RUNS = """
SELECT r.result->'state'->>'approval_id' AS approval_id, r.execution_id, r.brand_id,
       coalesce(nullif(r.result->'state'->>'title', ''), r.result->'state'->>'selected_topic', r.objective->>'topic') AS title,
       coalesce('ar-' || root.run_id::text,
                CASE WHEN r.idempotency_key LIKE :prefix || '%' THEN NULL ELSE 'pr-' || r.execution_id::text END) AS content_id
  FROM brain_executions r
  LEFT JOIN automation_runs own ON own.tenant_id = :t AND r.idempotency_key = :prefix || own.run_id::text
  LEFT JOIN automation_runs root ON root.tenant_id = :t
       AND root.idempotency_key = split_part(split_part(own.idempotency_key, ':retry:', 1), ':auto:', 1)
 WHERE r.tenant_id = :t AND r.objective->>'kind' = 'production_run_b9c' AND r.result->'state'->>'approval_id' = ANY(:a)
 ORDER BY r.created_at, own.run_id IS NOT NULL, r.execution_id"""  # the last one names it: of two alike, the automation's


def content_ids(conn: Any, tenant: str, approval_ids: list[str]) -> dict[str, str]:
    """The piece each approval is about, by the name its page has. An approval about something else is left out."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    rows = conn.execute(text(_RUNS), {"t": tenant, "a": approval_ids, "prefix": AUTOMATION_PREFIX}).mappings() if approval_ids else []
    return {r["approval_id"]: r["content_id"] for r in rows if r["content_id"]}


def _report(view: dict[str, Any]) -> str:
    """The report of the cockpit is stored as data: the same figures as sentences, for the person who decides about it."""
    out = [f"The figures of the last {view.get('window_days') or 'unknown number of'} days, as of {view.get('as_of') or 'an unknown time'}."]
    for m in view.get("measures") or []:
        known = m.get("value") is not None
        out.append(f"- {m.get('label') or m.get('measure_id')}: " + (f"{m['value']} {m.get('unit') or ''}".strip() if known
                                                                     else f"not known ({m.get('missing_reason') or 'no reason recorded'})"))
    if view.get("excluded"):
        out.append("Left out: " + ", ".join(str(x) for x in view["excluded"]) + ".")
    return "\n".join([*out, "Approve: the people of the client see exactly these figures. Reject: they do not see them. Nothing is sent."])


def _words(words: str, workflow: str | None) -> str:
    """The stored text a decision is bound to (its hash is the one of the approval), without private data. Every working step writes what
    was found and what an approval does. A usage record of before Mission 46 also names what a supplier costs: those lines stay out."""
    if workflow == "W29":
        words = "\n".join(x for x in words.split("\n") if " INR" not in x)
    if workflow == "W19":
        try:
            view = json.loads(words)
        except ValueError:
            view = None
        words = _report(view) if isinstance(view, dict) else words
    return redact(words)


def _short(words: str, limit: int = 4000) -> str:
    """For the list. The end always stays: there a working step says what an approval does. The page of the decision has all of it."""
    return words if len(words) <= limit else (words[:limit - 700].rstrip() + "\n… (shortened here; the page of the decision has the whole text)\n"
                                              + words[-600:].lstrip())


def _plain(subject: str) -> tuple[str, str]:
    m = _REF.match(subject or "")
    kind, rest = (m.group(1), m.group(3)) if m else ("", subject or "")
    return kind, redact(rest.strip(": ").replace("_", " ") if m else rest)[:200]


def _later_versions(conn: Any, tenant: str, runs: dict[str, Any]) -> dict[str, str]:
    """The piece a new version belongs to. ``content_revisions`` is read per brand, also for a person of all brands."""
    before, out = conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar(), {}
    by: dict[str, list[Any]] = {}
    for r in runs.values():
        by.setdefault(r["brand_id"], []).append(r["execution_id"])
    try:
        for brand, eids in by.items():
            if before in ("", brand):
                conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
                out.update({str(e): c for e, c in conn.execute(text(
                    "SELECT new_run_id, content_id FROM content_revisions WHERE tenant_id = :t AND brand_id = :b AND kind IN"
                    " ('regeneration', 'manual_edit') AND new_run_id = ANY(:e)"), {"t": tenant, "b": brand, "e": eids})})
    finally:
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    return out


def _pieces(conn: Any, tenant: str, approval_ids: list[str]) -> dict[str, dict[str, Any]]:
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    runs = {r["approval_id"]: r for r in conn.execute(text(_RUNS), {
        "t": tenant, "a": approval_ids, "prefix": AUTOMATION_PREFIX}).mappings()} if approval_ids else {}
    later = _later_versions(conn, tenant, runs) if runs else {}
    return {a: {**r, "content_id": later.get(str(r["execution_id"]), r["content_id"])} for a, r in runs.items()}


def content_ids(conn: Any, tenant: str, approval_ids: list[str]) -> dict[str, str]:
    """``{approval_id: content_id}`` of the approvals that belong to a content item or to a native version of one (a post of its own
    belongs to none)."""
    from brain_nexus.core import native_versions
    from brain_nexus.core.content_passport import brand_claim

    out = {a: r["content_id"] for a, r in _pieces(conn, tenant, approval_ids).items() if r["content_id"]}
    for a, brand, ref in conn.execute(text("SELECT approval_id::text, brand_id, subject_ref FROM approvals WHERE tenant_id = :t AND"
                                           " approval_id::text = ANY(:a) AND subject_ref LIKE 'native:%'"),
                                      {"t": tenant, "a": [x for x in approval_ids if x not in out]}).all():
        with brand_claim(conn, brand):
            if (n := native_versions.of_subject(conn, tenant, ref)) is not None and n["source_run_id"]:
                out[a] = n["content_id"]
    return out


def groups(conn: Any, tenant: str, items: list[dict[str, Any]]) -> None:
    """Adds ``group``, ``display_title`` and ``about`` to approval items. ``conn`` is in the scope of the caller."""
    from brain_nexus.core import native_versions

    ids = [i["approval_id"] for i in items]
    if not ids:
        return
    runs = _pieces(conn, tenant, ids)
    brain = {str(r["approval_id"]): r for r in conn.execute(text(
        "SELECT approval_id, execution_id, plan->>'workflow_id' AS wf, plan->>'workflow_name' AS name,"
        " result->>'title' AS title, CASE WHEN length(result->>'payload') > 900 AND plan->>'workflow_id' = ANY(:w)"
        " THEN left(result->>'payload', 900) || ' …' ELSE result->>'payload' END AS words FROM brain_executions"
        " WHERE tenant_id = :t AND approval_id::text = ANY(:a)"), {"t": tenant, "a": ids, "w": sorted(CONTENT_WORKFLOWS)}).mappings()}
    for i in items:
        run, ex = runs.get(i["approval_id"]), brain.get(i["approval_id"])
        kind, plain = _plain(i["subject_ref"])
        content = run is not None and run["content_id"] is not None
        i["group"] = "content" if content else "draft" if kind != "brain" or (ex and ex["wf"] in CONTENT_WORKFLOWS) \
            else "working_step"
        i["display_title"] = redact(str((run and run["title"]) or (ex and ex["title"]) or plain or "Untitled"))[:200]
        i["about"] = {
            "content_id": run["content_id"] if content else None,
            "execution": {"kind": "production", "id": str(run["execution_id"])} if run else
            {"kind": "workflow", "id": str(ex["execution_id"])} if ex else None,
            "workflow": ex["name"] if ex else None, "format_label": None, "status_label": None,
            "thumbnail_sha256": None, "media_status": None,
            "words": _short(_words(ex["words"], ex["wf"])) if ex and ex["words"] else None}
        n = native_versions.of_subject(conn, tenant, i["subject_ref"]) if (i["subject_ref"] or "").startswith("native:") else None
        if n:
            i["group"], i["about"]["content_id"] = "content", n["content_id"] if n["source_run_id"] else None
            i["display_title"] = redact(native_versions.title_of(n))[:200]


def whole_text(conn: Any, tenant: str, approval_id: str) -> str | None:
    """All the words of a draft or a working step that waits for a decision: nobody decides about a text of which only the beginning, or only
    the name, is shown."""
    row = conn.execute(text("SELECT result->>'payload', plan->>'workflow_id' FROM brain_executions WHERE tenant_id = :t AND approval_id::text = :a"
                            " ORDER BY created_at DESC LIMIT 1"), {"t": tenant, "a": approval_id}).first()
    return _words(*row) if row and row[0] else None


def previews(center: Any, p: Any, tenant: str, brand: str | None, items: list[dict[str, Any]]) -> None:
    """The picture, format and state of the content items among ``items`` (one page of them, not the whole list)."""
    want = [i["about"]["content_id"] for i in items if i.get("about") and i["about"]["content_id"]]
    if not want:
        return
    found = center.summaries(p, tenant, list(dict.fromkeys(want)), brand=brand)
    for i in items:
        c = found.get((i.get("about") or {}).get("content_id") or "")
        if c:
            i["about"].update({k: c[k] for k in ("format_label", "status_label", "thumbnail_sha256", "media_status")})
            if (i.get("subject_ref") or "").startswith("native:"):  # a version of its own, with an approval of its own
                i["about"].update(media_status=None, status_label=None)
            elif c["approval_id"] != i["approval_id"]:  # an earlier version: its own files are not the ones shown now
                i["about"].update(thumbnail_sha256=None, media_status=None, status_label="Earlier version")


__all__ = ["CONTENT_WORKFLOWS", "groups", "previews", "whole_text"]
