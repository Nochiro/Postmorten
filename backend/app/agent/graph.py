from langgraph.graph import END, StateGraph

from .nodes import correlate, draft, gather_evidence, hypothesize, review, route_after_review, verify_claims
from .state import IncidentState
from ..investigation import validate_initial_state


workflow = StateGraph(IncidentState)


workflow.add_node("validate_investigation", validate_initial_state)
workflow.add_node("gather_evidence", gather_evidence)
workflow.add_node("correlate", correlate)
workflow.add_node("hypothesize", hypothesize)
workflow.add_node("draft", draft)
workflow.add_node("verify_claims", verify_claims)
workflow.add_node("review", review)
workflow.set_entry_point("validate_investigation")
workflow.add_edge("validate_investigation", "gather_evidence")
workflow.add_edge("gather_evidence", "correlate")
workflow.add_edge("correlate", "hypothesize")
workflow.add_edge("hypothesize", "draft")
workflow.add_edge("draft", "verify_claims")
workflow.add_edge("verify_claims", "review")
workflow.add_conditional_edges("review", route_after_review, {"draft": "draft", "end_review": END})

graph = workflow.compile()
