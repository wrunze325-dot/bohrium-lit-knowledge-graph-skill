#!/usr/bin/env python3
"""kg_query.py — 真的在图谱上跑查询，并把答案、子图、证据、"查不到"一起交出来。

    python3 kg_query.py --work /app/work --propose     # 按图内容自动拟 5 条可执行查询
    python3 kg_query.py --work /app/work               # 执行 queries_spec.json

设计要点：
  * 查询是**声明式 spec**（json），执行器在本地跑；不是"描述一下我们会怎么查"。
  * 每条结果都必须带 `evidence`（能回原文的 source_id + paragraph_id + quote）。
  * 查不到不是错误：写进 `undetermined[]`，说明缺什么/为什么缺/怎么补。
  * **绝不把两篇的条件/样本/数值合成一个结论**：跨篇结果按论文分列，`fused=false`。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K


# ---------------------------------------------------------------- 取数工具

class Graph:
    def __init__(self, g, paras, decisions):
        self.raw = g
        self.nodes = {n.get("node_id"): n for n in (g.get("nodes") or [])}
        self.edges = {e.get("edge_id"): e for e in (g.get("edges") or [])}
        self.paras = {(p["source_id"], str(p["paragraph_id"])): p for p in paras}
        self.decisions = decisions or []

    def name(self, nid):
        return (self.nodes.get(nid) or {}).get("name") or nid

    def ntype(self, nid):
        return (self.nodes.get(nid) or {}).get("type")

    def papers(self, nid):
        return sorted((self.nodes.get(nid) or {}).get("papers") or [])

    def by_name(self, text, types=None, fuzzy=True):
        hit = []
        nk = K.norm_key(text)
        for nid, n in self.nodes.items():
            if types and n.get("type") not in types:
                continue
            cands = {n.get("norm_key")} | {K.norm_key(a.get("surface")) for a in (n.get("aliases") or [])}
            if nk in cands:
                hit.append(nid)
            elif fuzzy and nk and (nk in (n.get("norm_key") or "") or
                                   (n.get("norm_key") or "") in nk) and len(nk) >= 4:
                hit.append(nid)
        return hit

    def out_edges(self, nid, pred=None):
        return [e for e in self.edges.values()
                if e.get("subject_id") == nid and (pred is None or e.get("predicate") == pred)]

    def in_edges(self, nid, pred=None):
        return [e for e in self.edges.values()
                if e.get("object_id") == nid and (pred is None or e.get("predicate") == pred)]

    def evidence_of(self, edge_ids=None, node_ids=None):
        ev = []
        for e in self.edges.values():
            if edge_ids and e.get("edge_id") not in edge_ids:
                continue
            if node_ids and not ({e.get("subject_id"), e.get("object_id")} & set(node_ids)):
                continue
            ev.extend(e.get("evidence") or [])
        for nid in (node_ids or []):
            ev.extend((self.nodes.get(nid) or {}).get("mentions") or [])
        seen, out = set(), []
        for item in ev:
            key = (item.get("source_id"), str(item.get("paragraph_id")), item.get("quote"))
            if key in seen or not item.get("quote"):
                continue
            seen.add(key)
            out.append({"source_id": item.get("source_id"),
                        "paragraph_id": item.get("paragraph_id"),
                        "quote": item.get("quote")})
        return out

    def edge_rows(self, edge_ids):
        rows = []
        for eid in edge_ids:
            e = self.edges.get(eid)
            if not e:
                continue
            rows.append({"edge_id": eid,
                         "triple": f"{self.name(e.get('subject_id'))} —[{e.get('predicate')}]→ "
                                   f"{self.name(e.get('object_id'))}",
                         "subject_id": e.get("subject_id"), "predicate": e.get("predicate"),
                         "object_id": e.get("object_id"),
                         "source_ids": sorted({x.get("source_id") for x in (e.get("evidence") or [])})})
        return rows


# ---------------------------------------------------------------- 查询模板

def t_shared_concept(g: Graph, params):
    """同一个概念在两篇里各自以什么出现、各自的关系是什么。"""
    term = params.get("term") or ""
    types = params.get("types")
    nids = g.by_name(term, types)
    if not nids:
        return {"answer": f"图中没有与「{term}」对应的节点。",
                "nodes": [], "edges": [],
                "undetermined": [{"what": f"「{term}」在两篇论文中的指称",
                                  "why": "该写法未出现在抽取出的节点/别名里",
                                  "how_to_resolve": "用 candidates.md 的 mentions 反查原文再补节点"}]}
    per_paper, eids, und = {}, [], []
    for nid in nids:
        for sid in g.papers(nid):
            es = [e for e in g.edges.values()
                  if e.get("subject_id") == nid or e.get("object_id") == nid]
            for e in es:
                if sid in {x.get("source_id") for x in (e.get("evidence") or [])}:
                    if e["edge_id"] not in eids:
                        eids.append(e["edge_id"])
            rels = [f"{e.get('predicate')}" for e in es]
            per_paper.setdefault(sid, []).append({
                "node_id": nid, "name": g.name(nid), "type": g.ntype(nid),
                "papers": g.papers(nid), "relations": sorted(set(rels))})
    dec = [d for d in g.decisions
           if K.norm_key((d.get("left") or {}).get("name", "")) in {K.norm_key(term)}
           or K.norm_key((d.get("right") or {}).get("name", "")) in {K.norm_key(term)}]
    merged = [d for d in dec if d.get("action") == "merge"]
    kept = [d for d in dec if d.get("action") == "keep_separate"]
    parts = []
    for sid, rows in per_paper.items():
        names = sorted({r["name"] for r in rows})
        parts.append(f"{sid}: {', '.join(names)}")
    answer = f"「{term}」在 {'；'.join(parts) if parts else '（无）'} 中出现。"
    if merged:
        answer += f" 对齐决策把 {len(merged)} 组写法判为同一实体（依据：" + \
                  "；".join(f"{d['decision_id']}:{','.join(d.get('basis') or [])}" for d in merged[:3]) + "）。"
    if kept:
        answer += f" 另有 {len(kept)} 组判为不同对象（不合并）。"
    if not dec:
        und.append({"what": "两篇是否指同一对象", "why": "该概念没有对齐决策记录",
                    "how_to_resolve": "跑 kg_align.py 并在 graph.json 的 alignment.decisions 里补决策"})
    if len(per_paper) < 2:
        und.append({"what": "另一篇论文里的对应实体", "why": "只在一篇中出现",
                    "how_to_resolve": "在另一篇原文里确认是否有同义写法（蛋白全称/别名/基因 ID）"})
    return {"answer": answer, "nodes": nids, "edges": eids, "undetermined": und}


def t_compare_shared_task(g: Graph, params):
    """两篇论文有没有在同一个任务/数据集上被直接比较过。"""
    tasks = [nid for nid, n in g.nodes.items() if n.get("type") in ("task", "dataset")]
    rows, eids, und = [], [], []
    for t in tasks:
        holders = {}
        for e in g.edges.values():
            pred = e.get("predicate")
            if pred in ("evaluated_on", "uses_method") and e.get("object_id") == t:
                sid = (g.edges[e["edge_id"]].get("evidence") or [{}])[0].get("source_id")
                holders.setdefault(sid, []).append(e)
        if len(holders) >= 2:
            rows.append({"task": g.name(t), "task_id": t,
                         "papers": {sid: [g.name(e["subject_id"]) for e in es]
                                    for sid, es in holders.items()}})
            for es in holders.values():
                eids.extend(e["edge_id"] for e in es)
    if rows:
        answer = "被两篇共同触及的任务/数据集：" + "；".join(
            f"{r['task']}（" + "，".join(f"{k}: {'/'.join(v)}" for k, v in r["papers"].items()) + "）"
            for r in rows) + "。注意：二者是否使用**同一份数据/同一实验条件**，原文未说明处不作推断。"
    else:
        answer = "没有任何任务或数据集同时被两篇论文的方法触及——两篇之间不存在同任务直接比较。"
    und = [{"what": "同任务下的直接数值比较", "why": "两篇没有在同一数据集/同一评测条件下报告同一指标",
            "how_to_resolve": "需要两篇都给出同数据集同指标的数值；不同条件的数值不得合并"}] if not rows else []
    return {"answer": answer, "nodes": [r["task_id"] for r in rows], "edges": eids, "undetermined": und}


def t_method_provenance(g: Graph, params):
    """某个方法的完整证据链：谁用了它、什么条件、原文哪一段。"""
    term = params.get("term") or ""
    nids = g.by_name(term, params.get("types"))
    if not nids:
        return {"answer": f"图中没有与「{term}」对应的方法/材料节点。", "nodes": [], "edges": [],
                "undetermined": [{"what": term, "why": "未抽到该实体",
                                  "how_to_resolve": "在 candidates.jsonl 里检索该词再补节点"}]}
    eids = []
    for nid in nids:
        for e in list(g.out_edges(nid)) + list(g.in_edges(nid)):
            eids.append(e["edge_id"])
    # 按论文分列，绝不合并
    by_paper = {}
    for eid in eids:
        e = g.edges[eid]
        for sid in sorted({x.get("source_id") for x in (e.get("evidence") or [])}):
            by_paper.setdefault(sid, []).append(
                f"{g.name(e.get('subject_id'))} —[{e.get('predicate')}]→ {g.name(e.get('object_id'))}")
    answer = f"「{term}」相关的边共 {len(eids)} 条，按论文分列（不合并）：" + \
             ("；".join(f"{sid}: {len(v)} 条" for sid, v in by_paper.items()) if by_paper else "无")
    und = []
    if len(by_paper) < 2:
        und.append({"what": "另一篇是否也用了同一方法", "why": "另一篇没有该方法的边",
                    "how_to_resolve": "确认是否为同义写法或仅在讨论中被提及"})
    diff_cond = _condition_differs(g, eids)
    if diff_cond:
        und.append({"what": "两篇的实验条件是否可比", "why": diff_cond,
                    "how_to_resolve": "需要两篇都报告剂量/时长/体系；条件不同则数值不可比"})
    return {"answer": answer, "nodes": nids, "edges": eids, "undetermined": und}


def t_metric_split(g: Graph, params):
    """某个指标在两篇里各自报告成什么——**只分列，不合并**。"""
    term = params.get("term") or ""
    nids = g.by_name(term, ["metric", "finding"])
    if not nids:
        return {"answer": f"图中没有与「{term}」相关的指标/结果节点。", "nodes": [], "edges": [],
                "undetermined": [{"what": term, "why": "未抽到该指标",
                                  "how_to_resolve": "在 candidates.jsonl 里按 metric 模式检索"}]}
    eids, per = [], {}
    for nid in nids:
        for e in g.in_edges(nid) + g.out_edges(nid):
            eids.append(e["edge_id"])
            for ev in (e.get("evidence") or []):
                per.setdefault(ev["source_id"], []).append(
                    {"edge": e["edge_id"], "predicate": e.get("predicate"),
                     "subject": g.name(e.get("subject_id")),
                     "qualifiers": e.get("qualifiers") or {}})
    parts = [f"{sid}: {len(v)} 条记录" for sid, v in per.items()]
    answer = (f"「{term}」在 {'；'.join(parts)}。两篇的数值分别绑定各自的原文与条件，"
              f"fused=false（未合并成一个结论）。")
    und = [{"what": "跨篇数值的可比性", "why": "两篇的样本、条件与报告口径未在原文对齐",
            "how_to_resolve": "逐篇核对样本量与实验条件后再决定是否可比"}]
    return {"answer": answer, "nodes": nids, "edges": eids, "undetermined": und, "fused": False}


def t_contradictions(g: Graph, params):
    """两篇之间方向相反的结论，或作者自己承认的冲突。"""
    eids, rows = [], []
    for e in g.edges.values():
        if e.get("predicate") in ("contradicts",) or e.get("polarity") == "negate":
            eids.append(e["edge_id"])
            rows.append(f"{g.name(e.get('subject_id'))} —[{e.get('predicate')}"
                        f"{'/negate' if e.get('polarity') == 'negate' else ''}]→ "
                        f"{g.name(e.get('object_id'))}")
    # 同指标不同方向
    metric_links = {}
    for e in g.edges.values():
        if e.get("predicate") in ("increases", "decreases"):
            key = e.get("object_id")
            metric_links.setdefault(key, []).append(e)
    for key, es in metric_links.items():
        signs = {e.get("predicate") for e in es}
        if len(signs) > 1:
            for e in es:
                if e["edge_id"] not in eids:
                    eids.append(e["edge_id"])
            rows.append(f"同一对象 `{g.name(key)}` 上出现相反方向：{sorted(signs)}")
    answer = ("发现 %d 条冲突/否定线索：" % len(rows) + "；".join(rows[:6])) if rows else \
        "没有检出显式冲突或否定线索（这不等于两篇一致，只等于没有证据支持冲突）。"
    und = [] if rows else [{"what": "两篇结论是否真的相互支持",
                            "why": "缺少同一结论对象上的成对证据",
                            "how_to_resolve": "需要两篇对同一结论都有 supports/contradicts 边"}]
    return {"answer": answer, "nodes": [], "edges": eids, "undetermined": und}


def t_limitations(g: Graph, params):
    lims = [nid for nid, n in g.nodes.items() if n.get("type") == "limitation"]
    eids = []
    for nid in lims:
        eids.extend(e["edge_id"] for e in g.in_edges(nid, "has_limitation"))
    answer = (f"图中记录了 {len(lims)} 条局限：" + "；".join(g.name(x) for x in lims[:6])) if lims else \
        "图中没有 limitation 节点（可能原文未报告，或本次未抽）。"
    und = [] if lims else [{"what": "论文自身报告的局限", "why": "没有抽到 limitation 类型节点",
                            "how_to_resolve": "在 Discussion/Limitations 节按 has_limitation 线索重抽"}]
    return {"answer": answer, "nodes": lims, "edges": eids, "undetermined": und}


def t_neighbors(g: Graph, params):
    """N 跳邻域子图。"""
    start = params.get("start_node") or params.get("term")
    nids = g.by_name(start) if start else []
    if not nids and start in g.nodes:
        nids = [start]
    if not nids:
        return {"answer": f"找不到起点「{start}」。", "nodes": [], "edges": [],
                "undetermined": [{"what": start, "why": "节点不存在", "how_to_resolve": "先建节点"}]}
    hops = int(params.get("hops") or 1)
    frontier, seen_nodes, seen_edges = set(nids), set(nids), []
    for _ in range(hops):
        nxt = set()
        for e in g.edges.values():
            if e.get("subject_id") in frontier or e.get("object_id") in frontier:
                if e["edge_id"] not in seen_edges:
                    seen_edges.append(e["edge_id"])
                nxt.add(e.get("subject_id"))
                nxt.add(e.get("object_id"))
        frontier = nxt - seen_nodes
        seen_nodes |= nxt
    answer = (f"以 {', '.join(g.name(x) for x in nids)} 为起点、{hops} 跳内："
              f"{len(seen_nodes)} 个节点、{len(seen_edges)} 条边。")
    return {"answer": answer, "nodes": sorted(seen_nodes), "edges": seen_edges, "undetermined": []}


def t_keyword(g: Graph, params):
    """在原文段落里按关键词检索，并把命中段落映射回节点。"""
    terms = params.get("terms") or ([params["term"]] if params.get("term") else [])
    hits, nids, eids = [], set(), set()
    for (sid, pid), p in g.paras.items():
        t = p.get("text", "")
        if all(K.find_in_text(x, t)[0] for x in terms) if terms else False:
            hits.append({"source_id": sid, "paragraph_id": pid, "quote": _clip(t)})
            for n in g.nodes.values():
                for m in (n.get("mentions") or []):
                    if m.get("source_id") == sid and str(m.get("paragraph_id")) == pid:
                        nids.add(n.get("node_id"))
    for e in g.edges.values():
        if {x.get("source_id") + "|" + str(x.get("paragraph_id")) for x in (e.get("evidence") or [])} & \
           {h["source_id"] + "|" + h["paragraph_id"] for h in hits}:
            eids.add(e["edge_id"])
    answer = (f"关键词 {terms} 命中 {len(hits)} 段，关联 {len(nids)} 个节点、{len(eids)} 条边。"
              if hits else f"关键词 {terms} 没有命中任何段落。")
    und = [] if hits else [{"what": "术语是否出现在原文",
                            "why": "两个词没有在同一段落里共同出现",
                            "how_to_resolve": "放宽为单词分别检索，或检查同义写法"}]
    return {"answer": answer, "nodes": sorted(nids), "edges": sorted(eids),
            "undetermined": und, "paragraph_hits": hits[:12]}


def t_alignment_report(g: Graph, params):
    """只回答"哪些合并了、哪些没合并、为什么"。"""
    dec = g.decisions
    merged = [d for d in dec if d.get("action") == "merge"]
    kept = [d for d in dec if d.get("action") == "keep_separate"]
    answer = (f"对齐决策共 {len(dec)} 条：合并 {len(merged)} 组、明确不合并 {len(kept)} 组。"
              if dec else "没有任何对齐决策记录。")
    if kept:
        answer += " 不合并的例子：" + "；".join(
            f"{d['decision_id']} `{(d.get('left') or {}).get('name')}` vs "
            f"`{(d.get('right') or {}).get('name')}`（{','.join(d.get('basis') or [])}）" for d in kept[:4])
    eids = []
    und = [] if dec else [{"what": "跨篇同一概念是否被正确合并且未误合",
                           "why": "没有 alignment 决策", "how_to_resolve": "跑 kg_align.py 并补决策"}]
    return {"answer": answer, "nodes": [], "edges": eids, "undetermined": und}


TEMPLATES = {
    "shared_concept": t_shared_concept,
    "compare_shared_task": t_compare_shared_task,
    "method_provenance": t_method_provenance,
    "metric_split": t_metric_split,
    "contradictions": t_contradictions,
    "limitations": t_limitations,
    "neighbors": t_neighbors,
    "keyword": t_keyword,
    "alignment_report": t_alignment_report,
}


# ---------------------------------------------------------------- 自动拟题

def propose(g: Graph):
    """按图里**实际有什么**拟查询，保证每条都真能跑出东西。"""
    specs = []
    cross = [nid for nid, n in g.nodes.items()
             if len(n.get("papers") or []) > 1 and n.get("type") in
             ("method", "material", "metric", "dataset", "task", "organism", "model")]
    # 优先挑"连接最多"的概念：它承载的关系多，查询才答得出东西
    cross.sort(key=lambda x: (-(len(g.out_edges(x)) + len(g.in_edges(x))),
                              -len(g.nodes[x].get("papers") or []), g.name(x)))
    if cross:
        nm = g.name(cross[0])
        specs.append({
            "question": f"「{nm}」在两篇论文里是否指同一对象？各自支撑它的原文是什么？",
            "template": "shared_concept", "params": {"term": nm}})
    dec = g.decisions
    if dec:
        specs.append({
            "question": "跨篇候选同一概念里，哪些被判为同一实体，哪些被判为不同对象，依据是什么？",
            "template": "alignment_report", "params": {}})
    specs.append({
        "question": "两篇论文是否存在同一任务/数据集上的直接比较？",
        "template": "compare_shared_task", "params": {}})
    methods = [nid for nid, n in g.nodes.items() if n.get("type") == "method"]
    if methods:
        methods.sort(key=lambda x: -len(g.out_edges(x) + g.in_edges(x)))
        specs.append({
            "question": f"「{g.name(methods[0])}」这个方法的证据链是什么？两篇的条件是否可比？",
            "template": "method_provenance", "params": {"term": g.name(methods[0])}})
    metrics = [nid for nid, n in g.nodes.items() if n.get("type") == "metric"]
    if metrics:
        metrics.sort(key=lambda x: -len(g.in_edges(x) + g.out_edges(x)))
        specs.append({
            "question": f"「{g.name(metrics[0])}」在两篇里各自报告成什么？能否合并成一个结论？",
            "template": "metric_split", "params": {"term": g.name(metrics[0])}})
    specs.append({
        "question": "两篇之间有没有方向相反或相互否定的结论？",
        "template": "contradictions", "params": {}})
    if len(specs) < 3:
        specs.append({"question": "两篇论文各自报告了哪些局限？",
                      "template": "limitations", "params": {}})
    for i, s in enumerate(specs, 1):
        s["query_id"] = f"Q{i}"
        s["kind"] = "template"
    return specs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--propose", action="store_true", help="按图内容自动拟查询 spec")
    ap.add_argument("--max-queries", type=int, default=6)
    args = ap.parse_args()

    work = args.work
    g_raw = K.read_json(os.path.join(work, "graph.json"))
    paras = K.read_jsonl(os.path.join(work, "paragraphs.jsonl"))
    if not isinstance(g_raw, dict) or not g_raw.get("nodes"):
        print(json.dumps({"ok": False, "reason": "graph.json missing/empty"}, ensure_ascii=False))
        return 2
    decisions = ((g_raw.get("alignment") or {}).get("decisions") or []) or \
                (K.read_json(os.path.join(work, "alignment.json")) or {}).get("decisions") or []
    g = Graph(g_raw, paras, decisions)

    spec_path = os.path.join(work, "queries_spec.json")
    if args.propose:
        specs = propose(g)[:args.max_queries]
        K.write_json(spec_path, {"schema": "litkg/queries_spec/v1", "queries": specs})
        print(json.dumps({"ok": True, "proposed": len(specs),
                          "spec": spec_path,
                          "questions": [s["question"] for s in specs]}, ensure_ascii=False, indent=1))
        return 0

    spec_doc = K.read_json(spec_path)
    if not spec_doc:
        specs = propose(g)[:args.max_queries]
        K.write_json(spec_path, {"schema": "litkg/queries_spec/v1", "queries": specs})
    else:
        specs = spec_doc.get("queries") or []

    results = []
    for i, s in enumerate(specs, 1):
        qid = s.get("query_id") or f"Q{i}"
        tpl = s.get("template")
        fn = TEMPLATES.get(tpl)
        if fn is None:
            results.append({
                "query_id": qid, "question": s.get("question"), "kind": "template",
                "template": tpl, "params": s.get("params") or {}, "executed": False,
                "answer": "", "nodes": [], "edges": [], "evidence": [],
                "undetermined": [{"what": tpl, "why": "未知模板",
                                  "how_to_resolve": f"可用模板：{sorted(TEMPLATES)}"}]})
            continue
        try:
            out = fn(g, s.get("params") or {})
        except Exception as exc:
            results.append({
                "query_id": qid, "question": s.get("question"), "kind": "template",
                "template": tpl, "params": s.get("params") or {}, "executed": False,
                "answer": "", "nodes": [], "edges": [], "evidence": [],
                "undetermined": [{"what": tpl, "why": f"执行异常：{exc!r}"[:200],
                                  "how_to_resolve": "检查 graph.json 结构"}]})
            continue
        eids = list(dict.fromkeys(out.get("edges") or []))
        nids = list(dict.fromkeys(out.get("nodes") or []))
        results.append({
            "query_id": qid,
            "question": s.get("question") or "",
            "kind": s.get("kind") or "template",
            "template": tpl,
            "params": s.get("params") or {},
            "executed": True,
            "answer": out.get("answer") or "",
            "nodes": nids,
            "edges": eids,
            "subgraph": {"nodes": [{"node_id": n, "name": g.name(n), "type": g.ntype(n)}
                                   for n in nids],
                         "edges": g.edge_rows(eids)},
            "evidence": g.evidence_of(edge_ids=eids, node_ids=nids)[:24],
            "undetermined": out.get("undetermined") or [],
            "paragraph_hits": out.get("paragraph_hits"),
            "fused": out.get("fused"),
        })

    doc = {
        "schema": K.SCHEMA_QUERIES,
        "case_id": (g_raw.get("case_id")),
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
        "executed_count": sum(1 for r in results if r["executed"]),
        "queries": results,
        "note": "跨篇结果一律按论文分列（fused=false），不把两篇的条件/样本/数值合成一个结论。",
    }
    K.write_json(os.path.join(work, "queries.json"), doc)
    print(json.dumps({"ok": True, "queries": len(results),
                      "executed": doc["executed_count"],
                      "with_undetermined": sum(1 for r in results if r["undetermined"])},
                     ensure_ascii=False))
    return 0


def _clip(text, n=240):
    t = K.norm_space(text)
    return t if len(t) <= n else t[:n]


def _condition_differs(g, eids):
    conds = {}
    for eid in eids:
        e = g.edges.get(eid) or {}
        q = e.get("qualifiers") or {}
        for ev in (e.get("evidence") or []):
            sid = ev.get("source_id")
            for k in ("conditions", "scope", "population"):
                v = q.get(k)
                if isinstance(v, str) and v.strip():
                    conds.setdefault(sid, set()).add(v.strip().lower())
    if len(conds) < 2:
        return None
    vals = list(conds.values())
    for i in range(len(vals)):
        for j in range(i + 1, len(vals)):
            if vals[i] and vals[j] and not (vals[i] & vals[j]):
                return f"两篇报告的条件不同（{sorted(vals[i])[:2]} vs {sorted(vals[j])[:2]}）"
    return None


if __name__ == "__main__":
    sys.exit(main())
