"""Creative production: briefs, Creative DNA, layered composition, QC and bounded repair.

Mission 41 Lane C (operator-approved beyond RC4; sandbox, pre-T00). Operator items OP-07 (Creative DNA), OP-11 (real
provider content only through the gateway and the guarded activation records), OP-13 (previews and playback, synthetic
vs real labelled), OP-16 (deterministic + AI-assisted QC, bounded repair, cost and retry limits, human acceptance as a
separate step) and OP-17 (isolation, compliance, budget, approvals) from ``docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md``.
None of this is an RC4 requirement and nothing here changes an RC4 control.

* ``brief``     structured creative brief per content item, batch variation, near-duplicate design check;
* ``dna``       Creative DNA insights from eligible (permission-recorded, unrevoked) research references only;
* ``finance``   verified calculations: the only numbers a chart or a figure layer may show;
* ``design`` / ``palette`` / ``fonts``  layout families, compositions, palettes, type scales, pinned open fonts;
* ``html`` / ``render``  escaped HTML layers rendered by one Chromium session per job (network blocked);
* ``motion``    layered scene timelines (artwork, typography, charts, lower thirds, presenter) -> FFmpeg;
* ``produce``   the ``creative_render`` media job (statics, carousels, thumbnails, motion, Shorts, presenter, hybrid,
                long-form, scripts and captions), aspect variants with safe zones, validation, rights, package;
* ``qc`` / ``repair``  weighted rubric with mandatory HOLD overrides; component-first bounded repair.

Every output of this lane is synthetic (mock provider, sandbox template) and publish BLOCKED. Nothing here marks
content commercially accepted: that is a separate, independent human step.
"""

LANE = "Mission 41 Lane C (operator-approved beyond RC4)"
LANE_ID = "m41-lc"

__all__ = ["LANE", "LANE_ID"]
