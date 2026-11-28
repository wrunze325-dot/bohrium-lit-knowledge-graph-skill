# examples — 合成示例（不是平台案例，也不是任何案例的结果）

这里的"两篇论文"是**合成的**：

- 作者是虚构的（`Ann Synthetic` / `Bob Synthetic`），期刊是虚构的（`Journal of Self Tests`）；
- 数值是编的（42%、p < 0.01、p = 0.62 仅用于演示字段）；
- 段落 id 形如 `abs-p1` / `m1-p1`（不是真实 JATS id）；
- DOI 是占位（`10.0000/selftest.a`）。

它们只回答一个问题：**"节点、边、对齐决策、查询长什么样"**。
平台固定案例由组织方提供，与本目录无关；这里的任何数字都不得当作案例结果引用。

## 文件

| 文件 | 内容 |
|---|---|
| `case.json` | 演示用 `case_id` 与 `output_contract`（`required_fields` 六个键） |
| `corpus-manifest.json` | 两篇的身份、许可、材料文件的 sha256、段落数 |
| `material.json` | 两篇段落汇总索引（`paragraphs[]`） |
| `primary-material.json` / `secondary-material.json` | 单篇材料 |
| `task.md` | 演示任务书 |
| `graph.example.json` | **示例**图谱：17 节点 / 13 边 / 2 条对齐决策（1 合并 + 1 不合并） |
| `queries.example.md` | **示例**查询记录（人读版，含"无法确定"项） |
| `verify_report.example.md` | **示例**机械核验报告（无 blocking / major） |

## 怎么跑

```bash
SKILL_DIR=/skills/weekly-skill
rm -rf /tmp/work /tmp/out && mkdir -p /tmp/work /tmp/out

python3 "$SKILL_DIR/scripts/kg_parse.py"      --input examples --out /tmp/work
python3 "$SKILL_DIR/scripts/kg_candidates.py" --work /tmp/work
python3 "$SKILL_DIR/scripts/kg_align.py"      --work /tmp/work

cp examples/graph.example.json /tmp/work/graph.json      # 换成你自己的图谱

python3 "$SKILL_DIR/scripts/kg_query.py"      --work /tmp/work --propose
python3 "$SKILL_DIR/scripts/kg_query.py"      --work /tmp/work
python3 "$SKILL_DIR/scripts/kg_export.py"     --work /tmp/work --out /tmp/out
python3 "$SKILL_DIR/scripts/kg_verify.py"     --work /tmp/work
python3 "$SKILL_DIR/scripts/kg_assemble.py"   --work /tmp/work --out /tmp/out --case examples/case.json
```

注意：`kg_parse.py --input examples` 会把这个目录当材料目录读，
所以 `graph.example.json` / `queries.example.md` 之类的文件不会被当成输入（它们不含 `paragraphs[]`）。

## 示例里演示了什么

- **能合的**：`CRISPR-Cas9`（P1）与 `CRISPR/Cas9`（P2）——只差分隔符，`basis: ["hyphenation"]`。
- **绝不能合的**：`HeLa cells (ATCC CCL-2, passage 12)`（P1，具体批次）与 `HeLa cells`（P2，细胞系层面）——
  `basis: ["different_level"]`，`action: "keep_separate"`。
- **否定与情态**：P2 "did not reduce viability" 的边 `polarity: "negate"`；
  "These results suggest…" 的边 `modality: "hedged"`。
- **跨篇不合并数值**：`metric_split` 查询把两篇的 IL-1β/viability 记录按论文分列，`fused=false`。
- **无法确定要写出来**：查询里的 `undetermined[]` 说明缺什么、为什么缺、怎么补。
