"""The one change of an ElevenLabs account this product can make: add a voice of the public Voice Library (Avatar & Voice
Studio, beyond RC4). ``POST /v1/voices/add/{public_user_id}/{voice_id}`` (read 2026-12-25). It is no generation and costs no
credits, but it takes one of the account's voice places, so it is separate from the reading client, is called for one named
voice after a person confirmed it, and is never sent twice.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

from brain_nexus.connectors.adapters.elevenlabs_adapter import classify_http
from brain_nexus.connectors.adapters.heygen_adapter import StdlibTransport, Transport, TransportError
from brain_nexus.connectors.catalogue_client import BASE, KEY_HEADER, KEY_NAME, CatalogueError

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def add(keys: Mapping[str, str], *, owner_id: str, voice_id: str, new_name: str, transport: Transport | None = None) -> str:
    """The id of the voice in the account."""
    key = keys.get(KEY_NAME["elevenlabs"])
    if not key:
        raise CatalogueError("KEY_NOT_CONFIGURED", "ELEVENLABS_API_KEY is not set")
    if not _ID.fullmatch(owner_id) or not _ID.fullmatch(voice_id) or not 1 <= len(new_name.strip()) <= 100:
        raise CatalogueError("ADDRESS_NOT_ALLOWED", "not a voice of the Voice Library")
    try:
        r = (transport or StdlibTransport()).request(
            "POST", f"{BASE['elevenlabs']}/v1/voices/add/{owner_id}/{voice_id}",
            headers={KEY_HEADER["elevenlabs"]: key, "Accept": "application/json", "Content-Type": "application/json"},
            body=json.dumps({"new_name": new_name.strip()}).encode(), connect_timeout_s=5.0, read_timeout_s=30.0,
            max_bytes=1024 * 1024)
    except TransportError as e:
        raise CatalogueError("PROVIDER_NOT_REACHED" if e.phase == "connect" else "RESULT_NOT_KNOWN",
                             "ElevenLabs did not answer" + ("" if e.phase == "connect" else
                                                            "; read the voice list before trying again")) from None
    if r.status != 200:
        code = classify_http(r).provider_code
        raise CatalogueError("NOT_ADDED", f"ElevenLabs refused it (HTTP {r.status}{f', {code}' if code else ''})",
                             http_status=r.status)
    try:
        vid = json.loads(r.body.decode("utf-8")).get("voice_id")
    except (UnicodeDecodeError, ValueError, AttributeError):
        vid = None
    if not isinstance(vid, str) or not _ID.fullmatch(vid):
        raise CatalogueError("RESULT_NOT_KNOWN", "the answer names no voice; read the voice list")
    return vid


__all__ = ["add"]
