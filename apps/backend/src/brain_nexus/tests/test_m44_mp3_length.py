"""Mission 44, D-58: the length of a provider's MP3 is measured (a presenter clip is planned by it), and never guessed."""

from __future__ import annotations

import pytest

from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.render import engine

pytestmark = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="FFmpeg is not installed")


@pytest.mark.parametrize("hz,ch,how", [(44100, 1, ("-b:a", "128k")), (44100, 2, ("-b:a", "192k")), (22050, 1, ("-b:a", "32k")),
                                       (48000, 2, ("-q:a", "4")), (44100, 1, ("-b:a", "128k", "-write_xing", "0", "-id3v2_version", "0"))])
def test_the_frames_are_counted(tmp_path, hz, ch, how):
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=7.3", "-ar", str(hz), "-ac", str(ch), *how, "a.mp3"],
                      cwd=tmp_path)
    i = inspect_bytes((tmp_path / "a.mp3").read_bytes())
    assert (i.format, i.audio_codec, i.sample_rate_hz, i.channels) == ("mp3", "mp3", hz, ch)
    assert 7300 <= i.duration_ms <= 7300 + 160  # whole frames and the encoder's own silence: never shorter than the speech


def test_what_is_not_frames_from_end_to_end_has_no_length(tmp_path):
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=duration=3", "-b:a", "128k", "a.mp3"], cwd=tmp_path)
    good = (tmp_path / "a.mp3").read_bytes()
    assert inspect_bytes(good[:9000] + b"\x00" * 9000 + good[9000:]).duration_ms is None
    assert inspect_bytes(b"ID3" + b"\x00" * 40).duration_ms is None and inspect_bytes(b"\xff\xfb\x90\x00").duration_ms is None
