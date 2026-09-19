"""The investigation graph.

load_data -> detect_anomalies -+-> build_hypothesis -> retrieve_context -> self_critique
                               |        ^                                       |
                               |        +---- insufficient & retries left ------+
                               |                                                | sufficient / out of retries
                               |        +-- more anomalies -- generate_chart <--+
                               |        v                        | done
                               +-----------------------> synthesize_report -> send_email -> END
"""
from langgraph.graph import END, START, StateGraph

from agent import nodes
from agent.state import AgentState


def build_graph():
    g = StateGraph(AgentState)
    for name in ["load_data", "detect_anomalies", "build_hypothesis", "retrieve_context",
                 "self_critique", "generate_chart", "synthesize_report", "send_email"]:
        g.add_node(name, getattr(nodes, name))

    g.add_edge(START, "load_data")
    g.add_edge("load_data", "detect_anomalies")
    g.add_conditional_edges("detect_anomalies", nodes.route_after_detect,
                            ["build_hypothesis", "synthesize_report"])
    g.add_edge("build_hypothesis", "retrieve_context")
    g.add_edge("retrieve_context", "self_critique")
    g.add_conditional_edges("self_critique", nodes.route_after_critique,
                            ["build_hypothesis", "generate_chart"])
    g.add_conditional_edges("generate_chart", nodes.route_after_chart,
                            ["build_hypothesis", "synthesize_report"])
    g.add_edge("synthesize_report", "send_email")
    g.add_edge("send_email", END)
    return g.compile()


graph = build_graph()
