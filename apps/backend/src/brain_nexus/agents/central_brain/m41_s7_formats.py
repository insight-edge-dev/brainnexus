"""Mission 41 S7 (sandbox, pre-T00): request formats that select the remaining RC4 A28 / A38 placements.

Each format names exactly one workflow step whose (role, capability, workflow) triple is an RC4 roleMapping of that
step's owner (frozen RC4 tree, ``roleMappings`` and ``workflows[...].steps[i].owner``). The planner routes that step to
the variant capability only for this format and only on the listed planning platforms; every other format, and the
default plan, keeps today's selection (pinned explicitly with ``setdefault``, so an existing pin never moves). The
variant receives the inputs its default capability receives (planner.VARIANT_DEFAULTS; the step builders are
unchanged) plus a few facts the run already holds (service S7 block), and returns the default's output model or a
subclass of it, so every downstream step consumes it unchanged (skills_m41_s7).

How a client selects a format: ``POST /sandbox/v1/brain/executions`` ``format`` (W08 / W09 / W10 / W12); a typed
``variant`` field on the workflow's own endpoint otherwise (W04 manual evidence, W11 articles, W13 SEO diagnostics,
W16 / W17 / W18 analytics).

Pure data: the planner imports this module, so it imports nothing from the Central Brain.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class S7Variant:
    fmt: str  # request format (ObjectiveRequest.format, normalized lower case)
    workflow_id: str
    step: int
    role_id: str  # the step owner (T03 receiver)
    capability_id: str  # the variant capability
    default_capability_id: str  # today's selection for the step (pinned)
    base_format: str | None  # the format the workflow's builders use (W10 creative profiles), None: not format-bound
    platforms: tuple[str, ...]  # planning platforms (Planner.route ``platform``)
    entry: str  # how a client selects it


VARIANTS: tuple[S7Variant, ...] = (
    # A28 C036 Platform-format adaptation on the YouTube metadata step (default C027)
    S7Variant("short_video_platform_adaptation", "W09", 6, "A28", "C036", "C027", None, ("youtube",),
              "POST /sandbox/v1/brain/executions format"),
    S7Variant("long_video_platform_adaptation", "W08", 6, "A28", "C036", "C027", None, ("youtube",),
              "POST /sandbox/v1/brain/executions format"),
    # A28 C027 Hashtag and keyword metadata on the package / native payload / distribution step (default C036)
    S7Variant("carousel_keyword_metadata", "W10", 5, "A28", "C027", "C036", "carousel", ("whatsapp", "youtube"),
              "POST /sandbox/v1/brain/executions format"),
    S7Variant("static_post_keyword_metadata", "W10", 5, "A28", "C027", "C036", "static_post", ("whatsapp", "youtube"),
              "POST /sandbox/v1/brain/executions format"),
    S7Variant("message_keyword_metadata", "W12", 3, "A28", "C027", "C036", None, ("whatsapp",),
              "POST /sandbox/v1/brain/executions format"),
    S7Variant("article_keyword_metadata", "W11", 6, "A28", "C027", "C036", None, ("article",),
              "POST /sandbox/v1/articles variant"),
    # A38 C048 Metric definition registry (default C079 on W13, C127 on W17)
    S7Variant("followup_metric_definitions", "W13", 6, "A38", "C048", "C079", None, ("seo",),
              "POST /sandbox/v1/seo-diagnostics/runs variant"),
    S7Variant("funnel_metric_definitions", "W17", 3, "A38", "C048", "C127", None, ("analytics",),
              "POST /sandbox/v1/analytics/attribution variant"),
    # A38 C127 First-party content interaction (default C048 on W16 / W18)
    S7Variant("first_party_interaction_facts", "W16", 3, "A38", "C127", "C048", None, ("analytics",),
              "POST /sandbox/v1/analytics/metrics variant"),
    S7Variant("first_party_interaction_signal", "W18", 1, "A38", "C127", "C048", None, ("analytics",),
              "POST /sandbox/v1/analytics/optimizations variant"),
    # A38 C062 / C103 on the W04 coverage update (default C048); each on its own channel platform only
    S7Variant("youtube_search_diagnostics", "W04", 3, "A38", "C062", "C048", None, ("youtube",),
              "POST /sandbox/v1/evidence/manual variant"),
    S7Variant("whatsapp_channel_performance", "W04", 3, "A38", "C103", "C048", None, ("whatsapp",),
              "POST /sandbox/v1/evidence/manual variant"),
)
BY_FORMAT: dict[str, S7Variant] = {v.fmt: v for v in VARIANTS}
BASE_FORMAT: dict[str, str] = {v.fmt: v.base_format for v in VARIANTS if v.base_format is not None}
# the typed ``variant`` values each request model accepts (Literal values in contracts / sandbox models / b6f_params)
MANUAL_EVIDENCE_VARIANTS = ("youtube_search_diagnostics", "whatsapp_channel_performance")
ARTICLE_VARIANTS = ("article_keyword_metadata",)
ANALYTICS_VARIANT_WORKFLOW = {"funnel_metric_definitions": "W17", "first_party_interaction_facts": "W16",
                              "first_party_interaction_signal": "W18"}


def variant_for(fmt: str | None) -> S7Variant | None:
    return BY_FORMAT.get((fmt or "").strip().lower())


def variant_steps(workflow_id: str) -> dict[tuple[int, str], tuple[S7Variant, ...]]:
    """(step, capability) -> the S7 variants of one workflow (W10 has two per step, one per base format)."""
    out: dict[tuple[int, str], tuple[S7Variant, ...]] = {}
    for v in VARIANTS:
        if v.workflow_id == workflow_id:
            out[(v.step, v.capability_id)] = out.get((v.step, v.capability_id), ()) + (v,)
    return out


__all__ = ["ANALYTICS_VARIANT_WORKFLOW", "ARTICLE_VARIANTS", "BASE_FORMAT", "BY_FORMAT", "MANUAL_EVIDENCE_VARIANTS",
           "S7Variant", "VARIANTS", "variant_for", "variant_steps"]
