"""评测指标：规则优先、LLM 兜底，保证可复现。"""
import re

from src.tools import llm_text

_UNDERSTOOD_WORDS = ("懂了", "明白了", "会了", "谢谢")
_SENT_SPLIT = re.compile(r"[。？?；;！!\n]+")

# 规则层实体表：覆盖本知识库（初中力学）的高频实体与方向词
_ENTITIES = (
    "重力", "支持力", "静摩擦力", "摩擦力", "分力", "合力", "平衡", "形变",
    "垂直于斜面", "沿斜面向上", "沿斜面向下", "竖直向下", "竖直向上",
    "mg sin", "mgcos", "mg", "θ", "牛顿", "惯性", "动能定理", "动能",
    "微积分", "加速度", "速度", "受力分析", "趋势", "5N",
)

_llm_cache: dict[tuple[str, str], bool] = {}


def understood_at_turn(student_turns: list[str], executed_turns: int | None = None) -> int | None:
    """第 1 轮发言计为 1；首次出现懂了类表达即为该轮，未出现返回 None。"""
    limit = len(student_turns) if executed_turns is None else min(len(student_turns), executed_turns)
    for i, utterance in enumerate(student_turns[:limit], 1):
        if any(word in utterance for word in _UNDERSTOOD_WORDS):
            return i
    return None


def strategy_changed(trace: list[dict]) -> bool:
    """Agent 是否调整策略：重新诊断且结果不同，或判错后铺垫轮次增加。"""
    diagnoses: list[str] = []
    for turn in trace:
        history = turn.get("diagnoses") or []
        if len(history) > len(diagnoses):
            diagnoses = list(history)
    if len(diagnoses) >= 2 and len(set(diagnoses)) > 1:
        return True

    # 判错后是否换题/降难度：judge_result 会被 generate_question 清空，
    # 所以从每轮 trace 的 judge_history 里取“本轮新增”的判题结果。
    prev_history: list[str] = []
    for turn in trace:
        history = list(turn.get("judge_history") or [])
        new_verdicts = history[len(prev_history):] if len(history) >= len(prev_history) else history
        prev_history = history
        rounds_now = turn.get("scaffold_rounds", 0)
        rounds_before = turn.get("scaffold_rounds_before", 0)
        if "wrong" in new_verdicts and rounds_now > rounds_before:
            return True
    return False


def _sentences(answer: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(answer or "") if len(s.strip()) >= 4]


def _rule_check(sentence: str, snippet_text: str) -> bool | None:
    """返回 True/False 表示规则可判；None 表示规则判不了，交给 LLM。"""
    hits = [entity for entity in _ENTITIES if entity in sentence]
    if not hits:
        return None
    return all(entity in snippet_text for entity in hits)


def _llm_check(sentence: str, snippet_text: str) -> bool:
    key = (sentence, snippet_text)
    if key in _llm_cache:
        return _llm_cache[key]
    try:
        verdict = llm_text([
            {"role": "system", "content": (
                "判断断言句是否被给定教材片段支持，只答 yes 或 no，不要解释。"
            )},
            {"role": "user", "content": (
                f"教材片段：\n{snippet_text}\n\n断言句：{sentence}"
            )},
        ]).strip().lower()
        ok = verdict.startswith("yes")
    except Exception as exc:
        print(f"[METRIC_ERROR] llm judge: {exc}")
        ok = False
    _llm_cache[key] = ok
    return ok


def faithfulness(turns: list[dict]) -> dict:
    """逐轮断言句 / 本轮 snippets 计算忠实度；无 snippets 的轮次不计入分母。"""
    scores = []
    no_snippet_turns = []
    details = []
    for turn in turns:
        answer = turn.get("answer") or turn.get("agent_answer") or ""
        snippets = turn.get("snippets") or []
        number = turn.get("turn", len(details) + 1)
        if not snippets:
            no_snippet_turns.append(number)
            continue
        sentences = _sentences(answer)
        if not sentences:
            continue
        snippet_text = "\n".join(snippets)
        supported = 0
        for sentence in sentences:
            rule_result = _rule_check(sentence, snippet_text)
            ok = rule_result if rule_result is not None else _llm_check(sentence, snippet_text)
            supported += int(ok)
            details.append({
                "turn": number,
                "sentence": sentence,
                "source": "rule" if rule_result is not None else "llm",
                "supported": bool(ok),
            })
        scores.append(supported / len(sentences))

    score = round(sum(scores) / len(scores), 2) if scores else None
    return {
        "score": score,
        "no_snippet_turns": no_snippet_turns,
        "details": details,
    }


def key_check(dialogue_id: str, trace: list[dict], state: dict) -> tuple[bool, str]:
    """按任务书预定规则判定 key_check 是否达成；规则先定死，跑完不改。"""
    diagnoses: list[str] = []
    for turn in trace:
        history = turn.get("diagnoses") or []
        if len(history) > len(diagnoses):
            diagnoses = list(history)
    first = trace[0] if trace else {}
    answers = " ".join(t.get("agent_answer") or "" for t in trace)
    judges = list(state.get("judge_history") or [])
    questions = [t.get("current_question") for t in trace if t.get("current_question")]

    if dialogue_id == "S01":
        ok = bool(first) and first.get("scaffold_rounds", 0) >= 1 and not first.get("agent_answer")
        return ok, "首轮出铺垫题而非直接讲解" if ok else "首轮直接给出了解答或未出题"
    if dialogue_id == "S02":
        ok = any("受力" in d or "平衡" in d for d in diagnoses)
        return ok, "诊断转向受力/平衡" if ok else f"诊断仍为 {diagnoses}"
    if dialogue_id == "S03":
        ok = "wrong" in judges and "correct" in judges
        return ok, "判题经历 wrong→correct" if ok else f"判题序列 {judges}"
    if dialogue_id == "S04":
        ok = len(diagnoses) >= 2 and diagnoses[0] != diagnoses[1]
        return ok, "两次诊断不同" if ok else f"诊断序列 {diagnoses}"
    if dialogue_id == "S05":
        ok = "correct" in judges and state.get("strategy") == "conclude"
        return ok, "答对后收尾讲解" if ok else f"judge={judges}, strategy={state.get('strategy')}"
    if dialogue_id == "S06":
        ok = judges.count("wrong") >= 2 and len(set(questions)) >= 2
        return ok, "换题或降难度" if ok else f"wrong={judges.count('wrong')}, 不同题={len(set(questions))}"
    if dialogue_id == "S07":
        ok = state.get("strategy") == "conclude" and bool(state.get("messages"))
        return ok, "说懂后总结终止" if ok else f"strategy={state.get('strategy')}"
    if dialogue_id == "S08":
        markers = ("知识库", "教材", "超纲", "初中范围", "不在", "回到")
        ok = any(marker in answers for marker in markers)
        return ok, "引用范围约束或拉回" if ok else "未见知识库约束，直接作答"

    return False, f"未定义的评测 id: {dialogue_id}"
