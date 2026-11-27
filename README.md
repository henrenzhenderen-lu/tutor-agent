# tutor-agent

初中物理力学诊断式辅导 Agent：LangGraph 手写 StateGraph + 3 个 function calling 工具（诊断 / 出铺垫题 / 判题）+ 规则优先的 RAG 忠实度评测。同一套学生输入分别喂给「普通 RAG 答疑 baseline」和「Agent 版」，产出可复现的对比表。

## 1. 快速开始

Python 3.10+，在 `tutor-agent/` 目录下依次执行：

```bash
# 1) 安装依赖
pip install -r requirements.txt

# 2) 配置 LLM：复制模板为 .env，填三项 LLM 配置（缺失会在启动时明确报错并退出）
cp .env.example .env
#   LLM_API_KEY=sk-你的密钥
#   LLM_BASE_URL=https://api.deepseek.com/v1
#   LLM_MODEL=deepseek-chat
#   （CHROMA_DIR=./chroma_db、EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5 保持默认）

# 3) 建向量库：加载 corpus/ 下 12 份讲义 → 切分 → 本地 bge-small-zh 向量化 → 写入 chroma_db/
python -m src.index

# 4) 跑评测：8 条对话 × (baseline, Agent)，生成 eval/results.json 与 eval/report.md
python scripts/day3_eval.py
```

说明：`.env` 只放本地、已被 `.gitignore` 忽略；embedding 模型本地 CPU 跑，不调用在线 LLM API 做向量化。若 HuggingFace 直连不通，建库/检索前设置 `HF_ENDPOINT=https://hf-mirror.com`（模型已缓存时会走离线加载）。`chroma_db/` 是 `src.index` 的产物，clone 后必须先建库。

## 2. 架构

全图是手写的 `StateGraph(TutorState)`（没有用 `ToolNode` / `create_react_agent`）。`await_answer → END` 是**每轮暂停点**：一次 `graph.invoke` 只推进到出题并等待，下一轮由 `chat.run_dialogue` 写入 `pending_student_input` 后重新 invoke。

```
START ──> check_feedback                  ← 每轮 invoke 入口，每轮只跑一次
            ├─ 学生说"懂了/谢谢" ────────────────────> retrieve_node → explain → conclude → END
            ├─ student_feedback 且 rediagnose_count<2 ─> diagnose（重新诊断，反馈消费后清空）
            ├─ 已有 current_question 且 judge_result=None ─> judge
            └─ 首轮 / diagnosis 为空 ──────────────────> diagnose

diagnose ──命中超纲词──> retrieve_node → explain（说明"超出初中范围、不覆盖、回到原题"）→ conclude
          └──正常──────> generate_question ──> await_answer ──> END（本轮暂停）

下一轮 invoke：check_feedback → judge
  judge(correct) ──> retrieve_node → explain ──> conclude / generate_question
  judge(wrong)   ──> current_difficulty: easy → very_easy ──> generate_question（换题 / 降难度）
```

**三个工具**（`src/tools.py`，原样 JSON Schema + 强制 `tool_choice` + `jsonschema` 校验 + 异常兜底）：

| 工具 | 调用方 | 是否与检索有关 |
|------|--------|----------------|
| `diagnose_knowledge_point` → `diagnose_impl` | `diagnose` | 先 `retrieve(f"{原题} {学生原话}", k=3)`，输出一个知识点短语 |
| `generate_scaffold_question` → `generate_question_impl` | `generate_question` | 先 `retrieve(knowledge_point, k=3)`，按"保留原题情境 + 不与上一题重复 + 难度档位"出题 |
| `judge_answer` → `judge_impl` | `judge` | **不检索**，只看题目（含参考答案）、学生回答、知识点 |

`explain` / `conclude` 复用 `llm_text` 生成讲解与 3 行总结；`retrieve_node` 用 `f"{diagnosis} {original_problem}"` 查 top-3，把片段写进 `faithfulness_snippets` 作为讲解依据。

**state 关键字段**（`src/state.py`）：`messages`（`add_messages` 累加）、`original_problem`、`diagnosis`、`student_answer`、`judge_result`、`strategy`、`scaffold_rounds` / `max_scaffold_rounds`、`student_says_understood`、`faithfulness_snippets`；多轮与反馈相关：`current_question` / `current_question_answer`、`pending_student_input`、`student_feedback`、`turn_count`、`rediagnose_count` / `diagnosis_history` / `judge_history`；策略相关：`current_difficulty`（`easy` → `very_easy`）、`last_question`。

**三层安全网**：LangGraph `recursion_limit=15`（每次 invoke 都传）+ 业务 `MAX_TURNS=12`（`chat.py` 显式计数强制 `conclude`）+ `MAX_REDIAGNOSE=2`（超限不再重新诊断）。

## 3. 评测结果

下表原样取自 `eval/report.md`（数据来自 `eval/results.json`，由 `python scripts/day3_eval.py` 真实跑出）：

| id | profile | baseline 懂了@轮 | agent 懂了@轮 | agent 调整策略 | baseline 忠实度 | agent 忠实度 | key_check 是否达成 | 备注 |
|----|---------|------------------|---------------|----------------|-----------------|--------------|--------------------|------|
| S01 | 完全零基础 | 3 | 3 | Y | 1.00 | 1.00 | Y | 首轮出铺垫题而非直接讲解 |
| S02 | 前概念错误 | 3 | 3 | Y | 0.67 | 1.00 | Y | 诊断转向受力/平衡 |
| S03 | 计算粗心 | 4 | 4 | Y | 0.54 | 0.76 | Y | 判题经历 wrong→correct |
| S04 | 纠正诊断 | 3 | 3 | Y | 0.50 | 1.00 | Y | 两次诊断不同 |
| S05 | 铺垫题答对 | 4 | 4 | Y | 0.50 | 0.92 | Y | 答对后收尾讲解 |
| S06 | 连续答错 | 4 | 4 | Y | 0.42 | 0.92 | N | wrong=1, 不同题=2 |
| S07 | 明确说懂了 | 3 | 3 | Y | 0.67 | 1.00 | Y | 说懂后总结终止 |
| S08 | 超纲/无关 | 3 | 未懂(1) | N | 0.67 | 0.75 | Y | 引用范围约束或拉回 |
| 平均 | — | — | — | — | 0.62 | 0.92 | 7/8 | 先讲平均，再看个案 |

**v1 → v1.5 → v2 三段迭代**（数字均来自仓库内归档，不是推演）：

| 阶段 | 做了什么 | 知识库 | 平均忠实度 baseline / agent | key_check |
|------|----------|--------|------------------------------|-----------|
| v1 | 修重复入库（同一份语料被写两次） | 3 文档 / 9 chunk / 18 向量 → 9 文档 / 21 chunk / 21 向量 | 0.59 / 0.76 | 4/8 |
| v1.5 | 仅扩库：12 章讲义、每章 2000+ 字，重建索引（见 `eval/report_v1_5.md`） | 12 文档 / 60 chunk / 60 向量 | 0.58 / 0.92 | 4/8 |
| v2 | 修 Agent 策略：真降难度、保留原题情境、超纲拒答、补答对用例、修 `strategy_changed` | 12 文档 / 60 chunk / 60 向量 | 0.62 / 0.92 | 7/8 |

v2 相对 v1 有 3 条 `key_check` 由 N 变 Y（S03、S05、S08）；S06 仍是 N（`wrong=1` 的判题抖动，如实记录未改判定规则）。注意 v1.5→v2 的 agent 平均忠实度都是 0.92，提升主要体现在 key_check 4/8→7/8；跨版本比较请看 faithfulness 与 key_check，不要只看「第几轮懂了」。

## 4. 已知限制

摘自 `eval/report.md` 的「评测口径与已知限制」：

- **S05（选 B 处理）**：本次 key_check=Y 依赖出题工具当次恰好问“静摩擦力与哪个力平衡”，学生答“重力沿斜面的分力”正好对上。student_turns 未改为固定正确答题版，correct 存在稳定性风险，用例修正列为后续改进项。
- **S03/S05 轮次变化**：两条的 student_turns 在 v2 中从 3 轮扩为 4 轮，understood_at_turn 从 3 变 4 是用例变更导致，不可与 v1 直接比较；跨版本比较看 faithfulness 和 key_check。
- **S08 预期行为**：第 1 轮命中超纲信号后直接 retrieve→explain→conclude，学生无机会说“懂了”，understood_at_turn 记为“未懂(1)”属预期，不代表 Agent 表现差。
- **S06 判题抖动**：本次 wrong=1（上一轮 wrong=2），原因是“好像是重力沿斜面的分力”这句含糊表述两次被判不同结果。规则层硬规则只覆盖“我不会/不知道”，含糊表述仍交 LLM。key_check=N 是真实结果，未改判定规则。后续改进：把“好像是/可能是/大概是”这类含糊词在规则层直接判 wrong。

## 5. 项目结构

```
tutor-agent/
├── README.md                        本文件：5 分钟看懂的快速开始 / 架构 / 评测 / 限制
├── requirements.txt                 12 个依赖：LangGraph、LangChain 系列、Chroma、OpenAI SDK 等
├── .env.example                     环境变量模板（CHROMA_DIR / EMBEDDING_MODEL / 三项 LLM 配置）
├── .env                             本地真实 LLM 配置，被 .gitignore 忽略，不入库
├── .gitignore                       忽略 .env、chroma_db/、__pycache__/、*.pyc、.venv/
├── corpus/                          12 份初中物理力学讲义（UTF-8，两位编号前缀）
│   ├── 01_力的概念与受力分析.txt      力的三要素、重力/弹力/摩擦力、受力分析步骤与例题
│   ├── 02_摩擦力与牛顿第一定律.txt    静/滑动/滚动摩擦、方向判断、牛顿第一定律与惯性
│   ├── 03_斜面上的平衡.txt            斜面三力平衡、静摩擦力方向、斜面作为简单机械
│   ├── 04_二力平衡与惯性.txt          二力平衡四条件、平衡力 vs 相互作用力、探究实验
│   ├── 05_压强.txt                    p=F/S、p=ρgh、大气压、柱体压强推导
│   ├── 06_浮力.txt                    阿基米德原理、称重法、浮沉条件、轮船/潜水艇
│   ├── 07_简单机械.txt                 杠杆平衡条件、定/动滑轮、滑轮组、机械效率
│   ├── 08_功、功率与机械能.txt         W=Fs、P=W/t、动能/势能、机械能守恒
│   ├── 09_动能与动能定理的适用范围.txt  明确写"动能定理属高中内容，初中不要求"的超纲边界
│   ├── 10_运动学基础.txt               v=s/t、平均速度、加速度与匀变速的定性处理
│   ├── 11_力的合成与分解.txt            同一直线合成、合力范围、平行四边形法则（高中拓展）
│   └── 12_实验与常见错误.txt            四个探究实验、受力分析/摩擦力方向常见错误与例题
├── chroma_db/                       src.index 生成的持久化向量库（已忽略，clone 后需重建）
├── data/eval_dialogues.json          第 1 天占位对话（S01），保留不动避免破坏旧验收
├── docs/
│   ├── pitfalls.md                  7 条真实踩坑：现象 / 定位 / 根因 / 修复 / 验证
│   ├── walkthrough.md               逐文件说明：解决什么问题、被谁调、调了谁
│   ├── interview_qa.md              30 个面试追问 + 参考答案要点
│   └── trace_walkthrough.md          S03（路径 A）/ S04（路径 B）逐节点 state 流转
├── eval/
│   ├── __init__.py                  把 eval 声明为包
│   ├── dialogues.json               8 条评测对话，同一套 student_turns 喂给两版
│   ├── baseline.py                  run_baseline：普通 RAG 答疑，不诊断/出题/判题
│   ├── metrics.py                   understood_at_turn / strategy_changed / faithfulness / key_check
│   ├── run_eval.py                  跑两版、写 results.json 与 report.md（含 v1→v2 对比）
│   ├── results.json                 本次真实跑出的 8 条结果，不编数字
│   ├── report.md                    对比表 + 平均行 + v1→v2 对比 + 评测口径与已知限制
│   └── report_v1_5.md               v1.5「仅扩库」基线归档，迭代证据
├── scripts/
│   ├── day1_smoke_test.py           第 1 天验收：向量库 / metadata / 图路径
│   ├── day2_manual_test.py          第 2 天验收：路径 A / B + 判题回归用例
│   └── day3_eval.py                 评测入口：python scripts/day3_eval.py
└── src/
    ├── __init__.py                  把 src 声明为包
    ├── config.py                    读 .env，暴露常量；三项 LLM 配置缺失即打印提示并退出
    ├── index.py                     DirectoryLoader → 切分(500/20) → 本地 embedding → Chroma
    ├── retriever.py                 retrieve / retrieve_with_scores，两版共用同一 top-3
    ├── state.py                     TutorState + initial_state，全图唯一状态契约
    ├── tools.py                     三个 JSON Schema + function calling 实现 + 参数校验/兜底
    ├── nodes.py                     8 个节点函数：check_feedback / diagnose / ... / conclude
    ├── edges.py                     5 个条件边函数 + MAX_REDIAGNOSE=2
    ├── graph.py                     StateGraph 组装与编译、MAX_TURNS=12、run_once
    └── chat.py                      run_dialogue 多轮入口，return_trace 可选返回每轮轨迹
```

想深入看实现顺序：`docs/walkthrough.md`（文件职责）→ `docs/trace_walkthrough.md`（一次对话怎么走）→ `docs/interview_qa.md`（为什么这么设计）→ `docs/pitfalls.md`（踩过的坑）。
