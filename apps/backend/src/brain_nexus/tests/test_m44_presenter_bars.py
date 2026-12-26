"""Mission 44: the flat bars a provider puts round a wide presenter in a tall clip are never shown (no database, no network)."""

from __future__ import annotations

import pytest

from brain_nexus.media.creative import edit
from brain_nexus.media.creative import head as HD
from brain_nexus.media.render import engine

PICTURE = "testsrc2=s=540x284:r=10:d=2.4"


def clip(d, name: str, source: str, more: str) -> object:
    out = d / name
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", source, "-vf", more, "-pix_fmt", "yuv420p", out.name], cwd=d)
    return out


@pytest.mark.parametrize("name,source,more,want", [
    ("tall.mp4", PICTURE, "pad=540:304:0:10:black,pad=540:960:0:328:0xF2F3F7", (0.0, 338 / 960, 1.0, 284 / 960)),
    ("side.mp4", PICTURE, "pad=960:284:210:0:white", (210 / 960, 0.0, 540 / 960, 1.0)),
    ("whole.mp4", "testsrc2=s=540x960:r=10:d=2.4", "null", (0.0, 0.0, 1.0, 1.0)),
    ("wall.mp4", PICTURE, "pad=540:960:0:676:0xB0A090", (0.0, 0.0, 1.0, 1.0))])  # a plain wall above a speaker is no bar
def test_only_bars_on_both_sides_are_cut_off(tmp_path, name, source, more, want):
    got = HD.picture_box(clip(tmp_path, name, source, more), tmp_path)
    assert got == pytest.approx(want, abs=0.016)  # up to 15 lines of 960: every cut takes its soft edge along
    assert got[0] >= want[0] and got[1] >= want[1]  # and never leaves a part of a bar
    assert got[0] + got[2] <= want[0] + want[2] + 1e-4 and got[1] + got[3] <= want[1] + want[3] + 1e-4
    assert got[1] >= want[1] and got[1] + got[3] <= want[1] + want[3] + 1e-6  # nothing of a bar is left


def test_a_view_of_the_picture_is_named_in_the_whole_clip():
    assert HD.inside(edit.WHOLE, (0.1, 0.2, 0.5, 0.6)) == (0.1, 0.2, 0.5, 0.6)
    assert HD.inside((0.0, 0.35, 1.0, 0.3), (0.1, 0.0, 0.6, 1.0)) == (0.1, 0.35, 0.6, 0.3)
