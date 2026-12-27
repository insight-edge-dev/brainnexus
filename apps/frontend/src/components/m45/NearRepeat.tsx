"use client";

/**
 * An update that says nearly the same as an earlier one on its channel waits for a person (Mission 45, G46-14). The backend compares and
 * holds; this shows both texts and takes the word of somebody who did not plan the update.
 */
import { useState } from "react";
import type { Alike } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { roleBlock } from "../../lib/roles";
import { whatsappApi } from "../../lib/whatsapp-client";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const box = { whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "14rem", overflow: "auto", margin: 0 } as const;

export function NearRepeat({ jobId, a, roles, onDone }: { jobId: string; a: Alike; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const [reason, setReason] = useState("");
  const block = roleBlock(roles, { anyOf: ["publisher", "brand_editor", "release_reviewer"], what: "This step" });
  const done = a.confirmed;
  const go = () =>
    act
      .run(async () => {
        await whatsappApi.alike(jobId, { like: a.posts.map((p) => p.job_id), reason: reason.trim() });
        return "Stored. This update may go on.";
      })
      .then((ok) => {
        if (ok) onDone();
      });
  return (
    <section className="stack" data-testid="near-repeat" data-held={!done} aria-label="Says nearly the same as an earlier update">
      <Notice tone={done ? "info" : "warn"}>
        {done
          ? `This update says nearly the same as an earlier one. ${done.by} looked at both on ${formatUtc(done.at)}: ${done.reason}`
          : "This update says nearly the same as an earlier one on this channel. It waits until a person has looked at both."}
      </Notice>
      {done ? null : (
        <>
          <p className="small" style={{ margin: 0 }}><strong>This update</strong></p>
          <pre className="mono small" style={box} tabIndex={0} aria-label="Text of this update">{a.text}</pre>
          {a.posts.map((p) => (
            <div key={p.job_id} className="stack" style={{ gap: 4 }} data-testid="near-repeat-earlier">
              <p className="small" style={{ margin: 0 }}>
                <strong>Earlier update</strong> · {p.sure ? (p.went_out_at ? `went out ${formatUtc(p.went_out_at)}` : "went out") : "may have gone out, its result is not known yet"} · {Math.round(p.share * 100)} of 100 words are the same
              </p>
              <pre className="mono small" style={box} tabIndex={0} aria-label="Text of the earlier update">{p.text}</pre>
            </div>
          ))}
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              if (reason.trim().length >= 3 && !block && !act.busy) void go();
            }}
          >
            <label className="field">
              <span>Why it may go out all the same</span>
              <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="near-repeat-reason" />
              <span className="field-hint">Whoever planned this update cannot say it. Otherwise cancel the job and change the text.</span>
            </label>
            <div className="btn-row">
              <button type="submit" className="btn btn-sm" disabled={reason.trim().length < 3 || !!block || act.busy} data-testid="near-repeat-go">I looked at both: it may go out</button>
            </div>
            <RoleNote reason={block} testId="near-repeat-role" />
          </form>
        </>
      )}
      <ActionStatus a={act} testId="near-repeat-action" />
    </section>
  );
}
