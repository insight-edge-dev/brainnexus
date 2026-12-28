/** Mission 45 (PROPOSED ADR-0078): answers of GET generation-activation. Invented people and prices. */
import type { GenerationActivationOut } from "../../src/contracts/generated";

export const activation = (over: Partial<GenerationActivationOut> = {}): GenerationActivationOut => ({
  server: true, environment: "staging", you: "owner", open: false, organization: "platform-operator", config_sha256: "a".repeat(64), missing: [], in_force: null, waiting: null, ended: null,
  used: { openai_microcredits: 0, elevenlabs_microcredits: 0, heygen_microcredits: 0, total_microcredits: 0 }, most: { provider_microcredits: 500_000_000, total_microcredits: 1_500_000_000, days: 3660 },
  prices: [{ provider_id: "openai", model: "fx-image", unit: "one picture", usd_in: null, usd_out: "0.0400", page: "https://openai.com/api/pricing/" }],
  owner_statement: "I approve that this server orders real AI content up to these amounts.", review_statement: "I am not the person who approved this.",
  checks: [{ id: "prices", text: "I compared every price." }, { id: "ceilings", text: "The amounts are what the owner wants." }, { id: "clients", text: "A client needs its own budget." }, { id: "stop", text: "I know where to end it." }],
  may_approve: false, may_confirm: false, may_end: false, why_not: null, accounts_read_at: null, accounts_fresh: false, ...over,
});

/** A development computer: there is nothing to open. */
export const NO_SERVER = activation({ server: false, environment: null, prices: [] });
