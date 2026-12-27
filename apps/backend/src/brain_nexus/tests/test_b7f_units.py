"""B7-F (DB-free): claim points, knowledge augmentation, result summary, configured embedding spaces."""

from __future__ import annotations

from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, ExecutionContext, Trust
from brain_nexus.agents.central_brain.service import b7f_result_summary, b7f_with_memory_knowledge
from brain_nexus.core.contracts import Scope
from brain_nexus.memory.retrieval import claim_points, topic_slugs
from brain_nexus.memory.spaces import DOCS_CANDIDATES, configured_space

H = "a" * 64


def _item(cid, usage, content="Approved note.", origin="human"):
    return {"chunk_id": cid, "content": content, "content_sha256": H, "usage": usage, "verification": "VERIFIED",
            "domain": "brand", "score": 0.5, "tags": ["t"], "verified_financial_knowledge": False,
            "provenance": {"source_ref": f"doc:{cid}", "origin": origin}}


EV = {"version": "v", "evidence_sha256": H, "query_sha256": H, "space": {"space_id": "synthetic-hash-v1"},
      "items": [_item("c1", "claim_support"), _item("c2", "context_only", "Model note.", "model")],
      "claim_support_ids": ["c1", "c2"], "prior_content_duplicates": [], "learning": [], "proposals": [],
      "quality": {"kept": 2}}


def _ctx(items):
    return ExecutionContext(context_version=H, scope=Scope(tenant_id="t", brand_id="b", property_id=None), actor_id="a",
                            items=tuple(items), missing=(), policies=())


def test_claim_points_only_claim_support_even_if_ids_list_is_tampered():
    pts = claim_points(EV)
    assert [p["item_id"] for p in pts] == ["mem:c1"]
    assert pts[0]["source_ref"].startswith("memory_chunk:c1#sha256=aaaaaaaaaaaaaaaa (doc:c1)")
    assert claim_points(None) == [] and claim_points({}) == []


def test_knowledge_augmentation_appends_after_existing_and_dedupes():
    tk = ContextItem(key="topic_knowledge", status=ContextStatus.AVAILABLE, trust=Trust.TRUSTED,
                     source="db:memory_items", value=[{"item_id": "k1", "content": "Approved note.", "source_ref": "s"}],
                     ref_ids=("k1",))
    ev = ContextItem(key="memory_evidence", status=ContextStatus.AVAILABLE, trust=Trust.UNTRUSTED, source="db:x",
                     value={**EV, "items": [_item("c1", "claim_support"), _item("c3", "claim_support", "Other.")],
                            "claim_support_ids": ["c1", "c3"]})
    out = b7f_with_memory_knowledge(_ctx([tk, ev]))
    assert [k["item_id"] for k in out.get("topic_knowledge").value] == ["k1", "mem:c3"]  # c1 duplicates k1's text
    assert out.get("topic_knowledge").ref_ids == ("k1", "mem:c3")
    assert b7f_with_memory_knowledge(_ctx([tk])) == _ctx([tk])  # no evidence: unchanged
    missing = ContextItem(key="topic_knowledge", status=ContextStatus.MISSING, trust=Trust.TRUSTED,
                          source="db:memory_items")
    filled = b7f_with_memory_knowledge(_ctx([missing, ev])).get("topic_knowledge")
    assert filled.status is ContextStatus.AVAILABLE and [k["item_id"] for k in filled.value] == ["mem:c1", "mem:c3"]


def test_result_summary_counts_cited_memory_and_carries_no_text():
    result = {"claims": [{"status": "SUPPORTED", "support": ["mem:c1"]}, {"status": "UNSUPPORTED", "support": []},
                         {"status": "NO_MATERIAL_CLAIM", "support": []}]}
    s = b7f_result_summary(EV, result, [{"chunk_id": "d"}], ["n1"])
    assert s["cited_memory_ids"] == ["mem:c1"] and s["quality"]["material_claims_citing_memory"] == 1
    assert s["quality"]["unsupported_claims"] == 1 and s["prior_content_duplicates"]["draft"] == [{"chunk_id": "d"}]
    assert all("content" not in i for i in s["items"]) and s["synthetic"] is True


def test_topic_slugs_match_feedback_topic_pattern():
    assert topic_slugs("Sourdough bread baking", ("sourdough", "bread")) == (
        "sourdough_bread_baking", "sourdough", "bread", "sourdough_bread")
    assert topic_slugs("", ("2024",)) == ()


def test_configured_space_is_never_usable_and_defaults_to_pending_owner():
    assert configured_space({})["status"] == "PENDING_OWNER"
    assert configured_space({"BN_MEMORY_EMBEDDING_PROVIDER": "openai", "BN_MEMORY_EMBEDDING_MODEL_ID": "m",
                             "BN_MEMORY_EMBEDDING_DIM": "x"})["status"] == "PENDING_OWNER"
    c = configured_space({"BN_MEMORY_EMBEDDING_PROVIDER": "openai", "BN_MEMORY_EMBEDDING_MODEL_ID":
                          "text-embedding-3-small", "BN_MEMORY_EMBEDDING_DIM": "1536"})
    assert c["status"] == "PROPOSED" and c["docs_match"] is True and c["real_embeddings"] == "DISABLED"
    assert c["docs_status"] == "DOCS_READ_UNVERIFIED" and c["space_id"] == "openai:text-embedding-3-small:1536"
    assert configured_space({"BN_MEMORY_EMBEDDING_PROVIDER": "openai", "BN_MEMORY_EMBEDDING_MODEL_ID":
                             "text-embedding-3-large", "BN_MEMORY_EMBEDDING_DIM": "1536"})["docs_match"] is False
    assert all(d["status"] == "DOCS_READ_UNVERIFIED" for d in DOCS_CANDIDATES)


def test_a_passage_without_a_title_is_named_by_whole_words():
    from brain_nexus.core.content_about import opening

    long = "The dough rests for twelve hours in the cold room and is folded twice before it goes into the hot oven of the bakery on Monday mornings."
    pts = claim_points({**EV, "items": [_item("c1", "claim_support", long)]})
    assert pts[0]["title"].endswith(" …") and long.startswith(pts[0]["title"][:-2]) and long[len(pts[0]["title"]) - 2] == " " and len(pts[0]["title"]) <= 60
    old = long[:120]  # as older records keep it
    assert opening(old, "mem:c1").endswith(" …") and long.startswith(opening(old, "mem:c1")[:-2] + " ")
    for title, ref in (("Fees of the plan", "mem:c1"), (old, "kn:brand:1"), (None, "mem:c1"), (long, "mem:c1")):
        assert opening(title, ref) == title
