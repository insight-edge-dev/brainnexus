"""Secret and configuration-hygiene scan for CI and ``./dev.sh test security``. Standard library only; no network.

Checks (fail closed; exit 1 on any finding):
1. Tracked files contain no credential-shaped strings (provider keys, cloud keys, private keys, tokens).
   Findings print path, line, rule and a fingerprint, never the matched text. Known synthetic test fixtures are
   allow-listed by fingerprint in ``tools/ci/secret_scan_allowlist.txt`` (one ``<fingerprint> <reason>`` per line).
2. No real env file is tracked (``.env``, ``*.env``, ``.local/**``); templates (``*.example``) are fine.
3. Ignore rules: ``.env``, ``.env.*``, ``.local/``, ``infra/compose/.env`` ignored; ``.env.example`` tracked.
4. The image build context is an allowlist (root ``.dockerignore`` starts with ``**`` and re-excludes ``.env``).
5. No ``NEXT_PUBLIC_*`` variable name looks secret (those values are inlined into the browser bundle).

Usage: python -I tools/ci/secret_scan.py <repo-root>
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

RULES: dict[str, re.Pattern[str]] = {
    "openai-key": re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}"),
    "aws-access-key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "private-key": re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    "github-token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "slack-token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "google-api-key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "bearer-literal": re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._~+/-]{24,}"),
    # Mission 41 lane B: the Cloudinary environment-variable URL form (api key + secret embedded)
    "cloudinary-url": re.compile(r"\bcloudinary://[0-9A-Za-z_-]{6,}:[0-9A-Za-z_-]{8,}@[A-Za-z0-9_-]+"),
}
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".woff", ".woff2", ".lock"}
SECRETISH = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PRIVATE|CREDENTIAL)", re.I)


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def fingerprint(path: str, match: str) -> str:
    return hashlib.sha256(f"{path}:{match}".encode()).hexdigest()[:16]


def load_allowlist(root: Path) -> set[str]:
    f = root / "tools" / "ci" / "secret_scan_allowlist.txt"
    if not f.is_file():
        return set()
    return {ln.split()[0] for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}


def scan(root: Path) -> list[str]:
    problems: list[str] = []
    tracked = [p for p in git(root, "ls-files", "-z").stdout.split("\0") if p]
    allow = load_allowlist(root)

    for rel in tracked:
        name = rel.rsplit("/", 1)[-1]
        if rel.startswith(".local/") or name == ".env" or (name.endswith(".env") and not name.endswith(".example")) \
                or (name.startswith(".env.") and name != ".env.example"):
            problems.append(f"{rel}: a real env/secret file is tracked (only *.example templates may be)")
        p = root / rel
        if p.suffix.lower() in SKIP_SUFFIXES or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), start=1):
            for rule, rx in RULES.items():
                for m in rx.finditer(line):
                    fp = fingerprint(rel, m.group(0))
                    if fp not in allow:
                        problems.append(f"{rel}:{n}: {rule} (fingerprint {fp}; value not shown)")

    must_ignore = [".env", ".env.production", ".local/provider.env", "infra/compose/.env",
                   "apps/backend/.env", "apps/frontend/.env.local"]
    for rel in must_ignore:
        if git(root, "check-ignore", "-q", "--no-index", rel).returncode != 0:
            problems.append(f"{rel}: must be git-ignored")
    if git(root, "check-ignore", "-q", "--no-index", ".env.example").returncode == 0:
        problems.append(".env.example: must NOT be ignored (it is the committed template)")

    di = root / ".dockerignore"
    lines = [ln.strip() for ln in di.read_text(encoding="utf-8").splitlines()] if di.is_file() else []
    body = [ln for ln in lines if ln and not ln.startswith("#")]
    if not body or body[0] != "**" or "**/.env" not in body or "**/.local" not in body:
        problems.append(".dockerignore: must start with '**' (allowlist) and re-exclude **/.env and **/.local")

    fe = root / "apps" / "frontend"
    for f in list(fe.glob("src/**/*.ts*")) + list(fe.glob("app/**/*.ts*")) + list(fe.glob("*.ts")):
        for name in set(re.findall(r"NEXT_PUBLIC_[A-Z0-9_]+", f.read_text(encoding="utf-8"))):
            if SECRETISH.search(name):
                problems.append(f"{f.relative_to(root).as_posix()}: {name} would expose a secret-like value in the bundle")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".").resolve()
    problems = scan(root)
    for p in problems:
        print(f"FAIL {p}")
    print(f"secret scan: {'FAILED' if problems else 'ok'} ({len(problems)} finding(s))")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
