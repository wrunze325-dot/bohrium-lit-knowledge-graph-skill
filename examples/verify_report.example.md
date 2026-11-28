<!-- 示例说明：本文件是**合成示例**在 export + assemble 之后的最终核验快照。
     若在 assemble 之前跑 verify，K32（report.md 未生成）会是一个 minor，
     此时显示 32/33 —— 那是流程顺序提示，不是数据错误。 -->

# 机械核验报告 — PASS

- case_id: `kg-selftest-001`
- 通过：**33/33**（机械通过率 `1.0`，`overall_kind=mechanical_ratio`）
- blocking 未过：**0**；major 未过：**0**；minor：0

> `overall_kind=mechanical_ratio` 表示这是**机械核验通过率**，不是图谱正确的概率。

全部 blocking 与 major 通过。

## blocking（必须修，否则不得 success） — 0 项

（无）

## major（修不完就在 status_reason 写明） — 0 项

（无）

## minor — 0 项

（无）

## 通过项

| 编号 | 说明 |
|---|---|
| K01 | 段落 13 条；节点 17 个 |
| K02 | case_id corpus=kg-selftest-001 graph=kg-selftest-001 |
| K03 | 来源 ['P1', 'P2']；哈希一致 |
| K04 | 段落 id 不存在的引用 0 处 |
| K05 | quote 不是该段落的连续子串 0 处 |
| K06 | quote 过短（<20 字符）0 处 |
| K07 | 0 个节点没有可回溯 mention |
| K08 | 同 type 下 norm_key 重复 0 组（应合并为一个节点） |
| K09 | 非法实体类型 0 个 |
| K10 | 非法 predicate 0 条 |
| K11 | 边端点不存在 0 条 |
| K12 | 方向/类型不合法 0 条 |
| K13 | 自环 0 条 |
| K14 | 重复三元组 0 条（需 dup_of 指向首条） |
| K17 | 数字/限定值在证据里找不到 0 处 |
| K15 | 否定/情态未保真：polarity 0 条、modality 0 条 |
| K16 | 限定条件在证据里找不到 0 处 |
| K18 | 0 条普通边把两篇论文的证据混在一起 |
| K19 | 对齐决策不合格 0 处（共 2 条） |
| K20 | 0 个实例级节点跨篇出现但没有合并依据 |
| K21 | 查询不合格 0 处 |
| K29 | 至少一条查询给出了『无法确定』项 |
| K22 | 实体类型缺 []；关系类型 9 种 ['associated_with', 'contradicts', 'decreases', 'has_limitation', 'measures', 'reports_value', 'supports', 'uses_material', 'uses_method'] |
| K23 | success 且 blocking 清零 |
| K24 | 可稳定序列化/解析 |
| K25 | 冲突记录不一致 0 处 |
| K26 | 引用了不存在的段落 id 0 处 |
| K27 | 节点名在其 mention 中找不到 0 个 |
| K28 | 0 个节点的 papers 超出其 mention 覆盖范围 |
| K30 | 节点 id 顺序与 (type,norm_key) 排序一致 |
| K31 | 导出件齐全 |
| K32 | report.md 存在 |
| K33 | 0 个跨篇多别名节点没有对应合并依据 |

## 只能人工判断（脚本不判）

- 实体是否真的对应论文里的科研对象（而不是模型凭常识补全的概念）
- 关系语义是否被正确理解（共现/综述转述/推测是否被当成直接证据）
- 跨篇合并是否在生物学/语义上成立（脚本只能查证据与写法，判不了指称）
- 『无法确定』的判断是否恰当

