"use client";

/**
 * The official rules of each platform (Mission 46, G46-01; GET /platform-rules): what our AI saw on the pages, and what a person of the
 * client read and another one approved. Only the second counts; while it is missing or too old, nothing goes out for real. No rule text is
 * kept: a saved page stays on this computer, only its fingerprint is sent.
 */
import { useCallback, useId, useState } from "react";
import type { PlatformRules as View, RulesItem } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { registriesApi, rulesApi } from "../../lib/registries-client";
import { fileDigest } from "../../lib/release-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { Field } from "../m45/fields";
import { RegistryReview } from "../m45/RegistryReview";
import { StatusBadge } from "../ui/primitives";

export function PlatformRules({ brandId }: { brandId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="card fold" data-testid="platform-rules" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>The official rules of the platforms</summary>
      {open ? <div className="card-body stack"><Rules brandId={brandId} /></div> : null}
    </details>
  );
}

function Rules({ brandId }: { brandId: string }) {
  const load = useCallback(() => rulesApi.view(brandId), [brandId]);
  const { state, refresh } = useSandbox<View>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const v = state.data;
  if (state.error) return <ActionError error={state.error} testId="platform-rules-error" />;
  if (!v) return <p className="small muted" role="status">Loading the rules…</p>;
  const names = [...new Map([...v.items].sort((a, b) => Number(b.in_use) - Number(a.in_use)).map((x) => [x.platform, x])).values()];
  return (
    <>
      <p className="small" style={{ margin: 0 }}>Somebody reads the rule page of a platform and writes down what follows for us. Another person approves it. It counts for at most {v.max_days} days. While it is missing or too old, no release by hand and no automatic post goes out on that platform.</p>
      {names.map((n) => (
        <section key={n.platform} className="stack" aria-label={n.platform_label} data-testid="rules-platform" data-platform={n.platform}>
          <h3 style={{ margin: 0 }}>{n.platform_label}{n.in_use ? "" : <span className="small muted"> (switched off)</span>}</h3>
          {v.items.filter((x) => x.platform === n.platform).map((x) => <Topic key={x.subject_key} x={x} days={v.max_days} brandId={brandId} roles={roles} onDone={refresh} />)}
        </section>
      ))}
    </>
  );
}

const EMPTY = { url: "", on: "", sha: "", follows: "", scope: "", calls: "" };

function Topic({ x, days, brandId, roles, onDone }: { x: RulesItem; days: number; brandId: string; roles: string[] | null; onDone: () => void }) {
  const id = useId();
  const act = useAction();
  const reading = useClientRead();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(EMPTY);
  const limit = usePropertyLimit("connected-sandbox", WHOLE_BRAND);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor) ?? limit;
  const r = x.record;
  const s = x.seen;
  const ready = f.url.startsWith("https://") && !!f.on && /^[0-9a-f]{64}$/.test(f.sha) && f.follows.trim().length >= 20;
  const send = (action: "RECORD" | "REVOKE") =>
    void act
      .run(async () => {
        const value = action === "RECORD" ? { source_url: f.url.trim(), looked_on: f.on, sha256: f.sha, follows: f.follows.trim(), ...(f.scope.trim() ? { applies_to: f.scope.trim() } : {}), ...(f.calls ? { trading_calls: f.calls } : {}) } : {};
        await registriesApi.create("platform_rules", { subject_key: x.subject_key, action, value, brand_id: brandId, note: null }, newKey());
        return action === "RECORD" ? "Stored. It counts after another person approved it." : "Taken back. Nothing goes out for real on this platform now.";
      })
      .then((ok) => {
        if (!ok) return;
        setOpen(false);
        setF(EMPTY);
        onDone();
      });
  return (
    <div className="stack" style={{ gap: 6, overflowWrap: "anywhere" }} data-testid="rules-topic" data-subject={x.subject_key} data-hold={x.hold ?? "NONE"}>
      <div className="btn-row" style={{ alignItems: "center" }}>
        <strong className="small">{x.topic_label}</strong>
        <StatusBadge value={x.hold ? (r?.status === "PENDING_REVIEW" ? "pending" : "idle") : "ok"} label={x.hold ? (r?.status === "PENDING_REVIEW" ? "Waits for another person" : x.hold === "PLATFORM_RULES_TOO_OLD" ? "Too old" : "Not known") : `Counts until ${r?.value.until}`} />
      </div>
      {r ? (
        <span className="small" data-testid="rules-record">{r.recorded_by} read <a href={r.value.source_url} target="_blank" rel="noreferrer">{r.value.source_url}</a> on {r.value.looked_on}: {r.value.follows}{r.value.applies_to ? ` Counts for: ${r.value.applies_to}.` : ""}{r.value.trading_calls ? ` Trading signals: ${r.value.trading_calls === "allowed" ? "allowed" : "not allowed"}.` : ""} {r.reviewed_by && r.reviewed_at ? `${r.status === "REJECTED" ? "Rejected" : "Approved"} by ${r.reviewed_by}, ${formatUtc(r.reviewed_at)}.` : "Nobody has checked it yet."}</span>
      ) : <span className="small" data-testid="rules-none">No person of this client has read these rules yet.</span>}
      {s ? (
        <details className="small" data-testid="rules-seen">
          <summary>{s.looked_on ? `What our AI saw on ${s.looked_on}` : "Our AI could not read this page"}</summary>
          <p style={{ margin: "0.35rem 0" }}>{s.follows ?? "So nothing is concluded here. A person has to open the page."}</p>
          <p className="muted" style={{ margin: 0 }}><a href={s.source_url} target="_blank" rel="noreferrer">{s.source_url}</a>. Read: {s.read}. {s.reviewed_by ? `Checked by ${s.reviewed_by}.` : "No person has checked it, so it does not count."}</p>
        </details>
      ) : null}
      {r?.status === "PENDING_REVIEW" ? <RegistryReview registry="platform_rules" brandId={brandId} entry={r} roles={roles} onDone={onDone} testId="rules" /> : null}
      {reading ? null : block ? <RoleNote reason={block} testId="rules-role" /> : open ? (
        <form className="stack" data-testid="rules-form" onSubmit={(e) => { e.preventDefault(); if (ready && !act.busy) send("RECORD"); }}>
          {s?.looked_on && s.sha256 && s.follows ? <div><button type="button" className="btn btn-sm" data-testid="rules-take" onClick={() => setF({ url: s.source_url, on: s.looked_on as string, sha: s.sha256 as string, follows: s.follows as string, scope: "", calls: "" })}>Start with what our AI saw on {s.looked_on}</button><p className="field-hint" style={{ margin: "0.35rem 0 0" }}>Open the page and check every sentence before you save.</p></div> : null}
          <Field id={`${id}-u`} label="Address of the rule page" hint={`At the platform itself: ${x.hosts.join(", ")}`}><input id={`${id}-u`} className="input" inputMode="url" maxLength={500} value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} data-testid="rules-url" /></Field>
          <Field id={`${id}-d`} label="Day the page was read"><input id={`${id}-d`} className="input" type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} data-testid="rules-on" /></Field>
          <Field id={`${id}-p`} label="The page as you saved it" hint={f.sha ? `Fingerprint: ${f.sha.slice(0, 12)}…` : "Save the page in your browser and choose the file. It stays on this computer; only its fingerprint is stored."}>
            <input id={`${id}-p`} className="input" type="file" data-testid="rules-file" onChange={(e) => { const file = e.target.files?.[0]; if (file) void fileDigest(file).then((sha) => setF((now) => ({ ...now, sha }))); }} />
          </Field>
          <Field id={`${id}-f`} label="What follows for us" hint="In your own words, 20 to 800 characters. Do not copy the rules."><textarea id={`${id}-f`} className="input" rows={4} maxLength={800} value={f.follows} onChange={(e) => setF({ ...f, follows: e.target.value })} data-testid="rules-follows" /></Field>
          <Field id={`${id}-s`} label="Counts only for (may stay empty)" hint="A region, a kind of account or a kind of content"><input id={`${id}-s`} className="input" maxLength={200} value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })} data-testid="rules-scope" /></Field>
          {x.topic === "content" ? (
            <Field id={`${id}-c`} label="Do the rules allow trading signals?" hint="While nobody knows, no trading signal goes out on this platform.">
              <select id={`${id}-c`} className="select" value={f.calls} onChange={(e) => setF({ ...f, calls: e.target.value })} data-testid="rules-calls"><option value="">Not known</option><option value="allowed">Allowed</option><option value="not_allowed">Not allowed</option></select>
            </Field>
          ) : null}
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" disabled={!ready || act.busy} data-testid="rules-save">Save for the second person</button>
            <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
          </div>
          {ready ? null : <p className="field-hint" style={{ margin: 0 }}>Needed: the address, the day, the saved page and what follows. It counts for at most {days} days after that day.</p>}
        </form>
      ) : (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} data-testid="rules-edit">I read these rules</button>
          {r && r.status !== "REJECTED" ? <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => send("REVOKE")} data-testid="rules-revoke">No longer right: hold</button> : null}
        </div>
      )}
      <ActionStatus a={act} testId="rules" />
    </div>
  );
}
