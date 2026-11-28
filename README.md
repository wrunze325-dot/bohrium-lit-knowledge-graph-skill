# lit-knowledge-graph — 把论文变成"每条节点和边都能回原文"的文献知识图谱

从一两篇真实论文的正文里抽出**实体**与**受控关系**，把每条节点和每条边绑定到组织方的
**JATS 段落 id** 与**连续原文**，跨篇做实体对齐并**明确记录哪些能合、哪些绝不能合**，
最后在图谱上**真跑查询**（含"无法确定"的回答），产出可被 Gephi/NetworkX 打开、可被人复核的图谱。

这不是"让模型读完写一段关系描述"，而是**带证据的抽取 + 机械核验**。

## 30 秒上手

```bash
SKILL_DIR=/skills/weekly-skill; WORK=/app/work; OUT=/app/output
python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /input --out "$WORK"   # ① 段落索引（锚点唯一来源）
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"                 # ② 候选句 + 候选实体
python3 "$SKILL_DIR/scripts/kg_align.py"      --work "$WORK"                 # ③ 跨篇对齐候选 + 依据
#    读 $WORK/digest.md 与 candidates.md，写 $WORK/graph.json（形状见 resources/graph_schema.json）
python3 "$SKILL_DIR/scripts/kg_verify.py"     --work "$WORK"                 # ④ K01–K33 机械核验
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK" --propose       # ⑤ 自动拟查询
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK"                 #    真跑
python3 "$SKILL_DIR/scripts/kg_export.py"     --work "$WORK" --out "$OUT"    # ⑥ CSV/GraphML/DOT
python3 "$SKILL_DIR/scripts/kg_verify.py"     --work "$WORK"                 # ⑦ 最终核验
python3 "$SKILL_DIR/scripts/kg_assemble.py"   --work "$WORK" --out "$OUT" --case /input/case.json
```

评测环境：Skill 装在 `/skills/weekly-skill`，输入 `/input`，工作区 `/app/work`，产物写 `/app/output/result.json`。
预算 64 次模型请求 / 900 秒 / 单次 16384 tokens —— **先把 partial 落盘，再迭代**。

## 它挡住的四个失败模式

| 失败模式 | 具体表现 | 本 Skill 的机制 |
|---|---|---|
| 抽得不准 | 实体是模型凭常识补的概念，原文里找不到 | 节点名必须出现在它自己的 mention 里（K27）；mention 必须能回到真实段落（K04/K26） |
| 连得不对 | 共现当关系、转述当发现、相关写成因果、方向写反 | 18 个受控谓词 + 固定方向（K10/K12）；否定/情态/条件保真（K15/K16）；`correlates_with` 不得写成 `causes` |
| 对不齐 | 同一个东西两个节点，或同名不同指被强行合并 | `norm_key` 同 type 内唯一（K08）；17 个对齐依据 + **`keep_separate` 是正式产出**（K19）；`instance` 级默认不跨篇合并（K20） |
| 查不到、回不去 | 图谱画得好看但问不出真问题，或答了指不回原文 | ≥3 条**真执行**查询（K21）；每条答案带证据；"无法确定"必须显式作答（K29） |

## 三件我特意做成"机器可查"的事

1. **一条普通边只能有一篇论文的证据**（K18）。跨篇只能是 `contradicts`，或"两条边 + 一个对齐决策"。
   两篇的条件/样本/数值**不允许**合成一个结论——跨篇查询一律 `fused=false`，按论文分列。
2. **`keep_separate` 与 `merge` 同等重要**（K19/K20）。同名不同指（不同品系、不同缩写展开、
   蛋白 vs 复合体、不同细胞体系）必须给出不合并的依据与风险。
3. **状态只能被核验压低，不能被抬高**（K23 + assemble 的 mtime 检查）。
   改了图没重验 → `verification_stale` → `status` 自动压到 `partial`。

## 文件

| 路径 | 作用 |
|---|---|
| `SKILL.md` | 本体：读输入的顺序、五层纪律、落盘顺序、K 表、异常处理、限制 |
| `scripts/kg_parse.py` | 解析 `/input` → 段落索引（`paragraphs.jsonl` / `corpus.json` / `anchors.csv` / `digest.md`） |
| `scripts/kg_jats.py` | JATS XML → 段落（用于 `secondary-publisher.xml` 交叉核对；纯标准库） |
| `scripts/kg_candidates.py` | 候选关系句 + 候选实体提及（无模型也能跑） |
| `scripts/kg_align.py` | 跨篇对齐：候选、自动决策、`needs_review`、缩写展开冲突检测 |
| `scripts/kg_build.py` | 骨架图（预算耗尽时的诚实下限，每一条都有原文证据） |
| `scripts/kg_verify.py` | K01–K33 机械核验（0=pass / 1=partial / 2=fail） |
| `scripts/kg_query.py` | 9 个查询模板 + 执行器（自动拟题或执行自定义 spec） |
| `scripts/kg_export.py` | `nodes.csv`/`edges.csv`/`evidence.csv`/`graph.graphml`/`graph.dot`/`queries.md` |
| `scripts/kg_assemble.py` | 按 `output_contract` 组装 `result.json` + 人读报告 + 产物清单 |
| `scripts/kg_selftest.py` | 内置合成语料的全链路自测 + 27 种缺陷注入 + XML 交叉核对 3 例 |
| `resources/` | 实体类型（12）、关系词表（18）、字段字典、图谱 schema、证据规范、查询模板、结果模板 |
| `examples/` | **合成**示例（虚构作者/数值），演示节点、边、对齐决策、查询长什么样 |
| `docs/` | `USAGE` 操作 · `METHOD` 方法 · `QA` 核验口径 · `LIMITS` 限制 |
| `tests/selftest_report.json` | 最近一次自测快照（51/51） |

## 本地验证（**不是**平台成绩）

- `scripts/kg_selftest.py`（内置合成语料，不读 `examples/`）：**51/51**
  = 16 项正向链路 + 27 种缺陷注入（每种都断言被**指定的 K 编号**抓到）+ 8 项健壮性
  （输入形状变体、空输入、缺 graph、陈旧核验、导出拒绝半成品、XML 交叉核对 3 例）
  （输入字段名变体、空输入、缺 graph、陈旧核验、导出拒绝半成品）。
- 两篇**真实开放获取**论文（Europe PMC 全文本 JATS XML，非合成）：
  - `PMC13629504` · Immunobiology 2026 · `10.1016/j.imbio.2026.153241` · CC BY-NC-ND 4.0 · 31 段
  - `PMC13739966` · Human Cell 2026 · `10.1007/s13577-026-01456-3` · CC BY 4.0 · 35 段
  - 结果：**25 节点 / 20 边 / 10 条对齐决策（7 合并 + 3 明确不合并）/ 6 条查询（其中 3 条给出
    "无法确定"）/ 机械核验 **33/33 pass**（`mechanical_overall=1.0`，blocking/major/minor 全 0）/
    `result.json` status=`success`，`contract_mapping` 11 个键全部满足**。

以上都是**本机本地运行结果，不是平台案例成绩**；平台案例由组织方提供，与本仓库无关。

## 边界与依赖

- Python ≥3.9，**只用标准库**（`xml.etree` 解析 JATS，不依赖 lxml/pymupdf）。无网络、无模型 API 调用
  （模型由调用本 Skill 的 Agent 提供）。
- 位置口径 = **JATS 段落 id**。本数据包没有 PDF 页码，产物里也不出现页码。
- 不提供/不推断：图像像素、补充材料、底层临床或实验数据里的数值。
- 语义是否真的成立（这条边对不对、这次合并对不对）**机器不判**，见 `docs/QA.md`。
- 扫描件/无文字层、段落解析为 0、材料哈希不符 → 如实 `failed`/`partial` 并写原因，不编内容。

## 示例的诚实声明

`examples/` 里的两篇短文是**合成**的（虚构作者 `Ann Synthetic` / `Bob Synthetic`、虚构数值、
段落 id 形如 `abs-p1`），只用于演示字段怎么填、决策怎么写。
**它不是平台案例，也不是任何案例的结果。**

## 版本

`1.0.0`。词表变更需同时改 `scripts/kg_lib.py` 与 `resources/entity_types.json` /
`resources/relation_vocabulary.json`，否则 K09/K10 会判失败。回归：`python3 scripts/kg_selftest.py`。
