"use client";

/**
 * /automations/[id]: one automation (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /automations/{id} (versions, schedules, mandatory controls) ·
 * POST /automations/{id}/versions/{v}/validate · /versions/{v}/approve (independent human; SELF_APPROVAL refused) ·
 * POST /automations/{id}/status (active|paused|archived, expected_version) · POST /automations/{id}/clone ·
 * POST /automations/{id}/schedules · POST /automations/schedules/{sid}/status ·
 * POST /automations/{id}/runs (Idempotency-Key per intent; trigger manual|test) · GET /automations/runs ·
 * POST /automations/runs/{rid}/cancel · /retry · POST /automations/scheduler/tick.
 * Mission 38: settings card (saves a new draft version) · GET/PATCH /automations/schedules/{sid} (Temporal state,
 * next fires, edit with expected_version) · GET /automations/runs?automation_id · run detail links · version diff.
 * Mission 40 PB: the publication approval policy the runs will meet (dual independent = two distinct humans) ·
 * GET /automations/{id}/budget (budget preflight) · GET/POST /automations/takeovers/{brand_id}[/take|/release]
 * (manual takeover) · cascade pause causes ("keep paused" makes it a human pause) · "started N min late".
 * Runs execute the existing production-run pipeline in mock mode on the backend; publication is always held.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useCallback, useId, useRef, useState } from "react";
import type { ScheduleIn, ScheduleProposalOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import {
  ERROR_TEXT,
  INTERVALS,
  accountsApi,
  automationHref,
  automationsApi,
  inWords,
  intentKey,
  microcredits,
  pauseCauseText,
  startDelayText,
  type AutomationDetail,
  type BudgetPreflight,
  type Catalog,
  type Issue,
  type RunRow,
  type TakeoverState,
  type ValidationOut,
} from "../../lib/multiclient-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, lengthText, reported } from "../../lib/reported";
import { issueText } from "../../lib/editor-issues";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { accountIneligible } from "../../lib/automation-settings";
import { WEEKDAYS, describeSpec, scheduleErrors } from "../../lib/schedule-form";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import { useTrail } from "../shell/Trail";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { SettingsCard } from "../m38/AutomationSettings";
import { ReviewMode } from "../m47/PieceReview";
import { SchedulePanel } from "../m38/ScheduleDetail";
import { VersionHistoryDiff } from "../m38/VersionDiff";
import { WHOLE_BRAND } from "../forms/shared";
import { TopicQueue } from "../topics/TopicQueue";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeOnNotFound, TimeZones, useAction, useWorkspaceScope, type WorkspaceScope } from "./common";

function Header({ a, tenant = null }: { a?: AutomationDetail; tenant?: string | null }) {
  return (
    <PageHeader
      eyebrow="Automation Studio"
      title={a ? a.name : "Automation"}
      subtitle="Versions, approval, schedules and runs. Every version is checked and needs the approval of an independent person before it runs. Real publishing is switched off."
      actions={
        a ? (
          <Link href={automationHref(a.automation_id, tenant, a.brand_id, "/editor")} className="btn btn-primary" data-testid="open-editor">
            Open workflow editor
          </Link>
        ) : undefined
      }
    />
  );
}

export function AutomationDetailView({ mode, automationId }: { mode: ApiMode; automationId: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Automation Studio" />
      </>
    );
  return <Connected mode={mode} automationId={automationId} />;
}

function Connected({ mode, automationId }: { mode: ApiMode; automationId: string }) {
  const scope = useWorkspaceScope(mode);
  const tp = scope.tenantParam;
  const ready = scope.settled;
  const load = useCallback(() => automationsApi.get(tp, automationId), [tp, automationId]);
  const auto = useSandbox<AutomationDetail>(ready ? mode : "offline-demo", load);
  const at = auto.state.data;
  useTrail(at ? [tp && { level: "client", label: tp, href: `/platform/clients/${encodeURIComponent(tp)}` }, { level: "brand", label: scope.brands.find((b) => b.brand_id === at.brand_id)?.name ?? at.brand_id }, { level: "workflow", label: at.name }] : []);
  return (
    <ResourceGate
      resources={[scope.ctx, auto]}
      header={
        <>
          <Header />
          <ScopeOnNotFound scope={scope} error={auto.state.error} />
        </>
      }
      loadingLabel="Loading the automation…"
      rows={2}
    >
      {() => <Body key={automationId} mode={mode} scope={scope} a={auto.state.data as AutomationDetail} refresh={auto.refresh} />}
    </ResourceGate>
  );
}

function Body({ mode, scope, a, refresh }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; refresh: () => void }) {
  const tp = scope.tenantParam;
  const roles = scope.roles;
  const author = roleBlock(roles, ROLE_REQUIREMENTS.automationAuthor) ?? a.not_yours ?? null;
  const [confirm, setConfirm] = useState<"active" | "paused" | "archived" | null>(null);
  const [cloning, setCloning] = useState(false);
  const st = useAction();
  const settingsSave = useAction();
  const router = useRouter();
  const runsLoad = useCallback(() => automationsApi.runs(tp, { brand_id: a.brand_id, automation_id: a.automation_id, limit: 100 }), [tp, a.brand_id, a.automation_id]);
  const runs = useSandbox(mode, runsLoad);
  const accLoad = useCallback(() => accountsApi.list(tp, { brand_id: a.brand_id, limit: 100 }), [tp, a.brand_id]);
  const accounts = useSandbox(mode, accLoad);
  const format = a.latest_definition?.settings?.content_format ?? null;
  const eligible = (accounts.state.data?.items ?? []).filter((x) => (!scope.property || x.property_id === scope.property) && !accountIneligible(x, a.brand_id, format));
  const refreshAll = () => {
    refresh();
    runs.refresh();
  };
  const statusActions: ("active" | "paused" | "archived")[] =
    a.status === "draft" ? ["active", "archived"] : a.status === "active" ? ["paused", "archived"] : a.status === "paused" ? ["active", "archived"] : [];
  return (
    <>
      <Header a={a} tenant={tp} />
      <section className="card" aria-labelledby="ad-h" data-testid="auto-detail" data-status={a.status}>
        <div className="card-head">
          <h2 id="ad-h">
            <StatusBadge value={a.status} label={humanize(a.status)} /> <span className="small muted">{humanize(a.template_id)}</span>
          </h2>
          <div className="btn-row" data-testid="auto-status-actions">
            {statusActions.map((s) => (
              <button
                key={s}
                type="button"
                className={`btn btn-sm ${s === "archived" ? "btn-danger" : s === "active" ? "btn-success" : ""}`}
                data-testid={`auto-${s}`}
                disabled={!!author || st.busy || (s === "active" && !a.approved_version)}
                title={s === "active" && !a.approved_version ? ERROR_TEXT.APPROVAL_REQUIRED : undefined}
                onClick={() => setConfirm(s)}
              >
                {s === "active" ? (a.status === "paused" ? "Resume" : "Activate") : s === "paused" ? "Pause" : "Archive"}
              </button>
            ))}
            <button type="button" className="btn btn-sm" data-testid="auto-clone" disabled={!!author || st.busy} onClick={() => setCloning(true)}>
              Clone
            </button>
          </div>
        </div>
        <div className="card-body stack">
          <dl className="kv">
            <dt>Latest version</dt>
            <dd>v{a.latest_version}</dd>
            <dt>Approved version</dt>
            <dd data-testid="auto-approved">{a.approved_version ? `v${a.approved_version}` : "none (activation and manual runs need an approved version)"}</dd>
            <dt>Mandatory controls</dt>
            <dd>{(a.mandatory_controls ?? []).map(humanize).join(", ") || NOT_REPORTED}</dd>
            <dt>Production</dt>
            <dd>{a.production_enabled === false ? "switched off: runs are simulated" : NOT_REPORTED}</dd>
          </dl>
          {!a.approved_version && statusActions.includes("active") ? <p className="small muted">{ERROR_TEXT.APPROVAL_REQUIRED}</p> : null}
          <RoleNote reason={author} testId="auto-author-note" />
          <ActionStatus a={st} testId="auto-status" />
        </div>
      </section>
      {confirm ? (
        <ConfirmDialog
          title={`${confirm === "active" ? "Activate" : confirm === "paused" ? "Pause" : "Archive"} ${a.name}?`}
          confirmLabel={confirm === "active" ? "Activate" : confirm === "paused" ? "Pause" : "Archive"}
          confirmTone={confirm === "archived" ? "danger" : confirm === "active" ? "success" : "primary"}
          busy={st.busy}
          testId="auto-status-dialog"
          onCancel={() => setConfirm(null)}
          onConfirm={() =>
            void st
              .run(async () => {
                const r = await automationsApi.setStatus(tp, a.automation_id, confirm, a.version);
                return `Automation is now ${r.status}.`;
              })
              .then(() => {
                setConfirm(null);
                refresh();
              })
          }
        >
          <p>
            {confirm === "active"
              ? `Activation runs approved version v${a.approved_version ?? "?"} on its schedules; the pieces are simulated unless a standing approval allows real ones, and every piece waits for the approval of a second person.`
              : confirm === "paused"
                ? "Paused automations keep their schedules but start no runs."
                : "Archiving is terminal: the automation can no longer change or run."}
          </p>
        </ConfirmDialog>
      ) : null}
      {cloning ? (
        <ReasonDialog
          title={`Clone ${a.name}`}
          reasonLabel="Name of the copy"
          confirmLabel="Clone"
          minLength={1}
          busy={st.busy}
          testId="auto-clone-dialog"
          onCancel={() => setCloning(false)}
          onConfirm={(name) =>
            void st.run(async () => {
              const r = await automationsApi.clone(tp, a.automation_id, name);
              setCloning(false);
              router.push(automationHref(r.automation_id, tp, a.brand_id));
              return `Cloned as ${r.name}.`;
            })
          }
        >
          <p>The copy starts as a new draft; its versions need their own validation and approval.</p>
        </ReasonDialog>
      ) : null}
      <Versions scope={scope} a={a} onChanged={refresh} />
      <SettingsCard key={`settings-${a.latest_version}`} mode={mode} scope={scope} a={a} act={settingsSave} onSaved={refresh} />
      <ReviewMode mode={mode} brand={a.brand_id} tenant={tp} />
      {a.subjects && a.subjects.source !== "notes" ? (
        <div className="mt-2">
          <TopicQueue key={a.automation_id} tenant={tp} brand={a.brand_id} automation={{ id: a.automation_id, name: a.name }} />
        </div>
      ) : null}
      <div className="grid grid-2 mt-2">
        <Schedules mode={mode} scope={scope} a={a} accounts={eligible} onChanged={refresh} />
        <RunNow scope={scope} a={a} accounts={eligible} onStarted={refreshAll} />
      </div>
      <div className="grid grid-2 mt-2">
        <BudgetCard mode={mode} scope={scope} a={a} key={`budget-${a.version}-${runs.state.data?.total ?? ""}`} />
        <TakeoverCard mode={mode} scope={scope} a={a} onChanged={refreshAll} />
      </div>
      <Runs scope={scope} a={a} runs={runs.state.data?.items ?? null} runsError={runs.state.error?.message ?? null} onChanged={refreshAll} />
      <VersionHistoryDiff tp={tp} a={a} blocked={author} onRestored={refresh} />
    </>
  );
}

/** What the check found, in the words of the workflow editor. */
function IssueList({ issues, testId }: { issues: Issue[]; testId: string }) {
  const catalog = useSandbox<Catalog>("connected-sandbox", automationsApi.catalog);
  if (!issues.length) return null;
  return (
    <ul className="small" data-testid={testId} style={{ margin: 0, paddingLeft: "1.1rem" }}>
      {issues.map((i, k) => (
        <li key={k} data-code={i.code}>
          {i.node ? `Step ${humanize(i.node)}: ` : ""}
          {catalog.state.data ? issueText(catalog.state.data, i) : reported(i.message)}
        </li>
      ))}
    </ul>
  );
}

/** Mission 40 PB: the brand / client approval policy that the content approvals of this automation's runs meet. */
function ApprovalPolicyNote({ policy }: { policy?: AutomationDetail["approval_policy"] }) {
  if (!policy) return <p className="small muted" data-testid="auto-approval-policy" data-policy="">Publication approval policy: not reported.</p>;
  const source = policy.source === "brand" ? "set on the brand" : policy.source === "client" ? "set on the client" : "platform default";
  return (
    <p className="small muted" data-testid="auto-approval-policy" data-policy={policy.policy}>
      A version needs one independent human approver. Each item its runs produce then needs{" "}
      <strong>{policy.required_signers === 2 ? "two different human approvers" : "one independent human approver"}</strong> before it can be scheduled ({policy.policy.replace("_", " ")}, {source}).
    </p>
  );
}

function Versions({ scope, a, onChanged }: { scope: WorkspaceScope; a: AutomationDetail; onChanged: () => void }) {
  const tp = scope.tenantParam;
  const act = useAction();
  const [result, setResult] = useState<{ v: number; r: ValidationOut } | null>(null);
  const [approving, setApproving] = useState<number | null>(null);
  const author = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor) ?? a.not_yours ?? null;
  const approver = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationApprover) ?? a.not_yours ?? null;
  const versions = a.versions ?? [];
  return (
    <section className="card mt-2" aria-labelledby="ver-h" data-testid="auto-versions">
      <div className="card-head">
        <h2 id="ver-h">Versions</h2>
      </div>
      {versions.length === 0 ? (
        <EmptyState title="No versions reported" testId="ver-empty" />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Version</th>
                <th scope="col">State</th>
                <th scope="col">Author</th>
                <th scope="col">Approval</th>
                <th scope="col">Ceiling</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {versions.map((v) => {
                const self = v.why_not === "OWN_WORK";
                return (
                  <tr key={v.version} data-testid="ver-row" data-version={v.version} data-state={v.state}>
                    <th scope="row" title={`Fingerprint ${shortId(v.definition_sha256, 12)}`}>v{v.version}</th>
                    <td data-label="State">
                      <div>
                        <StatusBadge value={v.state} label={humanize(v.state)} />
                        {v.validation?.issues?.length ? <div className="cell-sub">{v.validation.issues.length} point(s) to fix</div> : null}
                      </div>
                    </td>
                    <td className="small" data-label="Author">
                      <div>
                        {reported(v.created_by)}
                        <div className="cell-sub">{v.created_at ? formatUtc(v.created_at) : ""}</div>
                      </div>
                    </td>
                    <td className="small" data-label="Approval">{v.approved_by ? `${v.approved_by} · ${formatUtc(v.approved_at)}` : "—"}</td>
                    <td className="small" data-label="Ceiling">{microcredits(v.estimated_cost_microcredits)}</td>
                    <td>
                      <div className="btn-row">
                        {v.state === "DRAFT" || v.state === "VALIDATED" ? (
                          <button
                            type="button"
                            className="btn btn-sm"
                            data-testid="ver-validate"
                            disabled={!!author || act.busy}
                            onClick={() =>
                              void act.run(async () => {
                                const r = await automationsApi.validateVersion(tp, a.automation_id, v.version);
                                setResult({ v: v.version, r });
                                onChanged();
                                return r.valid ? `v${v.version} is valid.` : `v${v.version} has ${r.issues.length} point(s) to fix.`;
                              })
                            }
                          >
                            Validate
                          </button>
                        ) : null}
                        {v.state === "VALIDATED" ? (
                          <button
                            type="button"
                            className="btn btn-sm btn-success"
                            data-testid="ver-approve"
                            disabled={!v.may_decide || act.busy}
                            title={self ? ERROR_TEXT.SELF_APPROVAL : approver ?? undefined}
                            onClick={() => setApproving(v.version)}
                          >
                            Approve
                          </button>
                        ) : null}
                        {v.why_not === "ROLE" && !approver ? <span className="small muted" data-testid="ver-role">An approver of this client approves it.</span> : null}
                        {self ? (
                          <span className="small muted" data-testid="ver-self">
                            You authored this version: an independent approver must approve it.
                          </span>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="card-body stack">
        <RoleNote reason={approver} testId="ver-approver-note" />
        <ApprovalPolicyNote policy={a.approval_policy} />
        {result ? (
          <div data-testid="ver-validation" data-valid={String(result.r.valid)}>
            <strong>
              Validation of v{result.v}: {result.r.valid ? "valid" : "invalid"}
            </strong>
            <IssueList issues={result.r.issues as Issue[]} testId="ver-issues" />
            {result.r.warnings?.length ? <IssueList issues={result.r.warnings as Issue[]} testId="ver-warnings" /> : null}
          </div>
        ) : null}
        <ActionStatus a={act} testId="ver" />
      </div>
      {approving !== null ? (
        <ReasonDialog
          title={`Approve version v${approving}?`}
          reasonLabel="Approval note (recorded with your identity)"
          confirmLabel="Approve"
          tone="success"
          busy={act.busy}
          testId="ver-approve-dialog"
          onCancel={() => setApproving(null)}
          onConfirm={(note) =>
            void act
              .run(async () => {
                const r = await automationsApi.approveVersion(tp, a.automation_id, approving, note);
                return `v${approving} approved; approved version is now v${r.approved_version ?? "?"}.`;
              })
              .then(() => {
                setApproving(null);
                onChanged();
              })
          }
        >
          <p>Approval lets this version run. It allows no spending: that needs a standing approval of its own. Every piece still needs the approval of a second person before anything is planned; nothing is published.</p>
          {a.approval_policy?.policy === "dual_independent" ? (
            <p className="small" data-testid="ver-dual-note">
              This brand uses <strong>dual independent</strong> approval: every item this automation produces needs two different human approvers, neither the author, before it can be scheduled.
            </p>
          ) : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

/** An automation of the whole brand: somebody limited to one property can still use it for an account of that property. */
function OwnAccountHint({ show, any }: { show: boolean; any: boolean }) {
  if (!show) return null;
  return (
    <p className="small muted" data-testid="own-account-hint">
      {any ? "Choose an account of your property above to use it for that account alone." : "No account of your property can be used with it."}
    </p>
  );
}

export function Schedules({ mode, scope, a, accounts, onChanged }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; accounts: { account_id: string; display_name: string }[]; onChanged: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const id = useId();
  const tp = scope.tenantParam;
  const [kind, setKind] = useState<"daily" | "weekly" | "interval">("daily");
  const [times, setTimes] = useState("09:00");
  const [weekdays, setWeekdays] = useState<number[]>([0]);
  const [every, setEvery] = useState<number>(240);
  const [anchor, setAnchor] = useState("06:00");
  const [typedTz, setTz] = useState<string | null>(null);
  const [missed, setMissed] = useState<"skip" | "run_once">("skip");
  const [account, setAccount] = useState("");
  const act = useAction();
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const newBlock = block ?? (account && !a.names_accounts ? null : a.not_yours ?? null); // with an account of their own property the schedule is theirs
  // The account's (else the brand's) local time and posting frequency; only an author may ask for it.
  const propose = useCallback(() => (block ? Promise.resolve(null) : automationsApi.scheduleProposal(tp, a.brand_id, account || undefined)), [tp, a.brand_id, account, block]);
  const p = useSandbox<ScheduleProposalOut | null>(mode, propose).state.data;
  const tz = typedTz ?? p?.timezone ?? "";
  const applyProposal = () => {
    if (!p?.spec) return;
    setTz(p.timezone);
    setKind(p.kind);
    if (p.kind === "interval") {
      setEvery(Number(p.spec.every_minutes));
      setAnchor(String(p.spec.anchor ?? "00:00"));
    } else setTimes((p.spec.times as string[]).join(", "));
  };
  const errs = scheduleErrors(kind, kind === "interval" ? anchor : times, weekdays, tz);
  const schedules = a.schedules ?? [];
  const set = a.latest_definition?.settings;
  const oneTopic = !!set && set.topic_source !== "knowledge" && set.topic_source !== "queue" && (set.topic_rotation ?? []).length < 2;
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="auto-schedules">
      <div className="card-head">
        <h2 id={`${id}-h`}>Schedules</h2>
      </div>
      <div className="card-body stack">
        {a.status === "active" && a.subjects && a.subjects.left <= 2 ? (
          <div className="notice warn small" data-testid="auto-subjects" data-left={a.subjects.left}>
            <div>
              {a.subjects.left === 0 ? "No new subject is left" : a.subjects.left === 1 ? "Only 1 new subject is left" : "Only 2 new subjects are left"}
              {a.subjects.source === "list" ? " in the list of this automation. " : a.subjects.source === "queue" ? " among the approved subjects of this brand. " : " in the approved notes of this client. "}
              {a.subjects.source === "queue" ? "Without one, a planned start makes nothing. " : a.subjects.left === 0 ? "A run that finds none stops. " : "When none is left, its runs stop. "}
              {a.subjects.suggested ? `${a.subjects.suggested === 1 ? "1 subject waits" : `${a.subjects.suggested} subjects wait`} for a decision below. ` : null}
              {a.subjects.held_back ? (
                <>
                  {a.subjects.held_back === 1 ? "1 approved note waits" : `${a.subjects.held_back} approved notes wait`} for an answer: <Link href="/intelligence/sources#ai-use-h">May AI read it?</Link>{" "}
                </>
              ) : null}
              {a.subjects.source === "notes" ? <Link href="/intelligence/feed">Add notes</Link> : null}
              {a.subjects.source === "notes" ? " or enter a list of subjects in the settings." : "Add subjects under “Subjects for the next pieces”."}
            </div>
          </div>
        ) : null}
        {schedules.length === 0 ? (
          <p className="muted" data-testid="sched-empty">
            No schedules.
          </p>
        ) : (
          <ul className="list">
            {schedules.map((s) => (
              <Fragment key={s.schedule_id}>
              <li className="list-row" data-testid="sched-row" data-schedule={s.schedule_id} data-status={s.status}>
                <div className="grow">
                  <div className="list-title">
                    <StatusBadge value={s.status} label={humanize(s.status)} /> {humanize(s.kind)} · {s.timezone} {a.status === "active" ? <span className="badge badge-info">starts by itself</span> : <span className="badge badge-warn" data-testid="sched-waits">{a.status === "paused" ? "waits: the automation is paused" : "waits: the automation is not active"}</span>}
                  </div>
                  <div className="list-sub">
                    {describeSpec(s.kind, s.spec)} · next {s.next_run_at ? formatUtc(s.next_run_at) : NOT_REPORTED} · if a time was missed: {s.missed_policy ? humanize(s.missed_policy).toLowerCase() : NOT_REPORTED}
                    {s.account_id ? ` · ${s.account_id}` : ""}
                  </div>
                  {s.missed ? (
                    <div className="cell-sub" data-testid="sched-missed" data-recorded={String(s.missed.recorded)}>
                      The last one was missed. It was due {formatUtc(s.missed.at)}. {s.missed.why}
                    </div>
                  ) : null}
                  {s.last_skipped ? (
                    <div className="cell-sub" data-testid="sched-last-skipped" data-code={s.last_skipped.code}>
                      Nothing was started at the last planned time, {formatUtc(s.last_skipped.at)}: {ERROR_TEXT[s.last_skipped.code] ?? s.last_skipped.why}
                    </div>
                  ) : null}
                  {s.status === "paused" && pauseCauseText(s.status_reason) ? (
                    <div className="cell-sub" data-testid="sched-cause" data-reason={s.status_reason ?? ""}>
                      {pauseCauseText(s.status_reason)}
                    </div>
                  ) : s.status === "paused" ? (
                    <div className="cell-sub" data-testid="sched-cause" data-reason="">
                      Paused by a person: it resumes only when someone resumes it.
                    </div>
                  ) : s.status_reason === "NO_SUBJECT_LEFT" ? (
                    <div className="cell-sub" data-testid="sched-no-subject">
                      It is on, but every subject of this automation is already used, so it makes nothing. Add a subject.
                    </div>
                  ) : null}
                  {!block && s.not_yours ? <div className="cell-sub" data-testid="sched-not-yours">{s.not_yours}</div> : null}
                </div>
                {s.status === "paused" && (s.status_reason ?? "").startsWith("CASCADE:") ? (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    data-testid="sched-keep-paused"
                    disabled={!!(block ?? s.not_yours) || act.busy}
                    title="Make this a human pause: it will not resume when the cause clears"
                    onClick={() =>
                      void act.run(async () => {
                        await automationsApi.setScheduleStatus(tp, s.schedule_id, "paused", s.version);
                        onChanged();
                        return "Kept paused: it will not resume automatically when the cause clears.";
                      })
                    }
                  >
                    Keep paused
                  </button>
                ) : null}
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  data-testid="sched-details"
                  aria-expanded={open === s.schedule_id}
                  aria-controls={`sched-panel-${s.schedule_id}`}
                  onClick={() => setOpen(open === s.schedule_id ? null : s.schedule_id)}
                >
                  {open === s.schedule_id ? "Hide" : "Details and edit"}
                </button>
                {s.status !== "archived" ? (
                  <button
                    type="button"
                    className="btn btn-sm"
                    data-testid={s.status === "active" ? "sched-pause" : "sched-resume"}
                    disabled={!!(block ?? s.not_yours) || act.busy}
                    onClick={() =>
                      void act.run(async () => {
                        const r = await automationsApi.setScheduleStatus(tp, s.schedule_id, s.status === "active" ? "paused" : "active", s.version);
                        onChanged();
                        return `Schedule ${r.status}.`;
                      })
                    }
                  >
                    {s.status === "active" ? "Pause" : "Resume"}
                  </button>
                ) : null}
              </li>
              {open === s.schedule_id ? (
                <li id={`sched-panel-${s.schedule_id}`} className="list-row" data-testid="sched-panel">
                  <div className="grow">
                    <SchedulePanel mode={mode} tp={tp} automationId={a.automation_id} scheduleId={s.schedule_id} block={block ?? s.not_yours ?? null} onChanged={onChanged} />
                  </div>
                </li>
              ) : null}
              </Fragment>
            ))}
          </ul>
        )}
        <form
          className="stack"
          data-testid="sched-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (errs.length || newBlock) return;
            const spec: Record<string, unknown> =
              kind === "interval"
                ? { every_minutes: every, anchor }
                : { times: times.split(",").map((x) => x.trim()).filter(Boolean), ...(kind === "weekly" ? { weekdays } : {}) };
            const body: ScheduleIn = { kind, spec, timezone: tz.trim(), missed_policy: missed, ...(account ? { account_id: account } : {}) };
            void act.run(async () => {
              const r = await automationsApi.addSchedule(tp, a.automation_id, body);
              onChanged();
              return `Schedule added; next run ${r.next_run_at ? formatUtc(r.next_run_at) : "not reported"}. Real publishing stays switched off.`;
            });
          }}
        >
          <div className="form-grid">
            <div className="field">
              <label htmlFor={`${id}-k`}>Kind</label>
              <select id={`${id}-k`} className="select" data-testid="sched-kind" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
                <option value="interval">Interval</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-tz`}>Time zone</label>
              <input id={`${id}-tz`} className="input" data-testid="sched-tz" list={`${id}-zones`} value={tz} maxLength={64} onChange={(e) => setTz(e.target.value)} />
              <TimeZones id={`${id}-zones`} />
              {p && typedTz === null ? (
                <span className="field-hint" data-testid="sched-tz-from">
                  {p.timezone_from === "default" ? "Neither the account nor the brand has a time zone yet." : `The local time of the ${p.timezone_from}.`}
                </span>
              ) : null}
            </div>
            {kind !== "interval" ? (
              <div className="field">
                <label htmlFor={`${id}-t`}>Times of day, like 09:00, 17:30</label>
                <input id={`${id}-t`} className="input" data-testid="sched-times" value={times} onChange={(e) => setTimes(e.target.value)} />
              </div>
            ) : (
              <>
                <div className="field">
                  <label htmlFor={`${id}-e`}>Every</label>
                  <select id={`${id}-e`} className="select" data-testid="sched-every" value={every} onChange={(e) => setEvery(Number(e.target.value))}>
                    {INTERVALS.map((m) => (
                      <option key={m} value={m}>
                        {m >= 60 ? `${m / 60} h` : `${m} min`}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor={`${id}-a`}>Counted from (time of day)</label>
                  <input id={`${id}-a`} className="input" data-testid="sched-anchor" value={anchor} onChange={(e) => setAnchor(e.target.value)} />
                </div>
              </>
            )}
            <div className="field">
              <label htmlFor={`${id}-m`}>When a run was missed</label>
              <select id={`${id}-m`} className="select" value={missed} onChange={(e) => setMissed(e.target.value as typeof missed)}>
                <option value="skip">Leave it out</option>
                <option value="run_once">Run the last missed one, once</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-acc`}>Account (optional)</label>
              <select id={`${id}-acc`} className="select" value={account} onChange={(e) => setAccount(e.target.value)}>
                <option value="">None</option>
                {accounts.map((x) => (
                  <option key={x.account_id} value={x.account_id}>
                    {x.display_name}
                  </option>
                ))}
              </select>
            </div>
            {kind === "weekly" ? (
              <fieldset className="field span-2" style={{ border: 0, padding: 0 }}>
                <legend className="field-label">Weekdays</legend>
                <div className="chip-row">
                  {WEEKDAYS.map((d, i) => (
                    <label key={d} className="check-row">
                      <input type="checkbox" data-testid={`sched-day-${i}`} checked={weekdays.includes(i)} onChange={(e) => setWeekdays(e.target.checked ? [...weekdays, i].sort() : weekdays.filter((x) => x !== i))} /> {d}
                    </label>
                  ))}
                </div>
              </fieldset>
            ) : null}
          </div>
          {p ? (
            <div className="btn-row" data-testid="sched-proposal">
              <button type="button" className="btn btn-sm" data-testid="sched-suggest" disabled={!p.spec || !!newBlock} onClick={applyProposal}>
                Use the proposed times
              </button>
              <span className="small muted">
                {p.reason} {p.spec ? `Proposed: ${describeSpec(p.kind, p.spec).replace(/^at /, "daily at ")}. Nothing starts before you add the schedule.` : ""}
              </span>
            </div>
          ) : null}
          {errs.length ? (
            <ul className="muted" data-testid="sched-errors">
              {errs.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : null}
          {oneTopic && (
            <Notice tone="warn">
              This automation has one fixed topic, so only its first run makes something; every later run is held because the topic is already planned. In the settings, list several topics, or choose &ldquo;The approved subjects of the brand&rdquo; or &ldquo;The brand&rsquo;s approved knowledge&rdquo;.
            </Notice>
          )}
          <RoleNote reason={newBlock} testId="sched-note" />
          <OwnAccountHint show={!block && !!newBlock && !a.names_accounts} any={accounts.length > 0} />
          <div>
            <button type="submit" className="btn btn-primary" data-testid="sched-submit" disabled={act.busy || errs.length > 0 || !!newBlock || a.status === "archived"}>
              Add schedule
            </button>
          </div>
          <p className="small muted">A schedule starts its runs by itself; you do not have to keep this page open. When the clocks change, a time that does not exist runs at the next one that does, and a time that comes twice runs once.</p>
        </form>
        <ActionStatus a={act} testId="sched" />
      </div>
    </section>
  );
}

function RunNow({ scope, a, accounts, onStarted }: { scope: WorkspaceScope; a: AutomationDetail; accounts: { account_id: string; display_name: string }[]; onStarted: () => void }) {
  const id = useId();
  const tp = scope.tenantParam;
  const [account, setAccount] = useState("");
  const act = useAction();
  // One Idempotency-Key per intent: retrying the same click after a network failure reuses it (no duplicate run).
  const keys = useRef<Record<string, string>>({});
  const role = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const author = role ?? (account && !a.names_accounts ? null : a.not_yours ?? null);
  const runner = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationRunner) ?? (scope.property ? WHOLE_BRAND : null);
  const latest = (a.versions ?? []).find((v) => v.version === a.latest_version);
  const start = (trigger: "manual" | "test") =>
    void act.run(async () => {
      const k = (keys.current[`${trigger}|${account}`] ??= intentKey(`run-${trigger}`));
      const r = await automationsApi.startRun(tp, a.automation_id, trigger, k, account || null);
      delete keys.current[`${trigger}|${account}`];
      onStarted();
      return `${humanize(trigger)} run ${shortId(r.run_id)} recorded with status ${humanize(r.status)} (nothing is published).`;
    });
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="auto-run-now">
      <div className="card-head">
        <h2 id={`${id}-h`}>Run</h2>
      </div>
      <div className="card-body stack">
        <div className="field">
          <label htmlFor={`${id}-acc`}>Account (optional)</label>
          <select id={`${id}-acc`} className="select" value={account} onChange={(e) => setAccount(e.target.value)}>
            <option value="">None</option>
            {accounts.map((x) => (
              <option key={x.account_id} value={x.account_id}>
                {x.display_name}
              </option>
            ))}
          </select>
        </div>
        <div className="btn-row">
          <button type="button" className="btn" data-testid="run-test" disabled={!!author || act.busy || latest?.state === "DRAFT"} title={latest?.state === "DRAFT" ? ERROR_TEXT.NOT_VALIDATED : undefined} onClick={() => start("test")}>
            Test run (latest validated version)
          </button>
          <button type="button" className="btn btn-primary" data-testid="run-manual" disabled={!!author || act.busy || a.status !== "active"} title={a.status !== "active" ? ERROR_TEXT.AUTOMATION_NOT_ACTIVE : undefined} onClick={() => start("manual")}>
            Manual run (approved version)
          </button>
          <button
            type="button"
            className="btn"
            data-testid="run-tick"
            disabled={!!runner || act.busy}
            onClick={() =>
              void act.run(async () => {
                const r = await automationsApi.tick(tp);
                onStarted();
                return r.refused ? `Not started: ${r.refused}.` : `Due runs: ${r.queued.length} waiting, ${r.skipped.length} skipped, ${r.missed} missed, ${r.executed.length} started.`;
              })
            }
          >
            Start the runs that are due now
          </button>
        </div>
        <RoleNote reason={author} testId="run-note" />
        <OwnAccountHint show={!role && !!author && !a.names_accounts} any={accounts.length > 0} />
        <RoleNote reason={runner} testId="runner-note" />
        <p className="small muted">Budgets and limits are checked before a run starts. Its result waits for the approval of an independent person, and nothing is published. A run that you start here is always simulated. Scheduled runs are made for real only with a <Link href="/spending" data-testid="auto-spending">standing approval</Link>.</p>
        <ActionStatus a={act} testId="run" />
      </div>
    </section>
  );
}

function Runs({ scope, a, runs, runsError, onChanged }: { scope: WorkspaceScope; a: AutomationDetail; runs: RunRow[] | null; runsError: string | null; onChanged: () => void }) {
  const client = useClientAudience();
  const tp = scope.tenantParam;
  const act = useAction();
  const [cancelling, setCancelling] = useState<RunRow | null>(null);
  const [status, setStatus] = useState("");
  const author = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const mine = (runs ?? []).filter((r) => r.automation_id === a.automation_id && (!status || r.status === status));
  return (
    <section className="card mt-2" aria-labelledby="runs-h" data-testid="auto-runs">
      <div className="card-head">
        <h2 id="runs-h">Run history</h2>
        <select aria-label="Filter runs by status" className="select" data-testid="runs-filter" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {["queued", "running", "awaiting_approval", "held", "succeeded", "failed", "cancelled", "skipped"].map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </select>
      </div>
      {runs === null ? (
        <p className="card-body muted" role="status">
          {runsError ? `Run history could not be loaded: ${runsError}` : "Loading runs…"}
        </p>
      ) : mine.length === 0 ? (
        <EmptyState title="No runs" testId="runs-empty" />
      ) : (
        <div className="table-wrap">
          <table className="data-table" data-testid="runs-table">
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">Status</th>
                <th scope="col">Cost (credits)</th>
                <th scope="col">When</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {mine.map((r) => {
                const failed = r.status === "failed";
                const detailErr = typeof r.detail?.error === "string" ? (r.detail.error as string) : null;
                return (
                  <tr key={r.run_id} data-testid="run-row" data-run={r.run_id} data-status={r.status}>
                    <th scope="row">
                      <Link href={automationHref(a.automation_id, tp, a.brand_id, `/runs/${encodeURIComponent(r.run_id)}`)} data-testid="run-link" aria-label={`Run ${shortId(r.run_id)} details`}>
                        <code>{shortId(r.run_id)}</code>
                      </Link>
                      <div className="cell-sub">
                        {humanize(r.trigger)} · v{r.automation_version} · attempt {r.attempt ?? NOT_REPORTED}
                      </div>
                    </th>
                    <td>
                      <StatusBadge value={r.status} label={humanize(r.status)} />
                      {failed || r.error_code ? (
                        <div className="notice bad small mt-1" data-testid="run-failure" data-code={r.error_code ?? ""}>
                          <div>
                            {r.error_code ? inWords(r.error_code) : "The reason was not reported."}
                            {detailErr ? <div>{detailErr}</div> : null}
                          </div>
                        </div>
                      ) : null}
                    </td>
                    <td className="small" data-label="Cost (credits)">
                      <span>
                        at most {microcredits(r.estimated_cost_microcredits)}{client ? null : ` · used ${microcredits(r.actual_cost_microcredits)}`}
                      </span>
                    </td>
                    <td className="small" data-label="When">
                      <div>
                        {r.created_at ? formatUtc(r.created_at) : NOT_REPORTED}
                        {r.trigger === "schedule" ? (
                          <div className="cell-sub" data-testid="run-late" data-delay={r.timing?.start_delay_s ?? ""}>
                            planned for {r.scheduled_for ? formatUtc(r.scheduled_for) : NOT_REPORTED} · {startDelayText(r.timing?.start_delay_s)}
                          </div>
                        ) : null}
                        {r.finished_at ? <div className="cell-sub">finished {formatUtc(r.finished_at)}</div> : null}
                      </div>
                    </td>
                    <td>
                      <div className="btn-row">
                        {r.status === "queued" || r.status === "running" || r.status === "awaiting_approval" || r.status === "held" ? (
                          <button type="button" className="btn btn-sm btn-danger" data-testid="run-cancel" title={r.not_yours ?? undefined} disabled={!!(author ?? r.not_yours) || act.busy} onClick={() => setCancelling(r)}>
                            Cancel
                          </button>
                        ) : null}
                        {r.status === "failed" || (r.status === "held" && r.error_code !== "PIECE_EDITED") ? (
                          <button
                            type="button"
                            className="btn btn-sm"
                            data-testid="run-retry"
                            title={r.not_yours ?? undefined}
                            disabled={!!(author ?? r.not_yours) || act.busy}
                            onClick={() =>
                              void act.run(async () => {
                                const x = await automationsApi.retryRun(tp, r.run_id);
                                onChanged();
                                return `Retry recorded: ${humanize(x.status)} (attempt ${x.attempt ?? NOT_REPORTED}).`;
                              })
                            }
                          >
                            Retry
                          </button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="card-body">
        <p className="small muted">This automation&apos;s latest 100 runs. Open one to see its steps and to repair it.</p>
        <ActionStatus a={act} testId="runs" />
      </div>
      {cancelling ? (
        <ReasonDialog
          title={`Cancel run ${shortId(cancelling.run_id)}?`}
          confirmLabel="Cancel run"
          tone="danger"
          busy={act.busy}
          testId="run-cancel-dialog"
          onCancel={() => setCancelling(null)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const x = await automationsApi.cancelRun(tp, cancelling.run_id, reason);
                return `Run ${shortId(x.run_id)} ${humanize(x.status)}.`;
              })
              .then(() => {
                setCancelling(null);
                onChanged();
              })
          }
        />
      ) : null}
    </section>
  );
}

// ---- Mission 40 PB: budget preflight and manual takeover --------------------------------------------------------
const BUDGET_SCOPE: Record<string, string> = {
  account: "Account (monthly)",
  automation: "Automation (monthly)",
  automation_runs_per_day: "Automation runs per day",
  client_credits: "Client credits for the month",
  brand: "Brand (monthly)",
  client: "Client spending limit (monthly)",
};

function BudgetCard({ mode, scope, a }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail }) {
  const id = useId();
  const tp = scope.tenantParam;
  const load = useCallback(() => automationsApi.budget(tp, a.automation_id), [tp, a.automation_id]);
  const b = useSandbox<BudgetPreflight>(mode, load);
  const d = b.state.data;
  const verdict = d ? (d.fits === true ? "fits" : d.fits === false ? "refused" : "not_reported") : "";
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="auto-budget" data-verdict={verdict}>
      <div className="card-head">
        <h2 id={`${id}-h`}>Budget</h2>
        {d ? (
          <span className={`badge ${d.fits === true ? "badge-ok" : d.fits === false ? "badge-bad" : "badge-neutral"}`} data-testid="budget-verdict">
            {d.fits === true ? "next run fits every budget" : d.fits === false ? "next run would be refused" : "not reported"}
          </span>
        ) : null}
      </div>
      <div className="card-body stack">
        {b.state.status === "error" && b.state.error ? (
          <p className="small muted" data-testid="budget-error" data-code={b.state.error.error_code}>
            The budgets could not be checked: {b.state.error.message}
          </p>
        ) : !d ? (
          <p className="small muted" role="status">
            <span className="spinner" aria-hidden="true" /> Checking the budgets…
          </p>
        ) : (
          <>
            <dl className="kv">
              <dt>Reserved per run</dt>
              <dd data-testid="budget-ceiling">
                {microcredits(d.ceiling_microcredits)} ({d.basis === "test" ? "latest checked version: a test run" : `approved version v${reported(d.version)}`})
              </dd>
            </dl>
            {d.refusal_code ? (
              <div className="notice bad small" role="status" data-testid="budget-refusal" data-code={d.refusal_code}>
                <div>
                  {inWords(d.refusal_code)}
                </div>
              </div>
            ) : null}
            {(d.checks ?? []).length === 0 ? (
              <p className="small muted" data-testid="budget-none">
                No account, automation, brand or client budget is set: only the per-run ceiling is reserved.
              </p>
            ) : (
              <div className="table-wrap">
                <table className="data-table" data-testid="budget-checks">
                  <thead>
                    <tr>
                      <th scope="col">Budget</th>
                      <th scope="col">Limit</th>
                      <th scope="col">Reserved this period</th>
                      <th scope="col">Remaining</th>
                      <th scope="col">Next run</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(d.checks ?? []).map((c) => {
                      const runs = c.scope === "automation_runs_per_day";
                      const fmt = (n: number) => (runs ? `${n} run(s)` : microcredits(n));
                      return (
                        <tr key={`${c.scope}-${c.ref ?? ""}`} data-testid="budget-check" data-scope={c.scope} data-fits={String(c.fits)}>
                          <th scope="row" className="small">
                            {BUDGET_SCOPE[c.scope] ?? humanize(c.scope)}
                            {c.ref && c.scope === "account" ? <div className="cell-sub">{c.ref}</div> : null}
                          </th>
                          <td className="small" data-label="Limit">{fmt(c.limit)}</td>
                          <td className="small" data-label="Reserved this period">{fmt(c.reserved)}</td>
                          <td className="small" data-label="Remaining">{fmt(c.remaining)}</td>
                          <td>
                            <StatusBadge value={c.fits ? "fits" : "refused"} />
                            {!c.fits ? <div className="cell-sub" data-code={c.code ?? ""}>{c.code ? inWords(c.code) : "The reason was not reported."}</div> : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p className="small muted">
              Every run sets its limit aside before it starts. These budgets are checked in this order before every run; a refused run never starts. Credits are limits, not prices.
            </p>
          </>
        )}
      </div>
    </section>
  );
}

function TakeoverCard({ mode, scope, a, onChanged }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; onChanged: () => void }) {
  const id = useId();
  const tp = scope.tenantParam;
  const load = useCallback(() => automationsApi.takeover(tp, a.brand_id), [tp, a.brand_id]);
  const t = useSandbox<TakeoverState>(mode, load);
  const act = useAction();
  const [taking, setTaking] = useState(false);
  // The backend refuses it too: only people of the client take over their brand, or hand it back.
  const block = scope.admin
    ? "You can see who has control. Taking over and handing back stay with the client's own people."
    : (roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor) ?? (scope.property ? WHOLE_BRAND : null));
  const d = t.state.data;
  const done = () => {
    t.refresh();
    onChanged();
  };
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="auto-takeover" data-active={d ? String(d.active) : ""}>
      <div className="card-head">
        <h2 id={`${id}-h`}>Manual takeover</h2>
        {d ? (
          <span className={`badge ${d.active ? "badge-warn" : "badge-ok"}`} data-testid="takeover-state">
            {d.active ? "a human has control" : "automation in control"}
          </span>
        ) : null}
      </div>
      <div className="card-body stack">
        {t.state.status === "error" && t.state.error ? (
          <p className="small muted" data-testid="takeover-error" data-code={t.state.error.error_code}>
            Takeover state not available: {t.state.error.message}
          </p>
        ) : !d ? (
          <p className="small muted" role="status">
            <span className="spinner" aria-hidden="true" /> Loading the takeover state…
          </p>
        ) : (
          <>
            <p className="small">
              {d.active
                ? `This brand is under manual control since ${d.taken_at ? formatUtc(d.taken_at) : NOT_REPORTED} by ${reported(d.taken_by)}: ${reported(d.reason)}. Every automation of this brand is blocked; runs that were waiting do not start.`
                : `Taking over blocks every automation of this brand at once, holds the runs that wait and withdraws the approval requests of runs that are still at work. Hand it back to go on.`}
            </p>
            <div className="btn-row">
              {d.active ? (
                <button
                  type="button"
                  className="btn btn-sm btn-success"
                  data-testid="takeover-release"
                  disabled={!!block || act.busy}
                  onClick={() =>
                    void act.run(async () => {
                      await automationsApi.handBack(tp, a.brand_id, d.fence);
                      done();
                      return "Handed back: the automations go on with their schedules.";
                    })
                  }
                >
                  Hand back to automation
                </button>
              ) : (
                <button type="button" className="btn btn-sm btn-danger" data-testid="takeover-take" disabled={!!block || act.busy} onClick={() => setTaking(true)}>
                  Take manual control
                </button>
              )}
            </div>
            <p className="small muted">What an automation had started before a takeover can never act after it.</p>
          </>
        )}
        <RoleNote reason={block} testId="takeover-role-note" />
        <ActionStatus a={act} testId="takeover" />
      </div>
      {taking && d ? (
        <ReasonDialog
          title={`Take manual control of brand ${a.brand_id}?`}
          reasonLabel="Why (recorded with your identity)"
          confirmLabel="Take control"
          tone="danger"
          busy={act.busy}
          testId="takeover-dialog"
          onCancel={() => setTaking(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = await automationsApi.takeOver(tp, a.brand_id, reason);
                return `You have control now. Waiting runs stopped: ${lengthText(r.runs_held)}. Approval requests of automations withdrawn: ${lengthText(r.approvals_revoked)}.`;
              })
              .then(() => {
                setTaking(false);
                done();
              })
          }
        >
          <p>Every automation of this brand stops immediately; a human handles the brand until you hand back. Nothing already produced is published.</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
