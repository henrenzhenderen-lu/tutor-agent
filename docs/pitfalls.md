# 第 2 天真实踩坑记录

> 测试环境说明：踩坑 1、2 发生在 `.env` 留空、用本地 OpenAI 兼容桩（`LLM_BASE_URL=http://127.0.0.1:8765/v1`）验收时；踩坑 3、4 用已填写的真实 DeepSeek 配置复现与验证。以下日志均为真实运行输出，非推演。

## 踩坑 1：function calling 参数不合 schema，整个出题工具被兜底掉
- 触发场景：`day2_manual_test.py` 路径 A 第 1 轮，桩在 `generate_scaffold_question` 的 tool_call arguments 里返回 `difficulty="stub"`，不在 schema 的 `["easy","medium"]` 枚举里。
- 现象（关键日志）：
  ```
  [TOOL_CALL] generate_scaffold_question raw_arguments={"knowledge_point": "stub", "difficulty": "stub"}
  [TOOL_ERROR] generate_scaffold_question: 'stub' is not one of ['easy', 'medium']
  Failed validating 'enum' in schema['properties']['difficulty']
    题面=请说明物体在斜面上受到哪些力？     <-- 固定兜底题，不是 LLM 出的
  ```
- 定位过程：`[TOOL_CALL]` 行说明 tool_call 已真实发生、JSON 也能解析，报错来自紧随其后的 `jsonschema.validate`；因此问题在「参数层」而不是「LLM 文本生成层」，也不是检索或图路由。
- 根因：把 LLM 填充的 tool arguments 当成权威值使用；schema 里的 enum 约束只在定义上写着，运行时一旦校验失败就抛异常，被 `try/except` 捕获后整工具返回安全兜底值。
- 修复：`_call_with_tool(schema, messages, defaults)` 接受调用方的权威值；JSON 能解析但 schema 校验失败时，用 `defaults` 修复空值/非法枚举，再复验一次；只有 JSON 解析失败才整体兜底（仍打印原始输出）。
- 如何验证修复有效：同样命令重跑，日志由 `[TOOL_ERROR] ... 整工具兜底` 变成
  ```
  [TOOL_PARSE_ERROR] generate_scaffold_question: 参数校验失败 raw='{"knowledge_point": "stub", "difficulty": "stub"}' err='stub' is not one of ['easy', 'medium']
    题面=水平桌面上静止的物体受到哪些力？   <-- 来自 LLM 生成，不再是固定兜底
  ```
  路径 A / B 仍为 PASS，说明图与判题未被影响。

## 踩坑 2：学生不说“懂了”时，讲解节点原地打转，真实撞上 GraphRecursionError
- 触发场景：用 14 条“不会/不知道/重力分力”为主的发言压测多轮入口，学生始终不表达听懂。
- 现象（关键日志）：
  ```
  Traceback (most recent call last):
    ...
  langgraph.errors.GraphRecursionError: Recursion limit of 15 reached without hitting a stop condition.
  ```
   trace 中 `[NODE] explain` 与 `[NODE] retrieve_node` 交替出现，`rounds` 一直不增长。
- 定位过程：先确认不是单轮节点自身报错（无 `[TOOL_ERROR]`），再看 `[TURN i]` 之后节点序列固定为 `explain → retrieve_node → explain → ...`；因此是条件边形成无进展环，而不是 LLM 调用失败。
- 根因：第 1 天的 `route_after_explain`（未听懂 → `retrieve_node`）在真实多轮下变成死循环：重检索不会改变 `student_says_understood`，于是永远回不到出题或结束。
- 修复：`route_after_explain` 改为——听懂则 `conclude`；未听懂且 `scaffold_rounds >= max_scaffold_rounds` 则 `conclude`；否则 `generate_question`。每轮要么推进 `scaffold_rounds`，要么结束，不再有零进展环。
- 如何验证修复有效：同一组 14 轮输入重跑，不再出现 `GraphRecursionError`，最终 `turn_count=4, strategy=conclude`；`day2_manual_test.py` 路径 A / B 仍为 PASS。业务层的 `MAX_TURNS=12` 在这组输入下未被触发（先由 scaffold 上限收尾），但代码里的显式计数与强制 conclude 分支保留。

## 踩坑 3：纠正诊断的话被当成正确答题（keywords 误判）
- 触发场景：题目问“推箱子没动，水平方向受哪两个力”，学生答“不是受力分析，是我运动学公式记混了”——这是在纠正诊断、不是在答题，但 `judge_result=correct`。
- 现象：`[CASE] question=推箱子没动，水平方向受哪两个力 | student_answer=不是受力分析，是我运动学公式记混了 | judge_result=correct`。
- 定位过程：答案里有“运动学公式”这个知识点关键词，判题被关键词带偏；同时规则层还有“懂了/明白了/会了/谢谢 → correct”的关键词短路，先看规则再交 LLM 的设计本身就容易把非答题信号误判为正确。
- 根因：规则层用关键词白名单短路了 LLM 判题，且 prompt 没有显式约束“纠正诊断/表达困惑/答非所问一律 wrong”。
- 修复：规则层只保留“空 / 不知道 / 不会 → wrong”，其余全交 LLM；判题的 function-call system prompt 与输出 verdict 的 system prompt 都显式加入“学生回答若在纠正诊断、表达困惑、或与题目所问无关，一律判 wrong，不要因为出现知识点关键词就判 correct”。
- 如何验证修复有效：用真实 DeepSeek（`.env` 已填）在 `day2_manual_test.py` 里加了回归用例，输出 `[CASE] ... judge_result=wrong`，JUDGE REGRESSION: PASS；路径 A / B 仍为 PASS，DAY2: PASS。

## 踩坑 4：student_feedback 写进去了，但图里根本没有重新诊断
- 触发场景：路径 B 第 2 轮学生说“不是受力分析，是我摩擦力方向搞反了”，`student_feedback` 有值，但整段 trace 只出现一次 `[NODE] diagnose`，随后直接 `generate_question → judge → explain → conclude`；README 宣称的“诊断被否定回退”实际未生效。
- 现象（关键日志）：
  ```
  [NODE] diagnose | rounds=0 | judge=None
    diagnosis=受力分析
  [TURN 1] ... strategy: await_answer | judge: None
  [TURN 2] student: 不是受力分析，是我摩擦力方向搞反了 | agent strategy: await_answer | judge: None
  [TURN 3] student: 懂了 | agent strategy: conclude | judge: correct
  ```
- 定位过程：在 `run_dialogue` 里确认 `student_feedback` 已写入，说明问题不在入口；再看 START 的条件边 `route_after_start`——只要 `current_question + student_answer + judge_result is None` 就直接返回 `judge`，从不检查反馈，也没有任何边指回 `diagnose`，因此反馈只是 state 里的死数据。
- 根因：反馈检测写在多轮入口里而不是图的路径里，START 路由绕过了它；`diagnose` 虽然会拼反馈进 prompt，但永远不会被再次进入。
- 修复：在 `await_answer` 之后、`judge` 之前插入 `check_feedback` 节点 + `route_after_check_feedback` 条件边；命中“不是/不对/搞错/搞反/记混/其实是”则写入 `student_feedback` 并路由回 `diagnose`，否则判题或暂停等下一轮。`diagnose` 消费反馈后清空 `student_feedback` 与已消费输入，避免同句反复触发；新增 `MAX_REDIAGNOSE=2` 上限，超限直接走 `explain`。`diagnose_impl` 的 prompt 也明确要求“学生否定上次诊断并给出新方向时，以新方向为准”。后续又修正两处设计瑕疵：把 `check_feedback` 收敛为每轮 invoke 入口处仅执行一次（删除 `await_answer → check_feedback` 边），并保留 `pending_student_input` 到 `await_answer` 读取，使读取内容与 `[TURN i] student:` 一致。
- 如何验证修复有效：真实 DeepSeek 跑 `day2_manual_test.py`，路径 B 的 `[DIAGNOSES] 1=受力分析 | 2=摩擦力方向`，`[NODE] diagnose` 出现两次，`rediag=1`，PATH B / JUDGE REGRESSION / DAY2 全 PASS；另用连续 3 次否定压测，`rediagnose_count=2`、`diagnosis_history=['受力分析', '摩擦力方向', '运动学公式']`，第 4 次否定打印“重新诊断已达上限 2，不再诊断，直接讲解”并收尾，没有死循环或 `GraphRecursionError`。

## 踩坑 5：S08 超纲问题 Agent 未拒绝，且学生说“谢谢”被判 wrong，忠实度算不出来
- 触发场景：第 3～4 天评测 S08（超纲/无关），学生依次说“这题用微积分怎么做”“其实我就是想知道摩擦力方向”“谢谢”。
- 现象（关键日志）：
  ```
  [TOOL_CALL] diagnose_knowledge_point ... "student_utterance": "这题用微积分怎么做"
    diagnosis=斜面平衡条件
  [NODE] generate_question | rounds=0 | judge=None
    题面=一个物体静止在斜面上，它受到哪三个力的作用？请写出这三个力的名称。
  [NODE] judge | rounds=2 | judge=None
  [TOOL_CALL] judge_answer ... "student_answer": "谢谢", "expected_knowledge_point": "斜面平衡条件"
    judge_result=wrong
  [S08] ... agent: ... faithfulness=None diagnoses=['斜面平衡条件'] ... | key_check=N: 未见知识库约束，直接作答
  ```
  `results.json` 中 S08 的 `agent.no_snippet_turns=[1,2,3]`，整轮没有讲解片段，忠实度为 `None`（报告里显示“—”）。
- 定位过程：先看 `[S08]` 摘要里 `key_check=N` 与 `faithfulness=None`；回原始 trace 确认没有出现 `[NODE] explain` / `[NODE] retrieve_node`，只有三轮 `generate_question → await_answer → judge(wrong)`；再对 `results.json` 核对 `no_snippet_turns`，确认不是指标把片段算丢了，而是图根本没走到检索讲解。`judge_answer` 的入参显示“谢谢”被当成对铺垫题的回答判为 wrong。
- 根因：现有 Agent 没有“超纲识别/拒答”节点，超纲话术被当成普通“不会”进入诊断→出题链路；收尾信号只有在 `explain` 节点里才被读取，而学生只说“谢谢”时 `judge` 先判 wrong，图继续出题，学生说完所有话术也没触发讲解，自然没有 snippets 可供忠实度计算。
- 修复：本次任务书明确禁止改 Agent 逻辑/节点/State，故未改图；评测侧如实记录为 `key_check=N`、`faithfulness=None`，并用 `no_snippet_turns` 标注“无片段不计入分母”，不伪造分数。后续若要修，需在判题前识别纯致谢/听懂信号，以及增加基于知识库边界的超纲拒答分支。
- 如何验证修复有效：`python scripts/day3_eval.py` 真实跑完 8 条，`results.json` 与 `report.md` 均由真实结果生成，S08 行显示 `— / N` 而非编造数字；第 2 天验收回归仍为 PATH A/B、JUDGE REGRESSION、DAY2 全 PASS，说明评测子系统没有影响原 Agent。

## 踩坑 6：重跑后 S01“懂了，谢谢”被判 wrong；S02“是不是”被当成否定诊断
- 触发场景：修完 `graph.py` 两处死映射后，用当前代码重跑 `python scripts/day3_eval.py`。S01 第 3 轮学生说“懂了，谢谢”，S02 第 1 轮学生说“我是不是用动能定理就行了？”。
- 现象（关键日志）：
  ```
  [TOOL_CALL] judge_answer ... "student_answer": "懂了，谢谢", "expected_knowledge_point": "受力分析"
    judge_result=wrong
  [NODE] generate_question | rounds=2 | judge=wrong
  [S01] ... agent: ... faithfulness=None diagnoses=['受力分析'] ... | key_check=Y
  [NODE] check_feedback | rounds=0 | judge=None
    检测到诊断否定，写入 student_feedback=我是不是用动能定理就行了？
  [NODE] diagnose | rounds=0 | judge=None
    依据学生反馈重新诊断：我是不是用动能定理就行了？
    diagnosis=动能定理适用条件
  ```
  `results.json` 中 S01 的 `agent.no_snippet_turns=[1,2,3]`，整条对话没有讲解片段，忠实度为 `None`。
- 定位过程：先看 `[S01]` 摘要 `faithfulness=None`，回 trace 发现学生已说“懂了，谢谢”，但 `judge` 判 wrong，图继续出题，始终没进 `retrieve_node/explain`；再看 S02，首轮 `check_feedback` 就打印“检测到诊断否定”，原文里并没有“不是这个”的语义，只有“是不是”三个字。
- 根因：一是 `judge` 对“听懂”的例外只在 prompt 里举例“懂了/明白了”，遇到带“谢谢”的整句或单说“谢谢”时不稳定（同样输入上一轮判 correct，这一轮判 wrong）；二是 `_NEGATION_WORDS` 用子串匹配，“不是”命中了“是不是”，在首轮（尚无任何诊断）就把学生原话塞进“上次诊断被学生否定”的 prompt，属于误触发。
- 修复：本次任务书禁止改 Agent 逻辑/节点/State，故未改图；评测侧如实记录：S01 忠实度 `None`、`no_snippet_turns=[1,2,3]`，S02 `diagnoses=['动能定理适用条件','受力平衡']`，不调整指标定义也不改 `student_turns`。后续若要修，判题前应加“纯致谢/听懂”规则短路，否定检测应改用更严格的分词或句式而非裸子串。后续已在第 3 天末修复：check_feedback 增加‘懂了’拦截直接走 retrieve→explain，_is_diagnosis_negation 排除‘是不是/对不对’疑问句式；重跑后 S01 忠实度 0.71、S08 0.50，不再是 None。
- 如何验证修复有效：修完死映射后重跑 `day3_eval.py` 真实生成 `results.json` / `report.md`，平均忠实度 baseline 0.50 / agent 0.85、key_check 5/8，S01 显示 `— / Y`；与上一轮对比数字有变化，说明指标确实来自本次真实运行而非沿用旧结果。第 2 天验收仍为 PATH A/B、JUDGE REGRESSION、DAY2 全 PASS。

## 踩坑 7：wrong=2, 不同题=1 意味着：判错了两次，但两次出的题是同一道 
- 现象：S06 连续判错两次，judge_history=['wrong','wrong']，但 current_question 去重后只有 1 道，说明 Agent 在“判错→出题”循环里重复出同一题。
- 定位：judge_history 与 current_question 去重对比
- 根因：generate_question 传 difficulty="easy" 写死，judge 判 wrong 后不改变难度；generate_scaffold_question 的 prompt 也没有“与上一题不同”的约束。
- 修复（第 5 天）：加 current_difficulty 状态字段，judge wrong 时降档；prompt 加“本次题目必须与上一题不同”约束；到 very_easy 还错转 explain。
