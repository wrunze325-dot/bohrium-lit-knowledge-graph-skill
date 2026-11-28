# LIMITS — 限制与边界

## 1. 数据边界（来自题面，不可越过）

1. **位置口径是 JATS 段落 id**，不是 PDF 页码。本数据包**没有 PDF 页码**，产物里也不出现页码；
   不得把自建的页面序号称作"原 PDF 页"。
2. 本包**不提供**图像像素、补充附件、底层临床或实验数据；**不推断**其中的数值。
   图注没写的趋势不构成证据。
3. 正文行内公式/上下标已被线性化；原始 `secondary-publisher.xml` 留供核对，
   脚本只在 `kg_parse.py` 里做交叉核对，**不一致不擅自改正文**（写进 `uncertainties`/`conflicts`）。
4. **只有同篇多种文件格式不算跨篇证据**。`material.json` 与 `primary-material.json` 重同一篇时，
   它们的段落不算"两篇"。
5. 相同通用方法/材料术语**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件。
   这一点由 `instance` 级与 K20/K18 挡，但挡不住"两篇都写 HeLa 而实际是不同批次"——那需要目录号/批号，
   原文常不给。

## 2. 方法边界

| 不做 | 说明 |
|---|---|
| 机器判语义 | 脚本只判子串、id、枚举、数字、否定/情态标记；边是否真成立、合并是否真正确，必须人工看 |
| 抽取"完备性" | 同一段话可以合法抽成 3 条或 6 条边；覆盖是否够取决于任务，不是规则能定的 |
| OCR / 图像理解 | 没有 OCR 后端；扫描件、图片表格、图内趋势都不处理 |
| 在线核验 | DOI 只查格式，不联网确认论文存在、是否撤稿、是否预印本更新版 |
| 评价论文对错 | 只记录作者报告了什么；不重算实验、不判断结论是否为真 |
| 自动裁决冲突 | 源内矛盾一律保留为 `conflicts[]` + `status="conflicted"`，不替作者选边 |

## 3. 工程边界

- **依赖**：Python ≥3.9，**只用标准库**（`xml.etree` 解析 JATS）。无网络、无模型 API 调用；
  模型由调用本 Skill 的 Agent 提供。因此不存在"API key 缺失"这类失败模式。
- **预算**：评测环境 64 次模型请求 / 900 秒 / 单次响应 16384 tokens。
  脚本本身很轻：两篇真实论文（66 段）的 parse+candidates+align 在**百毫秒级**，
  完整 9 步端到端在本机实测 **3.3 秒**（合成语料自测另计，48 个用例约 10 秒）。
- **规模**：段落数与耗时线性；千段级语料仍在秒级。上限主要来自 `kg_candidates.py` 的正则扫描
  与 `kg_align.py` 的两两比较（O(n²)，n=实体候选数，脚本已按跨篇/类型过滤）。
  节点/边数量可通过 `kg_build.py --max-nodes/--max-edges` 限制。
- **内存**：全部数据在内存里（`paragraphs.jsonl` + `graph.json`），万段级以内无压力。

## 4. 已知未解决问题（诚实列出）

1. **骨架图的方向可能是错的**。`kg_build.py` 按句中实体出现顺序配 `(subject, object)`，
   只检查类型组合是否合法，不判断语义方向。所以它把 `status` 写成 `partial`，
   并在 `status_reason` 里声明"骨架图"。**不要**把骨架图直接当 `success` 交付。
2. **同一材料不同批次无法自动判别**。没有目录号/批号/传代信息时，两篇的"同名细胞系"在
   `type` 级会被共享（这是正确的），但"是否同一物理样品"无从判断——只能进 `uncertainties`。
3. **同义但不同写法识别不到**（非缩写、非大小写、非分隔符）。例如 `TNF-α` 与 `tumor necrosis
   factor alpha`、`BMDM` 与 `bone marrow-derived macrophage`：`norm_key` 不同、首字母匹配也不成立，
   需要 Agent 或人工在 `aliases` 里补上并给合并依据。
4. **`_is_acronym_of` 仍然可能误配**。已收紧到"全大写 + ≥2 字母 + 长名只取字母开头词"，
   但 `ABC` 这类三字母缩写在大语料里仍可能同时匹配到多个全称；这种情况会产生 `needs_review`，
   需要人裁定。
5. **否定/情态只查 `evidence[0]`**。多证据边的第二、三条里的否定不会被 K15 检查。
   这是为了避免误伤（多证据常来自不同句子），代价是需要人工看。
6. **K16 对"自己概括的条件"零容忍**。`qualifiers` 里写的短语必须能在原文找到；
   若任务要求把条件归一化（如"高剂量"），不能用 `qualifiers` 承载，要写成 `condition` 节点。

## 5. 维护

- **词表改动的联动**：`scripts/kg_lib.py` 的 `ENTITY_TYPES` / `RELATIONS` 是唯一真源；
  改完必须同步 `resources/entity_types.json` / `resources/relation_vocabulary.json`
  （它们只是文档镜像），否则 K09/K10 会判失败而文档在撒谎。
- **核验码改动**：新增 K 编号要同时改三处——`kg_verify.py` 的实现、
  `BLOCKING`/`MAJOR` 集合、本目录 `QA.md` 的表；`kg_selftest.py` 最好补一条注入用例。
- **版本**：`kg_lib.VERSION` 是唯一版本号来源（`SKILL.md` 与 `README.md` 里引用它）。
  改动用户可见行为 → 升 minor；改动数据契约（字段/枚举）→ 升 major 并在 `SPEC.md` 记 breaking。
- **回归**：`python3 scripts/kg_selftest.py` 必须 48/48；报告落到 `tests/selftest_report.json`。
  真实材料回归是两篇 Europe PMC OA 论文（`fixture/`），**不计入提交包**，只作本地验证。
