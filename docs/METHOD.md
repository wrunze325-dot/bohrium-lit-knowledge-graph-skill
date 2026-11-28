# METHOD — 方法说明

`SKILL.md` 讲“做什么、按什么顺序做”；本文件讲**为什么这样设计**：每一层挡的是什么失败模式、哪些判断交给机器、哪些必须留给人。
所有结论都指向具体代码、字段或本地 fixture 的实跑产物；口径细节见 `QA.md`，边界见 `LIMITS.md`。

---

## 0. 产物链

```
/input ──kg_parse──▶ 段落索引（paragraphs.jsonl，位置唯一锚点）
                        │
                        ├──kg_candidates──▶ 候选句 / 候选实体（原料，不是图谱）
                        ├──kg_align──────▶ 对齐候选与自动决策（不是结论）
                        │
        Agent 读 digest.md + candidates.md，写 graph.json（判断发生在这里）
                        │
                        ├──kg_verify──▶ K01–K33（机械可判的部分）
                        ├──kg_query───▶ queries.json（在图谱上真执行）
                        ├──kg_export──▶ CSV/GraphML/DOT/queries.md（回读自校验）
                        └──kg_assemble─▶ result.json + report.md + artifacts_manifest.json
```

每一层的产物都是下一层的输入；每一层都有对应的核验码。**图不是脚本生成的**（`kg_build.py` 的骨架图是预算耗尽时的下限），脚本负责把输入归一、把候选摆出来、把判断结果机械地查一遍。

---

## 1. 五层为什么这样切

切层的依据不是“知识图谱的教科书分层”，而是**五个各自会独立出错的环节**。每层只回答一个问题，失败时能定位到具体产物。

### 1.1 抽得准（实体）

**失败模式**：实体是模型凭常识补的概念（“深度学习”“患者”），原文里根本找不到；或者把一句话切成主语、宾语两个节点凑数量。

**机制**：

- 节点成立的最低条件是**它的名字能回到原文**：每个节点必须有 `mentions[]`，每条 mention 有 `source_id` + `paragraph_id` + `quote`，`quote` 是该段落的**逐字连续子串**。机器查 K07（有 mention）、K04（段落存在）、K05（连续子串）、K26（反向核：mention 的段落 id 不编造）、K27（名字出现在自己的证据里，允许显式声明的 `aliases` 或名字里的词）。
- 节点类型受控 12 类（`kg_lib.ENTITY_TYPES`），K09 检查；不在表里的概念没有位置。
- 候选实体由 `kg_candidates.py` 的 `PATTERNS` 从原文命中（基因/蛋白名、细胞系、方法名、指标、物种等，`kg_candidates.py:70-119`），`kg_build.py` 还会过滤 `GENERIC` 泛词（cells、protein、sample、data…，`kg_build.py:30-36`）。
- `level` 字段把“类型级概念”和“具体实例”分开；`kg_align.py`（比较候选时）与 `kg_build.py`（建节点时）会按名字里的 `ATCC`/`RRID`/`CVCL`/`DSMZ`/`lot`/`batch`/`passage`/`P12` 判定 `instance`（`kg_align.py:40-47`）；你自己写的 `graph.json` 节点不会被脚本改写，要自己把 `level` 写对。

**这层挡住了什么**：模型编造的节点在 K27/K04/K05 上过不去；`type` 不受控在 K09 上过不去。

### 1.2 连得对（关系）

**失败模式**：把共现当关系；把综述转述当作者发现；把相关写成因果；方向写反；条件留在父句；否定/情态丢失。

**机制**：

- 18 个受控谓词，方向恒为 subject → object，允许的主客体类型写在 `kg_lib.RELATIONS`（K10 检查谓词合法、K12 检查方向与类型、K13 查自环）。
- 候选句只提供**线索**，不生成结论：`CUES` 是 16 组正则线索（`kg_candidates.py:31-66`），`candidates.md` 开头明确“这是原料，不是图谱”。
- 条件、比较对象、数据集、单位进 `qualifiers`；K16 要求 `qualifiers.scope`/`conditions`/`population`/`time`（长度 ≥8）能在证据里找到，K17 要求端点名与 `comparator`/`dataset` 里的数字能在证据里找到。
- 否定与情态是字段而不是谓词的一部分：`polarity ∈ affirm|negate|unknown`，`modality ∈ asserted|hedged|hypothesis`；K15 用 `kg_lib.negations()`/`hedges()` 的正则检查 `evidence[0]`。否定若只是附带信息，要求写进 `qualifiers.other`。
- 重复三元组必须用 `dup_of` 指向首条（K14）。

**这层挡住了什么**：方向反了换谓词或换主客体；`correlated with` 只能写成 `correlates_with`/`associated_with`；否定与 hedge 不会因为换个谓词就消失。

### 1.3 对得齐（跨篇实体对齐）

**失败模式**：同一个东西两个节点（重复）；或者同名不同指被强行合并（错误合并）——本数据包里最典型的是**同缩写不同展开**、**同物种不同品系**、**蛋白 vs 复合体**。

**机制**：

- `norm_key` 同 `type` 内唯一（K08），重复就意味着必须先对齐。
- `level=type|instance`：`instance` 默认不跨篇合并（K20）。
- `kg_align.py` 只对**机械可判**的情形给自动决策：同 `norm_key` 的写法变体、缩写展开冲突、`instance` 同名；其余进 `needs_review`，由人逐条裁定后写进 `graph.json` 的 `alignment.decisions`（`kg_align.py:266-268`）。
- 每条决策必须有 `action` + `basis`（受控 17 值）+ 可回原文的 `evidence`；`merge` 要求两侧来源不同（K19）；`keep_separate` 与 `merge` 同等是一等产出；`basis` 不在受控表里、决策引用了不存在的段落，K19 都会失败。

**这层挡住了什么**：把同形当同一；把不同缩写展开合到一起；把“自动决策”当成最终结论。“不合并”本身是交付物，不是没做完。

### 1.4 证据（每条都回得去）

**失败模式**：`quote` 是改写、翻译、拼接、跨段；或者指回一个不存在的段落；或者只给“图里画出来”的趋势。

**机制**：

- 位置口径只有一种：`kg_parse.py` 从 `/input` 产出的 `paragraphs.jsonl` 的 `(source_id, paragraph_id)`；不产出页码，也不接受页码。
- 连续子串判定只做**空白归一**：NBSP/软连字符统一、全角拉丁/片假名触发 NFKC（中文全角标点不触发，否则中文正文会被改写），然后 `str.find`。**不做**大小写、同义替换（`kg_lib.find_in_text`）。
- K04/K05/K06 查存在性、连续性、最短长度；K26 反向查节点 mention 的段落 id 是否编造。
- `kg_export.py` 把节点 mention、边 evidence、查询 evidence 全部摊平成 `evidence.csv` 一行一条，并回读自校验（CSV 行数、GraphML 解析与节点/边计数、manifest 的 bytes/sha256）；`kg_assemble.py` 最后再登记一遍产物清单的 sha256。

**这层挡住了什么**：quote 不是原文就 K05 失败；段落 id 不存在 K04/K26 失败；导出件与图不一致时 export 返回 2。

### 1.5 查询（查得到、回得去）

**失败模式**：图只是画出来好看；答了却指不回原文；查不到就沉默；把两篇的条件/样本/数值合成一个结论。

**机制**：

- 查询是**声明式 spec**（`queries_spec.json`）由本地执行器真跑，9 个模板（`kg_query.py:346-356`，与 `resources/query_templates.json` 一一对应）。
- 每条结果必须带 `nodes`/`edges`（真实 id）、`evidence`、`answer`、`undetermined`；K21 检查 ≥3 条、`executed=true`、答案非空、引用 id 存在、证据非空；K29 要求至少一条查询给出“无法确定”。
- 跨篇结果按论文分列，`fused=false`（`metric_split` 显式返回 `fused=False`，`kg_query.py:211-233`；`queries.json` 顶层还有 `note` 声明）。
- 查不到不是错误：写进 `undetermined[]`，每项写清 `what`/`why`/`how_to_resolve`。

**这层挡住了什么**：查询不再是“描述我们会怎么查”；没有证据的答案过不了 K21；沉默的“没有结论”过不了 K29。

**五层对照表**

| 层 | 失败模式 | 关键产物 | 机械核验 |
|---|---|---|---|
| 抽得准 | 概念不在原文、泛词凑数 | `graph.json#nodes`、`mentions.jsonl` | K07 K09 K27 K04 K05 K26 |
| 连得对 | 共现当关系、相关当因果、方向反、条件丢 | `graph.json#edges` | K10 K12 K13 K14 K15 K16 K17 |
| 对得齐 | 重复节点、错误合并 | `alignment.decisions` | K08 K19 K20 K33 |
| 证据 | quote 伪造/改写/拼接/无出处 | `evidence`、`evidence.csv` | K04 K05 K06 K18 K26 |
| 查询 | 图不可查、答无据、沉默 | `queries.json` | K21 K29 |

---

## 2. 为什么把“机械可判”与“只能人工判断”分开

**理由**：机器只能判**可复算的字面事实**（存在、唯一、子串、枚举、集合、计数、哈希、mtime）。语义判断（这个节点是不是论文里的科研对象、这条边在语义上是否成立、这次合并是否正确）在本数据包里**没有 ground truth**：材料只给正文，不给标注。把语义也塞进核验只会制造一个假的通过率。

因此 `kg_verify.py` 的 `verification.json` 显式分两块：

- `checks[]`：机器判的项，每项有 `code`/`level`/`status`/`message`/`where`/`how_to_fix`；
- `human_only[]`：脚本**不判**、只能人看的项（`kg_verify.py:531-536`），并在 `verify_report.md` 末尾重复一遍。

**机器查的（可复算）**

| 类别 | 核验码 |
|---|---|
| 输入/身份 | K01 输入可解析、K02 `case_id` 一致、K03 `source_id`/sha256 |
| 证据定位 | K04 段落 id 存在、K05 连续子串、K06 长度、K26 反向查编造段落 |
| 结构 | K07 每节点有 mention、K08 `norm_key` 唯一、K09 类型、K10 谓词、K11 端点、K13 自环、K14 重复三元组 |
| 关系语义的**字面标记** | K12 方向/类型、K15 否定/情态、K16 条件字符串、K17 数字 |
| 跨篇约束 | K18 普通边单篇证据、K19 决策证据、K20 `instance` 不跨篇误合 |
| 查询 | K21 查询数量/执行/答案/引用/证据、K29 至少一条“无法确定” |
| 状态与产物 | K23 状态诚实、K24 可序列化、K25 冲突引用一致、K27—K33 |

**人看的（脚本判不了）**

1. 实体是否真的对应论文里的科研对象，而不是模型凭常识补全的概念。
2. 这条边在语义上是否成立：共现/综述转述/推测是否被当成直接证据。
3. 方向在语义上是否正确（K12 只查类型允许，不查这句话到底谁作用于谁）。
4. 跨篇合并是否在生物学/语义上成立（K19 只查写法与证据完整性，判不了指称）。
5. `quote` 是否**最小充分**（K05 只查连续、K06 只查长度）。
6. 条件是否**该带**、带得是否完整（K16 只查你写的字符串在不在证据里）。
7. 抽取粒度是否合适（同一段可以合法地抽 3 条边或 6 条边；取决于任务与下游用途）。
8. “无法确定”的判断是否恰当（K29 只查有没有写，不判断写得对不对）。
9. `indirect` 证据的边 `confidence.level` 是否被压到非 high——这是 `resources/evidence_spec.md` 的纪律，**没有核验码**，只能人工看。

> 第 9 条是有意的：把“查不了”的规则写成核验码，会让通过率虚高。宁可列进人看清单。

---

## 3. 实体对齐的判据体系（`basis`）

`basis` 是受控词表（`kg_lib.ALIGN_BASIS`，17 个值），K19 会拒绝词表外的值。

### 3.1 每个值什么时候用

| basis | 何时用 | 机器会产出吗 |
|---|---|---|
| `exact_string` | 两篇写法逐字相同（合并的前提是确有同一指称证据） | 会（`name_variant_basis`） |
| `case_only` | 仅大小写不同 | 会 |
| `hyphenation` | 仅空白/连字符/下划线/斜杠差异（`CRISPR-Cas9` vs `CRISPR/Cas9`） | 会 |
| `plural` | 仅单复数差异 | 会 |
| `same_definition` | 一个写法的词元包含另一个（如全称/简称的包含关系） | 会 |
| `synonym` | 词元高度重合（Jaccard ≥ `--min-jaccard`，默认 0.62）或别名交叉命中，但需人工确认 | 会（只送 `needs_review`） |
| `abbreviation` | 缩写与全称匹配（`_is_acronym_of`），但需人工确认指同一实体 | 会（只送 `needs_review`） |
| `same_identifier` | 两篇给出同一登记号（RRID/ATCC/CVCL/DOI 等） | 不会，人工写 |
| `greek_variant` | α/alpha、β/beta 这类希腊字母写法差异（`norm_key` 已统一，作为依据仍需人写） | 不会，人工写 |
| `different_referent` | 同形不同指：同缩写不同展开、不同实现（各自的 “in-house pipeline”） | 会（缩写冲突时）；其余人工 |
| `different_level` | 类型 vs 实例（细胞系 vs 带批次的细胞；蛋白 vs 复合体） | 会（`instance` 同名） |
| `different_condition` | 同名不同剂量/时长/体系 | 不会，人工写 |
| `different_dataset` | 两篇各自的 “public cohort” | 不会，人工写 |
| `different_organism` | 同属不同种（小鼠 vs 大鼠） | 不会，人工写 |
| `different_strain` | 同种不同品系（C57BL/6J vs BALB/c） | 不会，人工写 |
| `ambiguous_surface` | 写法本身有歧义、无法判定 | 不会，人工写 |
| `insufficient_evidence` | 证据不足，**宁可不合并**并写进 `uncertainties` | 不会，人工写 |

机器可能产出的 9 个：`exact_string`、`case_only`、`hyphenation`、`plural`、`same_definition`、`synonym`、`abbreviation`、`different_referent`、`different_level`。其余 8 个只能人工写——这也是为什么 `kg_align.py` 的输出叫“候选/自动决策”，不叫结论。

### 3.2 为什么 `instance` 级默认不合并

题面硬约束（`SPEC.md` §0 第 12 条）：相同通用方法/材料术语**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件。

代码里的落点：

- `kg_align.py` 的 R2：两边只要有 `instance` 且 `norm_key` 相同，直接给 `keep_separate` + `different_level` + `risk`（`kg_align.py:186-190`）。
- `kg_verify.py` 的 K20：`level=instance` 且 `papers` 跨篇的节点，必须能在某条 `merge`（`level=instance`）决策的左右名称里找到 `norm_key`，否则失败（`kg_verify.py:312-331`）。

fixture 里的真实例子：A002 `C57BL/6J mice`(P1) vs `BALB/c mice`(P2) 判 `keep_separate`，`basis=["different_strain","different_organism"]`，`risk` 写“若合并，会把两种遗传背景的小鼠实验当同一体系”（`../../fixture/output/graph.json` 的 `alignment.decisions`）。这条 `keep_separate` 不在 `alignment.json` 的自动决策里——自动决策只给了 7 条 `merge`。这是“机器给候选、人给结论”的最小实例。

### 3.3 缩写展开冲突怎么检

这是“错误合并”的最大来源，代码里分两步（`kg_align.py:87-104, 192-211, 296-325`）：

1. **`acronym_map(paras)`**：在每篇论文内部扫两种定义模式（`ACRO_DEF`）：
   - `Full Name (ABC)`；
   - `ABC (Full Name)`。
   把 `ABC → 候选全称集合` 记下来（只接受 2–10 字符、全大写/全数字的缩写；全称去重）。
2. **`_acro_conflict(name, acro_a, acro_b)`**：把待比较的名字归一成大写字母数字（2–10 字符），分别查两篇的展开集合；**两篇都有展开且集合无交集** → 返回冲突说明，判 `keep_separate` + `different_referent`。

配套的 **`_is_acronym_of(short, long)`** 决定“这算不算缩写/全称对”，规则刻意收紧（`kg_align.py:296-312`）：

- `short` 必须是全大写、2–8 字符、**至少两个字母**；
- `long` 至少两个词，且**只取字母开头的词**的首字母；
- 首字母串与 `short` 完全相等才算。

这条规则是为了挡住“`1 µM` 被当成 `15 min` 的缩写”这类误配（取首字母时把数字算进去了）。

**盲区（写清楚，不假装没有）：**

- 只在“同篇内联定义”时才能建展开表；两篇都没在正文写 “全称 (缩写)” 时，`acronym_map` 查不到，不会触发冲突——此时只能靠人判 `ambiguous_surface`/`insufficient_evidence`。
- 全小写或大小写混合的缩写（如 `Cas9`）过不了 `short.upper()==short`，不会被识别为缩写。
- `_acro_conflict` 只看 `norm_key` 相同或一方是另一方缩写这两种入口；两个完全不同的写法不会因为“展开相同”而被自动合并（合并仍要人给 `basis` 与两侧证据）。

---

## 4. 为什么普通边只允许单篇证据；为什么跨篇数值一律 `fused=false`

### 4.1 单篇证据（K18）

`kg_lib.CROSS_PAPER_PREDICATES = ("same_as", "contradicts")`；其余谓词的边，`evidence[]` 里出现两个及以上 `source_id` 就 K18 失败（`kg_verify.py:266-276`）。

理由不是格式洁癖，而是**可归因性**：

- 一条边是一个断言。两篇各自的实验条件、样本、口径不同；把两篇证据放进同一条边，等于用一条断言替两篇作者下了一个合成结论——题面禁止（`SPEC.md` §0 第 11、12 条）。
- 一旦混篇，`qualifiers` 就无法同时忠实于两篇：K16/K17 只查字符串是否出现在证据里，无法表达“这是 P1 的条件、那是 P2 的数值”。
- 审计时无法回答“这条边是谁说的”。拆成两条边 + 一个对齐决策后，每条边的 `papers` 与证据来源一一对应。

**例外为什么是 `contradicts` 与 `same_as`：**

- `contradicts` 表达的就是**两篇之间的关系**，本身需要两侧证据；混篇不是污染，而是语义。
- `same_as` 是“已判 merge 之后”的显式对齐边；它本来就跨篇，但前提是 `alignment.decisions` 里有 `merge` 决策（K33 会查跨篇别名有没有对应决策；`same_as` 本身没有专门核验码），且不能替代对齐决策。
- 例外只放开 `source_id` 的混用，不放开其他检查：K04/K05 仍逐条查段落与连续子串；对齐决策的证据仍要可回原文（K19）。

### 4.2 跨篇数值一律 `fused=false`

跨篇数值不合并是数据边界问题，不是保守：两篇的样本、剂量、时长、检测口径未必相同，材料里也没有统一的单位/条件归一依据。合并会制造一个原文没有的数字。

代码落点：

- `t_metric_split` 把各篇记录按 `source_id` 分列，显式返回 `"fused": False`（`kg_query.py:211-233`）；
- `queries.json` 顶层 `note` 写“跨篇结果一律按论文分列（fused=false）”；
- `kg_assemble.py` 的 `honesty` 字段再声明一次；
- 跨篇可比性只能作为 `undetermined` 出现（Q5 的“跨篇数值的可比性”）。

节点层合并（`merge`）**不等于**结论层合并：合并的是“两篇在说同一个概念”，不是“两篇的数值可以相加/平均”。`SKILL.md` §3.4 与 `resources/evidence_spec.md` §3 都写了这条，本文件只解释原因。

---

## 5. id 的确定性分配

`kg_lib.py` 有四个分配函数：前三个按排序键编号（不依赖数组插入顺序），`assign_query_ids` 按输入顺序编号：

| 函数 | 排序键 | 结果 |
|---|---|---|
| `assign_node_ids(nodes)` | `(type, norm_key 或现算, name)` | `N001…` |
| `assign_edge_ids(edges)` | `(subject_id, predicate, object_id)` | `E001…` |
| `assign_decision_ids(decisions)` | `(action, left.name, right.name)` | `A001…` |
| `assign_query_ids(queries)` | 输入顺序（`setdefault`，已有 id 不覆盖） | `Q1…` |

为什么重要：

1. **可复算**：同一份 `graph.json` 重新分配得到同一组 id；换机器、换运行顺序都一样。这样才能把两次运行的产物做 diff，回归测试才有意义。
2. **引用稳定**：`queries.json` 的 `nodes`/`edges` 引用 id；`conflicts[].refs`、`alignment.decisions[].merged_into` 也引用 id。id 漂移会让 K21/K25 失败。
3. **去重稳定**：K14 用 `(subject_id, predicate, object_id)` 判重复三元组；id 不稳定会让“同一条边”在两次运行里看起来不同。
4. **K30 的存在意义**：它检查“node_id 顺序是否与 `(type,norm_key)` 排序一致”。但它只在 **id 列表本身升序、而键非升序** 时才失败（`kg_verify.py:475-483`）——这是一个弱检查，不要指望它兜住所有非确定性（见 `QA.md` K30）。

注意：id 是**某次运行内**的编号，不是跨语料的稳定标识。不要把 `N012` 写死进别的语料或另一版图里。

---

## 6. 与“一次性让模型通读全文抽三元组”的差异（可验证）

这里不比较“效果好多少”，只列**在同一份产物上能被第三方复核的差异**。

| 维度 | 一次性通读抽三元组 | 本包 | 怎么验证 |
|---|---|---|---|
| 位置 | 通常不给位置，或只给“第几段”的自然语言 | 每个节点/边都带 `(source_id, paragraph_id)` + `quote`，位置来自 `paragraphs.jsonl` | K04/K05/K26 逐条查；`anchors.csv` 可 grep |
| 关系合法性 | 谓词自由生成 | 18 个受控谓词、方向固定、主客体类型受控 | K10/K12 |
| 条件/否定/情态 | 容易在摘要里丢失 | `qualifiers`/`polarity`/`modality` 是字段，K15/K16/K17 查字面标记 | `edges.csv` 的 `qualifiers` 列 |
| 跨篇 | 容易把两篇合成一段综述 | 普通边只能单篇证据；跨篇用 `contradicts`/`same_as` 或“两条边 + 决策” | K18；`edges.csv` 的 `source_ids` |
| 对齐 | 通常只合并，不记录“为什么不合并” | `merge` 与 `keep_separate` 同为决策，带 `basis`/`evidence`/`risk` | K19/K20/K33；`report.md` §3 的决策表 |
| 查询 | 描述“可以怎么查” | spec 真执行，答案带子图/证据/`undetermined` | K21/K29；`queries.json` 的 `executed`/`evidence` |
| 状态诚实 | “完成”是主观声明 | blocking 未清不得 success；核验陈旧自动压 partial；缺图也产出 failed | K23；`kg_assemble.py::_verification_is_stale` |
| 可复算 | 每次生成不同，难 diff | 确定性 id 分配（3 个按排序键 + 1 个按输入顺序）+ `litkg/selftest/v1` 报告 | K30；`tests/selftest_report.json`（51/51） |
| 预算 | 取决于模型调用次数 | 脚本本身 0 次模型调用；预算只花在 Agent 读/写上 | 脚本 import 列表只有标准库 |

**在真实材料上的机制证据**（本地 fixture，非平台成绩；数字来源见 `USAGE.md` §5）：

- 66 段文本上抽出 25 节点 / 20 边，`verify_report.md` 显示 **33/33** 机械核验通过，K07（每节点有 mention）、K18（单篇证据）、K19（10 条决策的证据均可回原文）都是 0 失败——不是“看起来有证据”，是逐条子串匹配过。
- 10 条对齐决策里 **3 条是 `keep_separate`**（C57BL/6J vs BALB/c、NLRP3 inflammasome vs NLRP3、BMDM vs HNEpC），也就是说“不合并”被当作交付物记录了下来。
- 6 条查询全部 `executed=true`，其中 3 条带 `undetermined`；Q5（`metric_split`）`fused=false`。
- `alignment.json` 只有 7 条自动 `merge`，最终图里有 10 条决策——自动决策不是结论，这个差值就是人工判断的落点。

这些差异都能在 `../../fixture/output/` 的同一批文件里复核，不依赖“读起来更专业”。
