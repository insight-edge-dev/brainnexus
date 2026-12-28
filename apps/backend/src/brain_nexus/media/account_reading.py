"""Reading the provider accounts: plan, credits, voices and the avatar list (Mission 45, PROPOSED ADR-0078; beyond RC4, pre-T00).

Free requests only; nothing is ordered here. Two callers:

* a person: ``./dev.sh activate-benchmark --read-accounts`` (``scripts/activate_benchmark.py``, ``human_guard``);
* the generation worker of a server that two people opened (``start_loop``): at its start and once a day it reads (GET only, so no
  price questions), writes the two files every program of the server reads, and takes the lists into the Avatar & Voice Studio. It
  stops when the approval ends. When it fails, the seven-day limit of ``provider_accounts`` holds all speech and presenter orders.

The result holds no key, account id, name or e-mail address.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

_LOG = logging.getLogger(__name__)
EVERY = timedelta(hours=24)
LOOK_S, RETRY_S = 300.0, 3600.0   # how often the worker looks whether a reading is due, and how long it waits after a failure
MOST_VOICES = 40
ACTOR = "system-account-reading"


@dataclass(frozen=True)
class Reading:
    facts: Any
    avatars: int
    note: str
    best: dict[str, Any]
    looks: list[dict[str, Any]]
    complete: bool


def clients(cfg: Mapping[str, Any], environ: Mapping[str, str]) -> tuple[Any, Any]:  # pragma: no cover - real network
    from brain_nexus.connectors.adapters.elevenlabs_adapter import ElevenLabsClient, elevenlabs_config_from
    from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from

    return (ElevenLabsClient(elevenlabs_config_from(cfg, environ=environ), environ=environ),
            HeyGenClient(heygen_config_from(cfg), environ=environ))


def config(environ: Mapping[str, str]) -> dict[str, Any]:
    """The price list and model settings, with the parts the two clients need."""
    from brain_nexus.connectors.provider_setup import provider_config_path

    p = provider_config_path(environ)
    cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    cfg.setdefault("providers", {}).setdefault("heygen", {"enabled": False})
    return cfg


def read_into_files(speech: Any, video: Any, environ: Mapping[str, str], *, voices: Mapping[str, str], sources: Mapping[str, str] | None = None,
                    model_id: str | None = None, clips: Sequence[tuple[str, int, str]] = (), progress: Callable[[int, int], None] | None = None
                    ) -> Reading:
    """The free requests, and the two files. A part that fails is named in the result; an earlier avatar list stays."""
    from brain_nexus.connectors.provider_types import ProviderError
    from brain_nexus.media import presenter_catalog as pc
    from brain_nexus.media import provider_accounts as pa
    from brain_nexus.media.presenter_recommend import recommend

    avatars, more, catalogue = [], None, pc.catalog_path(environ)
    try:
        looks, bad, more = video.read_avatar_looks(ownership="public", progress=progress)
        avatars, odd = pc.keep_valid("avatars", [vars(x) for x in looks])
        old = pc.write_cache("avatars", avatars, scope="public", complete=not more, path=catalogue).get("kept_from_earlier", 0) if avatars else 0
        note = (f"{len(avatars):,} stock looks read" + (f", {bad + odd} rows could not be used" if bad + odd else "")
                + (", THE LIST IS NOT COMPLETE: HeyGen has more" if more else ", the whole list")
                + (f"; the {old:,} others of the earlier list were kept" if old else ""))
    except ProviderError as e:
        note = f"the avatar list could not be read ({e.kind.value}); an earlier list stays as it is"
    best = recommend(avatars, complete=not more)
    image = next((x["preview_image_url"] for x in best["items"] if x["preview_image_url"]), None)
    facts = pa.read(speech, video, voices=voices, clips=clips, reference_image=image, sources=sources, model_id=model_id)
    pa.save(facts, pa.path_of(environ))
    if (h := facts.heygen) is not None:
        pc.write_cache("wallet", [{"billing_type": h.billing, "remaining_balance": h.balance, "currency": h.currency, "plan": h.plan}],
                       scope=None, path=catalogue)
    return Reading(facts, len(avatars), note, best, avatars, not more)


# ---- the generation worker of a server ---------------------------------------------------------------------------------------
def chosen_voices(db: Any) -> list[str]:
    """The ElevenLabs voices the Super Admin put into a collection or into the preferences of the studio."""
    from brain_nexus.core.clients import claim, operator_tenant

    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        rows = conn.execute(text(
            "SELECT person_id FROM studio_collection_items WHERE provider_id='elevenlabs' AND kind='voice' UNION"
            " SELECT v.value FROM provider_selection_rules r, jsonb_each_text(coalesce(r.selection->'voices', '{}'::jsonb)) v"
            " WHERE r.status='active' ORDER BY 1"))
        return [str(r[0]) for r in rows]


def _voices(db: Any, speech: Any, configured: Mapping[str, str]) -> dict[str, str]:
    """The configured voices, those chosen in the studio, then the others of the account: they can be chosen next."""
    from brain_nexus.connectors.provider_types import ProviderError

    out, have = dict(configured), set(configured.values())
    try:
        account = sorted(speech.account_voices()[0])
    except ProviderError:  # the reading itself says why
        account = []
    for v in dict.fromkeys((*chosen_voices(db), *account)):
        if v not in have and len(out) < MOST_VOICES:
            out[f"voice-{len(out) + 1}"] = v
            have.add(v)
    return out


def due(db: Any, settings: Any, environ: Mapping[str, str], now: datetime | None = None) -> bool:
    """Only while this server may order at all, and the last reading is a day old, is incomplete or does not know a voice that was chosen since."""
    from brain_nexus.connectors import client_spend as cs
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.generation_activation import price_list, server
    from brain_nexus.core.provider_keys import changed_at
    from brain_nexus.media import provider_accounts as pa

    if server(settings) is None:
        return False
    with db.scoped(operator_tenant()) as conn:
        if cs.closed(environ, settings, conn, price_list(environ)) is not None:
            return False
        key_since = changed_at(conn)  # another key may belong to another account (PROPOSED ADR-0085)
    facts, now = pa.load(pa.path_of(environ)), now or datetime.now(timezone.utc)
    if facts is None or not now - EVERY < facts.read_at <= now + timedelta(minutes=5):
        return True
    if key_since is not None and key_since > facts.read_at:
        return True
    if (facts.elevenlabs is None or facts.heygen is None) and now - facts.read_at > timedelta(seconds=RETRY_S):
        return True  # one of the accounts did not answer
    return bool(set(chosen_voices(db)[:MOST_VOICES]) - {a.voice_id for a in facts.asked.values()})


def read_for_server(db: Any, settings: Any, environ: Mapping[str, str], make: Callable[..., tuple[Any, Any]] | None = None) -> Reading:
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from
    from brain_nexus.media.studio_catalogue import Reader

    cfg = config(environ)
    speech, video = (make or clients)(cfg, environ)
    mine = elevenlabs_config_from(cfg, environ=environ)
    done = read_into_files(speech, video, environ, voices=_voices(db, speech, mine.voice_ids), model_id=mine.model_id)
    Reader(db, settings, environ=environ).take_in(ACTOR)
    return done


def start_loop(db: Any, settings: Any, environ: Mapping[str, str], stop: threading.Event, make: Callable[..., tuple[Any, Any]] | None = None,
               look_s: float = LOOK_S) -> threading.Thread | None:
    """``None`` on a development computer: there a person reads the accounts."""
    from brain_nexus.core.generation_activation import server

    if server(settings) is None:
        return None

    def run() -> None:
        not_before = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() >= not_before and due(db, settings, environ):
                    not_before = time.monotonic() + RETRY_S  # also after a success: never two readings within the hour
                    done = read_for_server(db, settings, environ, make)
                    _LOG.info("provider accounts read", extra={"event": "accounts_read", "count": done.avatars,
                                                               "code": ",".join(sorted(done.facts.not_read))[:200] or "ALL_READ"})
            except Exception as e:  # noqa: BLE001 - the worker goes on; without a fresh reading the orders are held
                _LOG.warning("the provider accounts could not be read", extra={"event": "accounts_read", "code": type(e).__name__})
            stop.wait(look_s)

    t = threading.Thread(target=run, name="account-reading", daemon=True)
    t.start()
    return t


__all__ = ["ACTOR", "Reading", "chosen_voices", "clients", "config", "due", "read_for_server", "read_into_files", "start_loop"]
