#!/usr/bin/env python3
"""kg_build.py — 从候选句机械搭一版**骨架图**（无模型也能跑出的下限）。

    python3 kg_build.py --work /app/work

它做的事情很有限，但每一条都有原文证据：
  * 节点：实体候选里出现 ≥2 次、或跨篇出现的具体术语（通用词表里的空词被过滤）；
  * 边：在候选句里找类型组合合法的 (主体, 谓词, 客体) 对，quote 直接取该句（原文连续片段）；
  * 对齐：直接吸收 kg_align.py 的 auto 决策。

**这不是本 Skill 的最终形态**。最终形态是 Agent 读 candidates.md / digest.md 后写出的
`graph.json`（可以有 finding/conclusion 层、可以补跨句关系）。骨架图的作用是：
  1) 预算耗尽时仍有可交付的、带证据的图谱；
  2) 给 Agent 一个能立刻 verify 的起点。

产物：<work>/graph.json（若已存在则不覆盖，除非 --force）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K
import kg_align as A

# 这些词太泛，单独成节点只会把图撑爆；跨篇出现的仍保留（它们是真实的对齐对象）
GENERIC = {
    "cells", "cell", "cell-lines", "protein", "proteins", "rna", "dna", "mice", "mouse",
    "rat", "rats", "medium", "serum", "vector", "vectors", "lysate", "antibody", "antibodies",
    "sample", "samples", "patient", "patients", "group", "groups", "control", "controls",
    "level", "levels", "value", "values", "result", "results", "data", "dataset-generic",
    "using", "study", "studies", "method", "methods", "analysis", "figure", "table",
}

# 谓词 → 允许的主体类型优先序（None=不限）
def pick_pair(ents, pred):
    """在一句的实体里找一组类型合法的 (subject, object)。ents 保持原文出现顺序。"""
    spec = K.RELATIONS.get(pred)
    if not spec:
        return None
    subj_ok, obj_ok = spec["subj"], spec["obj"]

    def ok(types, allowed):
        return allowed is None or (types in allowed)

    cand = [e for e in ents if e.get("type") in K.ENTITY_TYPES]
    # 顺序对：先出现的当主体（符合英文/中文的"主语在前"惯例）
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            s, o = cand[i], cand[j]
            if s["norm_key"] == o["norm_key"]:
                continue
            if ok(s["type"], subj_ok) and ok(o["type"], obj_ok):
                return s, o
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--force", action="store_true", help="覆盖已有 graph.json")
    ap.add_argument("--min-mentions", type=int, default=2)
    ap.add_argument("--max-nodes", type=int, default=220)
    ap.add_argument("--max-edges", type=int, default=400)
    args = ap.parse_args()

    work = args.work
    target = os.path.join(work, "graph.json")
    if os.path.isfile(target) and not args.force:
        print(json.dumps({"ok": False, "reason": "graph.json already exists (use --force)"},
                         ensure_ascii=False))
        return 0

    paras = K.read_jsonl(os.path.join(work, "paragraphs.jsonl"))
    cands = K.read_jsonl(os.path.join(work, "candidates.jsonl"))
    entities = (K.read_json(os.path.join(work, "entities.json")) or {}).get("entities") or []
    corpus = K.read_json(os.path.join(work, "corpus.json")) or {}
    if not paras or not entities:
        print(json.dumps({"ok": False, "reason": "run kg_parse.py + kg_candidates.py first"},
                         ensure_ascii=False))
        return 2

    # ---- 选节点
    keep = []
    for e in entities:
        nk = e["norm_key"]
        cross = bool(e.get("cross_paper"))
        if nk in GENERIC and not cross:
            continue
        if not cross and e.get("mentions", 0) < args.min_mentions:
            continue
        keep.append(e)
    keep.sort(key=lambda e: (-len(e["papers"]), -e["mentions"], e["type"], e["norm_key"]))
    keep = keep[:args.max_nodes]

    # ---- 建节点 + 收集 mentions（从 mentions.jsonl 取原文连续句）
    mentions_by_key = {}
    for m in K.read_jsonl(os.path.join(work, "mentions.jsonl")):
        mentions_by_key.setdefault((m["type_guess"], K.norm_key(m["surface"])), []).append(m)

    nodes = []
    for e in keep:
        nk, etype = e["norm_key"], e["type"]
        msrc = mentions_by_key.get((etype, nk), [])
        mentions, seen = [], set()
        for m in msrc[:6]:
            key = (m["source_id"], m["paragraph_id"], m["sentence"])
            if key in seen:
                continue
            seen.add(key)
            mentions.append({"source_id": m["source_id"], "paragraph_id": m["paragraph_id"],
                             "quote": m["sentence"], "surface": m["surface"]})
        if not mentions:
            continue
        level = "instance" if A.looks_like_instance(e["canonical_surface"]) else "type"
        nodes.append({
            "node_id": None, "type": etype, "name": e["canonical_surface"], "norm_key": nk,
            "level": level,
            "aliases": [{"surface": s, "source_id": (msrc[0]["source_id"] if msrc else None)}
                        for s in e.get("variants", {}) if s != e["canonical_surface"]],
            "mentions": mentions,
            "papers": sorted({m["source_id"] for m in mentions}),
            "attrs": {}, "status": "asserted",
        })
    K.assign_node_ids(nodes)
    id_by_key = {(n["type"], n["norm_key"]): n["node_id"] for n in nodes}

    # ---- 建边
    edges, seen_triple = [], set()
    for c in cands:
        pred = c.get("predicate_hint")
        if pred not in K.RELATIONS or pred in ("same_as",):
            continue
        ents = [{"type": x["type"], "norm_key": K.norm_key(x["surface"]), "surface": x["surface"]}
                for x in (c.get("entities") or [])]
        pair = pick_pair(ents, pred)
        if not pair:
            continue
        s, o = pair
        sid_ = id_by_key.get((s["type"], s["norm_key"]))
        oid_ = id_by_key.get((o["type"], o["norm_key"]))
        if not sid_ or not oid_ or sid_ == oid_:
            continue
        key = (sid_, pred, oid_)
        if key in seen_triple:
            continue
        seen_triple.add(key)
        negs = c.get("negations") or []
        heds = c.get("hedges") or []
        edges.append({
            "edge_id": None, "subject_id": sid_, "predicate": pred, "object_id": oid_,
            "polarity": "negate" if negs else "affirm",
            "modality": "hypothesis" if K.has_hypothesis(c["sentence"]) else
                        ("hedged" if heds else "asserted"),
            "qualifiers": {"scope": None, "conditions": None, "comparator": None,
                           "dataset": None, "units": None,
                           "other": ("negation:" + ",".join(negs)) if negs else None},
            "evidence": [{"source_id": c["source_id"], "paragraph_id": c["paragraph_id"],
                          "quote": c["sentence"], "support": "direct", "strength": "direct",
                          "covers": ["subject", "predicate", "object"]}],
            "papers": [c["source_id"]],
            "status": "asserted",
            "confidence": {"level": "medium", "basis": "single_mention",
                           "reason": "由候选句机械配对生成，语义需人工复核"},
            "derived_from": [c["cand_id"]],
        })
        if len(edges) >= args.max_edges:
            break
    K.assign_edge_ids([e for e in edges])
    # 去掉引用了被过滤节点的边（pick_pair 已保证端点存在，这里双保险）
    edges = [e for e in edges if e["subject_id"] in {n["node_id"] for n in nodes}
             and e["object_id"] in {n["node_id"] for n in nodes}]
    K.assign_edge_ids(edges)

    # ---- 吸收 align 的 auto 决策
    align = K.read_json(os.path.join(work, "alignment.json")) or {}
    decisions = []
    for d in (align.get("decisions") or []):
        d2 = dict(d)
        for side in ("left", "right"):
            nm = (d2.get(side) or {}).get("name")
            if nm:
                nid = id_by_key.get(((d2.get(side) or {}).get("type") or
                                     _type_of(nodes, nm), K.norm_key(nm)))
                d2[side] = {**d2[side], "node_id": nid}
        decisions.append(d2)

    graph = {
        "schema": K.SCHEMA_GRAPH,
        "case_id": corpus.get("case_id"),
        "corpus": {"papers": corpus.get("papers") or []},
        "nodes": nodes,
        "edges": edges,
        "alignment": {"decisions": decisions},
        "conflicts": [],
        "status": "partial",
        "status_reason": ("骨架图：节点与边由候选句机械生成，覆盖关系类型有限；"
                          "finding/conclusion 层与跨句关系尚未补全"),
        "stats": {"nodes": len(nodes), "edges": len(edges), "decisions": len(decisions),
                  "papers": len(corpus.get("papers") or [])},
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
    }
    K.write_json(target, graph)
    print(json.dumps({"ok": True, "nodes": len(nodes), "edges": len(edges),
                      "decisions": len(decisions), "graph": target}, ensure_ascii=False))
    return 0


def _type_of(nodes, name):
    nk = K.norm_key(name)
    for n in nodes:
        if n["norm_key"] == nk:
            return n["type"]
    return ""


if __name__ == "__main__":
    sys.exit(main())
