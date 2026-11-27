"""对同一套学生输入分别跑 baseline 与 Agent，产出 results.json + report.md。"""
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from eval.baseline import run_baseline
from eval.metrics import faithfulness, key_check, strategy_changed, understood_at_turn
from src.chat import run_dialogue
from src.graph import MAX_TURNS

# v1 的历史口径（归档于扩库前的 report，跑完不改；用于 v1 → v2 对比）
V1_BASELINE = {
    "kb": "3 文档 / 9 chunk / 18 向量（任务书记录，含重复入库；本机归档为 9 文档/21 chunk/21 向量）",
    "faith_baseline": 0.59,
    "faith_agent": 0.76,
    "key_check": "4/8",
    "passed_ids": {"S01", "S02", "S04", "S07"},
    "s06_distinct": 1,
    "s08": "N",
    "v2_kb": "12 文档 / 60 chunk / 60 向量",
}

# 本次运行的评测口径与已知限制（人工记录，随 report.md 一起输出，避免重跑后丢失）。
# 其中数字与本次 eval/results.json 绑定；若将来重跑评测，需同步核对更新这四句。
REPORT_LIMITATIONS = [
    "- **S05（选 B 处理）**：本次 key_check=Y 依赖出题工具当次恰好问“静摩擦力与哪个力平衡”，学生答“重力沿斜面的分力”正好对上。student_turns 未改为固定正确答题版，correct 存在稳定性风险，用例修正列为后续改进项。",
    "- **S03/S05 轮次变化**：两条的 student_turns 在 v2 中从 3 轮扩为 4 轮，understood_at_turn 从 3 变 4 是用例变更导致，不可与 v1 直接比较；跨版本比较看 faithfulness 和 key_check。",
    "- **S08 预期行为**：第 1 轮命中超纲信号后直接 retrieve→explain→conclude，学生无机会说“懂了”，understood_at_turn 记为“未懂(1)”属预期，不代表 Agent 表现差。",
    "- **S06 判题抖动**：本次 wrong=1（上一轮 wrong=2），原因是“好像是重力沿斜面的分力”这句含糊表述两次被判不同结果。规则层硬规则只覆盖“我不会/不知道”，含糊表述仍交 LLM。key_check=N 是真实结果，未改判定规则。后续改进：把“好像是/可能是/大概是”这类含糊词在规则层直接判 wrong。",
]


def _fmt_turn(value: int | None, total: int) -> str:
    return str(value) if value is not None else f"未懂({total})"


def _agent_stop_reason(state: dict, trace: list[dict]) -> str:
    if state.get("turn_count", 0) >= MAX_TURNS:
        return "max_turns"
    last = trace[-1] if trace else {}
    if last.get("student") and any(
        word in last["student"] for word in ("懂了", "明白了", "会了", "谢谢")
    ):
        return "student_understood"
    if state.get("strategy") == "conclude":
        return "conclude"
    return "student_turns_exhausted"


def _load_dialogues(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _write_report(rows: list[dict], path: Path) -> None:
    lines = [
        "# 第 3～4 天 baseline vs Agent 评测对比",
        "",
        "由 `python scripts/day3_eval.py` 自动生成，数据来自 `eval/results.json`。",
        "",
        "| id | profile | baseline 懂了@轮 | agent 懂了@轮 | agent 调整策略 | baseline 忠实度 | agent 忠实度 | key_check 是否达成 | 备注 |",
        "|----|---------|------------------|---------------|----------------|-----------------|--------------|--------------------|------|",
    ]
    for row in rows:
        b = row["baseline"]
        a = row["agent"]
        lines.append(
            "| {id} | {profile} | {b_turn} | {a_turn} | {changed} | {b_faith} | {a_faith} | {kc} | {note} |".format(
                id=row["id"],
                profile=row["profile"],
                b_turn=_fmt_turn(b["understood_at_turn"], row["baseline_total_turns"]),
                a_turn=_fmt_turn(a["understood_at_turn"], row["agent_total_turns"]),
                changed="Y" if a["strategy_changed"] else "N",
                b_faith="—" if b["faithfulness"] is None else f"{b['faithfulness']:.2f}",
                a_faith="—" if a["faithfulness"] is None else f"{a['faithfulness']:.2f}",
                kc="Y" if row["key_check"]["passed"] else "N",
                note=row["key_check"]["note"].replace("|", "/"),
            )
        )

    b_scores = [r["baseline"]["faithfulness"] for r in rows if r["baseline"]["faithfulness"] is not None]
    a_scores = [r["agent"]["faithfulness"] for r in rows if r["agent"]["faithfulness"] is not None]
    b_avg = round(sum(b_scores) / len(b_scores), 2) if b_scores else None
    a_avg = round(sum(a_scores) / len(a_scores), 2) if a_scores else None
    passed = sum(1 for r in rows if r["key_check"]["passed"])
    lines.append(
        "| 平均 | — | — | — | — | {b_avg} | {a_avg} | {passed}/{total} | 先讲平均，再看个案 |".format(
            b_avg="—" if b_avg is None else f"{b_avg:.2f}",
            a_avg="—" if a_avg is None else f"{a_avg:.2f}",
            passed=passed,
            total=len(rows),
        )
    )
    lines.append("")
    # ---- v1 → v2 对比（v1 数字取自扩库前归档，v2 取本次实跑） ----
    flipped = [r["id"] for r in rows if r["key_check"]["passed"] and r["id"] not in V1_BASELINE["passed_ids"]]
    s06 = next((r for r in rows if r["id"] == "S06"), None)
    s08 = next((r for r in rows if r["id"] == "S08"), None)
    s06_distinct = s06["agent"]["distinct_questions"] if s06 else None
    s08_ok = "Y" if (s08 and s08["key_check"]["passed"]) else "N"
    lines += [
        "## v1 → v2 对比",
        "",
        "| 项 | v1 | v2 | 变化 |",
        "|----|----|----|------|",
        f"| 知识库 | {V1_BASELINE['kb']} | {V1_BASELINE['v2_kb']} | 扩库（12 章讲义） |",
        "| 平均忠实度 | baseline {:.2f} / agent {:.2f} | baseline {} / agent {} | agent {:+.2f} |".format(
            V1_BASELINE["faith_baseline"], V1_BASELINE["faith_agent"],
            "—" if b_avg is None else f"{b_avg:.2f}",
            "—" if a_avg is None else f"{a_avg:.2f}",
            (a_avg or 0) - V1_BASELINE["faith_agent"],
        ),
        "| key_check | {} | {}/{} | {} 条由 N 变 Y：{} |".format(
            V1_BASELINE["key_check"], passed, len(rows), len(flipped), "、".join(flipped) or "无"
        ),
        f"| S06 不同题数 | {V1_BASELINE['s06_distinct']} | {s06_distinct} | 换题/降难度生效 |",
        f"| S08 key_check | {V1_BASELINE['s08']} | {s08_ok} | 超纲说明边界并拉回 |",
        "",
        "说明：v1 的知识库与指标数字取自任务书记录与扩库前归档（本机归档为 9 文档/21 chunk/21 向量）；"
        "v2 的 baseline 也随语料与 LLM 波动变化，因此 agent 的提升不能全部归因于 5 处修复。"
        "S08 在第 1 轮说明边界后直接收尾，understood_at_turn 记为“未懂(1)”，属于预期行为。",
        "",
        "## 评测口径与已知限制",
        "",
        *REPORT_LIMITATIONS,
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> list[dict]:
    dialogues = _load_dialogues(BASE_DIR / "eval" / "dialogues.json")
    results = []
    print(f"[EVAL] 共 {len(dialogues)} 条对话，baseline 与 Agent 使用同一 problem + student_turns")
    print(f"[EVAL] 检索：两版均复用 src.retriever.retrieve，top-k=3")

    for item in dialogues:
        problem = item["problem"]
        turns = item["student_turns"]

        baseline = run_baseline(problem, turns)
        baseline_faith = faithfulness(baseline["turns"])

        state, trace = run_dialogue(problem, turns, return_trace=True)
        agent_faith = faithfulness([
            {"turn": t["turn"], "answer": t["agent_answer"], "snippets": t["snippets"]}
            for t in trace
        ])

        diagnoses = list(state.get("diagnosis_history") or [])
        questions = [t.get("current_question") for t in trace if t.get("current_question")]
        b_under = understood_at_turn(turns, len(baseline["turns"]))
        a_under = understood_at_turn(turns, len(trace))
        kc_passed, kc_note = key_check(item["id"], trace, state)

        row = {
            "id": item["id"],
            "profile": item["profile"],
            "baseline_total_turns": len(baseline["turns"]),
            "agent_total_turns": len(trace),
            "baseline": {
                "understood_at_turn": b_under,
                "strategy_changed": None,
                "faithfulness": baseline_faith["score"],
                "stop_reason": baseline["stop_reason"],
                "no_snippet_turns": baseline_faith["no_snippet_turns"],
            },
            "agent": {
                "understood_at_turn": a_under,
                "strategy_changed": strategy_changed(trace),
                "faithfulness": agent_faith["score"],
                "stop_reason": _agent_stop_reason(state, trace),
                "diagnoses": diagnoses,
                "distinct_questions": len(set(questions)),
                "no_snippet_turns": agent_faith["no_snippet_turns"],
            },
            "key_check": {"passed": kc_passed, "note": kc_note},
        }
        results.append(row)
        print(
            f"[{item['id']}] baseline: understood={_fmt_turn(b_under, row['baseline_total_turns'])} "
            f"faithfulness={baseline_faith['score']} stop={baseline['stop_reason']} | "
            f"agent: understood={_fmt_turn(a_under, row['agent_total_turns'])} "
            f"strategy_changed={row['agent']['strategy_changed']} "
            f"faithfulness={agent_faith['score']} diagnoses={diagnoses} "
            f"distinct_q={row['agent']['distinct_questions']} "
            f"stop={row['agent']['stop_reason']} | key_check={'Y' if kc_passed else 'N'}: {kc_note}"
        )

    results_path = BASE_DIR / "eval" / "results.json"
    report_path = BASE_DIR / "eval" / "report.md"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_report(results, report_path)
    print(f"[EVAL] 已写入 {results_path}")
    print(f"[EVAL] 已写入 {report_path}")
    return results


if __name__ == "__main__":
    main()
