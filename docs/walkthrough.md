# 逐文件走读

阅读顺序：`state.py` → `tools.py` → `nodes.py` → `edges.py` → `graph.py` → `chat.py`。以下每节都回答同一组问题：解决什么问题 / 被谁调 / 调了谁。

## src/state.py

- **解决什么**：定义 `TutorState`（`TypedDict, total=False`），是全图唯一的状态契约；`messages` 用 `Annotated[list, add_messages]` 让节点只返回增量消息而不覆盖历史。
- **被谁调**：`graph.py` 用它构造 `StateGraph`；`chat.py`、`nodes.py`、`eval/metrics.py` 都按这里约定的字段名读写。
- **调了谁**：只依赖 `langgraph.graph.message.add_messages`，不依赖任何节点或工具。
- **关键字段**：`strategy`（记录当前节点，默认不参与路由）、`judge_result` / `judge_history`、`diagnosis` / `diagnosis_history`、`scaffold_rounds`、`current_question` / `current_question_answer`、`pending_student_input`、`student_feedback`、`faithfulness_snippets`。
- **第 5 天新增**：`current_difficulty`（初始 `"easy"`）与 `last_question`，配合 `initial_state()` 给出全部默认值。
- **约束**：第 1 天的字段名一个都没改，否则 smoke test 与评测口径全对不上。

## src/tools.py

- **解决什么**：三个工具的「契约 + 实现」。`DIAGNOSE_SCHEMA` / `GENERATE_QUESTION_SCHEMA` / `JUDGE_SCHEMA` 是原样 JSON Schema；`diagnose_impl` / `generate_question_impl` / `judge_impl` 是真实实现。
- **被谁调**：`nodes.py` 的 `diagnose`、`generate_question`、`judge`；`llm_text` 另被 `explain`、`conclude`、`eval/baseline.py`、`eval/metrics.py` 复用。
- **调了谁**：`OpenAI` SDK（强制 `tool_choice` 的 function calling）、`jsonschema.validate`、`src.retriever.retrieve`（诊断与出题各查 top-3，判题不查）、`src.config` 的三项 LLM 配置。
- **兜底设计**：`_call_with_tool(schema, messages, defaults)` 在参数校验失败时用调用方权威值修复并复验；JSON 解析失败才整体兜底，三个 impl 都有 `try/except` 打印 `[TOOL_ERROR]` 并返回安全值，异常不冒泡。
- **出题约束**：`_GEN_RULES` 要求保留原题情境、不重复上一题；`_is_repeat`（相似度 ≥0.9）、`_misses_point`（知识点实体词）、摩擦类必须问「大小/关系」且不给数值条件，不达标最多重出 2 次。
- **判题约束**：`judge_impl` 规则层只保留「空 / 不知道 / 不会 → wrong」，其余交 LLM；prompt 明确纠正诊断、含糊表述一律 wrong，等价表述与多答相关正确内容可判 correct。

## src/nodes.py

- **解决什么**：8 个节点函数（`check_feedback`、`diagnose`、`retrieve_node`、`generate_question`、`await_answer`、`judge`、`explain`、`conclude`），签名统一 `def xxx(state: TutorState) -> dict`，只返回本节点的字段增量。
- **被谁调**：`graph.py` 用 `add_node` 注册后由 LangGraph 调度；`chat.py` 在业务轮次超限时直接调 `conclude`。
- **调了谁**：`src.tools` 的三个 impl 与 `llm_text`、`src.retriever.retrieve`、`src.edges.MAX_REDIAGNOSE`、`langchain_core.messages.AIMessage`。
- **入口检查**：`check_feedback` 每轮 invoke 开头跑一次，识别听懂（`student_says_understood=True`、`strategy="retrieve"`）、否定诊断（写 `student_feedback`）、超限时写 `strategy="explain"`。
- **诊断**：`diagnose` 先用 `_OUT_OF_SCOPE_WORDS` 规则判超纲，命中直接 `diagnosis="超纲问题"`；否则把 `student_feedback` 拼进 prompt 调 `diagnose_impl`，消费后清空反馈并累计 `rediagnose_count` / `diagnosis_history`。
- **出题 / 暂停**：`generate_question` 读 `current_difficulty` 与 `last_question` 调出题工具，写 `current_question` / `current_question_answer` / `last_question`、`scaffold_rounds+1` 并清空 `judge_result`；`await_answer` 读 `pending_student_input` 写 `student_answer` 后到 `END`。
- **判题 / 讲解**：`judge` 写 `judge_result` / `judge_history`，判 wrong 且难度为 `easy` 时把 `current_difficulty` 降到 `very_easy`；`retrieve_node` 用 `f"{diagnosis} {original_problem}"` 查 top-3 写 `faithfulness_snippets`。
- **收尾**：`explain` 只在片段非空时生成讲解（超纲时拼接 `_OUT_OF_SCOPE_LINE` 边界说明），写 `messages` 与 `student_says_understood`；`conclude` 写 3 行总结消息。

## src/edges.py

- **解决什么**：5 个条件边函数，把「状态」翻译成「下一个节点名」，并承载 `MAX_REDIAGNOSE=2` 这个业务上限。
- **被谁调**：`graph.py` 的 `add_conditional_edges`；不反向依赖节点实现。
- **调了谁**：只依赖 `langgraph.graph.END` 与传入的 state。
- **关键分支**：`route_after_start` 恒返回 `check_feedback`（每轮只检查一次）；`route_after_check_feedback` 按听懂 / `strategy=="explain"` / `student_feedback` / 有待判题分派。
- **诊断与判题后**：`route_after_diagnose` 超纲走 `retrieve_node`、正常走 `generate_question`；`route_after_judge` 判对先 `retrieve_node`（讲解必须有依据）、判错走 `generate_question`。
- **防死循环**：`route_after_explain` 不再回 `retrieve_node`，超纲或听懂或 `scaffold_rounds >= max_scaffold_rounds` 就 `conclude`，否则 `generate_question` 保证每轮有进展。

## src/graph.py

- **解决什么**：把节点与条件边组装成 `StateGraph(TutorState)` 并 `compile()`，提供 `run_once`；定义业务轮次上限 `MAX_TURNS=12`。
- **被谁调**：`chat.py` 拿 `graph` 做每轮 `invoke`；`scripts/day1_smoke_test.py` 用 `run_once`；`eval/run_eval.py` 只引用 `MAX_TURNS`。
- **调了谁**：`src.nodes` 的全部节点、`src.edges` 的全部条件边、`src.state` 的 `TutorState` / `initial_state`。
- **关键边**：`START→check_feedback`；`await_answer→END`（每轮暂停）；`generate_question→await_answer`；`retrieve_node→explain`；`conclude→END`。
- **映射表**：每个 `add_conditional_edges` 的字典键必须与条件边返回值完全一致，曾因死映射修过一次（见 `docs/pitfalls.md`）。
- **安全网**：`run_once` 与 `chat.py` 都传 `config={"recursion_limit": 15}`，与 `MAX_TURNS` 是两层独立保险。

## src/chat.py

- **解决什么**：`run_dialogue(problem, student_turns, return_trace=False)` 是唯一多轮入口，把学生发言从外部写进 `pending_student_input`，节点内不 `input()` 阻塞，因此可测试、可评测。
- **被谁调**：`scripts/day2_manual_test.py`、`eval/run_eval.py`；`return_trace=True` 时评测拿到 `(state, trace)`，默认 False 时返回值行为与第 2 天一致。
- **调了谁**：`src.graph` 的 `MAX_TURNS` / `graph`、`src.nodes.conclude`、`src.state.initial_state`。
- **每轮动作**：`turn_count+1`、写 `pending_student_input`、有 `current_question` 时把本轮发言也写进 `student_answer`、`graph.invoke(..., config={"recursion_limit": 15})`、打印 `[TURN i]`。
- **trace 字段**：`strategy`、`judge_result`、`scaffold_rounds` / `scaffold_rounds_before`、`diagnoses`、`current_question`、`difficulty`、`judge_history`、`snippets`、`agent_answer`，供 `eval/metrics.py` 算指标。
- **收尾**：`turn_count >= MAX_TURNS` 时直接 `state.update(conclude(state))` 强制结束；`strategy=="conclude"` 时提前 break。

## 配套文件（一句话）

- `src/config.py`：读 `.env`，缺 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` 就打印提示并 `sys.exit(1)`。
- `src/index.py`：加载 `corpus/` → `RecursiveCharacterTextSplitter(500, 20)` → 本地 `HuggingFaceEmbeddings` → 写 `chroma_db/`。
- `src/retriever.py`：`retrieve` / `retrieve_with_scores` 从已持久化库检索，保证 `source` 与 `chunk_id` metadata，两版评测共用 top-3。
- `eval/baseline.py`：`run_baseline` 只检索 + 直接答，不诊断 / 出题 / 判题。
- `eval/metrics.py`：`understood_at_turn` / `strategy_changed` / `faithfulness`（规则优先 + LLM 兜底）/ `key_check`。
- `eval/run_eval.py`：同一套输入跑两版，写 `results.json` 与 `report.md`（含 v1→v2 对比与评测口径说明）。
