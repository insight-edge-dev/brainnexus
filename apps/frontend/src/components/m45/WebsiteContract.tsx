"use client";

/**
 * What is agreed with a website builder (Mission 45; G46-09, D47-13; GET publishing/website-contract). Read only: the parts of a page
 * and of the receipt are taken from the answer, so the page never names a part that the contract does not have.
 */
import type { WebsiteContractView } from "../../contracts/generated";
import { humanize } from "../../lib/format";
import { publishingApi } from "../../lib/publishing-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError } from "../m37/common";

const PART: Record<string, string> = {
  site: "The website it is for", path: "Its address on the website", expected_version: "The version it replaces, so that nobody's change is covered up", language: "Its language",
  search: "What search engines are told: title, description, and whether it may be listed", blocks: "The content in its order", claims: "Each claim with its source and the day it was checked",
  links: "Each link with its purpose", needs: "What the page relies on, and until when that counts",
};
const BLOCK: Record<string, string> = { heading: "headings", paragraph: "paragraphs", quote: "quotes", list: "lists", picture: "pictures with a description" };
const RECEIPT: Record<string, string> = {
  ref: "its own number for the hand-over", key: "the key of the job", digest: "the fingerprint of the page", version: "the new version", state: "whether it is a draft or public", address: "the address",
  before_version: "the version before", before_digest: "the fingerprint of the page before", at: "the time", synthetic: "whether it was practice",
};
/** What a builder has to be able to do. Kept per version of the contract: a new version shows none of this until it is written down. */
const DUTIES: Record<string, string[]> = {
  "1": [
    "Take a whole page at once, or refuse it and change nothing. The same job sent twice makes one page.",
    "Say later what became of a job, also when its first answer was lost.",
    "Show what really stands at an address, on a phone and on a desk. Only this counts as published.",
    "Put an earlier version back, or take a new page away again.",
  ],
};

const fields = (schema: Record<string, unknown>): string[] => Object.keys((schema.properties ?? {}) as object);
function blocksOf(schema: Record<string, unknown>): string[] {
  const blocks = ((schema.properties ?? {}) as Record<string, { items?: { discriminator?: { mapping?: Record<string, string> } } }>).blocks;
  return Object.keys(blocks?.items?.discriminator?.mapping ?? {});
}
const said = (words: Record<string, string>, keys: string[]) => keys.map((k) => words[k] ?? humanize(k).toLowerCase());

export function WebsiteContract() {
  const { state } = useSandbox<WebsiteContractView>("connected-sandbox", publishingApi.websiteContract);
  const d = state.data;
  return (
    <section className="card" data-testid="website-contract" aria-labelledby="website-contract-h">
      <div className="card-head">
        <div>
          <h2 id="website-contract-h">Website: what is agreed with a builder</h2>
          <p>How an approved page would be handed to the program that builds the website. Read only.</p>
        </div>
        {d ? <span className="badge badge-neutral" data-testid="website-contract-state">{d.on ? "On" : "Switched off"}</span> : null}
      </div>
      <div className="card-body stack">
        {state.error ? <ActionError error={state.error} testId="website-contract-error" /> : !d ? <p className="small muted" role="status">Loading what is agreed…</p> : (
          <>
            <p style={{ margin: 0 }} data-testid="website-contract-version">Version {d.contract} of the agreement. {d.synthetic ? "It was tried with a stand-in only, never with a real website." : ""}</p>
            {d.missing.length ? (
              <div data-testid="website-contract-missing">
                <strong>Missing before a real website is reached</strong>
                <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{d.missing.map((m) => <li key={m.code}>{m.text}</li>)}</ul>
              </div>
            ) : null}
            <details>
              <summary>What a page has, and what a builder has to supply</summary>
              <div className="stack" style={{ marginTop: 8 }}>
                <div data-testid="website-contract-page">
                  <strong>A page</strong>
                  <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
                    {fields(d.page_schema).map((k) => <li key={k}>{PART[k] ?? humanize(k)}{k === "blocks" && blocksOf(d.page_schema).length ? `: ${said(BLOCK, blocksOf(d.page_schema)).join(", ")}` : ""}</li>)}
                  </ul>
                </div>
                <div data-testid="website-contract-builder">
                  <strong>The builder</strong>
                  <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
                    {(DUTIES[d.contract] ?? []).map((t) => <li key={t}>{t}</li>)}
                    <li>Answer each hand-over with a receipt: {said(RECEIPT, fields(d.receipt_schema)).join(", ")}.</li>
                  </ul>
                </div>
              </div>
            </details>
          </>
        )}
      </div>
    </section>
  );
}
