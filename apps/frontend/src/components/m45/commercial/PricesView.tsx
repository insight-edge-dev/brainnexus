"use client";

/**
 * /platform/commercial/prices: what a credit costs, how many credits each kind of piece uses, and what each plan contains
 * (Mission 45, T34, T37, T38). Every figure is entered by a named person; an earlier version never changes. A figure is an
 * example until the owner decides it.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { AddOn, PlanWithTerms, PlansWithTerms, PriceVersion, PriceVersions } from "../../../contracts/generated";
import { commercialApi, dayOf, rupees, rupeesOfPaisa, typedOf, unitsOf } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { formatUtc, platformLabel } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { LoadingState } from "../../ui/primitives";
import { AskDialog, Card, CommercialPage, DataTable, Example, PERSON, REASON, SwitchedOff, type Ask, type Values } from "./kit";
import { SecondPerson } from "./SecondPerson";

const STATUS: Ask = { name: "status", label: "These figures are", kind: "select", options: [["EXAMPLE", "Only an example"], ["OWNER_SET", "Decided by the owner"]] };
const credits = (name: string, label: string, optional = false): Ask => ({ name, label, kind: "number", optional, check: (v) => (unitsOf(v, 6) !== null && !v.trim().startsWith("-") ? null : "Write a number of credits.") });
const rupeeAsk = (name: string, label: string, hint?: string): Ask => ({ name, label, kind: "number", optional: true, hint, check: (v) => (unitsOf(v, 2) !== null && !v.trim().startsWith("-") ? null : "Write rupees, for example 4999 or 4999.50.") });
const PLATFORMS = ["whatsapp", "youtube", "instagram", "facebook", "linkedin", "x", "telegram", "website"] as const;

export function PricesView({ mode }: { mode: ApiMode }) {
  const [asking, setAsking] = useState<PriceVersion | "new" | null>(null);
  return (
    <CommercialPage<PriceVersions>
      mode={mode}
      eyebrow="Commercial"
      title="Prices and plans"
      subtitle="What a credit costs, what a piece uses, and what each plan contains. Running periods keep what was agreed."
      load={commercialApi.prices}
      loadingLabel="Reading the prices…"
    >
      {(r, put) => {
        const last = r.items[0]?.version ?? 0;
        const now = r.items.find((p) => p.in_force);
        const base = now ?? r.items[0];
        return (
          <>
            <SwitchedOff />
            <Card
              title="Price of a credit"
              testId="prices"
              note={now ? `Version ${now.version} counts now. A new one counts after a second person approved it. A credit is a unit of this application, not of a provider.` : "Nobody has entered a price yet. Without one no subscription can start."}
              actions={
                <button type="button" className="btn btn-primary" data-testid="price-add" onClick={() => setAsking("new")}>
                  Enter a new price
                </button>
              }
            >
              <DataTable
                testId="price-table"
                caption="Versions of the price"
                empty="No price was entered yet."
                head={["Version", "One credit", "Our own cost", "Credits for one piece", "Counts from", "Entered by", ""]}
                rows={r.items.map((p) => ({
                  key: String(p.version),
                  cells: [
                    <span key="v">
                      <strong>{p.version}</strong> {p.in_force ? <span className="badge badge-ok">In use</span> : null} <Example on={p.status === "EXAMPLE"} />
                      {p.rolls_back_to ? <div className="cell-sub">as version {p.rolls_back_to}</div> : null}
                      <SecondPerson s={p.second} what={`version ${p.version} of the price`} onDone={async () => put(await commercialApi.prices())} />
                    </span>,
                    rupees(p.credit_price_micropaisa),
                    <span key="b">
                      {p.credit_basis_micropaisa === null ? "not entered" : rupees(p.credit_basis_micropaisa)}
                      {p.spread_micropaisa !== null ? <div className="cell-sub">difference {rupees(p.spread_micropaisa)}</div> : null}
                    </span>,
                    <span key="c">
                      {Object.entries(p.charges).map(([k, n]) => (
                        <div key={k} className="small">
                          {k === r.extra_key ? `Extra work for a piece: up to ${n} percent of its credits` : `${r.pipelines[k] ?? r.work[k] ?? k}: ${creditsText(n)}`}
                        </div>
                      ))}
                      {Object.keys(r.work).some((k) => !(k in p.charges)) ? (
                        <div className="cell-sub" data-testid="price-missing">
                          No price, so it cannot be ordered: {Object.entries(r.work).filter(([k]) => !(k in p.charges)).map(([, name]) => name).join("; ")}
                        </div>
                      ) : null}
                    </span>,
                    formatUtc(p.effective_from),
                    <span key="w">
                      {p.person_name}
                      <div className="cell-sub">{p.reason}</div>
                    </span>,
                    p.in_force ? null : (
                      <button key="a" type="button" className="btn btn-sm" data-testid="price-back" onClick={() => setAsking(p)}>
                        Use these figures again
                      </button>
                    ),
                  ],
                }))}
              />
              <p className="card-body small muted">The difference is the price less our own cost of one credit. It is not a profit: overheads, taxes, fees and refunds are not in it.</p>
            </Card>
            <Terms mode={mode} />
            {asking === "new" ? (
              <AskDialog
                title="Enter a new price"
                confirmLabel="Save as a new version"
                testId="price-dialog"
                onClose={() => setAsking(null)}
                initial={base ? { price: typedOf(base.credit_price_micropaisa, 8), basis: typedOf(base.credit_basis_micropaisa, 8), ...Object.fromEntries(Object.entries(base.charges).map(([k, n]) => [`c:${k}`, k === r.extra_key ? String(n) : typedOf(n, 6)])) } : {}}
                asks={[
                  { name: "price", label: "Price of one credit in rupees", kind: "number", check: (v) => ((unitsOf(v, 8) ?? 0) > 0 ? null : "Write an amount above zero.") },
                  { name: "basis", label: "Our own cost of one credit in rupees", kind: "number", optional: true, hint: "Only this page shows it.", check: (v) => ((unitsOf(v, 8) ?? 0) > 0 ? null : "Write an amount above zero.") },
                  ...Object.entries(r.pipelines).map(([k, name]): Ask => ({ name: `c:${k}`, label: `Credits for one: ${name}`, kind: "number", check: (v) => ((unitsOf(v, 6) ?? 0) > 0 ? null : "More than zero credits.") })),
                  ...Object.entries(r.work).map(([k, name]): Ask => ({ name: `c:${k}`, label: `Credits: ${name}`, kind: "number", optional: true, hint: "Work outside a finished piece. Empty: it cannot be ordered.", check: (v) => ((unitsOf(v, 6) ?? 0) > 0 ? null : "More than zero credits, or empty.") })),
                  { name: `c:${r.extra_key}`, label: "Extra work for a piece, percent of its credits", kind: "number", optional: true, hint: "How much more a piece may use when somebody orders something again for it. Empty: nothing.", check: (v) => (/^\d+$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= 100 ? null : "A whole number from 1 to 100, or empty.") },
                  { name: "start", label: "Counts from", kind: "datetime", optional: true, hint: "Your local time. Empty: from now on." },
                  STATUS,
                  PERSON,
                  REASON,
                ]}
                onSubmit={async (v) =>
                  put(
                    await commercialApi.addPrice({
                      status: v.status as "EXAMPLE",
                      credit_price_micropaisa: unitsOf(v.price, 8),
                      credit_basis_micropaisa: v.basis.trim() ? unitsOf(v.basis, 8) : null,
                      charges: Object.fromEntries([
                        ...[...Object.keys(r.pipelines), ...Object.keys(r.work)].filter((k) => v[`c:${k}`]?.trim()).map((k) => [k, unitsOf(v[`c:${k}`], 6)!]),
                        ...(v[`c:${r.extra_key}`]?.trim() ? [[r.extra_key, Number(v[`c:${r.extra_key}`])]] : []),
                      ]),
                      effective_from: v.start ? new Date(v.start).toISOString() : null,
                      rolls_back_to: null,
                      person_name: v.person_name.trim(),
                      reason: v.reason.trim(),
                      expected_version: last,
                    }),
                  )
                }
              />
            ) : asking ? (
              <AskDialog
                title={`Use the figures of version ${asking.version} again?`}
                confirmLabel="Save as a new version"
                testId="price-back-dialog"
                onClose={() => setAsking(null)}
                asks={[PERSON, REASON]}
                onSubmit={async (v) => put(await commercialApi.addPrice({ status: asking.status, rolls_back_to: asking.version, person_name: v.person_name.trim(), reason: v.reason.trim(), expected_version: last }))}
              >
                <p>A new version with the same figures counts from now on. The versions in between stay in the list.</p>
              </AskDialog>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

const LIMIT_WORD: Record<string, string> = { max_brands: "brands", max_accounts: "accounts", max_automations: "automations", max_concurrent_runs: "pieces at the same time" };
const addOnText = (a: AddOn) => `${a.name}: ${a.kind === "credits" ? creditsText(a.amount) : `${a.amount} more ${LIMIT_WORD[a.kind] ?? a.kind}`}, ${rupeesOfPaisa(a.price_paisa)}`;

function Terms({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => commercialApi.plans(), []);
  const r = useSandbox<PlansWithTerms>(mode, load);
  const [newest, setNewest] = useState<PlansWithTerms | null>(null);
  const [plan, setPlan] = useState<PlanWithTerms | null>(null);
  const [seen, setSeen] = useState<string | null>(null);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="terms-error" />;
  const d = newest ?? r.state.data;
  if (!d) return <LoadingState label="Reading the plans…" rows={1} />;
  const pipelines = d.pipelines; // what a plan can include; more than what every price has to name: an article may have none
  return (
    <Card
      title="What each plan contains"
      testId="terms"
      note={
        <>
          The limits of a plan are kept under <Link href="/platform/plans">Plans</Link>. A change here counts for new subscriptions and for the next period of a plan change.
        </>
      }
    >
      <DataTable
        testId="terms-table"
        caption="Terms of the plans"
        empty="There is no plan yet. Add one under Plans first."
        head={["Plan", "Price", "Credits", "Trial and grace", "Included", ""]}
        rows={d.items.map((x) => {
          const t = x.terms?.terms;
          return {
            key: x.plan_id,
            cells: [
              <span key="n">
                <strong>{x.name}</strong> {x.active ? null : <span className="badge badge-neutral">Switched off</span>} <Example on={x.terms?.status === "EXAMPLE"} />
                <div className="cell-sub">{x.terms ? `terms version ${x.terms.version}, ${x.terms.person_name}, ${dayOf(x.terms.recorded_at)}` : "no terms yet"}</div>
                {x.history.filter((h) => h.second.state === "waiting").map((h) => (
                  <div key={h.version} className="cell-sub">
                    New version {h.version} from {h.person_name}: {rupeesOfPaisa(h.terms.price_month_paisa)} and {creditsText(h.terms.credits_month_microcredits)} a month
                    <SecondPerson s={h.second} what={`version ${h.version} of the terms of ${x.name}`} onDone={async () => setNewest(await commercialApi.plans())} />
                  </div>
                ))}
              </span>,
              t ? (
                <span key="p">
                  {rupeesOfPaisa(t.price_month_paisa)} a month
                  <div className="cell-sub">{rupeesOfPaisa(t.price_year_paisa)} a year</div>
                </span>
              ) : (
                "—"
              ),
              t ? (
                <span key="c">
                  {creditsText(t.credits_month_microcredits)} a month
                  <div className="cell-sub">
                    {creditsText(t.credits_year_microcredits)} a year. Unused ones {t.unused_credits === "stay" ? "stay" : "end with the period"}.
                  </div>
                </span>
              ) : (
                "—"
              ),
              t ? (
                <span key="t">
                  {t.trial_days ? `${t.trial_days} days with ${creditsText(t.trial_microcredits ?? 0)}` : "no trial"}
                  <div className="cell-sub">{t.grace_days ? `${t.grace_days} days of grace when a payment is late` : "no grace"}</div>
                </span>
              ) : (
                "—"
              ),
              t ? (
                <span key="i">
                  {t.pipelines ? t.pipelines.map((k) => pipelines[k] ?? k).join(", ") : "all kinds of content"}
                  <div className="cell-sub">{t.platforms ? t.platforms.map(platformLabel).join(", ") : "all platforms"}</div>
                  {(t.add_ons ?? []).map((a) => (
                    <div key={a.add_on_id} className="cell-sub">
                      Extra: {addOnText(a)}
                    </div>
                  ))}
                </span>
              ) : (
                "—"
              ),
              <span key="b" className="btn-row">
                <button type="button" className="btn btn-sm" data-testid="terms-edit" onClick={() => setPlan(x)}>
                  {x.terms ? "New version" : "Enter the terms"}
                </button>
                {x.history.length > 1 ? (
                  <button type="button" className="btn btn-sm" aria-expanded={seen === x.plan_id} data-testid="terms-history" onClick={() => setSeen(seen === x.plan_id ? null : x.plan_id)}>
                    Earlier versions
                  </button>
                ) : null}
              </span>,
            ],
          };
        })}
      />
      {seen ? (
        <DataTable
          testId="terms-old"
          caption="Earlier terms"
          head={["Version", "Price", "Credits a month", "Entered by", "Reason"]}
          rows={(d.items.find((x) => x.plan_id === seen)?.history ?? []).map((h) => ({ key: String(h.version), cells: [h.version, rupeesOfPaisa(h.terms.price_month_paisa), creditsText(h.terms.credits_month_microcredits), `${h.person_name}, ${formatUtc(h.recorded_at)}`, h.reason] }))}
        />
      ) : null}
      {plan ? <TermsDialog plan={plan} pipelines={pipelines} onClose={() => setPlan(null)} onSaved={setNewest} /> : null}
    </Card>
  );
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 38);
const EXTRA = [["credits", "credits"], ["max_brands", "more brands"], ["max_accounts", "more accounts"], ["max_automations", "more automations"], ["max_concurrent_runs", "more pieces at the same time"]] as const;

function TermsDialog({ plan, pipelines, onClose, onSaved }: { plan: PlanWithTerms; pipelines: Record<string, string>; onClose: () => void; onSaved: (r: PlansWithTerms) => void }) {
  const t = plan.terms?.terms;
  const [extras, setExtras] = useState<AddOn[]>(t?.add_ons ?? []);
  const [x, setX] = useState({ name: "", kind: "credits", amount: "", price: "" });
  const amount = x.kind === "credits" ? unitsOf(x.amount, 6) : unitsOf(x.amount, 0);
  const price = x.price.trim() ? unitsOf(x.price, 2) : null;
  const xid = slug(x.name);
  const ready = x.name.trim().length >= 3 && xid.length >= 2 && (amount ?? 0) > 0 && (!x.price.trim() || (price !== null && price >= 0)) && !extras.some((a) => a.add_on_id === xid);
  const days = (name: string, label: string, max: number): Ask => ({ name, label, kind: "number", check: (v) => (/^\d{1,2}$/.test(v.trim()) && Number(v) <= max ? null : `A whole number from 0 to ${max}.`) });
  const initial: Values = {
    month: typedOf(t?.price_month_paisa, 2),
    year: typedOf(t?.price_year_paisa, 2),
    cm: typedOf(t?.credits_month_microcredits, 6),
    cy: typedOf(t?.credits_year_microcredits, 6),
    trial: String(t?.trial_days ?? 0),
    tc: typedOf(t?.trial_microcredits ?? 0, 6),
    grace: String(t?.grace_days ?? 0),
    unused: t?.unused_credits ?? "end",
    ...Object.fromEntries(Object.keys(pipelines).map((k) => [`p:${k}`, !t?.pipelines || t.pipelines.includes(k) ? "yes" : ""])),
    ...Object.fromEntries(PLATFORMS.map((k) => [`f:${k}`, !t?.platforms || t.platforms.includes(k) ? "yes" : ""])),
  };
  const box = (prefix: string, keys: readonly string[], name: (k: string) => string, v: Values, set: (n: string, val: string) => void) => (
    <div className="row">
      {keys.map((k) => (
        <label key={k} className="check-row">
          <input type="checkbox" checked={v[`${prefix}${k}`] === "yes"} data-testid={`terms-${prefix}${k}`} onChange={(e) => set(`${prefix}${k}`, e.target.checked ? "yes" : "")} /> {name(k)}
        </label>
      ))}
    </div>
  );
  return (
    <AskDialog
      title={`Terms of ${plan.name}`}
      confirmLabel="Save as a new version"
      testId="terms-dialog"
      onClose={onClose}
      initial={initial}
      check={(v) =>
        !Object.keys(pipelines).some((k) => v[`p:${k}`]) ? "Choose at least one kind of content." : !PLATFORMS.some((k) => v[`f:${k}`]) ? "Choose at least one platform." : (unitsOf(v.tc, 6) ?? 0) > 0 && v.trial.trim() === "0" ? "Credits for a trial need days of trial." : x.name.trim() ? "Add the extra that you typed, or empty its name." : null
      }
      asks={[
        rupeeAsk("month", "Price a month in rupees", "Empty: not decided"),
        rupeeAsk("year", "Price a year in rupees", "Empty: not decided"),
        credits("cm", "Credits a month"),
        credits("cy", "Credits a year"),
        days("trial", "Days of trial", 90),
        credits("tc", "Credits in the trial"),
        days("grace", "Days of grace when a payment is late", 60),
        { name: "unused", label: "Unused credits", kind: "select", options: [["end", "End with the period"], ["stay", "Stay"]] },
        STATUS,
        PERSON,
        REASON,
      ]}
      onSubmit={async (v) => {
        const kinds = Object.keys(pipelines).filter((k) => v[`p:${k}`]);
        const places = PLATFORMS.filter((k) => v[`f:${k}`]);
        onSaved(
          await commercialApi.setTerms(plan.plan_id, {
            terms: {
              price_month_paisa: v.month.trim() ? unitsOf(v.month, 2) : null,
              price_year_paisa: v.year.trim() ? unitsOf(v.year, 2) : null,
              credits_month_microcredits: unitsOf(v.cm, 6)!,
              credits_year_microcredits: unitsOf(v.cy, 6)!,
              trial_days: Number(v.trial),
              trial_microcredits: unitsOf(v.tc, 6)!,
              grace_days: Number(v.grace),
              unused_credits: v.unused,
              pipelines: kinds.length === Object.keys(pipelines).length ? null : kinds,
              platforms: places.length === PLATFORMS.length ? null : [...places],
              add_ons: extras,
            },
            status: v.status as "EXAMPLE",
            person_name: v.person_name.trim(),
            reason: v.reason.trim(),
            expected_version: plan.history[0]?.version ?? 0,
          }),
        );
      }}
    >
      {(v, set) => (
        <>
          <div className="field">
            <span className="field-label">Kinds of content in this plan</span>
            {box("p:", Object.keys(pipelines), (k) => pipelines[k], v, set)}
          </div>
          <div className="field">
            <span className="field-label">Platforms in this plan</span>
            {box("f:", PLATFORMS, platformLabel, v, set)}
          </div>
          <div className="field">
            <span className="field-label">Extras that a client can add</span>
            {extras.map((a) => (
              <div key={a.add_on_id} className="row small">
                <span>{addOnText(a)}</span>
                <button type="button" className="btn btn-sm" onClick={() => setExtras(extras.filter((y) => y !== a))}>
                  Remove
                </button>
              </div>
            ))}
            <div className="form-grid">
              <input className="input" aria-label="Name of the extra" placeholder="Name of the extra" maxLength={120} value={x.name} data-testid="extra-name" onChange={(e) => setX({ ...x, name: e.target.value })} />
              <select className="select" aria-label="What it adds" value={x.kind} data-testid="extra-kind" onChange={(e) => setX({ ...x, kind: e.target.value })}>
                {EXTRA.map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
              <input className="input" aria-label="How many" placeholder="How many" inputMode="decimal" value={x.amount} data-testid="extra-amount" onChange={(e) => setX({ ...x, amount: e.target.value })} />
              <input className="input" aria-label="Price in rupees" placeholder="Price in rupees (empty: not decided)" inputMode="decimal" value={x.price} data-testid="extra-price" onChange={(e) => setX({ ...x, price: e.target.value })} />
            </div>
            <div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!ready}
                data-testid="extra-add"
                onClick={() => {
                  setExtras([...extras, { add_on_id: xid, name: x.name.trim(), kind: x.kind, amount: amount!, price_paisa: price }]);
                  setX({ name: "", kind: "credits", amount: "", price: "" });
                }}
              >
                Add this extra
              </button>
            </div>
          </div>
        </>
      )}
    </AskDialog>
  );
}
