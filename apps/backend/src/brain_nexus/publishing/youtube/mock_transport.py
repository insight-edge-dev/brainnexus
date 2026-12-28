"""In-memory simulation of the documented Google OAuth / YouTube Data, Analytics and Reporting protocol
(Mission 39 lane YT; sandbox, pre-T00). No socket is ever opened. Everything it returns is synthetic.

Simulated, following the official docs (URLs in ``docs/sandbox/YOUTUBE_INTEGRATION.md``):

* ``POST oauth2.googleapis.com/token``: ``authorization_code`` (PKCE ``code_verifier`` checked against the challenge
  registered with ``authorize``) and ``refresh_token`` grants; ``invalid_grant`` for unknown / revoked tokens. The
  ``scope`` field lists the scopes actually granted (granular consent may grant fewer).
* ``POST oauth2.googleapis.com/revoke``.
* ``GET www.googleapis.com/youtube/v3/channels?mine=true``.
* Resumable upload: ``POST /upload/youtube/v3/videos?uploadType=resumable`` -> ``Location`` session URI;
  ``PUT`` chunks with ``Content-Range: bytes a-b/total`` -> ``308`` + ``Range`` or ``201`` + video resource;
  status query ``PUT`` with ``Content-Range: bytes */total``; expired session -> ``404``.
* ``GET /youtube/v3/videos?id=`` (status.uploadStatus, processingDetails.processingStatus), ``POST
  /upload/youtube/v3/thumbnails/set``.
* ``GET youtubeanalytics.googleapis.com/v2/reports`` and Reporting API jobs / reports / CSV download.

Fault injection (tests): ``fail_chunk_after_store`` (network error after the bytes were stored: ambiguous),
``fail_final_response`` (the video is created but the response is lost), ``fail_status_queries``, ``expire_sessions``, ``authorize(scopes=, channel=)``
(scopes / channel), ``revoke_all``, ``http_errors`` (status per path).
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from brain_nexus.publishing.youtube.transport import TransportError, TransportResponse

U = "https://www.googleapis.com/auth/"
DEFAULT_SCOPES = (U + "youtube.upload", U + "youtube.readonly", U + "yt-analytics.readonly")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def mock_channel_id(seed: str) -> str:
    return "UC" + _b64(hashlib.sha256(seed.encode()).digest())[:22].replace("=", "A")


def mock_video_id(seed: str) -> str:
    return _b64(hashlib.sha256(seed.encode()).digest())[:11]


@dataclass
class _Session:
    total: int
    meta: dict[str, Any]
    access_token: str
    received: bytearray = field(default_factory=bytearray)
    video_id: str | None = None
    expired: bool = False


@dataclass
class MockGoogleTransport:
    name: str = "mock"
    synthetic: bool = True
    calls: list[tuple[str, str]] = field(default_factory=list)
    # code -> {"challenge":..., "scopes": [...], "channel": {"id","title"} | None}
    codes: dict[str, dict[str, Any]] = field(default_factory=dict)
    refresh_tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    access_tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    sessions: dict[str, _Session] = field(default_factory=dict)
    videos: dict[str, dict[str, Any]] = field(default_factory=dict)
    thumbnails: dict[str, int] = field(default_factory=dict)
    captions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    force_privacy: str | None = None  # simulate a platform that stores another visibility than requested
    reporting_jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    inserted: int = 0
    # fault injection
    fail_chunk_after_store: int = 0
    fail_final_response: int = 0
    fail_status_queries: int = 0
    expire_sessions: bool = False
    http_errors: dict[str, int] = field(default_factory=dict)
    processing_polls_before_done: int = 1
    access_ttl_s: int = 3599
    analytics_rows: dict[str, Any] | None = None
    viewing_rows: dict[str, list[dict[str, Any]]] | None = None  # by dimension: one dict per row, a metric left out is not in the answer
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # ---- test / sandbox helpers (simulate the user's consent at Google) -----------------------------------
    def authorize(self, *, code_challenge: str, scopes: list[str] | None = None,
                  channel: dict[str, str] | None | bool = True, seed: str | None = None) -> str:
        """Simulate the consent screen: returns an authorization code bound to the PKCE challenge."""
        code = "mock-code-" + secrets.token_urlsafe(16)
        if channel is True:
            s = seed or code
            channel = {"id": mock_channel_id(s), "title": f"Synthetic channel {s[-6:]}"}
        self.codes[code] = {"challenge": code_challenge, "scopes": list(scopes or DEFAULT_SCOPES),
                            "channel": channel or None}
        return code

    def revoke_all(self) -> None:
        for t in self.refresh_tokens.values():
            t["revoked"] = True
        for t in self.access_tokens.values():
            t["revoked"] = True

    def expire_access_tokens(self) -> None:
        for t in self.access_tokens.values():
            t["expired"] = True

    # ---- transport ----------------------------------------------------------------------------------------
    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        u = urlsplit(url)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        q.update({k: (v if isinstance(v, str) else str(v)) for k, v in (params or {}).items()})
        hdr = {k.lower(): v for k, v in (headers or {}).items()}
        path = f"{u.hostname}{u.path}"
        with self._lock:
            self.calls.append((method, path))
            if path in self.http_errors:
                return self._err(self.http_errors[path], "injected")
            if path == "oauth2.googleapis.com/token":
                return self._token(form or {})
            if path == "oauth2.googleapis.com/revoke":
                return self._revoke(form or {})
            who = self._auth(hdr)
            if path == "www.googleapis.com/youtube/v3/channels":
                return self._channels(who, q)
            if path == "www.googleapis.com/upload/youtube/v3/videos" and method == "POST":
                return self._upload_init(who, q, hdr, json_body)
            if path.startswith("www.googleapis.com/upload/youtube/v3/videos/session/") and method == "PUT":
                return self._upload_put(path.rsplit("/", 1)[1], hdr, body or b"")
            if path == "www.googleapis.com/youtube/v3/videos" and method == "GET":
                return self._videos_list(who, q)
            if path == "www.googleapis.com/upload/youtube/v3/thumbnails/set":
                return self._thumb(who, q, body or b"")
            if path == "www.googleapis.com/upload/youtube/v3/captions" and method == "POST":
                return self._caption(who, hdr, body or b"")
            if path == "youtubeanalytics.googleapis.com/v2/reports":
                return self._analytics(who, q)
            if path.startswith("youtubereporting.googleapis.com/v1/"):
                return self._reporting(who, method, path, json_body)
            return self._err(404, "notFound")

    # ---- internals ----------------------------------------------------------------------------------------
    @staticmethod
    def _ok(obj: Any, status: int = 200, headers: dict[str, str] | None = None) -> TransportResponse:
        return TransportResponse(status, {"Content-Type": "application/json", **(headers or {})},
                                 json.dumps(obj).encode())

    @staticmethod
    def _err(status: int, reason: str, error: str | None = None) -> TransportResponse:
        if error:
            return TransportResponse(status, {"Content-Type": "application/json"},
                                     json.dumps({"error": error, "error_description": reason}).encode())
        return TransportResponse(status, {"Content-Type": "application/json"},
                                 json.dumps({"error": {"code": status, "errors": [{"reason": reason}]}}).encode())

    def _auth(self, hdr: dict[str, str]) -> dict[str, Any] | None:
        a = hdr.get("authorization", "")
        t = self.access_tokens.get(a.removeprefix("Bearer ").strip()) if a.startswith("Bearer ") else None
        if t is None or t.get("revoked") or t.get("expired"):
            return None
        return t

    def _issue(self, grant: dict[str, Any]) -> dict[str, Any]:
        at = "mock-at-" + secrets.token_urlsafe(24)
        self.access_tokens[at] = {"scopes": grant["scopes"], "channel": grant["channel"]}
        return {"access_token": at, "expires_in": self.access_ttl_s, "token_type": "Bearer",
                "scope": " ".join(grant["scopes"])}

    def _token(self, form: Mapping[str, str]) -> TransportResponse:
        gt = form.get("grant_type")
        if not form.get("client_id"):
            return self._err(401, "missing client", "invalid_client")
        if gt == "authorization_code":
            g = self.codes.pop(form.get("code", ""), None)
            if g is None:
                return self._err(400, "unknown or used code", "invalid_grant")
            v = form.get("code_verifier", "")
            if _b64(hashlib.sha256(v.encode()).digest()) != g["challenge"]:
                return self._err(400, "PKCE verification failed", "invalid_grant")
            # the grant travels in the (synthetic) token, so the mock of the publisher worker, a process of its own,
            # honours a consent given to the mock of the API process
            rt = "mock-rt-" + secrets.token_urlsafe(24) + "." + _b64(json.dumps([g["scopes"], g["channel"]]).encode())
            self.refresh_tokens[rt] = {"scopes": g["scopes"], "channel": g["channel"], "revoked": False}
            return self._ok({**self._issue(g), "refresh_token": rt})
        if gt == "refresh_token":
            g = self.refresh_tokens.get(form.get("refresh_token", "")) or self._foreign(form.get("refresh_token", ""))
            if g is None or g["revoked"]:
                return self._err(400, "Token has been expired or revoked.", "invalid_grant")
            return self._ok(self._issue(g))
        return self._err(400, "unsupported grant", "unsupported_grant_type")

    def _foreign(self, token: str) -> dict[str, Any] | None:
        head, _, grant = token.partition(".")
        if not head.startswith("mock-rt-") or not grant:
            return None
        try:
            scopes, channel = json.loads(base64.urlsafe_b64decode(grant + "=" * (-len(grant) % 4)))
        except ValueError:
            return None
        g = self.refresh_tokens[token] = {"scopes": scopes, "channel": channel, "revoked": False}
        return g

    def _revoke(self, form: Mapping[str, str]) -> TransportResponse:
        tok = form.get("token", "")
        g = self.refresh_tokens.get(tok) or self.access_tokens.get(tok)
        if g is None:
            return self._err(400, "invalid token", "invalid_token")
        g["revoked"] = True
        for t in list(self.access_tokens.values()):  # revoking a grant ends its access tokens too
            if t.get("channel") == g.get("channel"):
                t["revoked"] = True
        return TransportResponse(200, {}, b"")

    def _channels(self, who: dict[str, Any] | None, q: dict[str, str]) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        ch = who.get("channel")
        items = [] if ch is None else [{"kind": "youtube#channel", "id": ch["id"], "snippet": {"title": ch["title"]}}]
        return self._ok({"kind": "youtube#channelListResponse", "items": items})

    def _upload_init(self, who, q, hdr, meta) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        if U + "youtube.upload" not in who["scopes"]:
            return self._err(403, "insufficientPermissions")
        if q.get("uploadType") != "resumable" or not q.get("part"):
            return self._err(400, "badRequest")
        total = int(hdr.get("x-upload-content-length") or 0)
        ctype = hdr.get("x-upload-content-type", "")
        if total <= 0 or not re.match(r"^(video/.+|application/octet-stream)$", ctype):
            return self._err(400, "invalidUploadHeaders")
        sid = secrets.token_urlsafe(18)
        self.sessions[sid] = _Session(total=total, meta=meta or {}, access_token=hdr["authorization"][7:])
        return TransportResponse(200, {"Location": f"https://www.googleapis.com/upload/youtube/v3/videos/session/{sid}"},
                                 b"")

    def _finish(self, s: _Session, sid: str) -> dict[str, Any]:
        if s.video_id is None:
            vid = mock_video_id(sid)
            ch = self.access_tokens.get(s.access_token, {}).get("channel") or {}
            st = dict((s.meta or {}).get("status") or {})
            # docs, revision 2026-11-02: an insert without privacyStatus is public
            st["privacyStatus"] = self.force_privacy or st.get("privacyStatus") or "public"
            self.videos[vid] = {"kind": "youtube#video", "id": vid, "snippet": {**(s.meta or {}).get("snippet", {}),
                                "channelId": ch.get("id")},
                                "status": {"uploadStatus": "uploaded", **st},
                                "processingDetails": {"processingStatus": "processing"},
                                "_sha256": hashlib.sha256(bytes(s.received)).hexdigest(), "_polls": 0}
            s.video_id = vid
            self.inserted += 1
        v = self.videos[s.video_id]
        return {k: val for k, val in v.items() if not k.startswith("_")}

    def _upload_put(self, sid: str, hdr: dict[str, str], body: bytes) -> TransportResponse:
        s = self.sessions.get(sid)
        if s is None or s.expired or self.expire_sessions:
            if s is not None:
                s.expired = True
            return self._err(404, "sessionExpired")
        cr = hdr.get("content-range", "")
        m = re.fullmatch(r"bytes (\*|(\d+)-(\d+))/(\d+)", cr)
        if not m or int(m.group(4)) != s.total:
            return self._err(400, "badContentRange")
        if m.group(1) == "*":  # status query
            if self.fail_status_queries > 0:
                self.fail_status_queries -= 1
                raise TransportError("simulated network failure on the status query")
            if s.video_id is not None:
                return self._ok(self._finish(s, sid), 201)
            h = {"Range": f"bytes=0-{len(s.received) - 1}"} if s.received else {}
            return TransportResponse(308, h, b"")
        first, last = int(m.group(2)), int(m.group(3))
        if first != len(s.received) or last - first + 1 != len(body):
            return self._err(400, "chunkOutOfOrder")
        s.received.extend(body)
        if self.fail_chunk_after_store > 0 and len(s.received) < s.total:
            self.fail_chunk_after_store -= 1
            raise TransportError("simulated connection reset after the chunk was stored")
        if len(s.received) < s.total:
            return TransportResponse(308, {"Range": f"bytes=0-{len(s.received) - 1}"}, b"")
        video = self._finish(s, sid)
        if self.fail_final_response > 0:
            self.fail_final_response -= 1
            raise TransportError("simulated connection reset before the final response")
        return self._ok(video, 201)

    def _videos_list(self, who, q) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        items = []
        for vid in (q.get("id") or "").split(","):
            v = self.videos.get(vid)
            if v is None or v["snippet"].get("channelId") != (who.get("channel") or {}).get("id"):
                continue
            v["_polls"] += 1
            if v["_polls"] > self.processing_polls_before_done:
                v["processingDetails"]["processingStatus"] = "succeeded"
                v["status"]["uploadStatus"] = "processed"
            out = {k: val for k, val in v.items() if not k.startswith("_")}
            # docs: containsSyntheticMedia is set on insert/update and is not returned by videos.list
            out["status"] = {k: val for k, val in out["status"].items() if k != "containsSyntheticMedia"}
            items.append(out)
        return self._ok({"kind": "youtube#videoListResponse", "items": items})

    def _thumb(self, who, q, body: bytes) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        vid = q.get("videoId", "")
        if vid not in self.videos:
            return self._err(404, "videoNotFound")
        if not body or len(body) > 50 * 1024 * 1024:  # docs: 50 MB since 2026-09
            return self._err(400, "mediaBodyRequired" if not body else "uploadLimitExceeded")
        self.thumbnails[vid] = self.thumbnails.get(vid, 0) + 1
        return self._ok({"kind": "youtube#thumbnailSetResponse", "items": [{"default": {"url": "synthetic"}}]})

    def _caption(self, who, hdr: dict[str, str], body: bytes) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        if U + "youtube.force-ssl" not in who["scopes"]:
            return self._err(403, "insufficientPermissions")
        m = re.fullmatch(r"multipart/related; boundary=(\S+)", hdr.get("content-type", ""))
        parts = body.split(b"--" + m.group(1).encode()) if m else []
        if len(parts) != 4:
            return self._err(400, "contentRequired")
        sn = json.loads(parts[1].split(b"\r\n\r\n", 1)[1])["snippet"]
        track = parts[2].split(b"\r\n\r\n", 1)[1].removesuffix(b"\r\n")
        if sn["videoId"] not in self.videos:
            return self._err(404, "videoNotFound")
        have = self.captions.setdefault(sn["videoId"], [])
        if any((c["language"], c["name"]) == (sn["language"], sn["name"]) for c in have):
            return self._err(409, "captionExists")
        have.append({"language": sn["language"], "name": sn["name"], "sha256": hashlib.sha256(track).hexdigest()})
        return self._ok({"kind": "youtube#caption", "id": "mock-caption", "snippet": sn})

    def _analytics(self, who, q) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        if U + "yt-analytics.readonly" not in who["scopes"]:
            return self._err(403, "insufficientPermissions")
        metrics = (q.get("metrics") or "").split(",")
        data = self.analytics_rows or {}
        dims = [d for d in (q.get("dimensions") or "").split(",") if d]
        if len(dims) == 1 and dims[0] in ("insightTrafficSourceType", "elapsedVideoTimeRatio"):
            if not re.fullmatch(r"video==[A-Za-z0-9_-]{11}", q.get("filters") or ""):
                return self._err(400, "badRequest")  # one video only
            said = (self.viewing_rows or {}).get(dims[0]) or []
            cols = [m for m in metrics if any(m in r for r in said)]
            return self._ok({"kind": "youtubeAnalytics#resultTable", "columnHeaders": [{"name": dims[0], "columnType": "DIMENSION"}, *(
                {"name": m, "columnType": "METRIC"} for m in cols)], "rows": [[r[dims[0]], *(r.get(m) for m in cols)] for r in said]})
        headers = [{"name": d, "columnType": "DIMENSION"} for d in dims] + [
            {"name": m, "columnType": "METRIC"} for m in metrics if m in data]
        rows = [] if not data else [[*(["synthetic"] * len(dims)), *(data[m] for m in metrics if m in data)]]
        return self._ok({"kind": "youtubeAnalytics#resultTable", "columnHeaders": headers, "rows": rows})

    def _reporting(self, who, method: str, path: str, body: Any) -> TransportResponse:
        if who is None:
            return self._err(401, "authError")
        tail = path.removeprefix("youtubereporting.googleapis.com/v1/")
        if tail == "jobs" and method == "GET":
            return self._ok({"jobs": list(self.reporting_jobs.values())})
        if tail == "jobs" and method == "POST":
            jid = "job-" + secrets.token_hex(6)
            self.reporting_jobs[jid] = {"id": jid, "reportTypeId": (body or {}).get("reportTypeId"),
                                        "name": (body or {}).get("name")}
            return self._ok(self.reporting_jobs[jid])
        m = re.fullmatch(r"jobs/([^/]+)/reports", tail)
        if m and method == "GET":
            j = self.reporting_jobs.get(m.group(1))
            if j is None:
                return self._err(404, "notFound")
            return self._ok({"reports": [{"id": "r1", "jobId": j["id"], "startTime": "2026-12-01T08:00:00Z",
                                          "endTime": "2026-12-02T08:00:00Z",
                                          "downloadUrl": f"https://youtubereporting.googleapis.com/v1/media/{j['id']}"}]})
        m = re.fullmatch(r"media/([^/]+)", tail)
        if m and method == "GET":
            j = self.reporting_jobs.get(m.group(1))
            if j is None:
                return self._err(404, "notFound")
            buf = io.StringIO()
            w = csv.writer(buf)
            ch = (who.get("channel") or {}).get("id", "")
            if j["reportTypeId"] == "channel_reach_basic_a1":
                w.writerow(["date", "channel_id", "video_id", "video_thumbnail_impressions",
                            "video_thumbnail_impressions_ctr"])
                w.writerow(["20261201", ch, "AAAAAAAAAAA", "1200", "0.051"])
                w.writerow(["20261201", ch, "BBBBBBBBBBB", "", ""])  # not reported for this row
            else:
                w.writerow(["date", "channel_id", "video_id", "views"])
                w.writerow(["20261201", ch, "AAAAAAAAAAA", "10"])
            return TransportResponse(200, {"Content-Type": "text/csv"}, buf.getvalue().encode())
        return self._err(404, "notFound")


__all__ = ["MockGoogleTransport", "mock_channel_id", "mock_video_id", "DEFAULT_SCOPES"]
