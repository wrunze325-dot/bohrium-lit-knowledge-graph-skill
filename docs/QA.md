# QA — 核验口径

`kg_verify.py` 产出 `verification.json`（机器）与 `verify_report.md`（人读）。
退出码：**0 = pass / 1 = partial / 2 = fail**。判据是 blocking 是否清零。

- `mechanical_overall` = 通过项 / 总项，`overall_kind = "mechanical_ratio"`。
  **它是机械核验通过率，不是图谱语义正确性的概率。**
- blocking 未清零 → `status="fail"`；只有 major 未清零 → `partial`；都没有 → `pass`。

---

## 1. K01–K33 逐条

### blocking（不修不得 success）

| 编号 | 查什么 | 判据 |
|---|---|---|
| K01 | 输入可解析 | `paragraphs.jsonl` 非空 **且** `graph.json` 有 `nodes` 数组 |
| K02 | `case_id` 一致 | `graph.case_id == corpus.case_id`；给了 `--case` 时还要求与 `case.json` 一致 |
| K03 | 来源与哈希 | 引用的 `source_id` ∈ `corpus.papers[]`；`sha_ok != false` |
| K04 | 段落 id 存在 | `(source_id, paragraph_id)` 必须在 `paragraphs.jsonl` 的键集合里 |
| K05 | quote 连续 | 空白归一后，`quote` 是那一段的**子串**（`str.find >= 0`） |
| K07 | 每节点有证据 | 至少一条 mention 同时具备 `source_id`/`paragraph_id`/`quote` |
| K08 | norm_key 唯一 | 同 `type` 下 `norm_key`（缺省由 `name` 现算）不得重复；`node_id` 不得重复 |
| K09 | 类型合法 | `type` ∈ 12 个受控 id |
| K10 | 谓词合法 | `predicate` ∈ 18 个受控 id |
| K11 | 端点存在 | `subject_id`/`object_id` 都在 `nodes` 里 |
| K14 | 无重复三元组 | 同一 `(s,p,o)` 只能出现一次，除非后者有 `dup_of` |
| K18 | 单篇证据 | 非 `contradicts`/`same_as` 的边，`evidence[].source_id` 集合大小必须为 1 |
| K19 | 对齐决策合格 | `action` ∈ {merge, keep_separate}；`basis` 非空且全在枚举内；`evidence` 每条可回原文；`merge` 必须跨两篇 |
| K21 | 查询合格 | ≥3 条；`executed is True`；`answer` 非空；`nodes`/`edges` 真实存在；`evidence` 非空 |
| K23 | 状态诚实 | `status="success"` 时必须有节点、且 blocking 为空；`partial`/`failed` 直接通过 |
| K24 | 可序列化 | `graph.json`/`queries.json` 能 `json.dumps` 往返；graph 顶层必须有 `schema`/`case_id`/`nodes`/`edges` |
| K26 | 不编造段落 | mention 的 `(source_id, paragraph_id)` 不存在即失败（与 K04 同意图，单独计便于定位） |

### major

| 编号 | 查什么 | 判据 |
|---|---|---|
| K06 | quote 长度 | 空白归一后 < 20 字符 |
| K12 | 方向/类型 | `kg_lib.relation_allowed(predicate, subj_type, obj_type)` |
| K13 | 自环 | `subject_id == object_id` |
| K15 | 否定/情态 | 只看 `evidence[0]`：含否定线索而 `polarity=affirm` 且 `qualifiers.other` 也无否定 → 失败；含情态线索而 `modality=asserted` → 失败 |
| K16 | 条件保真 | `qualifiers.scope/conditions/population/time` 长度 ≥8 的字符串必须在该边的证据并集里出现 |
| K17 | 数字保真 | 端点名称里的数字 token（≥2 位）与 `qualifiers.comparator/dataset` 必须出现在证据或该节点自己的 mention 里 |
| K20 | instance 不跨篇误合 | `level="instance"` 且 `papers` 多篇，却没有对应的 `merge`（`level=instance`）决策 → 失败 |
| K22 | 覆盖度 | 任务/默认要求的实体类型缺失，或关系类型 < 4 种 |
| K25 | 冲突一致 | `conflicts[].refs` 每条都必须是已存在的边/节点，且其 `status="conflicted"` |
| K27 | 名称可回溯 | 节点 `name` 或某个 `aliases[].surface` 出现在它的 mention 并集；否则退化为"任一 >2 字符的词出现" |
| K28 | 论文归属 | `papers ⊆ {mention.source_id}` |
| K29 | 未报告项显式 | 至少一条查询的 `undetermined` 非空 |
| K30 | 确定性 | 节点 id 递增，且其 `(type, norm_key)` 序列按字典序 |

### minor

| 编号 | 查什么 |
|---|---|
| K31 | `--out` 下存在 `nodes.csv`/`edges.csv`（未跑 export 时提示） |
| K32 | `--out` 下存在 `report.md` |
| K33 | 跨篇多别名的节点有对应合并/不合并决策 |

---

## 2. 已知误判边界（正常写法也会被标出来）

| 情形 | 会被哪条标 | 为什么接受 |
|---|---|---|
| 跨句才成立的边（结论在下一句） | K27 可能标"名称不在证据里" | 这是"最小充分"的代价：宁可要求证据自足，也不要跨句拼接 |
| 中文断言里的数字（全角） | K17 可能标 | `numbers()` 只认 ASCII 数字，全角数字需在 evidence 里以原文形式出现 |
| 多证据边的第二、三条含否定 | K15 不查（只看 `evidence[0]`） | 多证据常来自不同句；用"任意一条含 may"要求整条边 hedged 会误伤 `contradicts` 这类边 |
| `qualifiers` 里写了自己概括的短语 | K16 标 | 这是故意的：条件必须能回原文，不能自己改写 |
| 节点名是"最短可辨识写法"而非原文全称 | K27 标 | 用 `aliases` 给出原文写法即可通过 |
| `kg_build.py` 的骨架图 | 多条 major | 骨架图按句中顺序配对，方向可能错；它在 `status_reason` 里已声明是骨架图 |

---

## 3. 机器判不了的（必须人看）

1. 实体是否真的对应论文里的科研对象（而不是模型凭常识补全的概念）。
2. 关系语义是否被正确理解（共现/综述转述/推测是否被当成直接证据）。
3. 跨篇合并是否在语义/生物学上成立（脚本只能查证据与写法，判不了指称）。
4. "无法确定"的判断是否恰当——该不该判不确定、补法是否现实。

`verification.json` 的 `human_only[]` 就是这四条。

---

## 4. 如何复现

```bash
python3 scripts/kg_verify.py --work /app/work          # 写 verification.json + verify_report.md
echo $?                                                # 0/1/2
python3 - <<'PY'
import json
v = json.load(open('/app/work/verification.json', encoding='utf-8'))
print(v['status'], v['counts'], v['checks_passed'], '/', v['checks_total'])
for c in v['checks']:
    if c['status'] == 'fail':
        print(c['code'], c['level'], c['message'][:120])
PY
```

期望结构：

```json
{"schema": "litkg/verification/v1", "status": "pass|partial|fail",
 "counts": {"blocking": 0, "major": 0, "minor": 0},
 "checks_total": 33, "checks_passed": 33, "mechanical_overall": 1.0,
 "overall_kind": "mechanical_ratio",
 "blocking_failures": [], "major_failures": [], "minor_failures": [],
 "checks": [{"code": "K01", "level": "blocking", "status": "pass", "message": "...",
             "where": null, "how_to_fix": null}],
 "human_only": ["..."]}
```

---

## 5. 自测覆盖

`scripts/kg_selftest.py` 的 48 个用例里，**27 个是缺陷注入**，每个都断言"被指定的 K 编号抓到"：

`K02 K04 K05 K06 K07 K08 K09 K10 K11 K12 K13 K14 K15(×2) K16 K17 K18 K19 K20 K21(×2) K23 K24 K25 K27 K28 K29`

另外 5 个健壮性用例：输入字段名变体、空输入（rc=2）、缺 `graph.json` 时 assemble 诚实 `failed`、
缺 `graph.json` 时 export 拒绝半成品（rc=2）、核验陈旧时 status 被压低。

未覆盖的 K 编号：K01/K03（需要构造真实解析失败与环境依赖）、K22/K26/K30/K31/K32/K33
（在正向链路里以"通过"形式覆盖，没有专门的注入用例）。这是已知的覆盖缺口。
