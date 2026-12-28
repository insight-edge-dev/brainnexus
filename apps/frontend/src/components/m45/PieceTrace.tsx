"use client";

/** Mission 45: one piece from its claims to its results, on its page under Sources. Read-only; a step without a record says so. */
import Link from "next/link";
import { useCallback, type ReactNode } from "react";
import type { ClaimPathView, PathFollowUp, PathKnowledge, PathPublication, PathVersion } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc, humanize, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { SyntheticMark, ToneBadge } from "../m41ld/common";
import { ResourceGate } from "../ui/resource";

const DECIDED: Record<string, string> = { GO: "approved", PENDING: "waits for a decision", REJECTED: "refused", REVOKED: "approval taken back" };
const inVersions = (v: number[]) => (v.length === 1 ? `version ${v[0]}` : `versions ${v.join(", ")}`);

export function PieceTrace({ mode, contentId, tenant, stamp }: { mode: ApiMode; contentId: string; tenant: string | null; stamp: string }) {
  const load = useCallback(() => {
    void stamp; // the piece changed: read again
    return passportApi.path(contentId, tenant);
  }, [contentId, tenant, stamp]);
  const res = useSandbox<ClaimPathView>(mode, load);
  if (res.state.error?.status === 403) return null; // a client sees how many sources there were, the team sees which
  return (
    <section className="card" data-testid="piece-path" aria-labelledby="piece-path-h">
      <div className="card-head">
        <div>
          <h2 id="piece-path-h">From claim to result</h2>
          <p>What the piece rests on, which version was approved, where it went, what it brought and what follows it. Everything is read from the stored records.</p>
        </div>
      </div>
      <div className="card-body">
        <ResourceGate resources={[res]} header={null} loadingLabel="Loading the path…" rows={2}>
          {() => <Path d={res.state.data as ClaimPathView} tenant={tenant} />}
        </ResourceGate>
      </div>
    </section>
  );
}

function Path({ d, tenant }: { d: ClaimPathView; tenant: string | null }) {
  const gap = (step: ClaimPathView["missing"][number]["step"]) => {
    const m = d.missing.find((x) => x.step === step);
    return m ? (
      <p className="small muted" style={{ margin: 0 }} data-testid={`path-missing-${step}`}>
        {m.text}
      </p>
    ) : null;
  };
  return (
    <ol className="stack" style={{ margin: 0, paddingLeft: "1.2rem", gap: "1rem" }}>
      <Step title="Claims and their sources">
        {d.claims.map((k) => (
          <div key={k.claim.claim_id} data-testid="path-claim" data-state={k.claim.state}>
            <strong>{k.claim.statement}</strong> <ToneBadge tone={k.claim.state === "in_use" ? "ok" : "warn"}>{k.claim.state_text}</ToneBadge>
            <div className="cell-sub">
              {k.cited ? "A statement rests on it" : "Given to an agent"} in {inVersions(k.versions)}. Entered by {k.claim.entered_by}
              {k.claim.confirmed_by.length ? `, confirmed by ${k.claim.confirmed_by.join(" and ")}` : ", confirmed by nobody yet"}.{k.claim.calculated ? " The figure was calculated again." : ""}
            </div>
            <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              {k.claim.sources.map((s) => (
                <li key={`${s.title}-${s.quote}`} style={{ overflowWrap: "anywhere" }}>
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noreferrer noopener">
                      {s.title}
                    </a>
                  ) : (
                    s.title
                  )}
                  : “{s.quote}”
                </li>
              ))}
            </ul>
          </div>
        ))}
        {gap("claims")}
      </Step>
      <Step title="Other knowledge it was made from">
        {d.other_knowledge.length ? (
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {d.other_knowledge.map((k, i) => (
              <Knowledge key={`${i}-${k.title}`} k={k} />
            ))}
          </ul>
        ) : (
          (gap("sources") ?? <p className="small muted" style={{ margin: 0 }}>Nothing besides the claims above.</p>)
        )}
      </Step>
      <Step title="Versions of the piece">
        {d.versions.map((v) => (
          <Version key={v.version} v={v} />
        ))}
        {gap("versions")}
      </Step>
      <Step title="Publication">
        {d.publications.map((p) => (
          <Publication key={p.job_id} p={p} />
        ))}
        {gap("publications")}
      </Step>
      <Step title="Figures">
        {d.publications.filter((p) => p.figures || p.link_results.length).map((p) => (
          <Figures key={p.job_id} p={p} />
        ))}
        {gap("figures")}
      </Step>
      <Step title="What follows it">
        {d.follow_ups.map((f) => (
          <FollowUp key={`${f.direction}-${f.kind_label}-${f.content_id}`} f={f} tenant={tenant} />
        ))}
        {gap("follow_ups")}
      </Step>
    </ol>
  );
}

function Step({ title, children }: { title: string; children: ReactNode }) {
  return (
    <li>
      <h3 style={{ margin: "0 0 0.35rem" }}>{title}</h3>
      <div className="stack" style={{ gap: "0.5rem" }}>
        {children}
      </div>
    </li>
  );
}

function Knowledge({ k }: { k: PathKnowledge }) {
  return (
    <li data-testid="path-knowledge">
      {k.title}
      {k.source ? `, from ${k.source}` : ", source not recorded"}: {k.cited ? "a statement rests on it" : "given to an agent"} in {inVersions(k.versions)} <SyntheticMark synthetic={k.practice} />
    </li>
  );
}

function Version({ v }: { v: PathVersion }) {
  return (
    <p className="small" style={{ margin: 0 }} data-testid="path-version">
      <strong>Version {v.version}</strong>
      {v.made_at ? `, made ${formatUtc(v.made_at)}` : ", no production run recorded"}: {v.decision ? (DECIDED[v.decision] ?? humanize(v.decision)) : "nothing to decide yet"}
      {v.decided_by ? ` by ${v.decided_by}` : ""}
      {v.decided_at ? `, ${formatUtc(v.decided_at)}` : ""}
      {v.passport_version ? `, for passport ${v.passport_version}` : ""}.{" "}
      {v.execution_id ? <Link href={`/intelligence/why?execution_id=${v.execution_id}`}>Why this subject, and what each agent was given</Link> : null}
    </p>
  );
}

function Publication({ p }: { p: PathPublication }) {
  const out = p.state === "PUBLISHED";
  return (
    <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="path-publication" data-state={p.state}>
      <strong>{platformLabel(p.platform)}</strong>
      {p.version ? `, version ${p.version}` : ""}: {out && p.practice ? "practice run, nothing was published" : out ? `published${p.published_at ? ` ${formatUtc(p.published_at)}` : ""}` : `not published (${humanize(p.state).toLowerCase()})`}
      {p.placed_by ? ` by hand by ${p.placed_by}` : ""}
      {out && !p.practice ? (p.exact ? ", exactly the approved version" : ", not proven to be the approved version") : ""}. {p.address ? <a href={p.address} target="_blank" rel="noreferrer noopener">Open the publication</a> : null}{" "}
      <SyntheticMark synthetic={p.practice} />
    </p>
  );
}

function FollowUp({ f, tenant }: { f: PathFollowUp; tenant: string | null }) {
  return (
    <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="path-follow-up" data-direction={f.direction}>
      <strong>{f.direction === "to" ? f.kind_label : "It follows"}</strong>: {f.content_id.startsWith("nv-") ? f.title : <Link href={contentHref(f.content_id, tenant)}>{f.title}</Link>} ({f.format_label}).{" "}
      {f.state === "proposed" ? "Proposed, nobody decided yet." : f.link ? "Chosen, and public." : "Chosen, not public yet."} {f.reason}
    </p>
  );
}

function Figures({ p }: { p: PathPublication }) {
  const f = p.figures;
  return (
    <div className="small" data-testid="path-figures">
      {f ? (
        <p style={{ margin: 0 }}>
          <strong>{platformLabel(p.platform)}</strong>, {f.from_day} to {f.to_day}: {f.values.length ? f.values.map((x) => `${x.label} ${x.value.toLocaleString("en")}`).join(", ") : "the platform reported no figure"}. Read {formatUtc(f.read_at)}.{" "}
          <SyntheticMark synthetic={f.practice} />
        </p>
      ) : null}
      {p.link_results.map((r) => (
        <p key={r.how} style={{ margin: 0 }}>
          Link of the piece ({r.how_text}): {r.clicks} {r.clicks === 1 ? "click" : "clicks"}, {r.results} {r.results === 1 ? "result" : "results"}
          {r.last_at ? `, last ${formatUtc(r.last_at)}` : ""}.
        </p>
      ))}
    </div>
  );
}
