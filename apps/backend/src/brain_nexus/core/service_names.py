"""Mission 45: which services stand behind the platform is not told to a client.

The answers of a client's pages say what a service does, not who runs it. This file holds the words for the sentences the server writes itself:
every refusal passes through ``refusal`` (``app.py``). Content that people wrote is never changed here: a brand may well write about one of them.
Short machine words (an error code, the id a page sends back when somebody chooses a voice) stay as they are; the pages show words of their own.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Annotated, Any, Literal

from pydantic import PlainSerializer

from brain_nexus.core.clients import operator_tenant

NAMES = re.compile(r"hey[ _-]?gen|eleven[ _-]?labs|open[ _-]?ai(?![a-z])|cloudinary|hyper[ _-]?frames", re.I)
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(a), b) for a, b in (
    (r"(?i)(?:https?://)?[\w.-]*(?:heygen|elevenlabs|openai|cloudinary|hyperframes)[\w-]*\.(?:com|io|ai|net)\b[^\s,;)]*", "the service's own page"),
    (r"\bBN_\w*|\b[A-Z]+_(?:API|MODEL|VOICE|WEBHOOK|CLOUD)_[A-Z_]+\b", "a setting of the platform"), (r"(?i)(?<![a-z])hey[ _-]?gen(?![a-z])", "presenter service"),
    (r"(?i)(?<![a-z])eleven[ _-]?labs(?![a-z])", "voice service"), (r"(?i)(?<![a-z])open[ _-]?ai(?![a-z])", "text and picture service"), (r"(?i)(?<![a-z])cloudinary(?![a-z])", "media storage"),
    (r"(?i)(?<![a-z])hyper[ _-]?frames(?![a-z])", "graphics service")))


def plain(said: str) -> str:
    """A sentence of the server with what a service does in place of its name."""
    if not NAMES.search(said):
        return said
    out = said
    for name, words in _WORDS:
        out = name.sub(words, out)
    out = re.sub(r"(?<=service|storage)[_-](?=\w)", " ", re.sub(r"(?<=\w)[_](?=(?:presenter|voice|text and picture|graphics) service|media storage)", " ", out))
    out = re.sub(r"\b([Aa])n (?=(?:presenter|voice|text and picture|graphics) service\b|media storage\b)", r"\1 ", out)
    return out[:1].upper() + out[1:] if said[:1].isupper() else out


def refusal(tenant: str | None, message: str, details: Any = None) -> tuple[str, Any]:
    """What a refusal says to this person. The platform's own people read it as it is; a sentence for nobody known names no service either."""
    if tenant == operator_tenant():
        return message, details

    def of(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: of(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [of(v) for v in x]
        return plain(x) if isinstance(x, str) and " " in x else x

    return plain(message), of(details)


def _outside() -> bool:
    """Does this request come from somebody who is not one of the platform's own people? Outside a request nothing is changed."""
    from brain_nexus.core.access_refusals import ASKER

    a = ASKER.get()
    return a is not None and (a.person is None or a.person.scope.tenant_id != operator_tenant())


def told(said: str) -> str:
    """An id or a sentence of the server as the person who asks may read it."""
    return plain(said) if not re.fullmatch(r"[A-Z0-9_]+", said) and _outside() else said  # a code stays a code


def told_all(x: Any) -> Any:
    """The same for an answer that holds nothing but words of the server."""
    if isinstance(x, dict):
        return {k: told_all(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [told_all(v) for v in x]
    return told(x) if isinstance(x, str) else x


def stored_by(who: Any) -> Any:
    """Who stored a file. The step that fetches a file from a service writes the service and its model behind its own name."""
    return who.split(":")[0] if isinstance(who, str) and who.startswith("provider_ingest:") else who


def stored_label(label: str) -> str:
    """The label the server gave a generated file, without the service, its model and the number of the order. A label of a person stays."""
    m = re.match(r"(PROVIDER-GENERATED \w+) (\([^()]*\))", label)
    return m[1] + label[m.end():] if m and NAMES.search(m[2]) else label


def origin(x: Any) -> Any:
    """A record of where something came from: only the service in it (its id, and the step that stored its file) is replaced, never what
    people wrote."""
    if not _outside():
        return x

    def of(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: plain(y) if k == "provider_id" and isinstance(y, str) else stored_by(y) if k == "recorded_by" else of(y) for k, y in v.items()}
        return [of(y) for y in v] if isinstance(v, list) else v

    return of(x)


def engine_ref(key: str) -> str:
    """The id of an engine as the person who asks may read it: the same for the same engine, without the name of the service in it."""
    return f"engine_{hashlib.sha256(key.encode()).hexdigest()[:12]}" if NAMES.search(key) and _outside() else key


def engine_of(given: str | None, known: Iterable[str]) -> str | None:
    """The engine that such an id, or the engine's own key, means; an unknown one stays as it was sent and is refused where it is used."""
    return next((k for k in known if given == f"engine_{hashlib.sha256(k.encode()).hexdigest()[:12]}"), given)


def store_kind(kind: str) -> str:
    """Where a file is kept. This computer or a storage service: which service that is, is for the platform."""
    return "managed" if kind != "local" and _outside() else kind


def store_code(code: str) -> str:
    """The code of a refusal of the storage that a page shows next to its state."""
    return re.sub(r"^CLOUDINARY_", "MEDIA_STORAGE_", code) if _outside() else code


# For the answer models: the same field, worded for the person who asks when the answer is written.
Told = Annotated[str, PlainSerializer(told, return_type=str)]
ServiceId = Told
EngineRef = Annotated[str, PlainSerializer(engine_ref, return_type=str)]
StoredLabel = Annotated[str, PlainSerializer(lambda said: stored_label(said) if _outside() else said, return_type=str)]
StoreKind = Annotated[Literal["local", "s3", "cloudinary"], PlainSerializer(store_kind, return_type=Literal["local", "s3", "cloudinary", "managed"])]
StoreSetting = Annotated[str, PlainSerializer(store_kind, return_type=str)]  # as configured, which may be a word nobody knows
StoreCode = Annotated[str, PlainSerializer(store_code, return_type=str)]
OriginRecord = Annotated[dict[str, Any], PlainSerializer(origin, return_type=dict[str, Any])]

__all__ = ["NAMES", "EngineRef", "OriginRecord", "ServiceId", "StoreCode", "StoreKind", "StoreSetting", "StoredLabel", "Told", "engine_of", "engine_ref", "origin", "plain", "refusal", "store_code",
           "store_kind", "stored_by", "stored_label", "told", "told_all"]
