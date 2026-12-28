"""SBOM (CycloneDX 1.5 JSON) and dependency licence inventory with a policy check (Mission 39 lane I; sandbox).

  python tools/ci/sbom.py [--out DIR] [--summary FILE] [--no-venv-licenses]

Offline and deterministic; no new dependency (standard library only; ``tomllib``):

* backend: every package of ``apps/backend/uv.lock`` (name, version, purl, sha256 of the selected wheel/sdist when the
  lock has one), split into RUNTIME (closure of the project's dependencies, incl. extras: what ``uv sync --no-dev``
  installs into the image) and DEV-ONLY (the ``dev`` group closure minus runtime). Licences come from the installed
  distribution metadata (PEP 639 ``License-Expression``, else ``License``, else trove classifiers) of the Python that
  runs this script; run it with the backend venv (``./dev.sh sbom`` does). Missing metadata is ``UNKNOWN``.
* frontend: every package of ``apps/frontend/package-lock.json`` (lockfile v3: ``license`` and ``dev``/``optional``
  flags per package; ``integrity`` as the hash).

Policy (``tools/ci/license_policy.json``): each SPDX id is ``permissive``, ``weak-copyleft`` (REVIEW) or
``strong-copyleft`` (FLAG); anything else is ``unknown`` (FLAG). ``A OR B`` takes the most permissive option, ``A AND
B`` the least. Reviewed decisions live in ``tools/ci/license_review.json``; only an entry with
``"decision": "accepted"`` AND a named reviewer clears a FLAG (no entry is pre-accepted by this tool). Exit 1 when a
RUNTIME package is flagged and not cleared; DEV-ONLY flags are listed loudly but do not fail (dev tools are not in
the images). Never silent: every flag and review item is printed and written to the reports.

Outputs (``--out``, default ``.local/sbom/<git-sha>``; git-ignored): ``backend.cdx.json``, ``frontend.cdx.json``,
``licenses.csv``, ``licenses.json``, ``policy.json``. ``--summary`` writes the committed Markdown summary.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
UV_LOCK = ROOT / "apps" / "backend" / "uv.lock"
NPM_LOCK = ROOT / "apps" / "frontend" / "package-lock.json"
POLICY = Path(__file__).with_name("license_policy.json")
REVIEW = Path(__file__).with_name("license_review.json")
RANK = {"permissive": 0, "weak-copyleft": 1, "unknown": 2, "strong-copyleft": 3}
VERDICT = {"permissive": "ALLOW", "weak-copyleft": "REVIEW", "unknown": "FLAG", "strong-copyleft": "FLAG"}

# Free-text licence names / trove classifiers -> SPDX (exact, case-insensitive). Unmapped text stays UNKNOWN.
ALIASES = {
    "mit": "MIT", "mit license": "MIT", "the mit license": "MIT", "mit-cmu": "MIT-CMU", "expat": "MIT",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "new bsd license": "BSD-3-Clause", "3-clause bsd": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause", "bsd 3-clause": "BSD-3-Clause", "bsd-2-clause": "BSD-2-Clause",
    "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license, version 2.0": "Apache-2.0", "apache 2": "Apache-2.0",
    "isc": "ISC", "isc license": "ISC", "isc license (iscl)": "ISC",
    "python software foundation license": "PSF-2.0", "psf": "PSF-2.0", "psf-2.0": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "mpl-2.0": "MPL-2.0", "mpl 2.0": "MPL-2.0",
    "gnu lesser general public license v3 (lgplv3)": "LGPL-3.0-only", "lgpl-3.0": "LGPL-3.0-only",
    "gnu lesser general public license v3 or later (lgplv3+)": "LGPL-3.0-or-later",
    "gnu library or lesser general public license (lgpl)": "LGPL-2.1-or-later",
    "gnu general public license v2 (gplv2)": "GPL-2.0-only", "gnu general public license v3 (gplv3)": "GPL-3.0-only",
    "gnu affero general public license v3": "AGPL-3.0-only", "the unlicense (unlicense)": "Unlicense",
    "unlicense": "Unlicense", "zlib": "Zlib", "hpnd": "HPND", "historical permission notice and disclaimer (hpnd)": "HPND",
    "3-clause bsd license": "BSD-3-Clause", "bsd 3-clause license": "BSD-3-Clause",
    "cmu license (mit-cmu)": "MIT-CMU", "zope public license": "ZPL-2.1", "public domain": "LicenseRef-Public-Domain",
}


def _git_sha() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def norm_name(n: str) -> str:
    return re.sub(r"[-_.]+", "-", n).lower()


# ---- licence expressions -----------------------------------------------------------------------------------------
def spdx_of(text: str | None) -> str | None:
    if not text:
        return None
    t = text.strip()
    if "\n" in t or len(t) > 200:  # a full licence text pasted into License: unusable as an id
        first = t.splitlines()[0].strip().lower()
        return ALIASES.get(first)
    return ALIASES.get(t.lower(), t)


def classify(expr: str | None, policy: dict[str, str]) -> str:
    """Category of an SPDX expression (``OR`` = most permissive branch, ``AND``/``WITH`` = least permissive)."""
    if not expr or expr.upper() in ("UNKNOWN", "NOASSERTION", "NONE", "SEE LICENSE IN LICENSE"):
        return "unknown"
    e = expr.strip().strip("()")
    if " OR " in e.upper():
        parts = re.split(r"\s+OR\s+", e, flags=re.I)
        return min((classify(p, policy) for p in parts), key=RANK.__getitem__)
    if " AND " in e.upper():
        parts = re.split(r"\s+AND\s+", e, flags=re.I)
        return max((classify(p, policy) for p in parts), key=RANK.__getitem__)
    lic = re.split(r"\s+WITH\s+", e, flags=re.I)[0].strip("() ")
    return policy.get(lic, policy.get(lic.rstrip("+"), "unknown"))


def _venv_license(name: str) -> tuple[str | None, str]:
    from importlib import metadata

    try:
        md = metadata.metadata(name)
    except metadata.PackageNotFoundError:
        return None, "not-installed"
    expr = md.get("License-Expression")
    if expr:
        return expr.strip(), "License-Expression"
    lic = spdx_of(md.get("License"))
    if lic and lic.upper() not in ("UNKNOWN", ""):
        return lic, "License"
    trove = [c.split("::")[-1].strip() for c in (md.get_all("Classifier") or []) if c.startswith("License ::")]
    mapped = [ALIASES.get(t.lower()) for t in trove]
    mapped = [m for m in mapped if m]
    if mapped:
        return " OR ".join(sorted(set(mapped))), "classifier"
    if is_mit([f.read_text(encoding="utf-8") or "" for f in metadata.files(name) or [] if f.name in (md.get_all("License-File") or []) and ".dist-info" in str(f)]):
        return "MIT", "license-file"
    return None, "no-license-metadata"


_MIT = ("permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the \"software\"), to deal in the "
        "software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the "
        "software, and to permit persons to whom the software is furnished to do so, subject to the following conditions: the above copyright notice and this permission "
        "notice shall be included in all copies or substantial portions of the software. the software is provided \"as is\", without warranty of any kind, express or "
        "implied, including but not limited to the warranties of merchantability, fitness for a particular purpose and noninfringement. in no event shall the authors or "
        "copyright holders be liable for any claim, damages or other liability, whether in an action of contract, tort or otherwise, arising from, out of or in connection "
        "with the software or the use or other dealings in the software.")


def is_mit(texts: list[str]) -> bool:
    """A package without a licence field that ships exactly one licence file, and that file is the MIT licence word for word: a title, copyright lines, the text."""
    if len(texts) != 1:
        return False
    head, sep, rest = " ".join(texts[0].lower().split()).partition("permission is hereby granted")
    return re.fullmatch(r"(?:(?:the )?mit license )?(?:copyright .{1,200} )?", head) is not None and sep + rest == _MIT


# ---- backend (uv.lock) -------------------------------------------------------------------------------------------
# PEP 508 environment of the backend image (python:3.12 on Linux, CPython). Markers are evaluated against it so a
# platform-only dependency (e.g. ``sys_platform == 'emscripten'``) is reported as not installed, not as runtime.
TARGET_ENV = {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
              "implementation_name": "cpython", "platform_python_implementation": "CPython",
              "python_version": "3.12", "python_full_version": "3.12.0", "platform_machine": "x86_64"}
_ATOM = re.compile(r"""(\w+)\s*(==|!=)\s*'([^']*)'""")


def marker_applies(marker: str | None, env: dict[str, str] = TARGET_ENV) -> bool:
    """Evaluate the ``==``/``!=`` marker subset used by uv.lock; an unsupported marker raises (never guessed)."""
    if not marker:
        return True

    def atom(m: re.Match[str]) -> str:
        var, op, val = m.groups()
        if var not in env:
            raise ValueError(f"unsupported marker variable: {var}")
        return str((env[var] == val) if op == "==" else (env[var] != val))

    expr = _ATOM.sub(atom, marker)
    if not re.fullmatch(r"[\s()]*((True|False|and|or|not)[\s()]*)+", expr):
        raise ValueError(f"unsupported marker: {marker}")
    return bool(eval(expr, {"__builtins__": {}}, {}))  # noqa: S307 - only True/False/and/or/not/parens remain


def backend_components(use_venv: bool = True) -> list[dict[str, Any]]:
    lock = tomllib.loads(UV_LOCK.read_text(encoding="utf-8"))
    pkgs = {norm_name(p["name"]): p for p in lock["package"]}
    project = next(p for p in lock["package"] if (p.get("source") or {}).get("virtual"))

    def closure(seeds: list[dict[str, Any]]) -> set[str]:
        seen: set[str] = set()
        stack = list(seeds)
        while stack:
            d = stack.pop()
            if not marker_applies(d.get("marker")):
                continue
            n = norm_name(d["name"])
            p = pkgs.get(n)
            key = n
            extras = d.get("extra") or []
            if key in seen and not extras:
                continue
            seen.add(key)
            if p is None:
                continue
            stack += list(p.get("dependencies") or [])
            for x in extras:
                stack += list((p.get("optional-dependencies") or {}).get(x) or [])
        return seen

    runtime = closure(list(project.get("dependencies") or []))
    dev = closure([d for g in (project.get("dev-dependencies") or {}).values() for d in g]) - runtime
    out = []
    for n, p in sorted(pkgs.items()):
        if p is project:
            continue
        scope = "runtime" if n in runtime else ("dev" if n in dev else "unused")  # unused: other platform/group
        art = (p.get("wheels") or [None])[0] or p.get("sdist") or {}
        h = (art.get("hash") or "").removeprefix("sha256:")
        lic, src = _venv_license(p["name"]) if use_venv else (None, "not-read")
        out.append({"ecosystem": "pypi", "name": p["name"], "version": p.get("version", ""), "scope": scope,
                    "purl": f"pkg:pypi/{n}@{p.get('version', '')}", "sha256": h or None,
                    "license": lic or "UNKNOWN", "license_source": src})
    return out


# ---- frontend (package-lock.json v3) -----------------------------------------------------------------------------
def frontend_components() -> list[dict[str, Any]]:
    lock = json.loads(NPM_LOCK.read_text(encoding="utf-8"))
    out = []
    for path, p in sorted((lock.get("packages") or {}).items()):
        if not path:
            continue
        name = p.get("name") or path.rsplit("node_modules/", 1)[-1]
        ver = p.get("version", "")
        scope = "dev" if p.get("dev") else "runtime"
        lic = p.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        purl_name = name.replace("@", "%40", 1) if name.startswith("@") else name
        out.append({"ecosystem": "npm", "name": name, "version": ver, "scope": scope, "path": path,
                    "optional": bool(p.get("optional") or p.get("devOptional")),
                    "purl": f"pkg:npm/{purl_name}@{ver}", "integrity": p.get("integrity"),
                    "license": str(lic) if lic else "UNKNOWN", "license_source": "package-lock"})
    return out


# ---- CycloneDX ---------------------------------------------------------------------------------------------------
def cyclonedx(app: str, comps: list[dict[str, Any]], sha: str) -> dict[str, Any]:
    def comp(c: dict[str, Any]) -> dict[str, Any]:
        d: dict[str, Any] = {"type": "library", "bom-ref": c["purl"] + (f"#{c['path']}" if c.get("path") else ""),
                             "name": c["name"], "version": c["version"], "purl": c["purl"],
                             "scope": "required" if c["scope"] == "runtime" else "optional",
                             "properties": [{"name": "bn:scope", "value": c["scope"]},
                                            {"name": "bn:license_source", "value": c["license_source"]}]}
        if c["license"] != "UNKNOWN":
            d["licenses"] = [{"expression": c["license"]}]
        if c.get("sha256"):
            d["hashes"] = [{"alg": "SHA-256", "content": c["sha256"]}]
        if c.get("integrity"):
            d["properties"].append({"name": "npm:integrity", "value": c["integrity"]})
        return d

    body = json.dumps([c["purl"] for c in comps]).encode()
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "serialNumber": f"urn:uuid:{uuid.UUID(hashlib.sha256(body + sha.encode()).hexdigest()[:32])}",
            "metadata": {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "tools": {"components": [{"type": "application", "name": "brain-nexus tools/ci/sbom.py"}]},
                         "component": {"type": "application", "name": f"brain-nexus-{app}", "version": sha,
                                       "bom-ref": f"brain-nexus-{app}@{sha}"},
                         "properties": [{"name": "bn:source_lock", "value": "apps/backend/uv.lock" if app == "backend"
                                         else "apps/frontend/package-lock.json"}]},
            "components": [comp(c) for c in comps]}


# ---- policy ------------------------------------------------------------------------------------------------------
def evaluate(comps: list[dict[str, Any]]) -> dict[str, Any]:
    policy = json.loads(POLICY.read_text(encoding="utf-8"))["spdx"]
    reviews = json.loads(REVIEW.read_text(encoding="utf-8")).get("entries", []) if REVIEW.exists() else []

    def cleared(c: dict[str, Any]) -> dict[str, Any] | None:
        for r in reviews:
            if r.get("ecosystem") == c["ecosystem"] and norm_name(r.get("name", "")) == norm_name(c["name"]) \
                    and r.get("version") in (None, "*", c["version"]):
                return r
        return None

    rows, flagged, review = [], [], []
    for c in comps:
        if c["scope"] == "unused":
            continue
        cat = classify(c["license"], policy)
        verdict = VERDICT[cat]
        r = cleared(c)
        accepted = bool(r and r.get("decision") == "accepted" and (r.get("reviewer") or "").strip()
                        and not str(r.get("reviewer")).upper().startswith(("PENDING", "HELD", "TBD")))
        row = {**{k: c[k] for k in ("ecosystem", "name", "version", "scope", "license", "license_source")},
               "category": cat, "verdict": verdict, "review_status": (r or {}).get("decision", ""),
               "review_note": (r or {}).get("reason", "")}
        if verdict == "FLAG" and accepted:
            row["verdict"] = "ACCEPTED"
        rows.append(row)
        if row["verdict"] == "FLAG":
            flagged.append(row)
        elif row["verdict"] == "REVIEW":
            review.append(row)
    runtime_flags = [r for r in flagged if r["scope"] == "runtime"]
    return {"rows": rows, "flagged": flagged, "review": review, "runtime_flagged": runtime_flags,
            "ok": not runtime_flags}


def summary_md(sha: str, be: list, fe: list, pol: dict[str, Any]) -> str:
    def count(cs, scope):
        return sum(1 for c in cs if c["scope"] == scope)

    lines = [
        "# SBOM and licence inventory summary (generated)",
        "",
        f"Generated by `tools/ci/sbom.py` (`./dev.sh sbom`) at commit `{sha}`. Sandbox, pre-T00; AI-run, not gate evidence.",
        "Full reports (CycloneDX 1.5 JSON, licence CSV/JSON) are written to `.local/sbom/<sha>/` (git-ignored).",
        "Policy: `tools/ci/license_policy.json`; reviewed decisions: `tools/ci/license_review.json` (none accepted by",
        "this tool; a FLAG clears only with a named reviewer's `accepted` decision).",
        "",
        "| Lockfile | Runtime | Dev-only | Not installed (other platforms/groups) |",
        "|---|---|---|---|",
        f"| `apps/backend/uv.lock` | {count(be, 'runtime')} | {count(be, 'dev')} | {count(be, 'unused')} |",
        f"| `apps/frontend/package-lock.json` | {count(fe, 'runtime')} | {count(fe, 'dev')} | 0 |",
        "",
        "| Verdict | Runtime | Dev-only |",
        "|---|---|---|",
    ]
    for v in ("ALLOW", "REVIEW", "FLAG", "ACCEPTED"):
        rt = sum(1 for r in pol["rows"] if r["verdict"] == v and r["scope"] == "runtime")
        dv = sum(1 for r in pol["rows"] if r["verdict"] == v and r["scope"] == "dev")
        lines.append(f"| {v} | {rt} | {dv} |")
    lines += ["", f"Policy result: **{'PASS' if pol['ok'] else 'FAIL'}** (fails only on a FLAG in a runtime package).",
              ""]
    for title, items in (("FLAG (strong copyleft or unknown licence)", pol["flagged"]),
                         ("REVIEW (weak copyleft: linking/notice obligations to confirm)", pol["review"])):
        lines += [f"## {title}", ""]
        if not items:
            lines += ["None.", ""]
            continue
        lines += ["| Ecosystem | Package | Version | Scope | Licence | Source | Review |", "|---|---|---|---|---|---|---|"]
        for r in sorted(items, key=lambda x: (x["scope"], x["ecosystem"], x["name"])):
            lines.append(f"| {r['ecosystem']} | `{r['name']}` | {r['version']} | {r['scope']} | `{r['license']}` | "
                         f"{r['license_source']} | {r['review_status'] or 'not reviewed'} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None)
    ap.add_argument("--summary", default=None, help="write the Markdown summary here")
    ap.add_argument("--no-venv-licenses", action="store_true", help="do not read installed metadata (all UNKNOWN)")
    a = ap.parse_args(argv)
    sha = _git_sha()
    out = Path(a.out) if a.out else ROOT / ".local" / "sbom" / sha
    out.mkdir(parents=True, exist_ok=True)
    be = backend_components(use_venv=not a.no_venv_licenses)
    fe = frontend_components()
    not_installed = [c["name"] for c in be if c["scope"] != "unused" and c["license_source"] == "not-installed"]
    (out / "backend.cdx.json").write_text(json.dumps(cyclonedx("backend", be, sha), indent=1), encoding="utf-8")
    (out / "frontend.cdx.json").write_text(json.dumps(cyclonedx("frontend", fe, sha), indent=1), encoding="utf-8")
    pol = evaluate(be + fe)
    with (out / "licenses.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(pol["rows"][0]))
        w.writeheader()
        w.writerows(pol["rows"])
    (out / "licenses.json").write_text(json.dumps(pol["rows"], indent=1), encoding="utf-8")
    (out / "policy.json").write_text(json.dumps({k: v for k, v in pol.items() if k != "rows"}, indent=1),
                                     encoding="utf-8")
    if a.summary:
        Path(a.summary).write_text(summary_md(sha, be, fe, pol) + "\n", encoding="utf-8")
    print(f"sbom: backend {len(be)} packages ({sum(c['scope'] == 'runtime' for c in be)} runtime), frontend {len(fe)} "
          f"({sum(c['scope'] == 'runtime' for c in fe)} runtime) -> {out}")
    if not_installed:
        print(f"sbom: WARNING {len(not_installed)} locked packages are not installed in this interpreter, licence "
              f"UNKNOWN (run with the backend venv): {', '.join(sorted(not_installed)[:10])}")
    for r in pol["flagged"]:
        print(f"  FLAG   [{r['scope']}] {r['ecosystem']} {r['name']} {r['version']}: {r['license']} ({r['category']})")
    for r in pol["review"]:
        print(f"  REVIEW [{r['scope']}] {r['ecosystem']} {r['name']} {r['version']}: {r['license']}")
    print(f"licence policy: {'PASS' if pol['ok'] else 'FAIL'} ({len(pol['flagged'])} flagged, "
          f"{len(pol['runtime_flagged'])} in runtime packages; {len(pol['review'])} for review)")
    return 0 if pol["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
