# METHOD — 方法说明

## 0. 一句话

把"读论文"拆成**五个可分别出错、也可分别核验**的层，每层都有一个明确的失败模式和一道机械护栏；
剩下机器判不了的，明确标成"只能人工判断"，不用形容词掩盖。

---

## 1. 五层设计与失败模式

| 层 | 失败模式 | 机制 | 对应核验 |
|---|---|---|---|
| 抽得准 | 实体是模型凭常识补的概念，原文找不到 | 节点名/别名必须出现在它自己的 mention 里；mention 必须指向真实段落 | K27 K04 K26 |
| 连得对 | 共现当关系、转述当发现、相关写成因果、方向反了、条件留在父句 | 18 个受控谓词 + 主客体类型约束 + 方向固定；条件/比较项/单位进 `qualifiers` 且必须能回原文；否定/情态独立成字段 | K10 K12 K15 K16 K17 |
| 对得齐 | 同形强合并，或同一对象两个节点 | `norm_key` 同 type 唯一；对齐必须走决策记录；`instance` 级默认不合并 | K08 K19 K20 K33 |
| 证据 | 引文是改写/拼接/翻译过的 | quote 必须是该段落的**连续子串**（只允许空白归一）；普通边只允许单篇证据 | K05 K18 |
| 查询 | 图谱好看但问不出真问题 | ≥3 条真执行查询；答案带证据；"无法确定"必须显式 | K21 K29 |

---

## 2. 为什么把"机械可判"和"只能人工判断"分开

`kg_verify.py` 只判**能在文本上判的**东西：子串是否连续、id 是否存在、集合是否唯一、枚举是否合法、
数字是否出现在引文里、否定/情态标记是否与字段一致。它**不判**：

- 这条边在语义上是否真的成立；
- 这次合并/不合并是否在生物学上正确；
- 摘得够不够细、覆盖得够不够全。

把这些混在一起是最常见的失分点：一个"overall 0.98"的分数会让人以为语义正确率是 98%。
所以 `verification.json` 里明确写 `overall_kind="mechanical_ratio"`，并在 `human_only[]` 列出四项
必须人工看的东西；`verify_report.md` 也有同样的"只能人工判断"一节。

---

## 3. 实体对齐的判据体系

### 3.1 `basis` 每个值什么时候用

| basis | 含义 | 典型触发 |
|---|---|---|
| `exact_string` | 逐字相同 | `NLRP3` vs `NLRP3` |
| `case_only` | 只差大小写 | `HeLa` vs `hela` |
| `hyphenation` | 只差分隔符 | `CRISPR-Cas9` vs `CRISPR/Cas9` |
| `plural` | 只差单复数 | `BMDM` vs `BMDMs` |
| `greek_variant` | 希腊字母写法差异 | `NF-κB` vs `NF-kB` |
| `abbreviation` | 一个是另一个的缩写 | `LFB` vs `Licoflavone B` |
| `same_definition` | 包含关系且有定义语境 | `Cas9` ⊂ `CRISPR-Cas9` |
| `same_identifier` | 同一登记号 | 同一 ATCC/RRID |
| `synonym` | 同义写法（需人工确认） | 学名 vs 通用名 |
| `different_referent` | **不同对象** | 同缩写不同展开；不同细胞/不同实现 |
| `different_level` | 层级不同 | 蛋白 vs 复合体；类型 vs 实例 |
| `different_condition` | 条件不同 | 不同剂量/时长/体系 |
| `different_dataset` | 数据集不同 | 各自"公开队列" |
| `different_organism` / `different_strain` | 物种/品系不同 | BALB/c vs C57BL/6J |
| `ambiguous_surface` / `insufficient_evidence` | 判不了 → 不合并 | 泛指术语、缺目录号 |

### 3.2 为什么 `instance` 级默认不合并

两篇各自实验室的 HeLa 培养物是两个物理样品；各自的模型检查点是两个模型实例；各自的"public cohort"
是两份数据。这些在名字上完全一样，合并会直接把两篇的实验条件当成同一体系。
所以 `kg_align.looks_like_instance()` 在名字含 `ATCC`/`RRID`/`CVCL`/`lot`/`batch`/`passage`/`P12`
这类标记时把节点升为 `instance`，并交给 K20 卡住"跨篇出现但没有合并依据"的情形。

### 3.3 缩写展开冲突怎么检

`kg_align.acronym_map()` 在每篇里抓两种写法：`Full Name (ABC)` 与 `ABC (Full Name)`。
`_acro_conflict()` 比对同一缩写在两篇里的展开集合：**有交集才算一致，交集为空判 `different_referent`**。

`_is_acronym_of()` 判"short 是不是 long 的缩写"，规则刻意收紧：全大写、2–8 字符、
**至少两个字母**、长名只取**字母开头**的词的首字母。收紧的原因是个真实 bug：
早期版本把 `1 µM` 判成 `15 min` 的缩写（取首字母时把数字算进去了），会造出一条假的合并决策。

### 3.4 不强迫合并

`kg_align` 的输出分两栏：`decisions`（机械可判的自动结论）与 `needs_review`（必须人工裁定）。
泛指术语（`cells`/`mice`/`medium`/`protein`…）即使同形也不自动合并——缺少可区分的指称
（品系、目录号、批次），强行合并就是"错误合并"。

---

## 4. 为什么普通边只允许单篇证据

题面第 11–12 条：**不得把不同论文的条件、样本和数值结果合成一个结论**。
一条普通边如果同时引用两篇的证据，读者无法判断这条边的真值依赖哪一篇；
更糟的是它会在数值层面把两篇"平均"成一个结论。

所以 K18 规定：普通边的 `evidence[].source_id` 必须唯一。
跨篇只能两条路：

1. `contradicts`（唯一允许跨篇证据的普通谓词）——两篇结论相反；
2. **两条边 + 一个对齐决策**——先用 `same_as` 或类型级共享节点把概念对齐，再各自成边。

查询层再补一道：跨篇结果一律 `fused=false`，按论文分列（`metric_split` 模板显式返回该字段）。

---

## 5. id 的确定性分配

`assign_node_ids` 按 `(type, norm_key, name)` 排序编号 `N001…`；`assign_edge_ids` 按
`(subject_id, predicate, object_id)` 编号 `E001…`；决策按 `(action, left.name, right.name)`。

为什么重要：同一份输入重跑必须产出同一份 id。否则"引用 `N012`"这句话在两次运行里指不同东西，
diff 无法比对，人工复核会失效。K30 会检查编号顺序是否与排序一致。

---

## 6. 与"让模型通读全文抽三元组"的差异（可验证的部分）

| 差异 | 怎么验证 |
|---|---|
| 每条边都能定位到 JATS 段落 id + 连续原文 | 把 quote 拿去 `paragraphs.jsonl` 里 `find`，命中率应为 100%（K05） |
| 数值不是"记得的"，是引文里的 | K17 检查名称/限定里的数字是否出现在证据中 |
| 否定/情态不丢 | K15 比对 `polarity`/`modality` 与 evidence[0] 的否定/情态标记 |
| 合并不是默认动作，是带依据与风险的决策 | `alignment.decisions[]` 每条有 `basis`/`evidence`/`reason`/`risk` |
| 跨篇不像数值那样被"平均" | K18 + `fused=false` |
| 状态不能被高报 | K23 + `kg_assemble` 的 mtime 检查 |

这些都不依赖"相信我"——跑一遍 `kg_verify.py` 就能复现。

---

## 7. 候选句层的作用（为什么不直接让模型读全文）

`kg_candidates.py` 先把"承载关系/数值/条件"的句子挑出来，并给每句标上：谓词线索族、数字、
否定词、情态词、句子里的实体候选。作用有三：

1. **省 token**：900 秒 / 64 次请求下，读 311 个候选句比读 66 整段更划算（真实 fixture 实测）；
2. **可复现的下限**：模型预算耗尽时，`kg_build.py` 仍能产出有证据的骨架图；
3. **对齐原料**：`entities.json` 里 `cross_paper=true` 的条目就是跨篇对齐的候选集。

代价是候选层会漏（同义改写、跨句指代）与多（泛词），所以它只提供原料，判断在图上做。
