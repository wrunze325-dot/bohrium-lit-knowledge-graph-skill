#!/usr/bin/env python3
"""kg_selftest.py — 内置合成语料的全链路自测 + 缺陷注入。

    python3 kg_selftest.py --out /tmp/selftest [--report tests/selftest_report.json]

不读 examples/，不联网，不依赖任何外部文件。做的事：
  1) 造一份**合成**两篇语料（虚构作者、虚构数值），跑通 parse→candidates→align→build→
     verify→query→export→assemble；
  2) 写一份"金标准" graph.json（引文全部逐字复制自合成段落），断言 verify 通过；
  3) 对金标准做 **N 种缺陷注入**，断言每一种都被**指定的 K 编号**抓到；
  4) 若干健壮性用例（输入形状变体、空输入、缺 graph、确定性）。

报告写 `tests/selftest_report.json`（可复现，含每个用例的真实结果）。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K
import kg_verify

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

RESULTS = []


def record(name, ok, detail=""):
    RESULTS.append({"case": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not ok else ""))


# ---------------------------------------------------------------- 合成语料

P1 = [
    ("abs-p1", "Abstract", "abstract",
     "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability."),
    ("m1-p1", "Methods", "body",
     "HeLa cells (ATCC CCL-2, passage 12) were cultured in DMEM with 10% FBS at 37 °C."),
    ("m1-p2", "Methods", "body",
     "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."),
    ("r1-p1", "Results", "body",
     "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01)."),
    ("r1-p2", "Results", "body",
     "Viability was measured by CellTiter-Glo assay at 72 h after transduction."),
    ("r1-p3", "Results", "body",
     "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss."),
    ("d1-p1", "Discussion", "body",
     "These results suggest that TP53 loss impairs proliferation."),
    ("d1-p2", "Discussion", "body",
     "A limitation of this study is that only one cell line was tested."),
]

P2 = [
    ("ab-p1", "Abstract", "abstract",
     "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62)."),
    ("s2-p1", "Results", "body",
     "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction."),
    ("s2-p2", "Results", "body",
     "Cas9 complexes were used at 20 µM for 24 h."),
    ("s2-p3", "Discussion", "body",
     "In contrast to earlier reports, TP53 loss did not impair proliferation."),
    ("s2-p4", "Discussion", "body",
     "The goal of this task was to knock out TP53 and measure viability."),
]

CASE_ID = "kg-selftest-001"


def para_rows(rows, sid):
    out = []
    for i, (pid, sec, typ, text) in enumerate(rows, 1):
        out.append({"paragraph_id": pid, "section": sec, "section_id": sec.lower(),
                    "type": typ, "order": i, "text": text})
    return out


def write_input(inp, alt_shape=False):
    os.makedirs(inp, exist_ok=True)
    p1 = {"source_id": "P1", "role": "primary", "doi": "10.0000/selftest.a",
          "title": "Synthetic Study A (虚构)", "authors": ["Ann Synthetic"], "year": 2020,
          "venue": "Journal of Self Tests", "license": "CC BY 4.0",
          "license_url": "https://creativecommons.org/licenses/by/4.0/",
          "paragraphs": para_rows(P1, "P1")}
    p2 = {"source_id": "P2", "role": "secondary", "doi": "10.0000/selftest.b",
          "title": "Synthetic Study B (虚构)", "authors": ["Bob Synthetic"], "year": 2021,
          "venue": "Journal of Self Tests", "license": "CC BY 4.0",
          "license_url": "https://creativecommons.org/licenses/by/4.0/",
          "paragraphs": para_rows(P2, "P2")}

    if alt_shape:
        # 故意换一套字段名/嵌套形状，验证解析器的容错
        alt1 = {"doc_id": "P1", "DOI": "10.0000/selftest.a", "title": "Synthetic Study A (虚构)",
                "authors": ["Ann Synthetic"], "licence": "CC BY 4.0",
                "sections": [{"title": s, "sec_id": s.lower(),
                              "paras": [{"id": pid, "content": text, "kind": typ}
                                        for pid2, s2, typ, text in P1 if s2 == s for pid, _, _, _ in
                                        [(pid2, None, None, None)]]}
                             for s in ["Abstract", "Methods", "Results", "Discussion"]]}
        K.write_json(os.path.join(inp, "primary-material.json"), alt1)
        K.write_json(os.path.join(inp, "secondary-material.json"),
                     {"papers": [{"paper_id": "P2", "text_blocks":
                                  [{"para_id": pid, "section_title": sec, "value": text}
                                   for pid, sec, typ, text in P2]}]})
        K.write_json(os.path.join(inp, "material.json"),
                     {"documents": [alt1, {"paper_id": "P2", "paragraphs":
                                           [{"para_id": pid, "section_title": sec, "value": text}
                                            for pid, sec, typ, text in P2]}]})
    else:
        K.write_json(os.path.join(inp, "primary-material.json"),
                     {"schema": "material/v1", "papers": [p1]})
        K.write_json(os.path.join(inp, "secondary-material.json"),
                     {"schema": "material/v1", "papers": [p2]})
        K.write_json(os.path.join(inp, "material.json"),
                     {"schema": "material/v1", "corpus_id": CASE_ID, "papers": [p1, p2]})

    n1 = len(para_rows(P1, "P1"))
    n2 = len(para_rows(P2, "P2"))
    K.write_json(os.path.join(inp, "corpus-manifest.json"), {
        "schema": "corpus-manifest/v1", "corpus_id": CASE_ID,
        "papers": [
            {"source_id": "P1", "role": "primary", "doi": "10.0000/selftest.a",
             "title": "Synthetic Study A (虚构)", "authors": ["Ann Synthetic"], "year": 2020,
             "license": "CC BY 4.0", "material_file": "primary-material.json",
             "paragraph_count": n1,
             "sha256": K.sha256_file(os.path.join(inp, "primary-material.json")) if not alt_shape else None},
            {"source_id": "P2", "role": "secondary", "doi": "10.0000/selftest.b",
             "title": "Synthetic Study B (虚构)", "authors": ["Bob Synthetic"], "year": 2021,
             "license": "CC BY 4.0", "material_file": "secondary-material.json",
             "paragraph_count": n2,
             "sha256": K.sha256_file(os.path.join(inp, "secondary-material.json")) if not alt_shape else None},
        ]})
    K.write_json(os.path.join(inp, "case.json"), {
        "case_id": CASE_ID,
        "source": {"type": "corpus"},
        "coverage": {"scope": "full_text"},
        "output_contract": {"required_fields": ["graph", "queries", "alignment", "status",
                                                "coverage", "uncertainties"]}})
    K.write_text(os.path.join(inp, "task.md"),
                 "# 自测任务（合成）\n\n抽实体与关系，两篇同图，≥3 查询，记录合并与不得合并。\n")


# ---------------------------------------------------------------- 金标准图

def mention(sid, pid, quote, surface=None, support="direct", strength="direct", covers=None):
    m = {"source_id": sid, "paragraph_id": pid, "quote": quote,
         "support": support, "strength": strength,
         "covers": covers or ["subject", "predicate", "object"]}
    if surface:
        m["surface"] = surface
    return m


def golden_graph():
    nodes = [
        {"type": "method", "name": "CRISPR-Cas9", "level": "type",
         "aliases": [{"surface": "CRISPR/Cas9", "source_id": "P2", "paragraph_id": "ab-p1"}],
         "mentions": [
             mention("P1", "m1-p2", "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction.", "CRISPR-Cas9"),
             mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62).", "CRISPR/Cas9")],
         "papers": ["P1", "P2"], "status": "asserted"},

        {"type": "material", "name": "HeLa cells (ATCC CCL-2, passage 12)", "level": "instance",
         "aliases": [], "mentions": [mention("P1", "m1-p1",
             "HeLa cells (ATCC CCL-2, passage 12) were cultured in DMEM with 10% FBS at 37 °C.",
             "HeLa cells (ATCC CCL-2, passage 12)")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "material", "name": "HeLa cells", "level": "type", "aliases": [],
         "mentions": [mention("P1", "abs-p1",
                              "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability.", "HeLa cells"),
                      mention("P2", "ab-p1",
                              "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62).", "HeLa cells")],
         "papers": ["P1", "P2"], "status": "asserted"},

        {"type": "material", "name": "TP53", "level": "type", "aliases": [],
         "mentions": [mention("P1", "abs-p1",
                              "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability.", "TP53"),
                      mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62).", "TP53")],
         "papers": ["P1", "P2"], "status": "asserted"},

        {"type": "method", "name": "TP53 knockout", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p1",
                              "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01).",
                              "TP53 knockout")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "metric", "name": "viability", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p1",
                              "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01).",
                              "viability"),
                      mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62).", "viability")],
         "papers": ["P1", "P2"], "status": "asserted"},

        {"type": "finding", "name": "reduced viability by 42%", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p1",
                              "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01).",
                              "reduced viability by 42%")],
         "papers": ["P1"], "status": "asserted",
         "attrs": {"value": "42", "unit": "%"}},

        {"type": "conclusion", "name": "TP53 loss impairs proliferation", "level": "type", "aliases": [],
         "mentions": [mention("P1", "d1-p1", "These results suggest that TP53 loss impairs proliferation.",
                              "TP53 loss impairs proliferation")],
         "papers": ["P1"], "status": "conflicted"},

        {"type": "conclusion", "name": "TP53 loss did not impair proliferation", "level": "type", "aliases": [],
         "mentions": [mention("P2", "s2-p3", "In contrast to earlier reports, TP53 loss did not impair proliferation.",
                              "TP53 loss did not impair proliferation")],
         "papers": ["P2"], "status": "conflicted"},

        {"type": "finding", "name": "reduced proliferation after TP53 loss", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p3",
                              "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss.",
                              "reduced proliferation after TP53 loss", support="indirect", strength="indirect")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "researcher", "name": "Kim et al.", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p3",
                              "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss.",
                              "Kim et al.", support="indirect", strength="indirect")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "limitation", "name": "only one cell line was tested", "level": "type", "aliases": [],
         "mentions": [mention("P1", "d1-p2",
                              "A limitation of this study is that only one cell line was tested.",
                              "only one cell line was tested")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "method", "name": "CellTiter-Glo assay", "level": "type", "aliases": [],
         "mentions": [mention("P1", "r1-p2", "Viability was measured by CellTiter-Glo assay at 72 h after transduction.",
                              "CellTiter-Glo assay")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "method", "name": "electroporation", "level": "type", "aliases": [],
         "mentions": [mention("P2", "s2-p1",
                              "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction.",
                              "electroporation")],
         "papers": ["P2"], "status": "asserted"},

        {"type": "method", "name": "lentiviral transduction", "level": "type", "aliases": [],
         "mentions": [mention("P1", "m1-p2",
                              "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction.",
                              "lentiviral transduction")],
         "papers": ["P1"], "status": "asserted"},

        {"type": "task", "name": "knock out TP53", "level": "type", "aliases": [],
         "mentions": [mention("P2", "s2-p4",
                              "The goal of this task was to knock out TP53 and measure viability.",
                              "knock out TP53")],
         "papers": ["P2"], "status": "asserted"},

        {"type": "condition", "name": "20 µM for 24 h", "level": "type", "aliases": [],
         "mentions": [mention("P2", "s2-p2", "Cas9 complexes were used at 20 µM for 24 h.",
                              "20 µM for 24 h")],
         "papers": ["P2"], "status": "asserted"},
    ]
    for n in nodes:
        n.setdefault("norm_key", K.norm_key(n["name"]))
        n.setdefault("attrs", {})
    K.assign_node_ids(nodes)
    idx = {}
    for n in nodes:
        idx[(n["type"], n["norm_key"])] = n["node_id"]

    def nid(t, name):
        return idx[(t, K.norm_key(name))]

    def edge(s_type, s_name, pred, o_type, o_name, ev, **kw):
        e = {"subject_id": nid(s_type, s_name), "predicate": pred,
             "object_id": nid(o_type, o_name),
             "polarity": "affirm", "modality": "asserted",
             "qualifiers": {"scope": None, "conditions": None, "comparator": None,
                            "dataset": None, "units": None, "other": None},
             "evidence": ev, "papers": sorted({x["source_id"] for x in ev}),
             "status": "asserted",
             "confidence": {"level": "high", "basis": "direct_quote", "reason": "原文直接陈述"}}
        e.update(kw)
        return e

    edges = [
        edge("method", "CRISPR-Cas9", "uses_material", "material", "HeLa cells",
             [mention("P1", "abs-p1",
                      "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability.")]),
        edge("method", "CRISPR-Cas9", "uses_material", "material", "TP53",
             [mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells")],
             description=None),
        edge("method", "TP53 knockout", "decreases", "metric", "viability",
             [mention("P1", "r1-p1",
                      "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01).")]),
        edge("finding", "reduced viability by 42%", "reports_value", "metric", "viability",
             [mention("P1", "r1-p1",
                      "TP53 knockout reduced viability by 42% compared with non-targeting controls (p < 0.01).")]),
        edge("finding", "reduced viability by 42%", "supports", "conclusion",
             "TP53 loss impairs proliferation",
             [mention("P1", "d1-p1", "These results suggest that TP53 loss impairs proliferation.",
                      covers=["object"])],
             modality="hedged"),
        edge("conclusion", "TP53 loss did not impair proliferation", "contradicts", "conclusion",
             "TP53 loss impairs proliferation",
             [mention("P2", "s2-p3", "In contrast to earlier reports, TP53 loss did not impair proliferation."),
              mention("P1", "d1-p1", "These results suggest that TP53 loss impairs proliferation.")],
             qualifiers={"scope": None, "conditions": None, "comparator": None, "dataset": None,
                         "units": None, "other": "原文含否定：did not impair"},
             status="conflicted"),
        edge("conclusion", "TP53 loss impairs proliferation", "has_limitation", "limitation",
             "only one cell line was tested",
             [mention("P1", "d1-p2", "A limitation of this study is that only one cell line was tested.")]),
        edge("task", "knock out TP53", "uses_method", "method", "TP53 knockout",
             [mention("P2", "s2-p4",
                      "The goal of this task was to knock out TP53 and measure viability.",
                      covers=["subject"])]),
        edge("method", "CellTiter-Glo assay", "measures", "metric", "viability",
             [mention("P1", "r1-p2",
                      "Viability was measured by CellTiter-Glo assay at 72 h after transduction.")]),
        edge("method", "electroporation", "uses_material", "material", "HeLa cells",
             [mention("P2", "s2-p1",
                      "We performed electroporation of Cas9 ribonucleoproteins into HeLa cells rather than lentiviral transduction.")]),
        edge("method", "lentiviral transduction", "uses_material", "material", "HeLa cells",
             [mention("P1", "m1-p2",
                      "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction.")]),
        edge("finding", "reduced proliferation after TP53 loss", "supports", "conclusion",
             "TP53 loss impairs proliferation",
             [mention("P1", "r1-p3",
                      "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss.",
                      support="indirect", strength="indirect", covers=["subject"])],
             confidence={"level": "medium", "basis": "single_mention", "reason": "他人转述"}),
        edge("researcher", "Kim et al.", "associated_with", "finding",
             "reduced proliferation after TP53 loss",
             [mention("P1", "r1-p3",
                      "This is consistent with Kim et al., who reported reduced proliferation after TP53 loss.",
                      support="indirect", strength="indirect")]),
    ]
    for e in edges:
        e.pop("description", None)
    K.assign_edge_ids(edges)
    eid = {(e["subject_id"], e["predicate"], e["object_id"]): e["edge_id"] for e in edges}

    decisions = [
        {"action": "merge", "level": "type",
         "left": {"source_id": "P1", "node_id": nid("method", "CRISPR-Cas9"), "name": "CRISPR-Cas9"},
         "right": {"source_id": "P2", "node_id": nid("method", "CRISPR-Cas9"), "name": "CRISPR/Cas9"},
         "basis": ["hyphenation", "same_definition"],
         "evidence": [mention("P1", "m1-p2",
                              "CRISPR-Cas9 ribonucleoproteins were delivered into HeLa cells by lentiviral transduction."),
                      mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells")],
         "reason": "两篇都指 Cas9 核酸酶；差异仅在分隔符写法",
         "risk": "若 P2 实际使用 SaCas9 则误合",
         "merged_into": nid("method", "CRISPR-Cas9"), "status": "asserted"},
        {"action": "keep_separate", "level": "instance",
         "left": {"source_id": "P1", "node_id": nid("material", "HeLa cells (ATCC CCL-2, passage 12)"),
                  "name": "HeLa cells (ATCC CCL-2, passage 12)"},
         "right": {"source_id": "P2", "node_id": nid("material", "HeLa cells"), "name": "HeLa cells"},
         "basis": ["different_level", "different_strain"],
         "evidence": [mention("P1", "m1-p1",
                              "HeLa cells (ATCC CCL-2, passage 12) were cultured in DMEM with 10% FBS at 37 °C."),
                      mention("P2", "ab-p1", "CRISPR/Cas9 editing of TP53 in HeLa cells")],
         "reason": "P1 给的是带目录号与传代数的具体批次，P2 只说 HeLa 细胞系；不是同一物理样品",
         "risk": "若合并会把两篇的实验条件当成同一体系",
         "merged_into": None, "status": "asserted"},
    ]
    K.assign_decision_ids(decisions)

    conflicts = [{
        "conflict_group": "C1",
        "description": "P1 报告 TP53 敲低降低活力/损害增殖，P2 报告无显著变化——方向相反。"
                       "两条结论与它们之间的 contradicts 边均标 conflicted，不替作者裁决。",
        "refs": [eid[(nid("conclusion", "TP53 loss did not impair proliferation"),
                      "contradicts",
                      nid("conclusion", "TP53 loss impairs proliferation"))],
                 nid("conclusion", "TP53 loss impairs proliferation"),
                 nid("conclusion", "TP53 loss did not impair proliferation")],
        "resolution": None,
    }]

    return {
        "schema": K.SCHEMA_GRAPH, "case_id": CASE_ID,
        "corpus": {"papers": [
            {"source_id": "P1", "role": "primary", "doi": "10.0000/selftest.a"},
            {"source_id": "P2", "role": "secondary", "doi": "10.0000/selftest.b"}]},
        "nodes": nodes, "edges": edges,
        "alignment": {"decisions": decisions},
        "conflicts": conflicts,
        "status": "success",
        "status_reason": "合成自测语料上的金标准图：覆盖 6 类必抽实体、9 种关系、2 条对齐决策、1 组冲突",
        "stats": {"nodes": len(nodes), "edges": len(edges)},
    }


# ---------------------------------------------------------------- 运行工具

def run(script, args, expect_rc=None):
    cmd = [PY, os.path.join(HERE, script)] + args
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if expect_rc is not None and p.returncode != expect_rc:
        return p
    return p


def run_verify(work):
    """在进程内跑核验，返回 (rc, verification dict)。"""
    buf = io.StringIO()
    argv = sys.argv
    sys.argv = ["kg_verify.py", "--work", work]
    try:
        with contextlib.redirect_stdout(buf):
            rc = kg_verify.main()
    finally:
        sys.argv = argv
    return rc, K.read_json(os.path.join(work, "verification.json")) or {}


def codes_of(v):
    return {c["code"] for c in (v.get("checks") or []) if c["status"] == "fail"}


# ---------------------------------------------------------------- 缺陷注入

def mutate_drop_mentions(g):
    g["nodes"][0]["mentions"] = []
    return g


def mutate_fake_paragraph(g):
    g["nodes"][0]["mentions"][0]["paragraph_id"] = "p999"
    return g


def mutate_paraphrase(g):
    g["nodes"][1]["mentions"][0]["quote"] = "HeLa cells were grown in standard medium."
    return g


def mutate_short_quote(g):
    g["nodes"][1]["mentions"][0]["quote"] = "HeLa cells"
    return g


def mutate_dup_node(g):
    dup = copy.deepcopy(g["nodes"][0])
    dup["node_id"] = "N999"
    g["nodes"].append(dup)
    return g


def mutate_bad_type(g):
    g["nodes"][0]["type"] = "concept"
    return g


def mutate_bad_predicate(g):
    g["edges"][0]["predicate"] = "improves"
    return g


def mutate_missing_endpoint(g):
    g["edges"][0]["object_id"] = "N888"
    return g


def mutate_wrong_direction(g):
    # uses_method 的客体必须是 method；这里塞一个 material
    e = g["edges"][0]
    e["predicate"] = "uses_method"
    e["object_id"] = g["nodes"][1]["node_id"]
    return g


def mutate_self_loop(g):
    e = g["edges"][0]
    e["object_id"] = e["subject_id"]
    return g


def mutate_dup_triple(g):
    dup = copy.deepcopy(g["edges"][0])
    dup["edge_id"] = "E999"
    g["edges"].append(dup)
    return g


def mutate_negation_lost(g):
    for e in g["edges"]:
        if any("did not" in x["quote"] for x in e["evidence"]):
            e["polarity"] = "affirm"
            e["qualifiers"]["other"] = None
            return g
    return g


def mutate_hedge_upgraded(g):
    for e in g["edges"]:
        if any("suggest" in x["quote"] for x in e["evidence"]):
            e["modality"] = "asserted"
            return g
    return g


def mutate_qualifier_not_in_quote(g):
    g["edges"][2]["qualifiers"]["scope"] = "in a completely different experiment setup"
    return g


def mutate_number_not_in_evidence(g):
    for n in g["nodes"]:
        if n["type"] == "finding":
            n["name"] = "reduced viability by 87%"
            n["attrs"] = {"value": "87"}
            return g
    return g


def mutate_cross_paper_edge(g):
    for e in g["edges"]:
        if e["predicate"] == "uses_material" and len({x["source_id"] for x in e["evidence"]}) == 1:
            other = "P2" if e["evidence"][0]["source_id"] == "P1" else "P1"
            pid = "s2-p4" if other == "P2" else "abs-p1"
            q = ("The goal of this task was to knock out TP53 and measure viability." if other == "P2"
                 else "We used CRISPR-Cas9 to knock out TP53 in HeLa cells and measured viability.")
            e["evidence"].append(mention(other, pid, q))
            return g
    return g


def mutate_decision_no_evidence(g):
    g["alignment"]["decisions"][0]["evidence"] = []
    return g


def mutate_instance_cross_paper(g):
    for n in g["nodes"]:
        if n.get("level") == "instance":
            n["mentions"].append(mention("P2", "ab-p1",
                                         "CRISPR/Cas9 editing of TP53 in HeLa cells did not reduce viability (p = 0.62)."))
            n["papers"] = ["P1", "P2"]
            return g
    return g


def mutate_too_few_queries(q):
    q["queries"] = q["queries"][:2]
    return q


def mutate_query_unknown_node(q):
    q["queries"][0]["nodes"] = ["N777"]
    return q


def mutate_success_with_blocking(g):
    g["nodes"][0]["mentions"] = []
    g["status"] = "success"
    return g


def mutate_missing_schema(g):
    g.pop("schema", None)
    return g


def mutate_conflict_ref(g):
    g["conflicts"][0]["refs"] = [g["edges"][0]["edge_id"]]
    return g


def mutate_papers_beyond_mentions(g):
    for n in g["nodes"]:
        if n["papers"] == ["P1"]:
            n["papers"] = ["P1", "P2"]
            return g
    return g


def mutate_name_not_in_quote(g):
    for n in g["nodes"]:
        if n["type"] == "researcher":
            n["name"] = "Someone Else Entirely"
            n["aliases"] = []
            return g
    return g


def mutate_no_undetermined(q):
    for item in q["queries"]:
        item["undetermined"] = []
    return q


def mutate_case_id(g):
    g["case_id"] = "wrong-case-id"
    return g


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="临时工作目录（默认系统 temp）")
    ap.add_argument("--report", default=os.path.join(os.path.dirname(HERE), "tests",
                                                     "selftest_report.json"))
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    base = args.out or tempfile.mkdtemp(prefix="kg_selftest_")
    if os.path.isdir(base) and args.out:
        shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base, exist_ok=True)
    inp = os.path.join(base, "input")
    work = os.path.join(base, "work")
    out = os.path.join(base, "output")
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    write_input(inp)

    # ============================================ 正向链路
    p = run("kg_parse.py", ["--input", inp, "--out", work])
    n_paras = len(P1) + len(P2)
    summ = K.read_json(os.path.join(work, "parse_summary.json")) or {}
    record("P01 kg_parse 解析两篇合成语料", p.returncode == 0 and summ.get("paragraphs") == n_paras,
           f"rc={p.returncode} paragraphs={summ.get('paragraphs')} 期望 {n_paras}")

    corpus = K.read_json(os.path.join(work, "corpus.json")) or {}
    roles = {pp["source_id"]: pp.get("role") for pp in (corpus.get("papers") or [])}
    record("P02 primary/secondary 角色未错位", roles.get("P1") == "primary" and roles.get("P2") == "secondary",
           str(roles))

    p = run("kg_candidates.py", ["--work", work])
    cs = K.read_json(os.path.join(work, "cand_summary.json")) or {}
    record("P03 候选句与提及非空", p.returncode == 0 and cs.get("candidates", 0) > 5 and cs.get("mentions", 0) > 10,
           f"candidates={cs.get('candidates')} mentions={cs.get('mentions')}")

    p = run("kg_align.py", ["--work", work])
    al = K.read_json(os.path.join(work, "alignment.json")) or {}
    merged = [d for d in (al.get("decisions") or []) if d["action"] == "merge"]
    record("P04 对齐能识别 CRISPR-Cas9 / CRISPR/Cas9 同形变体",
           any("crispr" in K.norm_key((d["left"].get("name") or "")) for d in merged),
           f"merge={len(merged)}")
    record("P05 每条自动决策都带两侧证据",
           all(len(d.get("evidence") or []) >= 2 for d in (al.get("decisions") or [])),
           f"decisions={len(al.get('decisions') or [])}")

    p = run("kg_build.py", ["--work", work, "--force"])
    b = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
    record("P06 骨架图能生成", p.returncode == 0 and b.get("nodes", 0) >= 3, p.stdout.strip()[:160])

    # 写金标准图（注意顺序：核验要能看到 queries.json 与导出件，才能判 K21/K24/K31）
    K.write_json(os.path.join(work, "graph.json"), golden_graph())

    p = run("kg_query.py", ["--work", work, "--propose"])
    qs = K.read_json(os.path.join(work, "queries_spec.json")) or {}
    record("P08 自动拟题 ≥3 条", p.returncode == 0 and len(qs.get("queries") or []) >= 3,
           f"proposed={len(qs.get('queries') or [])}")

    p = run("kg_query.py", ["--work", work])
    qd = K.read_json(os.path.join(work, "queries.json")) or {}
    executed = [q for q in (qd.get("queries") or []) if q.get("executed")]
    record("P09 查询真执行且 ≥3 条", len(executed) >= 3, f"executed={len(executed)}")
    record("P10 至少一条查询给出『无法确定』",
           any(q.get("undetermined") for q in executed),
           f"with_undetermined={sum(1 for q in executed if q.get('undetermined'))}")
    record("P11 查询证据可回原文",
           all(q.get("evidence") for q in executed), f"{sum(1 for q in executed if not q.get('evidence'))} 条无证据")

    p = run("kg_export.py", ["--work", work, "--out", out])
    import xml.etree.ElementTree as ET
    gml = os.path.join(out, "graph.graphml")
    gml_ok = os.path.isfile(gml)
    if gml_ok:
        try:
            root = ET.parse(gml).getroot()
            ns = "{http://graphml.graphdrawing.org/xmlns}"
            gn = len(root.findall(f".//{ns}node"))
            gml_ok = (gn == len(golden_graph()["nodes"]))
        except Exception:
            gml_ok = False
    record("P12 导出 CSV/GraphML 且 GraphML 可解析、节点数一致", p.returncode == 0 and gml_ok,
           p.stdout.strip()[:160])

    rc, v = run_verify(work)
    record("P07 金标准图机械核验通过（无 blocking/major）",
           rc == 0 and not v.get("blocking_failures") and not v.get("major_failures"),
           f"rc={rc} fail={sorted(codes_of(v))}")

    p = run("kg_assemble.py", ["--work", work, "--out", out, "--case", os.path.join(inp, "case.json")])
    res = K.read_json(os.path.join(out, "result.json")) or {}
    record("P13 assemble 产出 success 且 case_id 正确",
           p.returncode == 0 and res.get("status") == "success" and res.get("case_id") == CASE_ID,
           f"status={res.get('status')} rc={p.returncode}")
    cm = res.get("contract_mapping") or {}
    record("P14 output_contract 全部键有交代",
           set(cm) >= {"graph", "queries", "alignment", "status", "coverage", "uncertainties"}
           and all(v.get("satisfied") is not None for v in cm.values()), f"keys={sorted(cm)}")
    record("P15 result.json 含全部顶层字段",
           all(k in res for k in ("schema", "case_id", "status", "graph", "queries",
                                  "conflicts", "uncertainties", "coverage", "contract_mapping",
                                  "verification", "artifacts")), str(sorted(res))[:200])

    # 确定性：assemble 之后再连跑两次核验，失败集合应完全一致
    _, v_a = run_verify(work)
    _, v_b = run_verify(work)
    record("P16 核验确定性（连跑两次失败集合一致）", codes_of(v_a) == codes_of(v_b),
           f"{sorted(codes_of(v_a))} vs {sorted(codes_of(v_b))}")

    # ============================================ 缺陷注入
    base_graph = golden_graph()
    base_queries = K.read_json(os.path.join(work, "queries.json")) or {}
    defects = [
        ("D01 节点无 mention", "K07", mutate_drop_mentions, "graph"),
        ("D02 编造段落 id", "K04", mutate_fake_paragraph, "graph"),
        ("D03 quote 被改写", "K05", mutate_paraphrase, "graph"),
        ("D04 quote 过短", "K06", mutate_short_quote, "graph"),
        ("D05 同 type 同 norm_key 重复节点", "K08", mutate_dup_node, "graph"),
        ("D06 非法实体类型", "K09", mutate_bad_type, "graph"),
        ("D07 非法谓词", "K10", mutate_bad_predicate, "graph"),
        ("D08 边端点不存在", "K11", mutate_missing_endpoint, "graph"),
        ("D09 方向/类型不合法", "K12", mutate_wrong_direction, "graph"),
        ("D10 自环", "K13", mutate_self_loop, "graph"),
        ("D11 重复三元组无 dup_of", "K14", mutate_dup_triple, "graph"),
        ("D12 否定丢失", "K15", mutate_negation_lost, "graph"),
        ("D13 情态被升级", "K15", mutate_hedge_upgraded, "graph"),
        ("D14 qualifier 不在原文", "K16", mutate_qualifier_not_in_quote, "graph"),
        ("D15 数字在证据里找不到", "K17", mutate_number_not_in_evidence, "graph"),
        ("D16 普通边混入两篇证据", "K18", mutate_cross_paper_edge, "graph"),
        ("D17 对齐决策无证据", "K19", mutate_decision_no_evidence, "graph"),
        ("D18 instance 跨篇误合", "K20", mutate_instance_cross_paper, "graph"),
        ("D19 success 但带 blocking", "K23", mutate_success_with_blocking, "graph"),
        ("D20 缺 schema 顶层键", "K24", mutate_missing_schema, "graph"),
        ("D21 conflicts 引用未标 conflicted", "K25", mutate_conflict_ref, "graph"),
        ("D22 papers 超出 mentions", "K28", mutate_papers_beyond_mentions, "graph"),
        ("D23 节点名不在证据里", "K27", mutate_name_not_in_quote, "graph"),
        ("D24 case_id 不一致", "K02", mutate_case_id, "graph"),
        ("D25 查询少于 3 条", "K21", mutate_too_few_queries, "queries"),
        ("D26 查询引用不存在的节点", "K21", mutate_query_unknown_node, "queries"),
        ("D27 没有任何『无法确定』", "K29", mutate_no_undetermined, "queries"),
    ]
    for name, expect, fn, kind in defects:
        dw = os.path.join(base, "defect_" + name.split()[0])
        os.makedirs(dw, exist_ok=True)
        for f in ("paragraphs.jsonl", "corpus.json", "anchors.csv"):
            src = os.path.join(work, f)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(dw, f))
        if kind == "graph":
            K.write_json(os.path.join(dw, "graph.json"), fn(copy.deepcopy(base_graph)))
            K.write_json(os.path.join(dw, "queries.json"), copy.deepcopy(base_queries))
        else:
            K.write_json(os.path.join(dw, "graph.json"), copy.deepcopy(base_graph))
            K.write_json(os.path.join(dw, "queries.json"), fn(copy.deepcopy(base_queries)))
        _, dv = run_verify(dw)
        codes = codes_of(dv)
        record(f"{name} → {expect}", expect in codes, f"实际触发 {sorted(codes)}")

    # ============================================ 健壮性
    inp2 = os.path.join(base, "input_alt")
    work2 = os.path.join(base, "work_alt")
    write_input(inp2, alt_shape=True)
    p = run("kg_parse.py", ["--input", inp2, "--out", work2])
    s2 = K.read_json(os.path.join(work2, "parse_summary.json")) or {}
    record("R01 输入字段名变体仍能解析", p.returncode == 0 and (s2.get("paragraphs") or 0) >= 10,
           f"rc={p.returncode} paragraphs={s2.get('paragraphs')}")

    empty = os.path.join(base, "input_empty")
    os.makedirs(empty, exist_ok=True)
    K.write_json(os.path.join(empty, "case.json"), {"case_id": "empty"})
    p = run("kg_parse.py", ["--input", empty, "--out", os.path.join(base, "work_empty")])
    record("R02 空输入诚实失败（rc=2，不编内容）", p.returncode == 2, f"rc={p.returncode}")

    work3 = os.path.join(base, "work_nograph")
    os.makedirs(work3, exist_ok=True)
    shutil.copyfile(os.path.join(work, "corpus.json"), os.path.join(work3, "corpus.json"))
    shutil.copyfile(os.path.join(work, "paragraphs.jsonl"), os.path.join(work3, "paragraphs.jsonl"))
    p = run("kg_assemble.py", ["--work", work3, "--out", os.path.join(base, "out_nograph"),
                               "--case", os.path.join(inp, "case.json")])
    r3 = K.read_json(os.path.join(base, "out_nograph", "result.json")) or {}
    record("R03 缺 graph.json 时 result.json 诚实 failed", p.returncode == 0 and r3.get("status") == "failed",
           f"status={r3.get('status')}")

    p = run("kg_export.py", ["--work", work3, "--out", os.path.join(base, "out_export_fail")])
    record("R04 缺 graph.json 时 export 拒绝产出半成品（rc=2）", p.returncode == 2, f"rc={p.returncode}")

    # 陈旧核验：改图后不重验，assemble 必须压低 status
    work4 = os.path.join(base, "work_stale")
    os.makedirs(work4, exist_ok=True)
    for f in ("paragraphs.jsonl", "corpus.json", "queries.json"):
        src = os.path.join(work, f)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(work4, f))
    shutil.copyfile(os.path.join(work, "verification.json"), os.path.join(work4, "verification.json"))
    import time
    time.sleep(0.05)
    g4 = golden_graph()
    K.write_json(os.path.join(work4, "graph.json"), g4)   # 比 verification.json 新
    p = run("kg_assemble.py", ["--work", work4, "--out", os.path.join(base, "out_stale"),
                               "--case", os.path.join(inp, "case.json")])
    r4 = K.read_json(os.path.join(base, "out_stale", "result.json")) or {}
    kinds = {u.get("kind") for u in (r4.get("uncertainties") or [])}
    record("R05 核验陈旧时 status 被压到 partial 并记账",
           r4.get("status") == "partial" and "verification_stale" in kinds,
           f"status={r4.get('status')} kinds={sorted(kinds)}")

    # ============================================ XML 交叉核对：策略差异 vs 真问题
    from xml.sax.saxutils import escape as _xesc

    def make_xml_input(tag, extras):
        """造一份带 secondary-publisher.xml 的输入；extras 是追加到 P2 材料里的 (pid, text)。"""
        d = os.path.join(base, "xml_" + tag)
        os.makedirs(d, exist_ok=True)
        p1 = {"source_id": "P1", "role": "primary", "doi": "10.0000/selftest.a",
              "title": "Synthetic Study A (虚构)", "license": "CC BY 4.0",
              "paragraphs": para_rows(P1, "P1")}
        rows = para_rows(P2, "P2")
        rows = rows + [{"paragraph_id": pid, "section": "Supplement", "section_id": "supp",
                        "type": "body", "order": len(rows) + i + 1, "text": text}
                       for i, (pid, text) in enumerate(extras)]
        p2 = {"source_id": "P2", "role": "secondary", "doi": "10.0000/selftest.b",
              "title": "Synthetic Study B (虚构)", "license": "CC BY 4.0", "paragraphs": rows}
        K.write_json(os.path.join(d, "primary-material.json"), {"papers": [p1]})
        K.write_json(os.path.join(d, "secondary-material.json"), {"papers": [p2]})
        K.write_json(os.path.join(d, "case.json"), {"case_id": CASE_ID})
        parts = ['<?xml version="1.0" encoding="UTF-8"?><article><front><article-meta>'
                 '<article-id pub-id-type="doi">10.0000/selftest.b</article-id>'
                 '<title-group><article-title>Synthetic Study B</article-title></title-group>'
                 '</article-meta></front><body><sec id="s2"><title>Results</title>']
        for pid, sec, typ, text in P2:
            parts.append(f'<p id="{pid}">{_xesc(text)}</p>')
        parts.append('</sec><supplementary-material><p id="sup-p1">'
                     'The online version contains supplementary material available at '
                     '10.0000/selftest.b.</p></supplementary-material></body></article>')
        with open(os.path.join(d, "secondary-publisher.xml"), "w", encoding="utf-8") as fh:
            fh.write("".join(parts))
        return d

    def crosscheck_of(tag, extras):
        d = make_xml_input(tag, extras)
        w = os.path.join(base, "work_xml_" + tag)
        os.makedirs(w, exist_ok=True)
        p = run("kg_parse.py", ["--input", d, "--out", w])
        c = K.read_json(os.path.join(w, "corpus.json")) or {}
        s = K.read_json(os.path.join(w, "parse_summary.json")) or {}
        return p, (c.get("xml_crosscheck") or {}), [x.get("kind") for x in (s.get("warnings") or [])]

    p, x, kinds = crosscheck_of("clean", [])
    record("R06 XML 与材料一致时判 consistent 且不报 xml 警告",
           p.returncode == 0 and x.get("verdict") == "consistent"
           and not [k for k in kinds if str(k).startswith("xml_")],
           f"rc={p.returncode} verdict={x.get('verdict')} warnings={kinds}")

    boiler = "The online version contains supplementary material available at 10.0000/selftest.b."
    p, x, kinds = crosscheck_of("policy", [("sup-extra", boiler)])
    record("R07 段落只出现在被跳过的块里 → consistent + policy 警告（不算数据问题）",
           x.get("verdict") == "consistent" and "xml_crosscheck_policy" in kinds
           and "xml_crosscheck" not in kinds,
           f"verdict={x.get('verdict')} warnings={kinds} "
           f"skipped={x.get('text_in_skipped_block')}")

    p, x, kinds = crosscheck_of("fake", [("fake-1", "This sentence exists nowhere in the source XML at all.")])
    record("R08 材料里有原文找不到的段落 → partial + xml_crosscheck（真问题要被抓）",
           x.get("verdict") == "partial" and "xml_crosscheck" in kinds
           and "fake-1" in (x.get("text_not_found_in_xml") or []),
           f"verdict={x.get('verdict')} warnings={kinds} "
           f"not_found={x.get('text_not_found_in_xml')}")

    # ============================================ 汇总
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    report = {
        "schema": "litkg/selftest/v1",
        "skill": K.SKILL_NAME, "version": K.VERSION,
        "generated_at": K.now_iso(),
        "corpus": "合成两篇（虚构作者/数值），不读 examples/、不联网",
        "total": total, "passed": passed, "failed": total - passed,
        "status": "pass" if passed == total else "fail",
        "cases": RESULTS,
        "note": ("这是**自测**结果，不是平台案例成绩。合成语料的数值与作者是虚构的，"
                 "只用于验证脚本链条与缺陷检出能力。"),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    K.write_json(args.report, report)
    print("")
    print(f"{passed}/{total} passed  → {args.report}")
    if not args.keep and not args.out:
        shutil.rmtree(base, ignore_errors=True)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
