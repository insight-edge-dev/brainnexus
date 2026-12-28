"""What kind of change a release is, from the files it changes (Mission 47, PROPOSED ADR-0082). Fixed rules, no model, nobody states it.

A release has every kind that one of its files gives it. A file no rule knows makes it ``unsorted``, and a person looks: the list errs on the strict side.
``changed``: ``[["M", "path"], …]`` between the installed commit and the release, with every rename as a deletion and an addition. ``sources``: the text of the
changed migrations. The rules of the release that runs now decide about the next one, so a release cannot make itself harmless.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from typing import Any

NAMES = {
    "routine": "Routine", "security": "Security and access", "database": "Database", "providers": "Paid providers", "publishing": "Publishing",
    "money": "Money and limits", "ai": "AI models and agents", "personal_data": "Personal data", "irreversible": "Data that cannot be brought back",
    "release_controls": "The release controls themselves", "unsorted": "Files without a rule"}
SENSITIVE = ("security", "database", "providers", "publishing", "money", "ai", "personal_data")
PERSON = ("irreversible", "release_controls", "unsorted")   # a person decides each of these, whatever the standing authorization says
ALLOWED = ("routine", *SENSITIVE)                            # what a standing authorization can name

B = r"apps/backend/src/brain_nexus/"
CONTROLS = re.compile(
    rf"^(?:{B}(?:core/(?:release_\w+|amendment\w*|ai_governance|ai_responsibilities|standing_roles|compliance_policies)\.py|config/(?:release_trust|sigstore_trusted_root)\.json|sandbox/(?:release|amendment|ai_governance)\w*\.py)"
    r"|apps/backend/scripts/release_desk\.py|infra/deploy/(?:host/(?:release_updater|brain-nexus-release)|release/)"
    r"|tools/release/|tools/ci/(?:release_rehearsal/|release_walk|install_walk)|\.github/workflows/)")
RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(v, re.I)) for k, v in (
    ("database", r"^apps/backend/(?:migrations/|alembic\.ini|scripts/(?:deploy_db|restore_verify)\.py)|/infra/(?:bootstrap|deploy_safety|db)\.py$|/after_restore\.py$"),
    ("security", r"^infra/|^tools/ci/|Dockerfile|\.dockerignore$|(?:^|/)(?:pyproject\.toml|uv\.lock|package(?:-lock)?\.json)$|^apps/backend/scripts/deploy_identity\.py"
                 r"|/config/|auth|sign_?in|session|identity|oidc|access|role|permission|separation|redaction|rate_limit|audit|secret|platform_admins|human_session"
                 r"|key_?(?:box|ring|check)|provider_?keys|invitation|/team|/rls|middleware|proxy|/policy\.py$|/app\.py$"
                 # who decides, what holds or stops work, and whose data a request reaches
                 r"|approv|decision|second_person|toggle|takeover|passport|property_gate|/rights|claim|evidence|incident|guardian|foreign_ids|client_read|asset_scope"
                 r"|/stop\.py$|work_(?:control|holds)|piece_control|/core/clients\.py$|/sandbox/service\.py$|multiclient|onboarding_records|continuation|worker_main|after_run"),
    ("providers", r"/connectors/|provider|openai|elevenlabs|heygen|cloudinary|studio_catalogue|account_reading|media[_-]?store|store_activation|/media/(?:generation|studio|benchmark)"),
    ("publishing", r"/publishing/|publish|youtube|whatsapp|release_routes|destination|/connections|switches|channel_?polic"
                   r"|financ|trading|signal|market_data|compliance|licen[cs]e|notice"),   # what may be said about money, and with which words
    ("money", r"spend|budget|cost|commercial|credit|billing|price|rates|supplier|generation_activation|/plans?[._/]|usage"),
    ("ai", r"/agents/|prompt|model_routing|engine|/ai_|_ai[._]|/evaluations?/|langgraph"),
    ("personal_data", r"privacy|consent|revocation|tombstone|client_export|visitor|own_profile|personal|/people|_people|my-data|clients?_data")))
ROUTINE = re.compile(rf"^(?:{B}|apps/backend/scripts/|apps/frontend/|packages/|docs/|handover/|tools/|[^/]+\.(?:md|code-workspace)$|\.?dev\.(?:sh|ps1)$|\.gitignore$|\.gitattributes$)")
TEST = re.compile(rf"^(?:{B}tests/|apps/frontend/e2e/)")
MIGRATION = re.compile(r"^apps/backend/migrations/versions/[^/]+\.py$")

# What a restore of tables alone would not bring back. Structure that only adds, rules and functions are left out on purpose.
_LOSS = tuple(re.compile(p, re.I) for p in (
    r"\bDROP\s+(?:TABLE|COLUMN|SCHEMA|DATABASE|TYPE|SEQUENCE|VIEW|MATERIALIZED|OWNED|EXTENSION|some_name)\b", r"\bDELETE\s+FROM\b", r"\bUPDATE\s+[\w\".]+(?:\s+\w+)?\s+SET\b",
    r"(?<!BEFORE )(?<!AFTER )(?<!OR )\bTRUNCATE\b(?!\s+ON\b)", r"\bALTER\s+(?:COLUMN|TYPE)\b", r"\bRENAME\b", r"\bMERGE\s+INTO\b"))
_OPS = {"drop_table", "drop_column", "alter_column", "rename_table", "batch_alter_table"}


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def loses_data(source: str) -> list[str]:
    """Why this migration cannot simply be taken back; empty = it only adds. What cannot be read counts as a loss."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return ["it cannot be read"]
    down = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "downgrade"), None)
    rest = [n for n in tree.body if n is not down and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    out: set[str] = set()
    if down is None or all(isinstance(n, (ast.Pass, ast.Raise)) or isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in down.body):
        out.add("it has no way back")
    used = set().union(*map(_names, rest)) if rest else set()
    back = _names(down) if down else set()
    for top in rest:
        if isinstance(top, ast.Assign) and all(isinstance(t, ast.Name) and t.id in back and t.id not in used for t in top.targets):
            continue                        # a text that only the way back uses
        for n in ast.walk(top):
            if isinstance(n, ast.Attribute) and n.attr in _OPS:
                out.add(n.attr)
            said = "".join(str(v.value) if isinstance(v, ast.Constant) else "some_name" for v in n.values) if isinstance(n, ast.JoinedStr) else \
                n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else ""
            sql = re.sub(r"--[^\n]*", "", said)
            out |= {re.sub(r"\s+", " ", m[0]).strip() for p in _LOSS if (m := p.search(sql))}
    return sorted(out)


def classify(changed: Iterable[Any], sources: Mapping[str, str]) -> dict[str, list[str]]:
    """``{kind: reasons}``. Every reason names a file, so a person can look."""
    out: dict[str, list[str]] = {}

    def add(kind: str, why: str) -> None:
        if len(out.setdefault(kind, [])) < 20:
            out[kind].append(why)
    n = 0
    for status, path in changed:
        n, status, path = n + 1, str(status)[:1], str(path)
        known = False
        if CONTROLS.search(path) and not TEST.match(path):
            add("release_controls", path)
            known = True
        if TEST.match(path):
            if status == "D":
                add("unsorted", f"{path}: a test was taken out")
            known = True
        else:
            for kind, rule in RULES:
                if rule.search(path):
                    add(kind, path)
                    known = True
        if MIGRATION.match(path):
            if status != "A":
                add("irreversible", f"{path}: a migration that servers have run already was changed")
            elif loss := loses_data(sources.get(path, "(")):
                add("irreversible", f"{path}: {', '.join(loss)}")
            if re.search(r"\b(?:release_|amendment_)\w+", sources.get(path, "")):
                add("release_controls", f"{path}: tables of the release controls")
        if not known:
            add("routine" if ROUTINE.match(path) else "unsorted", path)
    if not n:
        add("unsorted", "it changes no file: there is nothing to judge")
    elif not out:
        add("routine", "tests only")
    return {k: out[k] for k in NAMES if k in out}


__all__ = ["ALLOWED", "NAMES", "PERSON", "SENSITIVE", "classify", "loses_data"]
