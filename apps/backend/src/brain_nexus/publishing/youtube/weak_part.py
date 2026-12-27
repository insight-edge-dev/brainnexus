"""A weak figure, the part of that version it speaks about, and one limited test of it (Mission 45, TR12-03; PROPOSED).

A figure is weak when it is at most ``WEAK`` of the middle value of enough comparable videos (same channel, format and days). It names one
part of exactly the version that went out:

* time watched on average: the **opening**. Not asked of a video that is itself shorter than the middle time watched.
* views: what is seen before the click, the **picture** of a long video that has one, otherwise the **title**.

Out of it comes one test, never two: this part differs, everything else stays, a fixed number of videos and days, and one figure. It is written as
a plan of ``memory.experiments``: a person says what the other version is, another person approves it, and chance has to be beaten. A figure names
no cause. Nothing is planned, changed or put forward here.
"""

from __future__ import annotations

from typing import Any

WEAK = 0.75  # PROPOSED: three quarters of the middle value
PARTS = {"opening": "the opening", "picture": "the cover picture", "title": "the title"}
SAID = {"average_view_duration_seconds": "It was watched for {v} seconds on average; the middle value of {n} comparable videos is {m} seconds.",
        "views": "It was seen {v} times; the middle value of {n} comparable videos is {m}."}


def _part(metric: str, x: dict[str, Any]) -> str:
    return "opening" if metric == "average_view_duration_seconds" else "picture" if x["format"] == "long_video" and x["version"]["cover_sha256"] else "title"


def weakest(x: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
    """The one weak figure that is looked at first. How long it was watched is closest to the version itself, so it comes before the views."""
    seen = {c["metric"]: c for c in x["context"]}
    for metric in SAID:
        c = seen.get(metric)
        if c is None or c["place"] is None or not c["median"] or c["value"] > WEAK * c["median"]:
            continue
        if metric == "average_view_duration_seconds" and x["seconds"] is not None and x["seconds"] <= c["median"]:
            continue  # a shorter video cannot be watched for longer: this is its length, not its opening
        return c, _part(metric, x)
    return None


def weak(x: dict[str, Any], *, account_id: str, brand_id: str, days: int) -> dict[str, Any] | None:
    from brain_nexus.memory.experiments import FEWEST, VARIABLES

    if x["state"] != "measured" or (got := weakest(x)) is None:
        return None
    c, part = got
    v, name = x["version"], PARTS[part]
    words = {"title": x["title"], "opening": v["opening"], "picture": None}[part]
    file = {"title": None, "opening": v["file_sha256"], "picture": v["cover_sha256"]}[part]
    return {
        "metric": c["metric"], "value": c["value"], "median": c["median"], "of": c["of"], "part": part, "part_label": VARIABLES[part],
        "version": v["number"], "version_sha256": v["sha256"], "words": words, "file_sha256": file,
        "text": f"{SAID[c['metric']].format(v=f'{c['value']:g}', n=c['of'], m=f'{c['median']:g}')} This figure speaks about {name} of version {v['number']}. Why it is low is"
                " not known: videos differ in more than one thing.",
        "test": {"account_id": account_id, "brand_id": brand_id, "format": x["format"], "variable": part, "metric": c["metric"], "window_days": days, "pieces_per_version": FEWEST,
                 "version_a": f"{name[0].upper()}{name[1:]} is made as before", "question": f"Does another way of making {name} change this figure in the first {days} days?"},
        "test_text": f"One test: only {name} differs. {FEWEST} videos as before and {FEWEST} with the other way, each counted for {days} days; then it ends. Everything else stays"
                     " as it is.",
        "status": "PROPOSED", "applied": False}


__all__ = ["PARTS", "WEAK", "weak", "weakest"]
