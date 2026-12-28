"use client";

/**
 * Mission 45: the channels of a client: every account with the state it really has and what it still needs, what was made
 * for its channel, and the way to connect it. Setting up an account and signing in to it stand under Brand & account.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import { commandApi, platformName } from "../../lib/command";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { DataTable, StateTag, type Column, type StateName } from "../ui/kit";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { PlatformsView } from "../views/PlatformsView";
import { listHref } from "./CommandHome";
import { ScopeBar } from "./ScopeBar";

const LIVE = "connected-sandbox" as const;

/** The state of an account and the next step, from what is stored. A connection for testing is never shown as a real one. */
export function accountState(a: Pick<AccountRow, "status" | "platform_state" | "status_reason">): { state: StateName; word: string; next: string } {
  if (a.status === "archived") return { state: "archived", word: "Archived", next: "Kept for the record." };
  if (a.status === "disabled" || a.status === "suspended") return { state: "paused", word: "Suspended", next: a.status_reason ?? "No reason was given." };
  if (a.platform_state !== "ENABLED_PLANNING") return { state: "unavailable", word: "Not available yet", next: "This installation makes nothing for this channel yet." };
  if (a.status === "connected_synthetic") return { state: "sample", word: "Connected for testing", next: "A simulated connection: nothing reaches the channel." };
  if (a.status === "pending_authorization") return { state: "requested", word: "Waits for its owner", next: "The owner of the channel has to sign in to it." };
  return { state: "off", word: "Not connected", next: "Connect it when you want to publish there; planning works without it." };
}

/** What a client's team does for a channel, and the page where it is done. The server decides there who may do it. */
function ChannelTasks({ brand }: { brand: string | null }) {
  const tasks: [string, string, string, string][] = [
    ["account", "/workspace?tab=accounts", "Change an account", "Its name, language and time zone."],
    ["times", "/calendar", "Set posting times and limits", "When something may go out, the gap between two posts and the most on one day."],
    ["deliver", listHref({ status: ["approved"], brand }), "Plan a delivery", "Open an approved piece and plan it for WhatsApp or YouTube there."],
    ["deliveries", "/workspace?tab=publishing", "Follow or cancel a delivery", "What is planned, held or done, and the record of what a person posted by hand."],
    ["figures", "/analytics", "Enter figures by hand", "From an export or read off the channel; they stay marked as entered by hand."],
  ];
  return (
    <section className="card" aria-labelledby="tasks-h" data-testid="channel-tasks">
      <div className="card-head"><div><h2 id="tasks-h">Work on a channel</h2><p>Where each step is done, and what it is for</p></div></div>
      <ul className="card-body stack" style={{ listStyle: "none", margin: 0 }}>
        {tasks.map(([key, href, label, what]) => <li key={key}><Link href={href} data-testid={`channel-task-${key}`}>{label}</Link><div className="small muted">{what}</div></li>)}
      </ul>
      <p className="small muted card-body" data-testid="channel-task-comments">Real comments of readers cannot be entered yet. Missing is the permission to read them from YouTube, or the owner&apos;s decision that a person may enter them.</p>
    </section>
  );
}

export function ClientChannels() {
  const { portal } = useShellStatus();
  const me = portal.data!;
  const readOnly = me.client_role === "client_viewer";
  const [days] = usePeriod();
  const [chosen] = useChosen();
  const picked = me.brand_id ? null : chosen.brand;
  const brand = me.brand_id ?? picked;
  const accounts = useSandbox(LIVE, useCallback(() => accountsApi.list(null, { brand_id: brand ?? undefined, limit: 100 }), [brand]));
  const work = useSandbox(LIVE, useCallback(() => commandApi.overview({ days, brand_id: picked }), [days, picked]));
  usePoll(accounts.poll, pollMs(false), !!accounts.state.data);
  const now = (platform: string) => work.state.data?.channels.find((c) => c.platform === platform);
  const span = days === 1 ? "24 hours" : `${days} days`;
  const columns: Column<AccountRow>[] = [
    { id: "name", head: "Account", cell: (a) => <><div className="cell-title">{a.display_name}</div><div className="cell-sub">{platformName(a.platform)} · {a.handle}</div></> },
    { id: "state", head: "State", cell: (a) => { const s = accountState(a); return <div><StateTag state={s.state} testId="channel-state">{s.word}</StateTag><div className="cell-sub">{s.next}</div></div>; } },
    { id: "made", head: `Made in ${span}`, num: true, cell: (a) => { const c = now(a.platform); return c ? <Link href={listHref({ platform: a.platform, brand: picked })}>{c.made}</Link> : <span className="muted">not known</span>; } },
  ];
  return (
    <div className="stack" data-testid="client-channels">
      <PageHeader
        eyebrow="Universe"
        title="Channels"
        subtitle="Your accounts, whether each one is connected, and what was made for its channel. Publishing is switched off: nothing goes out."
        actions={<><ScopeBar mode={LIVE} admin={false} />{readOnly ? null : <Link href="/workspace?tab=connections" className="btn btn-primary" data-testid="platforms-connect">Connect a channel</Link>}</>}
      />
      <SectionGate state={accounts.state} retry={accounts.retry} what="Your channels" testId="channels-state" rows={3}>
        {(d) => {
          const shown = d.items.filter((a) => a.status !== "archived");
          return (
            <section className="card" aria-labelledby="accounts-h">
              <div className="card-head"><div><h2 id="accounts-h">Your accounts</h2><p>What was made counts for the whole channel, also for several accounts on it</p></div>{readOnly ? null : <Link className="btn btn-sm" href="/workspace?tab=accounts">Set up accounts</Link>}</div>
              <DataTable
                caption="Channel accounts"
                columns={columns}
                rows={shown}
                rowKey={(a) => a.account_id}
                testId="channels"
                none={<EmptyState icon="globe" title="No account yet" testId="channels-empty">{readOnly ? "Your team has not set up an account yet." : <>Set up the first one under <Link href="/workspace?tab=accounts">Accounts for publishing</Link>. Content can be planned and made without it.</>}</EmptyState>}
              />
              {d.total > d.items.length ? <p className="small muted card-body">The first {d.items.length} of {d.total} accounts.</p> : null}
            </section>
          );
        }}
      </SectionGate>
      {readOnly ? null : <ChannelTasks brand={picked} />}
      <p className="small muted">See <Link href="/universe">Universe</Link> for what is running on each channel now.</p>
    </div>
  );
}

/** A client's own people get their own page; everybody else the page with every platform and its operations. */
export function ChannelsEntry({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  if (mode === LIVE && (portal.status === "loading" || portal.status === "idle")) return <LoadingState label="Loading…" rows={3} />;
  return mode === LIVE && portal.data?.portal === "client" ? <ClientChannels /> : <PlatformsView mode={mode} />;
}
