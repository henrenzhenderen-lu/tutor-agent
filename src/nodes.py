"""第 2 天节点：真实工具调用 + 多轮输入（节点名与第 1 天保持一致）。"""
from langchain_core.messages import AIMessage

from src import retriever
from src.edges import MAX_REDIAGNOSE
from src.state import TutorState
from src.tools import diagnose_impl, generate_question_impl, judge_impl, llm_text

_UNDERSTOOD_WORDS = ("懂了", "明白了", "会了", "谢谢")
# 学生否定诊断的表达（第 2 天回归：纠正诊断不是答题，不能送进 judge）
_NEGATION_WORDS = ("不是", "不对", "搞错", "搞反", "记混", "其实是")
# 超纲信号：命中则不走诊断出题，直接讲边界并拉回原题
_OUT_OF_SCOPE_WORDS = (
    "微积分", "微分", "导数", "积分", "大学", "高中", "超出初中", "超纲",
    "洛伦兹", "相对论", "量子", "动量定理", "动量守恒", "偏微分",
)
_OUT_OF_SCOPE_LINE = (
    "这个问题超出初中范围，教材（知识库）里没有对应内容，我不覆盖这部分，"
    "建议先回到原题，用初中方法分析。"
)


def _is_out_of_scope(text: str) -> bool:
    t = text or ""
    return any(word in t for word in _OUT_OF_SCOPE_WORDS)


def _is_diagnosis_negation(text: str) -> bool:
    t = text or ""
    # 排除疑问句式，避免"是不是""对不对"被当成否定
    t = t.replace("是不是", "").replace("对不对", "")
    return any(word in t for word in _NEGATION_WORDS)


def _trace(name: str, state: TutorState) -> None:
    print(
        f"[NODE] {name} | rounds={state.get('scaffold_rounds', 0)} "
        f"| judge={state.get('judge_result')}"
    )


def _parse_qa(text: str) -> tuple[str, str]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    question = next((line[3:] for line in lines if line.startswith("题面：")),
                    lines[0] if lines else "")
    answer = next((line[3:] for line in lines if line.startswith("答案：")),
                  "教材片段中未给出明确答案")
    return question.strip(), answer.strip()


def check_feedback(state: TutorState) -> dict:
    """每轮 invoke 开头执行一次：识别“纠正诊断”并写入 student_feedback。"""
    _trace("check_feedback", state)
    # 学生原文由多轮入口写入 pending_student_input / student_answer，不另喂参数
    answer = state.get("student_answer") or state.get("pending_student_input") or ""
    if any(word in answer for word in _UNDERSTOOD_WORDS):
        print(f"  检测到学生表示已听懂：{answer}")
        return {"student_says_understood": True, "strategy": "retrieve"}
    feedback = state.get("student_feedback")
    if not feedback and _is_diagnosis_negation(answer):
        feedback = answer
        print(f"  检测到诊断否定，写入 student_feedback={feedback}")

    if not feedback:
        return {}

    count = state.get("rediagnose_count", 0)
    if count >= MAX_REDIAGNOSE:
        print(f"  重新诊断已达上限 {MAX_REDIAGNOSE}，不再诊断，直接讲解")
        # 清空反馈避免下一轮重复触发；strategy 作为本轮走讲解的标记
        return {"student_feedback": None, "strategy": "explain"}

    # 不清空学生原文：本轮 await_answer 还要读取它并与 TURN 打印保持一致
    return {"student_feedback": feedback, "strategy": "diagnose"}


def diagnose(state: TutorState) -> dict:
    _trace("diagnose", state)
    problem = state.get("original_problem", "")
    feedback = state.get("student_feedback")
    utterance = state.get("pending_student_input") or state.get("student_answer") or ""
    # 规则先判超纲：命中则不诊断、不出题，交给 retrieve_node -> explain 说明边界并拉回
    if _is_out_of_scope(utterance) or _is_out_of_scope(problem):
        print(f"  命中超纲信号：{utterance or problem}")
        history = list(state.get("diagnosis_history") or []) + ["超纲问题"]
        return {
            "diagnosis": "超纲问题",
            "diagnosis_history": history,
            "student_feedback": None,
            "strategy": "explain",
        }
    if feedback:
        utterance += f"\n上次诊断被学生否定，学生原话：{feedback}，请重新诊断"
        print(f"  依据学生反馈重新诊断：{feedback}")
    result = diagnose_impl(problem, utterance)
    print(f"  diagnosis={result}")
    history = list(state.get("diagnosis_history") or []) + [result]
    return {
        "diagnosis": result,
        "diagnosis_history": history,
        # 重新诊断次数只在本轮确实由反馈触发时 +1
        "rediagnose_count": state.get("rediagnose_count", 0) + (1 if feedback else 0),
        # 反馈已消费，清空避免同一句话反复触发重新诊断；学生原文保留给 await_answer
        "student_feedback": None,
        "strategy": "diagnose",
    }


def retrieve_node(state: TutorState) -> dict:
    _trace("retrieve_node", state)
    diagnosis = state.get("diagnosis")
    query = f"{diagnosis} {state['original_problem']}" if diagnosis else state["original_problem"]
    docs = retriever.retrieve(query, k=3)
    print(f"  query={query!r} -> {len(docs)} 条")
    for doc in docs:
        print(f"  source={doc.metadata.get('source')} | {doc.page_content[:80]}")
    return {
        "faithfulness_snippets": [doc.page_content for doc in docs],
        "strategy": "retrieve",
    }


def generate_question(state: TutorState) -> dict:
    _trace("generate_question", state)
    rounds = state.get("scaffold_rounds", 0)
    difficulty = state.get("current_difficulty", "easy")
    last_question = state.get("last_question") or ""
    print(f"  难度={difficulty} | 上一题={last_question[:50] or '（无）'}")
    raw = generate_question_impl(
        state.get("diagnosis") or "受力分析",
        state.get("original_problem", ""),
        difficulty,
        last_question,
    )
    question, answer = _parse_qa(raw)
    print(f"  题面={question}")
    print(f"  参考答案={answer[:80]}")
    # judge_result 清空：下一轮 graph.invoke 才能从 START 正确路由回 judge
    return {
        "current_question": question,
        "current_question_answer": answer,
        "last_question": question,
        "scaffold_rounds": rounds + 1,
        "judge_result": None,
        "strategy": "generate_question",
    }


def await_answer(state: TutorState) -> dict:
    _trace("await_answer", state)
    answer = state.get("pending_student_input") or ""
    print(f"  读取学生输入={answer}")
    # 消费掉 pending：条件边据此区分“暂停等下一轮”和“下一轮入口待判题”
    return {
        "student_answer": answer,
        "pending_student_input": None,
        "strategy": "await_answer",
    }


def judge(state: TutorState) -> dict:
    _trace("judge", state)
    question = state.get("current_question") or state.get("original_problem") or ""
    answer_ref = state.get("current_question_answer") or ""
    full_question = question + (f"\n参考答案：{answer_ref}" if answer_ref else "")
    result = judge_impl(
        full_question,
        state.get("student_answer") or "",
        state.get("diagnosis") or "",
    )
    print(f"  judge_result={result}")
    judge_history = list(state.get("judge_history") or []) + [result]
    updates = {"judge_result": result, "judge_history": judge_history, "strategy": "judge"}
    # 判错且当前是 easy 档时，下一题降到 very_easy（真降难度，不是复读原题）
    if result == "wrong" and state.get("current_difficulty", "easy") == "easy":
        updates["current_difficulty"] = "very_easy"
        print("  判错，下一题难度 easy -> very_easy")
    return updates


def explain(state: TutorState) -> dict:
    _trace("explain", state)
    snippets = state.get("faithfulness_snippets") or []
    out_of_scope = state.get("diagnosis") == "超纲问题"
    utterance = state.get("student_answer") or state.get("pending_student_input") or ""
    fallback = "教材中未找到相关依据，我先按基础知识讲解"
    if snippets:
        try:
            text = llm_text([
                {"role": "system", "content": (
                    "你是初中物理老师。只能根据给定教材片段讲解，不要引入片段外的内容。"
                    "如果问题超出初中物理力学范围，明确说明不覆盖并建议回到原题，不要编造超纲内容。"
                    "讲解控制在 5 行以内。"
                )},
                {"role": "user", "content": (
                    f"教材片段：\n{chr(10).join(snippets)}\n\n"
                    f"原题：{state.get('original_problem', '')}\n"
                    f"学生原话：{utterance}"
                )},
            ])
        except Exception as exc:
            print(f"[TOOL_ERROR] explain: {exc}")
            text = ""
        if not text:
            text = fallback
    else:
        text = fallback
    if out_of_scope:
        # 规则已判定超纲，这里给一句确定性的边界说明，避免模型自由发挥后又不提范围
        text = _OUT_OF_SCOPE_LINE if text == fallback else f"{_OUT_OF_SCOPE_LINE}\n{text}"
    print(f"  讲解（依据 {len(snippets)} 条）：{text[:120]}")

    understood_text = state.get("student_answer") or state.get("pending_student_input") or ""
    understood = any(word in understood_text for word in _UNDERSTOOD_WORDS)
    return {
        "messages": [AIMessage(content=f"[讲解] {text}")],
        "faithfulness_snippets": snippets,
        "student_says_understood": understood,
        "strategy": "explain",
    }


def conclude(state: TutorState) -> dict:
    _trace("conclude", state)
    try:
        summary = llm_text([
            {"role": "system", "content": (
                "用 3 行以内总结，依次为：原题、学生的卡点、下一步建议。每行一个字段。"
            )},
            {"role": "user", "content": (
                f"原题：{state.get('original_problem', '')}\n"
                f"卡点：{state.get('diagnosis') or '未知'}\n"
                f"铺垫轮次：{state.get('scaffold_rounds', 0)}"
            )},
        ])
    except Exception as exc:
        print(f"[TOOL_ERROR] conclude: {exc}")
        summary = ""
    if not summary:
        summary = (
            f"原题：{state.get('original_problem', '')}\n"
            f"卡点：{state.get('diagnosis') or '未知'}\n"
            "建议：先把受力分析的基本步骤练熟。"
        )
    print("  会话结束")
    return {"messages": [AIMessage(content=summary)], "strategy": "conclude"}
