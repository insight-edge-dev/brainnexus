"""HeyGen webhook verification and event handling (2026-12-21, office HeyGen lane, sandbox, pre-T00).

Pure library: no HTTP route is mounted (a public HTTPS ingress needs the VPS, the domain/TLS decision and a registered
endpoint; registering one is a human step). Polling in ``HeyGenAdapter`` / ``retrieve_video`` is the primary
completion path; a verified webhook only *signals* that a render finished, and the asset is still fetched with a fresh
status read (``GET /v3/videos/{id}``), never from the URL in the payload alone.

Documented contract (developers.heygen.com/docs/webhooks, /docs/webhook-events; AI-read 2026-12-21, not owner-verified):

* endpoints are registered with ``POST /v3/webhooks/endpoints`` (``url``, ``events``); the response carries the
  endpoint ``secret`` once (rotation: ``POST .../rotate-secret``, the old secret is invalid immediately);
* header ``signature`` = hex HMAC-SHA256 of the RAW request body with the endpoint secret; compare in constant time;
* header ``x-heygen-event-id``: deduplicate (deliveries are retried up to 5 times in ~35 s; events can be redelivered
  for 30 days);
* answer 2xx within 5 s;
* ``callback_url`` notifications (per request) are NOT signed: this module never accepts them.

No timestamp is documented, so replay protection = event-id dedup + accepting only video ids that this deployment
submitted (``known_video`` callback, e.g. ``provider_requests.provider_request_ref``) + a body-size bound.
The secret is read from the env var NAMED by the caller (default ``HEYGEN_WEBHOOK_SECRET``); it is never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

MAX_BODY_BYTES = 64 * 1024
SIGNATURE_HEADER = "signature"
EVENT_ID_HEADER = "x-heygen-event-id"
HANDLED_EVENTS = frozenset({"avatar_video.success", "avatar_video.fail"})
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class WebhookRejected(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _header(headers: Mapping[str, str], name: str) -> str | None:
    for k, v in headers.items():
        if k.lower() == name:
            return v
    return None


def compute_signature(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_signature(raw_body: bytes, signature: str | None, secret: str | None) -> bool:
    """Constant-time check of the documented signature. Missing secret/signature => False (fail closed)."""
    if not secret or not signature or not _HEX64.match(signature.strip()):
        return False
    return hmac.compare_digest(compute_signature(raw_body, secret), signature.strip().lower())


@dataclass(frozen=True)
class WebhookEvent:
    event_id: str
    event_type: str
    video_id: str | None
    callback_id: str | None
    succeeded: bool | None


def parse_event(raw_body: bytes, headers: Mapping[str, str], *, secret: str | None) -> WebhookEvent:
    """Verify, then parse. Raises ``WebhookRejected`` (code is safe to log; nothing from the body is echoed)."""
    if len(raw_body) > MAX_BODY_BYTES:
        raise WebhookRejected("BODY_TOO_LARGE", "webhook body above the size bound")
    if not secret:
        raise WebhookRejected("SECRET_NOT_CONFIGURED", "no webhook secret configured (fail closed)")
    if not verify_signature(raw_body, _header(headers, SIGNATURE_HEADER), secret):
        raise WebhookRejected("SIGNATURE_INVALID", "webhook signature missing or invalid")
    event_id = _header(headers, EVENT_ID_HEADER)
    if not event_id or not _TOKEN.match(event_id):
        raise WebhookRejected("EVENT_ID_MISSING", "webhook event id header missing or invalid")
    try:
        obj = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise WebhookRejected("BODY_INVALID", "webhook body is not JSON") from None
    if not isinstance(obj, dict):
        raise WebhookRejected("BODY_INVALID", "webhook body is not an object")
    etype = obj.get("event_type")
    if not isinstance(etype, str) or not _TOKEN.match(etype):
        raise WebhookRejected("EVENT_TYPE_INVALID", "webhook event_type missing")
    data = obj.get("event_data") if isinstance(obj.get("event_data"), dict) else {}
    vid = data.get("video_id")
    cb = data.get("callback_id")
    return WebhookEvent(event_id=event_id, event_type=etype,
                        video_id=vid if isinstance(vid, str) and _TOKEN.match(vid) else None,
                        callback_id=cb if isinstance(cb, str) and len(cb) <= 256 else None,
                        succeeded=True if etype.endswith(".success") else False if etype.endswith(".fail") else None)


class EventDeduper:
    """Bounded in-process memory of seen event ids (a durable store replaces it in staging)."""

    def __init__(self, capacity: int = 10_000):
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._cap = capacity
        self._lock = threading.Lock()

    def first_time(self, event_id: str) -> bool:
        with self._lock:
            if event_id in self._seen:
                return False
            self._seen[event_id] = None
            while len(self._seen) > self._cap:
                self._seen.popitem(last=False)
            return True


Outcome = Literal["ACCEPTED", "DUPLICATE", "UNKNOWN_VIDEO", "IGNORED_EVENT"]


def handle_event(event: WebhookEvent, *, known_video: Callable[[str], bool], deduper: EventDeduper,
                 on_completed: Callable[[WebhookEvent], Any] | None = None) -> Outcome:
    """Route a verified event. Only renders this deployment submitted are acted on; everything else is a no-op that
    still answers 2xx (so HeyGen stops retrying) and is audited by the caller."""
    if not deduper.first_time(event.event_id):
        return "DUPLICATE"
    if event.event_type not in HANDLED_EVENTS:
        return "IGNORED_EVENT"
    if event.video_id is None or not known_video(event.video_id):
        return "UNKNOWN_VIDEO"
    if on_completed is not None:
        on_completed(event)  # e.g. enqueue retrieve_video + reconcile; never trusts the payload URL
    return "ACCEPTED"


__all__ = ["verify_signature", "compute_signature", "parse_event", "handle_event", "EventDeduper", "WebhookEvent",
           "WebhookRejected", "HANDLED_EVENTS", "MAX_BODY_BYTES"]
