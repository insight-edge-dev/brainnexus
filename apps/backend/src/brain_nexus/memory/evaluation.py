"""Retrieval quality evaluation (batch 6 lane H). SYNTHETIC: a small hand-written labelled set about a fictional
brand, plus recall@k / precision@k / MRR. Results are synthetic measurements of the sandbox embedder + ranking; they
are not evidence about any real provider model and cannot satisfy a gate.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, cosine_distance
from brain_nexus.memory.ranking import rank

SYNTHETIC = True

# Fictional brand notes (no real company, product, figure or claim).
CORPUS: dict[str, str] = {
    "tone-1": "Our tone is calm, plain and friendly. Avoid hype words and exclamation marks in captions.",
    "tone-2": "Write short sentences. Explain one idea per post and use plain everyday words.",
    "aud-1": "The core audience is first-time savers aged 25 to 40 who want simple budgeting habits.",
    "aud-2": "Students follow the channel for weekly budgeting checklists and saving challenges.",
    "fmt-1": "Short vertical videos under 60 seconds perform best on the weekend morning slot.",
    "fmt-2": "Carousel posts with five slides get more saves than single image posts.",
    "risk-1": "Never promise returns or guaranteed profit. Every market statement needs a cited source.",
    "risk-2": "Do not give personal investment advice; describe concepts and point to official guidance.",
    "brand-1": "The brand colours are deep teal and warm sand; the logo always sits on a light background.",
    "brand-2": "Mascot Pip the owl appears only in the intro card, never in disclaimer frames.",
}

QUERIES: list[tuple[str, frozenset[str]]] = [
    ("what tone should captions use", frozenset({"tone-1", "tone-2"})),
    ("who is the audience for budgeting content", frozenset({"aud-1", "aud-2"})),
    ("which video format performs best", frozenset({"fmt-1"})),
    ("can we promise guaranteed returns", frozenset({"risk-1", "risk-2"})),
    ("brand colours and logo background", frozenset({"brand-1"})),
    ("where does the mascot owl appear", frozenset({"brand-2"})),
    ("carousel slides versus single image posts", frozenset({"fmt-2"})),
    ("personal investment advice rules", frozenset({"risk-2"})),
]


@dataclass(frozen=True)
class EvalReport:
    k: int
    recall_at_k: float
    precision_at_k: float
    mrr: float
    queries: int
    synthetic: bool = True

    def as_dict(self) -> dict:
        return {"k": self.k, "recall_at_k": self.recall_at_k, "precision_at_k": self.precision_at_k,
                "mrr": self.mrr, "queries": self.queries, "synthetic": self.synthetic}


def evaluate(retrieve: Callable[[str, int], Sequence[str]], k: int = 3,
             queries: Sequence[tuple[str, frozenset[str]]] = QUERIES) -> EvalReport:
    """``retrieve(query, k)`` returns ranked document ids. Macro-averaged metrics."""
    if not queries:
        raise ValueError("no queries")
    rec = prec = rr = 0.0
    for q, relevant in queries:
        got = list(retrieve(q, k))[:k]
        hits = [d for d in got if d in relevant]
        rec += len(set(hits)) / len(relevant)
        prec += len(hits) / k
        rr += next((1.0 / (i + 1) for i, d in enumerate(got) if d in relevant), 0.0)
    n = len(queries)
    return EvalReport(k, round(rec / n, 4), round(prec / n, 4), round(rr / n, 4), n)


def local_retriever(corpus: dict[str, str] = CORPUS) -> Callable[[str, int], list[str]]:
    """DB-free retriever using the same synthetic embedder and ranking as ``MemoryIntelligence.search`` (all items
    treated as approved, human-origin, created now, so ranking reduces to relevance)."""
    emb = SyntheticHashingEmbedder()
    now = datetime.now(timezone.utc)
    vecs = {d: emb.vector(t) for d, t in corpus.items()}

    def retrieve(query: str, k: int) -> list[str]:
        q = emb.vector(query)
        cands = [{"chunk_id": d, "distance": cosine_distance(q, v), "created_at": now, "approval": "APPROVED",
                  "origin": "human"} for d, v in vecs.items()]
        return [r["chunk_id"] for r in rank(cands, now, k)]

    return retrieve
