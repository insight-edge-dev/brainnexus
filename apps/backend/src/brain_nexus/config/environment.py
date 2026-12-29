"""The single configuration-source layer: which environment we are in and where each value comes from.

Every BRAIN NEXUS process (API, workers, watchdog, scripts) resolves configuration through this module.
No other module parses env files.

Environments (``BN_ENV``):

* ``development`` (alias ``dev``, the default): local machine; may read local files.
* ``staging`` / ``production``: values are injected by the deployment platform or secret manager;
  **no file is ever read**.
* ``test``: automated tests; only the explicitly named throwaway compose file (``BN_COMPOSE_ENV_FILE``) is read.

``BN_CONFIG_FILES=0`` turns off the root ``.env`` and ``.local/provider.env`` layers (the test harness sets it).

Precedence (highest first), development only for the file layers:

1. Explicit runtime environment variables (the process environment, including what ``./dev.sh`` exports).
2. The root ``.env`` (repository root, git-ignored).
3. Legacy local files: ``.local/provider.env`` (Batch 5), then the compose ``infra/compose/.env``
   (Postgres admin values only).
4. Safe, non-secret defaults (in ``settings.py``).

Values from layers 2 and the legacy ``provider.env`` are exported into ``os.environ`` only for names that are
not already set. Adapters read a credential by its env-var *name* at construction, so the runtime layer
always wins. The compose layer is read but never exported.
Nothing here logs or returns a value: reports carry names and sources only.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

# Monorepo layout: apps/backend/src/brain_nexus/config/environment.py -> repo root is parents[5].
# Container image layout (apps/backend/Dockerfile): /app/src/brain_nexus/config/environment.py has no apps/ level;
# the backend root /app is the root there (it holds infra/watchdog). B9-6: parents[5] raised IndexError in the image.
_HERE = Path(__file__).resolve()
REPO_ROOT = _HERE.parents[5] if _HERE.parents[4].name == "apps" else _HERE.parents[3]

DEVELOPMENT, STAGING, PRODUCTION, TEST = "development", "staging", "production", "test"
ENVIRONMENTS = (DEVELOPMENT, STAGING, PRODUCTION, TEST)
ALIASES = {"dev": DEVELOPMENT, "development": DEVELOPMENT, "staging": STAGING, "production": PRODUCTION,
           "test": TEST}
DEPLOYED = frozenset({STAGING, PRODUCTION})

# Mission 38 (K-S1): a deployment image is stamped at build time (apps/backend/Dockerfile writes this root-owned
# file). A runtime BN_ENV cannot remove it, so a production image can never be switched into development/test
# (where the dev-token authenticator and local files exist) by an environment override.
IMAGE_PROFILE_FILE = Path("/etc/brain-nexus/image-profile")


def image_profile(path: Path | None = None) -> str:
    """``production`` for a stamped deployment image, else ``""`` (local checkouts, test runs)."""
    f = IMAGE_PROFILE_FILE if path is None else path
    try:
        return f.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return ""


def refuse_dev_env_in_production_image(env: str, profile: str | None = None) -> None:
    """Fail closed: a production-profile image only runs as staging or production."""
    prof = image_profile() if profile is None else profile
    if prof == "production" and env not in DEPLOYED:
        raise ConfigError(f"this is a production image; BN_ENV={env} is refused (only staging or production)")

ROOT_ENV_FILE = ".env"
LEGACY_PROVIDER_ENV_FILE = ".local/provider.env"
LEGACY_COMPOSE_ENV_FILE = "infra/compose/.env"
# Only these keys are taken from the compose file (it also holds object-store admin secrets the app never needs).
COMPOSE_KEYS = frozenset({"POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_PORT"})

NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")


class ConfigError(RuntimeError):
    """Configuration is missing, malformed or unsafe. Messages name keys, never values."""


def canonical_env(raw: str | None) -> str:
    value = (raw or "dev").strip().lower()
    if value not in ALIASES:
        raise ConfigError(f"BN_ENV={value!r} is not one of {sorted(ALIASES)}")
    return ALIASES[value]


def installed_as(environ: Mapping[str, str] | None = None) -> str:
    """The kind of server this installation began as. Production rules may have been put on a staging server later
    (``infra/deploy/host/promote.example.sh``, which leaves ``BN_INSTALLED_AS=staging``). What outlives that switch under a name with the kind
    of the server in it (the sealed provider keys, the files at the managed media store) keeps its first name. No right depends on it."""
    e = os.environ if environ is None else environ
    env, first = canonical_env(e.get("BN_ENV")), (e.get("BN_INSTALLED_AS") or "").strip().lower()
    if not first or first == env:
        return env
    if (first, env) != (STAGING, PRODUCTION):
        raise ConfigError("BN_INSTALLED_AS says only that a production server began as staging")
    return first


def parse_env_file(path: Path) -> dict[str, str]:
    """``NAME=value`` lines; ``#`` comments; optional ``export``; matching outer quotes stripped. No expansion."""
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            raise ConfigError(f"{path.name}:{n}: expected NAME=value")
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if not NAME.match(name):
            raise ConfigError(f"{path.name}:{n}: invalid variable name")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        out[name] = value
    return out


@dataclass(frozen=True)
class Layer:
    name: str
    values: Mapping[str, str] = field(repr=False)
    exported: bool = False


@dataclass(frozen=True)
class ConfigSources:
    """The resolved environment and its layers (highest precedence first)."""

    env: str
    layers: tuple[Layer, ...]
    files_read: tuple[str, ...] = ()

    def get(self, key: str, default: str | None = None) -> str | None:
        for layer in self.layers:
            v = layer.values.get(key)
            if v not in (None, ""):
                return v
        return default

    def source(self, key: str) -> str | None:
        for layer in self.layers:
            if layer.values.get(key) not in (None, ""):
                return layer.name
        return None

    def present(self, key: str) -> bool:
        return self.source(key) is not None

    @property
    def deployed(self) -> bool:
        return self.env in DEPLOYED


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def resolve_sources(environ: Mapping[str, str] | None = None, root: Path | None = None) -> ConfigSources:
    """Pure: build the layers without touching ``os.environ``."""
    env_map = os.environ if environ is None else environ
    explicit_root = root is not None
    root = REPO_ROOT if root is None else root
    env = canonical_env(env_map.get("BN_ENV"))
    refuse_dev_env_in_production_image(env)
    runtime = Layer("runtime", env_map)  # a live view: later changes to the process environment still win
    layers: list[Layer] = [runtime]
    files: list[str] = []
    # BN_CONFIG_FILES=0 (set by the test harness) disables the repository's local files, so a test that switches
    # to development never picks up a developer's real credentials. An explicit root (loader tests) still reads.
    local_files = explicit_root or env_map.get("BN_CONFIG_FILES", "1") != "0"

    if env == DEVELOPMENT and local_files:
        root_env = root / ROOT_ENV_FILE
        values = parse_env_file(root_env)
        if values:
            files.append(_rel(root_env, root))
            file_env = values.get("BN_ENV")
            if file_env is not None and canonical_env(file_env) != DEVELOPMENT:
                # A local file must never switch a process into staging/production.
                raise ConfigError("the root .env may only declare BN_ENV=development")
        layers.append(Layer("root .env", values, exported=True))
        legacy = root / LEGACY_PROVIDER_ENV_FILE
        legacy_values = parse_env_file(legacy)
        if legacy_values:
            files.append(_rel(legacy, root))
        layers.append(Layer("legacy .local/provider.env", legacy_values, exported=True))

    if env in (DEVELOPMENT, TEST):
        explicit = env_map.get("BN_COMPOSE_ENV_FILE")
        if env == TEST and not explicit:
            compose = None  # tests read only an explicitly named throwaway cluster file
        else:
            compose = Path(explicit) if explicit else root / LEGACY_COMPOSE_ENV_FILE
        if explicit and not compose.is_file():
            # Never carry on with the built-in default port: that ends in a connection timeout that explains nothing (D-55).
            raise ConfigError(f"BN_COMPOSE_ENV_FILE names a file that does not exist: {explicit}")
        if compose is not None:
            cvalues = {k: v for k, v in parse_env_file(compose).items() if k in COMPOSE_KEYS}
            if cvalues:
                files.append(_rel(compose, root))
            layers.append(Layer("legacy compose .env", cvalues))
    return ConfigSources(env=env, layers=tuple(layers), files_read=tuple(files))


_BOOTSTRAPPED: dict[str, ConfigSources] = {}


def bootstrap_environment(environ: MutableMapping[str, str] | None = None, root: Path | None = None,
                          *, refresh: bool = False) -> ConfigSources:
    """Resolve the layers and export file values for names the runtime environment does not set.

    Idempotent per (environment mapping, root). Staging, production and test export nothing.
    """
    target = os.environ if environ is None else environ
    key = f"{id(target)}:{root or REPO_ROOT}"
    if not refresh and key in _BOOTSTRAPPED and _BOOTSTRAPPED[key].env == canonical_env(target.get("BN_ENV")):
        return _BOOTSTRAPPED[key]
    sources = resolve_sources(target, root)
    for layer in sources.layers[1:]:
        if not layer.exported:
            continue
        for name, value in layer.values.items():
            if value != "" and not target.get(name):
                target[name] = value
    _BOOTSTRAPPED[key] = sources
    return sources

