"""REHEARSAL ONLY: what the release workflow of GitHub does, on a throwaway machine with its own registry and its own authority.

  python publish.py trust REPO KEYS REGISTRY        puts the trust file of the rehearsal into the repository of this machine
  python publish.py release REPO KEYS REGISTRY BACKEND MEDIA FRONTEND [failed-check|wrong-signature|wrong-digest]
        the checked-out commit of REPO as a release: three images made from the given ones, the description, the proof
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "apps/backend/src")]
import authority as A  # noqa: E402

from brain_nexus.core import release_gate as G  # noqa: E402
from brain_nexus.core import release_manifest as RM  # noqa: E402
from brain_nexus.core import release_provenance as P  # noqa: E402

CONFIG = "apps/backend/src/brain_nexus/config/release_trust.json"


def docker(*a: str) -> str:
    return subprocess.run(["docker", *a], check=True, capture_output=True, text=True).stdout.strip()


def image(repo: Path, base: str, ref: str, commit: str, backend: bool) -> str:
    """The image of this commit: the tested one with the few files that the rehearsal changes. Its real digest in the registry."""
    # the bytecode in the image is never compared with its source (Dockerfile: unchecked-hash), so it is made again for the files on top
    copy = ("USER 0\nCOPY apps/backend/src /app/src\nCOPY apps/backend/migrations /app/migrations\nCOPY apps/backend/scripts/release_desk.py /app/scripts/\n"
            'RUN ["python", "-m", "compileall", "-q", "-f", "--invalidation-mode", "unchecked-hash", "/app/src", "/app/scripts"]\nUSER 10001:10001\n'
            if backend else "")
    with tempfile.NamedTemporaryFile("w", suffix=".Dockerfile", delete=False) as f:
        f.write(f"FROM {base}\n{copy}LABEL org.opencontainers.image.revision={commit}\n")
    docker("build", "-q", "-f", f.name, "-t", f"{ref}:{commit}", str(repo))
    docker("push", "--quiet", f"{ref}:{commit}")
    return docker("image", "inspect", "-f", "{{index .RepoDigests 0}}", f"{ref}:{commit}")


def main(argv: list[str]) -> int:
    what, repo, keys, registry = argv[0], Path(argv[1]), A.Authority(Path(argv[2])), argv[3]
    if what == "trust":
        t = keys.trust(json.loads((HERE.parents[2] / CONFIG).read_text(encoding="utf-8")))
        (repo / CONFIG).write_text(json.dumps({**t, "images": f"{registry}/brain-nexus-"}, indent=1) + "\n", encoding="utf-8")
        return 0
    how, trust, manifest = (argv[7:] or [""])[0], P.load_trust(repo / CONFIG), RM.build(repo)[0]
    commit = manifest["source"]["commit"]
    images = {k: image(repo, b, f"{registry}/brain-nexus-{k}", commit, k == "backend") for k, b in zip(("backend", "media", "frontend"), argv[4:7])}
    if how == "wrong-digest":   # an image that is there, but of another commit
        images["frontend"] = docker("image", "inspect", "-f", "{{index .RepoDigests 0}}", f"{registry}/brain-nexus-media:{commit}").replace("-media@", "-frontend@")
    raw = json.dumps({"format": P.FORMAT, "repository": trust["repository"], "commit": commit, "tree": manifest["source"]["tree"], "created_at": manifest["created_at"],
                      "images": images, "manifest": manifest, "runs": {"ci": "rehearsal", "release": "rehearsal"},
                      "checks": [{"id": k, "result": "failure" if how == "failed-check" and k == "tests" else "success", "source": "REHEARSAL, no check ran"} for k in G.CHECKS]},
                     sort_keys=True)
    bundle = (A.Authority() if how == "wrong-signature" else keys).attest(raw, trust, commit)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "release-package.json").write_bytes(raw.encode())
        (Path(d) / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
        (Path(d) / "Dockerfile").write_text("FROM scratch\nCOPY release-package.json bundle.json /\n", encoding="utf-8")
        ref = f"{registry}/brain-nexus-release"
        docker("build", "-q", "-t", f"{ref}:{commit}", "-t", f"{ref}:newest", d)
        docker("push", "--quiet", f"{ref}:{commit}")
        docker("push", "--quiet", f"{ref}:newest")
    print(json.dumps(images))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
