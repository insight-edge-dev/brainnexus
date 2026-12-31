"use client";

/** Intelligence Overview and Audit History (Mission 48, PROPOSED ADR-0089). */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { CiHistory } from "../../contracts/generated";
import { GROUPS, PAGE, SCREENS, actionText, fieldText, pathOf, plural } from "../../lib/company-client";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager } from "../m37/common";
import { SectionGate } from "../m41/common";
import type { IconName } from "../ui/Icon";
import { DataTable } from "../ui/kit";
import { EmptyState, KpiCard } from "../ui/primitives";
import { PlainRecord } from "../ui/PlainRecord";
import { Muted, Outcome, Section, at, useDo, type Ctx } from "./parts";

function Figure({ to, label, value, note, icon, tone, id }: { to: string; label: string; value: ReactNode; note: string; icon: IconName; tone?: "green" | "amber" | "red"; id: string }) {
  return <Link href={to} style={{ color: "inherit", textDecoration: "none", display: "block" }} data-testid={`overview-${id}`}><KpiCard icon={icon} label={label} value={value} note={note} tone={tone} /></Link>;
}

export function Overview({ c }: { c: Ctx }) {
  const s = c.status, waiting = (s.statements.waiting ?? 0) + (s.statements.held ?? 0), asked = s.sources.candidate ?? 0;
  return (
    <>
      {s.profile ? (
        <div className="grid grid-kpi co-eight">
          <Figure id="approved" to={`${pathOf("facts")}?state=approved`} icon="check" tone="green" label="Approved statements" value={s.statements.approved ?? 0} note={s.out_of_date ? `${s.out_of_date} of them out of date` : "none is out of date"} />
          <Figure id="waiting" to={pathOf("review")} icon="approvals" tone={waiting ? "amber" : undefined} label="Statements to review" value={waiting} note={waiting ? "a person decides about each one" : "nothing waits"} />
          <Figure id="sources" to={pathOf("sources")} icon="globe" tone={asked ? "amber" : undefined} label="Approved sources" value={s.sources.approved ?? 0} note={asked ? `${asked} more ${asked === 1 ? "waits" : "wait"} for approval` : "none waits for approval"} />
          <Figure id="pages" to={pathOf("library")} icon="file" label="Pages read" value={s.pages_read} note={`${s.pages_open} found and not read yet`} />
          <Figure id="work" to={pathOf("progress")} icon="activity" label="Work going on" value={s.work_open} note={`last page read: ${at(s.last_read_at)}`} />
          <Figure id="failed" to={pathOf("coverage")} icon="alert" tone={s.pages_failed ? "red" : undefined} label="Pages that failed" value={s.pages_failed} note={s.sources_waiting ? `${plural(s.sources_waiting, "source is", "sources are")} left alone for a while` : "no source is left alone now"} />
          <Figure id="questions" to={pathOf("ask")} icon="search" tone={s.questions_open ? "amber" : undefined} label="Open questions" value={s.questions_open} note="asked, and no approved statement answers them" />
          <Figure id="month" to={pathOf("budgets")} icon="spend" label="Pages this month" value={s.pages_this_month} note={s.pages_month === null ? "limit not reported" : `of ${s.pages_month.toLocaleString("en")} allowed`} />
        </div>
      ) : null}
      <Section title="Everything in this research" testId="company-directory">
        <div className="card-body co-dir">
          {GROUPS.map((g) => (
            <div key={g}>
              <h3>{g}</h3>
              <ul>{SCREENS.filter((x) => x.group === g).map((x) => <li key={x.id}><Link href={pathOf(x.id)}>{x.name}</Link></li>)}</ul>
            </div>
          ))}
        </div>
      </Section>
      <Section title="Take it with you" note="Profile, sources, pages, statements and questions in one file. The words of a page are in it only where its source may be kept in full. The download is recorded.">
        <Download c={c} />
      </Section>
    </>
  );
}

function Download({ c }: { c: Ctx }) {
  const a = useDo();
  if (c.looksOnly) return <div className="card-body"><Muted>An editor of the brand or an administrator can download it.</Muted></div>;
  const get = async () => {
    const all = await c.api.exportAll();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(all, null, 2)], { type: "application/json" }));
    link.download = `company-research-${new Date().toISOString().slice(0, 10)}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    const cut = Object.keys(all).filter((k) => k.endsWith("_cut_off") && all[k]).map((k) => k.replace("_cut_off", ""));
    return cut.length ? `The file was made, but it is not complete. There are too many ${cut.join(" and ")} for one file.` : "The file was made. Your browser saves it.";
  };
  return (
    <div className="card-body stack">
      <div><button type="button" className="btn" disabled={a.busy || !c.status.profile} onClick={() => void a.go(get)} data-testid="company-export">{a.busy ? "Making the file…" : "Download everything"}</button></div>
      <Outcome a={a} testId="export" />
    </div>
  );
}

export function History({ c }: { c: Ctx }) {
  const [from, setFrom] = useState(0);
  const s = useSandbox<CiHistory>(c.mode, useCallback(() => c.api.history(from), [c.api, from]));
  return (
    <Section title="Changes" note="From the record that nobody can change. The newest stands first.">
      <SectionGate state={s.state} retry={s.retry} what="The history" testId="history-state">
        {(d) => (
          <>
            <DataTable
              caption="Changes in this research" rows={d.changes} rowKey={(r) => String(r.seq)} testId="history"
              none={<EmptyState title="Nothing was changed yet">The first saved profile is the first line here.</EmptyState>}
              columns={[
                { id: "what", head: "What", cell: (r) => actionText(r.action) },
                { id: "who", head: "Who", cell: (r) => (r.by_program ? "The program" : r.actor_id) },
                { id: "when", head: "When", cell: (r) => formatUtc(r.created_at) },
                { id: "detail", head: "Details", cell: (r) => <Detail d={r.detail} /> },
              ]}
            />
            {d.total > PAGE ? <div className="card-body"><Pager total={d.total} limit={PAGE} offset={from} onChange={setFrom} /></div> : null}
          </>
        )}
      </SectionGate>
    </Section>
  );
}

/** The reason and the numbers in the row; everything else behind one click. */
function Detail({ d }: { d: Record<string, unknown> }) {
  const said = [d.reason, d.note].find((x) => typeof x === "string" && x) as string | undefined;
  const fields = Array.isArray(d.changed) ? (d.changed as string[]).map(fieldText).join(", ") : "";
  const short = said ?? (fields ? `Changed: ${fields}` : typeof d.host === "string" ? d.host : "");
  return (
    <div style={{ overflowWrap: "anywhere" }}>
      {short ? <span>{short}</span> : null}
      {Object.keys(d).length ? <details className="small"><summary>Everything recorded</summary><PlainRecord value={d} /></details> : null}
    </div>
  );
}
