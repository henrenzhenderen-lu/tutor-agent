"""LangGraph 状态定义（第 1 天：字段名与类型严格固定）。"""
from typing import Annotated, Literal, TypedDict

from langgraph.graph.message import add_messages


class TutorState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    original_problem: str
    diagnosis: str | None
    student_answer: str | None
    judge_result: Literal["correct", "wrong", "unknown"] | None
    strategy: Literal["diagnose", "retrieve", "generate_question",
                      "await_answer", "judge", "explain", "conclude"]
    scaffold_rounds: int
    max_scaffold_rounds: int
    student_says_understood: bool
    faithfulness_snippets: list[str]
    # 第 2 天新增字段（第 1 天字段一个都不改）
    current_question: str | None
    current_question_answer: str | None
    pending_student_input: str | None
    student_feedback: str | None
    turn_count: int
    # 诊断否定回退：已重新诊断次数 + 诊断历史（第 2 天补充）
    rediagnose_count: int
    diagnosis_history: list[str]
    judge_history: list[str]
    # 第 5 天新增：当前铺垫题难度，以及上一题题面（用于真降难度、避免重复出题）
    current_difficulty: str
    last_question: str | None


def initial_state(problem: str) -> TutorState:
    """工厂函数：给定题目，返回初始状态。"""
    return {
        "original_problem": problem,
        "diagnosis": None,
        "student_answer": None,
        "judge_result": None,
        "strategy": "diagnose",
        "scaffold_rounds": 0,
        "max_scaffold_rounds": 3,
        "student_says_understood": False,
        "faithfulness_snippets": [],
        "current_question": None,
        "current_question_answer": None,
        "pending_student_input": None,
        "student_feedback": None,
        "turn_count": 0,
        "rediagnose_count": 0,
        "diagnosis_history": [],
        "judge_history": [],
        "current_difficulty": "easy",
        "last_question": None,
    }
