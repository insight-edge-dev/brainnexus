/**
 * Batch 8 lane F (server only): read demonstration runs from the local run directory.
 * `BN_DEMO_RUNS_DIR` (server-only) or, by default, `<repo>/.local/demo/runs` relative to the frontend app directory.
 * A media file is served only when it is listed in the run's validated manifest, resolves inside that run's
 * directory and its bytes still match the listed sha256; anything else is "not found".
 */
import { createHash } from "node:crypto";
import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import { parseManifest, RUN_ID, type DemoManifest, type DemoMedia, type DemoRunSummary } from "./demo-runs";

const MAX_MANIFEST_BYTES = 2 * 1024 * 1024;
const MAX_MEDIA_BYTES = 256 * 1024 * 1024;

export function runsDir(): { dir: string; configured: boolean } {
  const env = (process.env.BN_DEMO_RUNS_DIR ?? "").trim();
  if (env) return { dir: path.resolve(env), configured: true };
  return { dir: path.resolve(process.cwd(), "..", "..", ".local", "demo", "runs"), configured: false };
}

function inside(parent: string, child: string): boolean {
  const rel = path.relative(parent, child);
  return rel !== "" && !rel.startsWith("..") && !path.isAbsolute(rel);
}

export async function readManifest(dir: string, runId: string): Promise<DemoManifest | null> {
  if (!RUN_ID.test(runId)) return null;
  const file = path.join(dir, runId, "demo_manifest.json");
  if (!inside(dir, file)) return null;
  try {
    const st = await stat(file);
    if (!st.isFile() || st.size > MAX_MANIFEST_BYTES) return null;
    const m = parseManifest(JSON.parse(await readFile(file, "utf-8")));
    return m && m.run_id === runId ? m : null;
  } catch {
    return null;
  }
}

export async function listRuns(dir: string, limit = 50): Promise<DemoRunSummary[]> {
  let names: string[];
  try {
    names = (await readdir(dir, { withFileTypes: true })).filter((d) => d.isDirectory() && RUN_ID.test(d.name)).map((d) => d.name);
  } catch {
    return [];
  }
  const out: DemoRunSummary[] = [];
  for (const n of names) {
    const m = await readManifest(dir, n);
    if (!m) continue;
    const st = await stat(path.join(dir, n, "demo_manifest.json"));
    out.push({
      run_id: m.run_id,
      brand_name: m.brand_name,
      approval_status: m.approval_status,
      modified_at: st.mtime.toISOString(),
      media_count: m.scenarios.reduce((a, s) => a + s.media.length, 0),
      scenarios: m.scenarios.map((s) => ({ scenario: s.scenario, workflow_id: s.workflow_id, outcome: s.outcome })),
    });
  }
  out.sort((a, b) => (a.modified_at < b.modified_at ? 1 : a.modified_at > b.modified_at ? -1 : a.run_id < b.run_id ? 1 : -1));
  return out.slice(0, limit);
}

export async function readMedia(dir: string, runId: string, rel: string): Promise<{ data: Buffer; media: DemoMedia } | null> {
  const m = await readManifest(dir, runId);
  const media = m?.scenarios.flatMap((s) => s.media).find((f) => f.path === rel);
  if (!media) return null;
  const runDir = path.join(dir, runId);
  const file = path.resolve(runDir, ...rel.split("/"));
  if (!inside(runDir, file)) return null;
  try {
    const st = await stat(file);
    if (!st.isFile() || st.size > MAX_MEDIA_BYTES || st.size !== media.bytes) return null;
    const data = await readFile(file);
    if (createHash("sha256").update(data).digest("hex") !== media.sha256) return null;
    return { data, media };
  } catch {
    return null;
  }
}
