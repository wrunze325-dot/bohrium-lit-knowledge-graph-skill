# 证据规范（evidence spec）

本 Skill 的位置口径是 **JATS 段落 id**。本数据包**没有 PDF 页码**，任何产物里都不出现页码；
不得把自建的页面序号称作"原 PDF 页"。`paragraph_id` 只能取自 `paragraphs.jsonl`（由 `kg_parse.py` 产出）。

---

## 1. quote 的三条硬规则

1. **逐字连续**：`quote` 必须是 `(source_id, paragraph_id)` 那一段正文的**连续子串**。
   不拼接、不改写、不翻译、不改标点、不合并两段、不补省略号。空白（换行/多空格/不换行空格）
   会被归一成单空格后比较——这是**唯一**允许的归一。
2. **最小充分**：删掉其中任一要素就无法判真假。一条边通常要覆盖
   主体写法 + 关系措辞 + 客体写法 +（原文有的）数值 / 条件 / 比较对象。
3. **语言保留**：`quote` 永远是原文语言。断言/`answer` 的语言按任务书要求；未指定时用中文释义，
   但释义不得改变否定、情态、方向与数值。

机器只查"是否是连续子串"与"长度是否过短"（K05/K06）。
**是否真的最小充分**必须人工确认——脚本判不了。

---

## 2. 什么时候要两条证据

覆盖不全时**加一条独立证据**，而不是把两条拼成一句：

```json
"evidence": [
  {"source_id": "P1", "paragraph_id": "res-p3",
   "quote": "Knockout reduced viability by 42% (p < 0.01) at 72 h.",
   "support": "direct", "strength": "direct",
   "covers": ["subject", "predicate", "object", "qualifier"]},
  {"source_id": "P1", "paragraph_id": "m1-p2",
   "quote": "Guide RNAs targeting TP53 exon 4 were cloned into lentiCRISPRv2.",
   "support": "indirect", "strength": "indirect",
   "covers": ["qualifier", "method_detail"]}
]
```

- 两条必须是**新增信息**，不能是同一句的切片（K04/K05 的精神：同一条证据必须自足且可定位；K09 是实体类型检查，不是这一项）。
- 加了还不够 → `status: "uncertain"` + 在 `uncertainties` 写清缺什么。**不许用常识补。**

---

## 3. 跨篇：一条普通边只能有一篇论文的证据

这是本题的核心红线（K18 + 题面第 11/12 条）：

| 情形 | 允许的做法 | 禁止的做法 |
|---|---|---|
| 两篇各自报告了同一指标 | 两条边（各自一篇的证据）+ 对齐决策 | 一条边引用两篇证据，得出"平均更高" |
| 两篇结论相反 | `contradicts` 边（唯一允许跨篇的普通谓词之一） | 把两条证据拼成一句 `decreases` |
| 两篇用了同名方法 | `same_as`（在**已完成对齐决策**之后）+ 各自方法节点 | 直接把两篇的方法节点合并成一个 |
| 两篇用了同名材料 | 类型级节点可共享；实例级不合并 | 因为都写 "HeLa" 就认为用了同一批细胞 |

"相同通用方法/材料术语"**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件。
同篇多种文件格式（JSON + Markdown + XML）**不构成**跨篇证据。

---

## 4. 什么不算证据

- 图/表里画出来但图注/表题没写的内容（本包不提供图像像素，更不能推断其中的数值）。
- 补充附件里的数据（本包不提供）。
- 模型自己的领域常识、教科书知识、"一般认为"。
- 摘要里没有、正文里也没有的推断。
- 另一篇论文的段落（跨篇，见 §3）。

## 5. 强度（strength）

| 值 | 含义 | 典型场景 |
|---|---|---|
| `direct` | 原文直接陈述该关系 | 作者自述 "we used…"、"X outperformed Y" |
| `indirect` | 需要一步推理或经由他人转述 | "Kim et al. reported…"、图注给条件正文给方向 |

`indirect` 的边 `confidence.level` 不得为 `high`。

## 6. 证据缺失时怎么写

- 只有一半（例如有方向没数值）→ 边可以留，`qualifiers` 缺的字段写 `null`，
  并在 `uncertainties` 记 `{"kind": "partial_evidence", ...}`。
- 完全没有可回原文的连续片段 → **不建这条边**，把它写进 `queries[].undetermined` 或 `uncertainties`。
- 原文自己矛盾 → `conflicts[]` + 涉事边/节点 `status: "conflicted"` + 共用 `conflict_group`。
  不要替作者选一边。
