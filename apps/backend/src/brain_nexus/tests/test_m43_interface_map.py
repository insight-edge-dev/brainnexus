"""Mission 43: the requirement -> interface map (tools/sandbox/rc4_interface_map.py) scans what really exists.

Pure: route metadata and source files only. The committed CSV is a snapshot; it is regenerated after a merge and its
freshness is checked with ``--check``, not here, because every lane adds routes and pages.
"""

from __future__ import annotations

import csv
import importlib.util
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TOOL = ROOT / "tools/sandbox/rc4_interface_map.py"


@lru_cache(maxsize=1)
def built():
    spec = importlib.util.spec_from_file_location("rc4_interface_map", TOOL)
    tool = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(tool)  # type: ignore[union-attr]
    return (tool, *tool.build())


def _env(monkeypatch):
    for k, v in {"BN_ENV": "dev", "BN_CONFIG_FILES": "0", "BN_PROTO_APP_PASSWORD": "not-a-secret",
                 "BN_PROTO_DEV_TOKENS": "{}"}.items():
        monkeypatch.setenv(k, v)


def test_every_requirement_has_a_row_and_no_topic_text(monkeypatch):
    _env(monkeypatch)
    tool, rows, _ = built()
    with tool.STATUS_CSV.open(encoding="utf-8", newline="") as fh:
        status = list(csv.DictReader(fh))
    assert [r["item_id"] for r in rows] == [r["item_id"] for r in status]
    assert "topic" not in tool.FIELDS and all(set(r) == set(tool.FIELDS) for r in rows)


def test_every_call_of_the_console_reaches_a_route(monkeypatch):
    _env(monkeypatch)
    _, _, info = built()
    assert info["unmatched_calls"] == []
    assert info["called"] > 400


def test_known_links(monkeypatch):
    _env(monkeypatch)
    _, rows, info = built()
    by = {r["item_id"]: r for r in rows}
    assert "POST /sandbox/v1/research/backfills" in by["W02"]["api"] and "/research" in by["W02"]["super_admin_pages"]
    assert by["C032"]["execution_evidence"].startswith("C032 ")
    assert "POST /sandbox/v1/brain/executions" not in info["routes_without_page"]
    # a requirement that can be built now is never left with an endpoint that no page uses
    assert [g["item_id"] for g in info["gaps"] if g["interface"] == "api only"] == []
