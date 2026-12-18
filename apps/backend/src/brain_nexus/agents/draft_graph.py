"""Bounded LangGraph StateGraph run INSIDE a Temporal activity (PROTOTYPE, ADR-0004 PROPOSED).

* typed state, explicit max_steps, recursion_limit set; no checkpointer -> no durability.
* model calls go only through a BudgetedHandle bound to one reservation.
"""

from __future__ import annotations

from typing import Protocol, TypedDict

from langgraph.graph import END, START, StateGraph


class _Generator(Protocol):
    def generate(self, prompt: str): ...


class DraftState(TypedDict):
    brief: str
    outline: str
    draft: str
    steps: int
    max_steps: int
    synthetic: bool


def build_draft_graph(handle: _Generator):
    def outline(state: DraftState) -> dict:
        r = handle.generate(f"Outline: {state['brief']}")
        return {"outline": r.output, "steps": state["steps"] + 1, "synthetic": state["synthetic"] and r.synthetic}

    def draft(state: DraftState) -> dict:
        r = handle.generate(f"Draft from outline: {state['outline']}")
        text = (state["draft"] + "\n" + r.output).strip()
        return {"draft": text, "steps": state["steps"] + 1, "synthetic": state["synthetic"] and r.synthetic}

    def route(state: DraftState) -> str:
        # Deterministic stop rule; the graph can never exceed max_steps.
        if state["steps"] >= state["max_steps"] or len(state["draft"]) >= 120:
            return END
        return "draft"

    g = StateGraph(DraftState)
    g.add_node("outline", outline)
    g.add_node("draft", draft)
    g.add_edge(START, "outline")
    g.add_edge("outline", "draft")
    g.add_conditional_edges("draft", route, {"draft": "draft", END: END})
    return g.compile()  # no checkpointer


def run_draft_graph(handle: _Generator, brief: str, max_steps: int = 4) -> DraftState:
    graph = build_draft_graph(handle)
    init: DraftState = {"brief": brief, "outline": "", "draft": "", "steps": 0, "max_steps": max_steps,
                        "synthetic": True}
    return graph.invoke(init, config={"recursion_limit": max_steps + 2})
