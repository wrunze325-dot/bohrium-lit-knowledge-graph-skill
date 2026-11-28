# QA — 核验口径

本文件说明 `kg_verify.py` 的 K01–K33 **逐条查什么、怎么判、失败级别、已知误判边界**，以及哪一部分机器判不了。
代码为准，`SKILL.md` §7 的 K 表是摘要；两者冲突以 `kg_verify.py` 为准并按下文“已知边界”理解。

---

## 0. 三个先要弄清的事实

1. **`mechanical_overall` 是机械通过率，不是正确率。**
   `verification.json` 里 `mechanical_overall = checks_passed / checks_total`（四位小数），并显式带
   `"overall_kind": "mechanical_ratio"` 与一条 `note`（`kg_verify.py:509-537`）。
   它回答的是“K01–K33 里有多少项通过了”，**不回答**“图谱有多正确”“合并对不对”。
   本地真实材料 fixture 的 `mechanical_overall=1.0` 表示 33 条机械检查全过（`../../fixture/output/verification.json`），
   不表示图谱语义全对——语义项在 `human_only` 与 `verify_report.md` 里列着。
2. **`status` 与退出码由 blocking/major 计数推导，不由你声明的 `status` 推导：**
   `fail` 当且仅当 blocking ≥1；否则 `partial` 当且仅当 major ≥1；否则 `pass`（`kg_verify.py:510-511`）。
   退出码：`0=pass / 1=partial / 2=fail`（`kg_verify.py:543`）。
   级别由 `BLOCKING`/`MAJOR` 两个集合硬编码（`kg_verify.py:21-24`），其余为 minor。
3. **`checks_total` 不是固定 33。** 每条 K 至少一项；重复 `node_id` 会额外追加一项 K08（`kg_verify.py:88-93`），
   K03 的“哈希不符”和“未知 source_id”可能各记一项（`kg_verify.py:120-128`）。
   因此 `checks_total` 可能 >33，`mechanical_overall` 的分母随之变化。

---

## 1. K01–K33 逐条口径

### 1.1 输入与身份

**K01 输入可解析（blocking）**
查什么：`paragraphs.jsonl` 非空；`graph.json` 是 dict 且 `nodes` 是 list。
怎么判：`not paras` 失败；`graph` 不是 dict 或 `nodes` 不是 list 失败；`nodes: []` 也**通过**。
已知边界：空图只有在 `status="success"` 时才会被 K23 抓；`status="partial"` 时空图能过 K01/K23，最终由 `kg_assemble.py` 判成 `failed`。`paragraphs.jsonl` 有行但文本全空不会出现（`kg_parse.py` 已过滤空段）。

**K02 `case_id` 一致（blocking）**
查什么：`corpus.case_id` 非空，且 `graph.case_id == corpus.case_id`；传了 `--case` 时还要求 `case.json` 的 `case_id` 与 corpus 一致。
怎么判：`bool(cid_corpus) and cid_graph == cid_corpus`；三者不一致时直接失败（`kg_verify.py:95-105`）。
已知边界：**不传 `--case` 时不会和 `case.json` 直接比**——只要 corpus 与 graph 自洽就过。反过来说，输入里没有 `case.json`（`corpus.case_id=null`）必然失败，即使 graph 里自己写了一个 `case_id`。

**K03 来源与哈希（blocking）**
查什么：`corpus.papers[].sha_ok is False` 的数量；节点 `mentions` 与边 `evidence` 里出现的 `source_id` 是否都在 `corpus.papers[].source_id` 集合内。
怎么判：任一 sha 不符 → 失败；任一未知 source_id → 失败（集合差）。
已知边界：
- `sha_ok=null` **不失败**。manifest 没给 `sha256` 时 `kg_parse.py` 用实际文件哈希填充并写 `warnings`（`kind=sha_from_file`），K03 只把 `sha_ok=false` 当失败。
- K03 不自己复算哈希，只读 `kg_parse.py` 的复算结果；material 文件路径解析不到时同样是 `null`。
- 查询证据里的 `source_id` 不归 K03 管（段落存在性由 K04 查）。

### 1.2 证据定位

**K04 `paragraph_id` 存在（blocking）**
查什么：节点 `mentions[]`、边 `evidence[]`、查询 `evidence[]` 的 `(source_id, paragraph_id)` 必须出现在 `paragraphs.jsonl` 的索引里；缺 `source_id` 或 `paragraph_id` 也算失败。
怎么判：`(sid, str(pid)) in pindex`；`pid` 会被 `str()` 归一（int 类型也能匹配）。
已知边界：不做大小写/空白归一——`P3` 与 `p3` 是两个 id；不检查 query 证据之外的自定义字段。

**K05 `quote` 连续子串（blocking）**
查什么：三处 evidence（节点 mention / 边 evidence / 查询 evidence）的 `quote` 是否是 `(source_id, paragraph_id)` 段落文本的连续子串。
怎么判：`kg_lib.find_in_text`：两边 `norm_space` 后 `str.find`。`norm_space` 只做空白归一（NBSP→空格、软连字符删除；检测到全角拉丁/半角片假名时才做 NFKC，中文全角标点不触发），然后压空白、strip。
已知边界：
- 改写、翻译、改标点、拼接两句、跨段、插入省略号 → 必然失败。这是设计意图。
- 全角中文标点不会被 NFKC 改写，所以中文原文的“逐字”前提不会被破坏；但如果你手打了半角标点，就会失败。
- material 文件的文本是唯一准绳：`secondary-publisher.xml` 与 material 不一致时以 material 为准（XML 只做交叉核对）。

**K06 quote 长度（major）**
查什么：`len(norm_space(quote)) < 20` 的 evidence 数量。
怎么判：硬阈值 20 字符（`kg_verify.py:560-561`）。
已知边界：**短而充分**的引用会被误判（如 `p = 0.62` 只有 8 字符）。接受这个误判，因为阈值的作用是强制给出能让第三方判真假的上下文；遇到短引用就扩到整句。

**K26 不编造段落 id（blocking，反向核）**
查什么：节点 `mentions` 里 `source_id` 属于 corpus、但 `(source_id, paragraph_id)` 不在索引里的情况。
怎么判：反向集合差；`source_id` 不属于 corpus 时跳过（K03 管）。
已知边界：只查节点 mention，不查 edges/queries（它们由 K04/K05 查）；所以 K26 与 K04 有重叠，不是独立新信息。

### 1.3 节点结构

**K07 每节点有 mention（blocking）**
查什么：每个节点至少一条**完整** mention（同时有 `source_id`、`paragraph_id`、非空 `quote`）。
怎么判：过滤后为空即失败。
已知边界：只有 `aliases` 没有 `mentions` 不算；`quote` 是空串也算没有。

**K08 `norm_key` 同 type 唯一（blocking）**
查什么：`(type, norm_key)` 是否唯一；另外 `node_id` 重复也记在 K08。
怎么判：字典计数；`norm_key` 缺失时用 `norm_key(name)` 现算。
已知边界：**不区分 `level`**。两个 `instance` 节点同 type 同 `norm_key` 也会失败——这与“instance 默认不合并”存在张力，见 `LIMITS.md` §4。`norm_key` 的算法只做 NFKC/小写/保留 `[a-z0-9]`/希腊字母转写，所以 `CRISPR-Cas9` 与 `CRISPR/Cas9` 归一后相同、必须合并；而 `IL-1β` 与 `IL1B` 归一不同，可以并存（也可能因此漏合并）。

**K09 实体类型（blocking）**
查什么：`node.type ∈ kg_lib.ENTITY_TYPES`（12 类）。
怎么判：集合成员检查；缺失/拼错都失败。
已知边界：K09 只认 `kg_lib.ENTITY_TYPES` 的 12 类；`task.md` 若要求表外类型，没有合法落点（脚本不读 `task.md`，`case.json` 也只能在合法类型里筛 K22 的必需集）。

**K27 名称在证据里（major）**
查什么：节点 `name`、或任一 `aliases[].surface`、或 `name` 中长度 >2 的任一词，是否出现在该节点**任一** mention 的 quote 里。
怎么判：对候选串逐个 `find_in_text`，命中即通过（`kg_verify.py:444-462`）。
已知边界：词级兜底很宽——`name="NLRP3 inflammasome"` 只要 quote 里有 `inflammasome` 就过；不要求每条 mention 都出现；不检查 alias 的出处字段。

**K28 论文归属一致（major）**
查什么：`node.papers` 是否 ⊆ 该节点 mention 用到的 `source_id` 集合。
怎么判：两边都非空时才做子集检查（`kg_verify.py:464-473`）。
已知边界：`papers=[]` 或 `mentions=[]` 时跳过（前者多半已被 K07 抓）；只查节点，不查边自带的 `papers` 字段。

### 1.4 边结构

**K10 谓词合法（blocking）**
查什么：`edge.predicate ∈ kg_lib.RELATIONS`（18 个）。
怎么判：集合成员。
已知边界：不查中文别名；`same_as` 也在 18 个里，所以单独用 `same_as` 不会被 K10 拦；它是否真的先有 `merge` 决策，机器不强制（K19 只管决策本身，K33 只管别名覆盖）。

**K11 边端点存在（blocking）**
查什么：`subject_id`、`object_id` 都在 `node_by_id`。
怎么判：字典成员。
已知边界：只查 id 存在；端点节点是否合法由 K07/K09 管。

**K12 方向与主客体类型（major）**
查什么：`relation_allowed(predicate, subject.type, object.type)`——谓词允许的主体类型、客体类型。
怎么判：`kg_lib.RELATIONS` 里的 `subj`/`obj` 列表；`None` 表示不限。
已知边界：`kg_lib.RELATIONS` 与 `resources/relation_vocabulary.json` 有一处不一致：`part_of` 在 `kg_lib` 里是 `None/None`（不限），resource 里是 `task/method`。**K12 实际使用 `kg_lib`，所以 `part_of` 不限类型**。`study` 这个类型在 `kg_lib.ENTITY_TYPES` 里不存在，所以 SPEC 里“study → …”的写法无法直接落成节点类型。

**K13 自环（major）**
查什么：`subject_id == object_id`。
怎么判：字符串相等。
已知边界：只查直接自环；两跳环不查。

**K14 重复三元组（blocking）**
查什么：同一 `(subject_id, predicate, object_id)` 出现第二次，而第二条边没有 `dup_of`。
怎么判：字典记录首次出现的 `edge_id`；重复且无 `dup_of` → 失败。
已知边界：**不校验 `dup_of` 指向的 id 是否存在/是否正确**——写了任意 `dup_of` 就能过。

**K15 否定/情态保真（major）**
查什么：只看 `evidence[0]`（承载谓词的主证据）。
- `quote0` 含否定词（`not/no/none/never/without/neither/nor/cannot/…`）且 `polarity=="affirm"`，且 `qualifiers.other` 里也没有否定词 → 失败；
- `quote0` 含 hedge 词（`may/might/could/suggest/appear/likely/…`）且 `modality=="asserted"` → 失败；
- `polarity`/`modality` 不在枚举内 → 失败。
怎么判：`kg_lib._NEG` / `_HEDGE` 正则（英文，`re.I`）。
已知边界：
- 只查 `evidence[0]`；多证据边（如 `contradicts`）不会因为第二条含 `may` 被误伤——这是有意取舍（`kg_verify.py:228-231`）。
- 英文正则：中文否定/情态不会触发。
- `not only … but also` 这类“形式否定、语义肯定”会被要求 `negate`；接受误判，可把否定写进 `qualifiers.other` 豁免。
- `hypothesis` 词表独立（`we hypothesize/speculate`），K15 只查 `asserted` 与 hedge 的冲突，不查 hypothesis。

**K16 条件保真（major）**
查什么：`qualifiers` 里 `scope`/`conditions`/`population`/`time` 四个键，值长度 ≥8 时，必须是任一 evidence quote 的连续子串。
怎么判：对每条边拼所有 evidence quote 成一个 blob，逐键 `find_in_text`（`kg_verify.py:253-264`）。
已知边界：
- **只查这 4 个键**。`SPEC.md` 的 qualifiers 示例里有 `units`/`other`/`comparator`/`dataset`，其中 `comparator`/`dataset` 由 K17 查，`units`/`other` 不查；而 `population`/`time` 不在 SPEC 示例里却被查。这是代码与字段示例的偏差，按代码理解。
- 你自己**概括**的条件（“在测试集上” vs 原文 “held-out test set”）会失败，这是设计意图。
- 长度 <8 的短值不查（避免 `1 h` 这类误伤）。

**K17 数字保真（major）**
查什么：
1. 端点 `name` 里的数字 token（长度 ≥2）必须出现在该边 evidence blob **或该节点自己的 mentions blob** 里；
2. `qualifiers.comparator` / `qualifiers.dataset` 的值（长度 >3）必须出现在该边 evidence blob 里。
怎么判：`kg_lib.numbers()` 抽 `\d+([.,]\d+)*`，字符串包含判断（`kg_verify.py:199-212`）。
已知边界：
- 端点名的数字可以用**节点自己的 mention** 满足（比“边证据”宽）；`comparator`/`dataset` 不行。
- 数字写法变化会失败：`1.3` vs `1·3`（后者 token 是 `1`、`3`，不含 `1.3`）、`42%` vs `0.42`（一个 token 是 `42`，另一个是 `0.42`）；长度 1 的数字（如 `IL-1` 的 `1`）不查；`42%` vs `42 %` 都含 token `42`，不会失败。
- 不查数值是否被换算/取整（K17 只查字面出现）。

**K18 普通边单篇证据（blocking）**
查什么：一条边 `evidence[]` 的 `source_id` 去重后 >1，且 `predicate` 不在 `("same_as", "contradicts")` → 失败。
怎么判：集合大小 + 谓词白名单（`kg_lib.CROSS_PAPER_PREDICATES`）。
已知边界：`contradicts` 允许跨篇，但不要求它真有两侧证据（只有一条单篇证据的 `contradicts` 也能过 K18）；`same_as` 不检查是否真的有 merge 决策。

**K19 对齐决策完整性（blocking）**
查什么：决策来源优先 `graph.alignment.decisions`，graph 没有决策时回退到 `alignment.json.decisions`。
每条决策：
- `action ∈ ("merge","keep_separate")`；
- `basis` 非空且每个值 ∈ `kg_lib.ALIGN_BASIS`（17 个）；
- `evidence` 非空；每条 evidence 的 `source_id` 属于 corpus、`(source, paragraph)` 存在、`quote` 是该段连续子串；
- `action=="merge"` 时，evidence 的 `source_id` 去重 ≥2。
怎么判：上述条件逐条检查（`kg_verify.py:278-310`）。
已知边界：
- **`keep_separate` 只要求 evidence 非空（1 条即可）**；`SPEC.md` §2.1 说“每条决策都要有 evidence（两侧各自至少一条，可回原文）”，代码只对 `merge` 强制双侧（`SKILL.md` §3.2 把“两侧各有证据”写成 merge 的硬条件，与代码一致）。
- 不校验 `left`/`right` 的 `node_id` 是否存在，也不校验左右 source 与 evidence 的 source 是否对应；`merged_into` 不校验。
- `alignment.json` 的 `needs_review[]` 不是 `decisions`，不会进入这项检查——它们必须由你写进 graph。

**K20 `instance` 不跨篇误合（major）**
查什么：`level=="instance"` 且 `papers` 跨篇的节点，必须能在某条 `action=="merge"`、`level=="instance"` 的决策的 `left.name`/`right.name` 的 `norm_key` 里找到该节点的 `norm_key`。
怎么判：merge 对的集合 + `norm_key in pair`（`kg_verify.py:312-331`）。
已知边界：只查 `level=instance` 的节点；如果节点被标成 `type` 而实质是两批不同样品，查不出（语义问题）；反过来，两个不同实例被合成一个 `instance` 节点、再补一条 `merge` 决策，K20 就过了。

### 1.5 查询

**K21 查询合格（blocking）**
查什么：`queries.json.queries` 至少 3 条；每条 `executed is True`、`answer.strip()` 非空、`nodes`/`edges` 里的 id 都真实存在、`evidence` 非空；`undetermined` 每项是 dict 且有 `what`。
怎么判：逐条累加失败项（`kg_verify.py:333-363`）。
已知边界：
- **硬编码 3**，不读 `case.json` 的 `output_contract.queries.min_count`；合同要求 5 条时 K21 仍以 3 为下限。
- 不校验 `executed_count` 字段是否与 `executed` 条数一致。
- 查询 evidence 的 `source_id` 不查是否属于 corpus（段落存在性由 K04 查）。

**K29 “无法确定”显式化（major）**
查什么：至少一条查询的 `undetermined` 非空（每项 dict 且有 `what`）。
怎么判：布尔或运算（`kg_verify.py:340-367`）。
已知边界：不判断“这条不确定是否真的不确定”，也不要求 `why`/`how_to_resolve` 非空（只要求 `what`）。

### 1.6 覆盖、状态、产物

**K22 覆盖度（major）**
查什么：必需实体类型全部出现在节点里；边谓词种类 ≥4。
- 必需类型默认是 `kg_lib.REQUIRED_TYPES`（6 类：researcher/material/method/task/metric/conclusion）；
- 若 `case.json` 顶层有 `required_entity_types` 或 `entity_types` 列表，则用该列表（只保留合法类型）。
怎么判：`missing_types` 为空且 `len(preds) >= 4`（`kg_verify.py:369-381`）。
已知边界：
- **不读 `output_contract`**，也不读 `task.md`；合同里写的类型要求不会生效。
- 论文合法地没有 `researcher`/`conclusion` 节点时也会失败；需要你用 `case.json` 覆盖必需类型，或老老实实抽出来。
- 只按类型“有没有”计，不看数量与质量。

**K23 状态诚实（blocking）**
查什么：`status=="success"` 时，节点非空且 blocking 计数为 0；`status ∈ ("partial","failed")` 直接通过；缺失/非法失败。
怎么判：见 `kg_verify.py:383-398`。
已知边界：**只检查 blocking，不检查 major**。major 未清而写 `success` 能过 K23（但整体 verify status 仍是 partial，`kg_assemble.py` 会把结果压到 partial）。

**K24 可稳定序列化（blocking）**
查什么：`graph` 与 `queries` 都能 `json.dumps`；`graph` 顶层必须有 `schema`/`case_id`/`nodes`/`edges`。
怎么判：序列化异常或顶层键缺失 → 失败（`kg_verify.py:400-413`）。
已知边界：**`queries.json` 缺失直接记失败**——它把“缺失”和“不可序列化”算在同一项里。所以第一次 verify（跑 query 之前）会因 K21+K24 双 blocking；这是顺序提示，不是数据错误。

**K25 冲突引用一致（major）**
查什么：`graph.conflicts[]` 每条要有 `refs`/`edge_ids`/`node_ids` 之一；引用的 edge/node 必须存在且 `status=="conflicted"`。
怎么判：逐个解析引用（`kg_verify.py:415-431`）。
已知边界：**不校验 `conflict_group` 是否共用**（虽然 `how_to_fix` 这么说）；`conflicts` 为空直接通过。

**K30 输出确定性（major）**
查什么：`node_id` 列表是否升序、`(type,norm_key)` 列表是否升序。
怎么判：**仅当** `ids == sorted(ids)` 且 `keys != sorted(keys)` 时失败（`kg_verify.py:475-483`）。
已知边界：这是弱检查。如果节点数组里 id 本身不是升序（例如手工按类型分组排列），K30 直接通过——本地真实材料 fixture 的 `graph.json` 节点数组就不是按 id 顺序，K30 是通过的。真正的确定性靠 `kg_lib.assign_node_ids`/`assign_edge_ids`/`assign_decision_ids` 的排序键，K30 只能抓“按 id 排好了、但键没排好”这一种情况。

**K31 导出件齐全（minor）**
查什么：在 `KG_OUT` 或 `<work 的父目录>/output` 下，`nodes.csv` 与 `edges.csv` 都存在。
怎么判：`os.path.isfile` 两项都真（`kg_verify.py:485-491`）。
已知边界：只查存在，不查内容/行数/sha（`kg_export.py` 自己回读自校验）；目录路径规则固定，输出目录不叫 `output` 时会误判——用 `KG_OUT`。

**K32 报告存在（minor）**
查什么：同目录下 `report.md` 存在。
怎么判：`os.path.isfile`。
已知边界：在第一次 assemble 之前（`output` 里还没有 `report.md` 时）必然失败——这是顺序提示；assemble 生成 `report.md` 后再 verify 就通过。

**K33 别名有决策（minor）**
查什么：`papers` 跨篇、且 `aliases` 的 surface 去重后 >1 的节点，是否存在一条 `basis` 非空的决策，其 `left`/`right` 的 `name` 的 `norm_key` 落在“该节点 `norm_key` + 各 alias 的 `norm_key`”集合里。
怎么判：对每个节点做集合交集，任一条决策命中即算覆盖（`kg_verify.py:495-507`）。
已知边界：覆盖条件很松——任意一条决策命中任意一个别名即可，不要求覆盖全部别名、不要求决策对应该节点；别名去重后 ≤1 的节点不查。

---

## 2. 机器判不了、必须人看

以下内容 `kg_verify.py` 不判，写在 `verification.json.human_only` 与 `verify_report.md` 末尾（`kg_verify.py:531-536`），本文件补充说明：

1. **实体是否真的对应论文里的科研对象**，而不是模型凭常识补全的概念。K27 只查“名字出现在 quote 里”，不判断这个概念是否被作者当作研究对象。
2. **关系语义是否被正确理解**：共现、综述转述、推测是否被当成直接证据。K12 只查类型允许，不查这句话是否真的表达该关系。
3. **方向在语义上是否正确**。K12 只查“这个类型组合允许这个谓词”，谁作用于谁仍需人读原文。
4. **跨篇合并是否在生物学/语义上成立**。K19 只查写法与证据完整性，判不了指称；`same_as`/缩写展开相同的两个东西仍可能是不同实体。
5. **`quote` 是否最小充分**。K05 只查连续子串，K06 只查长度；是否覆盖主体+关系措辞+客体+数值/条件，得人看。
6. **条件是否该带、带得是否完整**。K16 只查你写的字符串在不在证据里，查不出“你漏写了某个条件”。
7. **抽取粒度**。同一段话可以合法地抽 3 条边或 6 条边，取决于任务与下游用途；K22 只数类型种类。
8. **“无法确定”的判断是否恰当**。K29 只查有没有写，不判断该不该不确定。
9. **`indirect` 证据的边 `confidence.level` 不得为 high**（`resources/evidence_spec.md` §5、`SKILL.md` §1.3）。**没有核验码**，因为 `confidence` 是否与证据强度匹配无法机械复算。
10. **`covers` 字段是否准确**。K 表不检查 `covers` 与 quote 的实际覆盖关系。

---

## 3. 如何复现核验

### 3.1 命令

对**自己的工作区**：

```bash
python3 scripts/kg_verify.py --work "$WORK" --case /input/case.json
echo $?     # 0=pass / 1=partial / 2=fail
```

对**本地真实材料 fixture**（不修改 fixture 本身，先复制到临时目录；`work` 与 `output` 必须是兄弟目录，否则 K31/K32 找不到导出件）：

```bash
cd submission
rm -rf /tmp/repro && mkdir -p /tmp/repro
cp -r ../fixture/work   /tmp/repro/work
cp -r ../fixture/output /tmp/repro/output
python3 scripts/kg_verify.py --work /tmp/repro/work --case ../fixture/input/case.json
```

按上述命令运行（`cd submission` 之后执行），stdout 与仓库快照一致：

```json
{"status": "pass", "blocking": 0, "major": 0, "minor": 0, "passed": "33/33"}
```

退出码 `0`。对应的 `verification.json` 是 `pass`，与仓库里 `../../fixture/output/verification.json` 的快照一致（该快照也是 33/33、`mechanical_overall=1.0`）。

> 说明：`generated_at` 每次运行都不同，所以整份 `verification.json` 的字节不会稳定；稳定的是 `status`、`counts`、`checks_passed`/`checks_total` 以及每个 K 的 `status`。做回归时比较这几项，不要 diff 整个文件。

### 3.2 期望的 `verification.json` 结构

```json
{
  "schema": "litkg/verification/v1",
  "generated_by": "lit-knowledge-graph 1.0.0",
  "generated_at": "2026-11-28T10:21:16+08:00",
  "status": "pass",                     // pass | partial | fail，由 counts 推导
  "case_id": "kg-fixture-2026-nlrp3",
  "counts": {"blocking": 0, "major": 0, "minor": 0},
  "checks_total": 33,                   // 实际检查项数，可能 >33
  "checks_passed": 33,
  "mechanical_overall": 1.0,            // checks_passed / checks_total
  "overall_kind": "mechanical_ratio",   // 固定值：机械通过率，不是正确率
  "note": "mechanical_overall 是机械核验通过率，**不是**图谱语义正确性的概率；…",
  "blocking_failures": [],              // 失败项对象数组，见下
  "major_failures": [],
  "minor_failures": [],
  "checks": [                           // 全部 check 项，含通过的
    {"code": "K01", "level": "blocking", "status": "pass",
     "message": "段落 66 条；节点 25 个", "where": null, "how_to_fix": null}
  ],
  "human_only": ["实体是否真的对应论文里的科研对象…", "…"]
}
```

- 失败项对象字段：`code`、`level`（blocking|major|minor）、`status`（fail）、`message`、`where`、`how_to_fix`；成功项也有这 6 个键，但 `where`/`how_to_fix` 通常为 `null`。
- `checks` 的条数 = `checks_total`；`blocking_failures` 等三个数组是 `checks` 里对应级别的失败子集。
- 人读版是同一目录下的 `verify_report.md`：按 blocking → major → minor 列失败项与修法，再列通过项与“只能人工判断”。

### 3.3 看报告的次序

1. `blocking_failures`：必须清零，否则不得交付 `success`。
2. `major_failures`：修不完就在 `graph.json` 写 `status="partial"` + `status_reason`，不要把没修的写成 success。
3. `minor_failures`：多是顺序问题（`K31`/`K32` 需要先 export/assemble），按 §1.6 处理。
4. `human_only`：逐条人工过一遍，尤其是合并决策与“无法确定”的写法。

---

## 4. 已知系统性弱点（README 与 SKILL 里不会强调的）

这些不是 bug，是机械核验的边界；写在这里，避免把“机械通过”误读成“语义正确”：

| 弱点 | 依据 | 后果 |
|---|---|---|
| K30 是弱检查 | 仅当 id 升序且键非升序才失败（`kg_verify.py:475-483`）；fixture 图节点数组非 id 升序却通过 | 非确定性可能漏检；靠 `kg_lib.assign_node_ids/assign_edge_ids/assign_decision_ids` 保证 |
| K22 硬编码默认 6 类 | 不读 `output_contract`，不读 `task.md`（`kg_verify.py:369-381`） | 论文没有 researcher/conclusion 时误判 major；需用 `case.json` 的 `required_entity_types` 覆盖 |
| K21 硬编码 ≥3 | 不读合同 `queries.min_count`（`kg_verify.py:337-338`） | 合同要求更多查询时 K21 不兜底 |
| K24 把“queries.json 缺失”算作不可序列化 | `kg_verify.py:400-413` | 第一次 verify 会因顺序问题出现双 blocking |
| K19 只对 merge 强制双侧证据 | `kg_verify.py:303-306` | `keep_separate` 只有单侧证据也能过，与 SPEC 文字不完全一致 |
| K15 只查 `evidence[0]` | `kg_verify.py:228-242` | 多证据边的第二条证据里的否定/hedge 不查 |
| K14 不校验 `dup_of` 指向 | `kg_verify.py:195-198` | 写任意 `dup_of` 即可绕过 |
| K03 容忍 `sha_ok=null` | `kg_verify.py:107-120` | manifest 缺 sha256 时不会失败（`kg_parse` 会填实际值并记 warning） |
| K20 只看节点 `level` | `kg_verify.py:319-331` | 语义上不同、但被标成 `type` 的实例查不出 |
| K27 词级兜底很宽 | `kg_verify.py:453-459` | 规范名不严格等于原文写法也能过 |

上述每一条都选择“宁可漏检、不误伤正常写法”或“宁可误伤、不放过缺证据”，选择理由与具体取舍见 `LIMITS.md` §2、§4。
