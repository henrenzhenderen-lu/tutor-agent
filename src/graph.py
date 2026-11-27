"""组装 StateGraph，compile，并提供入口。

await_answer 是 every-turn 的暂停点：graph.invoke 到这里就返回，
下一轮由 chat.run_dialogue 写入 pending_student_input 后重新 invoke。
"""
from langgraph.graph import END, START, StateGraph

from src.edges import (
    route_after_check_feedback,
    route_after_diagnose,
    route_after_explain,
    route_after_judge,
    route_after_start,
)
from src.nodes import (
    await_answer,
    check_feedback,
    conclude,
    diagnose,
    explain,
    generate_question,
    judge,
    retrieve_node,
)
from src.state import TutorState, initial_state

# 业务轮次上限（与 LangGraph recursion_limit 是两层独立保险）
MAX_TURNS = 12


def build_graph():
    graph = StateGraph(TutorState)
    graph.add_node("diagnose", diagnose)
    graph.add_node("retrieve_node", retrieve_node)
    graph.add_node("generate_question", generate_question)
    graph.add_node("await_answer", await_answer)
    graph.add_node("check_feedback", check_feedback)
    graph.add_node("judge", judge)
    graph.add_node("explain", explain)
    graph.add_node("conclude", conclude)

    graph.add_conditional_edges(START, route_after_start, {
        "check_feedback": "check_feedback",
    })
    graph.add_conditional_edges("diagnose", route_after_diagnose, {
        "generate_question": "generate_question",
        "retrieve_node": "retrieve_node",
        "conclude": "conclude",
    })
    graph.add_edge("generate_question", "await_answer")
    # check_feedback 每轮只在 invoke 开头执行一次；await_answer 显示本轮输入后暂停
    graph.add_edge("await_answer", END)
    graph.add_conditional_edges("check_feedback", route_after_check_feedback, {
        "diagnose": "diagnose",
        "judge": "judge",
        "explain": "explain",
        "retrieve_node": "retrieve_node",  # 新增
        END: END,
    })
    graph.add_conditional_edges("judge", route_after_judge, {
        "retrieve_node": "retrieve_node",
        "generate_question": "generate_question",
        "explain": "explain",
    })
    graph.add_edge("retrieve_node", "explain")
    graph.add_conditional_edges("explain", route_after_explain, {
        "conclude": "conclude",
        "generate_question": "generate_question",
    })
    graph.add_edge("conclude", END)
    return graph.compile()


graph = build_graph()


def run_once(problem: str) -> TutorState:
    """单次 invoke（保留第 1 天入口），始终带 recursion_limit。"""
    return graph.invoke(initial_state(problem), config={"recursion_limit": 15})
