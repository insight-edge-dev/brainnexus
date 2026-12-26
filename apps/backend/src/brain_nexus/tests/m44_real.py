"""The owner's whole real path on fake transports (Mission 44): the activation command writes the configuration and records
the decision, the shipped ``configure_gateway`` reads it, and only the three adapters answer from this process.

No SDK, no socket, no key, no spend. The fakes say ``synthetic=False`` because the path under test is the real one; nothing of
it leaves the throwaway database and the temporary folder.
"""

from __future__ import annotations

import hashlib
import re
import traceback
from collections import Counter
from typing import Any

from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind, Operation, ProviderResponse, Usage
from brain_nexus.tests import m44_media as M

SCENES = (
    "A shopkeeper in Jaipur pausing at the half-open shutter of a small store at sunrise, seen from the street",
    "Close view of a hand writing in a worn cloth notebook beside a steel cup of tea, early light",
    "A bicycle resting against a low garden wall where a village path ends, wide view after rain",
    "A tailor measuring dark blue cloth with a tape on a long wooden bench, seen from above",
    "Fishing boats tied to a quiet jetty in Kochi while the water rises, far view at noon",
    "A carpenter's plane and fresh wood shavings on a workshop floor, low angle, warm window light",
    "A woman watering young plants on a rooftop, from behind, hazy evening",
    "A row of closed umbrellas drying in a school corridor, soft side light",
    "An empty wicker chair on a balcony with potted plants at dusk, seen from inside the room")
HINDI: dict[str, Any] = {
    "title": "लीवरेज को पहले समझें", "hook": "क्या छोटी सी चाल भी बड़ा असर कर सकती है?",
    "key": "लीवरेज फ़ायदे और नुकसान दोनों को बड़ा कर देता है, इसलिए पहले पूरी पोजीशन को देखें।",
    "points": (("पूरी पोजीशन देखें", "सिर्फ़ जमा की गई रकम नहीं, पूरी पोजीशन का आकार समझें, क्योंकि असर उसी पर पड़ता है और वही आपका असली जोखिम है।"),
               ("नुकसान भी बढ़ता है", "जब बाज़ार उल्टी दिशा में जाता है, तो लीवरेज के कारण नुकसान भी उतनी ही तेज़ी से बढ़ता है जितनी तेज़ी से फ़ायदा।"),
               ("पहले सीमा तय करें", "ट्रेड खोलने से पहले लिख लें कि आप कितना नुकसान सह सकते हैं, और फिर उसी सीमा के अंदर शांति से बने रहें।")),
    "closing": "शांत मन से सोचें, सीमा लिखें और जल्दबाज़ी में कोई फ़ैसला न लें।"}

HINDI_STOP: dict[str, Any] = {
    "title": "स्टॉप-लॉस पहले तय करें", "hook": "क्या आप जानते हैं कि कहाँ रुकना है?",
    "key": "स्टॉप-लॉस ट्रेड से पहले तय होता है, ताकि नुकसान की एक साफ़ सीमा बनी रहे।",
    "points": (("पहले जगह चुनें", "स्टॉप-लॉस वहाँ लगाएँ जहाँ आपका विचार गलत साबित हो जाए, न कि वहाँ जहाँ नुकसान देखने में छोटा लगे।"),
               ("फिर आकार तय करें", "पहले स्टॉप-लॉस की दूरी देखें, उसके बाद पोजीशन का आकार तय करें, ताकि नुकसान आपकी लिखी हुई सीमा में रहे।"),
               ("तेज़ बाज़ार याद रखें", "बहुत तेज़ बाज़ार में स्टॉप-लॉस तय भाव से थोड़ा अलग भाव पर भी पूरा हो सकता है, इसलिए थोड़ी जगह रखें।")),
    "closing": "जगह लिखें, आकार तय करें और फिर शांति से फ़ैसला लें।",
    "short": ("स्टॉप-लॉस नुकसान की एक साफ़ सीमा तय करता है।", "जगह लिखें और फिर शांति से फ़ैसला लें।")}
HINDI["short"] = ("लीवरेज फ़ायदे और नुकसान दोनों को बड़ा कर देता है।", "शांत मन से सोचें और सीमा लिखें।")


LONGER = (
    "Take a sheet of paper and say this in your own words. When the sentence sounds clear to a friend who knows nothing "
    "about it, you have understood it yourself.",
    "Picture a quiet evening at your desk. Nobody is waiting for you, and there is time to go through the idea twice before "
    "you do anything with it.",
    "Many people hurry past this part because it looks simple. Stay here for a minute longer and ask yourself what it "
    "changes in the way you plan.",
    "Write down one question that is still open for you. Keep the note where you can see it, and come back to it at the end "
    "of the week.",
    "Read the sentence aloud once more, slowly. Then close your eyes and repeat it. What is missing is exactly the part "
    "worth reading again.",
    "Compare this with something from daily life, such as packing for a long journey. A little order at the start saves a "
    "great deal of worry later.",
    "Finish by looking back at the first step. The pieces belong together, and each one is easier when the one before it "
    "is already in place.",
    "Leave it for a day. A thought that still makes sense after a night of sleep is one that you can keep for a long time.")


def script(request: Any) -> dict[str, Any]:
    """What a careful writer would answer: its points are the sentences of the evidence that was sent along."""
    said = "\n".join(p.text for m in request.messages for p in m.parts if p.text)
    ev = re.findall(r"<<<EVIDENCE evidence_id=(\S+) trust=trusted [^\n]*>>>\n(.*?)\n<<<END", said, re.S)
    want = lambda k: re.search(rf"\b{k}=\W*(\w+)", said).group(1)  # noqa: E731
    n, per, spoken = int(want("points_min")), int(want("words_per_point")), want("spoken").lower() == "true"
    pics = {"opening": SCENES[0], "points": list(SCENES[1:n + 1]), "closing": SCENES[-1]}
    if want("language") == "hi":
        x, ids = HINDI_STOP if "स्टॉप" in said else HINDI, [ev[0][0]]  # a writer writes about the topic of the order
        if re.search(r"\bwords_opening_max=\W*\d", said):  # what a presenter says is short
            x = {**x, "key": x["short"][0], "closing": x["short"][1]}
        return {"title": x["title"], "hook": x["hook"], "key_message": {"text": x["key"], "evidence_ids": ids},
                "points": [{"heading": h, "text": t, "evidence_ids": ids} for h, t in x["points"][:n]],
                "closing": x["closing"], "pictures": pics}
    lines = [(i, s) for i, t in ev for s in re.split(r"(?<=\.)\s+", t.strip())]
    first = {i: next(s for j, s in lines if j == i) for i, _t in ev}
    lines = [*first.items(), *(x for x in lines if x[1] not in first.values())]  # one sentence of every fact first
    heads = ("Begin with the idea", "Keep it in writing", "Think it through", "Look at it again", "Stay with it", "Take your time",
             "Compare the two", "Close the loop")
    pts = []
    for k in range(n):
        i, s = lines[k % len(lines)]
        words = s.rstrip(".").split()
        pts.append({"heading": heads[k], "text": " ".join(words[:per + 6]).rstrip(",") + ".", "evidence_ids": [i]})
    if per >= 60:  # a long video: everything one fact says, and time to think about it
        whole = dict(ev)
        for p, more in zip(pts, LONGER, strict=False):
            p["text"] = f"{whole[p['evidence_ids'][0]].strip()} {more}"
    key = ("One calm habit helps a beginner more than speed does. It takes a quiet minute, a pencil and some honesty before "
           "anything else happens.") if spoken else "One calm habit beats speed."
    if re.search(r"\bwords_opening_max=\W*\d", said):  # what a presenter says is short
        key = "One calm habit helps a beginner more than speed does."
    return {"title": "One idea before you begin", "hook": "What would a careful person look at first?",
            "key_message": {"text": key, "evidence_ids": [ev[0][0]]}, "points": pts, "pictures": pics,
            "closing": "Read it again tomorrow, slowly and without any hurry at all." if spoken else "Read it again tomorrow."}


def moving(folder: Any, name: str, n: int, seconds: int) -> bytes:
    """A silent film of one place: the picture drifts."""
    from brain_nexus.media.render import engine

    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.png").write_bytes(M.photo(40 + n, (1024, 1536), subject=("umbrella", "blocks", "plant", "jar")[n % 4]))
    engine.run_ffmpeg(["-y", "-loop", "1", "-framerate", "25", "-t", str(seconds), "-i", f"{name}.png", "-vf",
                       f"crop=iw*0.8:ih*0.8:iw*0.2*t/{seconds}:ih*0.1,scale=1080:1920,format=yuv420p", "-c:v",
                       engine.h264_encoder(), f"{name}.mp4"], cwd=folder)
    return (folder / f"{name}.mp4").read_bytes()


class Fakes:
    """The three providers. ``rule(provider, request, n)`` may raise a ProviderError or return another answer."""

    def __init__(self, folder: Any):
        self.folder, self.seen, self.rule = folder, [], None  # type: ignore[var-annotated]

    def __call__(self, provider: str, operations: Any) -> Any:
        outer = self

        class Adapter:
            synthetic, provider_id, supported_operations = False, provider, operations

            def __init__(self, *_a: Any, **kw: Any):
                self.audio_source, self.blobs = kw.get("audio_source"), {}

            def execute(self, request: Any, *, timeout_s: float, cancel: Any = None) -> Any:
                outer.seen.append((provider, request))
                got = outer.rule(provider, request, len(outer.seen)) if outer.rule else None
                try:
                    return got if got is not None else outer.answer(self, provider, request)
                except Exception:  # the gateway only sees an unclear charge; a mistake in this file has to be seen
                    traceback.print_exc()
                    raise

            def asset_reader(self, asset: Any) -> bytes:
                return self.blobs[asset.sha256]

            def health(self) -> dict[str, Any]:
                return {}

        return Adapter

    @property
    def calls(self) -> dict[str, int]:
        return dict(Counter(p for p, _r in self.seen))

    def of(self, provider: str, op: Operation | None = None) -> list[Any]:
        return [r for p, r in self.seen if p == provider and op in (None, r.operation)]

    def answer(self, a: Any, provider: str, r: Any) -> ProviderResponse:
        n, ref = len(self.seen), f"fake-{provider}-{len(self.seen)}"
        base = dict(idempotency_key=r.idempotency_key, provider_id=provider, model_id=r.model_id, operation=r.operation,
                    provider_request_ref=ref, synthetic=False)
        if r.operation is Operation.STRUCTURED:
            return ProviderResponse(**base, output_json=script(r),
                                    usage=Usage(input_units=2500, output_units=900))
        ms = None
        if r.operation is Operation.IMAGE:
            size = (int(r.options.get("width") or 1024), int(r.options.get("height") or 1024))
            k = len(self.of("openai", Operation.IMAGE))  # no two pictures of a piece share wall and subject, as orders ask
            data = M.photo(4 * k + (k + k // 4) % 4, size, subject=("jar", "plant", "blocks", "umbrella")[k % 4])
            kind, mime, units = MediaKind.IMAGE, "image/png", (0, 1)
        elif r.operation is Operation.SPEECH:
            data, words = M.speech(r.input_texts[0], seed=n)
            ms, kind, mime, units = words[-1][2] + 260, MediaKind.AUDIO, "audio/wav", (len(r.input_texts[0]), 0)
        else:
            sha = r.options.get("audio_sha256") or r.options.get("audio_asset_sha256")
            wav = a.audio_source(sha)[0] if sha and a.audio_source else None
            wide = str(r.options.get("aspect_ratio") or "9:16") == "16:9"
            if r.options.get("clip_kind"):  # a generated scene or a rendered motion graphic: nobody speaks in it
                data = moving(self.folder, f"scene{n}", n, int(r.options["seconds"]))
            else:
                data = M.head(wav, self.folder, size=(960, 540) if wide else (540, 960), name=f"clip{n}",
                              seconds=None if wav else 4.0)
            kind, mime, units = MediaKind.VIDEO, "video/mp4", (0, min(6, int(r.options.get("max_duration_s") or 6)))
        sha = hashlib.sha256(data).hexdigest()
        a.blobs[sha] = data
        return ProviderResponse(**base, usage=Usage(input_units=units[0], output_units=units[1]), asset=MediaAssetRef(
            asset_id=f"fake-{sha[:24]}", kind=kind, mime_type=mime, sha256=sha, byte_size=len(data), duration_ms=ms,
            storage_ref=f"mock://fake/{sha[:24]}", provider_id=provider, model_id=r.model_id, request_id=ref, synthetic=False))


def install(monkeypatch: Any, folder: Any) -> Fakes:
    """The shipped gateway configuration builds these adapters instead of the real ones, everywhere in this process."""
    from brain_nexus.connectors.adapters import elevenlabs_adapter, heygen_adapter, openai_adapter

    f = Fakes(folder)
    for prov, mod, name in (("openai", openai_adapter, "OpenAIAdapter"), ("elevenlabs", elevenlabs_adapter, "ElevenLabsAdapter"),
                            ("heygen", heygen_adapter, "HeyGenAdapter")):
        monkeypatch.setattr(mod, name, f(prov, getattr(mod, name).supported_operations))
    return f


def facts() -> list[tuple[str, str]]:
    """The seven facts of the internal test client."""
    import sys
    from pathlib import Path

    folder = str(Path(__file__).resolve().parents[3] / "scripts")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import demo_clients

    return list(demo_clients.CLIENTS["demo-forex"]["facts"])


def seed_facts(settings: Any, db: Any, tenant: str, brand: str, prop: str) -> None:
    """The brand's property, its category and the seven facts, through the product's own functions."""
    from sqlalchemy import create_engine, text

    from brain_nexus.agents.central_brain import seed_knowledge as seed
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.memory.brand_memory import BrandMemory
    from brain_nexus.scenarios import inprocess

    eng = create_engine(settings.admin_dsn(settings.db.name))
    with eng.begin() as c:
        c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD') ON CONFLICT DO NOTHING"),
                  {"p": prop, "t": tenant, "b": brand, "s": f"{prop}-standard"})
    eng.dispose()
    inprocess.seed_category(settings, db, tenant_id=tenant)
    who = Principal(actor_id=f"editor-{brand}", roles=frozenset({"brand_editor"}), human=True,
                    scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    for title, content in facts():
        BrandMemory(db).add_knowledge(who, brand, kind="knowledge", title=title, content=content, tags=seed.FOREX_TAGS,
                                      source_ref="synthetic: test facts")


__all__ = ["Fakes", "HINDI", "SCENES", "facts", "install", "script", "seed_facts"]
