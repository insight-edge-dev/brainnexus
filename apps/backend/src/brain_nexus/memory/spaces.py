"""Embedding spaces (batch 7 lane F; sandbox, pre-T00).

An *embedding space* is one (provider, model, dimension, normalization) combination. Vectors from two spaces are not
comparable, so every stored embedding is bound to exactly one space and similarity is only ever computed inside one.

* Registry: table ``memory_embedding_spaces`` (migration ``0015_memory_spaces``). Status ``PROPOSED | VERIFIED |
  DISABLED``. A non-synthetic space can only be ``VERIFIED`` with a named human verifier and time (DB CHECK); code
  never verifies a space. The app role can only read the registry.
* DB binding: ``memory_embeddings.space_id`` (= ``embedder_id``) with a composite FK ``(space_id, dim)`` to the
  registry and ``CHECK (vector_dims(embedding) = dim)``: a row can never carry a vector of another space's dimension.
* Code check (``require_usable``): before an embedding is stored or a similarity query runs, the embedder's space
  must be registered, not ``DISABLED``, of the same dimension, and (for a non-synthetic space) ``VERIFIED``.
* The only usable space today is the deterministic local ``synthetic-hash-v1`` (64 dims, L2): the test space.
* Real provider spaces are *configuration*, never defaults: ``BN_MEMORY_EMBEDDING_PROVIDER``,
  ``BN_MEMORY_EMBEDDING_MODEL_ID`` and ``BN_MEMORY_EMBEDDING_DIM`` (git-ignored local config). Unset = PENDING_OWNER.
  ``DOCS_CANDIDATES`` records what the OpenAI documentation listed when it was read on 2026-12-20; the status is
  ``DOCS_READ_UNVERIFIED`` (not verified against the live API, no price approved, no cap). Real embedding requests stay
  disabled (``embeddings.REAL_EMBEDDINGS_ENABLED = False``) whatever is configured.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from brain_nexus.memory.embeddings import VECTOR_DIM, EmbeddingRefused

SPACE_STATUSES = frozenset({"PROPOSED", "VERIFIED", "DISABLED"})
SYNTHETIC_SPACE_ID = "synthetic-hash-v1"  # == SyntheticHashingEmbedder.embedder_id

# Read from the OpenAI documentation on 2026-12-20. NOT verified against the API, NOT approved, NOT priced here.
DOCS_CANDIDATES: tuple[dict[str, Any], ...] = (
    {"provider": "openai", "model_id": "text-embedding-3-small", "dim": 1536, "normalization": "l2",
     "status": "DOCS_READ_UNVERIFIED", "docs_read_on": "2026-12-20"},
    {"provider": "openai", "model_id": "text-embedding-3-large", "dim": 3072, "normalization": "l2",
     "status": "DOCS_READ_UNVERIFIED", "docs_read_on": "2026-12-20"},
)


@dataclass(frozen=True)
class EmbeddingSpace:
    space_id: str
    provider: str
    model_id: str | None
    dim: int
    normalization: str
    status: str
    synthetic: bool

    def as_dict(self) -> dict[str, Any]:
        return {"space_id": self.space_id, "provider": self.provider, "model_id": self.model_id, "dim": self.dim,
                "normalization": self.normalization, "status": self.status, "synthetic": self.synthetic}


SYNTHETIC_SPACE = EmbeddingSpace(SYNTHETIC_SPACE_ID, "local", None, VECTOR_DIM, "l2", "VERIFIED", True)


def space_id_for(provider: str, model_id: str, dim: int) -> str:
    return f"{provider}:{model_id}:{dim}"


def configured_space(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The owner-configured real space (local config only). Returns a PENDING_OWNER record when unset or invalid;
    never a usable space: a configured space is at most PROPOSED until a human verifies it in the registry."""
    e = os.environ if env is None else env
    provider, model = (e.get("BN_MEMORY_EMBEDDING_PROVIDER") or "").strip(), \
        (e.get("BN_MEMORY_EMBEDDING_MODEL_ID") or "").strip()
    raw_dim = (e.get("BN_MEMORY_EMBEDDING_DIM") or "").strip()
    if not provider or not model or not raw_dim:
        return {"status": "PENDING_OWNER", "reason": "provider, model id and dimension are not configured",
                "real_embeddings": "DISABLED"}
    try:
        dim = int(raw_dim)
    except ValueError:
        return {"status": "PENDING_OWNER", "reason": "dimension is not an integer", "real_embeddings": "DISABLED"}
    if not 1 <= dim <= 16000:
        return {"status": "PENDING_OWNER", "reason": "dimension out of range", "real_embeddings": "DISABLED"}
    doc = next((c for c in DOCS_CANDIDATES if c["provider"] == provider and c["model_id"] == model), None)
    return {"status": "PROPOSED", "space_id": space_id_for(provider, model, dim), "provider": provider,
            "model_id": model, "dim": dim, "normalization": "l2",
            "docs_match": None if doc is None else doc["dim"] == dim,
            "docs_status": None if doc is None else doc["status"], "real_embeddings": "DISABLED"}


def _row(conn: Connection, space_id: str) -> EmbeddingSpace | None:
    r = conn.execute(text("SELECT space_id, provider, model_id, dim, normalization, status, synthetic"
                          " FROM memory_embedding_spaces WHERE space_id = :s"), {"s": space_id}).mappings().first()
    return None if r is None else EmbeddingSpace(**dict(r))


def list_spaces(conn: Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT space_id, tenant_id, provider, model_id, dim, normalization, status, synthetic, verified_by,"
        " docs_ref FROM memory_embedding_spaces ORDER BY space_id")).mappings()]


def require_usable(conn: Connection, space_id: str, dim: int, synthetic: bool) -> EmbeddingSpace:
    """Code-side space check (the DB FK/CHECK is the second layer). Raises ``EmbeddingRefused``."""
    sp = _row(conn, space_id)
    if sp is None:
        raise EmbeddingRefused("EMBEDDING_SPACE_UNREGISTERED", f"embedding space {space_id!r} is not registered")
    if sp.status == "DISABLED":
        raise EmbeddingRefused("EMBEDDING_SPACE_DISABLED", f"embedding space {space_id!r} is disabled")
    if sp.dim != dim:
        raise EmbeddingRefused("EMBEDDING_SPACE_DIM_MISMATCH",
                               f"space {space_id!r} has dimension {sp.dim}, vector has {dim}")
    if sp.synthetic != synthetic:
        raise EmbeddingRefused("EMBEDDING_SPACE_MISMATCH", "synthetic vectors only in a synthetic space and vice versa")
    if not sp.synthetic and sp.status != "VERIFIED":
        raise EmbeddingRefused("EMBEDDING_SPACE_UNVERIFIED",
                               f"space {space_id!r} is {sp.status}: a human must verify model and dimension first")
    return sp


__all__ = ["DOCS_CANDIDATES", "EmbeddingSpace", "SPACE_STATUSES", "SYNTHETIC_SPACE", "SYNTHETIC_SPACE_ID",
           "configured_space", "list_spaces", "require_usable", "space_id_for"]
