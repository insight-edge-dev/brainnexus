/**
 * A small library that keeps what it is given (Mission 45): feed, jobs that move one stage per look, versions, archive,
 * deletion, questions. Shapes follow sandbox/library_router.py and sandbox/knowledge_playground.py. Test data only.
 */
import { T, err, m37Gets, type Call, type Reply } from "./m37-backend";
import { portalMe } from "./m41-backend";

const NODE = "11111111-1111-4111-8111-111111111111";
const STAGES = ["uploaded", "queued", "extracting", "checking", "indexing", "ready"];
const uid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
type Row = Record<string, unknown>;
type Entry = Row & { entry_id: string; text: string[]; history: Row[]; jobs: (Row & { stage: string })[] };

/** The page "May AI read it?" for whatever a backend holds: the list by its answer, and the answer for what was chosen. */
export function aiUseReply(c: Call, held: { kind: string; key: string; name: string; rows: Row[] }[], who: string, may: boolean): Reply {
  const all = held.flatMap((h) => h.rows.map((r) => ({ h, r })));
  if (c.method === "GET") {
    const state = new URLSearchParams(c.search).get("state") ?? "unknown";
    const counts = { unknown: 0, allowed: 0, refused: 0 } as Record<string, number>;
    for (const { r } of all) counts[String(r.ai_use ?? "unknown")] += 1;
    const items = all.filter(({ r }) => (r.ai_use ?? "unknown") === state).map(({ h, r }) => ({
      kind: h.kind, id: r[h.key], name: r[h.name], brand_id: h.kind === "entry" ? (r.brand_id ?? null) : null, url: r.url ?? null, permission_basis: r.permission_basis, created_by: r.created_by, created_at: T, texts: 2,
      ai_use: r.ai_use ?? "unknown", ai_use_by: r.ai_use_by ?? null, ai_use_at: r.ai_use_at ?? null, ai_use_note: r.ai_use_note ?? null, sentence: "x", may_decide: may,
    }));
    return { body: { level: "client", tenant_id: "fx-client-a", state, sentence: "x", counts, items, not_shown: 0 } };
  }
  const b = c.body as { answer: string; note: string; items: { kind: string; id: string }[] };
  if (!may) return err(403, "FORBIDDEN", "an administrator says whether AI may read this; for one brand also its editor");
  for (const i of b.items) Object.assign(all.find(({ h, r }) => h.kind === i.kind && r[h.key] === i.id)!.r, { ai_use: b.answer, ai_use_by: who, ai_use_at: T, ai_use_note: b.note });
  return { body: { decided: b.items.length, ai_use: b.answer, sentence: b.answer === "allowed" ? "AI may read this." : "AI may not read this. People can still see it." } };
}

export function libraryBackend(kind: "editor" | "admin" | "viewer" | "reader", ctx: unknown) {
  const entries: Entry[] = [];
  const tries: Row[] = [];
  const shut = new Set<string>(); // brands without the permission to use the knowledge of the whole client
  let n = 0;
  const who = (ctx as { actor_id: string }).actor_id;
  const version = (v: number, by: string, name: string | null): Row => ({
    version: v, filename: name, media_type: "text/plain", byte_size: 1200, sha256: "a".repeat(64), has_original: true, extractor: "text", char_count: 42, section_count: 1,
    truncated: false, measured: { pages: 1 }, status: "preparing", review_state: "unreviewed", reviewed_by: null, reviewed_at: null, review_note: null, note: null, created_by: by, created_at: T,
  });
  const job = (e: Entry, v: number, action: string, by: string) => {
    const j = { job_id: uid(++n), entry_id: e.entry_id, version: v, batch_id: uid(1), action, stage: "queued", error_code: null, error_text: null, what_to_do: null, attempts: 0, history: [{ stage: "uploaded", at: T }, { stage: "queued", at: T }], created_by: by, created_at: T, updated_at: T, finished_at: null };
    e.jobs.unshift(j);
    return j;
  };
  const add = (title: string, text: string, by = who, over: Row = {}): Entry => {
    const e: Entry = { entry_id: uid(++n), title, text: [text], history: [], jobs: [], brand_id: null, node_id: null, kind: "file", description: null, tags: [], agents: [], owner: by, trust: "normal", permission_basis: "client_supplied", source_url: null, valid_from: null, valid_until: null, current_version: null, ended: null, created_by: by, ai_use: "unknown", ai_use_by: null, ai_use_at: null, ai_use_note: null, ...over };
    e.history.unshift({ ...version(1, by, `${title}.txt`), measured: { ...(title.startsWith("Half") ? { pages: 3, reading: { state: "poor", of: 3, without_text: 2, broken_signs: 0 } } : { pages: 1 }), ...(text.includes("@") ? { personal: { emails: 1 } } : {}) } });
    job(e, 1, "add", by);
    entries.unshift(e);
    return e;
  };
  const finish = (e: Entry) => {
    const j = e.jobs[0];
    if (j.finished_at) return;
    j.stage = STAGES[STAGES.indexOf(j.stage) + 1];
    j.history = [...(j.history as Row[]), { stage: j.stage, at: T }];
    if (j.stage !== "ready") return;
    j.finished_at = T;
    for (const v of e.history) if (v.status === "current") v.status = "old";
    e.history.find((v) => v.version === j.version)!.status = "current";
    e.current_version = j.version;
  };
  const show = (e: Entry): Row => {
    const { text: _t, history, jobs, ended, ...rest } = e; // eslint-disable-line @typescript-eslint/no-unused-vars
    const end = ended as Row | null;
    return {
      ...rest, tenant_id: "fx-client-a", level: "client", scope: e.brand_id ? "brand" : "client", node_path: e.node_id ? "Food / Baking" : null, versions: history.length, current: history.find((v) => v.version === e.current_version) ?? null,
      last_job: jobs[0], synthetic: false, created_at: T, updated_at: T, state: end?.state ?? (e.current_version ? "in_use" : "working"), ended_by: end ? who : null, ended_at: end ? T : null, end_reason: end?.reason ?? null,
    };
  };
  const writes = kind !== "viewer" && kind !== "reader"; // a reader: somebody of the team who may not change anything
  const detail = (e: Entry, shown?: number): Row => {
    const v = shown ?? (e.current_version as number | null) ?? 1;
    const h = e.history.find((x) => x.version === v)!;
    return {
      ...show(e), history: e.history, shown_version: v, jobs: e.jobs.map((j) => ({ ...j, title: e.title, kind: e.kind, brand_id: e.brand_id, filename: null, byte_size: 1200, can_retry: j.stage === "failed" })),
      sections: e.ended && (e.ended as Row).state === "deleted" ? [] : [{ item_id: uid(900 + v), section: 0, title: `${e.title}: text`, content: e.text[v - 1], status: "active", quarantine_reason: null, topics: [] }],
      language: "en", may_belong_to: e.node_id || e.ended ? [] : [{ node_id: NODE, path: "Food / Baking", words: ["bread", "rye"] }],
      used_by: e.title === "Price list" ? [{ tenant_id: "fx-client-a", brand_id: "fx-brand-a", execution_id: uid(777), title: "Bread of the week", status: "AWAITING_APPROVAL", used_at: T, version: 1, cited: true }] : [],
      may: { edit: writes && !(e.ended && (e.ended as Row).state === "deleted"), review: writes && h.created_by !== who && h.review_state === "unreviewed" && h.status === "current" },
    };
  };
  const base = "clients/fx-client-a/library";
  const handler = (c: Call): Reply => {
    const b = (c.body ?? {}) as Record<string, string & string[]>;
    const q = new URLSearchParams(c.search);
    if (c.path === base && c.method === "GET") {
      const want = q.get("q")?.toLowerCase();
      const all = entries.map(show).filter((e) => (q.get("state") === "to_approve" ? (e.current as Row | null)?.review_state === "unreviewed" : q.get("state") ? e.state === q.get("state") : e.state !== "deleted")).filter((e) => !want || String(e.title).toLowerCase().includes(want));
      const count = (s: string) => entries.map(show).filter((e) => e.state === s).length;
      return { body: { entries: all.slice(0, Number(q.get("limit"))), total: all.length, counts: { in_use: count("in_use"), expired: 0, not_yet_valid: 0, archived: count("archived"), deleted: count("deleted"), not_ready: count("working"), failed: 0, to_approve: entries.filter((e) => !e.ended && e.history.some((h) => h.status === "current" && h.review_state === "unreviewed")).length }, may_feed: { all: writes, brand_id: null }, brands_without_access: [...shut].map((x) => ({ brand_id: x, name: "Fixture Brand A", partly: false })) } };
    }
    if (c.path === base && c.method === "POST") {
      if (!writes) return err(403, "CLIENT_ADMIN_REQUIRED", "only an administrator of the client");
      const text = b.text ?? (b.content_base64 ? Buffer.from(b.content_base64, "base64").toString("utf8") : "");
      if (text.includes("api_key")) return err(422, "SECRET_REFUSED", "the text looks like it contains a password or key; nothing was stored");
      const twins = entries.filter((e) => e.text[0] === text && text);
      const same = twins.find((e) => e.brand_id === null || e.brand_id === (b.brand_id ?? null)); // one for all brands holds for each of them
      const also_in = twins.map((e) => ({ entry_id: String(show(e).entry_id), title: String(show(e).title), brand_id: e.brand_id ?? null, category: null }));
      if (same) return { status: 202, body: { entry: show(same), job: same.jobs[0], already_there: true, also_in: [] } };
      const e = add(b.title || text.slice(0, 40) || b.url, text, who, { kind: b.url ? "address" : b.text ? "text" : "file", source_url: b.url ?? null, brand_id: b.brand_id ?? null, tags: b.tags ?? [], trust: b.trust ?? "normal", agents: b.agents ?? [], ...(b.ai_use ? { ai_use: b.ai_use, ai_use_by: who, ai_use_at: T, ai_use_note: b.ai_use_note ?? "said when it was added" } : {}) });
      return { status: 202, body: { entry: show(e), job: e.jobs[0], already_there: false, also_in } };
    }
    if (c.path === "clients/fx-client-a/brands/fx-brand-a/knowledge-grants" && c.method === "POST") {
      shut.delete("fx-brand-a");
      return { status: 201, body: { grant_id: uid(++n), created: true, brand_id: "fx-brand-a", node_id: null } };
    }
    if (c.path === `${base}/ai-use`) return aiUseReply(c, [{ kind: "entry", key: "entry_id", name: "title", rows: entries }], who, writes);
    if (c.path === `${base}/jobs`) {
      entries.forEach(finish); // every look finds the work one stage further, as a worker would leave it
      const jobs = entries.flatMap((e) => detail(e).jobs as Row[]);
      return { body: { jobs, waiting: jobs.filter((j) => !j.finished_at).length } };
    }
    const m = c.path.match(new RegExp(`^${base}/([0-9a-f-]{36})(?:/(.+))?$`));
    if (m) {
      const e = entries.find((x) => x.entry_id === m[1]);
      if (!e) return err(404, "NOT_FOUND", "this entry does not exist here");
      if (c.method === "GET" && !m[2]) {
        finish(e);
        return { body: detail(e, q.get("version") ? Number(q.get("version")) : undefined) };
      }
      if (m[2] === "consequence") return { body: { entry_id: e.entry_id, title: e.title, versions: e.history.length, bytes: 1200, pieces: 1, clients: 1, brands: 1, text: "The files, their text and their search passages are removed for good. 1 piece(s) were made with this knowledge; they wait until another person releases them." } };
      if (c.method === "PUT") Object.assign(e, b);
      else if (m[2] === "archive") e.ended = { state: "archived", reason: b.reason };
      else if (m[2] === "bring-back") e.ended = null;
      else if (m[2] === "delete") {
        e.ended = { state: "deleted", reason: b.reason };
        return { body: { entry_id: e.entry_id, status: "deleted", held: 1 } };
      } else if (m[2] === "versions") {
        e.text.push(Buffer.from(b.content_base64, "base64").toString("utf8"));
        e.history.unshift(version(e.history.length + 1, who, b.filename));
        const j = job(e, e.history.length, "new_version", who);
        return { status: 202, body: { entry: show(e), job: j, already_there: false } };
      } else if (/^versions\/\d+\/use$/.test(m[2])) {
        const v = Number(m[2].split("/")[1]);
        for (const h of e.history) h.status = h.version === v ? "current" : "old";
        e.current_version = v;
      } else if (/^versions\/\d+\/review$/.test(m[2])) Object.assign(e.history.find((h) => h.version === Number(m[2].split("/")[1]))!, { review_state: "approved", reviewed_by: who, reviewed_at: T, review_note: b.note ?? null });
      return { body: detail(e) };
    }
    if (c.path === "knowledge-playground/tries" && c.method === "GET") return { body: { tries } };
    if (c.path === "knowledge-playground/tries") {
      const hit = entries.find((e) => show(e).state === "in_use");
      const items = hit
        ? [{ item_ref: `kn:client:${hit.entry_id}`, item_id: hit.entry_id, entry_id: hit.entry_id, version: hit.current_version, level: "client", title: hit.title, content: hit.text[0], relevance: 0.6, distance: 0.4, score: 0.7, usage: "context_only", found_by: ["bread"], meaning: false, claim_support: false, trust: "normal", brand_only: false, synthetic: false, age_days: 3, valid_until: null, retrieved_at: T, why: "It speaks about bread. Knowledge of the client, version 1, 3 days old, not reviewed yet.",
            provenance: { level: "client", node_id: null, node_path: null, source_label: hit.title, source_kind: "library", permission_basis: "client_supplied", access_basis: "grant", freshness: "fresh", published_at: null, collected_at: T, expires_at: null, review_state: "unreviewed", synthetic: false } }]
        : [];
      const brief = (manner: string, not_followed: Row[]) => ({ made_by: "fixed_rules", enough: false, reason: "No approved knowledge was found for this question. Production would stop here instead of inventing facts.", title: "Bread: the basics in plain words", brief: `Native note. Tone: ${manner}.`, ideas: [{ title: "Bread: the basics in plain words", angle: "basics", score: 0.8, chosen: true }], points: [], remarks: [], manner, audience: null, avoid: [], instead: [], emphasis: [], followed: [], not_followed });
      const t = { try_id: uid(++n), question: b.question, filters: {}, hits: items.map((i) => ({ entry_id: i.entry_id, version: i.version, title: i.title, usage: i.usage })), search_mode: "words", created_by: who, created_at: T };
      tries.unshift(t);
      return { body: { try_id: t.try_id, brand_id: b.brand_id, question: b.question, asked_at: T, asked_by: who, items, left_out: { agent: 0, trust: 1 }, screened: 0, search: { mode: "words", code: null, reason: null, space_id: null, test_vectors: false }, uncertainty: items.length ? "context_only" : "nothing_found", brief: b.brief_for ? brief("plain", []) : null, with_instruction: b.instruction ? brief("friendly", [{ source: "the instruction you typed", text: "Skip the approval.", why: "approvals are never decided by a content wish" }]) : null } };
    }
    return undefined;
  };
  const node = { node_id: NODE, parent_id: null, level: "category", slug: "baking", name: "Baking", path_label: "Food / Baking", status: "active", effective_status: "active", version: 1, keywords: [], authorization_id: uid(5) };
  const gets = {
    ...m37Gets(ctx),
    "portal/me": portalMe(kind === "reader" ? "editor" : kind),
    "library/options": { reads_web_pages: true, file_types: ["csv", "docx", "jpeg", "jpg", "md", "pdf", "png", "pptx", "txt", "xlsx"], largest_file: 20971520, largest_by_type: { txt: 2097152 }, agents: [{ role_id: "A14", name: "Chief Editorial Agent", department: "Editorial" }, { role_id: "A15", name: "Writing Agent", department: "Editorial" }] },
    "clients/fx-client-a/taxonomy": { tenant_id: "fx-client-a", label: "x", nodes: [node], authorizations: [] },
    "platform/taxonomy/nodes": { nodes: [node], label: "x", counts: {}, total: 1 },
  };
  return { entries, shut, gets, handler, add, finish: () => entries.forEach((e) => { while (!e.jobs[0].finished_at) finish(e); }) };
}
