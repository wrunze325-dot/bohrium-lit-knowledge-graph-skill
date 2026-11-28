# 查询与结果

- case_id: `kg-selftest-001`
- 图谱规模: 17 个节点 / 13 条边
- 查询数: 6（executed: 6）
- 位置口径: JATS 段落 id；引文为输入里给出的连续原文，未改写

| 查询 | 问题 | 节点 | 边 | 证据 | 无法确定项 |
|---|---|---|---|---|---|
| `Q1` | 「HeLa cells」在两篇论文里是否指同一对象？各自支撑它的原文是什么？ | 2 | 3 | 5 | 0 |
| `Q2` | 跨篇候选同一概念里，哪些被判为同一实体，哪些被判为不同对象，依据是什么？ | 0 | 0 | 11 | 0 |
| `Q3` | 两篇论文是否存在同一任务/数据集上的直接比较？ | 0 | 0 | 11 | 1 |
| `Q4` | 「CRISPR-Cas9」这个方法的证据链是什么？两篇的条件是否可比？ | 1 | 2 | 4 | 0 |
| `Q5` | 「viability」在两篇里各自报告成什么？能否合并成一个结论？ | 2 | 4 | 4 | 1 |
| `Q6` | 两篇之间有没有方向相反或相互否定的结论？ | 0 | 1 | 2 | 0 |


## Q1

- **问题**: 「HeLa cells」在两篇论文里是否指同一对象？各自支撑它的原文是什么？
- **方法**: kind=`template`；template=`shared_concept`；params=`{"term":"HeLa cells"}`
- **答案**: 「HeLa cells」在 P1: HeLa cells, HeLa cells (ATCC CCL-2, passage 12)；P2: HeLa cells 中出现。 另有 1 组判为不同对象（不合并）。

### 涉及节点

- `N008` HeLa cells (ATCC CCL-2, passage 12)（材料）
- `N007` HeLa cells（材料）

### 涉及边

- `E007`: `N011` CRISPR-Cas9 —uses_material（使用材料）→ `N007` HeLa cells
- `E010`: `N013` lentiviral transduction —uses_material（使用材料）→ `N007` HeLa cells
- `E009`: `N012` electroporation —uses_material（使用材料）→ `N007` HeLa cells

### 证据

- [P1 abs-p1] "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability."
- [P2 s2-p1] "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction."
- [P1 m1-p2] "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."
- [P1 m1-p1] "HeLa cells (ATCC CCL-2, passage 12) were cultured in DMEM with 10% FBS at 37 °C."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62)."

### 无法确定项

- （无）

## Q2

- **问题**: 跨篇候选同一概念里，哪些被判为同一实体，哪些被判为不同对象，依据是什么？
- **方法**: kind=`template`；template=`alignment_report`
- **答案**: 对齐决策共 2 条：合并 1 组、明确不合并 1 组。 不合并的例子：A001 `HeLa cells (ATCC CCL-2, passage 12)` vs `HeLa cells`（different_level,different_strain）

### 涉及节点

- （无）

### 涉及边

- （无）

### 证据

- [P1 abs-p1] "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells"
- [P1 r1-p1] "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01)."
- [P1 d1-p1] "These results suggest that TP53 loss impairs proliferation."
- [P2 s2-p3] "In contrast to earlier reports, TP53 loss did not impair proliferation."
- [P1 d1-p2] "A limitation of this study is that only one cell line was tested."
- [P2 s2-p4] "The goal of this task was to knock out TP53 and measure viability."
- [P1 r1-p2] "Viability was measured by CellTiter-Glo assay at 72 h after transduction."
- [P2 s2-p1] "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction."
- [P1 m1-p2] "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."
- [P1 r1-p3] "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss."

### 无法确定项

- （无）

## Q3

- **问题**: 两篇论文是否存在同一任务/数据集上的直接比较？
- **方法**: kind=`template`；template=`compare_shared_task`
- **答案**: 没有任何任务或数据集同时被两篇论文的方法触及——两篇之间不存在同任务直接比较。

### 涉及节点

- （无）

### 涉及边

- （无）

### 证据

- [P1 abs-p1] "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells"
- [P1 r1-p1] "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01)."
- [P1 d1-p1] "These results suggest that TP53 loss impairs proliferation."
- [P2 s2-p3] "In contrast to earlier reports, TP53 loss did not impair proliferation."
- [P1 d1-p2] "A limitation of this study is that only one cell line was tested."
- [P2 s2-p4] "The goal of this task was to knock out TP53 and measure viability."
- [P1 r1-p2] "Viability was measured by CellTiter-Glo assay at 72 h after transduction."
- [P2 s2-p1] "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction."
- [P1 m1-p2] "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."
- [P1 r1-p3] "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss."

### 无法确定项

- **同任务下的直接数值比较**
  - 原因: 两篇没有在同一数据集/同一评测条件下报告同一指标
  - 如何解决: 需要两篇都给出同数据集同指标的数值；不同条件的数值不得合并

## Q4

- **问题**: 「CRISPR-Cas9」这个方法的证据链是什么？两篇的条件是否可比？
- **方法**: kind=`template`；template=`method_provenance`；params=`{"term":"CRISPR-Cas9"}`
- **答案**: 「CRISPR-Cas9」相关的边共 2 条，按论文分列（不合并）：P1: 1 条；P2: 1 条

### 涉及节点

- `N011` CRISPR-Cas9（方法）

### 涉及边

- `E007`: `N011` CRISPR-Cas9 —uses_material（使用材料）→ `N007` HeLa cells
- `E008`: `N011` CRISPR-Cas9 —uses_material（使用材料）→ `N009` TP53

### 证据

- [P1 abs-p1] "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells"
- [P1 m1-p2] "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62)."

### 无法确定项

- （无）

## Q5

- **问题**: 「viability」在两篇里各自报告成什么？能否合并成一个结论？
- **方法**: kind=`template`；template=`metric_split`；params=`{"term":"viability"}`
- **答案**: 「viability」在 P1: 5 条记录。两篇的数值分别绑定各自的原文与条件，fused=false（未合并成一个结论）。

### 涉及节点

- `N015` viability（指标）
- `N005` reduced viability by 42%（结果）

### 涉及边

- `E011`: `N014` TP53 knockout —decreases（降低）→ `N015` viability
- `E004`: `N005` reduced viability by 42% —reports_value（报告数值）→ `N015` viability
- `E006`: `N010` CellTiter-Glo assay —measures（测量）→ `N015` viability
- `E005`: `N005` reduced viability by 42% —supports（支持）→ `N002` TP53 loss impairs proliferation（modality=hedged）

### 证据

- [P1 r1-p1] "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01)."
- [P1 d1-p1] "These results suggest that TP53 loss impairs proliferation."
- [P1 r1-p2] "Viability was measured by CellTiter-Glo assay at 72 h after transduction."
- [P2 ab-p1] "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62)."

### 无法确定项

- **跨篇数值的可比性**
  - 原因: 两篇的样本、条件与报告口径未在原文对齐
  - 如何解决: 逐篇核对样本量与实验条件后再决定是否可比

## Q6

- **问题**: 两篇之间有没有方向相反或相互否定的结论？
- **方法**: kind=`template`；template=`contradictions`
- **答案**: 发现 1 条冲突/否定线索：TP53 loss did not impair proliferation —[contradicts]→ TP53 loss impairs proliferation

### 涉及节点

- （无）

### 涉及边

- `E001`: `N001` TP53 loss did not impair proliferation —contradicts（矛盾）→ `N002` TP53 loss impairs proliferation

### 证据

- [P2 s2-p3] "In contrast to earlier reports, TP53 loss did not impair proliferation."
- [P1 d1-p1] "These results suggest that TP53 loss impairs proliferation."

### 无法确定项

- （无）

