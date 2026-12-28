#!/usr/bin/env python3
"""BRAIN NEXUS: installs releases on this server by itself, one at a time (Mission 47, PROPOSED ADR-0082). TEMPLATE, needs only Python and Docker.

It is off until a person switches it on once, as root, from the release folder:
  python3 infra/deploy/host/release_updater.example.py enable --form FORM --confirm HOST   FORM = the filled server.env, HOST = the address of the website
Afterwards a timer starts it every two minutes and people use the page "Releases". On the server there is only:
  brain-nexus-release status                     what it does now, what it did last, why it waits
  brain-nexus-release disable                    off; nothing else changes
  brain-nexus-release settled --confirm RUN      only when the website cannot be opened: a person repaired the server after a way back that did not work

What it does: brings the newest release of our own build to the application, asks for one that may be installed, and then, with its own copy of the rules about
who may build a release: checks the proof, the commit, every fixed check and the three programs again; makes a backup, opens and compares it; installs with the
same commands a person would use (install.example.sh); watches the health; goes back to the release before if anything is wrong. It never tries a release
twice. After a power cut it stops cleanly, or goes back. What it does is written to a file that only grows, and to the application.
The website has no way to start it, and it gives the website no rights on this server.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ETC, STATE = Path("/etc/brain-nexus"), Path("/var/lib/brain-nexus/release")
CONF, SELF, UNITS = ETC / "release", Path("/usr/local/sbin/brain-nexus-release"), Path("/etc/systemd/system")
BN, BACKUPS = "/usr/local/sbin/bn", Path("/var/backups/brain-nexus")
MIGRATIONS, TRUST = "apps/backend/migrations/versions/", "apps/backend/src/brain_nexus/config"
HOUR = 3600
FORM_KEYS = {"backend": "BN_BACKEND_IMAGE", "frontend": "BN_FRONTEND_IMAGE", "media": "BN_MEDIA_WORKER_IMAGE"}
ALWAYS_PERSON = {"irreversible", "release_controls", "unsorted"}
BEFORE = ("images", "stopping", "backup")   # until here nothing was installed: a power cut only stops the attempt


class Failed(Exception):
    """One step did not work. The text is short and holds no output of a program: that is in the log of the server."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def keep(path: Path, text: str, mode: int = 0o600) -> None:
    """Whole or not at all, also when the power goes."""
    tmp = path.with_name(path.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if os.name == "posix":
        d = os.open(path.parent, os.O_RDONLY)
        os.fsync(d)
        os.close(d)


def with_values(form: str, values: dict[str, str]) -> str:
    """The form with these lines set; everything else stays as the person wrote it."""
    lines = form.splitlines()
    for k, v in values.items():
        at = [i for i, x in enumerate(lines) if x.startswith(k + "=")]
        for i in at[:-1]:
            lines[i] = ""
        if at:
            lines[at[-1]] = f"{k}={v}"
        else:
            lines.append(f"{k}={v}")
    return "\n".join(lines) + "\n"


OTHER_KIND = "the form and this server are not of the same kind (staging, production): switch it on again with the form of this server"


class Updater:
    def __init__(self, conf: dict, state: Path = STATE, etc: Path = ETC, run=None):
        self.repo, self.form, self.conf, self.state, self.etc = Path(conf["repo"]), Path(conf["form"]), conf, state, etc
        self.host = self.repo / "infra/deploy/host"
        self.sh = run or self._sh
        self.st: dict = json.loads((state / "current.json").read_text(encoding="utf-8")) if (state / "current.json").exists() else {}

    # ---- small things -------------------------------------------------------------------------------------------------------------
    def _sh(self, *cmd: str, given: str | None = None, limit: int = HOUR, ok: bool = True) -> subprocess.CompletedProcess:
        log = self.state / "logs" / f"{self.st.get('run_id', 'idle')}.log"
        try:
            r = subprocess.run(cmd, input=given, capture_output=True, encoding="utf-8", errors="replace", timeout=limit)
        except subprocess.TimeoutExpired:
            r = subprocess.CompletedProcess(cmd, 124, "", "it took too long")
        if self.st.get("run_id") or r.returncode:
            fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(f"--- {now()} {' '.join(cmd)[:300]} -> {r.returncode}\n{r.stdout[-20000:]}{r.stderr[-20000:]}\n")
        if ok and r.returncode:
            raise Failed(f"{Path(cmd[0]).name} {' '.join(x for x in cmd[1:3] if '/' not in x)}".strip() + " did not work")
        return r

    def git(self, *a: str, ok: bool = True) -> str:
        return self.sh("git", "-c", f"safe.directory={self.repo}", "-C", str(self.repo), *a, ok=ok).stdout.strip()

    def install(self, step: str, *a: str, limit: int = HOUR) -> None:
        r = self.sh("bash", str(self.host / "install.example.sh"), step, *a, limit=limit, ok=False)
        if r.returncode:
            raise Failed(f"the step \"{step}\" of the installation did not work")

    def move(self, step: str, *a: str, ok: bool = True) -> subprocess.CompletedProcess:
        r = self.sh("bash", str(self.host / "move_data.example.sh"), step, *a, limit=3 * HOUR, ok=False)
        if ok and r.returncode:
            raise Failed(f"the step \"{step}\" of the restore did not work")
        return r

    def val(self, key: str, file: Path | None = None) -> str:
        for line in reversed((file or self.etc / "deploy.env").read_text(encoding="utf-8").splitlines()):
            if line.startswith(key + "="):
                return line.partition("=")[2].strip().strip("\"'")
        return ""

    def other_kind(self) -> bool:
        """The form is the one of staging and the server is production, or the other way round (promote.sh was used in between)."""
        return self.val("BN_DEPLOY_ENV", self.form) != self.val("BN_DEPLOY_ENV")

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def desk(self, what: str, given: dict) -> dict | None:
        """The application's answer; None when it cannot be asked."""
        r = self.sh(BN, "exec", "-T", "backend", "python", "scripts/release_desk.py", what, given=json.dumps(given), limit=300, ok=False)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode in (0, 3) else None
        except (ValueError, IndexError):
            return None

    # ---- the record ---------------------------------------------------------------------------------------------------------------
    def write(self, entry: dict) -> None:
        """One line more in the file that only grows; every line carries the digest of the line before."""
        f = self.state / "journal.jsonl"
        last = f.read_text(encoding="utf-8").splitlines()[-1:] if f.exists() else []
        try:
            before = json.loads(last[0])["sha256"] if last else ""
        except (ValueError, KeyError):
            before = "broken line"   # the power went while it was written: said, not hidden
        body = {**entry, "before": before}
        line = json.dumps({**body, "sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()})
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as h:
            h.write(("" if not last or f.read_text(encoding="utf-8").endswith("\n") else "\n") + line + "\n")
            h.flush()
            os.fsync(h.fileno())

    def save(self, **kw) -> None:
        self.st.update(kw)
        keep(self.state / "current.json", json.dumps(self.st, indent=1))

    def note(self, event: str, words: str = "", **kw) -> None:
        e = {"number": len(self.st["events"]) + 1, "event": event, "at": now(), "detail": {"words": words} if words else {}}
        self.save(events=[*self.st["events"], e], phase=event, **kw)   # first here, so that nothing is done that nobody remembers
        self.write({"run": self.st["run_id"], "commit": self.st["commit"], **e})
        print(f"release: {event}{': ' + words if words else ''}", flush=True)
        self.tell()

    def tell(self) -> None:
        new = self.st["events"][self.st["sent"]:]
        if new and self.desk("told", {"run_id": self.st["run_id"], "events": new}):
            self.save(sent=len(self.st["events"]))

    # ---- what can be installed ------------------------------------------------------------------------------------------------------
    def bring(self, tag: str) -> tuple[str, str] | None:
        """(package, proof) as our build published them. They are only data here; nothing of the image is started."""
        ref = f"{self.conf['source']}:{tag}"
        if self.sh("docker", "pull", "--quiet", ref, ok=False).returncode:
            return None
        cid = self.sh("docker", "create", ref, "nothing").stdout.strip()
        try:
            with tempfile.TemporaryDirectory(dir=self.state) as t:
                for f in ("release-package.json", "bundle.json"):
                    self.sh("docker", "cp", f"{cid}:/{f}", f"{t}/{f}")
                return tuple((Path(t) / f).read_bytes().decode("utf-8") for f in ("release-package.json", "bundle.json"))  # type: ignore[return-value]
        finally:
            self.sh("docker", "rm", "-f", cid, ok=False)

    def proven(self, package: str, bundle: str) -> str:
        """The digest of the package when our build signed it: asked of the program of the release that runs now, without network, with this server's own
        copy of whom it trusts."""
        r = self.sh("docker", "run", "--rm", "-i", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                    "-v", f"{self.conf['trust']}:/trust:ro", self.val("BN_BACKEND_IMAGE"), "python", "-m", "brain_nexus.core.release_provenance", "/trust/release_trust.json",
                    given=json.dumps({"package": package, "bundle": json.loads(bundle)}), ok=False)
        try:
            said = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            said = {}
        if r.returncode or said.get("trusted") is not True or said.get("package_sha256") != hashlib.sha256(package.encode()).hexdigest():
            raise Failed(f"the proof of this release is not right: {said.get('why', 'it could not be checked')}")
        return said["package_sha256"]

    def facts(self, commit: str, tree: str) -> dict:
        """What changes between the installed commit and this one, from this server's own copy of the code."""
        if self.git("status", "--porcelain", "--untracked-files=no"):
            raise Failed("files of the release folder were changed by hand on this server")
        self.git("fetch", "--quiet", "origin", "main")
        base = self.head()
        if self.git("rev-parse", f"{commit}^{{tree}}", ok=False) != tree:
            raise Failed("the commit of this release holds other files than its description")
        for a, b, words in ((commit, "FETCH_HEAD", "this release is not on the main line of the code"), (base, commit, "this release is older than the one that runs, or of another line")):
            if self.sh("git", "-c", f"safe.directory={self.repo}", "-C", str(self.repo), "merge-base", "--is-ancestor", a, b, ok=False).returncode:
                raise Failed(words)
        changed = [x.split("\t", 1) for x in self.git("diff", "--name-status", "--no-renames", base, commit).splitlines()]
        sources = {p: self.git("show", f"{commit}:{p}") for s, p in changed if s != "D" and p.startswith(MIGRATIONS) and p.endswith(".py")}
        people = set()
        for x in self.git("log", "--format=%ae%n%an%n%(trailers:key=Co-authored-by,valueonly)", f"{base}..{commit}").splitlines():
            people |= {y.strip() for y in re.split(r"[<>]", x) if y.strip()}
        files, room = [], 2_000_000  # what the reviewing agents read; a file without its difference is known by name only, and then a person looks
        for s, p in changed:
            patch = self.git("diff", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv", base, commit, "--", p) if len(changed) <= 400 and room > 0 else ""
            room -= len(patch)
            files.append({"path": p, "status": s, "patch": patch if room >= 0 else ""})
        return {"base": base, "changed": changed, "sources": sources, "makers": sorted(people), "files": files}

    def offer(self) -> tuple[str, str] | None:
        """Tells the application about the newest release, and once about the one that runs (its proof is evidence for people)."""
        head = self.head()
        own = self.state / f"own-{head}"
        if not own.exists() and (got := self.bring(head)):
            self.proven(*got)
            if self.desk("offer", {"package": got[0], "bundle": json.loads(got[1]), "base": head, "changed": [], "sources": {}, "makers": []}):
                own.touch()
        got = self.bring("newest")
        if got is None:
            return None
        p = json.loads(got[0])
        if p["commit"] == head or p["commit"] in self.tried():
            return None
        self.proven(*got)
        f = self.facts(p["commit"], p["tree"])
        said = self.desk("offer", {"package": got[0], "bundle": json.loads(got[1]), **f})
        if said is None or "refused" in said:
            raise Failed(f"the application does not take this release: {(said or {}).get('why', 'it does not answer')}")
        return got

    def tried(self) -> set[str]:
        f = self.state / "tried"
        return set(f.read_text(encoding="utf-8").split()) if f.exists() else set()

    # ---- one installation -----------------------------------------------------------------------------------------------------------
    def begin(self, got: tuple[str, str], run: dict) -> None:
        p, sha = json.loads(got[0]), self.proven(*got)
        f = self.facts(p["commit"], p["tree"])
        db = any(x[1].startswith(MIGRATIONS) for x in f["changed"])
        again = p["commit"] in self.tried()
        keep(self.state / "tried", "".join(f"{x}\n" for x in sorted(self.tried() | {p["commit"]})))   # before anything else: never a second try
        self.st = {"run_id": run["run_id"], "commit": p["commit"], "from": f["base"], "images": p["images"], "database": db, "events": [], "sent": 0, "phase": "images",
                   "trial_minutes": run["trial_minutes"], "manifest": p["manifest"], "stopped_app": False, "back": [], "kinds": run["kinds"]}
        self.save()
        wrong = [w for w, bad in (
            ("this server tried it before; a release is never tried twice", again),
            ("it is another release than the one that may be installed", (run["commit"], run["package_sha256"], run["from_commit"], run["images"]) != (p["commit"], sha, f["base"], p["images"])),
            ("a fixed check did not pass", not p["checks"] or any(c.get("result") != "success" for c in p["checks"])),
            ("a person has to order this kind of release", bool(ALWAYS_PERSON & set(run["kinds"])) and not run["ordered"])) if bad]
        if wrong:
            return self.note("stopped", wrong[0])
        try:
            self.fetch()
            self.save_data()
        except Failed as e:
            return self.leave(str(e))
        self.switch()

    def fetch(self) -> None:
        for name, ref in self.st["images"].items():
            self.sh("docker", "pull", "--quiet", ref)
            said = json.loads(self.sh("docker", "image", "inspect", ref).stdout)[0]
            if ref not in (said.get("RepoDigests") or []) or ((said.get("Config") or {}).get("Labels") or {}).get("org.opencontainers.image.revision") != self.st["commit"]:
                raise Failed(f"the program \"{name}\" is not the one of this commit")
        self.note("images")

    def may(self) -> None:
        said = self.desk("still", {"run_id": self.st["run_id"]})
        if not said or not said["go"]:
            raise Failed(" ".join(said["why"]) if said else "the application does not answer")

    def save_data(self) -> None:
        """A backup away from this server, opened and compared. With a change of the database the application stops before it, so that nothing is written after it."""
        if self.st["database"]:
            self.room()
            self.may()
            self.note("stopping", stopped_app=True)
            self.sh(BN, "stop")
            self.sh(BN, "up", "-d", "--wait", "postgres")
        link, before = BACKUPS / "premigrate/CURRENT", time.time()
        self.install("backup", limit=4 * HOUR)
        d = BACKUPS / self.val("BN_DEPLOY_ENV") / os.readlink(link)
        db = self.val("BN_DB_NAME")
        if d.stat().st_mtime < before - 60 or not (d / db).is_dir():
            raise Failed("there is no new backup")
        for f in sorted(d.rglob("SHA256SUMS")):
            if self.sh("sh", "-c", 'cd "$1" && sha256sum -c --quiet --strict SHA256SUMS', "_", str(f.parent), ok=False).returncode:
                raise Failed("the backup is damaged")
        self.sh("python3", "-I", str(self.repo / "apps/backend/scripts/restore_verify.py"), "--backup", str(d / db), "--json", limit=2 * HOUR)
        self.note("backup", "It was opened again and holds the same rows.", backup=str(d))
        if not self.st["database"]:
            self.may()   # asked last, right before the change

    def room(self) -> None:
        size = 0
        q = "SELECT coalesce(sum(pg_database_size(oid)), 0)::bigint FROM pg_database"
        size += int(self.sh(BN, "exec", "-T", "postgres", "sh", "-c", 'psql -X -At -U "$POSTGRES_USER" -d postgres -c "$1"', "_", q).stdout.strip())
        for v in self.sh("docker", "volume", "ls", "-q", "--filter", f"name=brain-nexus-{self.val('BN_DEPLOY_ENV')}-").stdout.split():
            size += int(self.sh("du", "-sb", self.sh("docker", "volume", "inspect", "-f", "{{.Mountpoint}}", v).stdout.strip()).stdout.split()[0])
        free = shutil.disk_usage(self.sh("docker", "info", "-f", "{{.DockerRootDir}}").stdout.strip()).free
        if free < 4 * size + 2_000_000_000:   # the backup, and the way back beside the present data
            raise Failed(f"there is not enough free disk for a way back: about {(4 * size + 2_000_000_000) // 10**9} GB are needed")

    def switch(self) -> None:
        shutil.copy2(self.form, self.state / "form.before")
        m = self.form.parent / "activation/release-manifest.json"
        for x in (m, m.with_name(m.name + ".sig")):
            old = self.state / (x.name + ".before")
            old.unlink(missing_ok=True)
            if x.exists():
                shutil.copy2(x, old)
        self.note("switching")
        try:
            self.git("checkout", "--quiet", "--detach", self.st["commit"])
            keep(self.form, with_values(self.form.read_text(encoding="utf-8"), {FORM_KEYS[k]: v for k, v in self.st["images"].items()}))
            if not m.exists() or (json.loads(m.read_text(encoding="utf-8")).get("source") or {}).get("commit") != self.st["commit"]:   # one the owner signed stays
                m.parent.mkdir(mode=0o700, exist_ok=True)
                m.with_name(m.name + ".sig").unlink(missing_ok=True)
                keep(m, json.dumps(self.st["manifest"], indent=2, sort_keys=True) + "\n")
            self.install("files", str(self.form))
            self.install("check")
            if self.st["database"]:
                self.save(migrating=True)
                self.install("migrate")
            self.install("start")
            self.note("installed")
            self.healthy()
            self.note("healthy")
            self.watch()
        except Failed as e:
            return self.go_back(str(e))
        self.note("finished", f"{self.trial()[1]} without a problem.")
        if "release_controls" in self.st["kinds"]:   # a person ordered these new rules; from now on they are the ones of this server
            put_program(self.repo, self.conf["trust"])

    def healthy(self, tries: int = 3) -> None:
        for n in range(tries):
            if self.sh("bash", str(self.host / "install.example.sh"), "health", limit=600, ok=False).returncode == 0:
                return
            if n + 1 < tries:
                time.sleep(20)
        raise Failed("the health checks did not pass")

    def trial(self) -> tuple[int, str]:
        """A rehearsal is shorter than its authorization says; the record then says how long it really was."""
        short = self.conf.get("trial_seconds")
        return (short, f"{short} seconds") if short else (60 * self.st["trial_minutes"], f"{self.st['trial_minutes']} minutes")

    def watch(self) -> None:
        seconds, words = self.trial()
        self.note("trial", f"{words}.")
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            time.sleep(min(60, left))
            self.healthy()

    # ---- when it does not go on ------------------------------------------------------------------------------------------------------
    def leave(self, why: str) -> None:
        """Nothing was installed. If the application was stopped for the backup, it starts again."""
        try:
            if self.st["stopped_app"]:
                self.install("start")
                self.healthy()
        except Failed as e:
            return self.note("needs_person", f"{why}. {e}.")
        self.note("stopped", why)

    def go_back(self, why: str) -> None:
        """The release before, and its data when the database was changed. Every step that is done is remembered, so a power cut only repeats one."""
        if self.st["phase"] != "going_back":
            self.note("going_back", why)
        full = bool(self.st.get("migrating"))
        try:
            for step in ("code", "files", *(("stop", "aside", "database", "temporal", "look", "restore", "finish") if full else ()), "start", "health"):
                if step not in self.st["back"]:
                    getattr(self, f"back_{step}")()
                    self.save(back=[*self.st["back"], step])
        except Failed as e:
            return self.note("needs_person", str(e))
        words = "With the data of the backup from right before the change." if full else "The data was not touched."
        if full:
            self.save(sent=0)   # the restored database does not know what was told after the backup
            try:
                self.install("backup", limit=4 * HOUR)   # also switches the nightly backup on again
            except Failed:
                words += " The backup after it did not work: look at it."
        self.note("went_back", words)

    def back_code(self) -> None:
        self.git("checkout", "--quiet", "--detach", self.st["from"])
        keep(self.form, (self.state / "form.before").read_text(encoding="utf-8"))
        for x in ("release-manifest.json", "release-manifest.json.sig"):
            old, to = self.state / f"{x}.before", self.form.parent / "activation" / x
            if old.exists():
                shutil.copy2(old, to)
            else:
                to.unlink(missing_ok=True)

    def back_files(self) -> None:
        self.install("files", str(self.form))

    def back_stop(self) -> None:
        self.sh(BN, "stop")

    def back_aside(self) -> None:
        r = self.move("aside", self.st["backup"], "--confirm", self.val("BN_DB_NAME"), ok=False)
        if r.returncode and "there is nothing to set aside" not in r.stderr:
            raise Failed("the step \"aside\" of the restore did not work")

    def back_database(self) -> None:
        self.install("database")

    def back_temporal(self) -> None:
        self.install("temporal")

    def back_look(self) -> None:
        self.move("undo", self.st["backup"], ok=False)   # only does something when an earlier try was interrupted in the middle
        self.move("check", self.st["backup"])

    def back_restore(self) -> None:
        if self.move("restore", self.st["backup"], ok=False).returncode:
            self.move("undo", self.st["backup"])
            self.move("restore", self.st["backup"])

    def back_finish(self) -> None:
        self.move("finish")

    def back_start(self) -> None:
        self.install("start")

    def back_health(self) -> None:
        self.healthy()

    # ---- every two minutes -----------------------------------------------------------------------------------------------------------
    def tick(self) -> str:
        """What it did, in one sentence."""
        if self.other_kind():
            return OTHER_KIND
        if self.st:
            phase = self.st["phase"]
            if phase in BEFORE:
                self.leave("the server was restarted in the middle")
            elif phase in ("switching", "installed", "healthy", "trial", "going_back"):
                self.go_back("the server was restarted in the middle")
            self.tell()
            if self.st["phase"] == "needs_person" and not ((self.desk("still", {"run_id": self.st["run_id"]}) or {}).get("settled")):
                return "a person has to look at this server: the way back did not work. Nothing is installed until then"
            if self.st["sent"] < len(self.st["events"]):
                return "the application does not answer; it is told later"
            keep(self.state / f"run-{self.st['run_id']}.json", json.dumps(self.st, indent=1))
            (self.state / "current.json").unlink()
            self.st = {}
        if self.sh("systemctl", "show", "-p", "ActiveState", "--value", "brain-nexus-backup.service", ok=False).stdout.strip() in ("active", "activating"):
            return "the nightly backup runs"
        got = self.offer()
        said = self.desk("next", {"installed": self.head()})
        if said is None:
            return "the application does not answer"
        if said.get("refused"):
            return said["why"]
        if not said["run"]:
            if said.get("open"):   # begun, and this server lost its own note of it: it was at most fetching
                self.st = {"run_id": said["open"], "commit": said["commit"], "events": [], "sent": 0, "phase": "images", "stopped_app": False}
                self.leave("the server lost its note of it")
                return "an attempt that was interrupted at its beginning was ended"
            return "; ".join(said["why"])
        if got is None or json.loads(got[0])["commit"] != said["run"]["commit"]:
            got = self.bring(said["run"]["commit"])
        if got is None:
            self.st = {"run_id": said["run"]["run_id"], "commit": said["run"]["commit"], "events": [], "sent": 0, "phase": "images", "stopped_app": False}
            self.leave("the release cannot be fetched")
        else:
            self.begin(got, said["run"])
        return f"{said['run']['commit'][:12]}: {self.st['phase']}"


# ---- on and off ------------------------------------------------------------------------------------------------------------------------------
def put_program(repo: Path, trust: str) -> None:
    """This program and the rules about who may build a release, as they are in the release that runs now."""
    here = repo / "infra/deploy/host"
    shutil.copyfile(here / "release_updater.example.py", f"{SELF}.new")
    os.chmod(f"{SELF}.new", 0o755)
    os.replace(f"{SELF}.new", SELF)
    for f in ("release_trust.json", "sigstore_trusted_root.json"):
        shutil.copyfile(repo / TRUST / f, Path(trust) / f)
        os.chmod(Path(trust) / f, 0o644)
    for u in ("service", "timer"):
        shutil.copyfile(here / f"brain-nexus-release.{u}.example", UNITS / f"brain-nexus-release.{u}")
    subprocess.run(["systemctl", "daemon-reload"], check=True)


def enable(form: Path, confirm: str) -> str:
    repo, u = Path(__file__).resolve().parents[3], None
    if not (repo / "infra/deploy/host/install.example.sh").exists():
        return "refused: start it from the release folder: python3 infra/deploy/host/release_updater.example.py enable …"
    if not form.is_file() or not (ETC / "deploy.env").is_file():
        return "refused: first the installation (install.sh files … start); FORM is the filled server.env"
    trust = CONF / "trust"
    trust.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF, 0o755)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    source = json.loads((repo / TRUST / "release_trust.json").read_text(encoding="utf-8"))["images"] + "release"
    u = Updater({"repo": str(repo), "form": str(form.resolve()), "trust": str(trust), "source": source})
    if confirm != u.val("BN_PUBLIC_HOST"):
        return f"refused: this server is {u.val('BN_PUBLIC_HOST')}; write --confirm {u.val('BN_PUBLIC_HOST')} if that is the one you mean"
    if u.other_kind():
        return f"refused: {OTHER_KIND}"
    if u.git("status", "--porcelain", "--untracked-files=no"):
        return "refused: files of the release folder were changed by hand"
    for x in STATE.glob("own-*"):   # the proof of the release that runs is told again: after a switch of the rules it is another server for the application
        x.unlink()
    put_program(repo, str(trust))
    keep(CONF / "config.json", json.dumps(u.conf, indent=1) + "\n")
    f = STATE / "journal.jsonl"
    f.touch(mode=0o600)
    subprocess.run(["chattr", "+a", str(f)], check=False)   # the file only grows; a file system without this keeps it as a plain file
    u.write({"at": now(), "event": "switched on", "release": u.head()})
    subprocess.run(["systemctl", "enable", "--now", "brain-nexus-release.timer"], check=True)
    if not u.bring("newest"):
        return "switched on. No release can be fetched yet: either none was published, or this server is not signed in (docker login ghcr.io)"
    return "switched on. Everything else is on the page \"Releases\""


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    e = sub.add_parser("enable")
    e.add_argument("--form", type=Path, required=True)
    e.add_argument("--confirm", required=True)
    for x in ("disable", "status", "run"):
        sub.add_parser(x)
    s = sub.add_parser("settled")
    s.add_argument("--confirm", required=True)
    a = ap.parse_args(argv)
    if os.geteuid() != 0:
        print("run with sudo")
        return 2
    if a.do == "enable":
        said = enable(a.form, a.confirm)
        print(f"release: {said}")
        return 2 if said.startswith("refused") else 0
    if a.do == "disable":
        subprocess.run(["systemctl", "disable", "--now", "brain-nexus-release.timer"], check=False)
        print("release: switched off")
        return 0
    if not (CONF / "config.json").is_file():
        print("release: not switched on")
        return 2
    import fcntl

    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        free = True
    except OSError:
        free = False
    u = Updater(json.loads((CONF / "config.json").read_text(encoding="utf-8")))
    if a.do == "status":
        last = STATE / "last"
        print(json.dumps({"runs": u.head(), "now": u.st.get("phase") or "waits", "installs": u.st.get("commit"), "works_now": not free,
                          "last": last.read_text(encoding="utf-8").strip() if last.exists() else None}, indent=1))
        return 0
    if not free:
        print("release: works already")
        return 0
    if a.do == "settled":
        if u.st.get("phase") != "needs_person" or a.confirm != u.st["run_id"]:
            print(f"release: refused: {u.st.get('run_id', 'nothing')} waits for a person")
            return 2
        u.note("settled", "A person repaired the server and said so on it.")
        return 0
    try:
        said = u.tick()
    except (Failed, OSError, ValueError, KeyError) as x:
        said = f"{x}" if isinstance(x, Failed) else f"broken: {type(x).__name__}: {x}"
    keep(STATE / "last", f"{now()} {said}\n")
    print(f"release: {said}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
