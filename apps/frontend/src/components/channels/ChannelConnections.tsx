"use client";

/**
 * Workspace → Channel connections: Telegram channels and Facebook Pages (Mission 48; PROPOSED; both closed as shipped).
 * - GET /accounts?brand_id&platform · GET /{platform}/accounts/{id}/health · POST …/check · POST …/revoke {reason} · GET, POST …/figures
 * - Telegram: POST /telegram/accounts/{id}/connect {bot_token, channel}: the key of the bot is sent once and forgotten here
 * - Facebook: POST /facebook/accounts/{id}/oauth/start, then the browser goes to the sign-in of Facebook (or, with the stand-in, to a practice step) and
 *   comes back to /oauth/facebook/callback, where the person chooses exactly one Page
 * A channel is called connected only when the platform confirmed it. Everything that is missing is named in a sentence.
 */
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";
import type { ChannelFiguresView, ChannelHealthView, FacebookStartView } from "../../contracts/generated";
import { CHANNEL_WORDS, FB_CALLBACK_PATH, READINESS_TEXT, channelsApi, facebookApi, facebookRedirectUri, isFacebookDialogUrl, telegramApi, type ChannelPlatform } from "../../lib/channels-client";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import { PUBLISH_ROLES, rememberClient } from "../../lib/publishing-client";
import { NOT_REPORTED, countText, reported } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ChannelStatus } from "./ChannelStatus";
import { ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";
import { EmptyState, Notice } from "../ui/primitives";
import { SectionState } from "../ui/resource";

const avail = <T,>(p: Promise<T>) => p.then((data) => ({ available: true as const, data }));
const TONE = { ok: "badge-ok", warn: "badge-warn", hold: "badge-hold", neutral: "badge-neutral" } as const;
const INTRO = {
  telegram: "The application posts through a bot of the client. The bot is an administrator of the channel with the right to post, and nothing else.",
  facebook: "A person who may post on the Page signs in at Facebook and chooses the one Page. The application never sees a password.",
} as const;

export function ChannelConnections({ mode, scope, brandId, under, platform }: { mode: ApiMode; scope: WorkspaceScope; brandId: string; under: string; platform: ChannelPlatform }) {
  const say = CHANNEL_WORDS[platform];
  const client = scope.tenantParam;
  const load = useCallback(() => avail(accountsApi.list(client, { brand_id: brandId, platform, limit: 100 })), [brandId, client, platform]);
  const accounts = useSandbox(mode, load);
  const block = client ? null : roleBlock(scope.roles, { anyOf: PUBLISH_ROLES.ytManage, what: `Connecting or disconnecting a ${say.unit}` });
  return (
    <section className="card" aria-labelledby={`${platform}-conn-h`} data-testid={`${platform}-connections`}>
      <div className="card-head">
        <div>
          <h2 id={`${platform}-conn-h`}>{say.units}</h2>
          <p>{INTRO[platform]}</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={accounts.state} retry={accounts.retry} what={`${say.name} accounts`} contract={`GET /sandbox/v1/accounts?platform=${platform}`} testId={`${platform}-accounts-state`}>
          {(a) => {
            const mine = (a.items as AccountRow[]).filter((x) => x.platform === platform);
            if (!mine.length)
              return (
                <EmptyState title={`No ${say.name} account for this brand`} testId={`${platform}-empty`}>
                  Add a {say.name} account under {under} first; then connect its {say.unit} here.
                </EmptyState>
              );
            return (
              <ul className="list">
                {mine.map((acc) => (
                  <ChannelRow key={acc.account_id} mode={mode} platform={platform} acc={acc} block={block} client={client} reader={!!scope.roles?.some((r) => (PUBLISH_ROLES.ytAnalyst as readonly string[]).includes(r))} />
                ))}
              </ul>
            );
          }}
        </SectionState>
        <RoleNote reason={block} testId={`${platform}-role-note`} />
      </div>
    </section>
  );
}

function ChannelRow({ mode, platform, acc, block, client, reader }: { mode: ApiMode; platform: ChannelPlatform; acc: AccountRow; block: string | null; client: string | null; reader: boolean }) {
  const say = CHANNEL_WORDS[platform];
  const api = channelsApi(platform);
  const act = useAction();
  const load = useCallback(() => avail(channelsApi(platform).health(acc.account_id, client)), [platform, acc.account_id, client]);
  const health = useSandbox(mode, load);
  const [open, setOpen] = useState(false); // the form for connecting
  const [revoking, setRevoking] = useState(false);
  const name = acc.display_name || acc.handle || acc.account_id;
  return (
    <li className="list-row stack" data-testid={`${platform}-account`} data-account={acc.account_id} style={{ alignItems: "stretch" }}>
      <SectionState state={health.state} retry={health.retry} what="The state of this connection" contract={`GET /sandbox/v1/${platform}/accounts/{id}/health`} testId={`${platform}-health-state`}>
        {(h) => {
          const c = h.connection;
          const stand = READINESS_TEXT[h.readiness];
          const live = c?.status === "connected" || c?.status === "needs_reauth";
          const shut = acc.status === "archived" ? "This account is archived." : !h.can_connect ? (h.blockers.some((b) => b.code === "PLATFORM_CLOSED") ? `${say.name} is closed. A Super Admin opens it.` : `Connecting ${say.name} is switched off on this server.`) : null;
          return (
            <div className="stack" data-testid={`${platform}-state`} data-readiness={h.readiness}>
              <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
                <div>
                  <div className="cell-title">{name}</div>
                  <div className="cell-sub">
                    <code>{acc.account_id}</code>
                  </div>
                </div>
                <div className="chip-row">
                  <span className={`badge ${TONE[stand.tone]}`} data-testid={`${platform}-readiness`}>{stand.label}</span>
                  {h.synthetic ? <span className="badge badge-warn">SIMULATED {say.name}</span> : null}
                </div>
              </div>
              <Missing h={h} platform={platform} />
              {c ? <Facts c={c} platform={platform} /> : null}
              {shut ? <p className="small muted" data-testid={`${platform}-shut`}>{shut}</p> : null}
              <div className="btn-row">
                <button type="button" className="btn btn-sm btn-primary" data-testid={`${platform}-connect`} disabled={!!block || act.busy || !!shut} aria-expanded={open} onClick={() => setOpen(!open)}>
                  {c && c.status !== "revoked" ? "Connect again" : `Connect ${say.unit}`}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid={`${platform}-check`}
                  disabled={!!block || act.busy || !live || h.blockers.some((b) => b.code === "PLATFORM_CLOSED")}
                  title={live ? undefined : `No ${say.unit} is connected`}
                  onClick={() =>
                    void act.run(async () => {
                      const now = await api.check(acc.account_id, client);
                      health.refresh();
                      return now.healthy ? `${say.name} confirmed the ${say.unit} and the right to post.` : `${say.name} did not confirm it. What is missing stands above.`;
                    })
                  }
                >
                  Ask {say.name} again
                </button>
                <button type="button" className="btn btn-sm btn-danger" data-testid={`${platform}-revoke`} disabled={!!block || act.busy || !live} onClick={() => setRevoking(true)}>
                  Disconnect
                </button>
              </div>
              {open && !block && !shut ? (
                platform === "telegram" ? (
                  <TelegramForm accountId={acc.account_id} client={client} onDone={() => { setOpen(false); health.refresh(); }} />
                ) : (
                  <FacebookForm accountId={acc.account_id} client={client} />
                )
              ) : null}
              {live && !client ? <Figures mode={mode} platform={platform} accountId={acc.account_id} may={reader} /> : null}
            </div>
          );
        }}
      </SectionState>
      <ChannelStatus a={act} testId={`${platform}-action`} />
      {revoking ? (
        <ReasonDialog
          title={`Disconnect ${name}?`}
          confirmLabel="Disconnect"
          tone="danger"
          busy={act.busy}
          testId={`${platform}-revoke-dialog`}
          onCancel={() => setRevoking(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = await api.revoke(acc.account_id, reason, client);
                return `Disconnected; the stored access is destroyed. Paused schedules: ${countText(r.paused_schedules)}. ${r.at_the_platform ?? ""}`.trim();
              })
              .then(() => {
                setRevoking(false);
                health.refresh();
              })
          }
        >
          <p>The stored access is destroyed at once and the schedules of this account pause. Nothing that is out is removed.</p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}

/** What stands between this account and a post, each in one sentence. */
function Missing({ h, platform }: { h: ChannelHealthView; platform: ChannelPlatform }) {
  if (!h.blockers.length) return null;
  const only = h.blockers.every((b) => b.code === "RELEASE_NEEDED");
  return (
    <div data-testid={`${platform}-missing`}>
      <p className="small">{only ? "Before a post goes out:" : `Before the application may post here, this is missing:`}</p>
      <ul className="small">
        {h.blockers.map((b) => (
          <li key={b.code} data-code={b.code}>
            {b.detail.charAt(0).toUpperCase() + b.detail.slice(1)}
            {/[.!?]$/.test(b.detail) ? "" : "."}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Facts({ c, platform }: { c: NonNullable<ChannelHealthView["connection"]>; platform: ChannelPlatform }) {
  const say = CHANNEL_WORDS[platform];
  return (
    <dl className="kv" data-testid={`${platform}-facts`}>
      <dt>{say.unit === "Page" ? "Page" : "Channel"}</dt>
      <dd>
        {reported(c.title)}
        {c.username ? ` · @${c.username}` : ""} (<code>{c.external_id}</code>)
      </dd>
      <dt>{say.operator}</dt>
      <dd>{reported(c.operator_name)}</dd>
      <dt>Rights given</dt>
      <dd>{c.granted.length ? c.granted.map(humanize).join(", ") : NOT_REPORTED}</dd>
      <dt>Last confirmed by {say.name}</dt>
      <dd>{c.last_checked_at ? formatUtc(c.last_checked_at) : NOT_REPORTED}</dd>
      {platform === "facebook" ? (
        <>
          <dt>Access ends</dt>
          <dd>{c.token_expires_at ? formatUtc(c.token_expires_at) : "Facebook names no end"}</dd>
          <dt>Reading of figures ends</dt>
          <dd>{c.data_access_expires_at ? formatUtc(c.data_access_expires_at) : NOT_REPORTED}</dd>
        </>
      ) : null}
      <dt>Connected</dt>
      <dd>
        {formatUtc(c.connected_at)} by <code>{c.connected_by}</code>
      </dd>
      {c.status === "revoked" ? (
        <>
          <dt>Disconnected</dt>
          <dd>
            {c.revoked_at ? formatUtc(c.revoked_at) : NOT_REPORTED} by {reported(c.revoked_by)}
          </dd>
        </>
      ) : null}
    </dl>
  );
}

function TelegramForm({ accountId, client, onDone }: { accountId: string; client: string | null; onDone: () => void }) {
  const act = useAction();
  const [key, setKey] = useState("");
  const [channel, setChannel] = useState("");
  const full = key.trim().length > 0 && channel.trim().length >= 4;
  return (
    <form
      className="card card-pad stack"
      data-testid="telegram-form"
      autoComplete="off"
      onSubmit={(e) => {
        e.preventDefault();
        if (!full || act.busy) return;
        const body = { bot_token: key.trim(), channel: channel.trim() };
        setKey(""); // it is not kept here, also when Telegram refuses it
        void act
          .run(async () => {
            await telegramApi.connect(accountId, body, client);
          })
          .then((ok) => {
            if (ok) onDone();
          });
      }}
    >
      <ol className="small">
        <li>In Telegram, let BotFather make a bot for this client, or use the one it has.</li>
        <li>Add the bot to the channel as an administrator, with the right to post messages. It needs no other right.</li>
        <li>Enter the key of the bot and the channel here. Telegram is asked before anything is stored.</li>
      </ol>
      <label className="field">
        <span>Key of the bot</span>
        <input className="input" type="password" autoComplete="off" spellCheck={false} maxLength={200} value={key} data-testid="telegram-key" onChange={(e) => setKey(e.target.value)} />
        <span className="field-hint">It is stored encrypted and never shown again.</span>
      </label>
      <label className="field">
        <span>Channel</span>
        <input className="input" maxLength={200} placeholder="@name or https://t.me/name" value={channel} data-testid="telegram-channel" onChange={(e) => setChannel(e.target.value)} />
      </label>
      <div className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" disabled={!full || act.busy} data-testid="telegram-submit">
          Check with Telegram and connect
        </button>
      </div>
      <ChannelStatus a={act} testId="telegram-form" />
    </form>
  );
}

function FacebookForm({ accountId, client }: { accountId: string; client: string | null }) {
  const act = useAction();
  const router = useRouter();
  const [figures, setFigures] = useState(false);
  const [practice, setPractice] = useState<FacebookStartView | null>(null);
  const start = () =>
    void act.run(async () => {
      const s = await facebookApi.start(accountId, { redirect_uri: facebookRedirectUri(window.location.origin), with_figures: figures }, client);
      rememberClient(s.state, client);
      if (s.synthetic) {
        setPractice(s);
        return "A practice sign-in has started. Nothing was sent to Facebook.";
      }
      if (!isFacebookDialogUrl(s.authorization_url)) throw new Error("The address for the sign-in is not one of Facebook; it was not opened.");
      window.location.assign(s.authorization_url);
      return "Opening the sign-in of Facebook…";
    });
  const pretend = (s: FacebookStartView) =>
    void act.run(async () => {
      const r = await facebookApi.practiceConsent(s.state, client);
      router.push(`${FB_CALLBACK_PATH}?${new URLSearchParams({ state: r.state, code: r.code, bn_mock: "1" }).toString()}`);
    });
  return (
    <div className="card card-pad stack" data-testid="facebook-form">
      <p className="small">Whoever signs in must be allowed to make posts on the Page. At Facebook, choose the Page and leave the permissions switched on. Then you come back here and confirm the Page.</p>
      <label className="check-row">
        <input type="checkbox" checked={figures} data-testid="facebook-with-figures" onChange={(e) => setFigures(e.target.checked)} /> Also ask for the permission to read the figures of posts
      </label>
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-primary" disabled={act.busy} data-testid="facebook-start" onClick={start}>
          Go to Facebook
        </button>
      </div>
      {practice ? (
        <div role="region" aria-label="Practice sign-in" data-testid="facebook-practice">
          <Notice tone="warn">
            <strong>SIMULATED: this is not Facebook.</strong> This step stands in for its page.{" "}
            <button type="button" className="btn btn-sm" disabled={act.busy} data-testid="facebook-practice-go" onClick={() => pretend(practice)}>
              Sign in for practice
            </button>
          </Notice>
        </div>
      ) : null}
      <ChannelStatus a={act} testId="facebook-form" />
    </div>
  );
}

const FIGURE: Record<string, string> = {
  members: "People in the channel",
};

/** What the platform reports, and nothing else: a missing figure stays missing. */
function Figures({ mode, platform, accountId, may }: { mode: ApiMode; platform: ChannelPlatform; accountId: string; may: boolean }) {
  const act = useAction();
  const load = useCallback(() => avail(channelsApi(platform).figures(accountId)), [platform, accountId]);
  const got = useSandbox(mode, load);
  const table = (v: ChannelFiguresView) =>
    v.items.length ? (
      <ul className="small" data-testid={`${platform}-figures-list`}>
        {v.items.map((x) => (
          <li key={x.post_url ?? "channel"}>
            {x.post_url ? (
              <a href={x.post_url} target="_blank" rel="noreferrer noopener">
                Post
              </a>
            ) : (
              "Channel"
            )}
            , {formatUtc(x.read_at)}
            {x.synthetic ? " (practice)" : ""}:{" "}
            {Object.entries(x.figures)
              .map(([k, n]) => `${FIGURE[k] ?? humanize(k)}: ${typeof n === "number" ? n : `${NOT_REPORTED}${x.not_reported[k] ? ` (${x.not_reported[k]})` : ""}`}`)
              .join(" · ") || NOT_REPORTED}
          </li>
        ))}
      </ul>
    ) : (
      <p className="small muted">No figures were read yet.</p>
    );
  return (
    <details data-testid={`${platform}-figures`}>
      <summary className="small">Figures {CHANNEL_WORDS[platform].name} reports</summary>
      <div className="stack">
        <SectionState state={got.state} retry={got.retry} what="The figures" contract={`GET /sandbox/v1/${platform}/accounts/{id}/figures`} testId={`${platform}-figures-state`}>
          {table}
        </SectionState>
        {may ? (
          <div className="btn-row">
            <button
              type="button"
              className="btn btn-sm"
              disabled={act.busy}
              data-testid={`${platform}-figures-read`}
              onClick={() =>
                void act.run(async () => {
                  await channelsApi(platform).fetchFigures(accountId);
                  got.refresh();
                })
              }
            >
              Read them now
            </button>
          </div>
        ) : null}
        <ChannelStatus a={act} testId={`${platform}-figures`} />
      </div>
    </details>
  );
}
