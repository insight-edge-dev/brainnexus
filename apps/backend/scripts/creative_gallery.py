"""Mission 43: make one reviewable sample of every creative content type, offline, and an index page to look at them.

    python scripts/creative_gallery.py --out <dir> [--only key,key] [--scale 1] [--list]

Every item goes through the same brief builder, renderer and quality check as the product; no provider is called and no
database is used. Pictures are the engine's own drawings, voices are guide tones and presenters are placeholders, all
labelled synthetic; figures in data items are labelled sample data. ``--out`` must be outside the repository.
Writes ``<dir>/<item>/…`` files, ``<dir>/results.json`` (score, verdict and every check that did not pass) and
``<dir>/index.html``. Exit 1 when an item fails to build or does not pass its quality check (a voiced video without
real narration is HELD by design and does not count as a failure).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

os.environ.setdefault("BN_CONFIG_FILES", "0")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brain_nexus.media.creative import brief as B  # noqa: E402
from brain_nexus.media.creative import dataset as D  # noqa: E402
from brain_nexus.media.creative import produce as P  # noqa: E402
from brain_nexus.media.creative import qc  # noqa: E402
from brain_nexus.media.render.pipelines import RenderContext  # noqa: E402
from brain_nexus.media.store import LocalAssetStore  # noqa: E402

T, BR = "tenant-gallery", "brand-gallery"
EXT = {"image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4", "audio/wav": "wav", "application/x-subrip": "srt",
       "text/vtt": "vtt", "application/json": "json", "text/plain": "txt", "text/markdown": "md"}


def _data(shape: Any, title: str, measure: str, unit: Any, rows: list[tuple[Any, ...]], market: bool = False
          ) -> D.DataRequest:
    day = date.today() - timedelta(days=1)
    return D.DataRequest(title=title, measure=measure, unit=unit, shape=shape, market=market,
                         source=D.DataSource(name="Sample feed", basis="sample", as_of=day, as_of_time="15:30 IST"),
                         rows=tuple(D.DataRow(label=r[0], value=r[1], previous=r[2] if len(r) > 2 else None)
                                    for r in rows))


def catalogue() -> dict[str, B.BriefRequest]:
    index = _data("snapshot", "Index close: sample session", "Closing level", "points",
                  [("Index A", 24812.35, 24708.1), ("Index B", 81440.2, 81690.75), ("Bank index", 52310.0, 52310.0),
                   ("Midcap index", 45120.6, 44871.15)], True)
    saving = _data("trend", "Household savings rate over eight years", "Savings rate", "percent",
                   [("2018", 20.1), ("2019", 19.6), ("2020", 22.7), ("2021", 20.4), ("2022", 18.9), ("2023", 18.4),
                    ("2024", 18.1), ("2025", 18.6)])
    spend = _data("compare", "Where monthly spending goes", "Share of spending", "percent",
                  [("Food and groceries", 31), ("Housing", 24), ("Transport", 14.5), ("Education", 11), ("Health", 8.5),
                   ("Other", 11)])
    promo = B.CopyOverride(
        script_ref="gallery-promo", headline="Your first class is on us", highlight="on us",
        hook="Your first class is on us",
        key_message="Join a live online class and see how our teachers work before you decide.",
        points=("Small groups: Every student gets time to ask.", "Live teachers: Real people, not recordings.",
                "Your schedule: Morning and evening classes."), takeaway="Pick a class that fits your week.")
    backup = B.CopyOverride(
        script_ref="gallery-tech", headline="Back up before you update", highlight="Back up",
        hook="One habit that saves a bad day",
        key_message="A copy made before an update turns a bad day into a short break.",
        points=("Copy: Keep one copy on another device.", "Test: Open a file from the copy.",
                "Update: Start only when the copy works."), takeaway="No copy, no update.",
        sources=("Sample IT handbook, 2025",))
    sleep = B.CopyOverride(
        script_ref="gallery-health", headline="A better night starts in the afternoon", highlight="in the afternoon",
        key_message="Daylight, movement and a steady bedtime help many people sleep better.",
        points=("Daylight: Spend time outside early.", "Movement: Walk after lunch.", "Rhythm: Keep one bedtime."),
        takeaway="Change one habit this week.")
    R = B.BriefRequest
    return {
        "social-static": R(topic="emergency fund", format_key="social_static", platform="whatsapp"),
        "educational-graphic": R(topic="diversification", format_key="educational_graphic", platform="whatsapp"),
        "educational-graphic-health": R(topic="Better sleep habits", format_key="educational_graphic",
                                        platform="whatsapp", copy_override=sleep, category="healthcare"),
        "market-education": R(topic="position sizing", format_key="market_education", platform="whatsapp"),
        "financial-infographic": R(topic="sip compounding", format_key="financial_infographic", platform="whatsapp"),
        "data-trend": R(topic="Household savings", format_key="data_visualization", platform="whatsapp",
                        dataset=saving),
        "data-comparison": R(topic="Monthly spending", format_key="data_visualization", platform="youtube",
                             dataset=spend, aspect="16:9"),
        "market-update": R(topic="Index close", format_key="market_update", platform="whatsapp", dataset=index),
        "concept-explainer": R(topic="support and resistance", format_key="concept_explainer", platform="whatsapp"),
        "brand-promo": R(topic="Free first class", format_key="brand_promo", platform="whatsapp",
                         copy_override=promo, category="education"),
        "carousel": R(topic="inflation", format_key="carousel", platform="whatsapp"),
        "carousel-technology": R(topic="Safe software updates", format_key="carousel", platform="whatsapp",
                                 copy_override=backup, category="technology"),
        "youtube-thumbnail": R(topic="expense ratio costs", format_key="youtube_thumbnail", platform="youtube"),
        "script-captions": R(topic="goal planning", format_key="script_captions", platform="youtube"),
        "motion-graphic": R(topic="inflation", format_key="motion_graphic", platform="whatsapp"),
        "faceless-short": R(topic="emergency fund", format_key="faceless_short", platform="youtube"),
        "presenter-short": R(topic="diversification", format_key="presenter_short", platform="youtube"),
        "hybrid-short": R(topic="sip compounding", format_key="hybrid_short", platform="youtube"),
        "longform-education": R(topic="expense ratio costs", format_key="longform_education", platform="youtube"),
    }


def make(key: str, req: B.BriefRequest, out: Path, scale: int) -> dict[str, Any]:
    t0 = time.time()
    brief = B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed="gallery").briefs[0]
    ctx = RenderContext(store=LocalAssetStore(out / "store"), tenant_id=T, brand_id=BR,
                        as_of=f"{date.today().isoformat()}T00:00:00Z", workdir=out / "work")
    res = P.produce_brief(ctx, brief, scale=scale)
    rep = qc.evaluate(brief, res, tenant_id=T, brand_id=BR)
    d = out / key
    d.mkdir(parents=True, exist_ok=True)
    files = []
    for i, a in enumerate(x for x in res["assets"] if not x["role"].startswith("layer")):  # layers are working files
        unit = "-" + re.sub(r"[^\w-]+", "_", a["unit_id"]) if a.get("unit_id") else ""
        name = f"{i:02d}-{a['role']}{unit}.{EXT.get(a['mime_type'].split(';')[0], 'bin')}"
        (d / name).write_bytes(ctx.store.get(T, BR, a["asset_sha256"]))
        files.append({"file": f"{key}/{name}", **{k: a.get(k) for k in ("role", "mime_type", "width", "height",
                                                                       "duration_ms", "asset_sha256")}})
    return {"key": key, "format": req.format_key, "platform": req.platform, "topic": req.topic,
            "headline": brief.units[0].headline, "score": rep.score, "verdict": rep.verdict,
            "reasons": list(rep.reasons), "not_passed": [c.model_dump(mode="json") for c in rep.checks
                                                         if not c.passed],
            "synthetic": res["synthetic"], "seconds": round(time.time() - t0, 1), "files": files}


def index_page(results: list[dict[str, Any]]) -> str:
    def media(f: dict[str, Any]) -> str:
        src = html.escape(f["file"])
        if f["mime_type"].startswith("image/"):
            return f'<a href="{src}"><img loading="lazy" src="{src}" alt="{html.escape(f["role"])}"></a>'
        if f["mime_type"] == "video/mp4":
            return f'<video controls preload="metadata" src="{src}"></video>'
        return f'<a class="file" href="{src}">{html.escape(f["file"].split("/")[-1])}</a>'

    cards = []
    for r in results:
        if "error" in r:
            cards.append(f'<section><h2>{html.escape(r["key"])}</h2><p>Failed: {html.escape(r["error"])}</p></section>')
            continue
        shown = [f for f in r["files"] if f["role"] in SHOWN] or r["files"][:1]
        rest = [f for f in r["files"] if f not in shown]
        cards.append(f'<section><h2>{html.escape(r["key"])}</h2><p>{html.escape(r["headline"])} · {r["format"]} · '
                     f'score {r["score"]:g} · {r["verdict"]}</p><div class="m">{"".join(map(media, shown))}</div>'
                     f'<details><summary>{len(rest)} supporting files</summary>{"".join(map(media, rest))}</details>'
                     '</section>')
    return ('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Creative benchmark gallery</title><style>'
            'body{font:16px system-ui;margin:32px;color:#1b1f24;background:#f4f5f6}section{background:#fff;'
            'border:1px solid #d9dde1;padding:20px;margin:0 0 24px}h2{margin:0}.m{display:flex;gap:12px;flex-wrap:wrap}'
            '.m img,.m video{height:420px;max-width:100%;object-fit:contain;background:#eceff1}details img{height:160px}'
            '.file{display:block}</style><h1>Creative benchmark gallery</h1><p>Synthetic samples made offline. Voices '
            'are guide tones, presenters are placeholders and data items use sample figures.</p>'
            + "".join(cards) + "</html>")


SHOWN = ("static", "slide", "video", "thumbnail", "script_md", "srt")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--only", default="")
    ap.add_argument("--scale", type=int, default=1, help="frames are 1/scale of full size")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    items = catalogue()
    if a.list or not a.out:
        print("\n".join(items))
        return 0 if a.list else 2
    out = a.out.resolve()
    if out.is_relative_to(ROOT.parents[1]):
        print("--out must be outside the repository", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    rec = out / "results.json"
    results = {r["key"]: r for r in json.loads(rec.read_text("utf-8"))} if rec.exists() else {}
    keys = [k for k in a.only.split(",") if k] or list(items)
    ok = True
    for k in keys:
        try:
            r = make(k, items[k], out, a.scale)
            # a voiced video stays held until real narration exists: expected here, everything else is a failure
            ok &= r["verdict"].startswith("QC_PASSED") or all(
                c["check_id"] in ("P-NARRATION", "P-PRESENTER") for c in r["not_passed"] if c["severity"] in ("blocker", "major"))
        except Exception as e:  # one failed item is reported; the others are still made
            r, ok = {"key": k, "error": f"{type(e).__name__}: {e}"[:500]}, False
        results[k] = r
        print(json.dumps({x: r.get(x) for x in ("key", "score", "verdict", "reasons", "seconds", "error")}), flush=True)
        done = [results[x] for x in items if x in results]
        rec.write_text(json.dumps(done, indent=1), "utf-8")
        (out / "index.html").write_text(index_page(done), "utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
