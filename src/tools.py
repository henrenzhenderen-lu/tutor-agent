"""三个真实工具：OpenAI function calling + 检索增强 prompt + 规则兜底。"""
import json
import re

import jsonschema
from openai import OpenAI

from src.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from src.retriever import retrieve

# ---------------------------------------------------------------------------
# 以下三个 schema 的 name / description / parameters 按任务书原样使用
# ---------------------------------------------------------------------------
DIAGNOSE_SCHEMA = {
    "name": "diagnose_knowledge_point",
    "description": "当学生说不会某道题时，分析学生可能卡住的知识点。返回一个简短的知识点名称，如‘受力分析’‘运动学公式’。",
    "parameters": {
        "type": "object",
        "properties": {
            "problem_text": {"type": "string", "description": "学生不会的原题文本"},
            "student_utterance": {"type": "string", "description": "学生的原话"}
        },
        "required": ["problem_text", "student_utterance"]
    }
}

GENERATE_QUESTION_SCHEMA = {
    "name": "generate_scaffold_question",
    "description": "针对诊断出的知识点，生成一道比原题更简单的铺垫题。必须只依赖知识库中该知识点的内容，不要超纲。",
    "parameters": {
        "type": "object",
        "properties": {
            "knowledge_point": {"type": "string"},
            "original_problem": {"type": "string"},
            "difficulty": {"type": "string", "enum": ["very_easy", "easy", "medium"]}
        },
        "required": ["knowledge_point", "difficulty"]
    }
}

JUDGE_SCHEMA = {
    "name": "judge_answer",
    "description": "判断学生对铺垫题或原题的回答是否正确。只判断对错，不讲解。返回 correct 或 wrong。",
    "parameters": {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "student_answer": {"type": "string"},
            "expected_knowledge_point": {"type": "string"}
        },
        "required": ["question", "student_answer"]
    }
}

_client = None


def _client_() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL, timeout=60.0, max_retries=1)
    return _client


def _format_snippets(docs) -> str:
    return "\n---\n".join(
        f"[source={d.metadata.get('source', 'unknown')}] {d.page_content}" for d in docs
    )


def _call_with_tool(schema: dict, messages: list[dict], defaults: dict | None = None) -> dict:
    """强制 LLM 以 function calling 方式调用给定工具，并用 jsonschema 校验参数。

    LLM 填的参数只作参考；不合法时用调用方传入的权威值修正，避免工具整体兜底。
    """
    response = _client_().chat.completions.create(
        model=LLM_MODEL,
        messages=messages,
        tools=[{"type": "function", "function": schema}],
        tool_choice={"type": "function", "function": {"name": schema["name"]}},
        temperature=0,
    )
    message = response.choices[0].message
    tool_calls = message.tool_calls
    if not tool_calls:
        raise ValueError(f"LLM 未返回 tool_call，原始输出={message.content!r}")
    raw = tool_calls[0].function.arguments
    print(f"[TOOL_CALL] {schema['name']} raw_arguments={raw}")
    try:
        args = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        print(f"[TOOL_PARSE_ERROR] {schema['name']}: 原始输出={raw!r}")
        raise ValueError(f"工具参数不是合法 JSON: {raw!r}")
    if not isinstance(args, dict):
        raise ValueError(f"工具参数不是 object: {args!r}")
    try:
        jsonschema.validate(instance=args, schema=schema["parameters"])
    except jsonschema.ValidationError as exc:
        print(f"[TOOL_PARSE_ERROR] {schema['name']}: 参数校验失败 raw={raw!r} err={exc.message}")
        if not defaults:
            raise
        for key, value in defaults.items():
            if not isinstance(args.get(key), str) or not args[key].strip():
                args[key] = value
        for key, spec in schema["parameters"].get("properties", {}).items():
            if "enum" in spec and args.get(key) not in spec["enum"]:
                args[key] = defaults.get(key, spec["enum"][0])
        jsonschema.validate(instance=args, schema=schema["parameters"])
    return args


def _llm_text(messages: list[dict]) -> str:
    response = _client_().chat.completions.create(
        model=LLM_MODEL, messages=messages, temperature=0, max_tokens=512,
    )
    return (response.choices[0].message.content or "").strip()


def llm_text(messages: list[dict]) -> str:
    """供 explain / conclude 复用的纯文本 LLM 调用。"""
    return _llm_text(messages)


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------
def diagnose_impl(problem_text: str, student_utterance: str) -> str:
    try:
        docs = retrieve(f"{problem_text} {student_utterance}", k=3)
        snippets = _format_snippets(docs)
        messages = [
            {"role": "system", "content": "你是初中物理力学老师。请调用工具完成诊断。"},
            {"role": "user", "content": (
                f"教材片段：\n{snippets}\n\n原题：{problem_text}\n学生原话：{student_utterance}"
            )},
        ]
        _call_with_tool(DIAGNOSE_SCHEMA, messages, {
            "problem_text": problem_text,
            "student_utterance": student_utterance,
        })
        answer = _llm_text(messages + [
            {"role": "system", "content": (
                "只根据教材片段和学生原话，输出学生卡住的一个知识点名称。"
                "如果学生原话否定了之前的诊断并指出新方向（例如‘摩擦力方向搞反了’），"
                "必须以学生指出的新方向为准重新诊断，不要沿用被否定的知识点。"
                "只输出一个简短短语（如‘受力分析’‘摩擦力方向’），不要解释，不要标点。"
            )}
        ])
        if not answer:
            print("[TOOL_PARSE_ERROR] diagnose_knowledge_point: 原始输出为空字符串")
            return "未知知识点"
        point = answer.splitlines()[0].strip().strip("“”\"' 。.")[:40]
        return point or "未知知识点"
    except Exception as exc:
        print(f"[TOOL_ERROR] diagnose_knowledge_point: {exc}")
        return "未知知识点"


_GEN_RULES = (
    "只根据上面检索到的教材片段，出一道比原题更简单的铺垫题，并给出参考答案。"
    "铺垫题必须是原题的简化版：保留原题的物理情境（斜面/水平面/滑轮等），"
    "并且所求的量要与知识点一致（原题求静摩擦力，铺垫题也求静摩擦力，只把条件简化），"
    "不要改考重力方向、作用点、施力物体这类相邻知识点，只降低知识点难度。"
    "本次题目必须与上一题不同，不能重复情境和问法；若与上一题相同或只是换了说法，必须换一个考查角度。"
    "难度为 very_easy 时只考单一知识点，不超过两句话。"
    "铺垫题先建立定性关系：只问大小与什么有关、等于什么，或方向，不要给数值让人计算。"
    "静摩擦类题目要问到「大小」，不要只问方向，也不要在题面里给数值条件。"
    "示例（斜面静摩擦类）：原题「物体在斜面上静止，求摩擦力」→ "
    "题面：一个物体静止在斜面上，它受到的静摩擦力大小和方向如何确定？\n"
    "答案：大小等于重力沿斜面向下的分力（mg sinθ），方向沿斜面向上。\n"
    "保持原题情境，不要改成水平面，也不要改成「有没有摩擦力」这类判断题。"
    "严格使用两行格式：\n题面：...\n答案：..."
)

# 知识点里的具体实体词：题目必须直接考到它，避免"诊断摩擦力、出题考重力"
_ENTITY_TERMS = (
    "静摩擦力", "滑动摩擦力", "摩擦力", "支持力", "重力", "浮力", "压强",
    "杠杆", "滑轮", "功率", "动能", "势能", "加速度", "速度", "惯性",
)


def _core_term(knowledge_point: str) -> str:
    for term in _ENTITY_TERMS:
        if term in (knowledge_point or ""):
            return term
    return ""


def _misses_point(text: str, knowledge_point: str) -> bool:
    """题目里没出现知识点对应的实体词，说明跑题了（受力分析这类方法名不在此列）。"""
    term = _core_term(knowledge_point)
    return bool(term) and term not in _question_of(text)


def _question_of(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip().startswith("题面："):
            return line.strip()[3:].strip()
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


def _is_repeat(new_text: str, last_question: str) -> bool:
    """判断新题是否与上一题重复：去标点后相同，或字符相似度 >= 0.9。

    阈值取 0.9 而不是更低，是因为同一情境（如斜面）的铺垫题模板相近，
    0.75 会把"求支持力"和"求静摩擦力"这类真换题误判为重复。
    """
    import difflib

    def norm(text: str) -> str:
        return re.sub(r"[，。？！、；：“”‘’（）()\s]", "", text or "")

    new_q, old_q = norm(_question_of(new_text)), norm(last_question)
    if not new_q or not old_q:
        return False
    if new_q == old_q:
        return True
    return difflib.SequenceMatcher(None, new_q, old_q).ratio() >= 0.9


def generate_question_impl(knowledge_point: str, original_problem: str,
                           difficulty: str, last_question: str = "") -> str:
    try:
        docs = retrieve(knowledge_point, k=3)
        snippets = _format_snippets(docs)
        last_part = f"上一题：{last_question}\n" if last_question else ""
        messages = [
            {"role": "system", "content": "你是初中物理力学老师。请调用工具生成铺垫题。"},
            {"role": "user", "content": (
                f"教材片段：\n{snippets}\n\n知识点：{knowledge_point}\n原题：{original_problem}\n"
                f"{last_part}难度：{difficulty}"
            )},
        ]
        _call_with_tool(GENERATE_QUESTION_SCHEMA, messages, {
            "knowledge_point": knowledge_point,
            "original_problem": original_problem,
            "difficulty": difficulty,
        })
        answer = _llm_text(messages + [{"role": "system", "content": _GEN_RULES}])

        def _bad(text: str) -> str:
            if last_question and _is_repeat(text, last_question):
                return "与上一题重复"
            if _misses_point(text, knowledge_point):
                return f"没有考查知识点「{_core_term(knowledge_point)}」"
            term = _core_term(knowledge_point)
            question = _question_of(text)
            if term and "摩擦" in term:
                if "大小" not in question and "关系" not in question:
                    return "没有问静摩擦力的大小/关系（只问方向不算）"
                if re.search(r"\d+\s*N", question):
                    return "题面给了数值条件，变成计算题"
            return ""

        for attempt in range(1, 3):
            why = _bad(answer)
            if not why:
                break
            print(f"[TOOL_RETRY] generate_scaffold_question 第{attempt}次: {why}，重出 | {_question_of(answer)!r}")
            hint = (
                f"\n注意：上一题是「{last_question}」，刚才那题{why}。"
                f"这次必须直接考查「{knowledge_point}」，保持原题情境，换一个问法。"
            )
            answer = _llm_text(messages + [{"role": "system", "content": _GEN_RULES + hint}])
        else:
            print(f"[TOOL_RETRY] 仍未完全达要求 | {_question_of(answer)!r}")
        if not answer:
            raise ValueError("生成铺垫题的原始输出为空")
        if "题面：" not in answer or "答案：" not in answer:
            print(f"[TOOL_PARSE_ERROR] generate_scaffold_question: 原始输出={answer!r}")
            return f"题面：{answer.splitlines()[0]}\n答案：教材片段中未给出明确答案"
        return answer
    except Exception as exc:
        print(f"[TOOL_ERROR] generate_scaffold_question: {exc}")
        return "题面：请说明物体在斜面上受到哪些力？\n答案：重力、支持力、静摩擦力"


def judge_impl(question: str, student_answer: str, expected_knowledge_point: str) -> str:
    # 规则先行（判题不检索）
    answer = (student_answer or "").strip()
    _WRONG_HARD = ("不知道", "不会", "不懂", "还是不知道", "还是不会", "我还是")
    if not answer or any(word in answer for word in ("不知道", "不会")):
        return "wrong"
    try:
        messages = [
            {"role": "system", "content": (
                "你是判题助手。请调用工具判定对错。"
                "学生回答若在纠正诊断、表达困惑、或与题目所问无关，一律判 wrong，"
                "不要因为出现知识点关键词就判 correct。"
                "回答含糊、表达不确定（如‘好像是’‘可能是’‘大概’）时判 wrong，除非同时给出了明确结论。"
                "只有给出与题目匹配的答案，或明确表示已经听懂（如‘懂了’‘明白了’），才判 correct。"
                "参考答案与学生答案表述不同但含义等价时（如同一关系的不同写法，如 mg sinθ 与‘重力沿斜面向下的分力’），判 correct。"
                "学生答出了参考答案的核心关系、只是多说了相关的正确内容（如多写方向），不算错。"
            )},
            {"role": "user", "content": (
                f"题目（含参考答案）：{question}\n学生回答：{answer}\n"
                f"考察知识点：{expected_knowledge_point}"
            )},
        ]
        _call_with_tool(JUDGE_SCHEMA, messages, {
            "question": question,
            "student_answer": student_answer,
        })
        verdict = _llm_text(messages + [
            {"role": "system", "content": (
                "只输出 correct 或 wrong 一个英文单词，不要解释。"
                "学生回答若在纠正诊断、表达困惑、或与题目所问无关，一律判 wrong，"
                "不要因为出现知识点关键词就判 correct。"
                "回答含糊、表达不确定（如‘好像是’‘可能是’‘大概’）时判 wrong，除非同时给出了明确结论。"
                "参考答案与学生答案表述不同但含义等价时判 correct。"
                "学生答出核心关系、只是多说了相关正确内容时不算错。"
            )}
        ])
        if not verdict:
            raise ValueError("判题原始输出为空")
        matched = re.search(r"(correct|wrong|正确|错误)", verdict, re.IGNORECASE)
        if not matched:
            print(f"[TOOL_PARSE_ERROR] judge_answer: 原始输出={verdict!r}")
            return "wrong"
        word = matched.group(0).lower()
        return "correct" if word in ("correct", "正确") else "wrong"
    except Exception as exc:
        print(f"[TOOL_ERROR] judge_answer: {exc}")
        return "wrong"
