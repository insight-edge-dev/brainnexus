"""Backups and restore checks as their own records say (Mission 45, T24; sandbox, pre-T00).

Sources, read only: the backup folder of ``./dev.sh sandbox backup`` (``BN_BACKUP_DIR``: ``LATEST``, ``INVALID-<time>``,
``restore_checks/<time>.json``) and the metric files the server scripts write after an off-host copy and a restore drill
(``BN_BACKUP_METRICS_DIR``), and the records of the encrypted copies of this computer (``infra/backup_away.py``). Nothing here makes, deletes or restores a backup. No record is "unknown", never "fine".
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME
from brain_nexus.infra import backup_away

SOURCE = "backup"
DIR_ENV, METRICS_ENV = "BN_BACKUP_DIR", "BN_BACKUP_METRICS_DIR"
BACKUP_MAX, RESTORE_MAX, RESTORE_TIME_MAX = timedelta(hours=26), timedelta(days=8), timedelta(hours=2)
_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
_SAMPLE = re.compile(r"^(brain_nexus_[a-z_]+)(?:\{[^}]*\})?\s+([0-9.eE+]+)\s*$")
_checked: dict[tuple[str, str], tuple[datetime, bool]] = {}  # hashes of a backup are read once a day, not at every pass


def _at(name: str) -> datetime:
    return datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def _metrics(path: str | None) -> dict[str, float]:
    out: dict[str, float] = {}
    for f in ("brain_nexus_backup.prom", "brain_nexus_restore_drill.prom"):
        try:
            for line in (Path(path) / f).read_text(encoding="utf-8")[:20000].splitlines() if path else []:
                if (m := _SAMPLE.match(line)) is not None:
                    out[m.group(1)] = float(m.group(2))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
    return out


def _whole(base: Path, ident: str, now: datetime) -> bool:
    from brain_nexus.agents.central_brain.guardian_pipeline import read_backup_state

    key = (str(base), ident)
    if key not in _checked or now - _checked[key][0] > timedelta(hours=24):
        _checked[key] = (now, read_backup_state(str(base))["status"] == "OK")
    return _checked[key][1]


def read(now: datetime | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    """The newest verified backup and the newest restore check, wherever they were recorded."""
    at, e = now or datetime.now(timezone.utc), os.environ if env is None else env
    out: dict[str, Any] = {"backup_at": None, "backup_where": None, "backup_whole": None, "failed_at": None, "restore_at": None,
                           "restore_ok": None, "restore_compared": None, "restore_seconds": None, "restore_problems": [], "readable": False}
    if (path := e.get(DIR_ENV)):
        base = Path(path)
        try:
            names = [p.name for p in base.iterdir()]
            out["readable"] = True
        except OSError:
            names = []
        try:
            ident = (base / "LATEST").read_text(encoding="ascii")[:64].strip()
            if _ID.fullmatch(ident):
                out.update(backup_at=_at(ident), backup_where="this computer", backup_whole=_whole(base, ident, at))
        except (OSError, UnicodeDecodeError, ValueError):
            pass
        failed = sorted(n[8:] for n in names if n.startswith("INVALID-") and _ID.fullmatch(n[8:]))
        if failed:
            out["failed_at"] = _at(failed[-1])
        try:
            checks = sorted(p for p in (base / "restore_checks").iterdir() if p.suffix == ".json" and _ID.fullmatch(p.stem))
            r = json.loads(checks[-1].read_text(encoding="utf-8")[:200000]) if checks else None
        except (OSError, ValueError):
            r = None
        if isinstance(r, dict):
            out.update(restore_at=_at(checks[-1].stem), restore_ok=r.get("verified") is True, restore_seconds=r.get("seconds"),
                       restore_compared=r["compared"].get("rows") if isinstance(r.get("compared"), dict) else None,
                       restore_problems=[str(x)[:300] for x in r.get("problems") or []][:10])
    out["away"] = backup_away.summary(path, e)
    m = _metrics(e.get(METRICS_ENV))
    if (v := m.get("brain_nexus_backup_last_success_timestamp_seconds")) is not None:
        out["readable"] = True
        t = datetime.fromtimestamp(v, tz=timezone.utc)
        if out["backup_at"] is None or t >= out["backup_at"]:
            out.update(backup_at=t, backup_where="away from the server", backup_whole=True)
    if (v := m.get("brain_nexus_restore_drill_last_success_timestamp_seconds")) is not None:
        out["readable"] = True
        t = datetime.fromtimestamp(v, tz=timezone.utc)
        if out["restore_at"] is None or t >= out["restore_at"]:
            out.update(restore_at=t, restore_ok=True, restore_problems=[],
                       restore_compared=None if (n := m.get("brain_nexus_restore_drill_compared_rows")) is None else int(n),
                       restore_seconds=m.get("brain_nexus_restore_drill_duration_seconds"))
    return out


def _elsewhere(b: dict[str, Any], now: datetime) -> tuple[float | None, str, str]:
    """Is there a copy that survives the loss of this computer? One that nobody has opened yet is not proven."""
    where, away = b["backup_where"], b.get("away") or {}
    if where == "away from the server":
        return 1.0, "ok", "A copy exists away from the server."
    if away.get("problem"):
        return None, "critical", away["problem"]
    sent = [c for c in away.get("copies") or [] if c["sent_at"]]
    if not sent:
        return 0.0 if where else None, "warning" if where else "unknown", "The newest backup lies on this computer only." if where else "Unknown where the backups are."
    newest, back = sent[0], next((c for c in sent if c["returned_at"]), None)
    day = f"{_at(newest['name']):%Y-%m-%d}"
    if not all(c["found"] for c in sent if c["sent_to"] == newest["sent_to"]):
        return 0.0, "critical", "A copy elsewhere was not found again, or it was changed."
    if back is not None and not back["returned_ok"]:
        return 1.0, "critical", "The last copy that was opened again did not fit its backup."
    if now - _at(newest["name"]) > RESTORE_MAX:
        return 1.0, "warning", f"The newest copy elsewhere is from {day}, older than 8 days."
    if back is None:
        return 1.0, "warning", f"An encrypted copy from {day} lies elsewhere. Nobody has opened one again and compared it yet."
    return 1.0, "ok", f"An encrypted copy from {day} lies elsewhere, and a copy was opened again and compared."


def judge(b: dict[str, Any], now: datetime) -> dict[str, dict[str, Any]]:
    """Pure. One entry per question: value, state, sentence."""
    def age(t: datetime) -> float:
        return max(0.0, (now - t).total_seconds())

    if b["backup_at"] is None:
        backup = (None, "critical" if b["readable"] else "unknown",
                  "No finished backup was found." if b["readable"] else "Nobody told the application where the backups are.")
    elif b["backup_whole"] is False:
        backup = (age(b["backup_at"]) / 3600, "critical", "A file of the newest backup is missing or was changed.")
    elif b["failed_at"] is not None and b["failed_at"] > b["backup_at"]:
        backup = (age(b["backup_at"]) / 3600, "critical", "The last attempt to make a backup failed.")
    elif age(b["backup_at"]) > BACKUP_MAX.total_seconds():
        backup = (age(b["backup_at"]) / 3600, "critical", "The newest backup is older than 26 hours.")
    else:
        backup = (age(b["backup_at"]) / 3600, "ok", "The newest backup is complete.")
    if b["restore_at"] is None:
        restore = (None, "warning" if b["backup_at"] else "unknown", "Nobody has checked yet that a backup can be restored.")
    elif b["restore_ok"] is False:
        restore = (age(b["restore_at"]) / 86400, "critical", "The last restore check found a problem.")
    elif age(b["restore_at"]) > RESTORE_MAX.total_seconds():
        restore = (age(b["restore_at"]) / 86400, "warning", "The last restore check is older than 8 days.")
    else:
        rows = b.get("restore_compared")
        restore = (age(b["restore_at"]) / 86400, "ok",
                   "A backup was restored; its tables, walls between clients and audit trail were checked. " + (
                       f"All {rows:,} rows are what the database held when the backup was made." if isinstance(rows, int) else
                       "Its rows were not compared with the database: this backup holds no count of them."))
    sec = b["restore_seconds"] if isinstance(b["restore_seconds"], (int, float)) and b["restore_ok"] else None
    long = sec is not None and sec > RESTORE_TIME_MAX.total_seconds()
    took = (None if sec is None else sec / 60, "unknown" if sec is None else "warning" if long else "ok",
            "Nobody measured how long a restore takes." if sec is None else
            "A restore takes longer than 2 hours." if long else "A restore takes less than 2 hours.")
    away = _elsewhere(b, now)
    return {k: {"value": None if v[0] is None else round(v[0], 2), "state": v[1], "text": v[2]}
            for k, v in (("backup_age", backup), ("restore_check", restore), ("restore_time", took), ("backup_away", away))}


UNITS = {"backup_age": "hours", "restore_check": "days", "restore_time": "minutes", "backup_away": "yes"}
NAMES = {"backup_age": "Backup", "restore_check": "Restore check", "restore_time": "Restore time", "backup_away": "Copy elsewhere"}
ACTIONS = {"backup_age": "Start a backup and look at its output.", "restore_check": "Start a restore check.",
           "restore_time": "Look at the size of the backup and the speed of the disk.",
           "backup_away": "Look at what is decided and what is missing for the copy away from this computer."}


def check(db: Any, now: datetime | None = None, env: dict[str, str] | None = None) -> int:
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    b = read(at, env)
    out = judge(b, at)
    found = [AL.Finding(SOURCE, f"backup.{k}", f"backup:{k}", "warning" if v["state"] == "unknown" else v["state"],
                        f"{NAMES[k]}: {v['text']}", " ".join(b["restore_problems"][:3]) if k == "restore_check" else "", ACTIONS[k],
                        "/platform/guardian/backups")
             for k, v in out.items() if v["state"] != "ok" and not (v["state"] == "unknown" and k in ("restore_time", "backup_away"))]
    with db.scoped(op) as conn:
        for k, v in out.items():
            ME.store(conn, op, k, "database", v["value"], UNITS[k], v["state"],
                     "records of the backup and restore scripts", text=v["text"])
        AL.settle(conn, op, SOURCE, found, how="the newest record is good again")
    return len(found)


__all__ = ["check", "judge", "read"]
