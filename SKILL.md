---
name: lit-knowledge-graph
description: "把一两篇真实论文的正文抽成**带证据的文献知识图谱**：实体（研究者/材料/方法/任务/指标/结论…）与受控关系（18 个谓词、方向固定、条件跟着走）逐条绑定到组织方的 JATS 段落 id 与连续原文，跨篇做实体对齐并**明确记录哪些该合、哪些绝不能合**，最后在图谱上真跑 ≥3 个查询（含『无法确定』的回答），按 case.json 的 output_contract 组装 result.json 与节点/边/证据表、GraphML、DOT、人读报告。脚本机械核验 K01–K33：段落 id 存在、quote 是该段连续子串、数字保真、否定/情态/条件未丢、相关未冒充因果、普通边不被两篇证据污染、对齐决策两侧都有原文。Trigger on: 文献知识图谱, 知识图谱构建, 实体关系抽取, 实体对齐, 跨篇对齐, 证据绑定, 文献图谱, literature knowledge graph, entity relation extraction, entity alignment, evidence binding, provenance, GraphML, graph query, 图谱查询, 两篇论文对比, JATS 段落, 阅读15."
---

# lit-knowledge-graph — 把论文变成"每条节点和边都能回原文"的图谱

四个失败模式决定了这个 Skill 的形状：

1. **抽得不准**：实体是模型凭常识补全的概念（"深度学习"、"患者"），不是论文里真实出现的科研对象；
   名字在原文里根本找不到。
2. **连得不对**：把共现当关系、把综述转述当作者发现、把相关写成因果、方向写反、条件留在父句。
3. **对不齐**：两篇里同一个东西两个节点（重复），或者同名不同指被强行合并（错误合并）；
   同形 `CRISPR-Cas9` / `CRISPR/Cas9` 该合，而同名不同株 `C57BL/6J` / `C57BL/6N` 绝不能合。
4. **查不到、回不去**：图谱只是画出来好看，问不出真问题；或者答了却指不回原文哪一段。

本 Skill 的产出不是"实体列表"，是 **节点表 + 边表 + 证据表 + 对齐决策表 + 查询记录**：
每个节点都能回到论文的具体段落，每条边都有最小充分的连续原文，每条对齐决策都写清依据与风险。

> **位置口径（题面硬约束）**：位置是组织方 **JATS 段落 id**，**不是 PDF 页码**。
> 本数据包没有 PDF 页码，任何产物都不出现页码，也不得把自建页面序号称作"原 PDF 页"。

---

## 0. 先读边界，再动手（不要先建节点）

输入在 `/input`，工作区 `/app/work`，产物写 `/app/output`。读的顺序：

| 顺序 | 读什么 | 得到什么 |
|---|---|---|
| 1 | `/input/case.json` | `case_id`（逐字进结果）、`output_contract` 要哪些键、`coverage.scope` |
| 2 | `/input/task.md` | 本题到底要抽哪些实体/关系、要回答什么；任务说抽什么就抽什么 |
| 3 | `$WORK/digest.md` | 结构地图：每篇的 DOI/许可/段数、章节表、各章首末段（**先读这个，别通读全文**） |
| 4 | `$WORK/candidates.md` | 候选关系句（`CAND0001…`）与候选实体，已经带段落 id 与数字 |
| 5 | `$WORK/paragraphs.jsonl` | 需要上下文时按 `paragraph_id` 精确补读那一段 |
| 6 | `$WORK/alignment.json` | 跨篇对齐的自动决策与 `needs_review` |

```bash
SKILL_DIR=/skills/weekly-skill
WORK=/app/work; OUT=/app/output
mkdir -p "$WORK" "$OUT"

python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /input --out "$WORK"   # ① 段落索引（唯一锚点来源）
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"                 # ② 候选句 + 候选实体
python3 "$SKILL_DIR/scripts/kg_align.py"      --work "$WORK"                 # ③ 跨篇对齐候选 + 依据
```

**不许做的事**：不从文件名/领域标签猜论文内容；不凭记忆补原文没有的结论；
解析失败时也要落盘一份说明失败原因的结果，而不是继续编图谱；
**不把两篇论文的条件、样本、数值合成一个结论**。

---

## 1. 一层：抽得准（实体）

### 1.1 只认原文出现的科研对象

一个节点成立的条件：**它的 `name` 能在自己某条 `mention.quote` 里找到**（K27）。
找不到就不是节点，是模型想象。

受控 12 类（详见 `resources/entity_types.json`），默认必抽 6 类：
`researcher` `material` `method` `task` `metric` `conclusion`；
按需加 `dataset` `finding` `limitation` `model` `organism` `condition`。

### 1.2 level：类型 vs 实例（这是"对得齐"的分水岭）

| level | 含义 | 跨篇能不能共用一个节点 |
|---|---|---|
| `type` | 类型级概念（CRISPR-Cas9 这个方法族、HeLa 这个细胞系参照） | 可以共享 |
| `instance` | 具体实例（某批次细胞、某品系、某传代、某模型检查点、某数据切片） | **默认不合并** |

名字里出现 `ATCC` / `RRID` / `CVCL` / `lot` / `batch` / `passage` / `P12` 这类标记时，
`kg_align.py`（判候选时）与 `kg_build.py`（建节点时）会按此升为 `instance`；**你自己写进 `graph.json` 的节点脚本不会改写**——`level` 要自己写对，否则 K20 抓不到误合。

### 1.3 作者自述 ≠ 他人转述

"**We** used / **our** results" → 证据强度 `direct`；
"**Kim et al.** reported / previous studies showed" → `indirect`。
`indirect` 的边 `confidence.level` **建议**不要写成 `high`。注意：这一条**没有机械核验码**（`kg_verify.py` 不检查 `confidence`），靠人工判断。

### 1.4 不要抽出这些

- 纯泛指：`cells`、`protein`、`sample`、`data`（不加限定没有区分度；跨篇同形时可以留，但要标 `type`）。
- 价值判断："该方法很重要" 不是科研对象。
- 只有形容词没有指称："显著提升"。
- 把一句话切成"主语一个节点、宾语一个节点"来凑数量。

---

## 2. 二层：连得对（关系）

### 2.1 方向恒为 subject → object

18 个谓词与允许的主客体类型见 `resources/relation_vocabulary.json`（唯一真源 `kg_lib.RELATIONS`）。
"基线不如本方法"→ 交换主客体后用 `outperforms`，或 `subject=基线` 用 `underperforms`。
**不许**用同一个谓词反向叙述。

### 2.2 相关不许写成因果

原文 `correlated with` / `associated with` → 只能是 `correlates_with` / `associated_with`。
要写 `causes` / `increases` / `decreases`，必须原文明确给出因果或方向主张。
原文若同时否认因果（"...does not establish that X causes Y"），把否认也做成一条边：
`causes` + `polarity="negate"`。

### 2.3 条件跟着边走，不留在父句

「在留出测试集上，A 比 B 高 1.3 个点，但在缺陷簇多于 3 个时增益降到 0.2」是**两条边**，
**各自带** `qualifiers`：

- E1：`outperforms`，`qualifiers.scope="held-out test set"`，`comparator="B"`
- E2：`decreases`，`qualifiers.conditions="缺陷簇多于 3 个"`

`qualifiers` 里写的每个字符串都必须能在该边的证据里找到（K16）——
不能自己概括成"在测试集上"。

### 2.4 否定与情态不进谓词

`polarity` ∈ `affirm|negate|unknown`；`modality` ∈ `asserted|hedged|hypothesis`。

- 证据含 `not/never/did not/failed to`：否定是断言内容 → `polarity=negate`；
  只是附带否定 → quote 只取肯定半句，否定写进 `qualifiers.other`。
- 证据含 `may/suggest/appear/likely` → `modality=hedged`，**不许升级**成 `asserted`。
- 原文没提 → `polarity=unknown`，**不是** `negate`。

### 2.5 跨篇：一条普通边只能有一篇论文的证据

这是本题红线（K18）。两篇都写了同一件事 → 两条边 + 一个对齐决策，**不是**一条边引用两篇证据。
唯一允许跨篇证据的普通谓词：`contradicts`；以及已经判过 `merge` 之后的 `same_as`。

---

## 3. 三层：对得齐（跨篇实体对齐）

### 3.1 先看机器给了什么

`kg_align.py` 产出 `alignment.json`：

- `decisions`：**机械可判**的自动决策（同名变体 / 缩写冲突 / instance 级）；
- `needs_review`：**必须由你逐条裁定**的候选。

自动决策不是结论，你要么接受、要么覆盖，并把最终决策写进 `graph.json` 的 `alignment.decisions`。

### 3.2 可以合并的依据（`basis`）

`exact_string` `case_only` `hyphenation` `plural` `greek_variant` `abbreviation`
`same_definition` `same_identifier` `synonym`

判 `merge` 的硬条件：**两侧各有可回原文的证据**（K19），并写 `risk`（合错了会怎样）。

### 3.3 绝不能合并的情形（必须给 `keep_separate` + 依据）

| 情形 | basis | 例子 |
|---|---|---|
| 同缩写不同全称 | `different_referent` | 两篇的 "AC" 一边是 *adenylate cyclase*、一边是 *astrocyte* |
| 同属不同种 / 同种不同品系 | `different_organism` `different_strain` | C57BL/6J vs C57BL/6N；Mus musculus vs Rattus norvegicus |
| 具体实例 | `different_level` | 各自实验室的 HeLa 批次；各自的模型检查点 |
| 同名不同条件 | `different_condition` | "10 mg/kg, 24 h" vs "1 mg/kg, 7 d" |
| 同名不同数据集 | `different_dataset` | 两篇各自的 "public cohort" |
| 同名不同实现 | `different_referent` | 各自的 "in-house pipeline" |
| 写法有歧义且证据不足 | `ambiguous_surface` `insufficient_evidence` | 无法判定就**别合**，写进 `uncertainties` |

> **题面原话**：相同通用方法/材料术语**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件。
> 同篇的多种文件格式（JSON + Markdown + XML）**不算**跨篇证据。

### 3.4 合并之后不要做的事

合并是**节点层**的动作。合并之后**仍然**：各自的数值各在各的边上，`queries` 里按论文分列，
`fused=false`。合并节点 ≠ 合并结论。

---

## 4. 四层：证据（每条都必须回得去）

摘要（完整规则见 `resources/evidence_spec.md`）：

1. `quote` 必须是 `(source_id, paragraph_id)` 那一段的**逐字连续子串**（只允许空白归一）。K05 会逐字比对。
2. **最小充分**：删掉任一要素就无法判真假；通常要覆盖 主体 + 关系措辞 + 客体 + 数值/条件/比较对象。
3. 覆盖不全 → **加第二条独立证据**，用 `covers` 说明它补了什么；**不许拼接**。
4. 两条还不够 → `status="uncertain"` + `uncertainties` 写清缺什么。**不许用常识补**。
5. 图注没写的图趋势、补充材料、图像像素里的数值 —— 都不是证据（本包也不提供）。

写 `graph.json` 时**直接从 `candidates.jsonl` 的 `sentence` 或 `paragraphs.jsonl` 的段文本复制**，
不要手打、不要翻译、不要润色。

---

## 5. 五层：查得到、回得去（查询）

```bash
python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK" --propose   # 按图内容自动拟 3~6 条（图越空条数越少，`--max-queries` 默认 6）
python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK"             # 真跑，落 queries.json
```

或者自己写 `$WORK/queries_spec.json`：

```json
{"queries": [
  {"question": "「TP53」在两篇里是否指同一对象？各自支撑它的原文是什么？",
   "template": "shared_concept", "params": {"term": "TP53"}},
  {"question": "两篇是否存在同一任务上的直接比较？",
   "template": "compare_shared_task", "params": {}},
  {"question": "「viability」在两篇里各自报告成什么？能否合并成一个结论？",
   "template": "metric_split", "params": {"term": "viability"}}
]}
```

可用模板见 `resources/query_templates.json`（9 个：`shared_concept` `compare_shared_task`
`method_provenance` `metric_split` `contradictions` `limitations` `neighbors` `keyword` `alignment_report`）。

查询的三条要求：

1. **≥3 条，`executed=true`，`answer` 非空**（K21）。
2. 每条带 `evidence`，且能回原文。
3. **至少一条要有非空的 `undetermined`** —— "无法确定"必须显式回答，不能沉默（K29）。
   跨篇数值一律 `fused=false`，按论文分列。

---

## 6. 落盘顺序（900 秒的关键）

```bash
# ③ 先写一版能跑的 graph.json（哪怕只有 5~8 个节点、3~5 条边），立刻落盘
python3 "$SKILL_DIR/scripts/kg_verify.py" --work "$WORK"        # 0=pass / 1=partial / 2=fail
# ④ 读 $WORK/verify_report.md，按 blocking → major 顺序修，改完重跑 ③
python3 "$SKILL_DIR/scripts/kg_query.py"   --work "$WORK" --propose
python3 "$SKILL_DIR/scripts/kg_query.py"   --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_export.py"   --work "$WORK" --out "$OUT"
python3 "$SKILL_DIR/scripts/kg_verify.py"   --work "$WORK"       # ⑤ 最终核验（此时才能看到导出件）
python3 "$SKILL_DIR/scripts/kg_assemble.py" --work "$WORK" --out "$OUT" --case /input/case.json
```

**顺序纪律**：`kg_verify.py` 必须在 `kg_assemble.py` **之前**跑最后一次。
`kg_assemble.py` 会比对两个文件的 mtime：`verification.json` 比 `graph.json` 旧（或缺失）时，
它会把 `status` 压到 `partial` 并写一条 `verification_stale` 到 `uncertainties`——
这是防止"改了图没重验"的机械保险，不是建议。


- **先落盘 partial，再迭代**。落盘的 partial 比没落盘的完整更有用。
- 时间不够时优先修 **blocking**（K01–K05、K07–K11、K14、K18、K19、K21、K23、K24、K26）；
  major 修不完就写 `status="partial"` + `status_reason`，**不要把没修的写成 success**。
- 预算耗尽时可以用 `kg_build.py` 出一条**骨架图**（每一条都有原文证据），
  然后在 `status_reason` 里写明"骨架图，finding/conclusion 层未补全"。

产物：

| 位置 | 文件 | 用途 |
|---|---|---|
| `/app/work` | `paragraphs.jsonl` `corpus.json` `anchors.csv` `digest.md` `parse_summary.json` | 段落索引（锚点唯一来源） |
| `/app/work` | `candidates.jsonl` `candidates.md` `mentions.jsonl` `entities.json` | 候选句 / 候选实体 |
| `/app/work` | `alignment.json` | 对齐候选 + 自动决策 + needs_review |
| `/app/work` | `graph.json` | **你写的主文件** |
| `/app/work` | `queries_spec.json` `queries.json` | 查询 spec 与执行结果 |
| `/app/work` | `verification.json` `verify_report.md` | 机器 / 人读核验件 |
| `/app/output` | `result.json` | 唯一机器入口（含 `case_id` 与合同字段） |
| `/app/output` | `graph.json` `queries.json` `nodes.csv` `edges.csv` `evidence.csv` | 可解析的图与表 |
| `/app/output` | `graph.graphml` `graph.dot` `queries.md` | 可被 Gephi/NetworkX/Graphviz 打开；人读查询 |
| `/app/output` | `report.md` `result.md` `verification.json` `verify_report.md` `artifacts_manifest.json` | 人读报告 + 产物清单（含 sha256） |

---

## 7. 核验：机器先挑错

`kg_verify.py` 给出 K01–K33（blocking / major / minor）。**blocking 必须清零，否则不要交付 success**：

| 编号 | 查什么 | 级别 |
|---|---|---|
| K01 | 输入可解析（段落非空、graph.json 有 nodes） | blocking |
| K02 | `case_id` 与 `case.json` 一致 | blocking |
| K03 | `source_id` 在 manifest 内、material 哈希一致 | blocking |
| K04 | `paragraph_id` 真实存在 | blocking |
| K05 | `quote` 是那一段（`source_id` + `paragraph_id`）的**连续子串** | blocking |
| K06 | quote 长度（<20 字符判过短） | major |
| K07 | 每个节点至少一条 mention | blocking |
| K08 | 同 type 下 `norm_key` 唯一（否则必须先对齐再合并） | blocking |
| K09 | 实体类型在受控表内 | blocking |
| K10 | 谓词在 18 个受控关系内 | blocking |
| K11 | 边端点存在 | blocking |
| K12 | 方向与主客体类型合法 | major |
| K13 | 无自环 | major |
| K14 | 重复三元组有 `dup_of` | blocking |
| K15 | 否定未丢、情态未升级 | major |
| K16 | `qualifiers` 的条件能在证据里找到 | major |
| K17 | 名称/限定里的数字在证据里能找到 | major |
| K18 | **普通边不得引用两篇论文的证据** | blocking |
| K19 | 对齐决策有 action/basis/两侧可回溯证据 | blocking |
| K20 | instance 级不跨篇误合 | major |
| K21 | ≥3 条 executed 查询、答案非空、引用真实 id | blocking |
| K22 | 覆盖任务要求的实体/关系类型 | major |
| K23 | `status` 诚实（success 不得空图、不得带 blocking） | blocking |
| K24 | 可稳定序列化/解析 | blocking |
| K25 | `conflicts` 与涉事边/节点 `status=conflicted` 一致 | major |
| K26 | 不引用不存在的段落 id | blocking |
| K27 | 节点名出现在它自己的 evidence 里 | major |
| K28 | `papers` 不超出 mentions 覆盖范围 | major |
| K29 | 至少一条查询给出"无法确定" | major |
| K30 | id 分配确定性（重跑不漂移） | major |
| K31–K33 | 导出件齐全 / 报告存在 / 跨篇别名有决策 | minor |

人读件是 `verify_report.md`，机器件是 `verification.json`。
`verification.json` 的 `mechanical_overall` 是**机械核验通过率**（`overall_kind=mechanical_ratio`），
**不是**图谱语义正确性的概率。

---

## 8. 异常：如实报告，不猜内容

| 情况 | 脚本给出 | 你该做什么 |
|---|---|---|
| 段落解析为 0 | `parse_summary.failures`（`paragraphs`） | `status="failed"` 写原因；检查 material 字段名（别名表见 `kg_lib`），**不写节点** |
| material 哈希与 manifest 不符 | `corpus.papers[].sha_ok=false` + K03 | 以实际文件为准，写进 `uncertainties`，不静默改数 |
| `secondary-publisher.xml` 与 material 有段落差异 | `corpus.xml_crosscheck.verdict=partial` | 写进 `uncertainties` / `conflicts`，**不擅自改正文** |
| 两篇主题无交集 | `compare_shared_task` 返回"没有共同任务" | 这是**正确结果**，照实写，不要硬造联系 |
| 实体同名无法判定 | `alignment.needs_review` | 判 `keep_separate` + `insufficient_evidence`，写进 `uncertainties` |
| 查询无结果 | `queries[].undetermined` 非空 | 说清缺什么、为什么、怎么补，**不要编答案** |
| 材料内部矛盾 | `conflicts[]` + 涉事项 `status="conflicted"` | 共用 `conflict_group`，不替作者选边 |
| 未报告的内容 | `uncertainties.kind=missing_field` | 写 `null` + 说明，不猜、不补 |
| 预算不足 | 骨架图 + `status="partial"` | `status_reason` 写清未补全的层，落盘已抽部分 |

失败也要留产物：`kg_assemble.py` 在 `graph.json` 缺失时输出 `status="failed"` 的 `result.json`
（写原因、不编内容），并把已解析的 `paragraphs.jsonl` / `digest.md` / `candidates.md` 保留在输出目录。

---

## 9. 最小调用示例（合成示例，不是任何正式案例结果）

`examples/` 是一篇**合成**的两篇短文（虚构作者、虚构数值、每个段落 id 都是 `sec-p1` 形式），
用于演示"节点、边、对齐决策、查询长什么样"。它不是平台案例，也不是任何案例的结果。

```bash
python3 /skills/weekly-skill/scripts/kg_parse.py      --input examples --out /tmp/work
python3 /skills/weekly-skill/scripts/kg_candidates.py --work /tmp/work
python3 /skills/weekly-skill/scripts/kg_align.py      --work /tmp/work
# 照 resources/graph_schema.json 写 /tmp/work/graph.json（示例见 examples/graph.example.json）
python3 /skills/weekly-skill/scripts/kg_verify.py     --work /tmp/work
python3 /skills/weekly-skill/scripts/kg_query.py      --work /tmp/work --propose
python3 /skills/weekly-skill/scripts/kg_query.py      --work /tmp/work
python3 /skills/weekly-skill/scripts/kg_export.py     --work /tmp/work --out /tmp/out
python3 /skills/weekly-skill/scripts/kg_assemble.py   --work /tmp/work --out /tmp/out --case examples/case.json
```

示意片段（**example**，完整见 `examples/graph.example.json`）：

```json
{
  "node_id": "N003", "type": "method", "name": "CRISPR-Cas9", "norm_key": "crispr-cas9",
  "level": "type",
  "mentions": [
    {"source_id": "P1", "paragraph_id": "m1-p1",
     "quote": "Guide RNAs targeting TP53 exon 4 were cloned into lentiCRISPRv2 and delivered with Cas9."},
    {"source_id": "P2", "paragraph_id": "s2-p2", "quote": "CRISPR/Cas9 editing was performed in HeLa."}
  ],
  "papers": ["P1", "P2"], "status": "asserted"
}
```

```json
{
  "decision_id": "A001", "action": "merge", "level": "type",
  "left":  {"source_id": "P1", "node_id": "N003", "name": "CRISPR-Cas9"},
  "right": {"source_id": "P2", "node_id": "N003", "name": "CRISPR/Cas9"},
  "basis": ["hyphenation", "same_definition"],
  "evidence": [
    {"source_id": "P1", "paragraph_id": "m1-p1", "quote": "…delivered with Cas9."},
    {"source_id": "P2", "paragraph_id": "s2-p2", "quote": "CRISPR/Cas9 editing was performed in HeLa."}
  ],
  "reason": "两篇都指 Streptococcus pyogenes Cas9 核酸酶；差异仅在于分隔符写法",
  "risk": "若 P2 实际使用 SaCas9，则此处误合"
}
```

---

## 10. 交付前自查（60 秒）

```bash
python3 - <<'PY'
import json
r = json.load(open('/app/output/result.json', encoding='utf-8'))
v = json.load(open('/app/output/verification.json', encoding='utf-8'))
print('case_id', r.get('case_id'), '| status', r.get('status'), '| verify', v.get('status'))
g = r.get('graph', {})
print('nodes', len(g.get('nodes', [])), '| edges', len(g.get('edges', [])),
      '| queries', len(r.get('queries', [])),
      '| decisions', len((g.get('alignment') or {}).get('decisions') or []))
print('blocking', len(v.get('blocking_failures', [])), '| major', len(v.get('major_failures', [])))
print('contract', {k: x.get('satisfied') for k, x in (r.get('contract_mapping') or {}).items()})
print('undetermined', sum(1 for q in r.get('queries', []) if q.get('undetermined')))
PY
```

通过标准：`case_id` 与输入一致；`status` 与 `verification.json` 不矛盾；blocking 为空；
每个节点都有 mention、每条边都有证据；`status="success"` 时断言非空且合同字段齐全；
不确定项与冲突都写进了 `uncertainties`/`conflicts`；**至少一条查询给出"无法确定"**。

---

## 11. 限制（不含糊）

1. **语义正确性不是机器判定的**。脚本只查段落 id、quote 连续性、数字、否定/情态/条件标记、
   谓词合法性、单篇证据、对齐决策的证据完整性。**"这条边是否真的成立""合并是否在语义上正确"
   必须人工确认**。
2. **抽取是判断，不是规则**。同一段话可以合法地抽成 3 条边或 6 条边；粒度取决于任务与下游用途。
3. **不做图像理解**。图里画出来但图注没写的趋势不构成证据；本包也不提供图像像素。
4. **不推断未报告的数值**。补充材料、底层数据、图像像素里的数值一律不补。
5. **不做在线核验，也不做 DOI 校验**。DOI 只是从元数据原样搬运；`kg_verify.py` 没有任何 DOI 检查（既不联网，也不校验语法）。K 表里没有这一项。
6. **不评价论文对错**。图谱记录作者报告了什么；不重算实验、不判断结论是否为真。
7. **两篇之间不合成结论**。跨篇只能"分列对照 + 对齐决策 + 冲突记录"。
8. **预算约束**：评测环境 64 次模型请求 / 900 秒 / 单次 16384 tokens。
   时间不够时交付诚实的 partial，优先保证 blocking 项与覆盖范围说明。

---

## 12. 版本与维护

- 版本：`1.0.0`
- 依赖：Python ≥3.9（**只用标准库**；`kg_jats.py` 用 `xml.etree`，不依赖 lxml）。无网络、无模型 API 调用
  （模型由调用本 Skill 的 Agent 提供）。
- 目录：`scripts/`（9 个入口 + JATS 解析 + 共享内核）、`resources/`（实体/关系词表、字段字典、
  图谱 schema、证据规范、查询模板、结果模板）、`examples/`（**合成**示例，不是平台案例）、
  `docs/`（USAGE / METHOD / QA / LIMITS）、`tests/selftest_report.json`。
- 词表变更需同时改 `scripts/kg_lib.py` 与 `resources/entity_types.json` /
  `resources/relation_vocabulary.json`，否则 K09/K10 会判失败。
- 回归：`python3 scripts/kg_selftest.py --out /tmp/selftest`（内置合成语料，不读 `examples/`）。
