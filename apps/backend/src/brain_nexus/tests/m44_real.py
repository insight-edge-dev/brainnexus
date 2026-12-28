"""The owner's whole real path on fake transports (Mission 44): the activation command writes the configuration and records
the decision, the shipped ``configure_gateway`` reads it, the shipped adapters build and read every message, and only the
network below them is answered by this process.

No socket, no real key, no spend. The answers count as real files (``synthetic=False``) because the path under test is the real
one; nothing of it leaves the throwaway database and the temporary folder.
"""

from __future__ import annotations

import base64
import json
import re
import traceback
from collections import Counter
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

from brain_nexus.connectors.provider_types import Operation
from brain_nexus.media.creative import stamp
from brain_nexus.tests import m44_media as M

SCENES = (
    "A trader seen from behind sits before two monitors with blurred candlestick shapes, wide view from the door",
    "Close view of a hand writing a plan in a paper notebook beside a dark laptop, early light",
    "A low side view along the edge of a glowing monitor, one soft price path far out of focus",
    "A calculator and a trade journal lie next to a keyboard under one warm lamp, seen from above",
    "Two analysts stand with their backs to us before a wide wall display in a dark control room, far view",
    "A financial news studio before the broadcast, an empty curved desk in cool side light, low angle",
    "A woman at a standing desk looks from her tablet to a world map on the office wall, from behind",
    "A row of dimmed workstations in a brokerage hall after hours, soft rim light on the chair backs",
    "An empty office chair is turned away from the switched-off screens, the evening city soft outside")
PLACE = "A quiet trading room by a wide window at dusk, monitors with soft, unreadable light, a bookshelf far behind"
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
    article = re.search(r"\bformat=\W*article\b", said) is not None
    n += article  # an article takes one section more than it must, for its length
    pics = {"opening": SCENES[0], "points": list(SCENES[1:n + 1]), "closing": SCENES[-1], "place": PLACE}
    face = bool(re.search(r"\bwords_opening_max=\W*\d", said))
    ends = {"treatment": "presenter" if face else "place", "diagram": ""}
    scenes = [ends, *({"treatment": "diagram" if k % 2 else "place", "diagram": "the price reaches the stop level" if k % 2 else ""}
                      for k in range(n)), ends]
    if want("language") == "hi":
        x, ids = HINDI_STOP if "स्टॉप" in said else HINDI, [ev[0][0]]  # a writer writes about the topic of the order
        if re.search(r"\bwords_opening_max=\W*\d", said):  # what a presenter says is short
            x = {**x, "key": x["short"][0], "closing": x["short"][1]}
        return {"title": x["title"], "hook": x["hook"], "key_message": {"text": x["key"], "evidence_ids": ids},
                "points": [{"heading": h, "text": t, "evidence_ids": ids} for h, t in x["points"][:n]],
                "closing": x["closing"], "pictures": pics, "scenes": scenes}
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
            "key_message": {"text": key, "evidence_ids": [ev[0][0]]}, "points": pts, "pictures": pics, "scenes": scenes,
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
    """The three providers, at their network edge: the shipped adapters run in full (their request bodies, answers, checks,
    file handling and readers) and only the last call below them is answered here. D-56: an earlier version replaced the
    adapters as well and so could not see that one of them offered no way to read a paid file.

    ``rule(provider, request, n)`` may raise a ProviderError or return another answer."""

    def __init__(self, folder: Any):
        self.folder, self.seen, self.rule = folder, [], None  # type: ignore[var-annotated]
        self.now: Any = None
        self.http: list[tuple[str, str, bytes | None]] = []  # what would have gone over the wire
        self.sound: dict[str, bytes] = {}  # HeyGen's uploads by asset id
        self.jobs: dict[str, dict[str, Any]] = {}
        self.files: dict[str, bytes] = {}

    def __call__(self, provider: str, real: Any) -> Any:
        outer = self

        class Adapter(real):  # type: ignore[misc,valid-type]
            def __init__(self, *a: Any, **kw: Any):
                super().__init__(*a, **({**kw, "sleeper": lambda _s: None} if provider in ("heygen", "elevenlabs") else kw))

            def execute(self, request: Any, *, timeout_s: float, cancel: Any = None) -> Any:
                outer.seen.append((provider, request))
                got = outer.rule(provider, request, len(outer.seen)) if outer.rule else None
                if got is not None:
                    return got
                outer.now = request
                return super().execute(request, timeout_s=timeout_s, cancel=cancel)

        Adapter.__name__ = real.__name__
        return Adapter

    @property
    def calls(self) -> dict[str, int]:
        return dict(Counter(p for p, _r in self.seen))

    def of(self, provider: str, op: Operation | None = None) -> list[Any]:
        return [r for p, r in self.seen if p == provider and op in (None, r.operation)]

    def _shown(self, make: Any) -> Any:
        try:
            return make()
        except Exception:  # the adapter only sees an unclear charge; a mistake in this file has to be seen
            traceback.print_exc()
            raise

    # ---- OpenAI: the SDK's client
    def openai(self, **_kw: Any) -> Any:
        ns = SimpleNamespace

        def text(**kw: Any) -> Any:
            assert kw["text"]["format"]["strict"] is True and kw["model"] == self.now.model_id
            return ns(output_text=json.dumps(script(self.now)), status="completed", error=None, output=[], incomplete_details=None,
                      id="resp_1", _request_id=f"req_text_{len(self.seen)}", usage=ns(
                          input_tokens=2500, output_tokens=900, input_tokens_details=ns(cached_tokens=0, cache_write_tokens=0),
                          output_tokens_details=ns(reasoning_tokens=0)))

        def picture(**kw: Any) -> Any:
            w, h = (int(x) for x in kw["size"].split("x"))
            k = len(self.of("openai", Operation.IMAGE))  # no two pictures of a piece share wall and subject, as orders ask
            data = M.photo(4 * k + (k + k // 4) % 4, (w, h), subject=("jar", "plant", "blocks", "umbrella")[k % 4])
            return ns(data=[ns(b64_json=base64.b64encode(data).decode("ascii"), url=None)], output_format="png",
                      _request_id=f"req_image_{len(self.seen)}", usage=ns(input_tokens=300, output_tokens=1700))

        return ns(responses=ns(create=lambda **kw: self._shown(lambda: text(**kw))),
                  images=ns(generate=lambda **kw: self._shown(lambda: picture(**kw))))

    # ---- ElevenLabs and HeyGen: one HTTPS request
    def request(self, method: str, url: str, *, headers: Any, body: bytes | None, connect_timeout_s: float,
                read_timeout_s: float, max_bytes: int) -> Any:
        from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse

        self.http.append((method, url, body))
        head, data = self._shown(lambda: self._answer(method, url, headers, body))
        assert len(data) <= max_bytes, url
        return HttpResponse(200, head, data)

    def _answer(self, method: str, url: str, headers: Any, body: bytes | None) -> tuple[dict[str, str], bytes]:
        u, n = urlsplit(url), len(self.http)
        js = lambda x: ({"content-type": "application/json"}, json.dumps({"data": x}).encode())  # noqa: E731
        if u.hostname == "storage.googleapis.com":  # a finished picture of ElevenLabs lies there; it needs no key
            assert not headers.get("xi-api-key")
            return {}, self.files[url]
        if u.hostname == "api.elevenlabs.io" and u.path.startswith("/v1/flows/image"):  # the second engine: stamped in the picture itself
            if method == "POST":
                told, k = json.loads(body or b"{}"), 100 + n
                size = {"1:1": (1024, 1024), "2:3": (1024, 1536), "3:2": (1536, 1024)}[told["aspect_ratio"]]
                self.files[f"https://storage.googleapis.com/made/gen{n}"] = stamp.burn(
                    M.photo(4 * k + k % 4, size, subject=("plant", "jar", "umbrella", "blocks")[k % 4]))
                return {"content-type": "application/json"}, json.dumps({"id": f"gen{n}", "status": "pending"}).encode()
            gen = u.path.rsplit("/", 1)[1]
            return {"content-type": "application/json"}, json.dumps({
                "id": gen, "status": "completed", "content_url": f"https://storage.googleapis.com/made/{gen}", "content_mime_type": "image/png"}).encode()
        if u.hostname == "api.elevenlabs.io":
            assert method == "POST" and u.path.startswith("/v1/text-to-speech/") and headers.get("xi-api-key")
            said = json.loads(body or b"{}")
            wav, _words = M.speech(said["text"], seed=len(self.seen))
            assert "output_format=mp3_44100_128" in u.query, u.query
            return ({"content-type": "audio/mpeg", "request-id": f"el-{n}", "character-cost": str(len(said["text"]))},
                    self._sound(wav, "wav", "mp3", "-ar", "44100", "-b:a", "128k"))
        if u.hostname == "files.heygen.ai":
            return {}, self.files[url]
        assert u.hostname == "api.heygen.com" and headers.get("X-Api-Key"), url
        if u.path == "/v3/assets":
            self.sound[f"asset_{n}"] = (body or b"").split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
            return js({"asset_id": f"asset_{n}", "mime_type": "audio/mpeg"})
        if method == "POST":
            vid, told = f"vid{n}", json.loads(body or b"{}")
            self.jobs[vid] = self._film(vid, u.path, told)
            return js({"render_id" if "hyperframes" in u.path else "video_id": vid})
        job = self.jobs[u.path.rsplit("/", 1)[1]]
        job["asked"] += 1
        if job["asked"] == 1:
            return js({"status": "processing"})
        return js({"status": "completed", **job["done"]})

    def _sound(self, data: bytes, a: str, z: str, *how: str) -> bytes:
        from brain_nexus.media.render import engine

        self.folder.mkdir(parents=True, exist_ok=True)
        n = f"s{len(self.http)}"
        (self.folder / f"{n}in.{a}").write_bytes(data)
        engine.run_ffmpeg(["-y", "-i", f"{n}in.{a}", *how, f"{n}out.{z}"], cwd=self.folder)
        return (self.folder / f"{n}out.{z}").read_bytes()

    def _film(self, vid: str, path: str, told: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.media.inspect import inspect_bytes

        n = len(self.seen)
        if path == "/v3/videos":  # the documented fields and no other (create-video reference, read 2026-12-26)
            assert set(told) <= {"type", "avatar_id", "audio_asset_id", "script", "voice_id", "voice_settings", "engine", "resolution",
                                 "aspect_ratio", "service_tier", "output_format", "title", "callback_id", "caption"}, told
            assert told["type"] == "avatar" and told["engine"]["type"] in ("heygen-avatar-6", "avatar_iii")
            wav = self._sound(self.sound[told["audio_asset_id"]], "mp3", "wav", "-ac", "1", "-c:a", "pcm_s16le") \
                if told.get("audio_asset_id") else None
            size = (960, 540) if told["aspect_ratio"] == "16:9" else (540, 960)
            data = M.head(wav, self.folder, size=size, name=f"clip{n}", seconds=None if wav else 4.0)
        else:  # a generated scene or a rendered motion graphic: nobody speaks in it
            data = moving(self.folder, f"scene{n}", n, int(told.get("duration") or self.now.options["seconds"]))
        at = f"https://files.heygen.ai/video/{vid}"
        self.files |= {f"{at}.mp4": data, f"{at}.jpg": self._still(data), f"{at}.srt": b"1\n00:00:00,000 --> 00:00:01,000\nHi\n"}
        return {"asked": 0, "done": {"id": vid, "video_url": f"{at}.mp4", "thumbnail_url": f"{at}.jpg", "subtitle_url": f"{at}.srt",
                                     "duration": (inspect_bytes(data).duration_ms or 0) / 1000}}

    def _still(self, film: bytes) -> bytes:
        return self._sound(film, "mp4", "jpg", "-frames:v", "1")


def install(monkeypatch: Any, folder: Any) -> Fakes:
    """The shipped gateway configuration builds the shipped adapters; only their network is this process."""
    from brain_nexus.connectors.adapters import elevenlabs_adapter, heygen_adapter, openai_adapter

    f = Fakes(folder)
    for name in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY"):
        monkeypatch.setenv(name, "not-a-key-only-a-test")
    monkeypatch.setattr(openai_adapter, "_default_client_factory", f.openai)
    for prov, mod, name in (("openai", openai_adapter, "OpenAIAdapter"), ("elevenlabs", elevenlabs_adapter, "ElevenLabsAdapter"),
                            ("heygen", heygen_adapter, "HeyGenAdapter")):
        if prov != "openai":
            monkeypatch.setattr(mod, "StdlibTransport", lambda: f)
        monkeypatch.setattr(mod, name, f(prov, getattr(mod, name)))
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
