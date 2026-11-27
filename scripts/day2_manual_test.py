"""第 2 天手工验收：路径 A（正常）+ 路径 B（诊断被否定）。"""
import contextlib
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.chat import run_dialogue
from src.graph import MAX_TURNS
from src.tools import judge_impl

PROBLEM = "物体在斜面上静止，求摩擦力"


def _judge_regression() -> bool:
    """路径 B 判题回归：纠正诊断不能被当成正确答题。"""
    question = "推箱子没动，水平方向受哪两个力"
    answer = "不是受力分析，是我运动学公式记混了"
    print("=" * 24 + " 路径 B 判题回归 " + "=" * 24)
    result = judge_impl(question, answer, "受力分析")
    print(f"[CASE] question={question} | student_answer={answer} | judge_result={result}")
    return result == "wrong"


def _run(case_name: str, turns: list[str]) -> tuple[dict, str]:
    print("=" * 24 + f" {case_name} " + "=" * 24)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        state = run_dialogue(PROBLEM, turns)
    trace = buffer.getvalue()
    print(trace, end="")
    print("-" * 60)
    print(
        f"摘要: strategy={state.get('strategy')} | scaffold_rounds={state.get('scaffold_rounds')} "
        f"| judge={state.get('judge_result')} | turn_count={state.get('turn_count')} "
        f"| snippets={len(state.get('faithfulness_snippets') or [])} "
        f"| diagnosis={state.get('diagnosis')} | feedback={state.get('student_feedback')} "
        f"| rediag={state.get('rediagnose_count')}"
    )
    return state, trace


def main() -> None:
    ok_judge = _judge_regression()
    print()

    state_a, trace_a = _run(
        "路径 A：正常",
        ["这道题我完全不知道从哪下手", "好像是重力沿斜面的分力", "懂了，谢谢"],
    )
    ok_a = (
        state_a.get("scaffold_rounds", 0) >= 1
        and "judge_result=wrong" in trace_a
        and "judge_result=correct" in trace_a
        and len(state_a.get("faithfulness_snippets") or []) >= 1
        and state_a.get("strategy") == "conclude"
    )
    print(f"PATH A: {'PASS' if ok_a else 'FAIL'}")

    print()

    # state_b, trace_b = _run(
    #     "路径 B：诊断被否定",
    #     ["不是受力分析，是我运动学公式记混了", "懂了"],
    # )
    state_b, trace_b = _run(
        "路径 B：诊断被否定",
        [
            "这道题我完全不知道从哪下手",  # 第1轮：触发第一次诊断
            "不是受力分析，是我摩擦力方向搞反了",  # 第2轮：纠正，写入 student_feedback
            "懂了"
        ],
    )
    diagnoses = [line.strip() for line in re.findall(r"diagnosis=(.+)", trace_b)]
    first = diagnoses[0] if len(diagnoses) > 0 else "<missing>"
    second = diagnoses[1] if len(diagnoses) > 1 else "<missing>"
    print(f"[DIAGNOSES] 1={first} | 2={second}")
    ok_b = (
        trace_b.count("[NODE] diagnose") >= 2
        and len(diagnoses) >= 2
        and first == "受力分析"
        and "摩擦" in second
        and second != first
        and state_b.get("rediagnose_count", 0) >= 1
        and state_b.get("student_feedback") is None  # 反馈已被 diagnose 消费清空
        and (state_b.get("strategy") == "conclude" or state_b.get("turn_count", 0) >= MAX_TURNS)
    )
    print(f"PATH B: {'PASS' if ok_b else 'FAIL'}")
    print(f"JUDGE REGRESSION: {'PASS' if ok_judge else 'FAIL'}")
    print(f"DAY2: {'PASS' if ok_a and ok_b and ok_judge else 'FAIL'}")


if __name__ == "__main__":
    main()
