"""Minimal Prometheus text exposition for the watchdog (Mission 39 lane I). Standard library only.

The watchdog deliberately imports nothing outside ``brain_nexus.analytics.watchdog`` (independent failure domain,
``test_watchdog_state``), so it does not use ``brain_nexus.infra.metrics``; this is the small gauge-only subset it
needs. Label values come from the reviewed watchdog config (service ids) and fixed state names only.
"""

from __future__ import annotations

import re

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _v(x: object) -> str:
    return _CTRL.sub("", str(x))[:120].replace("\\", "\\\\").replace('"', '\\"')


def render(families: list[tuple[str, str, list[tuple[dict[str, str], float]]]]) -> str:
    """``[(name, help, [(labels, value), ...]), ...]`` -> exposition text (gauges)."""
    out: list[str] = []
    for name, help_, samples in families:
        out += [f"# HELP {name} {help_}", f"# TYPE {name} gauge"]
        for labels, value in samples:
            lbl = "{" + ",".join(f'{k}="{_v(v)}"' for k, v in labels.items()) + "}" if labels else ""
            out.append(f"{name}{lbl} {value!r}" if isinstance(value, float) else f"{name}{lbl} {value}")
    return "\n".join(out) + "\n"
