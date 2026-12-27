# Selection files

A client chooses what they would like to have: a plan, extras, and content for its brands. The page **Client Studio selections**
(`/client-studio`) calculates the choice and gives it as a file. The file can be read in later, also by another person of the same
client. That makes a **draft**. Another named person accepts or rejects it.

Nothing is bought, billed or switched on by any of these steps. No subscription, invoice, credit, brand, account or permission changes.

*Status: beyond RC4 (PROPOSED). Independent design; it follows no other product's format.*

## The file

JSON in UTF-8, at most 100 kilobytes (100,000 bytes). Name of the format: `brain-nexus.selection-file`, version `1`.

| Field | What it is |
|---|---|
| `format`, `version` | always the two values above |
| `content.file_id` | the file's own id (UUID); a file is read in once for a client |
| `content.client` | id of the client it belongs to |
| `content.made_at` | when it was made, UTC, `2026-12-27T10:28:51Z` |
| `content.choice.plan` | id of the plan |
| `content.choice.pay_every` | `month` or `year`: the period that is calculated |
| `content.choice.extras[]` | `extra` (id) and `count` (1 to 100) |
| `content.choice.brands[]` | `brand` (id, or `null` for a brand that is not set up yet) and `pieces[]` |
| `…pieces[]` | `channel`, `format` and `pieces_per_month` (1 to 1000) |
| `content.prices` | `plan_terms_version`, `credit_price_version`: the prices it was calculated with; `null`: there was none |
| `content.costs` | `currency` (`INR`), `before_tax` (`true`), `total_paisa`; `null`: it could not be calculated |
| `checksum` | SHA-256 (hex) of `{"content", "format", "version"}` as JSON with sorted keys, no spaces, UTF-8 |

Every field is needed and no other is allowed, so a file has no room for a name, an address, a note, a key or a secret. The ids are ids
of this application.

**The checksum is no signature.** It finds damage and careless changes. Somebody who knows this page can write a fitting one. Therefore
nothing in the file is trusted: the sign-in decides who may read it in, and the costs are calculated again.

## The costs

`core/selection_costs.py` calculates one period from the prices stored at that moment: the plan, its extras, and the credits the pieces
use beyond those of the plan and the chosen credit extras, at the stored price of a credit. The amount is before tax, because no tax rate
is stored.

Only prices that count are used: a second named person approved them (migration 0089; entries from before 0089 keep the state they had).
If a needed price is missing, not decided or not approved, the total is "cannot be calculated", with the reason. It is never zero and never a
guess. If a price is only an example, the page says so.

The figure in the file is for its reader. When it differs from the calculated one, the draft says so in plain words, and whether the
prices changed since then or the figure in the file is wrong. A waiting draft also shows the costs of today. Whoever accepts sends the
total they saw; when it is no longer the one of today, the answer is `PRICES_CHANGED` and they look again.

## Who

A person of the client's own team with the role `tenant_admin` or `brand_editor` and access to the whole client. A platform administrator and
a viewer only read. The person who read a file in cannot decide about it, also not with a second account.

Audit entries: `studio.selection_exported`, `studio.selection_imported`, `studio.selection_accepted`, `studio.selection_rejected`.

## Refusals

A refusal stores nothing.

| Code | When |
|---|---|
| `FILE_TOO_LARGE` | more than 100 kilobytes |
| `FILE_NOT_READABLE` | no JSON, a field is missing, wrong, twice or not known |
| `FILE_WRONG_FORMAT`, `FILE_WRONG_VERSION` | another kind of file, or a version that cannot be read here |
| `FILE_CHANGED` | the checksum does not fit |
| `OTHER_CLIENT` | it belongs to another client |
| `FILE_KNOWN` | it was read in already |
| `UNKNOWN_PLAN`, `UNKNOWN_EXTRA`, `UNKNOWN_BRAND`, `UNKNOWN_CHANNEL`, `UNKNOWN_FORMAT` | not offered or not there today |
| `NOT_IN_PLAN` | the plan does not include this content or channel |
| `OUTSIDE_LIMITS` | an amount, or the number of brands or channels, is not allowed |
| `CHOSEN_TWICE` | the same extra, brand or content is there twice |
| `SECOND_PERSON`, `ALREADY_DECIDED` | the same person, or decided before |
| `COSTS_NOT_KNOWN`, `PRICES_CHANGED` | accepting without costs, or with costs that are no longer those of today |
| `OLD_SELECTION` | a draft that an earlier version of the page stored; it can only be rejected |

## Routes and storage

`GET /sandbox/v1/client-studio/selections` · `POST …/selections/file` (a choice, gives the file) · `POST …/selections` (a file, gives the draft)
· `POST …/selections/{selection_id}/decision`. The table is `studio_receipts` of migration 0070; no migration was added.

Rollback: take the commit back. Drafts stay in the table and do nothing.
