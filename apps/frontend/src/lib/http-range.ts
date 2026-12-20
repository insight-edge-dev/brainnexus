/**
 * Final mission FM-6: single-range HTTP byte serving (RFC 9110 §14) so <video>/<audio> can seek.
 *
 * parseRange(header, size):
 *   - null              -> no usable Range header (absent, not "bytes=", or multiple ranges): serve the full 200.
 *   - "unsatisfiable"   -> syntactically valid but outside the representation: 416 with `Content-Range: bytes * /size`.
 *   - {start, end}      -> inclusive byte positions to serve as 206.
 * Multi-range requests are answered with the full representation (allowed by RFC 9110 §14.2); a malformed
 * range is ignored the same way, never an error.
 */
export interface ByteRange {
  start: number;
  end: number;
}

const SPEC = /^bytes=(\d*)-(\d*)$/;

export function parseRange(header: string | null | undefined, size: number): ByteRange | "unsatisfiable" | null {
  if (!header) return null;
  const h = header.trim();
  if (h.includes(",")) return null;
  const m = SPEC.exec(h);
  if (!m) return null;
  const [, a, b] = m;
  if (a === "" && b === "") return null;
  if (a.length > 15 || b.length > 15) return null;
  if (a === "") {
    // suffix range: the last N bytes
    const n = Number(b);
    if (n === 0 || size === 0) return "unsatisfiable";
    return { start: Math.max(0, size - n), end: size - 1 };
  }
  const start = Number(a);
  let end = b === "" ? size - 1 : Number(b);
  if (b !== "" && end < start) return null; // invalid range-spec: ignore the header
  if (start >= size) return "unsatisfiable";
  if (end >= size) end = size - 1;
  return { start, end };
}

/** Headers for a 206 (or the 416 `Content-Range`) response. */
export function contentRange(r: ByteRange | "unsatisfiable", size: number): string {
  return r === "unsatisfiable" ? `bytes */${size}` : `bytes ${r.start}-${r.end}/${size}`;
}

const UPSTREAM_RANGE = /^bytes (\d+-\d+|\*)\/\d+$/;

/**
 * BFF proxy: decide the response for a binary read. A backend 206/416 with a well-formed Content-Range is passed
 * through; a full 200 answering a Range request is sliced here; anything else is returned unchanged.
 */
export function proxyRange(
  status: number,
  upstreamContentRange: string | null,
  data: ArrayBuffer,
  range: string | null,
): { status: number; body: ArrayBuffer | null; contentRange?: string } {
  if ((status === 206 || status === 416) && upstreamContentRange && UPSTREAM_RANGE.test(upstreamContentRange)) {
    return { status, body: status === 416 ? null : data, contentRange: upstreamContentRange };
  }
  if (status === 200 && range) {
    const r = parseRange(range, data.byteLength);
    if (r === "unsatisfiable") return { status: 416, body: null, contentRange: contentRange(r, data.byteLength) };
    if (r) return { status: 206, body: data.slice(r.start, r.end + 1), contentRange: contentRange(r, data.byteLength) };
  }
  return { status, body: data };
}
