"""Mission 39 lane I: supply-chain inventory (tools/ci/sbom.py, image_sbom.sh, dev.sh sbom). Offline, no network.

Covers: CycloneDX shape for both lockfiles, runtime/dev split with PEP 508 markers evaluated for the Linux image,
licence policy (OR = best branch, AND = worst), unknown/strong-copyleft licences FLAG and fail only for runtime
packages, a review entry clears a FLAG only with decision=accepted AND a named reviewer, and the committed review
file pre-accepts nothing. Sandbox, pre-T00; not gate evidence.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[5]
TOOLS = REPO / "tools" / "ci"


def _sbom():
    spec = importlib.util.spec_from_file_location("bn_sbom_m39i", TOOLS / "sbom.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


POLICY = json.loads((TOOLS / "license_policy.json").read_text(encoding="utf-8"))["spdx"]


@pytest.mark.parametrize("expr,cat", [
    ("MIT", "permissive"), ("Apache-2.0 OR MIT", "permissive"), ("GPL-2.0-only OR MIT", "permissive"),
    ("Apache-2.0 AND LGPL-3.0-or-later", "weak-copyleft"), ("MIT AND GPL-3.0-only", "strong-copyleft"),
    ("(MIT OR Apache-2.0)", "permissive"), ("GPL-2.0-or-later WITH Classpath-exception-2.0", "strong-copyleft"),
    ("UNKNOWN", "unknown"), ("", "unknown"), (None, "unknown"), ("Some-Custom-EULA", "unknown"),
    ("AGPL-3.0-only", "strong-copyleft"), ("MPL-2.0", "weak-copyleft"),
])
def test_licence_expression_classification(expr, cat):
    assert _sbom().classify(expr, POLICY) == cat


def test_marker_evaluation_targets_the_linux_image_and_refuses_unknown_markers():
    m = _sbom()
    assert m.marker_applies(None)
    assert m.marker_applies("sys_platform != 'emscripten'")
    assert not m.marker_applies("sys_platform == 'win32'")
    assert m.marker_applies("implementation_name != 'pypy' and sys_platform != 'emscripten'")
    assert not m.marker_applies("sys_platform == 'win32' or sys_platform == 'emscripten'")
    with pytest.raises(ValueError):
        m.marker_applies("extra_thing == 'x'")
    with pytest.raises(ValueError):
        m.marker_applies("python_version >= '3.8'")  # unsupported operator: refused, never guessed


def test_backend_and_frontend_sboms_are_cyclonedx_with_scopes():
    m = _sbom()
    be = m.backend_components()
    fe = m.frontend_components()
    names = {c["name"]: c for c in be}
    assert names["fastapi"]["scope"] == "runtime" and names["pytest"]["scope"] == "dev"
    assert names["httpx2-jsfetch"]["scope"] == "unused"  # emscripten-only: not in the Linux image
    assert all(c["purl"].startswith("pkg:pypi/") for c in be)
    assert any(c["scope"] == "runtime" for c in fe) and any(c["scope"] == "dev" for c in fe)
    bom = m.cyclonedx("backend", be, "deadbee")
    assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.5"
    assert bom["serialNumber"].startswith("urn:uuid:") and len(bom["components"]) == len(be)
    refs = [c["bom-ref"] for c in m.cyclonedx("frontend", fe, "deadbee")["components"]]
    assert len(refs) == len(set(refs))  # nested duplicate npm packages keep distinct refs


def _comp(name, lic, scope="runtime", eco="pypi"):
    return {"ecosystem": eco, "name": name, "version": "1.0", "scope": scope, "license": lic,
            "license_source": "test", "purl": f"pkg:{eco}/{name}@1.0"}


def test_policy_fails_on_runtime_flags_only_and_review_needs_a_named_reviewer(tmp_path, monkeypatch):
    m = _sbom()
    comps = [_comp("ok", "MIT"), _comp("weak", "LGPL-3.0-only"), _comp("gpl", "GPL-3.0-only"),
             _comp("nolicence", "UNKNOWN"), _comp("devgpl", "AGPL-3.0-only", scope="dev"),
             _comp("other", "GPL-3.0-only", scope="unused")]
    review = tmp_path / "review.json"
    monkeypatch.setattr(m, "REVIEW", review)
    review.write_text(json.dumps({"entries": []}), encoding="utf-8")
    pol = m.evaluate(comps)
    assert not pol["ok"]
    assert {r["name"] for r in pol["runtime_flagged"]} == {"gpl", "nolicence"}
    assert {r["name"] for r in pol["flagged"]} == {"gpl", "nolicence", "devgpl"}
    assert [r["name"] for r in pol["review"]] == ["weak"]
    assert "other" not in {r["name"] for r in pol["rows"]}
    # A pending or reviewer-less "accepted" entry does not clear anything.
    review.write_text(json.dumps({"entries": [
        {"ecosystem": "pypi", "name": "gpl", "decision": "PENDING_OWNER"},
        {"ecosystem": "pypi", "name": "nolicence", "decision": "accepted", "reviewer": "PENDING"}]}), encoding="utf-8")
    assert not m.evaluate(comps)["ok"]
    review.write_text(json.dumps({"entries": [
        {"ecosystem": "pypi", "name": "gpl", "version": "1.0", "decision": "accepted", "reviewer": "Named Reviewer"},
        {"ecosystem": "pypi", "name": "nolicence", "decision": "accepted", "reviewer": "Named Reviewer"}]}),
        encoding="utf-8")
    pol = m.evaluate(comps)
    assert pol["ok"] and {r["name"] for r in pol["rows"] if r["verdict"] == "ACCEPTED"} == {"gpl", "nolicence"}


def test_a_package_without_a_licence_field_is_mit_only_word_for_word():
    m = _sbom()
    text = "MIT License\n\nCopyright (c) 2025 Somebody\n\nP" + m._MIT[1:]
    assert m.is_mit([text]) and m.is_mit(["P" + m._MIT[1:]])
    for bad in ([], [text, text], [text + " Not for commercial use."], ["Only for friends. " + text], [text.replace("sublicense", "read")], [""]):
        assert not m.is_mit(bad), bad


def test_committed_review_file_accepts_nothing():
    entries = json.loads((TOOLS / "license_review.json").read_text(encoding="utf-8"))["entries"]
    assert not [e for e in entries if e.get("decision") == "accepted"]


def test_cli_writes_reports_and_summary_and_is_never_silent(tmp_path):
    out = tmp_path / "sbom"
    summary = tmp_path / "summary.md"
    r = subprocess.run([sys.executable, "-I", str(TOOLS / "sbom.py"), "--out", str(out), "--summary", str(summary)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode in (0, 1), r.stderr
    assert "licence policy:" in r.stdout
    for f in ("backend.cdx.json", "frontend.cdx.json", "licenses.csv", "licenses.json", "policy.json"):
        assert (out / f).is_file()
    assert "Policy result" in summary.read_text(encoding="utf-8")
    pol = json.loads((out / "policy.json").read_text(encoding="utf-8"))
    assert pol["ok"] == (r.returncode == 0)
    # Without installed metadata every backend licence is UNKNOWN -> flagged and the run fails loudly.
    r2 = subprocess.run([sys.executable, "-I", str(TOOLS / "sbom.py"), "--out", str(tmp_path / "x"),
                         "--no-venv-licenses"], capture_output=True, text=True, timeout=120)
    assert r2.returncode == 1 and "FLAG" in r2.stdout and "FAIL" in r2.stdout


def test_image_sbom_uses_the_pinned_trivy_and_dev_sh_exposes_sbom():
    img = (TOOLS / "image_sbom.sh").read_text(encoding="utf-8")
    scan = (TOOLS / "image_scan.sh").read_text(encoding="utf-8")
    pin = next(line for line in scan.splitlines() if line.startswith("TRIVY_IMAGE="))
    assert pin in img and "@sha256:" in pin
    assert "--format cyclonedx" in img and "--scanners license" in img
    dev = (REPO / "dev.sh").read_text(encoding="utf-8")
    assert '"${1:-}" = sbom' in dev and "tools/ci/sbom.py" in dev
