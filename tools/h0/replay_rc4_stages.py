#!/usr/bin/env python3
"""NON-OFFICIAL per-stage replay of RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh for Windows hosts.

Why: the official script is POSIX `sh` with `set -e`; on Windows the first unittest stage hits
WinError 32 (open SQLite handles during TemporaryDirectory cleanup) and aborts the run before the
remaining stages execute. This replay runs each stage of the official script independently,
in the same order, with the same arguments, so every stage yields its own exit code.

Differences from the official run (record these with any evidence produced):
  * PYTHONPATH uses os.pathsep (';' on Windows) instead of ':'.
  * Stages continue after a failure; the official script stops at the first failure.
It never edits the frozen reference. The disposable candidate is temporarily given the same two
injected test files as the official script and they are removed afterwards.

The logs hold what the reference's own programs print, so they stay private: <log_dir> under .local/.

Usage: python replay_rc4_stages.py <frozen_rc4_root> <prepared_candidate> <log_dir>
"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

def private_out(path):
    """The result describes the confidential reference: it may only be written to .local/ or outside this repository."""
    root, p = Path(__file__).resolve().parents[2], Path(path).resolve()
    if p.is_relative_to(root) and not p.is_relative_to(root / ".local"):
        raise SystemExit("refused: this describes the confidential reference; write it under .local/ (git-ignored)")
    return p


def main():
    frozen, cand, logdir = (Path(a).resolve() for a in sys.argv[1:4])
    private_out(logdir)
    overlay = frozen / "RC4_CORRECTIVE_OVERLAY"
    here = frozen / "RC3_LOCKED_HANDOFF" / "RC3_CORRECTIVE_OVERLAY"
    rc2 = frozen / "RC3_LOCKED_HANDOFF" / "RC2_LOCKED_HANDOFF"
    rt = cand / "runtime"
    py, node = sys.executable, shutil.which("node")
    logdir.mkdir(parents=True, exist_ok=True)
    pp = lambda *parts: os.pathsep.join(str(p) for p in parts)
    std = pp(".", "tests", "tests_v49", "tests_v501")

    stages = [
        ("prepare_verify_only", cand, None, [py, overlay / "prepare_candidate_rc4.py", "--verify-only", cand]),
        ("unittest_tests", rt, None, [py, "-m", "unittest", "discover", "-s", "tests", "-v"]),
        ("nexus_py", rt, None, [py, "nexus.py"]),
        ("validate_contracts", rt, None, [py, "validate_contracts.py"]),
        ("sync_prompts_check", rt, None, [py, "sync_prompts.py", "--check"]),
        ("unittest_tests_v49", rt, pp(".", "tests"), [py, "-m", "unittest", "discover", "-s", "tests_v49", "-v"]),
        ("unittest_tests_v50", rt, ".", [py, "-m", "unittest", "discover", "-s", "tests_v50", "-v"]),
        ("unittest_tests_v501", rt, std, [py, "-m", "unittest", "discover", "-s", "tests_v501", "-v"]),
    ]
    regs = sorted((rc2 / "V502_RC2_AUDIT" / "regression_tests").glob("test_*.py")) + \
           sorted((here / "regression_tests").glob("test_*.py"))
    stages += [(f"regression_{t.stem}", rt, std, [py, t]) for t in regs]
    pycase = rt / "tests_v501" / "test_commercial_patch.py"
    jscase = cand / "client-studio-v501" / "tests" / "portal-commercial-patch.test.mjs"
    stages += [
        ("INJECT", None, None, None),
        ("commercial_patch_py", rt, std, [py, pycase]),
        ("rc3_adversarial", rt, std, [py, here / "evidence" / "test_rc3_adversarial.py"]),
        ("node_portal_v501", cand, None, [node, "--test", "client-studio-v501/tests/portal-v501.test.mjs"]),
        ("node_portal_commercial", cand, None, [node, "--test", jscase]),
        ("node_verify_client_studio", cand, None, [node, "--experimental-strip-types", "runtime/verify_client_studio_v501.mjs"]),
        ("node_guarded_demo", cand, None, [node, overlay / "demo" / "test_guarded_demo_rc3.cjs",
                                           overlay / "demo" / "Synapse_OS_V502_RC4_Guarded_Synthetic_Demo.html"]),
        ("verify_tree", cand, None, [py, here / "requirements" / "verify_tree.py", cand, rc2]),
    ]
    ir = pp(".", "tests", "tests_v49", "tests_v501", here / "regression_tests")
    stages += [(f"independent_{t}", rt, ir, [py, overlay / "independent_review" / f"{t}.py"])
               for t in ("rc4_retest", "cross_scope", "attempt_chronology")]
    stages += [
        ("ui_probes", rt, None, [node, overlay / "independent_review" / "ui_probes.cjs",
                                 overlay / "demo" / "Synapse_OS_V502_RC4_Guarded_Synthetic_Demo.html"]),
        ("release_integrity_rc3", rt, None, [py, overlay / "evidence" / "test_release_integrity_rc3.py"]),
        ("REMOVE", None, None, None),
        ("prepare_verify_only_final", cand, None, [py, overlay / "prepare_candidate_rc4.py", "--verify-only", cand]),
    ]

    results = []
    try:
        for name, cwd, pythonpath, argv in stages:
            if name == "INJECT":
                assert not pycase.exists() and not jscase.exists()
                shutil.copy2(rc2 / "V502_RC2_AUDIT" / "regression_tests" / "commercial" / "test_commercial_patch.py", pycase)
                shutil.copy2(here / "regression_tests" / "portal-commercial-rc3.test.mjs", jscase)
                continue
            if name == "REMOVE":
                pycase.unlink(missing_ok=True); jscase.unlink(missing_ok=True)
                continue
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            if pythonpath:
                env["PYTHONPATH"] = pythonpath
            start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            t0 = time.time()
            p = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            out = p.stdout + p.stderr
            (logdir / f"{len(results):02d}_{name}.log").write_text(out, encoding="utf-8")
            results.append({"stage": name, "cwd": str(cwd), "argv": [str(a) for a in argv],
                            "pythonpath": pythonpath, "start_utc": start,
                            "seconds": round(time.time() - t0, 1), "exit": p.returncode,
                            "tail": out.strip().splitlines()[-3:]})
            print(f"{p.returncode:>3}  {name}  ({results[-1]['seconds']}s)  {' | '.join(results[-1]['tail'])[:220]}")
    finally:
        pycase.unlink(missing_ok=True); jscase.unlink(missing_ok=True)
        (logdir / "replay_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    sys.exit(0 if all(r["exit"] == 0 for r in results) else 1)

if __name__ == "__main__":
    main()
