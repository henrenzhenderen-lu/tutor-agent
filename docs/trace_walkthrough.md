# 执行轨迹走读：路径 A（S03）与路径 B（S04）

> 本次任务**不重跑评测**。下面按当前 `src/graph.py` / `src/nodes.py` 逐节点还原，并对照仓库归档的运行日志（`/tmp/day3_eval_v2b.txt` 的 S03、早期归档的 S04）；结果字段一律取自 `eval/results.json`，未编数字。
> 读法：每轮 `chat.run_dialogue` 先把 `pending_student_input` 写上，再 `graph.invoke(..., config={"recursion_limit": 15})`；`await_answer → END` 是暂停点，下一个 `[TURN i]` 之后的节点属于第 i+1 轮 invoke。

## 路径 A：S03「计算粗心」（4 轮，正常路径）

`student_turns`：`["我算出来是 5N，但和标准答案不一样", "好像是重力沿斜面的分力", "哦，那静摩擦力等于重力沿斜面的分力，是 mg sinθ", "懂了"]`
结果（`results.json`）：`understood_at_turn=4`、`faithfulness=0.76`、`strategy_changed=True`、`distinct_questions=2`、`key_check=Y`（判题经历 wrong→correct）。

### TURN 1 invoke

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `strategy="diagnose"`、`scaffold_rounds=0`、`pending_student_input="我算出来是 5N…"`、`student_feedback=None`、`current_question=None` | 无听懂词、无否定词、无既有反馈 | `{}`（条件边 `route_after_check_feedback` 因无 `diagnosis` 送到 `diagnose`） |
| `diagnose` | `original_problem="物体在斜面上静止，求摩擦力"`、学生原话同上、无超纲词 | 调 `diagnose_impl`，输出知识点 `静摩擦力大小计算` | `diagnosis`、`diagnosis_history=["静摩擦力大小计算"]`、`rediagnose_count=0`、`student_feedback=None`、`strategy="diagnose"` |
| `generate_question` | `current_difficulty="easy"`、`last_question=None`、`scaffold_rounds=0` | 调 `generate_question_impl("静摩擦力大小计算", 原题, "easy", "")`，得到 q1「一个物体静止在斜面上，它受到的静摩擦力大小等于什么？」及其参考答案 | `current_question`、`current_question_answer`、`last_question=q1`、`scaffold_rounds=1`、`judge_result=None`、`strategy="generate_question"` |
| `await_answer` | `pending_student_input` 仍为本轮原话 | 读取并打印学生输入 | `student_answer="我算出来是 5N…"`、`pending_student_input=None`、`strategy="await_answer"` → `END` |

`[TURN 1] ... agent strategy: await_answer | judge: None`

### TURN 2 invoke

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `student_answer="好像是重力沿斜面的分力"`、`current_question=q1`、`judge_result=None` | 不含「懂了」、不含否定词 | `{}`；`route_after_check_feedback` 因「有题 + `judge_result is None`」送到 `judge` |
| `judge` | `current_question=q1` + `current_question_answer`、`diagnosis="静摩擦力大小计算"`、`current_difficulty="easy"` | `judge_impl` 判 `wrong`（含糊表述） | `judge_result="wrong"`、`judge_history=["wrong"]`、`current_difficulty="very_easy"`、`strategy="judge"` |
| `generate_question` | `difficulty="very_easy"`、`last_question=q1`、`scaffold_rounds=1` | 带上一题重出 q2「物体静止在斜面上，它受到的静摩擦力大小由什么决定？」 | `current_question=q2`、`current_question_answer`、`last_question=q2`、`scaffold_rounds=2`、`judge_result=None` |
| `await_answer` | `pending_student_input` = 本轮原话 | 读取并打印 | `student_answer="好像是重力沿斜面的分力"`、`pending_student_input=None` → `END` |

`[TURN 2] ... agent strategy: await_answer | judge: None`

### TURN 3 invoke

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `student_answer="哦，那静摩擦力等于重力沿斜面的分力，是 mg sinθ"`、`current_question=q2`、`judge_result=None` | 无听懂/否定信号 | `{}` → 条件边送 `judge` |
| `judge` | q2 + 参考答案、`student_answer` 给的是等价表述 | `judge_impl` 判 `correct` | `judge_result="correct"`、`judge_history=["wrong","correct"]`、`strategy="judge"` |
| `retrieve_node` | `diagnosis="静摩擦力大小计算"` | `retrieve("静摩擦力大小计算 物体在斜面上静止，求摩擦力", k=3)` | `faithfulness_snippets`（3 条）、`strategy="retrieve"` |
| `explain` | `faithfulness_snippets` 非空、`student_answer` 不含听懂词 | 基于片段生成 ≤5 行讲解 | `messages += [AIMessage("[讲解] …")]`、`faithfulness_snippets`、`student_says_understood=False`、`strategy="explain"` |
| `generate_question` | `scaffold_rounds=2 < max_scaffold_rounds=3` | `route_after_explain` 未听懂且未达上限 → 再出一道 | `current_question`、`last_question`、`scaffold_rounds=3`、`judge_result=None` |
| `await_answer` | 本轮 `pending_student_input` | 读取并打印 | `student_answer`、`pending_student_input=None` → `END` |

`[TURN 3] ... agent strategy: await_answer | judge: None`

### TURN 4 invoke

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `student_answer="懂了"` | 命中 `_UNDERSTOOD_WORDS` | `student_says_understood=True`、`strategy="retrieve"` → `route_after_check_feedback` 送 `retrieve_node` |
| `retrieve_node` | `diagnosis` 不变 | 再取 top-3 作为讲解依据 | `faithfulness_snippets` |
| `explain` | 片段非空、`student_answer="懂了"` | 生成讲解并判定已听懂 | `messages += [讲解]`、`student_says_understood=True`、`strategy="explain"` |
| `conclude` | `student_says_understood=True` | `route_after_explain` → `conclude`，生成 3 行总结 | `messages += [AIMessage(总结)]`、`strategy="conclude"` → `END` |

`[TURN 4] ... agent strategy: conclude` → `run_dialogue` 提前 break。

---

## 路径 B：S04「纠正诊断」（3 轮，重新诊断路径）

`student_turns`：`["这道题我完全不知道从哪下手", "不是受力分析，是摩擦力方向搞反了", "懂了"]`
结果（`results.json`）：`diagnoses=["受力分析","摩擦力方向"]`、`strategy_changed=True`、`faithfulness=1.00`、`distinct_questions=2`、`key_check=Y`（两次诊断不同）。
**核心**：`diagnose` 出现两次，`diagnosis` 从 `受力分析` 变为 `摩擦力方向`；`student_feedback` 被消费后清空，不会反复重诊断。

### TURN 1 invoke

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `diagnosis=None`、`pending_student_input="这道题我完全不知道从哪下手"` | 无听懂/否定信号 | `{}` → `diagnose` |
| `diagnose`（第 1 次） | 无超纲词、无 `student_feedback` | `diagnose_impl` 输出**第 1 次诊断 `受力分析`** | `diagnosis="受力分析"`、`diagnosis_history=["受力分析"]`、`rediagnose_count=0`、`student_feedback=None`、`strategy="diagnose"` |
| `generate_question` | `current_difficulty="easy"`、`last_question=None` | 出第 1 道铺垫题 q1（保留斜面情境） | `current_question=q1`、`current_question_answer`、`last_question=q1`、`scaffold_rounds=1`、`judge_result=None` |
| `await_answer` | 本轮原话 | 读取并打印 | `student_answer`、`pending_student_input=None` → `END` |

`[TURN 1] ... agent strategy: await_answer | judge: None`

### TURN 2 invoke（学生否定诊断，路由回 diagnose）

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `student_answer="不是受力分析，是摩擦力方向搞反了"`、`diagnosis="受力分析"`、`rediagnose_count=0` | `_is_diagnosis_negation` 命中「不是」，写入反馈；`0 < MAX_REDIAGNOSE=2` | `student_feedback="不是受力分析，是摩擦力方向搞反了"`、`strategy="diagnose"` → `route_after_check_feedback` 送 `diagnose`（**不进 judge**） |
| `diagnose`（第 2 次） | `student_feedback` 非空 | 把「上次诊断被学生否定，学生原话：…」拼进 `diagnose_impl` 的 prompt，输出**第 2 次诊断 `摩擦力方向`** | `diagnosis="摩擦力方向"`、`diagnosis_history=["受力分析","摩擦力方向"]`、`rediagnose_count=1`、`student_feedback=None`（已消费）、`strategy="diagnose"` |
| `generate_question` | `diagnosis="摩擦力方向"`、`last_question=q1` | 按新知识点重出 q2（问静摩擦力方向） | `current_question=q2`、`current_question_answer`、`last_question=q2`、`scaffold_rounds=2`、`judge_result=None` |
| `await_answer` | 本轮原话 | 读取并打印，内容与 `[TURN 2] student:` 一致 | `student_answer`、`pending_student_input=None` → `END` |

`[TURN 2] student: 不是受力分析，是摩擦力方向搞反了 | agent strategy: await_answer | judge: None`

### TURN 3 invoke（收尾）

| 节点 | 进入时关键 state | 做了什么 | 返回更新的字段 |
|------|------------------|----------|----------------|
| `check_feedback` | `student_answer="懂了"`、`diagnosis="摩擦力方向"` | 命中听懂词 | `student_says_understood=True`、`strategy="retrieve"` → `retrieve_node` |
| `retrieve_node` | `diagnosis="摩擦力方向"` | `retrieve("摩擦力方向 物体在斜面上静止，求摩擦力", k=3)` | `faithfulness_snippets`（3 条） |
| `explain` | 片段非空 | 基于片段讲解并判定已听懂 | `messages += [AIMessage("[讲解] …")]`、`student_says_understood=True`、`strategy="explain"` |
| `conclude` | `student_says_understood=True` | `route_after_explain` → `conclude` | `messages += [AIMessage(总结)]`、`strategy="conclude"` → `END` |

`[TURN 3] ... agent strategy: conclude` → 对话结束。

> 版本差异说明：早期归档日志里 S04 第 3 轮还先走了一次 `judge(correct) → retrieve_node → explain → conclude`（当时 `check_feedback` 尚无「听懂」短路）；当前代码的 `check_feedback` 会直接把「懂了」送到 `retrieve_node`，因此上表按当前代码写。两次 `diagnose` 与 `受力分析 → 摩擦力方向` 在归档日志和 `results.json` 中一致。

## 两条路径的差异一眼看懂

- 路径 A 是「判题驱动」：`judge(wrong)` → `current_difficulty` 降到 `very_easy` → 换题；`judge(correct)` → `retrieve_node → explain`。
- 路径 B 是「反馈驱动」：`check_feedback` 命中否定 → `student_feedback` → 回 `diagnose` 重诊断，`rediagnose_count` +1 且反馈被清空，`diagnosis_history` 留下两个不同值。
- 两者都遵守：每轮 `check_feedback` 只跑一次、`await_answer → END` 暂停、讲解前必须有 `faithfulness_snippets`。
