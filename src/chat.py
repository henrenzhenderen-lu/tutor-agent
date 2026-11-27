"""多轮入口：学生发言由外部写入 pending_student_input，节点不阻塞。"""
from src.graph import MAX_TURNS, graph
from src.nodes import conclude
from src.state import TutorState, initial_state


def run_dialogue(problem: str, student_turns: list[str], return_trace: bool = False):
    """跑一轮多轮对话。

    return_trace=False（默认）：与第 2 天行为完全一致，只返回最终 state。
    return_trace=True：返回 (最终 state, 每轮 trace)，仅供第 3 天评测使用。
    """
    state = initial_state(problem)
    trace = []
    for i, utterance in enumerate(student_turns, 1):
        state["turn_count"] = state.get("turn_count", 0) + 1
        state["pending_student_input"] = utterance
        # 有铺垫题时，本轮发言就是对题的回答；
        # 是否为“纠正诊断”由 graph 入口处的 check_feedback 节点判定并写入
        state["student_answer"] = utterance if state.get("current_question") else None

        messages_before = len(state.get("messages") or [])
        judge_before = state.get("judge_result")
        rounds_before = state.get("scaffold_rounds", 0)

        def _record() -> None:
            new_messages = (state.get("messages") or [])[messages_before:]
            trace.append({
                "turn": i,
                "student": utterance,
                "strategy": state.get("strategy"),
                "judge_result": state.get("judge_result"),
                "judge_before": judge_before,
                "scaffold_rounds": state.get("scaffold_rounds", 0),
                "scaffold_rounds_before": rounds_before,
                "diagnosis": state.get("diagnosis"),
                "diagnoses": list(state.get("diagnosis_history") or []),
                "current_question": state.get("current_question"),
                "difficulty": state.get("current_difficulty"),
                "judge_history": list(state.get("judge_history") or []),
                "snippets": list(state.get("faithfulness_snippets") or []),
                "agent_answer": "\n".join(
                    str(getattr(m, "content", m)) for m in new_messages
                ),
            })

        if state["turn_count"] >= MAX_TURNS:
            print(f"[TURN {i}] 业务轮次达到上限 {MAX_TURNS}，强制走 conclude")
            state.update(conclude(state))
            _record()
            break

        state = graph.invoke(state, config={"recursion_limit": 15})
        print(
            f"[TURN {i}] student: {utterance} | agent strategy: {state.get('strategy')} "
            f"| judge: {state.get('judge_result')}"
        )
        _record()
        if state.get("strategy") == "conclude":
            break

    if return_trace:
        return state, trace
    return state
