# USAGE — 操作手册

本文件只讲**怎么用**：命令、参数、读写文件、退出码、常见改图操作。
设计理由见 `METHOD.md`，核验口径见 `QA.md`，边界见 `LIMITS.md`；`SKILL.md` 是本体（读输入的顺序与落盘纪律），这里不重复它的叙述。

---

## 0. 前置与约定

- Python ≥ 3.9，**只用标准库**；脚本本身不调用模型、不联网（模型由调用本 Skill 的 Agent 提供）。
- 平台路径：输入 `/input`（只读）、工作区 `/app/work`、产物 `/app/output`。
  本地运行时换成任意可写目录即可；所有脚本的路径参数都接受绝对/相对路径。
- 下文命令假设已设置：

```bash
SKILL_DIR=/skills/weekly-skill      # 本地：指向 submission/ 目录
WORK=/app/work                      # 段落索引、graph.json、queries.json 等中间件
OUT=/app/output                     # 最终交付件
CASE=/input/case.json               # 可缺省，见 1.2
```

- 多数脚本的 stdout 是一行 JSON 摘要；`kg_query.py --propose` 与 `kg_jats.py` 打多行 JSON，`kg_selftest.py` 打 PASS/FAIL 行。
  判断成败看**退出码**与 `$WORK/verification.json` 的 `status`，不要只看 stdout 里的 `ok`。
- `kg_verify.py` 的 K31/K32 默认检查 `<WORK 的父目录>/output`；输出目录不叫 `output` 时，用环境变量 `KG_OUT` 指定（见 §6.1）。

---

## 1. 三条典型用法

### 1.1 (a) 有 `case.json` 的标准评测流程

```bash
mkdir -p "$WORK" "$OUT"

python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /input --out "$WORK"
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_align.py"      --work "$WORK"

# —— 这一步由 Agent 完成：读 $WORK/digest.md + $WORK/candidates.md，
#    按 $SKILL_DIR/resources/graph_schema.json 写 $WORK/graph.json。
#    预算紧时可先跑 kg_build.py 出骨架图（见 1.3），再在骨架上改。

python3 "$SKILL_DIR/scripts/kg_verify.py" --work "$WORK" --case "$CASE"
# 读 $WORK/verify_report.md：按 blocking → major 修图；改完重跑本行。
# 注意：此时 queries.json 尚未生成，K21/K24 会报 blocking，属预期；
# 本轮只看图相关 blocking（K04/K05/K07/K08/K09/K10/K11/K14/K18/K19/K26）。

python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK" --propose
python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK"

python3 "$SKILL_DIR/scripts/kg_export.py"  --work "$WORK" --out "$OUT"
python3 "$SKILL_DIR/scripts/kg_verify.py"  --work "$WORK" --case "$CASE"   # assemble 前最后一次
python3 "$SKILL_DIR/scripts/kg_assemble.py" --work "$WORK" --out "$OUT" --case "$CASE"
```

**顺序纪律（有代码依据，不是建议）：**

- `kg_export.py` 必须在最终 `kg_verify.py` 之前：K31/K32 检查 `<WORK 父目录>/output` 下的 `nodes.csv`/`edges.csv`/`report.md`，导出与组装没做时这两项必然失败（minor）。
- `kg_assemble.py` 必须在最终 `kg_verify.py` 之后：它比对 `verification.json` 与 `graph.json` 的 mtime，核验早于图时把 `status` 压到 `partial`，并往 `uncertainties` 写一条 `verification_stale`（`kg_assemble.py::_verification_is_stale`）。
- 改图后若 node/edge id 变了，`queries.json` 里的引用会失效（K21 检查 `nodes`/`edges` 必须真实存在）。推荐先定图、再跑查询；改图后按 `query → export → verify → assemble` 重跑。
- **minor 不影响 `status`**：K31/K32 是 minor，`status` 只由 blocking/major 决定。第一次 assemble 之前，最终 verify 会有一项 K32（`report.md` 未生成）；想要输出目录里也是 33/33 的快照，就在 assemble 之后再跑一次 verify → assemble（第二次 assemble 会用新核验件覆盖输出里的 `verification.json`）。

**交付判定：** `result.json` 的 `status` 由 `kg_assemble.py` 依核验结果决定，只会被压低、不会被抬高：
`verification.status=fail` 且有节点 → 至多 `partial`；无节点/无图 → `failed`；`partial` 或核验陈旧 → `partial`；否则取 `graph.json` 自己声明的 `success|partial|failed`（`kg_assemble.py:54-66`）。

**空跑一遍合成示例（不涉及任何真实案例结果）：**

```bash
rm -rf /tmp/work /tmp/out && mkdir -p /tmp/work /tmp/out
python3 "$SKILL_DIR/scripts/kg_parse.py"      --input "$SKILL_DIR/examples" --out /tmp/work
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work /tmp/work
python3 "$SKILL_DIR/scripts/kg_align.py"      --work /tmp/work
cp "$SKILL_DIR/examples/graph.example.json" /tmp/work/graph.json
python3 "$SKILL_DIR/scripts/kg_query.py"      --work /tmp/work
python3 "$SKILL_DIR/scripts/kg_export.py"     --work /tmp/work --out /tmp/out
KG_OUT=/tmp/out python3 "$SKILL_DIR/scripts/kg_verify.py" --work /tmp/work \
    --case "$SKILL_DIR/examples/case.json"
python3 "$SKILL_DIR/scripts/kg_assemble.py"   --work /tmp/work --out /tmp/out \
    --case "$SKILL_DIR/examples/case.json"
```

该示例的图谱规模是 **17 节点 / 13 边 / 2 条对齐决策（1 合并 + 1 不合并）**（`examples/README.md`）。
注意：`kg_parse.py --input examples` 会把该目录当材料目录读；`graph.example.json`、`queries.example.md` 不含 `paragraphs[]`，不会被当成输入（`examples/README.md` §怎么跑）。

### 1.2 (b) 只有两篇论文 JSON、没有 `case.json`

**第一步：让材料文件被识别。** `kg_parse.py` 只按固定文件名找材料（`kg_parse.py:34-36`）：

| 语义 | 可接受的文件名 |
|---|---|
| 两篇合在一个文件 | `material.json` / `materials.json` |
| 原论文（第一篇） | `primary-material.json` / `primary_material.json` / `primary.json` |
| 新增论文（第二篇） | `secondary-material.json` / `secondary_material.json` / `secondary.json` |

任意文件名（如 `paper-a.json`）**不会被读**：解析出 0 段，`kg_parse.py` 返回 2。
所以先改名或合并：

```bash
mkdir -p /path/in /path/work /path/output
cp paper1.json /path/in/primary-material.json
cp paper2.json /path/in/secondary-material.json
```

**第二步：自己写一个最小 `case.json`（必须做，否则 K02 不过）。**
`kg_parse.py` 在 `case.json` 缺失时仍返回 0，但 `parse_summary.failures` 会记一条，`corpus.case_id` 为 `null`；
下游 `kg_verify.py` 的 K02 要求 `bool(corpus.case_id)`（`kg_verify.py:95-105`），必然 blocking；
`kg_assemble.py` 的 `contract_mapping` 也会是空的。

```bash
cat > /path/in/case.json <<'EOF'
{"case_id": "local-2papers-001",
 "coverage": {"scope": "full_text"},
 "output_contract": {"required_fields": ["graph", "queries", "alignment", "status", "coverage"]}}
EOF
```

**第三步：跑与 (a) 相同的链路**，只把路径换掉：

```bash
python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /path/in --out /path/work
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work /path/work
python3 "$SKILL_DIR/scripts/kg_align.py"      --work /path/work
# 写 /path/work/graph.json（或先 kg_build.py 出骨架）
python3 "$SKILL_DIR/scripts/kg_verify.py" --work /path/work --case /path/in/case.json
python3 "$SKILL_DIR/scripts/kg_query.py"  --work /path/work
python3 "$SKILL_DIR/scripts/kg_export.py" --work /path/work --out /path/output
KG_OUT=/path/output python3 "$SKILL_DIR/scripts/kg_verify.py" --work /path/work \
    --case /path/in/case.json
python3 "$SKILL_DIR/scripts/kg_assemble.py" --work /path/work --out /path/output \
    --case /path/in/case.json
```

**没有这些文件时的行为：**

- 没有 `corpus-manifest.json`：两篇的 `role` 由文件名决定（primary/secondary）；manifest 未给 `sha256` 时，`kg_parse.py` 用实际文件哈希填充并写 `warnings`（`kind="sha_from_file"`），`sha_ok=null`；K03 只在 `sha_ok=false` 时失败（`kg_verify.py:107-128`）。
- 没有 `task.md`：脚本不读它（`kg_parse.py` 里 `TASK_KEYS` 是未被使用的常量）。抽哪些类型、几条查询由你从题面转成 `case.json`/`graph.json`，脚本不会推断任务。
- 没有 `secondary-publisher.xml`：跳过反向交叉核对（`corpus.xml_crosscheck.checked=false`），主流程不受影响。

### 1.3 (c) 预算耗尽 / 只想先出骨架图

```bash
python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /input --out "$WORK"
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_align.py"      --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_build.py"      --work "$WORK"        # 已有 graph.json 时加 --force
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK" --propose
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_export.py"     --work "$WORK" --out "$OUT"
python3 "$SKILL_DIR/scripts/kg_verify.py"     --work "$WORK" --case "$CASE"
python3 "$SKILL_DIR/scripts/kg_assemble.py"   --work "$WORK" --out "$OUT" --case "$CASE"
```

骨架图的性质（都可以在代码里核对，不是免责声明）：

- **节点类型不完整**：骨架节点只来自 `kg_candidates.py` 的实体候选，而候选类型由 `PATTERNS` 决定；`PATTERNS` 里没有 `researcher` / `conclusion` / `finding` / `limitation` / `model` 的识别模式（`kg_candidates.py:70-119`）。因此纯骨架图不含这 5 类。
- **边可能是错的**：`kg_build.py::pick_pair` 取一句话里**先出现的两个类型合法实体**当 subject→object，谓词取该句权重最高的线索（`kg_build.py:39-58, 131-169`）；它不验证两个实体之间是否真有该关系，也不保证方向。每条边的 `confidence.reason` 写死为“由候选句机械配对生成，语义需人工复核”（`kg_build.py:166-167`）。
- **状态不是 success**：`kg_build.py` 写 `status="partial"` + `status_reason`（`kg_build.py:191-205`）。
- **K22 通常 major**：默认必抽 6 类实体（`researcher` `material` `method` `task` `metric` `conclusion`），骨架图缺 `researcher`/`conclusion`，K22 会失败（`kg_verify.py:369-381`）。`kg_assemble.py` 据此把结果压到 `partial`，并把未修的 major 写进 `uncertainties`（`kind="unresolved_major_check"`）。
- **要升到 success**：手工补 `researcher`/`conclusion` 节点（各带可回原文的 mention）、补足至少 4 种关系类型，按 1.1 重跑。
- **预算只剩最后一步**：至少跑 `kg_parse.py` + `kg_assemble.py`。`kg_assemble.py` 在 `graph.json` 缺失时会写出 `status="failed"` 的 `result.json`（写原因、不编内容），并把已解析的 `digest.md`/`candidates.md`/`parse_summary.json`/`alignment.json` 复制进输出目录（`kg_assemble.py:248-253`）。

---

## 2. 脚本逐个说明

所有脚本位于 `scripts/`，共享内核是 `kg_lib.py`。下表之后是每个脚本的详细参数与退出码。

退出码只有三种约定：`0`=成功、`1`=partial（有 major、无 blocking；**仅 `kg_verify.py`**；`kg_selftest.py` 用 `1` 表示有用例失败）、`2`=失败（输入不可解析/前置产物缺失/自校验不通过）。`kg_assemble.py` 恒返回 0（包括写出诚实的 `failed` 结果），只有未捕获异常才会非 0；`kg_jats.py` 是模块入口，异常时按 Python 默认非 0。

| 脚本 | 作用 | 主要产物 | 退出码 |
|---|---|---|---|
| `kg_parse.py` | `/input` → 段落索引（唯一锚点） | `corpus.json` `paragraphs.jsonl` `anchors.csv` `digest.md` `parse_summary.json` | 0 / 2 |
| `kg_jats.py` | JATS XML → 段落（交叉核对用） | stdout JSON（不写文件） | 0 / 非 0 |
| `kg_candidates.py` | 切句 → 候选关系句、候选实体 | `candidates.jsonl` `candidates.md` `mentions.jsonl` `entities.json` `cand_summary.json` | 0 / 2 |
| `kg_align.py` | 跨篇对齐候选与自动决策 | `alignment.json` | 0 / 2 |
| `kg_build.py` | 候选句 → 骨架图 | `graph.json`（不覆盖已有文件） | 0 / 2 |
| `kg_verify.py` | K01–K33 机械核验 | `verification.json` `verify_report.md` | 0 / 1 / 2 |
| `kg_query.py` | 拟题并执行查询 | `queries_spec.json` `queries.json` | 0 / 2 |
| `kg_export.py` | 导出 CSV/GraphML/DOT/人读件 | `nodes.csv` `edges.csv` `evidence.csv` `evidence.jsonl` `graph.graphml` `graph.dot` `queries.md` `artifacts_manifest.json` + 复制 `graph.json`/`queries.json` | 0 / 2 |
| `kg_assemble.py` | 组装 `result.json` + 人读报告 + 清单 | `result.json` `report.md` `result.md` `artifacts_manifest.json` + 复制中间件 | 0 |
| `kg_selftest.py` | 合成语料全链路自测 + 缺陷注入 | `tests/selftest_report.json`（默认） | 0 / 1 |

### 2.1 `kg_parse.py`

- 作用：把 `/input` 归一成段落索引。它是所有证据位置的唯一来源，不产出页码。
- 参数：`--input`（默认 `/input`）、`--out`（默认 `/app/work`）、`--max-digest-paras`（`digest.md` 每节展示的首/末段数，默认 3）。
- 读：`case.json`、`corpus-manifest.json`（含 `manifest.json`/`corpus.json` 等别名）、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml`；字段名按别名表匹配（`kg_parse.py:31-46`）。
- 写：`corpus.json`、`paragraphs.jsonl`、`anchors.csv`、`digest.md`、`parse_summary.json`。
- 退出码：
  - `0`：解析出 ≥1 段。**即使 `case.json` 缺失也返回 0**，但 `parse_summary.failures` 会记一条——是否可用要看 `failures`/`warnings`。
  - `2`：段落数为 0。此时仍写 `parse_summary.json` 与 `status="failed"` 的 `corpus.json`（`kg_parse.py:346-354`）。
- 边界：不读 `task.md`；`secondary-publisher.xml` 只做交叉核对，不一致只写 warning，不改正文。

### 2.2 `kg_jats.py`

- 作用：JATS XML → `{source_id, meta, paragraphs, skipped, synthetic_ids}`，供 `kg_parse.py` 交叉核对与 fixture 构建。
- 用法（无 argparse，位置参数）：`python3 scripts/kg_jats.py <xml路径> [source_id]`，默认 `source_id=P1`，打印多行 JSON。
- 读：XML 文件；不写文件。
- 退出码：成功 0；文件不存在等异常时 Python 非 0（无自定义退出码语义）。
- 边界：跳过 `ref-list`/`table-wrap`/`fig`/`supplementary-material`/`ack` 等块（`kg_jats.py:12-16`），图注不进段落；单段超过 `max_para_chars=4000` 会截断并标 `truncated=true`（`kg_jats.py:71-98`）；`<p>` 无 `id` 时按 `节id-p序号` 合成段落 id 并记入 `synthetic_ids`。

### 2.3 `kg_candidates.py`

- 作用：从段落切句，用正则找“可能有关系”的句子与实体提及。产物是原料，不是图谱。
- 参数：`--work`（默认 `/app/work`）、`--max-sent-chars`（默认 600，超长多半是解析粘连，丢弃）、`--min-sent-chars`（默认 25）。
- 读：`paragraphs.jsonl`。
- 写：`candidates.jsonl`、`candidates.md`、`mentions.jsonl`、`entities.json`、`cand_summary.json`。
- 退出码：`0` 正常；`2` 没有 `paragraphs.jsonl`（提示先跑 `kg_parse.py`）。
- 边界：线索词与实体模式都是英文正则（`CUES`/`PATTERNS`），中文论文基本抽不到候选；候选句与实体都不是结论。

### 2.4 `kg_align.py`

- 作用：跨篇实体对齐。优先用 `graph.json` 的节点，没有图时用 `entities.json` 的候选。
- 参数：`--work`、`--min-jaccard`（默认 0.62，同 type 不同 `norm_key` 的词元重合阈值，只用于产出 `needs_review`）。
- 读：`paragraphs.jsonl`、`graph.json`（可选）、`entities.json`。
- 写：`alignment.json`（`decisions` + `needs_review`，字段见 `resources/field_dictionary.json` 的 decision 部分）。
- 退出码：`0`（哪怕没有任何候选，也会写一份空 `decisions`）；`2` 没有段落。
- 边界：自动决策只覆盖机械可判的情形——同名变体、缩写展开冲突、`instance` 同名（`kg_align.py:186-220`）；其余进 `needs_review`。它不会改你的 `graph.json`。

### 2.5 `kg_build.py`

- 作用：从候选句机械搭一版骨架图（预算耗尽时的下限）。
- 参数：`--work`、`--force`（覆盖已有 `graph.json`）、`--min-mentions`（默认 2）、`--max-nodes`（默认 220）、`--max-edges`（默认 400）。
- 读：`paragraphs.jsonl`、`candidates.jsonl`、`entities.json`、`mentions.jsonl`、`corpus.json`、`alignment.json`（吸收其 auto 决策）。
- 写：`graph.json`；**已存在且未加 `--force` 时不覆盖**，打印 `{"ok": false, "reason": "graph.json already exists..."}` 但**退出码仍是 0**（`kg_build.py:72-75`）。
- 退出码：`0`（写成功或拒绝覆盖）；`2` 缺 `paragraphs.jsonl` 或 `entities.json`。
- 边界：见 §1.3；这是下限，不是最终形态。

### 2.6 `kg_verify.py`

- 作用：K01–K33 机械核验，写机器件与人读件。
- 参数：`--work`、`--case`（可选；给了才与 `case.json` 的 `case_id` 直接比对）、`--graph`（默认 `<work>/graph.json`）、`--queries`（默认 `<work>/queries.json`）。
- 读：`paragraphs.jsonl`、`corpus.json`、`graph.json`、`queries.json`、`alignment.json`、可选 `case.json`；K31/K32 还看 `KG_OUT` 或 `<work 父目录>/output`。
- 写：`verification.json`、`verify_report.md`（都落在 `--work`）。
- 退出码：`0` = pass（无 blocking、无 major）；`1` = partial（有 major、无 blocking）；`2` = fail（有 blocking）。
- 边界：只查机械项；语义正确性列在 `verify_report.md` 的“只能人工判断”一节。逐条口径见 `QA.md`。

### 2.7 `kg_query.py`

- 作用：按图拟查询 / 执行 `queries_spec.json`，把答案、子图、证据与“无法确定”一起写出来。
- 参数：`--work`、`--propose`（按图内容自动拟 3–6 条并写 spec，不执行）、`--max-queries`（默认 6）。
- 读：`graph.json`、`paragraphs.jsonl`、`queries_spec.json`（存在则执行；不存在会自动拟题并落盘）、`alignment.json`（graph 无决策时回退）。
- 写：`queries_spec.json`（拟题时）、`queries.json`（执行结果）。
- 退出码：`0`（单条模板未知/执行异常时该条记 `executed=false` + `undetermined`，整体仍 0，由 K21 抓）；`2` `graph.json` 缺失或 `nodes` 为空。
- 边界：9 个模板全在本地执行；答案只来自图与段落索引，不会引入外部知识；跨篇结果按论文分列且 `fused=false`（`kg_query.py:484-491`）。

### 2.8 `kg_export.py`

- 作用：把 `graph.json`/`queries.json` 导出成可交付表格、图文件与人读件，并回读自校验。
- 参数：`--work`、`--out`（默认 `/app/output`）、`--case`（可选，仅用于展示 `case_id`）。
- 读：`graph.json`（硬依赖）、`queries.json`（软依赖）、可选 `case.json`。
- 写：`nodes.csv`/`edges.csv`/`evidence.csv`/`evidence.jsonl`/`graph.graphml`/`graph.dot`/`queries.md`/`artifacts_manifest.json`，并原样复制 `graph.json`、`queries.json`（`--out` 与 `--work` 同目录时跳过复制）。
- 退出码：`0` = 产物写齐且回读自校验通过（**`queries.json` 缺失也算成功**，只写 warning）；`2` = `graph.json` 缺失/不可解析/结构不对（不写任何产物），或写完后自校验失败。
- 边界：CSV 表头固定（`kg_export.py:43-49`）；GraphML 手写、无第三方依赖；`artifacts_manifest.json` 不登记自身。

### 2.9 `kg_assemble.py`

- 作用：组装唯一机器入口 `result.json`、人读报告与产物清单。
- 参数：`--work`、`--out`、`--case`（可选；缺省时会在 `<work 父目录>/input/case.json` 找）。
- 读：`corpus.json`、`graph.json`、`queries.json`、`verification.json`、`parse_summary.json`、`cand_summary.json`、`alignment.json`、`case.json`。
- 写：`result.json`、`report.md`、`result.md`、`artifacts_manifest.json`（重写，登记 `--out` 下除自身外的所有文件 + sha256），并把 `graph.json`/`queries.json`/`verification.json`/`verify_report.md`/`candidates.md`/`digest.md`/`parse_summary.json`/`alignment.json` 复制进 `--out`。
- 退出码：`0`——**包括写出诚实的 `failed` 结果**；只有未捕获异常才会非 0。
- 边界：`status` 只能被核验压低，不能抬高；`output_contract` 的每个键都在 `contract_mapping` 里有交代（满足写 `satisfied=true` + `produced_by`，不满足写 `satisfied=false` + `note`，见 `kg_assemble.py:133-184`）。

### 2.10 `kg_selftest.py`

- 作用：内置**合成**语料的全链路自测 + 缺陷注入 + 健壮性用例；不读 `examples/`、不联网。
- 参数：`--out`（临时目录；默认系统 temp，配合 `--keep` 保留）、`--report`（默认 `<包根>/tests/selftest_report.json`）、`--keep`。
- 读写：自建输入/工作/输出目录，写一份 `litkg/selftest/v1` 报告（`total`/`passed`/`failed`/`cases[]`）。
- 退出码：`0` = 全部用例通过；`1` = 有失败。
- 边界：合成语料（虚构作者/数值），不是案例成绩。

---

## 3. 常见操作

以下示例数据取自 `../../fixture/output/graph.json`（两篇真实 OA 论文上的本地运行产物，case_id `kg-fixture-2026-nlrp3`），字段结构可直接照抄，**换掉段落 id 与原文**。

### 3.1 补一个节点

1. 在 `$WORK/graph.json` 的 `nodes[]` 末尾追加一个对象；
2. `node_id` 取当前最大编号 + 1（不要重排，见下）；
3. `norm_key` 按 `kg_lib.norm_key` 规则：NFKC → 小写 → 只保留 `[a-z0-9]` → 连字符连接；希腊字母 `α/β/γ/δ/κ/μ` 先转 `alpha/beta/gamma/delta/kappa/micro`（`kg_lib.py:180-189`）；
4. `mentions` 至少一条，`quote` 必须从 `paragraphs.jsonl` 对应段落里**连续复制**；
5. `papers` 由 `mentions` 推导，不要写超出。

```json
{
  "type": "material",
  "name": "NLRP3",
  "norm_key": "nlrp3",
  "level": "type",
  "aliases": [],
  "mentions": [
    {
      "source_id": "P1",
      "paragraph_id": "P4",
      "quote": "The NOD-like receptor family pyrin domain containing 3 (NLRP3) inflammasome is a multiprotein complex that regulates innate immune signaling (Lamkanfi and Dixit, 2014).",
      "support": "direct",
      "strength": "direct",
      "covers": ["subject", "predicate", "object"],
      "surface": "NLRP3"
    }
  ],
  "papers": ["P1"],
  "attrs": {},
  "status": "asserted",
  "node_id": "N026"
}
```

- 这是**摘自 `../../fixture/output/graph.json` 的真实节点 N012**（此处为演示追加，`node_id` 改成 N026）。它会经过 K04（段落存在）、K05（连续子串）、K07（有 mention）、K09（类型合法）、K27（名字在证据里）检查。
- **不要重排 `node_id`**：`queries.json` 的 `nodes`/`edges` 引用的是 id，重排后 K21 会失败。新增就追加；真需要重排，就重跑 `kg_query.py`。
- 若名字带 `ATCC`/`RRID`/`CVCL`/`DSMZ`/`lot`/`batch`/`passage`/`P12` 这类标记，`kg_align.py` 会把它视为 `instance`（`kg_align.py:40-47`）；`instance` 跨篇出现时 K20 要求有 merge 决策；若实际不是同一实例，按 `LIMITS.md` §4 处理（给实例名加可区分的后缀并写 `keep_separate`，或合并为一个节点并在 `uncertainties` 说明不可等同）。

### 3.2 补一条边

1. 在 `$WORK/graph.json` 的 `edges[]` 追加；
2. `edge_id` 取最大编号 + 1；
3. `subject_id`/`object_id` 必须是已存在的 `node_id`（K11）；
4. `predicate` ∈ 18 个受控谓词，方向恒为 subject → object（K10/K12，见 `resources/relation_vocabulary.json`）；
5. `evidence` 至少一条，且**只能来自一篇论文**（K18）。

```json
{
  "subject_id": "N014",
  "predicate": "uses_material",
  "object_id": "N007",
  "polarity": "affirm",
  "modality": "asserted",
  "qualifiers": {"scope": null, "conditions": null, "comparator": null,
                 "dataset": null, "units": null, "other": null},
  "evidence": [
    {
      "source_id": "P1",
      "paragraph_id": "P24",
      "quote": "23538) and screened them for compounds capable of decreasing IL-1β secretion in BMDMs (Shippy and Ulland, 2025; Shippy et al., 2026).",
      "support": "direct",
      "strength": "direct",
      "covers": ["subject", "predicate", "object"]
    }
  ],
  "papers": ["P1"],
  "status": "asserted",
  "confidence": {"level": "high", "basis": "direct_quote", "reason": "原文直接陈述"},
  "edge_id": "E021"
}
```

- 这是**摘自 `../../fixture/output/graph.json` 的真实边 E013**（改为演示追加）。
- 两篇都写了同一件事 → **两条边 + 一个对齐决策**，不是一条边引用两篇证据（K18）。
- `qualifiers.scope`/`conditions`（长度 ≥8）必须能在证据 quote 里找到（K16）；`comparator`/`dataset`（长度 >3）必须在证据里找到（K17）。
- quote 含 `not/never/failed to` 时：否定是断言内容 → `polarity="negate"`；只是附带否定 → quote 只取肯定半句，否定写进 `qualifiers.other`（K15 只检查 `evidence[0]`）。
- quote 含 `may/suggest/appear/likely` 等 → `modality="hedged"`，不要升级成 `asserted`（K15）。

### 3.3 改对齐决策

- 决策写在 `$WORK/graph.json` 的 `alignment.decisions[]`；`alignment.json` 只是候选/自动结果。`kg_verify.py` 优先读 graph 里的决策，graph 没有时才回退到 `alignment.json`（`kg_verify.py:279-283`）。
- `action` ∈ `merge` / `keep_separate`；`basis` 必须取自 `kg_lib.ALIGN_BASIS` 的 17 个值；每条决策至少一条可回原文的 `evidence`；`merge` 要求两侧来源不同（各至少一条证据，K19）。

```json
{
  "action": "keep_separate",
  "level": "instance",
  "left":  {"source_id": "P1", "node_id": "N008", "name": "C57BL/6J mice"},
  "right": {"source_id": "P2", "node_id": "N006", "name": "BALB/c mice"},
  "basis": ["different_strain", "different_organism"],
  "evidence": [
    {"source_id": "P1", "paragraph_id": "P6",
     "quote": "C57BL/6 J (Cat. No. 000664), Casp1−/− (Cat. No. 016621) (Kuida et al.",
     "support": "direct", "strength": "direct", "covers": ["subject"]},
    {"source_id": "P2", "paragraph_id": "Par8",
     "quote": "Male BALB/c mice (6–8 weeks; SPF) were acclimatized under a 12 h light/dark cycle (22–24 °C; 40–60% humidity) with food and water ad libitum.",
     "support": "direct", "strength": "direct", "covers": ["subject"]}
  ],
  "reason": "P1 用 C57BL/6J（另有 Casp1−/−、Nlrp3−/− 品系），P2 用 BALB/c；品系、免疫背景与造模方式都不同",
  "risk": "若合并，会把两种遗传背景的小鼠实验当同一体系",
  "merged_into": null,
  "status": "asserted",
  "decision_id": "A002"
}
```

- 这是**摘自 `../../fixture/output/graph.json` 的真实决策 A002**。
- 写成 `merge` 时 `merged_into` 填目标 `node_id`，且两侧来源必须不同（K19）。
- 注意 **K08**：同 `type` 同 `norm_key` 的两个节点不能共存。若你判两条同名记录“不该合并”：图里只能保留一个节点（K08），此时不要写 `keep_separate`（会与节点状态自相矛盾）；要拆成两个节点，就给实例名加上批次/目录号后缀让 `norm_key` 不同，再写 `keep_separate` 与 `different_level`/`different_condition` 等依据。这个张力见 `LIMITS.md` §4。
- 改完决策后按 `verify → query → export → verify → assemble` 重跑（决策会影响查询答案与 `alignment_report`）。

### 3.4 加一条自定义查询 spec

- 文件：`$WORK/queries_spec.json`。格式：

```json
{"schema": "litkg/queries_spec/v1",
 "queries": [
  {"query_id": "Q1", "kind": "template", "template": "shared_concept",
   "question": "「NLRP3」在两篇论文里是否指同一对象？各自的原文与关系是什么？",
   "params": {"term": "NLRP3"}},
  {"query_id": "Q2", "kind": "template", "template": "metric_split",
   "question": "「viability」在两篇里各自报告成什么？能否合并？",
   "params": {"term": "viability"}},
  {"query_id": "Q3", "kind": "template", "template": "neighbors",
   "question": "NLRP3 节点两跳邻域里有什么？",
   "params": {"start_node": "N012", "hops": 2}},
  {"query_id": "Q4", "kind": "template", "template": "keyword",
   "question": "两篇里同时出现 ponatinib 与 NLRP3 的段落？",
   "params": {"terms": ["ponatinib", "NLRP3"]}},
  {"query_id": "Q5", "kind": "template", "template": "limitations",
   "question": "两篇各自报告了哪些局限？",
   "params": {}}
 ]}
```

- 9 个模板与参数（`kg_query.py:346-356`，明细见 `resources/query_templates.json`）：

| template | params | 用途 |
|---|---|---|
| `shared_concept` | `term`（必填）、`types`（可选，限定实体类型列表） | 同一概念在两篇各自怎么写、有哪些关系、有没有对齐决策 |
| `compare_shared_task` | `{}` | 两篇有没有在同一任务/数据集上的直接比较 |
| `method_provenance` | `term`（必填）、`types`（可选） | 某方法的证据链，按论文分列 |
| `metric_split` | `term`（必填） | 某指标在两篇各报告成什么，`fused=false` |
| `contradictions` | `{}` | 方向相反/相互否定的结论 |
| `limitations` | `{}` | 局限节点及其 `has_limitation` 边 |
| `neighbors` | `start_node` 或 `term`（至少一个）、`hops`（默认 1） | N 跳邻域子图 |
| `keyword` | `terms`（列表）或 `term` | 在段落原文里按关键词检索并映射回节点/边 |
| `alignment_report` | `{}` | 哪些合并、哪些明确不合并、依据是什么 |

- 执行：`python3 scripts/kg_query.py --work "$WORK"`（spec 缺失时会自动拟题并落盘，见 `kg_query.py:433-438`）。之后按 `verify → export → assemble` 重跑。
- 不要直接改 `queries.json`：下一次 `kg_query.py` 会覆盖它。改 spec。
- 查询必须满足 K21（≥3 条、`executed=true`、`answer` 非空、`nodes`/`edges` 真实存在、每条的 `evidence` 非空）与 K29（至少一条 `undetermined` 非空）。

### 3.5 产物在哪

| 目录 | 文件 | 由谁写 |
|---|---|---|
| `$WORK` | `corpus.json` `paragraphs.jsonl` `anchors.csv` `digest.md` `parse_summary.json` | `kg_parse.py` |
| `$WORK` | `candidates.jsonl` `candidates.md` `mentions.jsonl` `entities.json` `cand_summary.json` | `kg_candidates.py` |
| `$WORK` | `alignment.json` | `kg_align.py` |
| `$WORK` | `graph.json` | **你**（或 `kg_build.py` 的骨架） |
| `$WORK` | `queries_spec.json` `queries.json` | `kg_query.py` |
| `$WORK` | `verification.json` `verify_report.md` | `kg_verify.py` |
| `$OUT` | `nodes.csv` `edges.csv` `evidence.csv` `evidence.jsonl` `graph.graphml` `graph.dot` `queries.md` `artifacts_manifest.json`（+ 复制 `graph.json` `queries.json`） | `kg_export.py` |
| `$OUT` | `result.json` `report.md` `result.md` `artifacts_manifest.json`（重写）、`verification.json` `verify_report.md` `candidates.md` `digest.md` `parse_summary.json` `alignment.json`（复制） | `kg_assemble.py` |

- 最终交付以 `$OUT/result.json` 为准；`artifacts_manifest.json` 最后被 `kg_assemble.py` 重写，登记 `--out` 下除自身外的所有文件及 `bytes`/`sha256`，可用来核对“目录文件数 = 登记数 + 1”（assemble 重写后成立）。
- 在真实材料 fixture 上，输出目录有 19 个文件，`artifacts_manifest.json` 的 `files` 为 18 条（`../../fixture/output/`）。

---

## 4. 5 分钟上手清单

1. 读 `/input/case.json`：`case_id`、`output_contract`、`coverage.scope`。
2. 读 `/input/task.md`：要抽哪些实体/关系、要回答什么。
3. `kg_parse.py`（期望 rc=0；若 rc=2 看 `parse_summary.failures`）。
4. 读 `$WORK/digest.md`（结构地图，别通读全文），再读 `$WORK/candidates.md`。
5. `kg_align.py`，看 `alignment.json` 的 `merge_count` / `keep_separate_count` / `needs_review_count`。
6. 写 `graph.json` 第一版（5–8 个节点、3–5 条边即可），**立刻** `kg_verify.py`。
7. 按 `verify_report.md` 的 blocking → major 修图，每轮重跑 `kg_verify.py`。
8. `kg_query.py --propose`（或自己写 spec）→ `kg_query.py`，确认至少一条 `undetermined`（K29）。
9. `kg_export.py`。
10. 最终 `kg_verify.py --case`，期望 blocking=0。
11. `kg_assemble.py`，打开 `result.json` 核对 `case_id`/`status`/`contract_mapping`/`artifacts`。
12. 时间不够就用 `status="partial"` + `status_reason` 写清未补全的层；不要写 success（K23 会抓 blocking，但 major 仍要你自觉）。

---

## 5. 真实材料验证记录（本地 fixture，不是平台案例成绩）

以下数字全部来自 `../../fixture/` 下的实跑产物，不是平台评分：

**语料**（`../../fixture/REPORT.md` §1、§6）

- P1：`PMC13629504` · `10.1016/j.imbio.2026.153241` · Immunobiology 2026 · CC BY-NC-ND 4.0 · **31 段**。
- P2：`PMC13739966` · `10.1007/s13577-026-01456-3` · Human Cell 2026 · CC BY 4.0 · **35 段**。
- manifest 的 sha256 与实际文件复算一致（`REPORT.md` §3）；`secondary-publisher.xml` 与 material 的段落 id 精确命中 **35/35**、文本一致（`REPORT.md` §7；`../../fixture/output/report.md` 第 16 行）。

**候选规模**（`../../fixture/output/candidates.md` 规模表、`report.md` 第 125 行）

- P1：31 段 / 217 句 / 176 候选句 / 310 提及；P2：35 段 / 179 句 / 135 候选句 / 332 提及。
- 实体候选 88 个，其中跨篇同形候选 16 个（最高频：NLRP3 84 次、IL-1β 63 次）。

**对齐**（`../../fixture/output/alignment.json`、`graph.json`、`report.md` §3）

- `alignment.json` 的自动决策：`pairs_examined=59`、`merge_count=7`、`keep_separate_count=0`、`needs_review_count=0`。
- 最终 `graph.json` 的 `alignment.decisions`：**10 条 = 7 合并 + 3 明确不合并**；3 条 `keep_separate`（A002 C57BL/6J vs BALB/c；A003 NLRP3 inflammasome vs NLRP3；A001 BMDM vs HNEpC）是人工裁定后写入 graph 的，不在 `alignment.json` 里——这就是“自动决策不是结论”的实例。

**图谱与核验**（`../../fixture/output/verify_report.md`、`report.md`、`result.json`）

- **25 个节点 / 20 条边 / 6 条查询**；节点类型：material 10、method 4、metric 4、conclusion 2、finding 2、limitation 1、researcher 1、task 1；各篇覆盖节点：P1 17、P2 15。
- 关系类型 9 种：`associated_with` `causes` `has_limitation` `measures` `part_of` `reports_value` `supports` `uses_material` `uses_method`。
- 机械核验：**33/33 通过，`mechanical_overall=1.0`，`overall_kind=mechanical_ratio`**，blocking=0、major=0、minor=0（`verification.json`）。
- 查询：`executed_count=6`；Q5（`metric_split`）`fused=false`；Q3/Q5/Q6 各带 1 条 `undetermined`；`result.json` 里 3 条 `uncertainties` 全部是 `query_undetermined`。
- `result.json`：`case_id=kg-fixture-2026-nlrp3`、`status=success`、`contract_mapping` **11 个键全部 satisfied**、`artifacts` 18 条；`coverage` 记录有证据落地的章节 16 个、未覆盖 19 个。
- `../../fixture/output/verify_report.md` 与 `verification.json` 是同一份当前快照（33/33、`mechanical_overall=1.0`）；`README.md` 的“本地验证”一节也写 33/33。若在 assemble 之前单独重跑核验，会看到 K32（`report.md` 未生成）的 minor——minor 不影响 `status`，但会让 `checks_passed` 少 1。

---

## 6. 常见坑

1. **K31/K32 找错目录**：`kg_verify.py` 默认看 `<WORK 的父目录>/output`（`kg_verify.py:486-494`）。`/app/work`、`/app/output` 恰好符合；自定义目录时把输出目录命名为 `output`，或 `KG_OUT=/path/output python3 scripts/kg_verify.py ...`。
2. **改了图没重验**：`kg_assemble.py` 会把 `status` 压到 `partial` 并写 `verification_stale`；重跑 `kg_verify.py` 再 assemble。
3. **`kg_build.py` 不覆盖已有图**：它返回 0 但打印 `"ok": false`；要覆盖加 `--force`。
4. **`kg_parse.py` 返回 0 不代表输入完整**：看 `parse_summary.failures`（如 `case.json` 缺失、`sha256_mismatch`）与 `warnings`（如 `xml_crosscheck`、`paragraph_count_mismatch`）。
5. **手改 `queries.json` 会被覆盖**：改 `queries_spec.json`。
6. **`kg_assemble.py` 返回 0 不代表 success**：看 `result.json.status`。
7. **`kg_export.py` 拒绝写半成品**：`graph.json` 缺失/不可解析时返回 2 且不写任何产物。
8. **`kg_selftest.py` 默认写包内 `tests/`**：只读环境或不想改包时用 `--report /tmp/selftest_report.json`。
