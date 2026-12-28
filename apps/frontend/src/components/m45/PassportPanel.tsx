"use client";

/**
 * Mission 45 (T08): the passport of a finished piece in plain words. It lists what the piece consists of, the checks (one that is not
 * fine is never made good by another), which version the approval is about, and where it went. Any change makes a new version.
 */
import { useCallback, useId } from "react";
import type { PassportApproval, PassportCheck, PassportView } from "../../contracts/generated";
import { formatUtc, humanize, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { CHECK_TEXT, openChecks, passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";

export function CheckList({ checks, testId }: { checks: readonly PassportCheck[]; testId: string }) {
  return (
    <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.6rem" }} data-testid={testId}>
      {checks.map((c) => (
        <li key={c.key} data-check={c.key} data-state={c.state}>
          <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
            <span className={`badge ${CHECK_TEXT[c.state].badge}`}>{CHECK_TEXT[c.state].label}</span>
            <strong className="small">{c.label}</strong>
          </span>
          {c.reasons.map((r) => (
            <span key={r} className="small muted" style={{ display: "block" }}>
              {r}
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}

const VERDICT: Record<string, string> = {
  SUPPORTED: "supported",
  PROHIBITED: "not allowed",
  UNSUPPORTED: "not supported",
  CONTRADICTED: "contradicted",
  UNVERIFIED: "not checked",
};
type Claim = { claim_id?: string; verdict?: string; sources?: string[] };

/** The knowledge entries the piece was written from and each statement that was compared with them. */
function Proof({ d }: { d: PassportView }) {
  const part = (key: string) => d.components.find((c) => c.key === key)?.detail ?? {};
  const entries = (part("sources").memory_ids as string[] | undefined) ?? [];
  const claims = (part("claims").claims as Claim[] | null | undefined) ?? [];
  if (!entries.length && !claims.length) return null;
  return (
    <details data-testid="passport-proof">
      <summary className="small">Where the statements come from</summary>
      {entries.length ? (
        <p className="small" style={{ margin: "0.5rem 0" }}>
          Approved knowledge entries: {entries.map((m) => <code key={m} title={m} style={{ marginRight: "0.4rem" }}>{shortId(m, 8)}</code>)}
        </p>
      ) : null}
      {claims.length ? (
        <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
          {claims.map((c, i) => (
            <li key={c.claim_id ?? i} data-testid="passport-claim">
              Statement <code title={c.claim_id}>{shortId(c.claim_id ?? "", 8)}</code>: {VERDICT[c.verdict ?? ""] ?? humanize(c.verdict ?? "not reported")}
              {c.sources?.length ? ` (${c.sources.length} source${c.sources.length === 1 ? "" : "s"})` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </details>
  );
}

const APPROVAL: Record<PassportApproval["state"], string> = {
  open: "Nobody has decided about this piece yet.",
  rejected: "This version was refused.",
  changed: "The piece changed after its approval, so the approval does not count any more.",
  covers: "The approval is about exactly this piece.",
  older: "This piece was approved before passports existed. The approval covers its words and files, not the other parts.",
};
const STOPPED: Record<string, string> = {
  CORRECTION_OPEN: "A correction is open, so nothing goes out.",
  PASSPORT_CHANGED: "The piece is not the approved one any more.",
  NEWS_TAKEN_BACK: "The approval of the news it reports was taken back, so it does not go out.",
  NEWS_NOT_APPROVED: "No approval is recorded for the news it reports, so it does not go out.",
  NEWS_RAN_OUT: "The news it reports ran out, so it does not go out.",
};

export function PassportPanel({ mode, contentId, tenant, stamp }: { mode: ApiMode; contentId: string; tenant: string | null; stamp: string }) {
  // `stamp` changes when the piece was decided or made again: the passport is then read again.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => passportApi.passport(contentId, tenant), [contentId, tenant, stamp]);
  const s = useSandbox<PassportView>(mode, load);
  const a = useAction();
  return (
    <div className="card" data-testid="passport">
      <div className="card-head">
        <h2>Passport</h2>
        <span className="small muted">Everything this piece consists of. An approval counts only for exactly this.</span>
      </div>
      <SectionGate state={s.state} retry={s.retry} what="Passport" testId="passport-state">
        {(d) => (
          <div className="card-body stack">
            {!d.finished ? (
              <EmptyState title="Not finished yet" testId="passport-empty">
                The passport is made when the piece is finished and waits for its approval.
              </EmptyState>
            ) : (
              <>
                {d.approval ? (
                  <div data-testid="passport-approval" data-state={d.approval.state}>
                    <Notice tone={d.approval.state === "covers" ? "ok" : d.approval.state === "changed" || d.approval.state === "rejected" ? "warn" : "info"}>
                      {APPROVAL[d.approval.state]}
                      {d.approval.passport_version ? ` It was given for version ${d.approval.passport_version}.` : ""}
                      {d.approval.stopped_by ? ` ${STOPPED[d.approval.stopped_by] ?? "It cannot go out at the moment."}` : ""}
                      {d.approval.confirmed.length ? ` The person who approved it confirmed: ${d.approval.confirmed.join(", ")}.` : ""}
                    </Notice>
                  </div>
                ) : null}
                {d.changed.length ? (
                  <Notice tone="warn">
                    <span data-testid="passport-changed">Changed since the last recorded version: {d.changed.join(", ")}.</span>
                  </Notice>
                ) : null}
                {d.offers.map((o) => (
                  <Notice key={o}>{o}</Notice>
                ))}
                <h3 className="small" style={{ margin: 0 }}>Checks</h3>
                <CheckList checks={d.checks} testId="passport-checks" />
                <h3 className="small" style={{ margin: 0 }}>What it consists of</h3>
                <div className="table-wrap fits">
                  <table className="compact data-table" data-testid="passport-components">
                    <thead>
                      <tr>
                        <th scope="col">Part</th>
                        <th scope="col">Now</th>
                        <th scope="col">Fingerprint</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.components.map((c) => (
                        <tr key={c.key} data-part={c.key} data-present={c.present}>
                          <th scope="row">{c.label}</th>
                          <td data-label="Now"><span className={c.present ? undefined : "muted"}>{c.summary}</span></td>
                          <td data-label="Fingerprint" title={c.sha256}><span className="mono">{shortId(c.sha256, 8)}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Proof d={d} />
                <div>
                  <button
                    type="button"
                    className="btn"
                    disabled={!d.can_record || (d.is_recorded && !d.offers.length) || a.busy}
                    data-testid="passport-record"
                    onClick={() =>
                      void a.run(async () => {
                        const r = await passportApi.record(contentId, d.passport_sha256 as string);
                        s.refresh();
                        return `Recorded as version ${r.recorded_version}.`;
                      })
                    }
                  >
                    {a.busy ? "Working…" : d.is_recorded ? `Recorded as version ${d.recorded_version}` : "Record this version"}
                  </button>
                  <RoleNote reason={d.why_not} testId="passport-why-not" />
                </div>
                <ActionStatus a={a} testId="passport-action" />
              </>
            )}
            {d.publications.length ? (
              <div data-testid="passport-publications">
                <strong className="small">Where it went</strong>
                <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
                  {d.publications.map((p) => (
                    <li key={p.job_id} data-practice={p.practice}>
                      {humanize(p.platform)}: {humanize(p.state)}
                      {p.practice ? " (practice, not a publication)" : !p.exact ? " (another version than the approved one now)" : p.has_receipt ? ", confirmed by the platform" : ""} · {formatUtc(p.at)}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {d.history.length ? (
              <details>
                <summary className="small">Recorded versions ({d.history.length})</summary>
                <ol className="small" reversed style={{ margin: "0.5rem 0 0", paddingLeft: "1.4rem" }} data-testid="passport-history">
                  {d.history.map((h) => (
                    <li key={h.version} value={h.version}>
                      {formatUtc(h.created_at)} · {h.changed.length ? `changed: ${h.changed.join(", ")}` : "first version"} <span className="mono muted">{shortId(h.passport_sha256, 8)}</span>
                    </li>
                  ))}
                </ol>
              </details>
            ) : null}
          </div>
        )}
      </SectionGate>
    </div>
  );
}

/** For the approval dialog: what stops a publication, and a box for each check a person has to look at. */
export function ApprovalChecks({ checks, confirmed, onChange }: { checks: readonly PassportCheck[]; confirmed: readonly string[]; onChange: (keys: string[]) => void }) {
  const id = useId();
  const { stops, look } = openChecks(checks);
  if (!stops.length && !look.length) return <p className="small muted" data-testid="approval-checks-fine">All checks of this piece are fine.</p>;
  return (
    <div className="stack" style={{ gap: "0.5rem" }} data-testid="approval-checks">
      {stops.length ? (
        <>
          <strong className="small">These checks are not fine. The piece cannot be approved for publication.</strong>
          <CheckList checks={stops} testId="approval-checks-stop" />
        </>
      ) : null}
      {look.length ? <strong className="small">Look at these yourself and confirm each one:</strong> : null}
      {look.map((c) => (
        <label key={c.key} className="row small" style={{ gap: "0.4rem", alignItems: "flex-start" }} htmlFor={`${id}-${c.key}`}>
          <input
            id={`${id}-${c.key}`}
            type="checkbox"
            checked={confirmed.includes(c.key)}
            onChange={(e) => onChange(e.target.checked ? [...confirmed, c.key] : confirmed.filter((k) => k !== c.key))}
            data-testid={`approval-check-${c.key}`}
          />
          <span>
            <strong>{c.label}</strong>
            {c.reasons.map((r) => (
              <span key={r} className="muted" style={{ display: "block" }}>
                {r}
              </span>
            ))}
          </span>
        </label>
      ))}
    </div>
  );
}
