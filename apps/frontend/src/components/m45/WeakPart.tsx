"use client";

/**
 * A weak figure of one video, the part of exactly that version it speaks about, and one limited test of it (Mission 45, TR12-03). The backend
 * names both; a person says here what the other version is, and the plan waits for a second person in the Learning Center.
 */
import Link from "next/link";
import { useState } from "react";
import type { PiecePerformanceItem } from "../../contracts/generated";
import { experimentsApi } from "../../lib/experiments";
import { shortId } from "../../lib/format";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { newKey } from "../forms/shared";
import { ActionStatus, RoleNote, useAction } from "../m37/common";

type Weak = NonNullable<PiecePerformanceItem["weak"]>;

export function WeakParts({ pieces, roles }: { pieces: PiecePerformanceItem[]; roles: string[] | null }) {
  const found = pieces.filter((x) => x.weak);
  if (!found.length) return null;
  return (
    <>
      <h4>Weak figures, and the part they speak about</h4>
      <ul className="list" data-testid="weak-parts">
        {found.map((x) => <One key={x.job_id} x={x} w={x.weak as Weak} roles={roles} />)}
      </ul>
    </>
  );
}

function One({ x, w, roles }: { x: PiecePerformanceItem; w: Weak; roles: string[] | null }) {
  const act = useAction();
  const [open, setOpen] = useState(false);
  const [other, setOther] = useState("");
  const [planned, setPlanned] = useState(false);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.learningProposer);
  const ready = other.trim().length >= 5 && !act.busy && !block;
  const plan = () =>
    act
      .run(async () => {
        await experimentsApi.plan({ ...w.test, version_b: other.trim() }, newKey());
        return "Planned. It starts when another person has approved it.";
      })
      .then((ok) => {
        if (!ok) return;
        setPlanned(true);
        setOpen(false);
      });
  return (
    <li className="list-row" data-testid="weak-part" data-part={w.part}>
      <div className="stack" style={{ gap: 6, minWidth: 0, overflowWrap: "anywhere", width: "100%" }}>
        <strong>{x.title ?? "Title not reported"} {x.synthetic ? <span className="badge badge-warn">test data</span> : null}</strong>
        <p className="small" style={{ margin: 0 }}>{w.text}</p>
        <p className="small" style={{ margin: 0 }} data-testid="weak-part-version">
          <strong>{w.part_label}, version {w.version}:</strong> {w.words ? `“${w.words}”` : w.file_sha256 ? `file ${shortId(w.file_sha256)}` : "its words are not stored"}
        </p>
        <p className="small" style={{ margin: 0 }}>{w.test_text}</p>
        {planned ? null : open ? (
          <form className="stack" onSubmit={(e) => { e.preventDefault(); if (ready) void plan(); }}>
            <label className="field">
              <span>How is it made in the other version?</span>
              <input className="input" maxLength={300} value={other} onChange={(e) => setOther(e.target.value)} data-testid="weak-part-other" />
              <span className="field-hint">Name one thing only, for example: It begins with a question.</span>
            </label>
            <div className="btn-row">
              <button type="submit" className="btn btn-sm btn-primary" disabled={!ready} data-testid="weak-part-plan">Save the plan for the second person</button>
              <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
            </div>
          </form>
        ) : (
          <div><button type="button" className="btn btn-sm" disabled={!!block} onClick={() => setOpen(true)} data-testid="weak-part-open">Plan this test</button></div>
        )}
        <RoleNote reason={block} testId="weak-part-role" />
        <ActionStatus a={act} testId="weak-part-action" />
        {planned ? <p className="small" style={{ margin: 0 }}><Link href="/learning">Open the comparisons in the Learning Center</Link></p> : null}
      </div>
    </li>
  );
}
