"use client";

/**
 * W23 submission: one credential lifecycle event for one connector of the brand. The credential is a vault
 * REFERENCE only (there is no field for a secret value; the backend refuses secret-looking text and the
 * error names the field, never the value). The reference is never echoed back on this page. Every outcome
 * is a plan pending a human other than the requester; nothing is applied to a vault, provider or connector.
 */
import { useId, useState } from "react";
import type { ChannelList, CredentialEventCreate, CredentialEventResult } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { humanize } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey } from "./shared";

type Op = NonNullable<CredentialEventCreate["operations"]>[number];
type Surface = NonNullable<CredentialEventCreate["exposure_surfaces"]>[number];
const EVENTS: CredentialEventCreate["event"][] = ["onboarding", "rotation", "access_change", "suspected_leak"];
const OPS: { op: Op; refused?: boolean }[] = [
  { op: "read_metadata" },
  { op: "read_insights" },
  { op: "prepare_drafts" },
  { op: "prepare_schedule" },
  { op: "publish", refused: true },
  { op: "account_admin", refused: true },
];
const SURFACES: Surface[] = ["prompt", "log", "export", "browser_storage", "incident_message", "other_brand", "outside_connector", "unknown"];
const METHODS: NonNullable<CredentialEventCreate["rotation_method"]>[] = ["provider_console", "oauth_reauthorization", "manual_vault_update"];
const TOOL = /^[A-Za-z][A-Za-z0-9 -]{1,63}$/;

/** `forClient`: an administrator of the platform records it for one brand of a client. */
export function CredentialEventForm({ brandId, offline, actorId, onDone, forClient = false }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void; forClient?: boolean }) {
  const id = useId();
  const [event, setEvent] = useState<CredentialEventCreate["event"]>("rotation");
  const [connector, setConnector] = useState("");
  const [ref, setRef] = useState("");
  const [grantee, setGrantee] = useState("");
  const [ops, setOps] = useState<Op[]>([]);
  const [tools, setTools] = useState("");
  const [issued, setIssued] = useState("");
  const [expires, setExpires] = useState("");
  const [keep, setKeep] = useState("");
  const [method, setMethod] = useState<CredentialEventCreate["rotation_method"]>(null);
  const [surfaces, setSurfaces] = useState<Surface[]>([]);
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CredentialEventResult | null>(null);
  const channels = useSandbox<ChannelList>(offline ? "offline-demo" : "connected-sandbox", sandboxApi.channels);
  const connectorIds = (channels.state.data?.items ?? []).filter((c) => c.brand_id === brandId).map((c) => c.channel_id);

  const toolList = tools.split(",").map((t) => t.trim()).filter(Boolean);
  const errors: string[] = [];
  if (!brandId) errors.push("Choose a brand first");
  if (!PATTERNS.connector.test(connector)) errors.push("Connector ID: letters, digits, _ . - only");
  if (ref && !PATTERNS.vaultRef.test(ref)) errors.push("Where the credential is kept (client/brand/connection/name, lowercase), never the secret itself");
  if (!PATTERNS.role.test(grantee)) errors.push("Who receives it: the number of an agent, A01 to A65");
  if (toolList.length > 10 || toolList.some((t) => !TOOL.test(t))) errors.push("Tools: up to 10 names (letters, digits, spaces, hyphens)");
  if (issued && !PATTERNS.utcMinute.test(issued)) errors.push("In use since: UTC like 2026-12-01T00:00Z");
  if (expires && !PATTERNS.utcMinute.test(expires)) errors.push("Expires at: UTC like 2027-03-01T00:00Z");
  if (keep && !(/^\d{1,4}$/.test(keep) && Number(keep) >= 1 && Number(keep) <= 3650)) errors.push("Days the data may be kept: a number from 1 to 3650");
  const d = lenErr("Description", description, 3, 500);
  if (d) errors.push(d);
  const ready = !offline && errors.length === 0;

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: CredentialEventCreate = {
        brand_id: brandId,
        event,
        connector_id: connector,
        credential_ref: ref || null,
        grantee_role_id: grantee,
        operations: ops,
        tools: toolList,
        issued_at: issued || null,
        expires_at: expires || null,
        retention_days: keep ? Number(keep) : null,
        rotation_method: method,
        exposure_surfaces: event === "suspected_leak" ? surfaces : [],
        description: description.trim(),
      };
      const out = await sandboxApi.createCredentialEvent(body, newKey());
      setRef(""); // the reference is not kept on screen after submission
      setResult(out);
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const dis = busy || offline;
  return (
    <section className="card" data-testid="w23-form">
      <div className="card-head">
        <div>
          <h2>Record a credential lifecycle event</h2>
          <p>Records one event. Enter where the secret is kept, never the secret itself. Publishing and account administration are never granted: choosing them records a denied attempt.</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
        <div data-testid="w23-limits">
          <Notice tone="info">
            This record changes no key: renewing or withdrawing it happens at the platform itself. It names a planned channel of the brand, not the account that is really connected.
            {forClient ? " It is kept with this client under your name. Somebody of the client who approves decides about it, never the person who recorded it." : ""}
          </Notice>
        </div>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-event`}>Event</label>
            <select id={`${id}-event`} className="select" value={event} disabled={dis} onChange={(e) => setEvent(e.target.value as typeof event)} data-testid="w23-event">
              {EVENTS.map((x) => <option key={x} value={x}>{humanize(x)}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-conn`}>Connector ID</label>
            {connectorIds.length > 0 ? (
              <select id={`${id}-conn`} className="select" value={connector} disabled={dis} onChange={(e) => setConnector(e.target.value)} data-testid="w23-connector">
                <option value="">Choose a channel of this brand</option>
                {connectorIds.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            ) : (
              <input id={`${id}-conn`} className="input" maxLength={120} value={connector} disabled={dis} onChange={(e) => setConnector(e.target.value)} data-testid="w23-connector" />
            )}
          </div>
          <div className="field">
            <label htmlFor={`${id}-ref`}>Credential vault reference (optional; never a secret)</label>
            <input id={`${id}-ref`} className="input" autoComplete="off" spellCheck={false} value={ref} disabled={dis} onChange={(e) => setRef(e.target.value)} data-testid="w23-ref" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-grantee`}>Grantee role ID</label>
            <input id={`${id}-grantee`} className="input" maxLength={3} value={grantee} disabled={dis} onChange={(e) => setGrantee(e.target.value.toUpperCase())} data-testid="w23-grantee" />
          </div>
          <fieldset className="field span-2" disabled={dis}>
            <legend>Operations requested</legend>
            <div className="chip-row">
              {OPS.map(({ op, refused }) => (
                <label key={op} className="check-row">
                  <input type="checkbox" checked={ops.includes(op)} onChange={(e) => setOps((cur) => (e.target.checked ? [...cur, op] : cur.filter((x) => x !== op)))} />
                  {humanize(op)}
                  {refused ? <span className="muted"> (never granted: denied and logged)</span> : null}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="field">
            <label htmlFor={`${id}-tools`}>Tools (comma separated, optional)</label>
            <input id={`${id}-tools`} className="input" value={tools} disabled={dis} onChange={(e) => setTools(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-iss`}>In use since (UTC, optional)</label>
            <input id={`${id}-iss`} className="input" placeholder="2026-12-01T00:00Z" value={issued} disabled={dis} onChange={(e) => setIssued(e.target.value)} data-testid="w23-issued" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-exp`}>Expires at (UTC, optional)</label>
            <input id={`${id}-exp`} className="input" placeholder="2027-03-01T00:00Z" value={expires} disabled={dis} onChange={(e) => setExpires(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-keep`}>Days the data read with it may be kept (optional)</label>
            <input id={`${id}-keep`} className="input" inputMode="numeric" value={keep} disabled={dis} onChange={(e) => setKeep(e.target.value)} data-testid="w23-keep" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-method`}>Rotation method (optional)</label>
            <select id={`${id}-method`} className="select" value={method ?? ""} disabled={dis} onChange={(e) => setMethod((e.target.value || null) as typeof method)}>
              <option value="">Not specified</option>
              {METHODS.map((m) => <option key={m} value={m}>{humanize(m)}</option>)}
            </select>
          </div>
          {event === "suspected_leak" && (
            <fieldset className="field span-2" disabled={dis}>
              <legend>Where it may have been exposed</legend>
              <div className="chip-row">
                {SURFACES.map((x) => (
                  <label key={x} className="check-row">
                    <input type="checkbox" checked={surfaces.includes(x)} onChange={(e) => setSurfaces((cur) => (e.target.checked ? [...cur, x] : cur.filter((y) => y !== x)))} />
                    {humanize(x)}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <div className="field span-2">
            <label htmlFor={`${id}-desc`}>Description (no secret values)</label>
            <input id={`${id}-desc`} className="input" maxLength={500} value={description} disabled={dis} onChange={(e) => setDescription(e.target.value)} data-testid="w23-description" />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="w23-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w23-submit">
            <Icon name="lock" size={14} /> {busy ? "Running security workflow…" : "Record this event"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={result} actorId={actorId} testId="w23-result" what="whether this credential lifecycle plan goes ahead (nothing is applied to a vault)" />}
      </div>
    </section>
  );
}
