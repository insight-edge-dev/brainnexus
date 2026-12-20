"""End-to-end product scenarios over the existing sandbox API (Batch 7 lane H; sandbox, pre-T00).

Four scenarios (WhatsApp educational W06, YouTube Shorts W09, YouTube long-form W08, static creative W10) chain the
existing endpoints stage by stage and write usable sandbox artifacts (copy, scripts, subtitles, previews) to a
caller-chosen directory. Every stage is recorded PASS / HELD / BLOCKED / FAILED with its reason; no gate is weakened
to make a stage pass. Nothing here publishes, spends or calls a real provider: it only drives the sandbox API.

Seams switched by main at integration (kept tiny on purpose):
* ``render_adapter``    stage 8, today the Batch 6 previews (SVG storyboard, PNG wireframe, SRT/VTT); Lane C later.
* ``retrieval_adapter`` stage 2, today ``GET /sandbox/v1/memory/search`` + the plan's knowledge refs; Lane F later.
* ``claims_adapter``    stage 5, today the deterministic ``brain_financial_claims`` fallback; Lane A gateway later.
"""

from brain_nexus.scenarios.records import ScenarioReport, StageRecord, StageStatus  # noqa: F401
# runner imported lazily by callers (brain_nexus.scenarios.runner)
