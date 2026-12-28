"""Mission 46: a media file that the page and the server accept is not refused by the proxy in front of them (no DB, no network)."""

from __future__ import annotations

import re
from pathlib import Path

from brain_nexus.media.store import MAX_ASSET_BYTES

ROOT = Path(__file__).resolve().parents[5]
PATH = "/api/sandbox/creative/assets"


def test_the_proxy_takes_what_the_page_offers_and_only_on_that_address():
    page = (ROOT / "apps/frontend/src/lib/media-tools.ts").read_text(encoding="utf-8")
    a, b, c = map(int, re.search(r"MAX_UPLOAD_BYTES = (\d+) \* (\d+) \* (\d+);", page).groups())
    assert a * b * c == MAX_ASSET_BYTES and "/api/sandbox/creative/assets" in page
    caddy = (ROOT / "infra/deploy/proxy/Caddyfile.example").read_text(encoding="utf-8")
    limits = {m[1]: int(m[2]) * 1_000_000 for m in re.finditer(r"request_body (@\w+ )?\{\s+max_size (\d+)MB\s+\}", caddy)}
    assert limits["@media_upload "] >= MAX_ASSET_BYTES and limits["@no_media_upload "] == 50_000_000
    assert set(limits) == {"@media_upload ", "@no_media_upload "}  # one without a condition would act on both
    where = rf"\{{\s+method POST\s+path {re.escape(PATH)}\s+\}}"
    assert re.search(rf"@media_upload {where}", caddy) and re.search(rf"@no_media_upload not {where}", caddy)
