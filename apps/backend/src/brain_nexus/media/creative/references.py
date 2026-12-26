"""Creative references of a brand and what the Creative Director learns from them (Mission 45; PROPOSED beyond RC4;
sandbox, pre-T00).

A person gives an example: a logo, a palette, a finished post, a carousel, a cover, a video, or a piece the brand liked or
refused. ``measure`` reads what can be measured in the file itself (colours and their shares, light, contrast, how full
the picture is, where the weight lies, what stands in the area a platform covers, and in a video how often the picture
changes). What no measurement can know (typography, hierarchy, how captions stand) a person records from a fixed
vocabulary. Every characteristic says where it comes from: ``measured``, ``recorded`` or ``unknown``.

Only a reference that a person approved, whose right to use is stated and has not run out, guides a new piece
(``guide``); a refused one says what to stay away from. The guide holds characteristics only: no picture, no text and no
layout is copied out of a reference. Nothing here trains a model. Pure functions first; the storage is at the end.
"""

from __future__ import annotations

import io
import json
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.creative.palette import contrast, hls

ANALYZER = "bn.creative_reference.v1"
Kind = Literal["logo", "palette", "typography", "guideline", "social_post", "carousel", "infographic", "thumbnail", "video", "presenter", "example"]
Rights = Literal["own", "licensed", "permission", "public_example"]
Verdict = Literal["pending", "approved", "rejected"]
IDENTITY = frozenset({"logo", "palette", "guideline"})  # these say which colours are the brand's own
MOVING = frozenset({"video", "presenter"})
# what a person records; the other characteristics are measured (and may be corrected with the same words)
VOCAB: dict[str, tuple[str, ...]] = {
    "light": ("dark", "light"),
    "density": ("low", "medium", "high"),
    "pace": ("fast", "medium", "slow"),
    "image_style": ("photographic", "drawn"),
    "composition": ("centered", "split", "grid", "full_bleed", "text_only", "layered"),
    "hierarchy": ("headline_first", "figure_first", "image_first", "question_first"),
    "typography": ("bold_sans", "serif_editorial", "condensed", "rounded", "mixed"),
    "caption_place": ("top", "middle", "bottom", "none"),
    "motion": ("calm", "lively"),
    "branding": ("strong", "moderate", "weak"),
}
PARTS = tuple(VOCAB)
FAMILIES: dict[tuple[str, str], tuple[str, ...]] = {  # layout families of ``design.LAYOUTS`` a characteristic speaks for
    ("composition", "split"): ("editorial_split", "comparison_split"), ("composition", "grid"): ("framework_grid", "checklist_card"),
    ("composition", "centered"): ("typographic_poster",), ("composition", "text_only"): ("typographic_poster",),
    ("hierarchy", "figure_first"): ("data_hero",), ("hierarchy", "question_first"): ("typographic_poster",),
}
OPPOSITE = {("light", "dark"): "light", ("light", "light"): "dark", ("density", "high"): "low", ("pace", "fast"): "slow", ("pace", "slow"): "fast"}
MAX_PIXELS = 60_000_000
MAX_SECONDS = 180
UNDER_PLATFORM = {"9:16": (0.115, 0.22), "1:1": (0.04, 0.04), "4:5": (0.04, 0.04), "16:9": (0.04, 0.09)}  # share at the top and at the foot


class ReferenceError_(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class ReferenceGuide(BaseModel):
    """What approved references say about a new piece. Empty parts leave the decision to the director."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    light: Literal["", "dark", "light"] = ""
    density: Literal["", "low", "medium", "high"] = ""
    pace: Literal["", "fast", "medium", "slow"] = ""
    primary: str = Field(default="", pattern=r"^(#[0-9A-F]{6})?$")
    accent: str = Field(default="", pattern=r"^(#[0-9A-F]{6})?$")
    families: tuple[str, ...] = ()
    refs: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.light or self.density or self.pace or self.primary or self.families)


# ---- measuring --------------------------------------------------------------------------------------------------
def _hex(c: tuple[int, ...]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*c[:3])


def _open(data: bytes) -> Any:
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in ("PNG", "JPEG", "WEBP"):
            raise ReferenceError_("REFERENCE_FORMAT_NOT_SUPPORTED", "a picture must be PNG, JPEG or WebP")
        if im.width * im.height > MAX_PIXELS or min(im.size) < 64:
            raise ReferenceError_("REFERENCE_SIZE_NOT_SUPPORTED", "the picture is too small or too large to be measured")
        im.load()
    except ReferenceError_:
        raise
    except Exception as e:  # a broken or hostile file is refused, never guessed at
        raise ReferenceError_("REFERENCE_NOT_READABLE", "the file could not be read as a picture") from e
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        flat = Image.new("RGBA", im.size, "#FFFFFF")
        flat.alpha_composite(im)
        im = flat
    return im.convert("RGB")


def _colours(im: Any) -> list[dict[str, Any]]:
    from PIL import Image

    small = im.copy()
    small.thumbnail((200, 200), Image.Resampling.BOX)
    q = small.quantize(16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal, total = q.getpalette(), small.width * small.height
    got: list[list[Any]] = []
    for n, i in sorted(q.getcolors(), reverse=True):
        c = tuple(pal[i * 3:i * 3 + 3])
        near = next((g for g in got if sum(abs(a - b) for a, b in zip(g[1], c, strict=True)) < 72), None)
        if near is None:
            got.append([n, c])
        else:
            near[0] += n
    got.sort(reverse=True)
    return [{"colour": _hex(c), "share": round(n / total, 3)} for n, c in got[:6] if n / total >= 0.01]


def _busy(im: Any) -> list[list[bool]]:
    """Cells along the short side: is there something to see, or only ground."""
    from PIL import Image, ImageFilter

    k = 12 / min(im.size)
    cols, rows = max(12, round(im.width * k)), max(12, round(im.height * k))
    edge = im.resize((cols * 12, rows * 12), Image.Resampling.BOX).convert("L").filter(ImageFilter.FIND_EDGES)
    edge.paste(0, (0, 0, edge.width, 1))
    edge.paste(0, (0, edge.height - 1, edge.width, edge.height))
    edge.paste(0, (0, 0, 1, edge.height))
    edge.paste(0, (edge.width - 1, 0, edge.width, edge.height))
    cell = edge.resize((cols, rows), Image.Resampling.BOX).tobytes()
    return [[cell[y * cols + x] > 9 for x in range(cols)] for y in range(rows)]


def _aspect(w: int, h: int) -> str:
    return min((("1:1", 1.0), ("4:5", 0.8), ("9:16", 0.5625), ("16:9", 1.7778)), key=lambda a: abs(a[1] - w / h))[0]


def measure(data: bytes) -> dict[str, Any]:
    """Figures of one picture and the characteristics that follow from them."""
    from PIL import Image, ImageStat

    from brain_nexus.media.creative.provider_media import flat_share

    im = _open(data)
    colours = _colours(im)
    luma = ImageStat.Stat(im.convert("L")).mean[0] / 255
    busy = _busy(im)
    rows, cols = len(busy), len(busy[0])
    total = sum(map(sum, busy))
    share = total / (rows * cols)
    left = sum(sum(r[:cols // 3]) for r in busy) / max(1, total)
    right = sum(sum(r[-(cols // 3):]) for r in busy) / max(1, total)
    thirds = [sum(sum(r) for r in busy[a:b]) / max(1, total) for a, b in ((0, rows // 3), (rows // 3, rows - rows // 3), (rows - rows // 3, rows))]
    halves = [ImageStat.Stat(im.crop((x, 0, x + im.width // 2, im.height)).resize((8, 8), Image.Resampling.BOX)).mean for x in (0, im.width - im.width // 2)]
    apart = max(abs(a - b) for a, b in zip(*halves, strict=True))
    flat = flat_share(im)
    aspect = _aspect(*im.size)
    top, foot = UNDER_PLATFORM[aspect]
    covered = (sum(sum(r) for r in busy[:round(rows * top)]) + sum(sum(r) for r in busy[rows - round(rows * foot):])) / max(1, total)
    strong = [c["colour"] for c in colours if c["share"] >= 0.02]
    says: dict[str, str] = {"light": "dark" if luma < 0.42 else "light" if luma > 0.55 else "",
                            "density": "low" if share < 0.3 else "medium" if share < 0.58 else "high",
                            "image_style": "drawn" if flat > 0.5 else "photographic" if flat < 0.2 else "",
                            "composition": "split" if apart > 55 else "full_bleed" if share > 0.85 and flat < 0.2 else
                            "centered" if total and abs(left - right) < 0.08 and left + right < 0.5 else ""}
    return {"width": im.width, "height": im.height, "aspect": aspect, "colours": colours, "brightness": round(luma, 3),
            "contrast": round(max((contrast(a, b) for a in strong for b in strong), default=1.0), 1), "filled": round(share, 3),
            "weight": {"top": round(thirds[0], 2), "middle": round(thirds[1], 2), "bottom": round(thirds[2], 2),
                       "left": round(left, 2), "right": round(right, 2)},
            "flat": flat, "under_platform": round(covered, 3), "says": {k: v for k, v in says.items() if v}}


def measure_video(data: bytes, work: Path) -> dict[str, Any]:
    """A video: how long, how often the picture changes, and the figures of a frame from its middle."""
    from brain_nexus.media.creative import watch as W
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.render import engine, video

    info = inspect_bytes(data)
    if info.format != "mp4" or info.kind != "video" or not info.duration_ms or not info.width or not info.height:
        raise ReferenceError_("REFERENCE_NOT_READABLE", "the file could not be read as an MP4 video")
    if info.duration_ms > MAX_SECONDS * 1000:
        raise ReferenceError_("REFERENCE_TOO_LONG", f"a video reference is at most {MAX_SECONDS} seconds long")
    if engine.ffmpeg_path() is None:
        raise ReferenceError_("RENDERER_UNAVAILABLE", "a video cannot be measured here: FFmpeg is missing", 503)
    p = work / "reference.mp4"
    p.write_bytes(data)
    size = (int(info.width), int(info.height))
    try:
        fs, _ = W.frames(p, size, work)
        still = video.poster_frame(p, at_ms=info.duration_ms // 2, out_name="reference.png").read_bytes()
    except engine.RenderError as e:
        raise ReferenceError_("REFERENCE_NOT_READABLE", "the video could not be decoded") from e
    out = measure(still)
    n = len(W.cuts(fs)) + 1
    mean = info.duration_ms / n
    moves = sorted(W.differs(a, b) for a, b in zip(fs, fs[1:], strict=False))
    middle = moves[len(moves) // 2] if moves else 0.0
    out["video"] = {"duration_ms": info.duration_ms, "pictures": n, "mean_shot_ms": round(mean), "movement": round(middle, 3)}
    out["says"] |= {"pace": "fast" if mean < 2600 else "medium" if mean < 5000 else "slow", "motion": "lively" if middle > 0.08 else "calm"}
    return out


def characteristics(measured: dict[str, Any], recorded: dict[str, str]) -> dict[str, dict[str, str]]:
    """Every part with its value and where it comes from; a person's word stands above a measurement."""
    says = measured.get("says") or {}
    return {k: {"value": recorded[k], "from": "recorded"} if recorded.get(k) else {"value": says[k], "from": "measured"} if says.get(k)
            else {"value": "", "from": "unknown"} for k in PARTS}


def check_recorded(recorded: dict[str, str]) -> dict[str, str]:
    bad = [f"{k}={v}" for k, v in recorded.items() if k not in VOCAB or (v and v not in VOCAB[k])]
    if bad:
        raise ReferenceError_("CHARACTERISTIC_NOT_KNOWN", f"not a known characteristic: {', '.join(bad)[:200]}")
    return {k: v for k, v in recorded.items() if v}


def brand_colours(measured: dict[str, Any]) -> tuple[str, str]:
    """(primary, accent) as a logo or palette shows them: its deepest strong colour, and the brightest of another hue."""
    seen = [(c["colour"], hls(c["colour"]), c["share"]) for c in measured.get("colours") or []]
    strong = [(c, t, n) for c, t, n in seen if t[2] >= 0.25 and 0.08 < t[1] < 0.9]
    if not strong:
        return "", ""
    primary = max(strong, key=lambda x: (1 - x[1][1]) * (0.4 + min(0.6, x[2] * 2)))
    others = [x for x in strong if min(abs(x[1][0] - primary[1][0]), 1 - abs(x[1][0] - primary[1][0])) > 0.08]
    accent = max(others, key=lambda x: x[1][2] * (0.4 + x[1][1]), default=None)
    return primary[0], accent[0] if accent is not None else ""


# ---- what it means for a new piece ------------------------------------------------------------------------------
def usable(row: dict[str, Any], today: date) -> str:
    """Why a reference does not guide a piece; "" when it does."""
    if row["archived"]:
        return "archived"
    if row["verdict"] == "pending":
        return "waits for a decision"
    if row["expires_on"] is not None and row["expires_on"] < today:
        return "the right to use it has run out"
    return ""


def _fits(kind: str, format_kind: str, moving: bool) -> bool:
    return kind in IDENTITY | {"typography"} or moving == (format_kind == "video")


def guide(rows: list[dict[str, Any]], format_kind: str, today: date) -> ReferenceGuide | None:
    """The characteristics most approved references of this kind of piece share. A refused one counts against its own
    characteristics; where nothing was approved it points the other way."""
    rows = [r for r in rows if not usable(r, today) and _fits(r["kind"], format_kind, bool((r["measured"] or {}).get("video")))]
    yes, no = [r for r in rows if r["verdict"] == "approved"], [r for r in rows if r["verdict"] == "rejected"]
    got: dict[str, str] = {}
    notes, used = [], set()
    for part in ("light", "density", "pace"):
        if part == "pace" and format_kind != "video":
            continue
        votes: Counter[str] = Counter()
        for r, w in [(r, 1) for r in yes if r["kind"] not in ("logo", "typography")] + [(r, -1) for r in no]:
            v = r["characteristics"][part]["value"]
            if v:
                votes[v] += w
        best = max(sorted(votes), key=lambda v: votes[v], default="")
        if best and votes[best] > 0:
            got[part] = best
            who = [r["reference_id"] for r in yes if r["characteristics"][part]["value"] == best]
            notes.append(f"{part}: {best}, as in {len(who)} approved reference(s)")
            used |= set(who)
        elif best and (worst := min(votes, key=lambda v: (votes[v], v))) and (away := OPPOSITE.get((part, worst))):
            got[part] = away
            who = [r["reference_id"] for r in no if r["characteristics"][part]["value"] == worst]
            notes.append(f"{part}: {away}, because {worst} was refused")
            used |= set(who)
    fams: Counter[str] = Counter()
    for r in yes:
        for part in ("composition", "hierarchy"):
            for f in FAMILIES.get((part, r["characteristics"][part]["value"]), ()):
                fams[f] += 1
                used.add(r["reference_id"])
    for r in no:
        for part in ("composition", "hierarchy"):
            for f in FAMILIES.get((part, r["characteristics"][part]["value"]), ()):
                fams[f] -= 1
    top = tuple(f for f, n in sorted(fams.items(), key=lambda x: (-x[1], x[0])) if n > 0)[:4]
    if top:
        notes.append("layouts: " + ", ".join(f.replace("_", " ") for f in top))
    primary = accent = ""
    for r in yes:  # newest first; only the brand's own marks say which colours are its own
        if r["kind"] in IDENTITY and r["rights"] == "own" and r["primary_colour"]:
            primary, accent = r["primary_colour"], r["accent_colour"] or ""
            notes.append(f"colours {primary}{' and ' + accent if accent else ''} from the brand's own {r['kind']}")
            used.add(r["reference_id"])
            break
    order = [r["reference_id"] for r in rows if r["reference_id"] in used]
    out = ReferenceGuide(light=got.get("light", ""), density=got.get("density", ""), pace=got.get("pace", ""), primary=primary, accent=accent,  # type: ignore[arg-type]
                         families=top, refs=tuple(order[:12]), notes=tuple(notes[:8]))
    return None if out.empty else out


# ---- storage (tenant and brand; FORCE RLS; 0081) -------------------------------------------------------------------
_COLS = ("reference_id, brand_id, kind, variant, title, asset_sha256, mime_type, rights, rights_note, expires_on, verdict, verdict_reason, decided_by, "
         "decided_at, measured, recorded, primary_colour, accent_colour, archived_at IS NOT NULL AS archived, created_by, created_at")


class References:
    def __init__(self, db: Any):
        self.db = db

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        d = dict(r)
        d["reference_id"] = str(d["reference_id"])
        d["measured"], d["recorded"] = d["measured"] or {}, d["recorded"] or {}
        d["characteristics"] = characteristics(d["measured"], d["recorded"])
        return d

    def rows(self, t: str, b: str, *, archived: bool = False) -> list[dict[str, Any]]:
        from sqlalchemy import text

        with self.db.scoped(t, b) as conn:
            got = conn.execute(text(f"SELECT {_COLS} FROM creative_references WHERE tenant_id=:t AND brand_id=:b"
                                    + ("" if archived else " AND archived_at IS NULL") + " ORDER BY created_at DESC, reference_id LIMIT 500"),
                               {"t": t, "b": b}).mappings().all()
        return [self._row(r) for r in got]

    def one(self, t: str, b: str, rid: str) -> dict[str, Any]:
        from sqlalchemy import text

        with self.db.scoped(t, b) as conn:
            r = conn.execute(text(f"SELECT {_COLS} FROM creative_references WHERE tenant_id=:t AND brand_id=:b AND reference_id=:i"),
                             {"t": t, "b": b, "i": uuid.UUID(rid)}).mappings().first()
        if r is None:
            raise ReferenceError_("NOT_FOUND", "this reference does not exist", 404)
        return self._row(r)

    def _said(self, conn: Any, t: str, b: str, rid: str, event: str, actor: str, detail: dict[str, Any]) -> None:
        from sqlalchemy import text

        conn.execute(text("INSERT INTO creative_reference_events (event_id, tenant_id, brand_id, reference_id, event, actor, detail) VALUES "
                          "(:e, :t, :b, :i, :ev, :a, CAST(:d AS jsonb))"),
                     {"e": uuid.uuid4(), "t": t, "b": b, "i": uuid.UUID(rid), "ev": event, "a": actor[:200], "d": json.dumps(detail, ensure_ascii=False)})

    def add(self, t: str, b: str, *, kind: str, title: str, rights: str, rights_note: str, expires_on: date | None, asset_sha256: str | None,
            mime_type: str | None, measured: dict[str, Any], primary: str = "", accent: str = "", actor: str, variant: str = "any") -> dict[str, Any]:
        from sqlalchemy import text
        from sqlalchemy.exc import IntegrityError

        rid = str(uuid.uuid4())
        if kind in IDENTITY and not primary:
            primary, found = brand_colours(measured)
            accent = accent or found
        try:
            with self.db.scoped(t, b) as conn:
                conn.execute(text(
                    "INSERT INTO creative_references (reference_id, tenant_id, brand_id, kind, variant, title, asset_sha256, mime_type, rights, rights_note, "
                    "expires_on, measured, analyzer, primary_colour, accent_colour, created_by) VALUES (:i, :t, :b, :k, :va, :ti, :s, :m, :r, :rn, :x, "
                    "CAST(:me AS jsonb), :an, :p, :ac, :by)"),
                    {"i": uuid.UUID(rid), "t": t, "b": b, "k": kind, "va": variant, "ti": title, "s": asset_sha256, "m": mime_type, "r": rights, "rn": rights_note,
                     "x": expires_on, "me": json.dumps(measured), "an": ANALYZER, "p": primary or None, "ac": accent or None, "by": actor[:200]})
                self._said(conn, t, b, rid, "added", actor, {"kind": kind, "rights": rights})
        except IntegrityError as e:
            if "creative_references_one" in str(e):
                raise ReferenceError_("REFERENCE_EXISTS", "this file is already a reference of this kind", 409) from None
            raise
        return self.one(t, b, rid)

    def record(self, t: str, b: str, rid: str, *, recorded: dict[str, str], primary: str | None, accent: str | None, actor: str) -> dict[str, Any]:
        from sqlalchemy import text

        now = self._open_row(t, b, rid)
        recorded = check_recorded(recorded)
        p, a = now["primary_colour"] if primary is None else primary or None, now["accent_colour"] if accent is None else accent or None
        with self.db.scoped(t, b) as conn:
            # another description than the one that was decided on: the decision has to be made again
            conn.execute(text("UPDATE creative_references SET recorded=CAST(:r AS jsonb), primary_colour=:p, accent_colour=:a, verdict='pending', "
                              "verdict_reason=NULL, decided_by=NULL, decided_at=NULL WHERE tenant_id=:t AND brand_id=:b AND reference_id=:i AND archived_at IS NULL"),
                         {"r": json.dumps(recorded), "p": p, "a": a, "t": t, "b": b, "i": uuid.UUID(rid)})
            self._said(conn, t, b, rid, "described", actor, {"recorded": recorded, "primary": p, "accent": a})
        return self.one(t, b, rid)

    def decide(self, t: str, b: str, rid: str, *, verdict: str, reason: str, actor: str) -> dict[str, Any]:
        from sqlalchemy import text

        now = self._open_row(t, b, rid)
        with self.db.scoped(t, b) as conn:
            if now["kind"] == "logo" and verdict == "approved":  # a brand has one logo: the new one takes the place of the old
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('creative_logo:' || :t || ':' || :b, 0))"), {"t": t, "b": b})
                for old in conn.execute(text("UPDATE creative_references SET archived_at=clock_timestamp() WHERE tenant_id=:t AND brand_id=:b AND kind='logo' "
                                             "AND variant=:v AND verdict='approved' AND archived_at IS NULL AND reference_id<>:i RETURNING reference_id"),
                                        {"t": t, "b": b, "v": now["variant"], "i": uuid.UUID(rid)}).scalars().all():
                    self._said(conn, t, b, str(old), "archived", actor, {"replaced_by": rid})
            conn.execute(text("UPDATE creative_references SET verdict=:v, verdict_reason=:r, decided_by=:a, decided_at=clock_timestamp() "
                              "WHERE tenant_id=:t AND brand_id=:b AND reference_id=:i AND archived_at IS NULL"),
                         {"v": verdict, "r": reason, "a": actor[:200], "t": t, "b": b, "i": uuid.UUID(rid)})
            self._said(conn, t, b, rid, verdict, actor, {"reason": reason})
        return self.one(t, b, rid)

    def archive(self, t: str, b: str, rid: str, *, actor: str) -> dict[str, Any]:
        from sqlalchemy import text

        self._open_row(t, b, rid)
        with self.db.scoped(t, b) as conn:
            conn.execute(text("UPDATE creative_references SET archived_at=clock_timestamp() WHERE tenant_id=:t AND brand_id=:b AND reference_id=:i "
                              "AND archived_at IS NULL"), {"t": t, "b": b, "i": uuid.UUID(rid)})
            self._said(conn, t, b, rid, "archived", actor, {})
        return self.one(t, b, rid)

    def _open_row(self, t: str, b: str, rid: str) -> dict[str, Any]:
        r = self.one(t, b, rid)
        if r["archived"]:
            raise ReferenceError_("REFERENCE_ARCHIVED", "an archived reference is not changed any more", 409)
        return r

    def events(self, t: str, b: str, rid: str) -> list[dict[str, Any]]:
        from sqlalchemy import text

        with self.db.scoped(t, b) as conn:
            return [dict(r) for r in conn.execute(text(
                "SELECT event, actor, detail, at FROM creative_reference_events WHERE tenant_id=:t AND brand_id=:b AND reference_id=:i ORDER BY at, event_id"),
                {"t": t, "b": b, "i": uuid.UUID(rid)}).mappings()]

    def used_by(self, t: str, b: str) -> dict[str, int]:
        """In how many briefs each reference took part."""
        from sqlalchemy import text

        with self.db.scoped(t, b) as conn:
            return {r[0]: r[1] for r in conn.execute(text(
                "SELECT x, count(*) FROM creative_briefs, jsonb_array_elements_text(coalesce(brief->'guide'->'refs', '[]'::jsonb)) x "
                "WHERE tenant_id=:t AND brand_id=:b AND jsonb_typeof(brief->'guide') = 'object' GROUP BY x"), {"t": t, "b": b})}


def logo_for(db: Any, t: str, b: str, today: date) -> list[dict[str, Any]]:
    """The approved versions of the brand's logo that may be used today, as ``produce.produce_brief`` takes them; [] : the written name stays."""
    return [{"asset_sha256": r["asset_sha256"], "reference_id": r["reference_id"], "variant": r["variant"], "rights": r["rights"],
             "ground": str((r["measured"].get("logo") or {}).get("ground") or "")}
            for r in References(db).rows(t, b) if r["kind"] == "logo" and r["verdict"] == "approved" and not usable(r, today)]


def guide_for(db: Any, t: str, b: str, brief_ids: list[str], today: date) -> Callable[[str, str], ReferenceGuide | None]:
    """The guide of each brief: a brief that exists already keeps the one it was made with."""
    from sqlalchemy import text

    with db.scoped(t, b) as conn:
        old = {r[0]: r[1] for r in conn.execute(text("SELECT brief_id, brief->'guide' FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND brief_id = ANY(:i)"),
                                                {"t": t, "b": b, "i": brief_ids})}
    rows = References(db).rows(t, b)

    def of(brief_id: str, format_kind: str) -> ReferenceGuide | None:
        if brief_id in old:
            return ReferenceGuide.model_validate(old[brief_id]) if isinstance(old[brief_id], dict) else None
        return guide(rows, format_kind, today)
    return of


__all__ = ["ANALYZER", "IDENTITY", "Kind", "PARTS", "ReferenceError_", "ReferenceGuide", "References", "Rights", "VOCAB", "Verdict", "brand_colours",
           "characteristics", "check_recorded", "guide", "guide_for", "measure", "measure_video", "usable"]
