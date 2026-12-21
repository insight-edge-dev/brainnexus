"""Actual cost from provider-reported usage (Batch 8 lane A; sandbox, pre-T00). Authorizes nothing.

Replaces ``gateway_policy.actual_cost`` on the gateway's settle path because that function

* ignored ``RateSnapshot.unit``: a ``1k_tokens`` rate was multiplied by raw token counts (a 1000x over-statement),
* had no notion of cached input or reasoning output.

Rules (OpenAI docs, AI-read 2026-12-20, see ``docs/sandbox/B8_A_openai_verification.md``):

* ``cached_input_units`` is a subset of ``input_units``; it is costed at ``cached_input_microcredits_per_unit`` when
  the rate has one, else at the full input rate (upper bound).
* ``cache_write_units`` (prompt-cache writes; billed ABOVE the input rate, e.g. gpt-6-luna input 0.10 vs cache writes
  0.125 USD/1M) is a subset of ``input_units``; costed at ``cache_write_microcredits_per_unit``. When writes are
  reported and the rate has no cache-write price, the cost is UNKNOWN (``None``).
* ``reasoning_units`` is a subset of ``output_units`` and is billed as output tokens ("billed as output tokens",
  guides/reasoning), so it adds nothing on top of ``output_units``.
* Inconsistent usage (a subset larger than its total, a negative or missing total) => ``None`` (UNKNOWN): the
  gateway then keeps the reserved estimate, never 0.
* ``1k_tokens``: each billed bucket is rounded **up** to the next 1000 (never under-states).
* Final mission fm-2-ai: ``audio_output_units`` (subset of output) is costed at ``audio_output_microcredits_per_unit``
  (UNKNOWN without one); a real (non-synthetic) per-image rate is a ceiling, so image cost is UNKNOWN here and the
  gateway keeps the reserved ceiling (ESTIMATED) until reconciliation.
"""

from __future__ import annotations

import math

from brain_nexus.connectors.provider_types import RateSnapshot, Usage

_TOKEN_UNITS = ("token", "1k_tokens")


def _scaled(units: int, unit: str) -> int:
    return math.ceil(units / 1000) if unit == "1k_tokens" else units


def actual_cost(u: Usage, rate: RateSnapshot | None) -> int | None:
    """Cost in microcredits of reported usage at ``rate``; ``None`` = cannot be determined (fail closed)."""
    if rate is None or u.input_units is None or u.output_units is None:
        return None
    if u.input_units < 0 or u.output_units < 0:
        return None
    # Final mission fm-2-ai: a real per-image rate is a CEILING (GPT image models are token-priced; the provider
    # reports tokens, not images). The actual cost is not derivable here: None keeps the reserved ceiling
    # (cost_status ESTIMATED) until the billing approver reconciles it against the usage export.
    if rate.unit == "image" and rate.source != "SYNTHETIC":
        return None
    # 2026-12-21 (HeyGen lane): a real per-second video rate is a bound too. HeyGen reports no per-request charge and
    # its rounding is not published, so the reserved bound is kept (ESTIMATED) until the billing approver reconciles
    # it against the wallet / usage export (``ProviderGateway.reconcile``).
    if rate.unit == "second" and rate.source != "SYNTHETIC":
        return None
    audio = u.audio_output_units or 0
    if audio > u.output_units:
        return None
    if audio and rate.audio_output_microcredits_per_unit is None:
        return None  # audio output reported but no audio price: UNKNOWN (never priced at the cheaper text rate)
    cached = u.cached_input_units or 0
    writes = u.cache_write_units or 0
    reasoning = u.reasoning_units or 0
    if cached + writes > u.input_units or reasoning > u.output_units:
        return None
    i_rate, o_rate = rate.input_microcredits_per_unit, rate.output_microcredits_per_unit
    if (u.input_units and i_rate is None) or (u.output_units and o_rate is None):
        return None
    i_rate, o_rate = i_rate or 0, o_rate or 0
    if rate.unit in _TOKEN_UNITS:
        c_rate = rate.cached_input_microcredits_per_unit
        if c_rate is None:
            c_rate = i_rate  # no discount configured: cost cached input at the full input rate (upper bound)
        if c_rate > i_rate:
            return None  # a "discount" above the input rate is a misconfiguration: fail closed
        w_rate = rate.cache_write_microcredits_per_unit
        if writes and w_rate is None:
            return None  # cache writes cost more than input and no price is configured: UNKNOWN
        fresh = u.input_units - cached - writes
        a_rate = rate.audio_output_microcredits_per_unit
        if a_rate is not None and u.audio_output_units is None and u.output_units:
            o_rate = max(o_rate, a_rate)  # audio split not reported: price every output unit at the higher rate
        out_cost = _scaled(u.output_units - audio, rate.unit) * o_rate + (
            _scaled(audio, rate.unit) * (a_rate or 0) if audio else 0)
        return (_scaled(fresh, rate.unit) * i_rate + _scaled(cached, rate.unit) * c_rate
                + (_scaled(writes, rate.unit) * (w_rate or 0) if writes else 0)
                + out_cost)
    return u.input_units * i_rate + u.output_units * o_rate


__all__ = ["actual_cost"]
