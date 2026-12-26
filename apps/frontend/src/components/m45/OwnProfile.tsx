"use client";

/** Mission 45: the own account in words: the name others read, the client and the brands. The name can be changed here. */
import { useCallback, useState } from "react";
import type { OwnNameIn, OwnProfileOut } from "../../contracts/generated";
import { sandboxGet, sandboxPut } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionState } from "../ui/resource";

export function OwnProfile({ roles }: { roles: string }) {
  const load = useCallback(() => sandboxGet<OwnProfileOut>("me/profile"), []);
  const own = useSandbox<OwnProfileOut>("connected-sandbox", load);
  const [text, setText] = useState<string | null>(null);
  const a = useAction();
  return (
    <SectionState state={own.state} retry={own.retry} what="Your name" testId="own-profile-state">
      {(p) => {
        const name = (text ?? p.display_name ?? "").trim();
        const same = name === (p.display_name ?? "");
        return (
          <div className="stack" data-testid="own-profile">
            <dl className="kv">
              <dt>Name</dt>
              <dd data-testid="own-name">{p.display_name ?? "not entered"}</dd>
              <dt>Sign in the records</dt>
              <dd>
                <code data-testid="session-actor">{p.actor_id}</code> <span className="small muted">stays the same, whatever the name is</span>
              </dd>
              <dt>Roles</dt>
              <dd data-testid="session-roles">{roles || "None"}</dd>
              <dt>Client</dt>
              <dd data-testid="own-client">{p.client_name ?? "not reported"}</dd>
              <dt>Brands</dt>
              <dd data-testid="own-brands">
                {p.every_brand ? "All brands" : null}
                {p.brands.length ? `${p.every_brand ? ": " : ""}${p.brands.map((b) => b.name).join(", ")}` : p.every_brand ? " (none yet)" : "None"}
              </dd>
            </dl>
            {p.may_rename ? (
              <form
                className="row"
                style={{ alignItems: "flex-end" }}
                onSubmit={(e) => {
                  e.preventDefault();
                  const body: OwnNameIn = { display_name: name, expected_version: p.version ?? 0 };
                  void a
                    .run(async () => {
                      const stored = await sandboxPut<OwnProfileOut>("me/profile", body);
                      own.refresh();
                      return `Stored: other people of your client now read ${stored.display_name}.`;
                    })
                    .then((ok) => ok && setText(null));
                }}
              >
                <div className="field grow" style={{ maxWidth: 360 }}>
                  <label htmlFor="own-name-input">Name that others see</label>
                  <input id="own-name-input" className="input" maxLength={80} autoComplete="name" value={text ?? p.display_name ?? ""} onChange={(e) => (a.reset(), setText(e.target.value))} data-testid="own-name-input" />
                </div>
                <button type="submit" className="btn btn-primary" disabled={a.busy || same || !name} data-testid="own-name-save">
                  {a.busy ? "Storing…" : "Store the name"}
                </button>
              </form>
            ) : (
              <p className="small muted" data-testid="own-name-why">
                {p.reason}
              </p>
            )}
            <ActionStatus a={a} testId="own-name" />
          </div>
        );
      }}
    </SectionState>
  );
}
