# OpenAI activation guide: the first controlled evaluation (sandbox, pre-T00)

This is the single guide for the first real OpenAI evaluation. It replaces the step lists in `B7_A`, `B8_A`, `B9_1` and `OPENAI_STAGING_EVALUATION.md`.

The evaluation is **two requests**: 1 TEXT and 1 STRUCTURED, both on `gpt-6-luna` with 16 output tokens each. The worst case is **1,200 µcr (≈ USD 0.0012)**, and the GO caps the run at 2,000 µcr.

It is **not** a production GO. T19, T47, T50 and T51 stay pending, and production stays on HOLD.

## Ground rules

- An AI agent is **never** recorded as a named human. The human-only commands (`owner-verify`, `authorize`, `billing-approve`, `go`, `reconcile`) refuse in three cases:
  - an AI or CI session marker is set (`CLAUDECODE`, `CI`, …);
  - stdin or stdout is not an interactive terminal;
  - the person does not type back the exact phrase, which contains their full name, the action and a fresh code.
- Whoever runs the smoke is the **operator**. It may be a human, or an AI session acting under the explicit operator identity `ai-operator`. That identity is allowed only if the billing approver and the GO giver name it as the operator. An `ai-…` operator is always audited as **not human**.
- Use placeholders as written, for example `<owner full name>`. Never put a secret in a flag. `--evidence-ref` is a non-secret reference to your dated, signed decision.
- Roles are **PROPOSED**:
  - `account_owner` does owner verification, provider authorization and the GO.
  - An **independent** `billing_approver` approves the spend and reconciles it. This must not be the owner, authorizer or operator; the check compares both the id and the full name.
  - The µcr conversion is 1 µcr = USD 0.000001 (PROPOSED).

## Commands

Run every command from the repository root in **PowerShell**. `dev.ps1` forwards every argument to `./dev.sh` through Git Bash.

If a human-only command reports `INTERACTIVE_TERMINAL_REQUIRED` in your console, open a **Git Bash** window and run the same `./dev.sh openai …` line there. From PowerShell the equivalent is:

```powershell
& "C:\Program Files\Git\bin\bash.exe" ./dev.sh openai <subcommand> <flags>
```

| # | Who | Action | Command |
|---|---|---|---|
| 0 | operator | Generate the git-ignored config: routes and rates marked `AI_DOCS_READ`, adapter disabled. Use `--force` to refresh it; a backup is kept. This is not an approval. | `.\dev.ps1 openai prepare-config --force` |
| 1 | Owner | **Owner verification.** First re-check the model ids and prices on the official pages listed in `.local/providers.json` → `_generated.sources` (see the table below). The command makes the file OWNER_VERIFIED, enables the adapter and records its SHA-256. | `.\dev.ps1 openai owner-verify --name "<owner full name>" --actor-id <owner actor id> --evidence-ref <dated decision ref>` |
| 2 | Owner | **Provider authorization.** Approves the staging evaluation only, with the model allow-list. It also writes the named-human staging authorization and the registry override. | `.\dev.ps1 openai authorize --name "<owner full name>" --actor-id <owner actor id> --evidence-ref <ref> --models gpt-6-luna` |
| 3 | Independent `billing_approver` | **Billing approval** of USD 5 total / 0.05 per request / 0.50 per run / 1.00 per day, or lower. It expires in ≤ 7 days. This step also **names the operator**. | `.\dev.ps1 openai billing-approve --name "<billing approver full name>" --actor-id <billing actor id> --evidence-ref <ref> --operator-id <operator id> --operator-name "<operator name>"` (optional: `--max-microcredits N --per-request N --per-run N --daily N --expires-days D`) |
| 4 | Owner, not the operator | **Written GO** for one run: 2 requests, 2,000 µcr, ≤ 24 h. | `.\dev.ps1 openai go --name "<owner full name>" --actor-id <owner actor id> --evidence-ref <ref> --operator-id <operator id>` (defaults: `--max-requests 2 --max-microcredits 2000 --expires-hours 24`) |
| 5 | Owner, in the OpenAI console | Set the project budget to ≤ USD 5. | console |
| 6 | operator | Check readiness. The result must be `READY`, except the real-execution flag. | `.\dev.ps1 openai readiness --db --human` and `.\dev.ps1 openai smoke-plan` |
| 7 | operator | **First controlled evaluation.** The flag applies to this shell only. | see below |
| 8 | `billing_approver` | **Usage reconciliation.** Compare the `usage-reconciliation` lines from step 7 with the OpenAI usage export. For each `UNCERTAIN` request, settle or release it; it is never re-sent. | `.\dev.ps1 openai reconcile --name "<billing approver full name>" --actor-id <billing actor id> --evidence-ref <usage export ref> --request-key <key> --actual-microcredits <N>` (or `--no-charge`) |
| 9 | Owner | Rotate the API key after the run. | console + root `.env` (editor; never echoed) |

> **Before step 8 works:** `dev.sh` must also forward `reconcile`. Main has to add `reconcile` to the
> `owner-verify|authorize|billing-approve|go)` case in the Batch 9 `dev.sh` block. Until main does that, a Git Bash
> window can run the script directly with the same flags (it then uses the runtime environment's database settings):
> `apps/backend/.venv/Scripts/python.exe apps/backend/scripts/openai_activation.py reconcile …`.

Step 7, as the operator in PowerShell:

```powershell
$env:BN_PROVIDER_REAL_ENABLED = '1'
.\dev.ps1 openai smoke --live --confirm-spend --max-microcredits 2000 --actor <operator id>
Remove-Item Env:BN_PROVIDER_REAL_ENABLED
```

The smoke refuses unless every record from steps 1–4 exists for **this** config file's hash. The run then does the following, in order:

1. Sends at most 2 requests through the gateway. The gateway applies the ADR-0017 order, the zero-cap default, the activation records and the GO budget.
2. Writes a `kind=smoke` report.
3. **Automatically ends the GO and revokes the provider approval and the staging authorization.** These are recorded as REVOKE rows with attestation `SYSTEM_AUTO_DISABLE`.
4. Prints `usage-reconciliation`.

A request that might have been charged without a result is marked `UNCERTAIN`. It is never retried; only step 8 resolves it.

## Shutdown, revoke and kill

Stopping is never blocked.

- `.\dev.ps1 openai revoke --what ALL --reason "<reason>"`. Use `--what GO|PROVIDER_APPROVE|BILLING_APPROVE|OWNER_VERIFY` to revoke one record only.
- `.\dev.ps1 openai kill --reason "<reason>"` is the emergency shutdown. Resuming afterwards needs an authorizer.
- Remove `BN_PROVIDER_REAL_ENABLED` from the shell, or set it to `0`.
- `.\dev.ps1 openai status` shows the live records (read-only).

## What the owner verifies (AI_DOCS_READ 2026-12-21; details in `apps/backend/config/openai_models.example.json` → `reverification_fm2`)

| Purpose | Model | USD / 1M tokens (Standard, ≤ 272K input) | Source |
|---|---|---|---|
| text, structured, creative | `gpt-6-luna` | in 0.10 · cached 0.01 · cache write 0.125 (30m) · out 0.50 | developers.openai.com/api/docs/pricing, /models/gpt-6-luna |
| claims, compliance, reasoning, research | `gpt-6.2-sol` | in 2.00 · cached 0.10 · cache write 2.50 (30m) · out 10.00 | /pricing, /models/gpt-6.2-sol |
| embeddings | `text-embedding-3-small` | 0.02 | /pricing |
| speech (Realtime API) | `gpt-realtime-2.1-mini` | text in 0.60 · text out 2.40 · audio out 20.00 | /models/gpt-realtime-2.1-mini |
| image generation | `gpt-image-2.6-flare` | token-priced; **no per-image price** | /guides/image-generation |

Two items are refused until the owner adds bounds that are not published:

- **Image generation.** It needs OWNER_VERIFIED `image_cost_ceilings` per (size, quality), plus a per-image rate.
- **Image *input*.** It needs `image_input_max_units_per_image` on the model's rate, because the vision multiplier for `gpt-6-luna` and `gpt-6.2-sol` is not published.

Rollback: revoke ALL, then delete `.local/providers.json` and `.local/provider_gateway.json`, or restore their `.bak-*` copies.
