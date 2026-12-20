"use client";

import { useCallback, useEffect, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { demoMediaKind, demoMediaUrl, parseManifest, type DemoManifest, type DemoRunList, type DemoScenario } from "../../lib/demo-runs";
import { formatInt } from "../../lib/format";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";

/**
 * Batch 8 lane F: demonstration runs (`./dev.sh demo run`) with stage-by-stage outcomes and previewable,
 * downloadable synthetic media. Reads local run files through GET /api/demo/runs (never the backend, never a
 * provider). Holds are shown as holds; nothing here publishes, approves or spends.
 */

type Load<T> = { status: "loading" } | { status: "error"; message: string } | { status: "ok"; data: T };

const COMMANDS = "./dev.sh demo init\n./dev.sh demo run all";

async function getJson(url: string): Promise<unknown> {
  const r = await fetch(url, { cache: "no-store" });
  const body: unknown = await r.json().catch(() => null);
  if (!r.ok) {
    const msg = body && typeof body === "object" && "message" in body ? String((body as { message: unknown }).message) : `HTTP ${r.status}`;
    throw new Error(msg);
  }
  return body;
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Workspace"
      title="Demo Runs"
      subtitle="End-to-end demonstration runs for the synthetic demo brand: login, research, Central Brain plan, content, claims, compliance, creative, local rendering, independent approval, scheduling preparation, synthetic receipt, recorded synthetic analytics and the optimization hold."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh} data-testid="demo-refresh">
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function MediaItem({ runId, f }: { runId: string; f: DemoScenario["media"][number] }) {
  const kind = demoMediaKind(f.mime_type);
  const name = f.path.split("/").pop() ?? f.path;
  const src = demoMediaUrl(runId, f.path);
  return (
    <div className="stack" data-testid="demo-media" data-kind={kind} data-mime={f.mime_type} data-publish={f.publish} style={{ minWidth: 220, maxWidth: 360 }}>
      {kind === "image" ? (
        // eslint-disable-next-line @next/next/no-img-element -- local synthetic file served by the same-origin demo route
        <img src={src} alt={`Synthetic demo render ${name}`} data-testid="demo-media-image" style={{ maxWidth: "100%", maxHeight: 260, objectFit: "contain", border: "1px solid var(--border, #ddd)" }} />
      ) : kind === "video" ? (
        <video src={src} controls preload="metadata" data-testid="demo-media-video" style={{ maxWidth: "100%", maxHeight: 260 }} />
      ) : kind === "audio" ? (
        <audio src={src} controls preload="none" data-testid="demo-media-audio" />
      ) : (
        <span className="muted" data-testid="demo-media-none">No inline preview for {f.mime_type} (download only).</span>
      )}
      <span>
        <code>{name}</code> · {f.mime_type} · {formatInt(f.bytes)} bytes
      </span>
      <span>
        <a className="btn btn-sm" href={demoMediaUrl(runId, f.path, true)} download data-testid="demo-media-download">
          Download
        </a>{" "}
        <span className="badge badge-neutral">publish {f.publish}</span> <SyntheticLabel />
      </span>
    </div>
  );
}

function Scenario({ runId, s }: { runId: string; s: DemoScenario }) {
  const held = s.stages.filter((x) => x.status === "HELD" || x.status === "BLOCKED");
  return (
    <section className="card" data-testid="demo-scenario" data-scenario={s.scenario} data-outcome={s.outcome}>
      <div className="card-head">
        <div>
          <h2>
            {s.title} <SyntheticLabel />
          </h2>
          <p>
            Workflow {s.workflow_id} · channel <code>{s.channel_id}</code> · outcome <StatusBadge value={s.outcome === "COMPLETED_WITH_HOLDS" ? "held" : s.outcome === "PASS" ? "ok" : "failed"} label={s.outcome.replace(/_/g, " ")} />
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {held.length > 0 ? (
          <Notice tone="warn">
            {held.length} stage(s) held or blocked by a gate or pending dependency; they are reported as holds, never forced to pass.
          </Notice>
        ) : null}
        <div className="table-wrap">
          <table>
            <caption>Stages (1 login, 2–14 workflow stages)</caption>
            <thead>
              <tr>
                {["#", "Stage", "Status", "Reason"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {s.stages.map((x) => (
                <tr key={x.index} data-testid="demo-stage" data-status={x.status} data-name={x.name}>
                  <td>{x.index}</td>
                  <th scope="row">{x.name}</th>
                  <td>
                    <StatusBadge value={x.status === "PASS" ? "ok" : x.status === "FAILED" ? "failed" : "held"} label={x.status} />
                  </td>
                  <td style={{ maxWidth: 560, overflowWrap: "anywhere" }}>{x.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p data-testid="demo-negatives">
          Negative checks:{" "}
          {s.negatives.length === 0
            ? "not run"
            : s.negatives.map((n) => (
                <span key={n.name} className={`badge ${n.passed ? "badge-ok" : "badge-bad"}`} style={{ marginRight: 6 }}>
                  {n.name.replace(/_/g, " ")}: {n.passed ? "PASS" : "FAIL"}
                </span>
              ))}
        </p>
        <h3>Media ({s.media.length})</h3>
        {s.media.length === 0 ? (
          <EmptyState icon="box" title="No media files in this scenario" testId="demo-media-empty">
            Rendering may be held (see stage 9) or the renderer was unavailable.
          </EmptyState>
        ) : (
          <div className="row" style={{ flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
            {s.media.map((f) => (
              <MediaItem key={f.path} runId={runId} f={f} />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

export function DemoRunsView({ mode }: { mode: ApiMode }) {
  const [runs, setRuns] = useState<Load<DemoRunList>>({ status: "loading" });
  const [selected, setSelected] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<{ id: string; load: Load<DemoManifest> } | null>(null);

  const fetchRuns = useCallback(() => {
    getJson("/api/demo/runs")
      .then((b) => {
        const d = b as DemoRunList;
        const items = Array.isArray(d?.items) ? d.items : [];
        setRuns({ status: "ok", data: { items, runs_dir_configured: d?.runs_dir_configured === true, synthetic: true } });
        setSelected((cur) => (cur && items.some((r) => r.run_id === cur) ? cur : items[0]?.run_id ?? null));
      })
      .catch((e: unknown) => setRuns({ status: "error", message: e instanceof Error ? e.message : String(e) }));
  }, []);
  const loadRuns = useCallback(() => {
    setRuns({ status: "loading" });
    setLoaded(null);
    fetchRuns();
  }, [fetchRuns]);

  useEffect(() => {
    fetchRuns();
  }, [fetchRuns]);

  useEffect(() => {
    if (!selected) return;
    let live = true;
    getJson(`/api/demo/runs/${encodeURIComponent(selected)}`)
      .then((b) => {
        const m = parseManifest(b);
        if (live) setLoaded({ id: selected, load: m ? { status: "ok", data: m } : { status: "error", message: "The run manifest is not a valid synthetic demo manifest." } });
      })
      .catch((e: unknown) => {
        if (live) setLoaded({ id: selected, load: { status: "error", message: e instanceof Error ? e.message : String(e) } });
      });
    return () => {
      live = false;
    };
  }, [selected]);
  const run: Load<DemoManifest> | null = !selected ? null : loaded && loaded.id === selected ? loaded.load : { status: "loading" };

  return (
    <>
      <Header onRefresh={loadRuns} />
      <div className="stack" data-testid="demo-runs" data-state={runs.status}>
        <Notice tone="info">
          Demo runs are local, synthetic sandbox output for the <strong>Demo Brand (SYNTHETIC)</strong>: it is not an approved brand, voice or palette. Nothing was published, spent or sent to a real provider; approvals are SANDBOX_SYNTHETIC and analytics are recorded synthetic observations.
          {mode === "offline-demo" ? " Offline demo mode: this page still reads the local run directory only." : null}
        </Notice>
        {runs.status === "loading" ? <LoadingState label="Reading demo runs…" rows={2} /> : null}
        {runs.status === "error" ? (
          <Notice tone="bad">
            <span data-testid="demo-runs-error">Could not read demo runs: {runs.message}</span>{" "}
            <button type="button" className="btn btn-sm" onClick={loadRuns}>
              Retry
            </button>
          </Notice>
        ) : null}
        {runs.status === "ok" && runs.data.items.length === 0 ? (
          <EmptyState icon="inbox" title="No demo runs yet" testId="demo-runs-empty">
            Initialize the synthetic demo brand and run the demonstration from the repository root, then refresh:
            <pre data-testid="demo-commands">{COMMANDS}</pre>
          </EmptyState>
        ) : null}
        {runs.status === "ok" && runs.data.items.length > 0 ? (
          <div className="row" style={{ gap: 12, alignItems: "center", flexWrap: "wrap" }}>
            <label htmlFor="demo-run-select">Run</label>
            <select id="demo-run-select" value={selected ?? ""} onChange={(e) => setSelected(e.target.value)} data-testid="demo-run-select">
              {runs.data.items.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} · {r.scenarios.map((s) => `${s.scenario} ${s.outcome}`).join(", ")}
                </option>
              ))}
            </select>
          </div>
        ) : null}
        {run?.status === "loading" ? <LoadingState label="Loading run…" rows={3} /> : null}
        {run?.status === "error" ? (
          <Notice tone="bad">
            <span data-testid="demo-run-error">{run.message}</span>
          </Notice>
        ) : null}
        {run?.status === "ok" ? (
          <div className="stack" data-testid="demo-run" data-run={run.data.run_id}>
            <p>
              Brand <strong>{run.data.brand_name}</strong> ({run.data.approval_status}) · {run.data.scenarios.length} scenario(s) · real publication: no · real spend: no · real provider calls: no
            </p>
            {run.data.scenarios.map((s) => (
              <Scenario key={s.scenario} runId={run.data.run_id} s={s} />
            ))}
          </div>
        ) : null}
      </div>
    </>
  );
}
