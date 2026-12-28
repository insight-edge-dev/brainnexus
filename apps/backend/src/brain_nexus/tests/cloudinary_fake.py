"""A fake Cloudinary for tests (Mission 41 lane B): an ``httpx.MockTransport`` handler that VERIFIES what the real
service checks (documented request signatures, timestamps, ``expires_at`` of private download URLs, Basic auth of the
Admin API, ``overwrite=false`` semantics, chunk sequences) and can inject faults (timeouts before/after a commit,
HTTP 420/429/5xx). Nothing here reaches the network; every value below is a test placeholder, never a real credential.

Behaviour follows the documentation pages cited in ``media/cloudinary_store.py``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

from brain_nexus.media.cloudinary_store import api_signature

CLOUD, KEY, SECRET = "fake-cloud-m41", "fake-key-m41", "fake-secret-m41"  # placeholders (not credentials)
ENV = {"CLOUDINARY_CLOUD_NAME": CLOUD, "CLOUDINARY_API_KEY": KEY, "CLOUDINARY_API_SECRET": SECRET}


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], bytes | None]:
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    assert m, "multipart upload expected"
    fields: dict[str, str] = {}
    file_bytes = None
    for part in body.split(b"--" + m.group(1).encode())[1:]:
        if part.startswith(b"--"):
            break
        head, _, data = part.lstrip(b"\r\n").partition(b"\r\n\r\n")
        data = data[:-2] if data.endswith(b"\r\n") else data
        name = re.search(rb'name="([^"]+)"', head).group(1).decode()  # type: ignore[union-attr]
        if b"filename=" in head:
            file_bytes = data
        else:
            fields[name] = data.decode()
    return fields, file_bytes


@dataclass
class FakeCloudinary:
    now: Callable[[], float]
    resources: dict[tuple[str, str, str], dict[str, Any]] = field(default_factory=dict)
    faults: list[str] = field(default_factory=list)  # consumed one per upload/admin/download call
    calls: list[tuple[str, str]] = field(default_factory=list)
    uploads_committed: int = 0
    chunks: dict[str, list[tuple[int, int, int]]] = field(default_factory=dict)
    partial: dict[str, bytearray] = field(default_factory=dict)
    seen_signed: list[dict[str, str]] = field(default_factory=list)
    version: int = 1_700_000_000
    page_size: int = 500

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    # -- helpers
    def put_resource(self, rt: str, dtype: str, pid: str, data: bytes, *, fmt: str | None = "png") -> dict[str, Any]:
        self.version += 1
        r = {"public_id": pid, "resource_type": rt, "type": dtype, "version": self.version, "bytes": len(data),
             "etag": hashlib.md5(data, usedforsecurity=False).hexdigest(), "format": fmt, "data": bytes(data),
             "context": {}}
        self.resources[(rt, dtype, pid)] = r
        return r

    def _public(self, r: dict[str, Any], *, etag: bool = True) -> dict[str, Any]:
        out = {k: v for k, v in r.items() if k != "data" and (etag or k != "etag")}
        out["asset_id"] = hashlib.sha256(r["public_id"].encode()).hexdigest()[:32]
        out["context"] = {"custom": r.get("context") or {}}
        return out

    def _fault(self, kinds: tuple[str, ...]) -> str | None:
        if self.faults and self.faults[0] in kinds:
            return self.faults.pop(0)
        return None

    def _check_signature(self, params: dict[str, str]) -> None:
        assert params.get("api_key") == KEY, "api_key missing or wrong"
        sig = params.get("signature")
        assert sig, "unsigned request"
        algo = "sha256" if len(sig) == 64 else "sha1"
        unsigned = {k: v for k, v in params.items() if k not in ("signature",)}
        assert sig == api_signature(unsigned, SECRET, algo), "signature mismatch"
        ts = int(params["timestamp"])
        assert abs(self.now() - ts) <= 3600, "stale timestamp (the docs: valid for one hour)"
        self.seen_signed.append(dict(params))

    def _admin_auth(self, request: httpx.Request) -> bool:
        want = "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
        return request.headers.get("authorization") == want

    # -- the transport
    def handle(self, request: httpx.Request) -> httpx.Response:
        u = urlsplit(str(request.url))
        assert u.scheme == "https" and u.hostname == "api.cloudinary.com", "only the Cloudinary API host"
        prefix = f"/v1_1/{CLOUD}/"
        assert u.path.startswith(prefix), "cloud name missing from the path"
        path = u.path[len(prefix):]
        self.calls.append((request.method, path.split("?")[0]))
        if request.method == "POST" and re.fullmatch(r"(image|video|raw)/upload", path):
            return self._upload(request, path.split("/")[0])
        if path == "ping":
            return httpx.Response(200, json={"status": "ok"}) if self._admin_auth(request) else \
                httpx.Response(401, json={"error": {"message": "auth"}})
        m = re.fullmatch(r"resources/(image|video|raw)/(authenticated|private)(?:/(.+))?", path)
        if m:
            return self._admin(request, m.group(1), m.group(2), m.group(3))
        m = re.fullmatch(r"(image|video|raw)/download", path)
        if m and request.method == "GET":
            return self._download(request, m.group(1))
        return httpx.Response(404, json={"error": {"message": "no such endpoint"}})

    def _upload(self, request: httpx.Request, rt: str) -> httpx.Response:
        if (f := self._fault(("connect_error",))) is not None:
            raise httpx.ConnectError("fake: connection refused", request=request)
        if (f := self._fault(("420", "429"))) is not None:
            return httpx.Response(int(f), headers={"Retry-After": "2"}, json={"error": {"message": "rate"}})
        if self._fault(("timeout_before_commit",)) is not None:
            raise httpx.ReadTimeout("fake: read timeout", request=request)
        fields, data = parse_multipart(request.content, request.headers["content-type"])
        self._check_signature(fields)
        assert fields.get("overwrite") == "false", "uploads must never overwrite"
        assert fields.get("type") in ("authenticated", "private")
        assert data is not None
        pid, dtype = fields["public_id"], fields["type"]
        cr = request.headers.get("content-range")
        if cr:
            uid = request.headers.get("x-unique-upload-id")
            assert uid, "chunked upload without X-Unique-Upload-Id"
            mm = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", cr)
            assert mm, "bad Content-Range"
            start, end, total = map(int, mm.groups())
            seq = self.chunks.setdefault(uid, [])
            expect = seq[-1][1] + 1 if seq else 0
            assert start == expect and end - start + 1 == len(data), "chunks out of order or mis-sized"
            if end != total - 1:
                assert len(data) > 5 * 1024 * 1024, "chunks other than the last must exceed 5 MB"
            seq.append((start, end, total))
            buf = self.partial.setdefault(uid, bytearray())
            buf += data
            if end != total - 1:
                return httpx.Response(200, json={"done": False, "public_id": pid})
            data = bytes(buf)
        key = (rt, dtype, pid)
        if key in self.resources:  # overwrite=false: skipped, the existing resource is reported
            return httpx.Response(200, json={**self._public(self.resources[key]), "existing": True,
                                             **({"done": True} if cr else {})})
        r = self.put_resource(rt, dtype, pid, data, fmt={"image": "png", "video": "mp4"}.get(rt))
        r["context"] = dict(x.split("=", 1) for x in fields.get("context", "").split("|") if "=" in x)
        self.uploads_committed += 1
        if self._fault(("timeout_after_commit",)) is not None:
            raise httpx.ReadTimeout("fake: read timeout after commit", request=request)
        if self._fault(("500_after_commit",)) is not None:
            return httpx.Response(502, json={"error": {"message": "bad gateway"}})
        return httpx.Response(200, json={**self._public(r), **({"done": True} if cr else {})})

    def _admin(self, request: httpx.Request, rt: str, dtype: str, pid: str | None) -> httpx.Response:
        if not self._admin_auth(request):
            return httpx.Response(401, json={"error": {"message": "auth"}})
        if (f := self._fault(("admin_420",))) is not None:
            return httpx.Response(420, headers={"X-FeatureRateLimit-Reset": "1"}, json={"error": {"message": "rl"}})
        if self._fault(("admin_timeout",)) is not None:
            raise httpx.ReadTimeout("fake: admin timeout", request=request)
        q = dict(parse_qsl(urlsplit(str(request.url)).query))
        if request.method == "GET" and pid:
            r = self.resources.get((rt, dtype, pid))
            if r is None:
                return httpx.Response(404, json={"error": {"message": "Resource not found"}})
            return httpx.Response(200, json=self._public(r, etag=q.get("media_metadata") == "true"))
        if request.method == "GET":
            prefix = q.get("prefix", "")
            items = sorted((r for (t, d, p), r in self.resources.items() if t == rt and d == dtype
                            and p.startswith(prefix)), key=lambda r: r["public_id"])
            start = int(q.get("next_cursor") or 0)
            n = min(int(q.get("max_results", "10")), self.page_size)
            page = items[start:start + n]
            body: dict[str, Any] = {"resources": [self._public(r, etag=False) for r in page]}
            if start + n < len(items):
                body["next_cursor"] = str(start + n)
            return httpx.Response(200, json=body)
        if request.method == "DELETE":
            ids = [v for k, v in parse_qsl(request.content.decode()) if k == "public_ids[]"]
            out = {}
            for p in ids:
                out[p] = "deleted" if self.resources.pop((rt, dtype, p), None) is not None else "not_found"
            return httpx.Response(200, json={"deleted": out, "partial": False})
        return httpx.Response(405)

    def _download(self, request: httpx.Request, rt: str) -> httpx.Response:
        if (f := self._fault(("download_429",))) is not None:
            return httpx.Response(429, headers={"Retry-After": "1"})
        params = dict(parse_qsl(urlsplit(str(request.url)).query))
        try:
            self._check_signature(params)
        except AssertionError:
            return httpx.Response(401, json={"error": {"message": "invalid signature"}})
        if int(params["expires_at"]) <= self.now():
            return httpx.Response(401, json={"error": {"message": "expired"}})
        r = self.resources.get((rt, params.get("type", "private"), params["public_id"]))
        if r is None:
            return httpx.Response(404, json={"error": {"message": "Resource not found"}})
        if self._fault(("corrupt_download",)) is not None:
            return httpx.Response(200, content=r["data"][:-1] + b"X")
        return httpx.Response(200, content=r["data"])

    def fetch(self, url: str) -> httpx.Response:
        """What a client holding an issued URL would get (through this fake, never the network)."""
        return self.handle(httpx.Request("GET", url))

    def dump(self) -> str:
        return json.dumps(sorted(str(k) for k in self.resources))


__all__ = ["CLOUD", "ENV", "FakeCloudinary", "KEY", "SECRET", "parse_multipart"]
