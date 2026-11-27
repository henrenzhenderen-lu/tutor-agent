"""普通 RAG 答疑 baseline：只检索 + 直接答，不诊断、不出题、不判题。"""
from src.retriever import retrieve
from src.tools import llm_text

MAX_TURNS = 12
_UNDERSTOOD_WORDS = ("懂了", "明白了", "会了", "谢谢")


def run_baseline(problem: str, student_turns: list[str]) -> dict:
    """每轮用学生原话检索 top-3，拼进 prompt 让 LLM 直接回答。

    返回结构与任务书一致：turns / understood_at_turn / snippets_per_turn / stop_reason。
    """
    turns = []
    snippets_per_turn = []
    understood_at_turn = None
    stop_reason = "student_turns_exhausted"

    for i, utterance in enumerate(student_turns[:MAX_TURNS], 1):
        # 与 Agent 版复用同一个 retrieve，top-k 也一致
        docs = retrieve(utterance, k=3)
        snippets = [doc.page_content for doc in docs]
        snippets_per_turn.append(snippets)
        snippet_text = "\n---\n".join(snippets) if snippets else "（检索无结果）"

        try:
            answer = llm_text([
                {"role": "system", "content": (
                    "你是初中物理老师。只能根据给定教材片段直接回答学生问题，"
                    "不要追问、不要出铺垫题、不要诊断。片段中没有的内容要明确说明。"
                    "回答控制在 5 行以内。"
                )},
                {"role": "user", "content": (
                    f"原题：{problem}\n教材片段：\n{snippet_text}\n\n学生本轮发言：{utterance}"
                )},
            ])
            if not answer:
                raise ValueError("baseline 回答为空")
        except Exception as exc:
            print(f"[BASELINE_ERROR] turn={i}: {exc}")
            answer = ""

        turns.append({
            "turn": i,
            "student": utterance,
            "answer": answer,
            "snippets": snippets,
        })

        if any(word in utterance for word in _UNDERSTOOD_WORDS):
            understood_at_turn = i
            stop_reason = "student_understood"
            break
    else:
        if len(student_turns) > MAX_TURNS:
            stop_reason = "max_turns"

    return {
        "turns": turns,
        "understood_at_turn": understood_at_turn,
        "snippets_per_turn": snippets_per_turn,
        "stop_reason": stop_reason,
    }
