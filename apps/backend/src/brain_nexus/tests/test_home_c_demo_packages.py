"""Home lane C (2026-12-21): complete synthetic demonstration packages for all six content types, offline.

The real local renderers and step handlers run (Pillow + FFmpeg); no DB, no API, no gateway. Sockets are blocked for
the whole build, every provider request is recorded as prepared-and-NOT_SENT, every file is re-read and its sha256 and
dimensions checked, and every package is marked synthetic / publish BLOCKED. Output goes to ``tmp_path`` only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import socket
from pathlib import Path

import pytest

from brain_nexus.agents.central_brain.production_package import CONTENT_TYPES
from brain_nexus.media.render import engine

pytestmark = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "demo_packages.py"


def _cli():
    spec = importlib.util.spec_from_file_location("demo_packages_cli_home_c", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from brain_nexus.media.render.demo_packages import build_demo_packages

    out = tmp_path_factory.mktemp("home-c-demo")
    mp = pytest.MonkeyPatch()

    def no_network(*a, **k):
        raise AssertionError("network access attempted during the demo package build")

    mp.setattr(socket.socket, "connect", no_network)
    mp.setattr(socket, "create_connection", no_network)
    try:
        idx = build_demo_packages(out, CONTENT_TYPES)
    finally:
        mp.undo()
    return out, idx


def test_all_six_packages_are_complete_synthetic_and_never_sent(built):
    out, idx = built
    assert set(idx["packages"]) == set(CONTENT_TYPES) and idx["all_complete"] is True, idx["packages"]
    assert idx["provider_requests_sent"] == 0 and idx["network_calls"] == 0 and idx["published"] is False
    assert idx["synthetic"] is True and idx["publish"] == "BLOCKED" and idx["evidence_effect"] == "NONE"
    assert json.loads((out / "index.json").read_text(encoding="utf-8")) == idx


@pytest.mark.parametrize("ctype", CONTENT_TYPES)
def test_each_package_file_is_present_and_hash_verified(built, ctype):
    out, _ = built
    doc = json.loads((out / ctype / "package.json").read_text(encoding="utf-8"))
    assert doc["content_type"] == ctype and doc["complete"] and not doc["missing"] and not doc["failing"]
    assert doc["synthetic"] is True and doc["publish"] == "BLOCKED" and doc["approval"] == "PENDING_INDEPENDENT_HUMAN"
    assert doc["provider_generated_files"] == 0
    assert all(t["decision"] in ("NOT_SENT", "HOLD") for t in doc["provider_tasks"])
    for f in doc["files"]:
        data = (out / ctype / f["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == f["sha256"] and f["synthetic"] is True
    assert all(i["ok"] for i in doc["items"] if i["required"])


def test_video_packages_have_the_right_frames_subtitles_metadata_and_thumbnails(built):
    out, _ = built
    for ctype, (w, h), thumb in (("shorts", (1080, 1920), "thumbnail_9x16"),
                                 ("longform", (1920, 1080), "thumbnail_16x9")):
        doc = json.loads((out / ctype / "package.json").read_text(encoding="utf-8"))
        files = {f["role"]: f for f in doc["files"]}
        info = engine.probe(out / ctype / files["video"]["file"])
        assert (info.width, info.height) == (w, h) and info.video_codec == "h264"
        assert {"srt", "vtt", thumb} <= set(files)
        meta = json.loads((out / ctype / "metadata.json").read_text(encoding="utf-8"))
        assert meta["title"] and len(meta["title"]) <= 100 and 1 <= len(meta["hashtags"]) <= 3
        if ctype == "longform":
            assert len(doc["checks"]["chapters"]) >= 3 and doc["checks"]["chapters"][0]["start_s"] == 0
            assert doc["checks"]["presenter_slot"]["optional"] is True
            assert doc["checks"]["presenter_slot"]["status"] == "PREPARED_NOT_SENT"
        else:
            assert info.duration_ms <= 60_000


def test_whatsapp_static_carousel_and_presenter_contents(built):
    out, _ = built
    from PIL import Image

    wa = json.loads((out / "whatsapp" / "package.json").read_text(encoding="utf-8"))
    msg = (out / "whatsapp" / "message.txt").read_text(encoding="utf-8")
    assert len(msg) <= 1000 and "Not financial advice" in msg and wa["provider_image_size"] == "1024x1024"
    card = Image.open(out / "whatsapp" / wa["files"][0]["file"])
    assert card.size == (1080, 1080)
    car = json.loads((out / "carousel" / "package.json").read_text(encoding="utf-8"))
    slides = [f for f in car["files"] if f["role"].startswith("slide_")]
    assert len(slides) >= 3 and car["checks"]["palette"]["ok"] and car["checks"]["palette"]["off_palette"] == []
    assert {Image.open(out / "carousel" / s["file"]).size for s in slides} == {(1080, 1080)}
    st = json.loads((out / "static" / "package.json").read_text(encoding="utf-8"))
    assert st["checks"]["palette"]["rule_status"] == "PENDING_OWNER"
    pr = json.loads((out / "presenter" / "package.json").read_text(encoding="utf-8"))
    req = json.loads((out / "presenter" / "presenter_request.json").read_text(encoding="utf-8"))
    assert pr["video_generated"] is False and pr["checks"]["presenter_video_generated"] is False
    assert req["decision"] == "NOT_SENT" and req["publish"] == "BLOCKED" and req["bound_seconds"] >= 1


def test_cli_refuses_the_repository_and_local_dirs(tmp_path):
    cli = _cli()
    repo = Path(__file__).resolve().parents[5]
    assert cli.refused_out(repo, repo) and cli.refused_out(repo / ".local" / "demo", repo)
    assert cli.refused_out(tmp_path / ".local" / "x", repo)
    assert cli.refused_out(tmp_path / "packages", repo) is None
    assert cli.main(["--out", str(repo / ".local" / "demo-packages"), "--type", "whatsapp"]) == 2
    assert not (repo / ".local" / "demo-packages").exists()


def test_cli_writes_one_package_and_reports_completeness(tmp_path, capsys):
    cli = _cli()
    assert cli.main(["--out", str(tmp_path / "pk"), "--type", "static"]) == 0
    assert (tmp_path / "pk" / "static" / "package.json").is_file()
    out = capsys.readouterr().out
    assert "static" in out and "COMPLETE" in out and '"provider_requests_sent": 0' in out
