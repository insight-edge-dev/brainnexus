"""Secret-like value detection and redaction (deterministic, no dependencies).

Used at the API boundary (a request that carries something that looks like a raw credential is refused
before anything is stored, hashed or logged) and again inside the W23 security steps (defence in depth:
every step output is scanned before it is recorded). A finding never includes the matched text: only
its kind and the field it was found in.

The patterns are heuristics for the sandbox, not a complete secret scanner: they cover the common
``key=value`` forms, bearer tokens, PEM private keys, well-known provider key prefixes, JSON Web Tokens
and long mixed-case alphanumeric runs. Credentials are only ever handled as vault *references*
(``vault://...``), which never match.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "[REDACTED]"
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("key_value_secret", re.compile(
        r"(?i)\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|client[_-]?secret|secret[_-]?key"
        r"|password|passwd|pwd|private[_-]?key)\b\s*[:=]\s*\S+")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{16,}=*")),
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("provider_key_prefix", re.compile(
        r"\b(?:sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|gh[ousr]_[A-Za-z0-9]{20,}"
        r"|xox[abposr]-[A-Za-z0-9\-]{10,}|AIza[0-9A-Za-z_\-]{30,}|ya29\.[0-9A-Za-z_\-]{20,})")),
    ("json_web_token", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("url_credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.\-]*://[^\s/:@]+:[^\s/@]+@")),
)
# A long run that mixes upper case, lower case and digits looks like a token; hex digests (lower case
# only) and ordinary words do not match.
_LONG_RUN = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")


def _mixed(run: str) -> bool:
    return any(c.isupper() for c in run) and any(c.islower() for c in run) and any(c.isdigit() for c in run)


def secret_kinds(text: str) -> tuple[str, ...]:
    """Kinds of secret-like content in ``text`` (empty when none). Never returns the match itself."""
    if not text:
        return ()
    kinds = [k for k, p in _PATTERNS if p.search(text)]
    if any(_mixed(m.group(0)) for m in _LONG_RUN.finditer(text)):
        kinds.append("high_entropy_token")
    return tuple(dict.fromkeys(kinds))


def redact(text: str) -> str:
    """``text`` with every secret-like span replaced by ``[REDACTED]``."""
    if not text:
        return text
    out = text
    for _, p in _PATTERNS:
        out = p.sub(REDACTED, out)
    return _LONG_RUN.sub(lambda m: REDACTED if _mixed(m.group(0)) else m.group(0), out)


def scan(obj: Any, path: str = "$") -> list[dict[str, str]]:
    """Walk a JSON-like value; one finding ``{"path", "kind"}`` per secret-like string (keys included)."""
    found: list[dict[str, str]] = []
    if isinstance(obj, str):
        found.extend({"path": path, "kind": k} for k in secret_kinds(obj))
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            found.extend({"path": f"{path}.{k}", "kind": kind} for kind in secret_kinds(str(k)))
            found.extend(scan(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(scan(v, f"{path}[{i}]"))
    return found


def first_secret_field(fields: Iterable[tuple[str, str | None]]) -> str | None:
    """Name of the first field whose value looks like a raw secret (for a refusal message)."""
    return next((name for name, value in fields if value and secret_kinds(value)), None)


__all__ = ["REDACTED", "secret_kinds", "redact", "scan", "first_secret_field"]
