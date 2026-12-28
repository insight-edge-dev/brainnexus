"""Central Brain script -> presenter video tasks (home lane B, 2026-12-21, sandbox, pre-T00).

The script that the Central Brain draft/script stage produced (OpenAI in real mode, the mock provider in the sandbox)
feeds the presenter task DIRECTLY -- but only after the deterministic financial-claim validation and the deterministic
content policy have run on exactly that text. Deterministic code decides; no model output can open this gate.

Gate (``presenter_script_gate``):
  * no claims report for the script                                -> REFUSED ``SCRIPT_UNVALIDATED``
  * the report was computed on different text (sha mismatch)        -> REFUSED ``SCRIPT_UNVALIDATED``
  * any claim PROHIBITED or CONTRADICTED                            -> REFUSED ``SCRIPT_BLOCKED``
  * any content-policy finding of severity BLOCK                    -> REFUSED ``SCRIPT_BLOCKED``
  * the run's review did not hold for human approval (or is absent) -> REFUSED ``SCRIPT_UNREVIEWED``
  * otherwise READY. UNVERIFIED / UNSUPPORTED claims do NOT block the render (the clip stays publish BLOCKED, rights
    UNKNOWN, and the human approval of the run still decides); they are counted in ``claims_pending_human``.
    Decision recorded as ADR-0061 (PROPOSED): rendering a draft is not publishing it.

Chunking: each chunk is <= min(5,000 chars (HeyGen v3 script limit), the clip-duration ceiling converted to characters
with the same conservative rate as the cost bound), split at sentence boundaries where possible, and at most
``max_clips`` chunks are returned -- a longer script is REFUSED ``SCRIPT_TOO_LONG`` (never silently truncated).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Mapping
from typing import Any

from brain_nexus.media.video_tasks import DEFAULT_MAX_CLIP_S, MAX_SCRIPT_CHARS, MIN_CHARS_PER_S, PADDING_S

BLOCKING_VERDICTS = frozenset({"PROHIBITED", "CONTRADICTED"})
PENDING_VERDICTS = frozenset({"UNVERIFIED", "UNSUPPORTED"})
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def normalize(text: str) -> str:
    return " ".join(str(text or "").split())


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_limit(*, max_clip_s: int = DEFAULT_MAX_CLIP_S, speed: float = 1.0, billing_increment_s: int = 60) -> int:
    """Largest script length whose conservative duration bound still fits ``max_clip_s`` (and HeyGen's 5,000)."""
    if max_clip_s < PADDING_S + 1:
        raise ValueError("max_clip_s too small")
    whole = (max_clip_s // billing_increment_s) * billing_increment_s or max_clip_s
    return max(1, min(MAX_SCRIPT_CHARS, math.floor((whole - PADDING_S) * MIN_CHARS_PER_S * speed)))


def chunk_script(text: str, limit: int) -> list[str]:
    """Split at sentence boundaries; a single sentence longer than ``limit`` is split at word boundaries."""
    text = normalize(text)
    if not text:
        return []
    out: list[str] = []
    cur = ""
    for sent in _SENTENCE.split(text):
        pieces = [sent]
        if len(sent) > limit:
            pieces, w = [], ""
            for word in sent.split(" "):
                while len(word) > limit:  # pathological unbroken token
                    if w:
                        pieces.append(w)
                        w = ""
                    pieces.append(word[:limit])
                    word = word[limit:]
                cand = f"{w} {word}".strip()
                if len(cand) > limit:
                    pieces.append(w)
                    w = word
                else:
                    w = cand
            if w:
                pieces.append(w)
        for p in pieces:
            cand = f"{cur} {p}".strip()
            if len(cand) > limit and cur:
                out.append(cur)
                cur = p
            else:
                cur = cand
    if cur:
        out.append(cur)
    return out


def presenter_script_gate(script: str, *, claims_report: Mapping[str, Any] | None,
                          validated_text: str | None, policy_findings: Iterable[Mapping[str, Any]] | None,
                          review_decision: str | None, max_clips: int = 3, max_clip_s: int = DEFAULT_MAX_CLIP_S,
                          speed: float = 1.0) -> dict[str, Any]:
    """READY with chunks, or REFUSED with reason codes. Pure and deterministic (no I/O)."""
    text = normalize(script)
    reasons: list[str] = []
    claims = list((claims_report or {}).get("claims") or [])
    verdicts: dict[str, int] = {}
    for c in claims:
        v = str(c.get("verdict") or "UNKNOWN")
        verdicts[v] = verdicts.get(v, 0) + 1
    if not text:
        reasons.append("SCRIPT_EMPTY: the script stage produced no text")
    if claims_report is None:
        reasons.append("SCRIPT_UNVALIDATED: no financial-claim validation report for this script")
    elif validated_text is None or sha(normalize(validated_text)) != sha(text):
        reasons.append("SCRIPT_UNVALIDATED: the claim validation ran on different text than the presenter script")
    if blocked := sorted(v for v in verdicts if v in BLOCKING_VERDICTS):
        reasons.append(f"SCRIPT_BLOCKED: claim verdict(s) {', '.join(blocked)}")
    pol = list(policy_findings) if policy_findings is not None else None
    if pol is None:
        reasons.append("SCRIPT_UNVALIDATED: the deterministic content policy did not run on the script")
    elif any(str(f.get("severity")) == "BLOCK" for f in pol):
        reasons.append("SCRIPT_BLOCKED: a blocking content-policy finding")
    if review_decision != "HOLD_FOR_HUMAN_APPROVAL":
        reasons.append(f"SCRIPT_UNREVIEWED: review decision {review_decision or 'absent'} (expected "
                       "HOLD_FOR_HUMAN_APPROVAL)")
    limit = chunk_limit(max_clip_s=max_clip_s, speed=speed)
    chunks = chunk_script(text, limit) if text else []
    if len(chunks) > max_clips:
        reasons.append(f"SCRIPT_TOO_LONG: {len(chunks)} chunk(s) of <= {limit} chars exceed the {max_clips}-clip "
                       "limit (never truncated)")
    out = {"decision": "REFUSED" if reasons else "READY", "reasons": reasons, "script_sha256": sha(text),
           "chars": len(text), "chunk_limit_chars": limit, "chunks": [] if reasons else chunks,
           "claims_report_sha256": (claims_report or {}).get("report_sha256"), "claim_verdicts": verdicts,
           "claims_pending_human": sum(n for v, n in verdicts.items() if v in PENDING_VERDICTS),
           "blocking_claims": [{"claim_id": c.get("claim_id"), "verdict": c.get("verdict"),
                                "text": str(c.get("text") or "")[:200], "reasons": list(c.get("reasons") or [])[:3]}
                               for c in claims if c.get("verdict") in BLOCKING_VERDICTS][:10],
           "source": "central_brain_script_stage"}
    return out


__all__ = ["presenter_script_gate", "chunk_script", "chunk_limit", "normalize", "BLOCKING_VERDICTS"]
