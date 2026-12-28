# Website Builder Integration Status

Mission 40 Part 5 audit (sandbox, pre-T00) · 2026-12-23

## RC4 Boundary

The RC4 scope **does not include** a live website builder or CMS. The owner decision
on website and Client Studio scope is **unresolved** (see `composer/spec.py` line 32:
`PENDING_OWNER`; `skills_article.py` line 32: "website destination is disabled: scope
pending an owner decision").

What exists within RC4:

| Component | Status | Location |
|---|---|---|
| W11 article pipeline (7 steps) | IMPLEMENTED | `skills_article.py`, `article_router.py` |
| A25 C066 Google page title/description | IMPLEMENTED | `skills_article.py` |
| A24 C067 URL/canonical consistency | IMPLEMENTED | `skills_article.py` |
| A25 C072 Image SEO | IMPLEMENTED | `skills_b8e_seo.py` |
| A25 C073 Video SEO pages | IMPLEMENTED | `skills_b8e_seo.py` |
| A24 C069 XML sitemap signals | IMPLEMENTED | `skills_b8e_seo.py` |
| A24 C071 Structured data eligibility | IMPLEMENTED | `skills_b8e_seo.py` |
| A24 C074 Mobile/page experience | IMPLEMENTED | `skills_b8e_seo.py` |
| A25 C075 Content freshness | IMPLEMENTED | `skills_b8e_seo.py` |
| A23 C076 Cannibalization diagnosis | IMPLEMENTED | `skills_b8e_seo.py` |
| W13 Organic SEO diagnostics | IMPLEMENTED | `skills_b8e_seo.py` |

## Content Delivery Contract

The article pipeline produces a **structured article package** (W11 output) containing:

1. **Master knowledge brief** (C014) — purpose validation, knowledge gaps
2. **Original article** (C065) — structured sections, sentence-level source tracking
3. **Fact-checked copy** (C038) — verification pass with coverage score
4. **SEO metadata** (C066) — page title, meta description (from verified copy only)
5. **Technical acceptance** (C067) — URL, canonical, indexing report
6. **Distribution plan** (C036) — teaser proposals (website disabled; channel-only)
7. **Compliance record** (O41) — policy disposition, human approval required

### Article Export Format

Each W11 run produces:
- `article_hash` — SHA-256 of the verified copy
- `sections[]` — heading, body, source_refs per section
- `metadata.title` — SEO title (C066)
- `metadata.description` — meta description (C066)
- `metadata.canonical_url` — specification only (C067)
- `metadata.structured_data` — JSON-LD spec (C071, NOT live-validated)
- `compliance.disposition` — PENDING human approval
- `compliance.reviewer` — named independent reviewer required

### Structured Data (JSON-LD / Schema.org)

C071 validates structured data specifications against:
- Syntax correctness (valid JSON-LD)
- Visible-facts-only rule (no fabricated ratings, reviews or prices)
- Schema.org type eligibility (Article, FAQPage, HowTo)
- No invisible or misleading markup

**NOT validated** (requires live site): actual rendering, Google enrichment
eligibility, crawl status, page experience scores.

## What Is NOT Built (PROPOSED Beyond RC4)

| Feature | Status | Notes |
|---|---|---|
| Native AI Website Studio | PROPOSED | Owner decision pending |
| Live CMS / page builder | PROPOSED | No RC4 requirement |
| Blog/article hosting | PROPOSED | Requires hosting infrastructure |
| Live structured data deployment | PROPOSED | Requires live site |
| Sitemap submission | PROPOSED | Requires Search Console access |
| Page experience monitoring | PROPOSED | Requires live crawling |
| Content syndication | PROPOSED | Requires partner integrations |

## Integration Points for Future Website Builder

If a website builder is authorized:

1. **Article export** — W11 package → website CMS via content delivery API
2. **SEO metadata** — C066/C067 output feeds page-level SEO
3. **Structured data** — C071 spec → JSON-LD injection
4. **Image optimization** — C072 alt text and rights → asset pipeline
5. **Content freshness** — C075 update signals → editorial calendar
6. **Brand intelligence** — Intelligence Hub research → content strategy

The content delivery contract is specification-ready. The missing piece is the
hosting/rendering layer and owner authorization.

## Authorization Requirements

Before any website integration can proceed:
- [ ] Owner decision on website scope
- [ ] Hosting infrastructure selection
- [ ] Domain and DNS configuration
- [ ] Content security policy
- [ ] Privacy policy and cookie consent
- [ ] Independent security review
- [ ] Production gate (T19 → T47 → T50)
