# Mission 40 — Capacity and Performance Assessment

Generated: 2026-12-23 · Branch: `development/dec21-home` · Sandbox, pre-T00

## Current resource utilization

### Disk
- **C: drive**: ~56 GB free (of ~240 GB total)
- **Docker VHDX**: ~34 GB
- **Repository**: ~2 GB (including .local outputs)
- **Status**: GREEN (above 30 GB threshold)

### Memory
- Development stack (all services): ~2-3 GB
- Database (PostgreSQL): ~500 MB
- Temporal: ~200 MB
- Frontend dev server: ~300 MB
- Backend workers: ~400 MB

### Database
- Revision: `0036_rc4_gaps`
- Persistent DB: `bn_sandbox_dev`
- Tables: ~50 (with RLS on all tenant-scoped tables)
- Size: Small (sandbox data, 3 synthetic tenants)
- Indexes: All migration-defined indexes present
- No vacuum issues detected

## Render performance benchmarks

### Image rendering (Pillow)
| Operation | Dimensions | Time | Notes |
|---|---|---|---|
| Static creative (plain) | 1080×1080 | ~50ms | White background, text bands |
| Static creative (gradient_brand) | 1080×1080 | ~80ms | Gradient bg with numpy, decorations, text |
| Static creative (split_accent) | 1080×1080 | ~70ms | Split background, accent stripe |
| Thumbnail (gradient_brand) | 1280×720 | ~60ms | Gradient bg, corner circle |
| Thumbnail (dark_modern) | 1080×1920 | ~50ms | Solid dark bg, accent elements |
| Carousel (5 slides + contact sheet) | 1080×1080 × 6 | ~350ms | Individual slides + composite |
| Scene card | 1920×1080 | ~40ms | Per scene in video timeline |

*Times are approximate from the development machine. No formal benchmarking suite.*

### Video rendering (FFmpeg)
| Operation | Dimensions | Duration | Render time | CRF | Notes |
|---|---|---|---|---|---|
| Shorts | 1080×1920 | ~17s | ~3s | 23 | H.264 High, 30fps, AAC |
| Longform | 1920×1080 | ~72s | ~8s | 23 | H.264 High, 30fps, AAC |
| Preview (small) | 480×270 | ~72s | ~2s | 28 | Low-res preview |

*Render time is wall-clock on development machine (no GPU encoding).*

### Audio
| Operation | Duration | Render time | Notes |
|---|---|---|---|
| Synthetic audio bed | 72s | ~100ms | Generated silence with markers |
| Voiceover prep | — | ~10ms | Script segmentation only (no TTS) |

## Demo package generation (full pipeline)

| Package | Files | Size | Time | Notes |
|---|---|---|---|---|
| WhatsApp | 2 | ~65 KB | ~200ms | Card + message text |
| Shorts | 7 | ~4.4 MB | ~5s | MP4 + thumbnail + poster + preview + captions + audio |
| Longform | 7 | ~16 MB | ~12s | MP4 + thumbnail + poster + preview + captions + audio |
| Static | 2 | ~69 KB | ~200ms | Slide + caption |
| Carousel | 8 | ~290 KB | ~500ms | 5 slides + contact sheet + manifest + caption |
| Presenter | 5 | ~6 KB | ~100ms | Script + captions + request JSON (mock) |
| **Total** | **31+** | **~21 MB** | **~18s** | 0 provider requests |

## Scalability considerations

### Current architecture limits (sandbox)
- **Single process**: Backend runs as a single FastAPI process (no horizontal scaling configured)
- **In-process workers**: Temporal workers run in the backend process (dev mode)
- **SQLite for tests**: Some unit tests use SQLite; integration tests use PostgreSQL
- **No caching layer**: No Redis/Memcached configured
- **No CDN**: Static assets served directly by the backend/frontend

### Production scaling plan
1. **Horizontal scaling**: Backend behind a load balancer; Temporal workers as separate deployments
2. **Queue-based media**: Media rendering on dedicated `proto-media` workers (already architected)
3. **Database pooling**: PgBouncer or similar connection pooler
4. **Asset CDN**: Upload rendered assets to object storage (S3/GCS) with CDN
5. **Caching**: Redis for session data, frequently-accessed registry snapshots
6. **Rate limiting**: Per-tenant rate limiting at API gateway level

### Estimated capacity (production, single node)
| Metric | Estimate | Basis |
|---|---|---|
| Concurrent tenants | 50-100 | Based on RLS performance |
| Renders/minute | 60-120 static, 5-10 video | Based on dev benchmarks |
| API requests/second | 100-500 | FastAPI with async handlers |
| Schedule fires/minute | 20-50 | Temporal worker slot count |

*These are rough estimates. Formal load testing is required before production deployment.*

## Resource management guidelines (from Mission 40 §13)

| Free disk | Action |
|---|---|
| ≥30 GB | Normal operations |
| 20-30 GB | Reduce heavy concurrency and artifact generation |
| 10-20 GB | Pause new heavy builds and renders |
| <10 GB | Checkpoint and stop disk-intensive work |

Current status: **56 GB free — normal operations**.

---
*Performance numbers are from development machine benchmarks, not formal testing. Production performance will differ based on hardware, network, and load. This document requires independent review for production planning.*
