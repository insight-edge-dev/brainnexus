"""Mission 45, TR13-05: one release has one number, on the application, on its reference and on the list of open work.

The specification and the list are private: these tests make small ones of their own. What the manifest takes from them is
a number, a digest and counts, never a name or a text."""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from brain_nexus.core import release_manifest as rm

ROOT = Path(__file__).resolve().parents[5]
FILE = "apps/backend/src/brain_nexus/core/release_manifest.py"


def spec_in(folder: Path, release: str = rm.RELEASE) -> Path:
    folder.mkdir()
    (folder / "secret-chapter.md").write_bytes(b"private text\n")
    out = folder / "RELEASE_MANIFEST.json"
    out.write_text(json.dumps({"release": release, "files": {"secret-chapter.md": {"bytes": 13, "sha256": rm._sha(b"private text\n")}}}), encoding="utf-8")
    return out


def list_in(folder: Path, rows: list[tuple[str, str, str, str]], release: str | None = rm.RELEASE) -> Path:
    folder.mkdir(exist_ok=True)
    out = folder / "work.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([("id", "status", "test", "evidence"), *rows])
    if release:
        (folder / "work.release.json").write_text(json.dumps({"release": release, "list": "work.csv"}), encoding="utf-8")
    return out


GOOD = [("SECRET-1", "COMPLETE", "test_m44_release_manifest.py::test_x", FILE), ("SECRET-2", "PARTIAL", "", "")]


def test_every_place_in_the_repository_carries_the_same_number():
    package = json.loads((ROOT / "apps/frontend/package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / rm.NPM).read_text(encoding="utf-8"))
    nav = (ROOT / "apps/frontend/src/lib/nav.ts").read_text(encoding="utf-8")
    api = json.loads((ROOT / rm.FILES["api_contract"]).read_text(encoding="utf-8"))
    said = {"package.json": package["version"], "lock": lock["version"], "lock root": lock["packages"][""]["version"],
            "pages": re.findall(r'RELEASE_REF = "([^"]+)"', nav), "api contract": api["info"]["version"]}
    assert said == {k: [rm.RELEASE] if k == "pages" else rm.RELEASE for k in said}


def test_the_running_server_says_the_number_in_its_figures():
    from brain_nexus.config.observability import load_metrics_config
    from brain_nexus.infra.app_metrics import AppMetrics

    m = AppMetrics(load_metrics_config({}.get, "test"), "test")
    text = m.registry.render()
    assert f'version="{rm.RELEASE}"' in (text.decode() if isinstance(text, bytes) else text)


def test_a_manifest_carries_the_number_of_all_and_nothing_private(tmp_path, monkeypatch):
    work, broken = rm.open_work(list_in(tmp_path / "w", GOOD), ROOT)
    m, _ = rm.build(ROOT, spec=rm.specification(spec_in(tmp_path / "s")), work=work)
    assert broken == [] and work["items"] == 2 and work["open"] == 1
    assert {m["release"], m["specification"]["release"], m["open_work"]["release"]} == {rm.RELEASE}
    text = json.dumps(m)
    assert "SECRET" not in text and "secret-chapter" not in text and "private text" not in text and str(tmp_path) not in text
    f = tmp_path / "m.json"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv(rm.ENV, str(f))
    said = rm.status()
    assert said["one_number"] is True and [x["part"] for x in said["numbers"]] == ["server", "manifest", "specification", "open_work"]
    assert "1 of 2 items are open; every file it names exists" in said["numbers"][3]["text"]


def test_another_number_is_refused_not_written_down(tmp_path):
    with pytest.raises(ValueError, match="one release has one number"):
        rm.specification(spec_in(tmp_path / "s", "9.9.9"))
    with pytest.raises(ValueError, match="one release has one number"):
        rm.open_work(list_in(tmp_path / "w", GOOD, "9.9.9"), ROOT)
    with pytest.raises(ValueError, match="does not say which release"):
        rm.open_work(list_in(tmp_path / "x", GOOD, None), ROOT)


def test_a_changed_or_missing_file_of_the_specification_is_refused(tmp_path):
    p = spec_in(tmp_path / "s")
    (p.parent / "secret-chapter.md").write_bytes(b"other text!!\n")
    with pytest.raises(ValueError, match="1 of 1 files") as e:
        rm.specification(p)
    assert "secret-chapter" not in str(e.value)
    (p.parent / "secret-chapter.md").unlink()
    with pytest.raises(ValueError, match="1 of 1 files"):
        rm.specification(p)


def test_a_link_that_leads_nowhere_is_counted_and_named_only_to_the_builder(tmp_path):
    rows = [*GOOD, ("SECRET-3", "PARTIAL", "test_never_written.py::test_y", f"core/release_manifest.py; {FILE}; apps/gone/away.ts")]
    work, broken = rm.open_work(list_in(tmp_path / "w", rows), ROOT)
    assert broken == ["SECRET-3: apps/gone/away.ts", "SECRET-3: test_never_written.py"] and work["broken_links"] == 2
    m, _ = rm.build(ROOT, work=work)
    assert "never_written" not in json.dumps(m) and "2 links to files lead nowhere" in rm.numbers(m)[3]["text"]


def test_what_was_not_compared_says_so_and_an_older_manifest_is_no_match(tmp_path, monkeypatch):
    monkeypatch.delenv(rm.ENV, raising=False)
    said = rm.status()
    assert said["release"] == rm.RELEASE and said["one_number"] is None
    assert [(x["part"], x["release"]) for x in said["numbers"]] == [("server", rm.RELEASE), ("specification", None), ("open_work", None)]
    m, _ = rm.build(ROOT)
    f = tmp_path / "m.json"
    monkeypatch.setenv(rm.ENV, str(f))
    for release, one in ((rm.RELEASE, None), ("5.0.1", False)):
        body = {**{k: v for k, v in m.items() if k != "manifest_sha256"}, "release": release}
        f.write_text(json.dumps({**body, "manifest_sha256": rm._sha(rm.canonical(body))}), encoding="utf-8")
        assert rm.status()["one_number"] is one
    f.write_text(f.read_text(encoding="utf-8").replace("5.0.1", rm.RELEASE), encoding="utf-8")  # changed by hand: nothing of it counts
    assert rm.status()["state"] == "CHANGED" and [x["part"] for x in rm.status()["numbers"]] == ["server", "specification", "open_work"]


def test_the_command_refuses_with_words_and_writes_nothing(tmp_path):
    done = subprocess.run([sys.executable, str(ROOT / "tools/release/manifest.py"), "build", "--out", str(tmp_path / "o"),
                           "--specification", str(spec_in(tmp_path / "s", "9.9.9"))], capture_output=True, text=True, timeout=120)
    assert done.returncode == 2 and "refused: the specification carries the number" in done.stdout and not (tmp_path / "o").exists()
