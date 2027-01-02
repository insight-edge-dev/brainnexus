"""TEMPORARY: what is inside the published images. Every layer, also files a later layer removed. Prints paths and rules, never a found text."""
import hashlib, io, json, re, subprocess, sys, tarfile, tempfile
from pathlib import Path
sys.path.insert(0, "tools/ci")
from secret_scan import RULES
ROOT = Path("."); sha = sys.argv[1]; bad = 0
NAME = re.compile(r"(^|/)(\.env(\..+)?|[^/]+\.env|id_(rsa|ed25519)[^/]*|[^/]+\.(pem|key|p12|pfx|dump|sql|sqlite3?|kdbx|age)|\.git|\.npmrc|\.netrc|\.pypirc|config\.json\.enc|provider_accounts\.json|internal-secrets.*)$")
REPO = {"app/src/": "apps/backend/src/", "app/scripts/": "apps/backend/scripts/", "app/migrations/": "apps/backend/migrations/", "app/infra/watchdog/": "infra/watchdog/"}
for app in sys.argv[2:]:
    ref = f"ghcr.io/insight-edge-dev/brain-nexus-{app}:{sha}"
    subprocess.run(["docker", "pull", "-q", ref], check=True, stdout=subprocess.DEVNULL)
    info = json.loads(subprocess.check_output(["docker", "image", "inspect", ref]))[0]
    print(f"== {app} {info['RepoDigests'][0].split('@')[1]} revision={(info['Config'].get('Labels') or {}).get('org.opencontainers.image.revision')}")
    print("   settings in the image:", ", ".join(sorted(e.split("=")[0] for e in info["Config"].get("Env") or [])))
    hist = subprocess.check_output(["docker", "history", "--no-trunc", "--format", "{{.CreatedBy}}", ref], text=True) + json.dumps(info["Config"])
    for r, p in RULES.items():
        if p.search(hist): bad += 1; print("   FOUND in the build history:", r)
    with tempfile.TemporaryFile() as tmp:
        subprocess.run(["docker", "save", ref], check=True, stdout=tmp); tmp.seek(0)
        seen = names = same = layers = unread = 0; other = []
        with tarfile.open(fileobj=tmp) as outer:
            for blob in outer:
                if not blob.isfile(): continue
                data = outer.extractfile(blob)
                try: layer = tarfile.open(fileobj=data)
                except tarfile.ReadError:
                    data.seek(0); head = data.read(4)
                    if head[:1] not in b"{[" and blob.size: print(f"   NOT A LAYER AND NOT JSON: {blob.name} ({blob.size}) {head.hex()}"); unread += 1
                    continue
                layers += 1
                for m in layer:
                    if not m.isfile(): continue
                    n = m.name.lstrip("./"); seen += 1; own = n.startswith("app/") and "/node_modules/" not in n and "/.venv/" not in n
                    if NAME.search(n): names += 1; print(f"   name: {n} ({m.size} bytes)")
                    if m.size > 30_000_000: print(f"   large, read completely: {n} ({m.size})")
                    b = layer.extractfile(m).read(); t = b.decode("latin-1")
                    for r, p in RULES.items():
                        for k in list(p.finditer(t))[:6]:
                            rest = re.sub(r"\\n|\s", "", t[k.end():k.end() + 400]); body = re.match(r"[A-Za-z0-9+/=]*", rest).group(0)
                            what = f"followed by {len(body)} signs of key text" if r == "private-key" else f"{len(k.group(0))} signs, {len(set(k.group(0)))} different, {sum(c.isdigit() for c in k.group(0))} digits, starts {k.group(0)[:6]!r}"
                            print(f"   {'OWN FILE' if own else 'library'} {r}: {n} at {k.start()}: {what}"); bad += own
                    for a, c in REPO.items():
                        if app in ("backend", "media") and n.startswith(a):
                            f = ROOT / (c + n[len(a):])
                            if f.is_file() and f.read_bytes() == b: same += 1
                            elif not n.endswith(".pyc"): other.append(n)
        print(f"   {layers} layers, {unread} parts not readable; {seen} files read; {names} suspicious names; {same} of our files are the same as in the repository, {len(other)} are not: {other[:10]}")
    if app == "release":
        cid = subprocess.check_output(["docker", "create", ref, "x"], text=True).strip()
        for f in ("release-package.json", "bundle.json"):
            subprocess.run(["docker", "cp", f"{cid}:/{f}", f], check=True); print("   sha256", f, hashlib.sha256(Path(f).read_bytes()).hexdigest())
        print("PACKAGE", Path("release-package.json").read_text())
print("RESULT own files with a secret:", bad); sys.exit(bool(bad))
