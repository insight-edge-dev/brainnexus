"""Is a person at work here? The marks AI coding agents and CI leave in the environment of the programs they start.

One list for the commands a person types (``scripts/openai_activation.human_guard``) and for every paid start and order of a
client's content (``connectors.client_spend``): a program that such a session started never spends money.
"""

from __future__ import annotations

from collections.abc import Mapping

AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED",
                 "CURSOR_AGENT", "AIDER_MODEL", "GITHUB_ACTIONS", "CI")


def is_agent_session(environ: Mapping[str, str]) -> bool:
    return any(environ.get(m) for m in AGENT_MARKERS)


__all__ = ["AGENT_MARKERS", "is_agent_session"]
