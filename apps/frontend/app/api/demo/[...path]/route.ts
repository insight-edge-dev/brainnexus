import { sessionOnly } from "../../../../src/lib/dev-principal";
import { NextRequest, NextResponse } from "next/server";
import { INLINE_MIME, RUN_ID } from "../../../../src/lib/demo-runs";
import { listRuns, readManifest, readMedia, runsDir } from "../../../../src/lib/demo-runs-fs";
import { contentRange, parseRange } from "../../../../src/lib/http-range";

/**
 * Batch 8 lane F: read-only access to local demonstration runs (`./dev.sh demo run`), GET only.
 *   GET /api/demo/runs                          newest runs (validated manifests only)
 *   GET /api/demo/runs/{run}                    one validated manifest
 *   GET /api/demo/runs/{run}/media/{path…}      a file listed in that manifest (sha256 re-verified) [?download=1]
 *                                               (FM-6: single byte ranges -> 206 / 416, `Accept-Ranges: bytes`, for seeking)
 * Files are synthetic sandbox output, never published; SVG/text are always attachments (never rendered inline).
 */
export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const SEGMENT = /^[A-Za-z0-9_.-]+$/;
const EXT: Record<string, string> = { "image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4", "audio/wav": "wav", "image/svg+xml": "svg", "application/x-subrip": "srt", "text/vtt": "vtt", "application/json": "json" };

function err(status: number, code: string, message: string): NextResponse {
  return NextResponse.json({ error_code: code, message, correlation_id: crypto.randomUUID(), retryable: false, details: null }, { status, headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
}

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  if (sessionOnly()) return err(404, "NOT_FOUND", "Not found.");
  const { path } = await ctx.params;
  if (!path || path.length === 0 || path[0] !== "runs" || !path.every((s) => SEGMENT.test(s) && s !== "..")) {
    return err(400, "VALIDATION_FAILED", "Invalid demo path.");
  }
  const { dir, configured } = runsDir();
  if (path.length === 1) {
    return NextResponse.json({ items: await listRuns(dir), runs_dir_configured: configured, synthetic: true }, { headers: { "Cache-Control": "no-store" } });
  }
  const run = path[1];
  if (!RUN_ID.test(run)) return err(400, "VALIDATION_FAILED", "Invalid run id.");
  if (path.length === 2) {
    const m = await readManifest(dir, run);
    return m ? NextResponse.json(m, { headers: { "Cache-Control": "no-store" } }) : err(404, "NOT_FOUND", "Demo run not found (or its manifest is not a valid synthetic demo manifest).");
  }
  if (path[2] !== "media" || path.length < 4) return err(400, "VALIDATION_FAILED", "Invalid demo path.");
  const got = await readMedia(dir, run, path.slice(3).join("/"));
  if (!got) return err(404, "NOT_FOUND", "File not listed in the demo manifest, missing, or its sha256 no longer matches.");
  const mime = got.media.mime_type;
  const inline = INLINE_MIME.has(mime) && req.nextUrl.searchParams.get("download") !== "1";
  const name = `${run}-${path.slice(3).join("_")}`.replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 150);
  const fname = name.endsWith(`.${EXT[mime]}`) ? name : `${name}.${EXT[mime] ?? "bin"}`;
  const size = got.data.length;
  const common: Record<string, string> = {
    "Content-Type": mime,
    "Accept-Ranges": "bytes",
    "Content-Disposition": `${inline ? "inline" : "attachment"}; filename="${fname}"`,
    "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; media-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Content-SHA256": got.media.sha256,
    "X-Synthetic": "true",
    // no-transform: the server must not gzip byte ranges (Content-Range counts the stored bytes).
    "Cache-Control": "private, no-store, no-transform",
  };
  const range = parseRange(req.headers.get("range"), size);
  if (range === "unsatisfiable") {
    return new NextResponse(null, { status: 416, headers: { ...common, "Content-Range": contentRange(range, size), "Content-Length": "0" } });
  }
  if (range) {
    const part = got.data.subarray(range.start, range.end + 1);
    return new NextResponse(new Uint8Array(part), {
      status: 206,
      headers: { ...common, "Content-Range": contentRange(range, size), "Content-Length": String(part.length) },
    });
  }
  return new NextResponse(new Uint8Array(got.data), { status: 200, headers: { ...common, "Content-Length": String(size) } });
}
