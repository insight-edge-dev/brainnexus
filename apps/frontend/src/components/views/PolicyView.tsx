"use client";

import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  PolicyChangeCreate,
  PolicyChangeResult,
  PolicyImpactList,
  PolicyRuleIn,
  PolicyState,
  PolicyVersionOut,
} from "../../contracts/generated";
import { OwnRecordsOnly } from "../ClientReadGate";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { PlatformRules } from "../m46/PlatformRules";
import { RegistriesPanel } from "./RegistriesPanel";
import { countText, lengthText } from "../../lib/reported";

type RuleKind = PolicyRuleIn["rule"];

/** W26 action counts exactly as the backend reported them; an absent list or count reads "not reported", never 0. */
export function policyActionSummary(r: PolicyChangeResult): string {
  return (
    `${lengthText(r.revoked_approval_ids)} approval(s) revoked, ${lengthText(r.held_entry_ids)} entr(y/ies) held, ` +
    `${lengthText(r.cancelled_intent_ids)} prepared schedule(s) cancelled, ${lengthText(r.retracted_item_ids)} memory item(s) retracted, ` +
    `${lengthText(r.flagged_approval_ids)} flagged, ${countText(r.kept_count)} kept`
  );
}
type Platform = NonNullable<PolicyRuleIn["platform"]>;

/** What each rule does. ``platform_enabled`` and ``other`` are offered so a request can be recorded, but the
 * backend always holds them for a human: no entitlement is invented and unknown rules are never guessed. */
export const RULE_KINDS: { value: RuleKind; label: string; needs: "value" | "limit" | "platform" | "none" }[] = [
  { value: "prohibited_phrase", label: "Prohibited phrase", needs: "value" },
  { value: "required_disclosure", label: "Required disclosure", needs: "value" },
  { value: "format_limit", label: "Character limit", needs: "limit" },
  { value: "license_expired", label: "Expired licence / source", needs: "value" },
  { value: "platform_disabled", label: "Disable a platform", needs: "platform" },
  { value: "platform_enabled", label: "Enable a platform (always held)", needs: "platform" },
  { value: "other", label: "Other rule (always held)", needs: "value" },
];
const CHANGE_KINDS: { value: PolicyChangeCreate["kind"]; label: string }[] = [
  { value: "platform_rule", label: "Platform rule" },
  { value: "license_expiry", label: "Licence expiry" },
  { value: "jurisdiction", label: "Jurisdiction" },
  { value: "manual_review", label: "Manual review outcome" },
];
const ACTION_LABEL: Record<string, string> = {
  REVOKED: "Approval revoked",
  HELD: "Entry held",
  CANCELLED: "Schedule cancelled",
  RETRACTED: "Memory retracted",
  FLAGGED: "Flagged for review",
};

interface DraftRule {
  id: string;
  rule: RuleKind;
  platform: Platform;
  value: string;
  limit: string;
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function ruleText(r: { rule: string; platform: string; value?: string | null; limit?: number | null }): string {
  const kind = RULE_KINDS.find((k) => k.value === r.rule)?.label ?? humanize(r.rule);
  const where = r.platform === "all" ? "all platforms" : platformLabel(r.platform);
  return `${kind} · ${where}${r.value ? ` · “${r.value}”` : ""}${r.limit ? ` · ${r.limit} characters` : ""}`;
}

function toWire(r: DraftRule): PolicyRuleIn {
  const needs = RULE_KINDS.find((k) => k.value === r.rule)?.needs ?? "value";
  return {
    rule: r.rule,
    platform: needs === "platform" && r.platform === "all" ? "whatsapp" : r.platform,
    value: needs === "value" ? r.value.trim() || null : null,
    limit: needs === "limit" ? Number(r.limit) || null : null,
  };
}

function ruleReady(r: DraftRule): boolean {
  const needs = RULE_KINDS.find((k) => k.value === r.rule)?.needs ?? "value";
  if (needs === "value") return r.value.trim().length > 0;
  if (needs === "limit") return r.platform !== "all" && Number(r.limit) >= 50;
  if (needs === "platform") return r.platform !== "all";
  return true;
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="Policy & Rights"
      subtitle="Record a changed rule, licence or law. Approvals and plans it makes invalid are taken back at once; a person then confirms or withdraws the change. Rules can only become stricter here."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function CurrentPolicy({ policy }: { policy: PolicyState }) {
  const cur = policy.current;
  return (
    <section className="card" data-testid="policy-current">
      <div className="card-head">
        <div>
          <h2>Current policy {cur ? `v${cur.version}` : ""} <SyntheticLabel /></h2>
          <p>
            {cur
              ? `${humanize(cur.change_kind)} · ${cur.summary} · ${formatUtc(cur.created_at)}`
              : "No brand policy yet: only the built-in content rules apply (no signals, no guarantees, disclaimers, format limits)."}
          </p>
        </div>
        {cur && <code title={cur.policy_sha256}>{shortId(cur.policy_sha256)}</code>}
      </div>
      <div className="card-body stack">
        {policy.disabled_platforms.length > 0 && (
          <Notice tone="warn" icon="shield">
            Disabled by policy: {policy.disabled_platforms.map((p) => platformLabel(p)).join(", ")}. The planner refuses new drafts and schedules
            for {policy.disabled_platforms.length === 1 ? "it" : "them"}.
          </Notice>
        )}
        {cur && cur.rules.length > 0 ? (
          <ul className="list" aria-label="Rules in force">
            {cur.rules.map((r) => (
              <li key={r.rule_id} className="list-row" data-testid="policy-rule">
                <span className="grow">{ruleText(r)}</span> <code className="muted">{r.rule_id}</code>
              </li>
            ))}
          </ul>
        ) : (
          cur && <p className="muted">This version has no rules (a revert to the empty policy).</p>
        )}
      </div>
    </section>
  );
}

function Impacts({ brandId, version }: { brandId: string; version: PolicyVersionOut }) {
  const load = useCallback(() => sandboxApi.policyImpacts(brandId, version.policy_id), [brandId, version.policy_id]);
  const impacts = useSandbox<PolicyImpactList>("connected-sandbox", load);
  if (impacts.state.status === "error" && impacts.state.error) return <ConnectionError error={impacts.state.error} onRetry={impacts.retry} />;
  if (!impacts.state.data) return <LoadingState label="Loading impacts…" rows={2} />;
  const items = impacts.state.data.items;
  return (
    <section className="card" data-testid="policy-impacts">
      <div className="card-head">
        <div>
          <h2>What v{version.version} changed</h2>
          <p>IDs and hashes only: the record never copies the content itself.</p>
        </div>
      </div>
      <div className="card-body">
        {items.length === 0 ? (
          <EmptyState icon="shield" title="Nothing was affected" testId="policy-impacts-empty">
            No approval, entry, schedule or memory item breaks this version.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Action</th>
                  <th scope="col">Subject</th>
                  <th scope="col">Reason</th>
                  <th scope="col">When</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.impact_id} data-testid="policy-impact-row" data-action={i.action}>
                    <td>
                      <StatusBadge value={i.action === "FLAGGED" ? "hold" : i.action === "HELD" ? "held" : "rejected"} label={ACTION_LABEL[i.action] ?? i.action} />
                    </td>
                    <td>
                      {humanize(i.subject_kind)} <code title={i.subject_id}>{shortId(i.subject_id)}</code>
                    </td>
                    <td className="muted">{i.reasons.join("; ") || "—"}</td>
                    <td className="nowrap">
                      <time dateTime={i.created_at}>{formatUtc(i.created_at)}</time>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function ChangeForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const ids = { kind: useId(), summary: useId(), source: useId(), veto: useId() };
  const [kind, setKind] = useState<PolicyChangeCreate["kind"]>("platform_rule");
  const [summary, setSummary] = useState("");
  const [source, setSource] = useState("");
  const [veto, setVeto] = useState(false);
  const [rules, setRules] = useState<DraftRule[]>([{ id: newKey(), rule: "prohibited_phrase", platform: "all", value: "", limit: "" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PolicyChangeResult | null>(null);
  const ready = summary.trim().length >= 3 && source.trim().length > 0 && rules.length > 0 && rules.every(ruleReady);

  function update(id: string, patch: Partial<DraftRule>) {
    setRules((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const out = await sandboxApi.changePolicy(
        { brand_id: brandId, kind, summary: summary.trim(), source_ref: source.trim(), rules: rules.map(toWire), override_veto: veto },
        newKey(),
      );
      setResult(out);
      if (out.status === "AWAITING_APPROVAL") {
        setSummary("");
        setRules([{ id: newKey(), rule: "prohibited_phrase", platform: "all", value: "", limit: "" }]);
        setVeto(false);
      }
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="policy-change-form">
      <div className="card-head">
        <div>
          <h2>Record a policy or rights change</h2>
          <p>Every rule restricts. Requests to enable a platform or for an unclassified rule are held for a human.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor={ids.kind}>Change type</label>
            <select id={ids.kind} className="select" value={kind} onChange={(e) => setKind(e.target.value as PolicyChangeCreate["kind"])} disabled={busy}>
              {CHANGE_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.source}>Source reference</label>
            <input id={ids.source} className="input" type="text" maxLength={200} value={source} onChange={(e) => setSource(e.target.value)} disabled={busy}
              placeholder="e.g. manual:compliance-note-2026-12" data-testid="policy-source" />
          </div>
          <div className="field span-2">
            <label htmlFor={ids.summary}>Summary</label>
            <input id={ids.summary} className="input" type="text" maxLength={300} value={summary} onChange={(e) => setSummary(e.target.value)} disabled={busy}
              placeholder="What changed, in one line" data-testid="policy-summary" />
          </div>
        </div>
        <fieldset className="stack" aria-label="Rules">
          <legend className="muted">Rules</legend>
          {rules.map((r, i) => {
            const needs = RULE_KINDS.find((k) => k.value === r.rule)?.needs ?? "value";
            return (
              <div key={r.id} className="rule-row" data-testid="policy-rule-row">
                <select className="select" aria-label={`Rule ${i + 1} type`} value={r.rule} disabled={busy}
                  onChange={(e) => update(r.id, { rule: e.target.value as RuleKind })} data-testid="policy-rule-kind">
                  {RULE_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                </select>
                <select className="select" aria-label={`Rule ${i + 1} platform`} value={r.platform} disabled={busy}
                  onChange={(e) => update(r.id, { platform: e.target.value as Platform })} data-testid="policy-rule-platform">
                  {needs !== "platform" && needs !== "limit" && <option value="all">All platforms</option>}
                  {(needs === "platform" || needs === "limit") && r.platform === "all" && <option value="all">Choose a platform</option>}
                  <option value="whatsapp">WhatsApp</option>
                  <option value="youtube">YouTube</option>
                </select>
                {needs === "value" && (
                  <input className="input" type="text" maxLength={200} aria-label={`Rule ${i + 1} text`} value={r.value} disabled={busy}
                    onChange={(e) => update(r.id, { value: e.target.value })} placeholder={r.rule === "license_expired" ? "source_ref or licence name" : "exact wording"}
                    data-testid="policy-rule-value" />
                )}
                {needs === "limit" && (
                  <input className="input" type="number" min={50} max={10000} aria-label={`Rule ${i + 1} character limit`} value={r.limit} disabled={busy}
                    onChange={(e) => update(r.id, { limit: e.target.value })} placeholder="characters" />
                )}
                {(needs === "platform" || needs === "none") && <span className="muted">applies to the chosen platform</span>}
                <button type="button" className="btn btn-sm" onClick={() => setRules((rs) => rs.filter((x) => x.id !== r.id))}
                  disabled={busy || rules.length === 1} aria-label={`Remove rule ${i + 1}`}>
                  Remove
                </button>
              </div>
            );
          })}
          <div>
            <button type="button" className="btn btn-sm" disabled={busy || rules.length >= 20}
              onClick={() => setRules((rs) => [...rs, { id: newKey(), rule: "prohibited_phrase", platform: "all", value: "", limit: "" }])}>
              Add rule
            </button>
          </div>
        </fieldset>
        <label htmlFor={ids.veto} className="check-row">
          <input id={ids.veto} type="checkbox" checked={veto} onChange={(e) => setVeto(e.target.checked)} disabled={busy} data-testid="policy-override" />{" "}
          Ask to keep affected assets anyway (always refused: the compliance veto is mandatory; the request is recorded)
        </label>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId || !ready} data-testid="policy-submit">
            <Icon name="shield" size={14} /> {busy ? "Applying…" : "Apply change"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <div role="status" data-testid="policy-result" data-status={result.status}>
            {result.status === "AWAITING_APPROVAL" ? (
              <Notice tone="ok" icon="shield">
                Policy v{result.version ?? "(version not reported)"} applied: {policyActionSummary(result)}.
                {result.override_refused ? " The override request was refused." : ""} Nothing was published.{" "}
                <Link href="/approvals">Confirm or reject the version in Approvals</Link>.
              </Notice>
            ) : (
              <Notice tone="warn">
                {humanize(result.status)}: {result.failure_message ?? result.failure_code ?? "the change was not applied"}. No policy version was written.
              </Notice>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function ConnectedPolicy() {
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const [brandId, setBrandId] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const brand = brandId || brands.state.data?.items[0]?.brand_id || "";
  const load = useCallback(
    () => (brand ? sandboxApi.policy(brand) : Promise.resolve<PolicyState>({ brand_id: "", current: null, versions: [], disabled_platforms: [] })),
    [brand],
  );
  const policy = useSandbox<PolicyState>("connected-sandbox", load);
  const retryAll = useRetryAll(brands.retry, policy.retry);
  const failed = [brands, policy].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !policy.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading brand policy…" rows={3} kpis={3} />
      </>
    );
  }
  const p = policy.state.data;
  const selected = p.versions.find((v) => v.policy_id === shown) ?? p.current;
  return (
    <>
      <Header onRefresh={policy.refresh} />
      <div className="stack">
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="policy-brand">Brand</label>
            <select id="policy-brand" className="select" value={brand} onChange={(e) => { setBrandId(e.target.value); setShown(null); }}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Current version" value={p.current ? `v${p.current.version}` : "none"} note={`${p.versions.length} version(s) recorded`} icon="shield" testId="kpi-policy-version" />
          <KpiCard label="Rules in force" value={p.current ? lengthText(p.current.rules) : "none"} note="Built-in content rules always apply too" icon="check" testId="kpi-policy-rules" />
          <KpiCard label="Platforms disabled" value={p.disabled_platforms.length} note="Refused at planning" icon="lock" tone={p.disabled_platforms.length ? "amber" : ""} />
        </div>
        <CurrentPolicy policy={p} />
        <OwnRecordsOnly><ChangeForm brandId={brand} onDone={policy.refresh} /></OwnRecordsOnly>
        <PlatformRules key={brand} brandId={brand} />
        <RegistriesPanel mode="connected-sandbox" brandId={brand} />
        {p.versions.length > 0 && (
          <section className="card" data-testid="policy-versions">
            <div className="card-head">
              <div>
                <h2>Version history</h2>
                <p>Append-only. A rejected version is reverted by appending its parent&apos;s rules again.</p>
              </div>
            </div>
            <div className="card-body table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Version</th>
                    <th scope="col">Change</th>
                    <th scope="col">Rules</th>
                    <th scope="col">Hash</th>
                    <th scope="col">Recorded</th>
                    <th scope="col"><span className="sr-only">Impacts</span></th>
                  </tr>
                </thead>
                <tbody>
                  {p.versions.map((v) => (
                    <tr key={v.policy_id} data-testid="policy-version-row">
                      <th scope="row">v{v.version}</th>
                      <td>
                        {humanize(v.change_kind)} · {v.summary}
                      </td>
                      <td>{v.rules.length}</td>
                      <td>
                        <code title={v.policy_sha256}>{shortId(v.policy_sha256)}</code>
                      </td>
                      <td className="nowrap">
                        <time dateTime={v.created_at}>{formatUtc(v.created_at)}</time>
                      </td>
                      <td>
                        <button type="button" className="btn btn-sm" onClick={() => setShown(v.policy_id)} aria-pressed={selected?.policy_id === v.policy_id}>
                          Impacts
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
        {selected && <Impacts key={selected.policy_id} brandId={brand} version={selected} />}
      </div>
    </>
  );
}

export function PolicyView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <Notice tone="warn">Brand policy versions are stored by the system. Offline Demo Mode has no policy to show.</Notice>
        <RegistriesPanel mode={mode} brandId="" />
      </>
    );
  }
  return <ConnectedPolicy />;
}
