"""The program that installs releases on a server (PROPOSED ADR-0082), against a pretended server: every command it gives is answered here, and the
power can go at each of them. The real thing runs on throwaway machines (tools/ci/release_walk.sh)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain_nexus.tests.m47_release import package, tool

OLD, NEW, TREE = "0" * 40, "a" * 40, "e" * 40
U = tool("infra/deploy/host/release_updater.example.py")
FORM = "# my form\nBN_DEPLOY_ENV=staging\nBN_BACKEND_IMAGE=\nBN_MEDIA_WORKER_IMAGE=mine\nOPENAI_API_KEY=x\n"


class PowerCut(BaseException):
    pass


class Server:
    """Code, tables, running program and form of one server; a program never starts on tables of another release."""

    def __init__(self, tmp: Path, monkeypatch, *, database: bool = False, ordered: bool = True, kinds=("routine",), raw: str | None = None):
        self.tmp, self.database, self.raw = tmp, database, raw or package(NEW)
        p = json.loads(self.raw)
        self.code, self.tables, self.runs, self.saved, self.stopped = OLD, "old", OLD, None, False
        self.fail: set[str] = set()       # commands that do not work; "health:NEW" only for the new release
        self.cut, self.n, self.said, self.events, self.commands = None, 0, [], {}, []
        self.run = {"run_id": "r1", "commit": NEW, "from_commit": OLD, "package_sha256": hashlib.sha256(self.raw.encode()).hexdigest(), "images": p["images"],
                    "kinds": list(kinds), "ordered": ordered, "trial_minutes": 15}
        self.next, self.go, self.settled, self.given, self.label = True, True, False, False, NEW
        for d in ("etc", "state/logs", "repo", "setup", "backups/premigrate", "backups/staging"):
            (tmp / d).mkdir(parents=True)
        (tmp / "etc/deploy.env").write_text("BN_DEPLOY_ENV=staging\nBN_DB_NAME=db\nBN_BACKEND_IMAGE=old\nBN_PUBLIC_HOST=h\n", encoding="utf-8")
        self.form = tmp / "setup/server.env"
        self.form.write_text(FORM, encoding="utf-8")
        self.clock = 1000.0
        monkeypatch.setattr(U, "BACKUPS", tmp / "backups")
        monkeypatch.setattr(U, "put_program", lambda *_a: self.said.append("own program renewed"))
        monkeypatch.setattr(U.os, "readlink", lambda _p: "20261228T000000Z")
        monkeypatch.setattr(U.shutil, "disk_usage", lambda _p: SimpleNamespace(free=10**13 if "disk" not in self.fail else 1))
        monkeypatch.setattr(U.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(U.time, "sleep", lambda s: setattr(self, "clock", self.clock + s))

    def updater(self):
        conf = {"repo": str(self.tmp / "repo"), "form": str(self.form), "trust": "/t", "source": "registry/release"}
        return U.Updater(conf, self.tmp / "state", self.tmp / "etc", self.sh)

    def tick(self) -> str:
        try:
            return self.updater().tick()
        except U.Failed as e:
            return str(e)

    def sh(self, *cmd, given=None, limit=0, ok=True):
        self.n += 1
        if self.cut == self.n:
            raise PowerCut
        text = " ".join(cmd)
        name = Path(cmd[0]).name
        step = f"{name if name != 'bash' else Path(cmd[1]).name.split('.')[0]} {cmd[2] if name == 'bash' else cmd[-1]}"
        self.commands.append(step)
        out, bad = self.answer(name, cmd, text, given)
        r = subprocess.CompletedProcess(cmd, int(bad), out, "")
        if ok and bad:
            raise U.Failed(f"{name} did not work")
        return r

    def answer(self, name, cmd, text, given):
        if name == "git":
            a = cmd[5:]
            if a[0] == "checkout":
                self.code = a[-1]
            return {"rev-parse": self.code if a[-1] == "HEAD" else ("f" * 40 if "tree" in self.fail else TREE), "status": "M x" if "dirty" in self.fail else "",
                    "diff": "M\tapps/backend/src/brain_nexus/core/clients.py" + ("\nA\tapps/backend/migrations/versions/0200_x.py" if self.database else ""),
                    "show": "x", "log": "maker@bn.test\nMaker\nHelper <helper@bn.test>"}.get(a[0], ""), a[0] == "merge-base" and a[-1] in self.fail
        if name == "bn" and "release_desk.py" in text:
            return self.desk(cmd[-1], json.loads(given))
        if name == "bn":
            if cmd[1] == "stop":
                self.stopped = True
            return "1000", False
        if name == "docker":
            if cmd[1] == "run":
                sha = hashlib.sha256(json.loads(given)["package"].encode()).hexdigest()
                return json.dumps({"trusted": "proof" not in self.fail, "package_sha256": sha}), "proof" in self.fail
            if cmd[1] == "cp":
                Path(cmd[3]).write_bytes(self.raw.encode() if "package" in cmd[2] else b"{}")
            if cmd[1] == "pull" and cmd[-1].startswith("registry/"):
                return "", not cmd[-1].endswith(("newest", NEW))
            if cmd[1:3] == ("image", "inspect"):
                return json.dumps([{"RepoDigests": [cmd[3]], "Config": {"Labels": {"org.opencontainers.image.revision": self.label}}}]), False
            return "", "pull" in self.fail
        if name == "systemctl":
            return "activating" if "nightly" in self.fail else "inactive", False
        if name == "python3":
            return "{}", "restore_verify" in self.fail
        if name == "bash":
            return self.step("move:" + cmd[2] if "move_data" in cmd[1] else cmd[2])
        return "1000 x", name in self.fail

    def step(self, s):
        new = self.code == NEW
        if s in self.fail or f"{s}:{'NEW' if new else 'OLD'}" in self.fail:
            return "", True
        fits = self.tables == ("new" if new and self.database else "old")
        if s == "backup":
            d = self.tmp / "backups/staging/20261228T000000Z/db"
            d.mkdir(parents=True, exist_ok=True)
            self.saved = self.tables
        elif s == "migrate":
            self.tables = "new" if self.database else self.tables
        elif s == "start":
            if not fits:
                return "", True
            self.runs, self.stopped = self.code, False
        elif s == "health":
            return "", self.runs != self.code or self.stopped or not fits
        elif s == "move:aside":
            assert self.stopped
            self.tables = None
        elif s == "move:check":
            return "", self.tables is not None
        elif s == "move:restore":
            self.tables = self.saved
        elif s == "move:undo":
            self.tables = None
        return "", False

    def desk(self, what, d):
        if self.stopped or "desk" in self.fail:
            return "", True
        if what == "offer":
            self.given = d
            return json.dumps({"candidate_id": "c"}), False
        if what == "next":
            if self.next and self.given and not self.events.get("begun"):
                self.events["begun"] = True
                return json.dumps({"run": self.run}), False
            return json.dumps({"run": None, "open": None, "why": ["nothing to do"]}), False
        if what == "still":
            return json.dumps({"go": self.go, "settled": self.settled, "why": [] if self.go else ["stopped by a person"]}), False
        for e in d["events"]:
            self.events[e["number"]] = e["event"]
        return json.dumps({"kept": 1}), False

    @property
    def told(self):
        return [v for k, v in self.events.items() if k != "begun"]

    def good(self, code):
        """The server runs this release, on its tables, and the form is the one of this release."""
        form = self.form.read_text(encoding="utf-8")
        assert (self.code, self.runs, self.stopped) == (code, code, False) and self.tables == ("new" if code == NEW and self.database else "old")
        assert (form == FORM) is (code == OLD) and "OPENAI_API_KEY=x" in form


@pytest.fixture
def server(tmp_path, monkeypatch):
    n = iter(range(10_000))
    return lambda **kw: Server(tmp_path / str(next(n)), monkeypatch, **kw)


@pytest.mark.parametrize("database", [False, True])
def test_a_good_release_is_installed_once(server, database):
    s = server(database=database)
    assert s.tick() == f"{NEW[:12]}: finished"
    s.good(NEW)
    assert s.told == ["images", *(["stopping"] if database else []), "backup", "switching", "installed", "healthy", "trial", "finished"]
    form = s.form.read_text(encoding="utf-8")
    assert f"BN_BACKEND_IMAGE={s.run['images']['backend']}\n" in form and "=mine" not in form
    assert s.given["makers"] == ["Helper", "Maker", "helper@bn.test", "maker@bn.test"] and s.given["base"] == OLD
    assert ("migrate" in " ".join(s.commands)) is database and s.clock >= 1900
    before = s.n
    assert "nothing to do" in s.tick() and s.told[-1] == "finished" and s.n - before < 25  # known, not brought again
    lines = [json.loads(x) for x in (s.tmp / "state/journal.jsonl").read_text(encoding="utf-8").splitlines()]
    for a, b in zip(lines, lines[1:]):
        assert b["before"] == a["sha256"] == hashlib.sha256(json.dumps({k: v for k, v in a.items() if k != "sha256"}, sort_keys=True).encode()).hexdigest()


@pytest.mark.parametrize("database", [False, True])
@pytest.mark.parametrize("broken", ["files:NEW", "check:NEW", "start:NEW", "health:NEW"])
def test_a_broken_release_goes_back_by_itself_and_is_never_tried_again(server, database, broken):
    s = server(database=database)
    s.fail = {broken}
    assert s.tick() == f"{NEW[:12]}: went_back"
    s.good(OLD)
    assert s.told[-2:] == ["going_back", "went_back"]
    assert ("aside" in " ".join(s.commands)) is (database and broken.startswith(("start", "health")))  # the data only when the tables were changed
    s.fail, s.events = set(), {}
    s.tick()
    assert s.told == ["stopped"] and s.code == OLD  # even when the application would allow it


@pytest.mark.parametrize(("fail", "words"), [
    ("proof", "the proof of this release is not right"), ("dirty", "changed by hand"), ("tree", "other files than its description"), ("FETCH_HEAD", "not on the main line"),
    (NEW, "older than the one that runs"), ("nightly", "the nightly backup runs"), ("desk", "the application")])
def test_what_is_wrong_is_not_even_begun(server, fail, words):
    s = server()
    s.fail = {fail}
    said = s.tick()
    assert words in said and s.told == [] and not (s.tmp / "state/tried").exists()
    s.good(OLD)


@pytest.mark.parametrize(("change", "words"), [
    (lambda s: s.fail.add("restore_verify"), "python3"), (lambda s: s.fail.add("backup"), "backup"), (lambda s: setattr(s, "go", False), "stopped by a person"),
    (lambda s: setattr(s, "label", OLD), "not the one of this commit"), (lambda s: s.run.update(images={}), "another release"),
    (lambda s: s.run.update(package_sha256="0" * 64), "another release"), (lambda s: s.fail.add("sh"), "damaged")])
@pytest.mark.parametrize("database", [False, True])
def test_before_anything_is_changed_it_only_stops(server, change, words, database):
    s = server(database=database)
    change(s)
    if "damaged" in words:
        (s.tmp / "backups/staging/20261228T000000Z/db").mkdir(parents=True)
        (s.tmp / "backups/staging/20261228T000000Z/db/SHA256SUMS").touch()
    assert s.tick() == f"{NEW[:12]}: stopped"
    s.good(OLD)
    assert s.told[-1] == "stopped" and "switching" not in s.told
    assert words in (s.tmp / "state/journal.jsonl").read_text(encoding="utf-8")


def test_its_own_rules_hold_whatever_the_application_says(server):
    for kw in ({"kinds": ["irreversible"], "ordered": False}, {"kinds": ["release_controls"], "ordered": False}, {"raw": package(NEW, failed=["tests"])}):
        s = server(**kw)
        assert s.tick() == f"{NEW[:12]}: stopped" and s.told == ["stopped"]
    s = server(kinds=["release_controls"])
    assert s.tick().endswith("finished") and s.said == ["own program renewed"]
    s = server(database=True)
    s.fail = {"disk"}
    assert s.tick().endswith("stopped") and "stopping" not in s.told


def test_after_a_switch_of_the_rules_it_waits_for_the_right_form(server):
    s = server()
    etc = s.tmp / "etc/deploy.env"
    etc.write_text(etc.read_text(encoding="utf-8").replace("=staging", "=production"), encoding="utf-8")
    assert s.tick() == U.OTHER_KIND and not s.commands and not s.told
    (s.tmp / "state/current.json").write_text('{"phase": "switching"}', encoding="utf-8")   # not even the way back of the other kind of server
    assert s.tick() == U.OTHER_KIND and not s.commands


@pytest.mark.parametrize("database", [False, True])
@pytest.mark.parametrize("broken", [None, "health:NEW"])
def test_the_power_goes_at_every_single_command(server, database, broken):
    whole = server(database=database)
    whole.fail = {broken} if broken else set()
    whole.tick()
    seen = set()
    for n in range(1, whole.n + 1):
        s = server(database=database)
        s.fail, s.cut = {broken} if broken else set(), n
        with pytest.raises(PowerCut):
            s.tick()
        s.cut = None
        had = s.updater().st.get("phase")
        s.tick()  # the timer after the restart
        s.tick()
        end = s.updater().st
        assert not end, (n, had, end.get("phase"))
        s.good(NEW if s.told[-1:] == ["finished"] else OLD)
        if had:
            assert s.told[-1] in ("finished", "stopped", "went_back") and s.told.count("switching") <= 1, (n, had, s.told)
            seen.add(s.told[-1])
    assert seen >= ({"went_back", "stopped"})


def test_a_way_back_that_does_not_work_waits_for_a_person(server):
    s = server(database=True)
    s.fail = {"health:NEW", "move:restore"}
    s.tick()
    assert s.updater().st["phase"] == "needs_person" and "a person has to look" in s.tick()
    before = len(s.commands)
    s.tick()
    assert not [c for c in s.commands[before:] if "install" in c or "checkout" in c]  # it touches nothing until then
    s.fail, s.settled, s.stopped = set(), True, False
    s.tick()
    assert s.updater().st == {}


def test_the_form_keeps_what_the_person_wrote():
    assert U.with_values("A=1\n# B=2\nB=3\nB=4\n", {"B": "5", "C": "6"}) == "A=1\n# B=2\n\nB=5\nC=6\n"
