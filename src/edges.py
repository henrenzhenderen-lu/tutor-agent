"""条件边函数（第 2 天：多轮状态驱动 + 讲解必须带检索依据）。"""
from langgraph.graph import END

# 诊断被否定后的重诊断上限；超过则不再诊断，直接走讲解
MAX_REDIAGNOSE = 2


def route_after_start(state):
    """每轮 invoke 只在这里检查一次学生输入，之后再决定 judge / diagnose。"""
    return "check_feedback"


def route_after_check_feedback(state):
    """否定诊断则回退；未听懂且有题待判才进 judge。"""
    # 重诊断超限时 check_feedback 会把 strategy 标记为 explain 并清空反馈，避免下轮重复触发
    if state.get("student_says_understood") and state.get("strategy") == "retrieve":
        return "retrieve_node"
    if state.get("strategy") == "explain":
        return "explain"
    if state.get("student_feedback"):
        if state.get("rediagnose_count", 0) >= MAX_REDIAGNOSE:
            return "explain"
        return "diagnose"
    if state.get("current_question") and state.get("judge_result") is None:
        return "judge"
    return "diagnose" if not state.get("diagnosis") else END


def route_after_diagnose(state):
    if state.get("student_says_understood"):
        return "conclude"
    # 超纲：diagnose 直接标记 explain，跳过出题，先检索再讲解边界
    if state.get("strategy") == "explain":
        return "retrieve_node"
    if state.get("diagnosis") and state.get("scaffold_rounds", 0) < state.get("max_scaffold_rounds", 3):
        return "generate_question"
    return "retrieve_node"


def route_after_judge(state):
    # 第 2 天修复：答对也要先检索教材，讲解必须有依据
    if state.get("judge_result") == "correct":
        return "retrieve_node"
    if state.get("scaffold_rounds", 0) >= state.get("max_scaffold_rounds", 3):
        return "explain"
    return "generate_question"


def route_after_explain(state):
    # 超纲问题说明完边界就收尾，不再出铺垫题
    if state.get("diagnosis") == "超纲问题":
        return "conclude"
    if state.get("student_says_understood"):
        return "conclude"
    # 不能回到 retrieve_node：否则 explain→retrieve_node→explain 原地打转，
    # 学生一直不说“懂了”就会撞上 GraphRecursionError。
    if state.get("scaffold_rounds", 0) >= state.get("max_scaffold_rounds", 3):
        return "conclude"
    return "generate_question"
