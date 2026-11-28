# LIMITS — 限制与边界

本文件把“这个包能做什么、不能做什么、哪里一定会错”写清楚。凡是能指向代码或材料的都给出位置；估计值会明确标“估计”。

---

## 1. 数据边界

### 1.1 位置是 JATS 段落 id，不是 PDF 页码

- `kg_parse.py` 从 `/input` 产出的 `paragraphs.jsonl` 里，位置只有 `(source_id, paragraph_id)`；`paragraph_id` 优先取 JATS `<p id>`，缺失时由 `kg_jats.py` 按 `节id-p序号` 合成并记入 `synthetic_ids`（`kg_jats.py:78-98`）。全部产物（`graph.json`、`queries.json`、`report.md`、CSV、GraphML）不出现页码字段。
- 因此**不能**回答“这句话在第几页”。任何“页码”都是自建序号，不得称“原 PDF 页”。
- fixture 里两篇的段落 id 全部来自 JATS 原生 `<p id>`（合成 id 数为 0，`../../fixture/REPORT.md` §6）；真实评测材料的 id 形式由组织方决定，脚本只做字符串匹配。

### 1.2 本包没有图像像素、补充材料、底层数据

- 输入只有正文段落（`material.json` / `primary-material.json` / `secondary-material.json`）与 `secondary-publisher.xml`。**不提供**图像像素、图注之外的图内信息、补充附件、底层临床/实验数据。
- 规则是“不推断其中数值”：图里画出来但图注没写的内容、补充材料里的表格、图像像素里的数字，一律不进入图谱。`resources/evidence_spec.md` §4 把这几类明确列为“不算证据”。
- 解析层面也印证这一点：`kg_jats.py` 的 `SKIP_TAGS` 跳过 `ref-list`/`table-wrap`/`fig`/`supplementary-material`/`ack` 等块（`kg_jats.py:12-16`），所以图注、表格、补充材料根本不在段落索引里。fixture 里 P1 跳过 `supplementary-material: 1`（`../../fixture/REPORT.md` §8）。
- 段落文本可能被截断：`kg_jats.py` 的 `max_para_chars=4000`，超长段落截断并标 `truncated=true`（`kg_jats.py:71-98`）。截断后的文本无法为超过 4000 字符的 quote 提供连续子串。
- 行内公式/上下标已被线性化成纯文本（`SPEC.md` §0 第 6 条）；`secondary-publisher.xml` 留作核对，不对正文做“还原”。

### 1.3 同篇多格式不算跨篇证据

题面硬约束：同一篇论文的 JSON + Markdown + XML 只算**一个来源**。
代码里的落点：有 `corpus-manifest.json` 时 `source_id` 与论文身份来自 manifest（唯一权威，`kg_parse.py:299-310`）；没有 manifest 时按文件名/默认 `P1`/`P2` 推（`kg_parse.py:233-257`）。`paragraphs.jsonl` 按 `(source_id, paragraph_id)` 去重；K18 按 `source_id` 判断是否跨篇。因此同篇的第二种文件不会产生第二个 `source_id`，也就不会成为“跨篇证据”。
本包只提供 `secondary-publisher.xml` 做**交叉核对**（`kg_parse.py:356-388`），它的作用是发现 material 与 XML 的差异（写入 `corpus.xml_crosscheck` 与 `uncertainties`），不是补充证据。

### 1.4 输入容错不等于输入正确

`kg_parse.py` 按别名表匹配字段、多种形状尝试（`kg_parse.py:40-46, 61-158`），匹配不到就降级记账。这意味着：

- 字段名写错时可能“解析成功但内容为空/错位”，要看 `parse_summary.failures`/`warnings`，不能只看退出码。
- `manifest` 的 `paragraph_count` 与实际解析数不一致时只记 warning（`kind="paragraph_count_mismatch"`），不会自动修正。
- `sha256` 缺失时用实际文件哈希填充并记 `sha_from_file`；`sha_ok=null` 不会让 K03 失败。
- 输入文件总量受平台限制（见 §3.1），超出后不是本包能处理的。

---

## 2. 方法边界

1. **语义正确性不由机器判定。** `kg_verify.py` 只查可复算的字面事实（存在、唯一、子串、枚举、集合、计数）；“这条边是否真的成立”“合并是否在语义上正确”只能人工确认，`verification.json.human_only` 与 `verify_report.md` 明列（`kg_verify.py:531-536`）。逐项清单见 `QA.md` §2。
2. **抽取粒度是判断。** 同一段话可以合法地抽成 3 条边或 6 条边；`kg_candidates.py` 只提供候选句，`kg_build.py` 只是下限。粒度取决于任务与下游用途，脚本不替你决定。
3. **不做 OCR / 图像理解。** 输入是文本；扫描件、无文字层 PDF、图片里的数值不在处理范围。`kg_jats.py` 只处理 JATS XML。
4. **不做在线核验。** 不联网确认 DOI 是否存在、版本是否更新、许可证是否仍然有效。`kg_parse.py` 原样搬运 DOI 字符串；`kg_verify.py` **没有任何 DOI 检查**（K 表里没有这一项：代码既不联网，也不校验 DOI 语法）。
5. **不评价论文对错。** 图谱记录作者报告了什么，不重算实验、不判断结论是否为真、不给论文打分。`kg_query.py` 的答案只来自图谱与段落索引，不引入外部知识。
6. **两篇之间不合成结论。** 跨篇只能“分列对照 + 对齐决策 + 冲突记录”。普通边单篇证据（K18）；跨篇数值一律 `fused=false`（`kg_query.py:211-233`）；节点合并 ≠ 数值合并。
7. **生成候选/骨架的规则是英文正则。** `kg_candidates.py` 的 `CUES`（16 组关系线索）与 `PATTERNS`（实体提及模式）都是英文（`kg_candidates.py:31-119`）。中文论文上候选近空、骨架图几乎不可用，只能由 Agent 直接读段落写图。

---

## 3. 工程边界

### 3.1 运行环境与预算

- **只用标准库**：脚本 import 的是 `argparse`、`glob`、`json`、`os`、`re`、`sys`、`csv`、`shutil`、`xml.etree.ElementTree`、`xml.sax.saxutils`、`hashlib`、`datetime`、`unicodedata`、`tempfile`、`subprocess`、`copy`、`io`、`contextlib`（`kg_selftest.py` 还在函数内 `import time`）；JATS 解析用 `xml.etree`，**不依赖 lxml/pymupdf**。
- **不调用模型 API、不联网**：脚本本身 0 次模型请求；模型只由调用本 Skill 的 Agent 提供。
- 评测环境预算（`SPEC.md` §0）：**64 次模型请求 / 900 秒 / 单次响应 16384 tokens**；Skill 安装在 `/skills/weekly-skill`，输入 `/input`，工作区 `/app/work`，产物 `/app/output`；3 个固定案例 × 3 次重复。
- 资源上限（`SPEC.md` §0）：≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接。fixture 的输入规模可作参照：`material.json` 64924 字节、`primary-material.json` 31632、`secondary-material.json` 33376、`secondary-publisher.xml` 87700（`../../fixture/REPORT.md` §2）。
- 900 秒内跑完的主要成本不是脚本，而是 Agent 读 `digest.md`/`candidates.md` 与改图；脚本在 fixture 规模（66 段）上都是秒级（未做基准测试，性能量级见 §3.2）。时间不够时按 `USAGE.md` §1.3 降级为骨架图 + `partial`。

### 3.2 性能上限（**估计**，未做基准测试）

- `kg_parse.py`：与段落数线性；主要成本是 `norm_space` 与 JSON 序列化。2MB 文本量级下可忽略。
- `kg_candidates.py`：成本 ≈ 句子数 ×（16 组关系正则 + 10 组实体模式）。fixture 两篇共 396 句（P1 217 + P2 179，`../../fixture/output/candidates.md` 规模表），即约 1 万次正则匹配，秒级；句子数到 5 万时约 130 万次正则，**估计**数十秒量级。
- `kg_align.py`：对跨篇条目做两两比较，复杂度 O(跨篇条目对数) ≈ O(n₁×n₂)。fixture 在 25 个节点上 `pairs_examined=59`（`../../fixture/output/alignment.json`）；若每篇各 500 个候选实体，约 25 万对，**估计**秒级到十秒级；每篇上千个条目时进入分钟级，不建议。
- `kg_verify.py`：每条证据都要对整段做 `norm_space` + 子串查找，成本 ≈ 证据数 × 段落长度；fixture 规模秒级。
- `kg_export.py`/`kg_assemble.py`：与节点/边/证据数线性，外加几次整文件 sha256；2MB 量级下可忽略。
- 内存：所有段落一次性读入内存（`paragraphs.jsonl`），2MB 上限下通常几十 MB 以内；这不是问题，但不要把上限调到很大的语料。

### 3.3 时间与产物

- `kg_verify.py` 的 K31/K32 依赖“先 export/assemble”的顺序；输出目录里还没有导出件/报告时 verify 会看到 minor 失败，这是流程提示，不是数据错误。
- `kg_assemble.py` 的 `verification_stale` 只看 mtime（秒级精度）：在同一秒内改图又重验，理论上可能漏判——按流程重跑即可，不要依赖“刚好没触发”。
- `verification.json` 的 `generated_at` 每次都变，整文件不可 diff；回归时比较 `status`/`counts`/`checks` 的 `code+status`。

---

## 4. 已知未解决问题（诚实列出）

### 4.1 候选句机械配对会产出**方向可能错**的边（`kg_build.py` 骨架图）

- `kg_build.py::pick_pair` 在一句的实体列表里取**先出现的两个**类型合法的实体当 subject→object（`kg_build.py:39-58`），谓词取该句权重最高的 cue；它不验证这两个实体之间是否真有该关系，也不判断方向（英文/中文“主语在前”只是惯例）。
- 该边的 `confidence` 写死为 `{"level":"medium","basis":"single_mention","reason":"由候选句机械配对生成，语义需人工复核"}`（`kg_build.py:166-167`），`status` 仍是 `asserted`。
- 后果：骨架图里的边可能主客体反了、或把句子里不相关的两个实体连起来。K12/K13 只查类型与自环，查不出语义方向。**骨架图不能直接当交付图谱**，必须人工复核或用 Agent 重写。
- 同一句里出现多个关系时，骨架图只取一个 cue、一对实体，会漏掉其它关系（设计如此，不伪装完整）。

### 4.2 跨篇“同一材料不同批次”在无目录号时无法自动判别

- `kg_align.py` 只按名字里的标记升 `instance`：`ATCC`/`RRID`/`CVCL`/`DSMZ`/`ECACC`/`JCRB`/`CCLV`/`lot`/`batch`/`passage`/`P12` 这类（`kg_align.py:40-47`）。两篇都只写 “HeLa”“BMDM” 而没有目录号/批次时，脚本看到的是同形同 `norm_key`。
- 在已有图里，这类同名跨篇对象通常已经被并成一个节点（`papers` 含两篇）。K20 只检查 `level=instance` 的节点（`kg_verify.py:319-331`），`type` 级不触发；K08 又要求同 `type` 同 `norm_key` 唯一。结果：**没有机制能自动发现“两篇其实是不同批次”**，只能在人工阅读时发现，并在 `uncertainties`/决策理由里写清，必要时给节点名加上来源后缀（改变 `norm_key`）来区分。
- 这正是题面第 12 条要防的错误；本包的防御是“`instance` 默认不合并 + K20”，前提是名字里能看出实例标记。看不出时，机器无解。

### 4.3 同义但不同写法（非缩写、非大小写）识别不到

- `norm_key` 只做 NFKC / 小写 / 保留 `[a-z0-9]` / 希腊字母转写（`kg_lib.py:180-189`），**刻意不做同义词替换**（同义词是判断，必须留证据）。
- `kg_align.py` 的候选入口只有四种：`norm_key` 相同、一方像另一方缩写（`_is_acronym_of`，要求全大写且首字母严格匹配）、别名交叉命中、词元 Jaccard ≥0.62 且长度 ≥6（`kg_align.py:201-227`）。
- 因此像 “heart attack” vs “myocardial infarction”、“liver injury” vs “hepatic damage” 这类**真正的同义改写**不会被提示：它们 `norm_key` 不同、Jaccard 低、也不是缩写。它们要么各自成为一个节点（图里出现重复概念），要么因为碰巧同形被误合。K27/K08 都不管这种语义等价。
- 反过来，`_is_acronym_of` 能识别一部分缩写/全称对，但也只送 `needs_review`（不自动合并），最终仍要人给 `basis` 与证据。

### 4.4 `instance` 判“不合并”与 K08 唯一性存在张力

- `kg_align.py` 的 R2 会对两边都是 `instance` 且 `norm_key` 相同的记录给 `keep_separate`（`kg_align.py:186-190`）；但 `kg_verify.py` 的 K08 要求同 `type` 同 `norm_key` 的节点唯一（`kg_verify.py:159-169`），**不区分 `level`**。
- 也就是说：两个同名的具体实例（如各实验室的 “HeLa cells”）不可能在同一张图里以两个同名节点共存。实际可选做法只有：合并成一个节点（并在决策/uncertainties 里说明不可等同），或给实例名加能区分的后缀（改变 `norm_key`）。这是格式与语义之间的已知张力，当前未解决。
- 同理，`alignment.decisions` 里可以写“两个节点 `keep_separate`”，但节点层是否真的拆开由你决定；决策本身不强制节点拆分。

### 4.5 `kg_align.py` 在已有 `graph.json` 上会“重新记录”已合并的节点

- 它的输入优先取 `graph.json` 的节点（`kg_align.py:146-166`），对每个节点按 `papers` 展开成跨篇条目再两两比较。一个已经跨篇合并的节点（同名、同 `norm_key`、`papers=[P1,P2]`）会被自己跟自己比较，产出 `merge` 决策。
- 这些决策用来说明“为什么这两个写法可视为同一实体”，**不代表机器独立验证了合并**。fixture 的 `alignment.json` 7 条 `merge` 就是这样来的（`source="graph.nodes"`，`pairs_examined=59`），而 3 条 `keep_separate` 是人工写进图中的。
- 不要在报告里把“自动 merge 数”当作“机器验证的合并数”。

### 4.6 其他已知缺口

- `kg_parse.py` 不读 `task.md`：任务要求的实体/关系类型、查询数量不会被脚本自动转成 `case.json`/`required_entity_types`；K22 也不会检查 `task.md`。
- K22 默认要求 6 类实体（含 `researcher`、`conclusion`）；论文合法地没有这两类时会被判 major，除非用 `case.json` 的 `required_entity_types` 覆盖。
- K21 硬编码“≥3 条查询”，不读合同里的 `queries.min_count`。
- 语言支持：候选线索、否定/情态正则是英文；中文材料的自动化程度显著下降（见 §2 第 7 条）。
- 段落截断（4000 字符）之外没有分页/分块机制：超长段落被截断，截断后的文本无法支持长 quote 的连续子串校验。

---

## 5. 维护信息

### 5.1 词表改动要同步的位置

| 改动 | 必须同时改 | 漏改的后果 |
|---|---|---|
| 实体类型（增删/必抽标记） | `scripts/kg_lib.py::ENTITY_TYPES`（`REQUIRED_TYPES` 由它推导）+ `resources/entity_types.json`（`types[].required_default`）；若改数据契约还要改 `SPEC.md` §3.1 | K09 会拒绝新类型，或 K22 仍按旧必抽集判 |
| 关系谓词/允许类型 | `scripts/kg_lib.py::RELATIONS` + `resources/relation_vocabulary.json` | K10/K12 失败；`part_of` 目前两处就不一致（`kg_lib` 不限类型，resource 限 `task/method`） |
| 对齐依据 `basis` | `scripts/kg_lib.py::ALIGN_BASIS`；`docs/METHOD.md` §3 与 `docs/QA.md` 的 K19 条目同步说明 | K19 会拒绝新依据 |
| 查询模板 | `scripts/kg_query.py::TEMPLATES` + `resources/query_templates.json`（`templates[].id`/`params`）；`docs/USAGE.md` §3.4 的表格同步 | 模板名对不上时查询 `executed=false`，K21 失败 |
| `qualifiers` 检查键 | `scripts/kg_verify.py` 的 K16（当前是 `scope`/`conditions`/`population`/`time`）与 K17（`comparator`/`dataset`）+ `resources/graph_schema.json`/`field_dictionary.json` + `SPEC.md` §2.1 | 字段示例与检查键继续偏离（当前 `units`/`other` 不查、`population`/`time` 不在示例里） |
| 核验码/级别 | `scripts/kg_verify.py` 的 `BLOCKING`/`MAJOR` 集合 + `SPEC.md` §4 + `SKILL.md` §7 的 K 表 + 本文档 | 文档与实现不一致 |

### 5.2 版本号规则（约定，未被代码强制）

当前只有一个版本字符串 `kg_lib.VERSION = "1.0.0"`；`resources/` 里多数文件带 `"version": "1.0.0"`（`graph_schema.json` 与 `result_template.json` 没有该字段）；没有自动版本检查。建议的规则（写进维护纪律，不依赖工具）：

- **major**：数据契约变化（`graph.json`/`queries.json`/`result.json` 的必需字段、schema 名、输入契约、核验码增删或级别变化）。这类变化会让旧产物无法通过新核验。
- **minor**：向后兼容的能力扩展或行为变化（新增实体类型/谓词/对齐依据/查询模板、新增核验项但不改旧判据、容错范围扩大）。
- **patch**：文案、注释、文档、错误信息、不影响判定的重构。

改版本时要同步：`kg_lib.py::VERSION`、`resources/*.json` 的 `version`、`README.md` 版本段、`SKILL.md` §12、本文档；`tests/selftest_report.json` 的 `version` 是运行时写入的，重跑自测即可更新。

### 5.3 回归怎么跑

1. **自测（主回归）**：

```bash
python3 scripts/kg_selftest.py --out /tmp/selftest --report /tmp/selftest_report.json
echo $?      # 0 = 全部用例通过
```

  它不读 `examples/`、不联网；内置合成语料跑通 parse→candidates→align→build→verify→query→export→assemble，做 27 种缺陷注入（每种断言被**指定的 K 编号**抓到）与 8 项健壮性（输入形状变体、空输入、缺 graph、陈旧核验、导出拒绝半成品，以及 3 例 XML 交叉核对：一致 / 只出现在被跳过的块里 / 原文根本找不到）。仓库里的快照是 `tests/selftest_report.json`（`total=51, passed=51, status=pass`）。这是**自测**，不是案例成绩。

2. **示例链路（冒烟）**：按 `examples/README.md` 跑一遍，`kg_verify.py` 在 assemble 之前会出现 K32（`report.md` 未生成）的 minor；assemble 后应得到 `status=success` 的 `result.json`（17 节点/13 边/6 查询）。

3. **真实材料复核（不改 fixture）**：按 `docs/QA.md` §3.1 复制 `fixture/work` 与 `fixture/output` 到临时目录，跑 `kg_verify.py`，期望 `passed: "33/33"`、退出码 0。

4. **改了核验码或词表之后**：除了自测，还要重跑上面第 2、3 项；`selftest_report.json` 里 `status` 必须是 `pass`，否则说明缺陷注入没被抓到或有回归。
