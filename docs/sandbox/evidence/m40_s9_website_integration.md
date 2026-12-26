# M40 Section 9 — Website Integration Verification

**Date**: 2026-12-23  
**Branch**: `development/dec21-home`  
**Commit**: `55d1c5d`  
**Classification**: SANDBOX / PRE-T00 / NO LIVE PUBLISHING

---

## 1. Article Pipeline (W11)

- **29 articles** in the system (all HELD status — awaiting human approval)
- Article rules enforced:
  - `min_knowledge_items`: 2
  - `min_sections`: 2  
  - `min_words`: 50
  - `duplicate_purpose_threshold`: 0.6
  - `website_publishing_enabled`: **false**
  - `website_scope`: **PENDING_OWNER_DECISION**
- Gates: "Unique purpose distinct from existing content", "No duplicated low-value mass pages; claims evidenced"
- Not-run checks: `crawlability_and_indexability` (C068) — NOT_RUN (requires live site)

## 2. SEO Diagnostics (W13)

- **0 SEO diagnostic runs** — endpoint exists but no runs executed (expected: no live site to audit)
- Endpoint: `GET /sandbox/v1/seo-diagnostics/runs`

## 3. Platform Readiness

| Platform | State | Channels | Live | Publish Path |
|---|---|---|---|---|
| whatsapp | ENABLED_PLANNING | 7 | false | manual work order + synthetic receipt |
| youtube | ENABLED_PLANNING | 3 | false | prepared videos.insert (never sent) |
| instagram | DISABLED_BY_SCOPE | 0 | false | none (denied) |
| x | DISABLED_BY_SCOPE | 0 | false | none (denied) |
| telegram | DISABLED_BY_SCOPE | 0 | false | none (denied) |

Additional disabled platforms (from publishing capabilities): facebook, google_seo, website

**live_publishing_enabled**: false  
**production**: HOLD

### Blockers (all enabled platforms)
- `LIVE_PUBLISHING_OFF`: requires T19 → T47 → T50 named human GO → T51
- `NATIVE_ACCOUNT_ENTITLEMENT_PENDING`: private exact-scope account entitlement
- Platform-specific: OAuth client pending (YouTube), channel admin access pending (WhatsApp)

## 4. Publishing Capabilities

- WhatsApp adapter: `whatsapp_manual_work_order+experimental_gateway`
- Formats: channel_update
- Disabled platforms: facebook, google_seo, instagram, telegram, website, x
- **live_publishing_enabled: false**

## 5. Channel Inventory

- **19 total channels** (planning phase only):
  - 7 WhatsApp channels (brand-synthetic-a-whatsapp-1..7)
  - 3 YouTube channels (brand-synthetic-a-youtube-1..3)
  - Plus additional channels for other brands
- None configured for live delivery (configured_count: 0)

## 6. Compliance Summary

- ✓ Website publishing disabled (`website_publishing_enabled: false`)
- ✓ All articles HELD (none published)
- ✓ No live publishing on any platform (`live_publishing_enabled: false`)
- ✓ Disabled platforms provably denied (DISABLED_BY_SCOPE, publish_path: "none (denied)")
- ✓ SEO not run (no live site to audit)
- ✓ Production gate requires T19 → T47 → T50 → T51 chain
