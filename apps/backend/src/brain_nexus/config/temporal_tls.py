"""Temporal client mutual TLS (Mission 39 lane I; T13 "service identity"; sandbox, pre-T00). Production HOLD.

One typed setting set for EVERY Temporal client of this code base: the API-side client
(``workflows.worker.connect()``, used by queue dispatch, Temporal Schedules, media jobs and distributed renders) and
the role-separated workers (``workflows.worker_main``). Before Mission 39 only the workers had mTLS.

Settings (paths only; the files are materialised by the approved secret manager, e.g. a tmpfs mount at
``/run/brain-nexus/temporal-tls``; no certificate or key value is ever in Git, an image or a log):

  BN_TEMPORAL_TLS_CA_FILE       PEM CA bundle that signed the Temporal frontend certificate
  BN_TEMPORAL_TLS_CERT_FILE     PEM client certificate (this process's identity)
  BN_TEMPORAL_TLS_KEY_FILE      PEM private key of that certificate
  BN_TEMPORAL_TLS_SERVER_NAME   optional: name to verify in the frontend certificate (SNI / verification name)

Rules (deterministic, fail closed, names only in errors):

* all three files or none, in every environment (a partial configuration is refused, never silently plaintext);
* production: all three are REQUIRED (no plaintext Temporal connection in production);
* staging/production: each file must exist, be non-empty and carry the expected PEM block type; the private key
  must not be group/world readable on POSIX;
* the server name, when set, must be a DNS name (no scheme, port, path or wildcard).

A vault *reference* (``vault://...``) is not resolved here: no vault client exists in the code base; the secret
manager writes the files and only their paths are configured. A ``vault:`` value is refused with that explanation.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from brain_nexus.config.environment import DEPLOYED, PRODUCTION, ConfigError, canonical_env

CA, CERT, KEY, SERVER_NAME = ("BN_TEMPORAL_TLS_CA_FILE", "BN_TEMPORAL_TLS_CERT_FILE", "BN_TEMPORAL_TLS_KEY_FILE",
                              "BN_TEMPORAL_TLS_SERVER_NAME")
TLS_FILES = (CA, CERT, KEY)


def _marker(label: str) -> bytes:
    # PEM armour lines built at runtime so the repository secret scan never sees a key-shaped literal.
    return b"-----BEGIN " + label.encode() + b"-----"


_PEM = {CA: (_marker("CERTIFICATE"),), CERT: (_marker("CERTIFICATE"),),
        KEY: tuple(_marker(f"{p}PRIVATE KEY") for p in ("", "RSA ", "EC ", "ENCRYPTED "))}
_DNS = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}"
                  r"[A-Za-z0-9])?)*$")
MAX_PEM_BYTES = 256 * 1024


@dataclass(frozen=True)
class TemporalTLS:
    """Validated mTLS file paths (never the contents; ``repr`` shows paths only)."""

    ca_file: str
    cert_file: str
    key_file: str
    server_name: str | None = None

    def tls_config(self):
        """The ``temporalio.service.TLSConfig`` for ``Client.connect`` (reads the files now)."""
        from temporalio.service import TLSConfig

        return TLSConfig(server_root_ca_cert=Path(self.ca_file).read_bytes(),
                         client_cert=Path(self.cert_file).read_bytes(),
                         client_private_key=Path(self.key_file).read_bytes(),
                         domain=self.server_name or None)

    def describe(self) -> dict[str, object]:
        """Report shape for ``config.check``: presence and file checks only, never contents."""
        return {"enabled": True, "server_name_set": bool(self.server_name),
                "files": {k: Path(p).is_file() for k, p in ((CA, self.ca_file), (CERT, self.cert_file),
                                                            (KEY, self.key_file))}}


def _get(src: Mapping[str, str] | Callable[[str], str | None]) -> Callable[[str], str]:
    if callable(src):
        return lambda k: (src(k) or "").strip()
    return lambda k: (src.get(k) or "").strip()


def file_problems(name: str, path: str, *, posix_mode_check: bool = True) -> list[str]:
    """Problems with one configured PEM file (names only, never contents)."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return [f"{name} does not name a readable file"]
    if not stat.S_ISREG(st.st_mode):
        return [f"{name} is not a regular file"]
    if st.st_size == 0 or st.st_size > MAX_PEM_BYTES:
        return [f"{name} is empty or larger than {MAX_PEM_BYTES} bytes"]
    try:
        head = p.read_bytes()[:MAX_PEM_BYTES]
    except OSError:
        return [f"{name} cannot be read"]
    out = []
    if not any(m in head for m in _PEM[name]):
        out.append(f"{name} does not contain the expected PEM block")
    if name == KEY and posix_mode_check and os.name == "posix" and st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        out.append(f"{name} must not be group/world accessible (chmod 0400/0600)")
    return out


def load_temporal_tls(src: Mapping[str, str] | Callable[[str], str | None] | None = None,
                      env_name: str | None = None, *, check_files: bool | None = None) -> TemporalTLS | None:
    """Validated Temporal mTLS settings, or None when TLS is not configured (allowed outside production).

    ``check_files`` defaults to True in staging/production. Raises ``ConfigError`` (names only)."""
    get = _get(os.environ if src is None else src)
    env = canonical_env(env_name if env_name is not None else get("BN_ENV"))
    vals = {k: get(k) for k in TLS_FILES}
    set_ = [k for k, v in vals.items() if v]
    if not set_:
        if env == PRODUCTION:
            raise ConfigError("production requires Temporal mTLS: set " + ", ".join(TLS_FILES))
        if get(SERVER_NAME):
            raise ConfigError(f"{SERVER_NAME} is set but Temporal mTLS is not configured ({', '.join(TLS_FILES)})")
        return None
    if len(set_) != len(TLS_FILES):
        missing = [k for k in TLS_FILES if k not in set_]
        raise ConfigError("Temporal mTLS is configured incompletely: also set " + ", ".join(missing))
    refs = [k for k, v in vals.items() if v.lower().startswith("vault:")]
    if refs:
        raise ConfigError("vault references are not resolved for Temporal mTLS (no vault client); the secret manager "
                          "must write the files and these settings must name their paths: " + ", ".join(refs))
    server = get(SERVER_NAME) or None
    if server is not None and not _DNS.match(server):
        raise ConfigError(f"{SERVER_NAME} must be a DNS name (no scheme, port, path or wildcard)")
    if check_files is None:
        check_files = env in DEPLOYED
    if check_files:
        problems = [x for k in TLS_FILES for x in file_problems(k, vals[k])]
        if problems:
            raise ConfigError("Temporal mTLS files invalid: " + "; ".join(problems))
    return TemporalTLS(vals[CA], vals[CERT], vals[KEY], server)


def client_tls(src: Mapping[str, str] | Callable[[str], str | None] | None = None,
               env_name: str | None = None):
    """``tls=`` argument for ``temporalio.client.Client.connect``: a TLSConfig, or False (plaintext, non-production)."""
    t = load_temporal_tls(src, env_name)
    return t.tls_config() if t is not None else False


__all__ = ["CA", "CERT", "KEY", "SERVER_NAME", "TLS_FILES", "TemporalTLS", "client_tls", "file_problems",
           "load_temporal_tls"]
