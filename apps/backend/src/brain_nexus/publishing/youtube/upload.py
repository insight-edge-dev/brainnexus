"""YouTube resumable upload protocol client (Mission 39 lane YT; sandbox, pre-T00).

Implements https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol (accessed 2026-12-22):

* session init: ``POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=...`` with the
  ``video`` resource as JSON body and ``X-Upload-Content-Length`` / ``X-Upload-Content-Type``; the session URI is
  the ``Location`` response header;
* chunks: ``PUT <session>`` with ``Content-Range: bytes FIRST-LAST/TOTAL``; every chunk except the last is a
  multiple of 256 KiB; ``308 Resume Incomplete`` + ``Range: bytes=0-N`` (next offset N+1, header absent = nothing
  received); ``201``/``200`` + video resource when complete;
* status after interruption: ``PUT`` with ``Content-Length: 0`` and ``Content-Range: bytes */TOTAL``;
* ``500/502/503/504`` -> retry with backoff; ``404`` -> the session expired (start a new session, from byte 0);
  other ``4xx`` -> permanent failure.

The only ambiguous moment is the **final** chunk: if its response is lost, the video may exist. The caller marks
the session ``UNCERTAIN`` and must reconcile (status query on the session, then videos.list) before any new attempt.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from brain_nexus.publishing.youtube.google_api import UPLOAD, GoogleApi, GoogleApiError, asked_pause, classify


@dataclass
class UploadState:
    status: str  # COMPLETE | INCOMPLETE | EXPIRED
    next_offset: int = 0
    video: dict[str, Any] | None = None


class UploadInterrupted(RuntimeError):
    def __init__(self, offset: int, final: bool):
        super().__init__("upload interrupted")
        self.offset, self.final = offset, final


def _next_offset(range_header: str | None) -> int:
    if not range_header:
        return 0
    m = re.fullmatch(r"bytes=0-(\d+)", range_header.strip())
    return int(m.group(1)) + 1 if m else 0


@dataclass
class ResumableUploader:
    api: GoogleApi
    chunk_bytes: int

    def init_session(self, access_token: str, video: dict[str, Any], total: int, mime: str) -> str:
        r = self.api._call("POST", f"{UPLOAD}/videos", params={"uploadType": "resumable", "part": ",".join(video),
                                                                      "notifySubscribers": "false"},
                           headers={"Authorization": f"Bearer {access_token}", "X-Upload-Content-Length": str(total),
                                    "X-Upload-Content-Type": mime}, json_body=video)
        loc = r.header("Location")
        if r.status != 200 or not loc:
            raise GoogleApiError(classify(r.status, r.json()), r.status, "resumable session init refused", asked_pause(r.header("Retry-After")))
        return loc

    def query(self, session_uri: str, access_token: str, total: int) -> UploadState:
        r = self.api._call("PUT", session_uri, headers={"Authorization": f"Bearer {access_token}",
                                                        "Content-Length": "0", "Content-Range": f"bytes */{total}"},
                           body=b"")
        if r.status in (200, 201):
            return UploadState("COMPLETE", total, r.json())
        if r.status == 308:
            return UploadState("INCOMPLETE", _next_offset(r.header("Range")))
        if r.status == 404:
            return UploadState("EXPIRED", 0)
        raise GoogleApiError(classify(r.status, r.json()), r.status, "upload status query refused")

    def send(self, session_uri: str, access_token: str, data: bytes, start: int,
             on_progress: Callable[[int], None] | None = None,
             before: Callable[[bool], None] | None = None) -> UploadState:
        """Send from ``start`` to the end. Raises ``UploadInterrupted`` on a lost response (offset + final flag) and on
        500/502/503/504, which the protocol answers with a status query as well. ``before(final)`` runs right before
        each chunk; the video can only exist once the final chunk was sent."""
        total, offset = len(data), start
        while offset < total:
            end = min(total, offset + self.chunk_bytes)
            final = end == total
            if before:
                before(final)
            try:
                r = self.api._call("PUT", session_uri, headers={
                    "Authorization": f"Bearer {access_token}", "Content-Length": str(end - offset),
                    "Content-Range": f"bytes {offset}-{end - 1}/{total}"}, body=data[offset:end])
            except GoogleApiError as e:
                if e.code == "UNKNOWN_OUTCOME":
                    raise UploadInterrupted(offset, final) from None
                raise
            if r.status in (200, 201):
                if on_progress:
                    on_progress(total)
                return UploadState("COMPLETE", total, r.json())
            if r.status == 308:
                offset = _next_offset(r.header("Range"))
                if on_progress:
                    on_progress(offset)
                continue
            if r.status == 404:
                return UploadState("EXPIRED", 0)
            if not 400 <= r.status < 500:  # 500/502/503/504, or anything the protocol does not name: ask, never assume
                raise UploadInterrupted(offset, final)
            raise GoogleApiError(classify(r.status, r.json()), r.status, "upload chunk refused", asked_pause(r.header("Retry-After")))
        return self.query(session_uri, access_token, total)


__all__ = ["ResumableUploader", "UploadState", "UploadInterrupted"]
