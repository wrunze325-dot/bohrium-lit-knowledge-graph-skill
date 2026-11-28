# USAGE — 操作手册

三条命令序列覆盖全部常见情形。所有命令都假设 Skill 装在 `/skills/weekly-skill`。

```bash
SKILL_DIR=/skills/weekly-skill
```

---

## 1. 标准评测流程（有 `case.json`）

```bash
WORK=/app/work; OUT=/app/output
mkdir -p "$WORK" "$OUT"

# ① 段落索引（一切证据的唯一来源）
python3 "$SKILL_DIR/scripts/kg_parse.py" --input /input --out "$WORK"

# ② 候选关系句 + 候选实体（省 token：先读它，不要通读全文）
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"

# ③ 跨篇对齐候选（自动决策 + needs_review）
python3 "$SKILL_DIR/scripts/kg_align.py" --work "$WORK"

# ④ 读 digest.md / candidates.md / alignment.json，写 $WORK/graph.json
#    形状见 resources/graph_schema.json；示例见 examples/graph.example.json

# ⑤ 机械核验（0=pass 1=partial 2=fail），按 verify_report.md 修到 blocking 清零
python3 "$SKILL_DIR/scripts/kg_verify.py" --work "$WORK"

# ⑥ 查询：先自动拟题，再真跑
python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK" --propose
python3 "$SKILL_DIR/scripts/kg_query.py" --work "$WORK"

# ⑦ 导出（CSV / GraphML / DOT / queries.md）
python3 "$SKILL_DIR/scripts/kg_export.py" --work "$WORK" --out "$OUT"

# ⑧ 最终核验（此时才能看到导出件，K31/K32 才有意义）
python3 "$SKILL_DIR/scripts/kg_verify.py" --work "$WORK"

# ⑨ 组装 result.json + report.md + artifacts_manifest.json
python3 "$SKILL_DIR/scripts/kg_assemble.py" --work "$WORK" --out "$OUT" --case /input/case.json
```

产出：`$OUT/result.json`（唯一机器入口）、`graph.json`、`queries.json`、`nodes.csv`、`edges.csv`、
`evidence.csv`、`evidence.jsonl`、`graph.graphml`、`graph.dot`、`queries.md`、`report.md`、`result.md`、
`verification.json`、`verify_report.md`、`artifacts_manifest.json`、`candidates.md`、`digest.md`、
`parse_summary.json`、`alignment.json`。

> **顺序纪律**：`kg_verify.py` 的**最后一次**必须在 `kg_assemble.py` 之前跑。
> `kg_assemble.py` 会比对 `verification.json` 与 `graph.json` 的 mtime；核验件更旧（或缺失）时
> 把 `status` 压到 `partial` 并写一条 `verification_stale` 到 `uncertainties`。

---

## 2. 只有两篇论文 JSON、没有 `case.json`

`kg_parse.py` 不强制要 `case.json`：

```bash
python3 "$SKILL_DIR/scripts/kg_parse.py" --input /path/to/papers --out "$WORK"
```

- 文件按别名表自动识别（`material.json` / `primary-material.json` / `secondary-material.json` /
  `corpus-manifest.json` / `case.json` / `task.md` / `*publisher*.xml`）；
- 没有 `case.json` 时 `case_id` 取 `corpus.json` 的值（来自 manifest 或材料文件），
  仍为空则在 `result.json` 里写 `null` 并在 `uncertainties` 记 `missing_field`；
- 没有 `corpus-manifest.json` 时，`sha256` 用**实际文件哈希**填充，`sha_ok=null`（不假装校验过）；
- 材料字段名不同也能读：段落列表可为 `paragraphs`/`paras`/`body`/`sections[].paragraphs`，
  段落 id 可为 `paragraph_id`/`para_id`/`id`/`pid`，正文可为 `text`/`content`/`value`/`body`。

---

## 3. 预算紧张：先出骨架图，再补

```bash
python3 "$SKILL_DIR/scripts/kg_parse.py"      --input /input --out "$WORK"
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_align.py"      --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_build.py"      --work "$WORK" --force   # 机械骨架图
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK" --propose
python3 "$SKILL_DIR/scripts/kg_query.py"      --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_export.py"     --work "$WORK" --out "$OUT"
python3 "$SKILL_DIR/scripts/kg_verify.py"     --work "$WORK"
python3 "$SKILL_DIR/scripts/kg_assemble.py"   --work "$WORK" --out "$OUT" --case /input/case.json
```

骨架图的每条边都有原文证据，但**方向可能是错的**（按句中实体的出现顺序配对）。
所以 `kg_build.py` 把 `status` 写成 `partial`，`status_reason` 写明"骨架图"。
补完之后用自己写的 `graph.json` 覆盖（`kg_build.py` 默认不覆盖已有文件，需 `--force`）。

---

## 4. 脚本参考

| 脚本 | 参数 | 读 | 写 | 退出码 |
|---|---|---|---|---|
| `kg_parse.py` | `--input --out [--max-digest-paras]` | `/input/*` | `paragraphs.jsonl` `corpus.json` `anchors.csv` `digest.md` `parse_summary.json` | 0 成功 / 2 解析出 0 段 |
| `kg_candidates.py` | `--work [--max-sent-chars --min-sent-chars]` | `paragraphs.jsonl` | `candidates.jsonl` `candidates.md` `mentions.jsonl` `entities.json` `cand_summary.json` | 0 / 2 无段落 |
| `kg_align.py` | `--work [--min-jaccard]` | `paragraphs.jsonl` + `graph.json` 或 `entities.json` | `alignment.json` | 0 / 2 无段落 |
| `kg_build.py` | `--work [--force --min-mentions --max-nodes --max-edges]` | 上面几个 + `alignment.json` | `graph.json`（已存在时需 `--force`） | 0（已存在也返回 0）/ 2 缺输入 |
| `kg_verify.py` | `--work [--case --graph --queries]` | `paragraphs.jsonl` `corpus.json` `graph.json` `queries.json` `alignment.json` | `verification.json` `verify_report.md` | **0 pass / 1 partial / 2 fail** |
| `kg_query.py` | `--work [--propose --max-queries]` | `graph.json` `paragraphs.jsonl` `queries_spec.json` | `queries_spec.json`（propose）`queries.json` | 0 / 2 无图 |
| `kg_export.py` | `--work --out [--case]` | `graph.json` `queries.json` | `nodes.csv` `edges.csv` `evidence.csv` `evidence.jsonl` `graph.graphml` `graph.dot` `queries.md` `artifacts_manifest.json` | 0 / 2 无 graph |
| `kg_assemble.py` | `--work --out [--case]` | 上面全部 + `verification.json` | `result.json` `report.md` `result.md` `artifacts_manifest.json`（+ 复制中间件） | 0（状态体现在 `result.status`） |
| `kg_selftest.py` | `[--out --report --keep]` | 无（内置合成语料） | 自测报告 JSON | 0 全过 / 1 有失败 |
| `kg_jats.py` | `kg_jats.py <xml> [source_id]` | JATS XML | stdout 摘要 | 0 |

`kg_verify.py` 的退出码就是交付判据：`0` 才可以写 `status="success"`。

---

## 5. 常见操作

### 补一个节点

在 `graph.json` 的 `nodes[]` 里加一条（`node_id` 可留空，跑 `kg_export.py` 前用
`K.assign_node_ids` 重新编号；或直接按 `(type, norm_key)` 排序手工编号）：

```json
{"type": "method", "name": "RNA-seq", "norm_key": "rna-seq", "level": "type",
 "aliases": [], "mentions": [
   {"source_id": "P2", "paragraph_id": "Par18",
    "quote": "<该段逐字连续片段，≥20 字符>", "surface": "RNA-seq"}],
 "papers": ["P2"], "attrs": {}, "status": "asserted"}
```

`quote` 必须从 `paragraphs.jsonl` 里**复制**，不要手打。

### 补一条边

```json
{"subject_id": "N003", "predicate": "uses_method", "object_id": "N017",
 "polarity": "affirm", "modality": "asserted",
 "qualifiers": {"scope": null, "conditions": null, "comparator": null,
                "dataset": null, "units": null, "other": null},
 "evidence": [{"source_id": "P2", "paragraph_id": "Par18", "quote": "…",
               "support": "direct", "strength": "direct",
               "covers": ["subject", "predicate", "object"]}],
 "papers": ["P2"], "status": "asserted",
 "confidence": {"level": "high", "basis": "direct_quote", "reason": "原文直接陈述"}}
```

改完用 `kg_lib.assign_edge_ids(edges)` 重新编号，或保证 `(subject_id, predicate, object_id)` 字典序。

### 改对齐决策

`graph.json` 的 `alignment.decisions[]` 优先级高于 `work/alignment.json`。
每条的硬要求：`action` ∈ merge/keep_separate、`basis` 非空且在枚举内、`evidence` 两侧各自可回原文
（`merge` 必须跨两篇）。

### 加一条自定义查询

写 `$WORK/queries_spec.json`：

```json
{"schema": "litkg/queries_spec/v1", "queries": [
  {"query_id": "Q1", "kind": "template", "template": "keyword",
   "question": "原文里哪些段落同时提到 ponatinib 与 IL-1β？",
   "params": {"terms": ["ponatinib", "IL-1β"]}},
  {"query_id": "Q2", "kind": "template", "template": "neighbors",
   "question": "以 NLRP3 为中心两跳内有什么？", "params": {"start_node": "NLRP3", "hops": 2}},
  {"query_id": "Q3", "kind": "template", "template": "metric_split",
   "question": "IL-1β 在两篇里各自报告成什么？", "params": {"term": "IL-1β"}}
]}
```

然后 `kg_query.py --work "$WORK"`（不带 `--propose`，否则会覆盖你的 spec）。
模板清单：`shared_concept` `compare_shared_task` `method_provenance` `metric_split`
`contradictions` `limitations` `neighbors` `keyword` `alignment_report`。

---

## 6. 5 分钟上手清单

1. `kg_parse.py` → 看 `parse_summary.json` 的 `papers`/`paragraphs`/`failures`。
2. 读 `digest.md` 的章节表，确认哪几节要抽。
3. `kg_candidates.py` → `cand_summary.json` 的 `cross_paper_entities` 就是对齐原料。
4. `kg_align.py` → `alignment.json` 的 `needs_review` 逐条裁定。
5. 写 5~8 个节点 + 3~5 条边就能先落盘一版；`kg_verify.py` 会给下一步修什么。
6. blocking 清零后跑查询、导出、组装。
7. 最后看一眼 `report.md` 的"跨篇实体对齐"表：3 组 `keep_separate` 是否都写了风险。
