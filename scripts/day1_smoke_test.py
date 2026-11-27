"""第 1 天验收脚本：全部通过打印 DAY1 PASS。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import CHROMA_DIR
from src.graph import run_once
from src.retriever import retrieve
from src.state import initial_state


def check(condition: bool, message: str) -> None:
    if not condition:
        print(f"DAY1 FAIL: {message}")
        sys.exit(1)


def main() -> None:
    try:
        check(Path(CHROMA_DIR).exists(), f"{CHROMA_DIR} 不存在，请先运行 python -m src.index")

        docs = retrieve("受力分析", k=3)
        check(len(docs) >= 1, "retrieve('受力分析', k=3) 返回 0 条结果")
        check(
            all("source" in d.metadata and "chunk_id" in d.metadata for d in docs),
            "Document metadata 缺少 source 或 chunk_id",
        )

        problem = "物体在斜面上静止，求摩擦力"
        state0 = initial_state(problem)
        check(state0["scaffold_rounds"] == 0, "initial_state scaffold_rounds 应为 0")
        check(state0["max_scaffold_rounds"] == 3, "initial_state max_scaffold_rounds 应为 3")

        final = run_once(problem)
        check(final.get("strategy") == "conclude", "最终 strategy 应为 conclude")
        check(final.get("scaffold_rounds", 0) >= 1, "scaffold_rounds 应 >= 1（走过出题路径）")
        check(final.get("judge_result") == "correct", "judge_result 应为 correct")
        check(final.get("student_says_understood") is True, "student_says_understood 应为 True")
        check(
            len(final.get("faithfulness_snippets", [])) >= 1,
            "faithfulness_snippets 应 >= 1（检索链路被调用）",
        )

        print("\n--- 最终 state 关键字段摘要 ---")
        print(f"  strategy={final.get('strategy')}")
        print(f"  scaffold_rounds={final.get('scaffold_rounds')}")
        print(f"  max_scaffold_rounds={final.get('max_scaffold_rounds')}")
        print(f"  judge_result={final.get('judge_result')}")
        print(f"  student_answer={final.get('student_answer')}")
        print(f"  student_says_understood={final.get('student_says_understood')}")
        print(f"  diagnosis={final.get('diagnosis')}")
        print(f"  faithfulness_snippets={len(final.get('faithfulness_snippets', []))} 条")

        print("\nDAY1 PASS")
    except SystemExit:
        raise
    except Exception as exc:
        print(f"DAY1 FAIL: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
