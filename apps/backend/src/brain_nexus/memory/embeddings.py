"""Embedding preparation for brand memory (batch 6 lane H; sandbox, pre-T00).

* ``VECTOR_DIM``: the dimension of ``memory_embeddings.embedding`` (migration ``0012_memory_embeddings`` reads it
  from here). It is a *sandbox* dimension chosen for the local synthetic embedder; it is NOT the dimension of any
  provider model. No provider embedding model is selected (PENDING_OWNER): adopting one means a new migration with
  that model's dimension and a re-embedding job, decided by the owner.
* Chunking, normalization and content hashing are deterministic code.
* ``SyntheticHashingEmbedder``: deterministic local feature-hashing embedder. Lexical, not semantic. Every vector it
  produces is ``synthetic=True`` and is stored with ``of_record=false`` (a DB CHECK forbids synthetic-of-record).
* ``GatewayEmbedder``: the only path to a provider embedding. It goes through the provider gateway (a
  ``BudgetedHandle.execute``-shaped callable). Real embedding requests are DISABLED: any non-mock provider is refused
  before the gateway is called, and a non-synthetic response is refused too.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from brain_nexus.connectors.provider_types import Operation, ProviderRequest, ProviderResponse

VECTOR_DIM = 64  # sandbox dimension (see module docstring); changing it requires a new migration
REAL_EMBEDDINGS_ENABLED = False  # not configurable: real embedding requests are DISABLED (zero spend)
MAX_CHUNK_CHARS = 600
CHUNK_OVERLAP_CHARS = 80


class EmbeddingRefused(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


def normalize(text: str) -> str:
    """NFKC, lowercase, punctuation -> space, collapsed whitespace. Used for hashing and the synthetic embedder."""
    t = unicodedata.normalize("NFKC", text).lower()
    t = re.sub(r"[^\w\s%.$-]", " ", t)
    t = re.sub(r"(?<!\d)[.](?!\d)", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk(text: str, max_chars: int = MAX_CHUNK_CHARS, overlap: int = CHUNK_OVERLAP_CHARS) -> list[str]:
    """Split on paragraphs, then sentences; a sentence longer than ``max_chars`` is hard-split with overlap."""
    if max_chars < 50 or not (0 <= overlap < max_chars // 2):
        raise ValueError("invalid chunking parameters")
    clean = unicodedata.normalize("NFKC", text).strip()
    if not clean:
        return []
    out: list[str] = []
    for para in re.split(r"\n\s*\n", clean):  # chunks never span a paragraph boundary
        pieces: list[str] = []
        for sent in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", para).strip()):
            if not sent:
                continue
            while len(sent) > max_chars:
                pieces.append(sent[:max_chars])
                sent = sent[max_chars - overlap:]
            pieces.append(sent)
        cur = ""
        for s in pieces:
            if cur and len(cur) + 1 + len(s) > max_chars:
                out.append(cur)
                cur = s
            else:
                cur = f"{cur} {s}".strip()
        if cur:
            out.append(cur)
    return out


def _l2(v: Sequence[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [0.0] * len(v) if n == 0 else [x / n for x in v]


def cosine_distance(a: Sequence[float], b: Sequence[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 1.0
    return 1.0 - sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


@dataclass(frozen=True)
class EmbeddingBatch:
    embedder_id: str
    vectors: list[list[float]]
    synthetic: bool


class Embedder:
    embedder_id: str

    def embed(self, texts: Sequence[str]) -> EmbeddingBatch:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass(frozen=True)
class SyntheticHashingEmbedder(Embedder):
    """SYNTHETIC. Signed feature hashing of normalized unigrams + bigrams, L2-normalized. Not a model."""

    dim: int = VECTOR_DIM
    embedder_id: str = "synthetic-hash-v1"

    def vector(self, text: str) -> list[float]:
        toks = [t for t in normalize(text).split() if len(t) > 1 or t.isdigit()]
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
        v = [0.0] * self.dim
        for f in feats:
            h = hashlib.blake2b(f.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(h[:4], "big") % self.dim
            v[idx] += 1.0 if h[4] & 1 else -1.0
        return [round(x, 6) for x in _l2(v)]

    def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        return EmbeddingBatch(self.embedder_id, [self.vector(t) for t in texts], synthetic=True)


@dataclass
class GatewayEmbedder(Embedder):
    """Embedding through the provider gateway only. ``execute`` is ``BudgetedHandle.execute`` (or same signature).

    Real embedding requests are DISABLED: ``provider_id`` other than ``mock`` is refused before any call; a
    non-synthetic response is refused; a vector of the wrong dimension is refused (no padding or truncation)."""

    execute: Callable[[ProviderRequest], ProviderResponse]
    tenant_id: str
    brand_id: str
    correlation_id: str
    provider_id: str = "mock"
    dim: int = VECTOR_DIM
    calls: int = field(default=0)

    @property
    def embedder_id(self) -> str:  # type: ignore[override]
        return f"gateway:{self.provider_id}"

    def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        if self.provider_id != "mock" or REAL_EMBEDDINGS_ENABLED:
            raise EmbeddingRefused("REAL_EMBEDDING_DISABLED",
                                   f"provider {self.provider_id!r}: real embedding requests are disabled")
        key = "mememb:" + sha256("\x1f".join([self.tenant_id, self.brand_id, *texts]))[:40]
        req = ProviderRequest(idempotency_key=key, correlation_id=self.correlation_id, tenant_id=self.tenant_id,
                              brand_id=self.brand_id, provider_id=self.provider_id, operation=Operation.EMBEDDING,
                              input_texts=tuple(texts), options={"purpose": "embeddings"})  # routing purpose
        self.calls += 1
        resp = self.execute(req)
        if not resp.synthetic:
            raise EmbeddingRefused("REAL_EMBEDDING_DISABLED", "non-synthetic embedding response refused")
        vecs = [list(v) for v in (resp.embeddings or ())]
        if len(vecs) != len(texts):
            raise EmbeddingRefused("EMBEDDING_INVALID", "embedding count does not match input count")
        if any(len(v) != self.dim for v in vecs):
            raise EmbeddingRefused("EMBEDDING_DIM_MISMATCH",
                                   f"expected dimension {self.dim}; no padding or truncation is applied")
        return EmbeddingBatch(self.embedder_id, [_l2(v) for v in vecs], synthetic=True)


def vec_literal(v: Sequence[float], dim: int = VECTOR_DIM) -> str:
    if len(v) != dim:
        raise ValueError(f"embedding must have {dim} dims")
    return "[" + ",".join(repr(float(x)) for x in v) + "]"
