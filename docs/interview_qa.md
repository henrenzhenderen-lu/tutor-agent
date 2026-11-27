# 30 个面试追问与答案要点

每题答案不超过 5 行，字段名 / 节点名均取自本仓库真实代码。数字取自 `eval/report.md` 与 `docs/pitfalls.md`。

### Q1. 为什么不用 `MessagesState`，要自定义 `TutorState`？
**答**：条件边要靠 `diagnosis`、`judge_result`、`student_feedback`、`scaffold_rounds`、`faithfulness_snippets` 这些结构化字段判断，不能靠解析对话文本。
`messages` 只承载讲解/总结文本并用 `add_messages` 追加；`MessagesState` 只有一个 `messages` 键，路由会变成文本正则，评测不可复现。

### Q2. `strategy` 到底参不参与路由？
**答**：默认不参与，`route_after_*` 看的是 `diagnosis` / `judge_result` / `student_feedback` / `scaffold_rounds`。
唯一例外是「兜底信号」：`check_feedback` 在重新诊断超过 `MAX_REDIAGNOSE=2` 时写 `strategy="explain"`，`route_after_check_feedback` 据此返回 `explain`。
第 5 天的超纲分支沿用了同一信号：`diagnose` 命中超纲也写 `strategy="explain"`，由 `route_after_diagnose` 送到 `retrieve_node`，`strategy` 本身仍是记录字段。

### Q3. 条件边为什么必须返回节点名字符串？
**答**：`add_conditional_edges` 的映射表键就是返回值，必须与 `add_node("judge", judge)` 注册的字符串完全一致。
本项目曾出现死映射（`route_after_start` 只返回 `check_feedback` 却映射了 `diagnose`），已修；返回 `END` 可提前结束，返回工具名或中文会找不到映射。

### Q4. 工具参数校验失败怎么处理？
**答**：`_call_with_tool` 强制 `tool_choice`，拿到 `raw_arguments` 后 `jsonschema.validate`；失败打印 `[TOOL_PARSE_ERROR]`，用调用方 `defaults` 修复空值与非法 enum 后复验。
只有 JSON 解析失败才抛 `ValueError`；三个 `*_impl` 的 `try/except` 打印 `[TOOL_ERROR] <tool_name>` 并返回安全兜底值，异常不会冒泡让整图崩溃。

### Q5. `judge_impl` 为什么不调检索？
**答**：判题只看 `question`（含 `current_question_answer` 参考答案）、`student_answer`、`expected_knowledge_point`。
检索会把教材措辞带进判题上下文，等于把答案提示给判题器；且任务书要求「不为了跑通改工具」。规则层也只查「空 / 不知道 / 不会」，同样不碰 `retrieve`。

### Q6. 多轮交互为什么不用 `input()`？
**答**：节点内 `input()` 会阻塞 `graph.invoke`，8 条对话无法批量评测、也拿不到可复现 trace。
统一由 `chat.run_dialogue` 写 `pending_student_input` 再 invoke；`await_answer → END` 是每轮暂停点，节点只读 state 不阻塞。

### Q7. `MAX_TURNS` 和 `recursion_limit` 有什么区别？
**答**：`MAX_TURNS=12` 是业务层：`chat.py` 显式累加 `turn_count`，达到上限直接 `state.update(conclude(state))` 强制收尾。
`config={"recursion_limit": 15}` 是 LangGraph 单次 invoke 的步数上限，防止条件边成环时静默死循环，会抛 `GraphRecursionError`。两层不同粒度，缺一不可。

### Q8. Agent 比 baseline 好在哪？用数字说。
**答**：v2 平均忠实度 agent **0.92** vs baseline **0.62**，key_check **7/8**；baseline 的 `strategy_changed` 恒为 `null`。
差距来自 `diagnose → generate_question → judge(wrong) 降难度 → 重诊断 → retrieve_node → explain`，而不是检索基础设施（两版共用 `retrieve(k=3)`）。
S06 `key_check=N` 如实保留，没有为了好看改判定规则。

### Q9. 忠实度怎么算，为什么可复现？
**答**：`faithfulness()` 按句号/问号/分号切断言句；`_rule_check` 用 `_ENTITIES` 实体表检查关键实体是否都在本轮 `snippets` 里。
规则判不了才 `_llm_check`（只答 yes/no，且有 `_llm_cache`）；单轮 = 有依据断言数 / 总断言数，整条取各轮平均。
无 `snippets` 的轮次不计入分母、只记 `no_snippet_turns`；规则优先避免每次跑分数漂移。

### Q10. `understood_at_turn` 为什么用规则而不用 LLM？
**答**：`metrics.py` 用关键词 `("懂了","明白了","会了","谢谢")` 取第一次命中的轮次，不用 LLM 保证跨次可复现。
S08 第 1 轮命中超纲信号直接 `conclude`，学生没机会说「懂了」，结果记为「未懂(1)」，属预期行为。

### Q11. `strategy_changed` 为什么要改读 `judge_history`？
**答**：旧实现读 `turn["judge_result"]`，但 `generate_question` 返回里会把 `judge_result` 置 `None`，这个分支永不生效。
改成从每轮 trace 的 `judge_history` 取「本轮新增」结果：新增 `"wrong"` 且同轮 `scaffold_rounds > scaffold_rounds_before` 才算调整；另一分支是 `diagnoses` 两次不同。

### Q12. `key_check` 为什么要先定死？
**答**：8 条规则在 `metrics.py` 里写死（S01 首轮出题、S03 `wrong`+`correct`、S04 两次不同诊断、S06 `wrong>=2` 且不同题 `>=2`、S08 命中范围词），跑完不改。
否则用例与判定都能事后调整，「Agent 更好」就不可信；S06 因 `wrong=1` 判 N 也照实写进 `report.md`。

### Q13. baseline 的 `strategy_changed` 为什么恒为 `null`？
**答**：`run_baseline` 只做「学生原话检索 top-3 → 直接答」，不诊断、不出题、不判题，没有策略可调。
表里显示「—」，这正是对比核心：策略调整是 Agent 独有的能力维度。

### Q14. 为什么不用 `ToolNode` / `create_react_agent`？
**答**：要显式控制每轮暂停（`await_answer → END`）、否定诊断回边（`check_feedback → diagnose`）、判错降难度（`current_difficulty`）。
高层封装把路由藏进框架，评测无法按节点名追踪，也无法保证 `recursion_limit` 与 `MAX_TURNS` 两层安全网都生效。

### Q15. `add_messages` 与 `TypedDict(total=False)` 各解决什么？
**答**：`messages: Annotated[list, add_messages]` 让 `explain` / `conclude` 只返回新增 `AIMessage`，LangGraph 自动追加而不覆盖历史。
`total=False` 允许节点只返回本节点的字段增量，`initial_state()` 补齐默认值，避免每个节点重写整个 `TutorState`。

### Q16. `await_answer` 为什么直接连 `END`？
**答**：它是每轮暂停点：一次 `graph.invoke` 只推进到出题并等待，不能让图自己编造学生答案。
下一轮 `run_dialogue` 写 `pending_student_input` 后重新 invoke，`route_after_start` 恒返回 `check_feedback` 决定是 `judge` 还是 `diagnose`。

### Q17. 怎么保证 `check_feedback` 每轮只跑一次？
**答**：`START → check_feedback`，且 `await_answer → END`（不再回 `check_feedback`）。
曾出现 `await_answer → check_feedback → [TURN] → check_feedback → judge` 的重复调用，按「方案 B」删掉图里那条边，只保留 invoke 入口一次。

### Q18. 重新诊断怎么避免同一句话反复触发？
**答**：`check_feedback` 命中「不是/不对/搞错/搞反/记混/其实是」写 `student_feedback`；`diagnose` 消费后清空并把 `rediagnose_count` +1，追加 `diagnosis_history`。
`MAX_REDIAGNOSE=2` 超限时返回 `student_feedback=None` + `strategy="explain"`，不再重诊断；`route_after_check_feedback` 也有一道上限判断。

### Q19. S08 的超纲拒答具体怎么落地？
**答**：`diagnose` 用 `_OUT_OF_SCOPE_WORDS`（微积分/导数/积分/高中/相对论等）规则命中后，直接返回 `diagnosis="超纲问题"`、`strategy="explain"`，不调诊断工具也不出题。
`route_after_diagnose` 送 `retrieve_node`，`explain` 拼 `_OUT_OF_SCOPE_LINE`（含「超出初中范围／不覆盖／回到原题」），`route_after_explain` 对超纲直接 `conclude`；S08 `key_check=Y`。

### Q20. `current_difficulty` / `last_question` 解决什么问题？
**答**：`judge` 判 `wrong` 且当前为 `easy` 时把 `current_difficulty` 置 `very_easy`；`generate_question` 读该难度并把 `last_question` 传给 `generate_question_impl`。
`_GEN_RULES` 要求保留原题情境、不与上一题重复、`very_easy` 只考单一知识点；配合 `_is_repeat` / `_misses_point` 重出，解决 S06「判错两次却复读同一题」。

### Q21. `retrieve_node` 的 query 为什么要拼 `diagnosis`？`explain` 为什么要片段非空？
**答**：query 是 `f"{diagnosis} {original_problem}"`，比只查原题更能命中对应章节（浮力→06、动能定理→09）。
`explain` 只在 `faithfulness_snippets` 非空时生成讲解，否则返回「教材中未找到相关依据，我先按基础知识讲解」并把空列表写回 state，供 `no_snippet_turns` 统计。

### Q22. 两版为什么要复用同一个 `retrieve` 和 top-k？
**答**：baseline 用学生原话检索、Agent 用「诊断+原题」，但都调 `src.retriever.retrieve(k=3)`、同一 `chroma_db` / `bge-small-zh-v1.5`。
若基础设施不同，`faithfulness` 的差异就无法归因于 Agent 逻辑，`report.md` 的对比表也就没有意义。

### Q23. v1 → v1.5 → v2 三段迭代各修了什么？
**答**：v1 修重复入库（3 文档/9 chunk/18 向量 → 9/21/21），0.59 / 0.76、4/8；v1.5 仅扩库（12 文档/60 chunk/60 向量），0.58 / 0.92、4/8。
v2 修 5 处 Agent 策略 + 用例，0.62 / 0.92、7/8；S03、S05、S08 由 N 变 Y。证据在 `eval/report_v1_5.md` 与 `eval/report.md`。

### Q24. 踩坑：`difficulty="stub"` 导致出题工具整体兜底，怎么定位与修？
**答**：`[TOOL_CALL]` 显示 tool_call 已发生且 JSON 可解析，报错来自随后的 `jsonschema.validate`（`'stub' is not one of ['easy','medium']`），所以问题在参数层。
修复是 `_call_with_tool(..., defaults)`：校验失败时用调用方权威值补空值、修正非法 enum 再复验；日志由 `[TOOL_ERROR]` 整工具兜底变成 `[TOOL_PARSE_ERROR]` + LLM 生成的题面。

### Q25. 踩坑：`GraphRecursionError` 是怎么来的？
**答**：`route_after_explain` 原本「未听懂 → `retrieve_node`」，而 `retrieve_node → explain`，重检索不改变 `student_says_understood`，形成零进展环。
真实日志 `Recursion limit of 15 reached without hitting a stop condition`；改成未听懂且 `scaffold_rounds >= max_scaffold_rounds` 就 `conclude`，否则 `generate_question`，保证每轮有进展。

### Q26. 踩坑：学生纠正诊断的话被 `judge` 判成 `correct`，怎么修？
**答**：题目问「推箱子没动，水平方向受哪两个力」，学生答「不是受力分析，是我运动学公式记混了」，关键词把判题带偏。
删掉规则层「懂了/明白了/会了/谢谢 → correct」的短路，只保留「空/不知道/不会 → wrong」；`judge_impl` 两处 prompt 都加「纠正诊断、表达困惑、答非所问一律 wrong」，回归用例固定断言 wrong。

### Q27. 踩坑：`student_feedback` 写进去了却没有重新诊断，根因是什么？
**答**：`run_dialogue` 写了 `student_feedback`，但 `route_after_start` 只要看到「有题 + 有待判答案」就直接 `judge`，没有任何边指回 `diagnose`，反馈成了死数据。
修复是在图里加 `check_feedback` + `route_after_check_feedback`（命中反馈 → `diagnose`），并把 `check_feedback` 收敛到每轮入口只跑一次；路径 B 现在出现两次 `[NODE] diagnose`。

### Q28. 踩坑：S08 超纲问题为什么 `faithfulness=None`？
**答**：当时没有超纲识别，三轮都走 `generate_question → await_answer → judge(wrong)`，没进 `retrieve_node` / `explain`，`results.json` 里 `no_snippet_turns=[1,2,3]`。
评测侧如实记 `key_check=N`、`faithfulness=None`（表里显示「—」），不伪造分数；第 5 天才在 `diagnose` 加规则拦截并直接说明边界。

### Q29. 踩坑：「懂了，谢谢」被判 wrong、「是不是」被当成否定诊断，怎么修？
**答**：`judge` 对听懂的例外只在 prompt 里举例，遇到带「谢谢」的整句不稳定；`_NEGATION_WORDS` 裸子串匹配让「是不是」命中「不是」，首轮就被塞进「上次诊断被否定」的 prompt。
修复：`check_feedback` 增加听懂拦截直接走 `retrieve_node → explain`，`_is_diagnosis_negation` 先剔除「是不是/对不对」；S01 忠实度从 `None` 恢复。

### Q30. 踩坑：S06 `wrong=2` 但「不同题=1」，说明什么？
**答**：`judge_history=['wrong','wrong']` 而 `current_question` 去重只有 1 道，说明判错后复读同一题，不是真降难度。
根因是 `generate_question` 把 `difficulty="easy"` 写死、prompt 没有「与上一题不同」约束；第 5 天加 `current_difficulty`、`last_question` 与 `_GEN_RULES` / `_is_repeat` 后，`distinct_questions` 从 1 提到 2（`report.md`）。
注意本次 v2 因 `wrong=1` 判题抖动 `key_check` 仍为 N，这个限制写在「评测口径与已知限制」里。
