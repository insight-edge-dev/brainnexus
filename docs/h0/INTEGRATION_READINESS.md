# Integration & Entitlement Readiness (H0)

| Integration | In current scope? | Spec position | Entitlement | Engineering now |
|---|---|---|---|---|
| WhatsApp Channels (7) | Yes | "Never assume Business Messaging API is Channels API"; "Use authorized channel publishing method if available; otherwise approved human workflow"; fallback "Manual admin" | UNVERIFIED | Mock gateway + manual-admin publish workflow with receipt capture; no browser automation |
| YouTube (3) | Yes | Native profiles `youtube/shorts`, `youtube/long_form` | UNVERIFIED (per-channel OAuth upload rights) | Mock uploader; real adapter disabled |
| OpenAI | Yes (primary model) | "OpenAI primary; optional providers disabled" | No spend approval | Mock provider; real adapter behind flag OFF |
| Gemini, Runway, HeyGen, ElevenLabs | Named in Premium tool planning | Optional, disabled | No spend approval | Interface + mock only |
| Claude / Anthropic | Mentioned as optional | Optional, disabled | — | Interface only if needed |
| Cloudinary | Rarely referenced | Not justified for current scope | — | Not planned |
| Market data providers | Required for financial content claims | Permitted sources + claim ledger (L03) | UNVERIFIED (licensing) | Synthetic fixtures only |
| SEO / X / Instagram / Telegram | OFF | Must prove deny state | n/a | Isolation tests only |
| Facebook | EXCLUDED | — | n/a | Isolation test only |
| Slack / Email | Optional comms | Team-owned, non-blocking | Pending | None until details supplied |

No real API call, purchase, trial activation or publication is authorized. Every real adapter ships disabled and requires T50 + exact-route entitlement evidence.
