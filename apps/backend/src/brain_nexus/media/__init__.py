"""Creative and multimedia pipeline primitives (Batch 6 lane D, sandbox, pre-T00).

``inspect`` (stdlib header parsers), ``validation`` (rules from PROPOSED profiles), ``subtitles`` (SRT/VTT),
``timeline`` (storyboards, scene edits, composition manifests, pacing, spec transformation), ``rights``
(provenance; unknown licence blocks publication), ``store`` (content-addressed, tenant+brand scoped local store),
``preview`` (SVG contact sheet, PNG layout wireframe), ``provider_tasks`` (image/voiceover requests for the gateway;
real generation disabled), ``jobs`` (resumable idempotent steps, partial-asset cleanup).
Nothing in this package renders video or audio, calls a provider, or publishes.
"""
