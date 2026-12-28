"use client";

/** What can make speech, presenters, clips and graphics, at what price; the speech models; the money and test mode state. */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { TestModeOut } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { languageText, priceText, providerName, studioApi, usdText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { useConsole } from "./desk";
import { Reasons, type Desk } from "./parts";

function Budget({ desk }: { desk: Desk }) {
  const { tenant } = desk.at;
  const load = useCallback(() => studioApi.testMode(tenant), [tenant]);
  const t = useSandbox<TestModeOut>(desk.mode, load);
  const [ask, setAsk] = useState(false);
  const a = useAction();
  const limit = usePropertyLimit(desk.mode, WHOLE_BRAND);
  return (
    <section className="card" aria-label="Budget and test mode">
      <div className="card-head"><h2>Budget and test mode</h2></div>
      <div className="card-body stack">
        <SectionGate state={t.state} retry={t.retry} what="Budget and test mode" testId="test-mode" rows={1}>
          {(d) => (
            <div className="stack" data-testid="test-mode" data-mode={d.mode} data-ready={d.ready}>
              <div className="as-line">
                <span><strong>{d.mode === "none" ? "Real generation is closed" : d.ready ? "Real test generation is open" : "Real test generation is prepared, not open"}</strong></span>
                <span className={`badge badge-${d.ready ? "ok" : "neutral"}`}>{d.label}</span>
              </div>
              {d.closed_because ? <p className="small">{d.closed_because}</p> : null}
              {d.stopped ? <p className="small" data-testid="test-stopped">Stopped {formatUtc(d.stopped.stopped_at)}: {d.stopped.reason}</p> : null}
              {d.total_limit_microcredits !== null ? (
                <>
                  <dl className="as-total">
                    <div><dt>Limit</dt><dd>{usdText(d.total_limit_microcredits)}</dd></div>
                    {d.total_spent_microcredits !== null ? <div><dt>Spent</dt><dd>{usdText(d.total_spent_microcredits)}</dd></div> : null}
                    {d.total_reserved_microcredits !== null ? <div><dt>Reserved</dt><dd>{usdText(d.total_reserved_microcredits)}</dd></div> : null}
                    <div><dt>Left</dt><dd>{usdText(d.total_remaining_microcredits)}</dd></div>
                  </dl>
                  <ul className="as-plain">
                    {d.providers.map((p) => (
                      <li key={p.provider_id} className="as-right" data-testid="test-provider" data-ready={p.ready}>
                        <div className="as-line"><strong>{providerName(p.provider_id)}</strong><span className={`badge badge-${p.ready ? "ok" : "neutral"}`}>{p.ready ? "Open" : "Closed"}</span></div>
                        <span className="small muted">{usdText(p.spent_microcredits)} of {usdText(p.limit_microcredits)} spent, {usdText(p.reserved_microcredits)} reserved, {p.requests_used} request{p.requests_used === 1 ? "" : "s"}{p.max_requests ? ` of ${p.max_requests}` : ""}{p.expires_at ? `, until ${formatUtc(p.expires_at)}` : ""}</span>
                        <Reasons items={p.reasons} />
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="small muted">No limit has been authorized for this client. Simulated work needs none.</p>
              )}
              <p className="small muted">Checked {formatUtc(d.read_at)}.{d.providers.length ? ` Prices: ${RATES[d.rate_verification] ?? d.rate_verification.toLowerCase().replace(/_/g, " ")}.` : ""}</p>
              {d.mode !== "none" && !d.stopped ? <span><button type="button" className="btn btn-danger btn-sm" disabled={!!limit} onClick={() => setAsk(true)} data-testid="test-stop">Stop all real generation now</button></span> : null}
              <RoleNote reason={d.mode !== "none" && !d.stopped ? limit : null} testId="test-stop-limit" />
              <ActionStatus a={a} testId="test-stop" />
            </div>
          )}
        </SectionGate>
        <p className="small"><Link href={desk.admin ? "/platform/clients" : "/plan"}>{desk.admin ? "Client credits and limits" : "Plan and credits"}</Link></p>
      </div>
      {ask ? <ReasonDialog title="Stop all real generation" confirmLabel="Stop now" tone="danger" busy={a.busy} onCancel={() => setAsk(false)} testId="test-stop-reason" onConfirm={(r) => void a.run(async () => (await studioApi.stopTestMode(tenant, r), t.refresh(), "Real generation is stopped.")).then(() => setAsk(false))}><p>No new paid request can start for this client. Only the owner can open it again. Simulated work goes on.</p></ReasonDialog> : null}
    </section>
  );
}

const RATES: Record<string, string> = { OWNER_VERIFIED_INDEPENDENT_PENDING: "checked by the owner, a second person has not checked them yet" };
const PART: Record<string, string> = { script: "Script", narration: "Speech", presenter: "Presenter", broll: "Clips and pictures", b_roll: "Clips and pictures", motion: "Moving graphics", text: "Text", image: "Pictures", picture: "Pictures", artwork: "Pictures", compose: "Assembly" };
const ACCOUNT: Record<string, string> = { LISTED: "in the account", NOT_LISTED: "not in the account", NEEDS_ACCESS: "the account needs access", NOT_READ: "account not read" };

export function EnginesSection({ desk }: { desk: Desk }) {
  const ours = useConsole();
  return (
    <div className="stack">
      {!desk.viewer && (desk.at.tenant || !desk.admin) ? <Budget desk={desk} /> : null}
      {ours ? <EngineLists desk={desk} /> : null}
    </div>
  );
}

/** What the platform can use and what it costs: only the platform's own people are answered. */
function EngineLists({ desk }: { desk: Desk }) {
  const le = useCallback(() => studioApi.engines(), []);
  const engines = useSandbox(desk.mode, le);
  const lm = useCallback(() => studioApi.speechModels(), []);
  const models = useSandbox(desk.mode, lm);
  return (
    <>
      <section className="card" aria-label="Speech models">
        <div className="card-head"><h2>Speech models</h2></div>
        <div className="card-body stack">
          <SectionGate state={models.state} retry={models.retry} what="Speech models" testId="models" rows={1}>
            {(d) => (
              <div className="stack" data-testid="models">
                <p className="small muted">{d.automatic} {d.read_at ? `Account read ${formatUtc(d.read_at)}.` : "The account has not been read; details come from the documentation."}</p>
                <ul className="as-plain">
                  {d.items.map((m) => (
                    <li key={m.model_id} className="as-right" data-testid="model" data-usable={m.usable}>
                      <div className="as-line"><strong>{m.name}</strong><span className={`badge badge-${m.usable ? "ok" : "neutral"}`}>{m.usable ? "Can be used" : "Not usable now"}</span></div>
                      <span>{m.good_for}</span>
                      <span className="small muted">{m.languages.map(languageText).slice(0, 6).join(", ")}{m.languages.length > 6 ? ` and ${m.languages.length - 6} more languages` : ""} · up to {m.max_characters.toLocaleString("en-US")} characters · {m.credits_per_character === null ? "credits not known" : `${m.credits_per_character} credit${m.credits_per_character === 1 ? "" : "s"} per character`} · {priceText(m.price)} · {ACCOUNT[m.account] ?? m.account}</span>
                      {m.why_not ? <span className="small">{m.why_not}</span> : null}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </SectionGate>
        </div>
      </section>
      <section className="card" aria-label="Engines">
        <div className="card-head"><h2>Engines</h2></div>
        <div className="card-body stack">
          <SectionGate state={engines.state} retry={engines.retry} what="Engines" testId="engines" rows={1}>
            {(d) => (
              <ul className="as-plain" data-testid="engines">
                {d.items.map((e) => (
                  <li key={`${e.part}-${e.key}`} className="as-right" data-testid="engine" data-engine={e.key}>
                    <div className="as-line"><strong>{e.label}</strong><span className="small muted">{PART[e.part] ?? e.part} · {providerName(e.provider_id)}</span></div>
                    <dl className="kv"><Kv label="Price" value={priceText(e.price)} />{e.price.source ? <Kv label="Where it is from" value={e.price.source} /> : null}</dl>
                    {e.note ? <span className="small muted">{e.note}</span> : null}
                    {e.needed_for_real.length ? <><span className="small">Needed for real generation:</span><Reasons items={e.needed_for_real} /></> : null}
                  </li>
                ))}
              </ul>
            )}
          </SectionGate>
        </div>
      </section>
    </>
  );
}
