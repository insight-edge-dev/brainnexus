# Mission 40 — Real Provider Validation Plan

Generated: 2026-12-23 · Branch: `development/dec21-home` · Documentation only — no real calls authorized

## Purpose

This document defines the controlled validation steps for each real provider integration, to be executed only when:
1. The operator has explicitly authorized real provider testing
2. Provider account credentials are available and verified
3. Cost budgets and rate limits are agreed
4. An independent human reviewer is assigned
5. The sandbox test suite is fully green

**Current status: ALL REAL PROVIDERS DISABLED. This document is a plan, not an authorization.**

## Provider inventory

| Provider | Platform | Current state | Adapter location | Required credentials |
|---|---|---|---|---|
| YouTube Data API v3 | YouTube | Disabled (mock only) | `media/providers/youtube.py` | OAuth2 client + refresh token |
| WhatsApp Business API | WhatsApp | Disabled (mock gateway) | `media/providers/whatsapp.py` | Business account + API token |
| OpenAI API | Cross-platform (LLM) | Disabled (mock RT) | `agents/central_brain/llm_runtime.py` | API key |
| Avatar video provider | YouTube/WhatsApp | Disabled (mock) | `media/providers/avatar.py` | API key + avatar consent |
| TTS provider | YouTube | Disabled (mock) | `media/providers/tts.py` | API key |
| Image generation | Cross-platform | Disabled (mock) | `media/providers/image_gen.py` | API key |

## Validation phases

### Phase 1: Read-only API verification (lowest risk)

**YouTube Data API — read-only**
1. Authenticate with OAuth2 (read-only scope: `youtube.readonly`)
2. List channels for the authorized account
3. Verify channel IDs match the 3 registered YouTube channels
4. Fetch public video metadata for one existing video
5. Verify quota usage is within daily limits
6. **Success criteria**: API responds, channel list matches, quota tracked
7. **Rollback**: Revoke OAuth token

**WhatsApp Business API — read-only**
1. Authenticate with the Business API token
2. Fetch account profile and phone number list
3. Verify 7 registered WhatsApp channels exist
4. Fetch message template list (no sends)
5. **Success criteria**: API responds, channel count matches
6. **Rollback**: No state change to roll back

### Phase 2: LLM integration (bounded cost)

**OpenAI API — single-turn validation**
1. Set hard budget: max $1.00 per validation session
2. Send a single research prompt through the LLM runtime
3. Verify response format matches the expected schema
4. Measure latency, token usage, cost
5. Run the W02 research chain end-to-end with one synthetic topic
6. **Success criteria**: Valid structured output, cost within budget, latency < 30s
7. **Rollback**: None needed (stateless); revoke key if compromised

### Phase 3: Write operations (medium risk)

**YouTube — upload test**
1. Create an unlisted test video (< 30s, synthetic content with SANDBOX marker)
2. Set title: "[SANDBOX TEST] Brain Nexus Validation — DELETE"
3. Verify upload receipt matches expected schema
4. Verify video appears in channel video list
5. Delete the test video immediately
6. Verify quota consumption
7. **Success criteria**: Upload → receipt → list → delete, all schema-compliant
8. **Rollback**: Delete test video; if deletion fails, manually remove from YouTube Studio
9. **Cost**: 1 upload quota unit

**WhatsApp — send test**
1. Send a text message to a single test number (operator's own)
2. Message must include: `[SANDBOX TEST] Brain Nexus Validation — not real content`
3. Verify delivery receipt
4. Verify message appears in conversation
5. **Success criteria**: Delivery receipt received, message content matches
6. **Rollback**: None (single test message to own number)
7. **Cost**: 1 message credit

### Phase 4: Image/audio generation (bounded cost)

**Image generation — single test**
1. Set hard budget: max $0.50 per validation session
2. Generate one image with a safe educational prompt
3. Verify image dimensions, format, content appropriateness
4. Store with provider metadata (not as synthetic)
5. **Success criteria**: Image generated, stored, metadata complete
6. **Rollback**: Delete generated asset from store

**TTS — single test**
1. Set hard budget: max $0.50 per validation session
2. Generate one voiceover segment (< 30s, synthetic script)
3. Verify audio format, duration, quality
4. **Success criteria**: Audio generated, duration within bounds
5. **Rollback**: Delete generated audio from store

### Phase 5: Avatar video (highest cost/risk)

**Avatar provider — single test**
1. Requires: recorded consent from avatar owner
2. Set hard budget: max $5.00 per validation session
3. Generate one presenter segment (< 15s, synthetic script)
4. Verify video format, lip sync, quality
5. **Success criteria**: Video generated, format compliant, consent verified
6. **Rollback**: Delete generated video; consent is not revocable
7. **Pre-condition**: Independent reviewer confirms consent is genuine

## Cost budget summary

| Phase | Provider | Max cost per session | Quota impact |
|---|---|---|---|
| 1 | YouTube read | $0 | Minimal quota |
| 1 | WhatsApp read | $0 | None |
| 2 | OpenAI | $1.00 | Token usage |
| 3 | YouTube upload | $0 | 1 upload quota unit |
| 3 | WhatsApp send | ~$0.01 | 1 message credit |
| 4 | Image gen | $0.50 | 1 generation |
| 4 | TTS | $0.50 | 1 generation |
| 5 | Avatar video | $5.00 | 1 generation |
| **Total** | | **$7.01** | |

## Safety controls

1. **Budget enforcement**: Each provider adapter has a `max_cost_per_session` parameter. If the accumulated cost exceeds the budget, the adapter refuses further requests.
2. **Rate limiting**: Adapters enforce per-minute and per-day rate limits matching the provider's documented limits.
3. **Content safety**: All generated content goes through the financial content compliance check (imagery restrictions, disclaimer requirements, bait pattern detection).
4. **Audit trail**: Every real provider request is logged with: timestamp, cost, quota used, request hash, response hash, operator authorization reference.
5. **Kill switch**: `BN_PROVIDERS_DISABLED=true` (default) prevents any real provider call. Must be explicitly set to `false` with operator authorization.
6. **Synthetic marker removal**: Only a governance-approved deployment removes SANDBOX markers from output. The validation plan keeps all markers.

## Acceptance criteria

Each phase is accepted when:
- [ ] All success criteria met
- [ ] Cost within budget
- [ ] No unexpected errors or rate limit violations
- [ ] Audit log complete
- [ ] Independent reviewer has verified the results
- [ ] Provider account remains in good standing

## Authorization record

| Phase | Authorized by | Date | Evidence |
|---|---|---|---|
| 1 | PENDING | — | — |
| 2 | PENDING | — | — |
| 3 | PENDING | — | — |
| 4 | PENDING | — | — |
| 5 | PENDING | — | — |

**No phase may begin until its row is filled by a named human authorizer.**

---
*This is a planning document only. No real provider calls have been made. All provider adapters remain disabled. This plan requires explicit human authorization before execution.*
