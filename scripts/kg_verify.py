#!/usr/bin/env python3
"""kg_verify.py — 机械核验 K01–K33。退出码：0=pass / 1=partial / 2=fail。

    python3 kg_verify.py --work /app/work [--case /input/case.json]

机器能判的都在这里；机器不能判的（实体是否真的对应论文里的科研对象、关系语义是否
被正确理解、合并是否在语义上成立）明确列进 `verify_report.md` 的"只能人工判断"一节。

K 编号与级别见 SPEC.md §4。blocking 未清零**不得**交付 status=success。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K

BLOCKING = {"K01", "K02", "K03", "K04", "K05", "K07", "K08", "K09", "K10",
            "K11", "K14", "K18", "K19", "K21", "K23", "K24", "K26"}
MAJOR = {"K06", "K12", "K13", "K15", "K16", "K17", "K20", "K22", "K25",
         "K27", "K28", "K29", "K30"}
# 其余为 minor（K31/K32/K33）


class Findings:
    def __init__(self):
        self.items = []

    def add(self, code, ok, message, where=None, fix=None, level=None):
        lvl = level or ("blocking" if code in BLOCKING else "major" if code in MAJOR else "minor")
        self.items.append({
            "code": code, "level": lvl, "status": "pass" if ok else "fail",
            "message": message, "where": where, "how_to_fix": fix,
        })
        return ok

    def fail(self, code, message, where=None, fix=None):
        return self.add(code, False, message, where, fix)

    def ok(self, code, message="ok"):
        return self.add(code, True, message)

    def by_level(self, level):
        return [i for i in self.items if i["level"] == level and i["status"] == "fail"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--case", default=None)
    ap.add_argument("--graph", default=None, help="默认 <work>/graph.json")
    ap.add_argument("--queries", default=None, help="默认 <work>/queries.json")
    args = ap.parse_args()

    work = args.work
    F = Findings()

    paras = K.read_jsonl(os.path.join(work, "paragraphs.jsonl"))
    corpus = K.read_json(os.path.join(work, "corpus.json")) or {}
    graph = K.read_json(args.graph or os.path.join(work, "graph.json"))
    queries_doc = K.read_json(args.queries or os.path.join(work, "queries.json"))
    alignment = K.read_json(os.path.join(work, "alignment.json")) or {}
    case = K.read_json(args.case) if args.case else None

    # ---- 索引
    pindex = {}
    for p in paras:
        pindex[(p["source_id"], str(p["paragraph_id"]))] = p
    paper_ids = [pp.get("source_id") for pp in (corpus.get("papers") or []) if pp.get("source_id")]
    if not paper_ids:
        paper_ids = sorted({p["source_id"] for p in paras})

    # ================================================== K01 输入可解析
    if not paras:
        F.fail("K01", "paragraphs.jsonl 为空或缺失", "kg_parse.py 的产物",
               "先跑 kg_parse.py --input /input --out <work>")
    elif not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        F.fail("K01", "graph.json 缺失或没有 nodes 数组", work,
               "先写 <work>/graph.json（骨架见 resources/graph_schema.json）")
    else:
        F.ok("K01", f"段落 {len(paras)} 条；节点 {len(graph['nodes'])} 个")

    nodes = graph.get("nodes", []) if isinstance(graph, dict) else []
    edges = graph.get("edges", []) if isinstance(graph, dict) else []
    node_by_id = {}
    for n in nodes:
        nid = n.get("node_id")
        if nid in node_by_id:
            F.fail("K08", f"node_id 重复：{nid}", nid, "每节点唯一 id")
        node_by_id[nid] = n

    # ================================================== K02 case_id
    cid_corpus = corpus.get("case_id")
    cid_graph = (graph or {}).get("case_id")
    cid_case = K.pick(case or {}, "case_id", "caseId", "id")
    ok = bool(cid_corpus) and cid_graph == cid_corpus
    if case and cid_case and cid_corpus and cid_case != cid_corpus:
        ok = False
        F.fail("K02", f"case.json 的 case_id({cid_case}) 与 corpus({cid_corpus}) 不一致", "case.json",
               "以 /input/case.json 为准重跑 kg_parse.py")
    F.add("K02", ok, f"case_id corpus={cid_corpus} graph={cid_graph}",
          fix="graph.json 的 case_id 必须与 case.json 逐字一致")

    # ================================================== K03 来源与哈希
    sha_bad = [pp["source_id"] for pp in (corpus.get("papers") or []) if pp.get("sha_ok") is False]
    unknown_src = set()
    for n in nodes:
        for m in n.get("mentions") or []:
            sid = m.get("source_id")
            if sid and sid not in paper_ids:
                unknown_src.add(sid)
    for e in edges:
        for ev in e.get("evidence") or []:
            sid = ev.get("source_id")
            if sid and sid not in paper_ids:
                unknown_src.add(sid)
    ok = not sha_bad and not unknown_src
    if sha_bad:
        F.fail("K03", f"material 文件哈希与 manifest 不符：{sha_bad}", "corpus-manifest.json",
               "以实际文件哈希为准，并在 uncertainties 里写明 mismatch")
    if unknown_src:
        F.fail("K03", f"引用了 corpus 里不存在的 source_id：{sorted(unknown_src)}",
               "graph.json mentions/evidence", "source_id 只能取 corpus.papers[].source_id")
    if ok:
        F.ok("K03", f"来源 {paper_ids}；哈希一致")

    # ================================================== K04/K05/K06 证据定位
    q_len_fail, k04, k05 = [], [], []
    for n in nodes:
        for i, m in enumerate(n.get("mentions") or []):
            _check_quote(m, f"node {n.get('node_id')} mention[{i}]", pindex, F, k04, k05, q_len_fail)
    for e in edges:
        for i, ev in enumerate(e.get("evidence") or []):
            _check_quote(ev, f"edge {e.get('edge_id')} evidence[{i}]", pindex, F, k04, k05, q_len_fail)
    for q in (queries_doc or {}).get("queries", []) if isinstance(queries_doc, dict) else []:
        for i, ev in enumerate(q.get("evidence") or []):
            _check_quote(ev, f"query {q.get('query_id')} evidence[{i}]", pindex, F, k04, k05, q_len_fail)

    F.add("K04", not k04, f"段落 id 不存在的引用 {len(k04)} 处" +
          (f"：{k04[:3]}" if k04 else ""), fix="paragraph_id 必须逐字取自 paragraphs.jsonl")
    F.add("K05", not k05, f"quote 不是该段落的连续子串 {len(k05)} 处" +
          (f"：{k05[:3]}" if k05 else ""),
          fix="quote 必须是逐字连续原文；不要拼接、不要改写、不要翻译、不要改标点")
    F.add("K06", not q_len_fail, f"quote 过短（<20 字符）{len(q_len_fail)} 处" +
          (f"：{q_len_fail[:3]}" if q_len_fail else ""),
          fix="扩到能让第三者据以判真假的连续片段")

    # ================================================== K07 每节点有证据
    no_mention = [n.get("node_id") for n in nodes
                  if not [m for m in (n.get("mentions") or [])
                          if m.get("source_id") and m.get("paragraph_id") and m.get("quote")]]
    F.add("K07", not no_mention, f"{len(no_mention)} 个节点没有可回溯 mention" +
          (f"：{no_mention[:5]}" if no_mention else ""),
          fix="每个节点至少一条 mention（source_id + paragraph_id + 连续 quote）")

    # ================================================== K08 norm_key 唯一
    seen = {}
    dup = []
    for n in nodes:
        key = (n.get("type"), n.get("norm_key") or K.norm_key(n.get("name") or ""))
        if key in seen:
            dup.append((seen[key], n.get("node_id"), key))
        seen[key] = n.get("node_id")
    F.add("K08", not dup, f"同 type 下 norm_key 重复 {len(dup)} 组（应合并为一个节点）" +
          (f"：{dup[:3]}" if dup else ""),
          fix="同 type + 同 norm_key 的节点必须先做对齐决策再合并；合并依据写进 alignment.decisions")

    # ================================================== K09 实体类型
    bad_type = [n.get("node_id") for n in nodes if n.get("type") not in K.ENTITY_TYPES]
    F.add("K09", not bad_type, f"非法实体类型 {len(bad_type)} 个" + (f"：{bad_type[:5]}" if bad_type else ""),
          fix=f"type 只能取 {sorted(K.ENTITY_TYPES)}")

    # ================================================== K10/K11/K12/K13/K14 边
    bad_pred, bad_end, bad_dir, selfloop, dups, num_fail = [], [], [], [], [], []
    triple = {}
    for e in edges:
        eid = e.get("edge_id")
        pred = e.get("predicate")
        s, o = e.get("subject_id"), e.get("object_id")
        if pred not in K.RELATIONS:
            bad_pred.append((eid, pred))
            continue
        if s not in node_by_id or o not in node_by_id:
            bad_end.append((eid, s, o))
            continue
        if s == o:
            selfloop.append(eid)
        sn, on = node_by_id[s], node_by_id[o]
        okd, why = K.relation_allowed(pred, sn.get("type"), on.get("type"))
        if not okd:
            bad_dir.append((eid, pred, sn.get("type"), on.get("type"), why))
        key = (s, pred, o)
        if key in triple and not e.get("dup_of"):
            dups.append((eid, triple[key]))
        triple[key] = eid
        # K17 数字保真：端点名字里的数字与 qualifier 里的数字要能在证据里找到
        blob = " ".join(ev.get("quote", "") for ev in (e.get("evidence") or []))
        for side in (sn, on):
            for tok in K.numbers(side.get("name") or ""):
                if len(tok) >= 2 and tok not in blob and tok not in K.norm_space(
                        " ".join((m.get("quote") or "") for m in (side.get("mentions") or []))):
                    num_fail.append((eid, side.get("node_id"), tok))
                    break
        qual = e.get("qualifiers") or {}
        for qk in ("comparator", "dataset"):
            val = qual.get(qk)
            if val and isinstance(val, str) and len(val) > 3:
                if not K.find_in_text(val, blob)[0]:
                    num_fail.append((eid, f"qualifiers.{qk}", val))

    F.add("K10", not bad_pred, f"非法 predicate {len(bad_pred)} 条" + (f"：{bad_pred[:3]}" if bad_pred else ""),
          fix=f"predicate 只能取 {sorted(K.RELATIONS)}")
    F.add("K11", not bad_end, f"边端点不存在 {len(bad_end)} 条" + (f"：{bad_end[:3]}" if bad_end else ""),
          fix="subject_id/object_id 必须是已有 node_id")
    F.add("K12", not bad_dir, f"方向/类型不合法 {len(bad_dir)} 条" + (f"：{bad_dir[:3]}" if bad_dir else ""),
          fix="方向恒为 subject→object；反向叙述要换谓词或换主客体")
    F.add("K13", not selfloop, f"自环 {len(selfloop)} 条" + (f"：{selfloop[:3]}" if selfloop else ""),
          fix="删掉自环，或改成 has_property 等真正需要的表达")
    F.add("K14", not dups, f"重复三元组 {len(dups)} 条（需 dup_of 指向首条）" +
          (f"：{dups[:3]}" if dups else ""), fix="同一 (s,p,o) 只留一条，其余写 dup_of")
    F.add("K17", not num_fail, f"数字/限定值在证据里找不到 {len(num_fail)} 处" +
          (f"：{num_fail[:3]}" if num_fail else ""),
          fix="端点名称或 comparator/dataset 里的数字必须出现在引用的连续原文里；不要换算或补齐")

    # ================================================== K15 否定/情态
    # 口径：只看 evidence[0]（承载谓词的那条主证据）。多条证据常来自不同句子，
    # 用"任意一条含 may"去要求整条边 hedged 会误伤 contradicts 这类多证据边。
    pol_fail, mod_fail = [], []
    for e in edges:
        evs = e.get("evidence") or []
        quote0 = (evs[0].get("quote") if evs else "") or ""
        negs = K.negations(quote0)
        heds = K.hedges(quote0)
        if negs and e.get("polarity") == "affirm":
            other = (e.get("qualifiers") or {}).get("other") or ""
            if not K.negations(other):
                pol_fail.append((e.get("edge_id"), negs[:2]))
        if heds and e.get("modality") == "asserted":
            mod_fail.append((e.get("edge_id"), heds[:2]))
        if e.get("polarity") not in K.POLARITY:
            pol_fail.append((e.get("edge_id"), f"bad_polarity:{e.get('polarity')}"))
        if e.get("modality") not in K.MODALITY:
            mod_fail.append((e.get("edge_id"), f"bad_modality:{e.get('modality')}"))
    F.add("K15", not pol_fail and not mod_fail,
          f"否定/情态未保真：polarity {len(pol_fail)} 条、modality {len(mod_fail)} 条" +
          (f"；例 {pol_fail[:2]}{mod_fail[:2]}" if (pol_fail or mod_fail) else ""),
          fix="证据含 not/never 时 polarity=negate 或把否定写进 qualifiers.other；"
              "证据含 may/suggest 时 modality=hedged")

    # ================================================== K16 条件保真
    cond_fail = []
    for e in edges:
        qual = e.get("qualifiers") or {}
        blob = " ".join(ev.get("quote", "") for ev in (e.get("evidence") or []))
        for k in ("scope", "conditions", "population", "time"):
            val = qual.get(k)
            if isinstance(val, str) and len(val) >= 8 and not K.find_in_text(val, blob)[0]:
                cond_fail.append((e.get("edge_id"), k, val[:40]))
    F.add("K16", not cond_fail, f"限定条件在证据里找不到 {len(cond_fail)} 处" +
          (f"：{cond_fail[:3]}" if cond_fail else ""),
          fix="qualifiers 里的条件必须能回到原文；不能把条件留在父句、也不能自己概括")

    # ================================================== K18 单篇证据
    cross_bad = []
    for e in edges:
        pids = {ev.get("source_id") for ev in (e.get("evidence") or []) if ev.get("source_id")}
        if len(pids) > 1 and e.get("predicate") not in K.CROSS_PAPER_PREDICATES:
            cross_bad.append((e.get("edge_id"), e.get("predicate"), sorted(pids)))
    F.add("K18", not cross_bad,
          f"{len(cross_bad)} 条普通边把两篇论文的证据混在一起" +
          (f"：{cross_bad[:3]}" if cross_bad else ""),
          fix="普通边只能引用一篇论文的证据；跨篇关系用 same_as/contradicts，或拆成两条边 + 一个对齐决策。"
              "**不允许把两篇的条件/样本/数值合成一个结论**")

    # ================================================== K19 对齐决策
    decisions = []
    if isinstance(graph, dict):
        decisions = ((graph.get("alignment") or {}).get("decisions") or [])
    if not decisions:
        decisions = alignment.get("decisions") or []
    dec_fail = []
    for d in decisions:
        did = d.get("decision_id")
        if d.get("action") not in K.ALIGN_ACTION:
            dec_fail.append((did, "bad_action"))
            continue
        basis = d.get("basis") or []
        if not basis or any(b not in K.ALIGN_BASIS for b in basis):
            dec_fail.append((did, f"bad_basis:{basis}"))
        ev = d.get("evidence") or []
        if not ev:
            dec_fail.append((did, "no_evidence"))
            continue
        for i, e in enumerate(ev):
            if e.get("source_id") not in paper_ids or \
               (e.get("source_id"), str(e.get("paragraph_id"))) not in pindex or \
               not e.get("quote") or not K.find_in_text(e["quote"],
                    pindex[(e["source_id"], str(e["paragraph_id"]))]["text"])[0]:
                dec_fail.append((did, f"evidence[{i}]_not_traceable"))
        if d.get("action") == "merge":
            srcs = {e.get("source_id") for e in ev}
            if len(srcs) < 2:
                dec_fail.append((did, "merge_needs_both_papers_evidence"))
    F.add("K19", not dec_fail,
          f"对齐决策不合格 {len(dec_fail)} 处（共 {len(decisions)} 条）" +
          (f"：{dec_fail[:3]}" if dec_fail else ""),
          fix="每条决策要有 action/basis/两侧可回溯证据；merge 必须两侧各有证据")

    # ================================================== K20 instance 不跨篇误合
    inst_bad = []
    merge_pairs = set()
    for d in decisions:
        if d.get("action") == "merge" and d.get("level") == "instance":
            merge_pairs.add((K.norm_key((d.get("left") or {}).get("name", "")),
                             K.norm_key((d.get("right") or {}).get("name", ""))))
    for n in nodes:
        if n.get("level") != "instance":
            continue
        pubs = set(n.get("papers") or [])
        if len(pubs) > 1:
            kn = n.get("norm_key") or K.norm_key(n.get("name") or "")
            allowed = any(kn in pair for pair in merge_pairs)
            if not allowed:
                inst_bad.append((n.get("node_id"), n.get("name"), sorted(pubs)))
    F.add("K20", not inst_bad,
          f"{len(inst_bad)} 个实例级节点跨篇出现但没有合并依据" +
          (f"：{inst_bad[:3]}" if inst_bad else ""),
          fix="实例级（具体样品/批次/模型实例/数据切片）默认不跨篇合并；必须合并时给出同一实物的原文证据")

    # ================================================== K21 查询
    qs = (queries_doc or {}).get("queries") if isinstance(queries_doc, dict) else None
    qs = qs or []
    q_fail = []
    if len(qs) < 3:
        q_fail.append(("count", f"只有 {len(qs)} 条，至少 3 条"))
    edge_by_id = {e.get("edge_id"): e for e in edges}
    undetermined_any = False
    for q in qs:
        qid = q.get("query_id")
        if q.get("executed") is not True:
            q_fail.append((qid, "executed!=true"))
        if not (q.get("answer") or "").strip():
            q_fail.append((qid, "empty_answer"))
        for nid in q.get("nodes") or []:
            if nid not in node_by_id:
                q_fail.append((qid, f"unknown_node:{nid}"))
        for eid in q.get("edges") or []:
            if eid not in edge_by_id:
                q_fail.append((qid, f"unknown_edge:{eid}"))
        if not (q.get("evidence") or []):
            q_fail.append((qid, "no_evidence"))
        und = q.get("undetermined") or []
        if und:
            undetermined_any = True
            for item in und:
                if not isinstance(item, dict) or not item.get("what"):
                    q_fail.append((qid, "undetermined_missing_what"))
    F.add("K21", not q_fail, f"查询不合格 {len(q_fail)} 处" +
          (f"：{q_fail[:3]}" if q_fail else ""),
          fix="≥3 条 executed=true 的查询；answer 非空；nodes/edges 必须真实存在；每条带证据")
    F.add("K29", undetermined_any,
          "至少一条查询给出了『无法确定』项" if undetermined_any else
          "没有任何一条查询声明『无法确定』项——未报告/不可判的内容被省略了",
          fix="至少一条查询的 undetermined 要写清缺什么、为什么缺、怎么补")

    # ================================================== K22 覆盖度
    req_types = list(K.REQUIRED_TYPES)
    case_task = ""
    if case:
        req = K.pick(case, "required_entity_types", "entity_types", default=None)
        if isinstance(req, list) and req:
            req_types = [t for t in req if t in K.ENTITY_TYPES]
    present_types = {n.get("type") for n in nodes}
    missing_types = [t for t in req_types if t not in present_types]
    preds = {e.get("predicate") for e in edges}
    F.add("K22", not missing_types and len(preds) >= 4,
          f"实体类型缺 {missing_types}；关系类型 {len(preds)} 种 {sorted(p for p in preds if p)}",
          fix="补齐任务要求的实体类型；关系类型过少说明图谱只覆盖了单一方面")

    # ================================================== K23 状态诚实
    status = (graph or {}).get("status") or (queries_doc or {}).get("status")
    blocking_fail = F.by_level("blocking")
    if status == "success":
        if not nodes:
            F.fail("K23", "status=success 但没有任何节点", "graph.status", "改成 partial 或 failed")
        elif blocking_fail:
            F.fail("K23", f"status=success 但有 {len(blocking_fail)} 个 blocking 未过",
                   "graph.status", "先修 blocking；修不完就写 partial + status_reason")
        else:
            F.ok("K23", "success 且 blocking 清零")
    elif status in ("partial", "failed"):
        F.ok("K23", f"status={status}（诚实降级）")
    else:
        F.fail("K23", f"status 缺失或非法：{status!r}", "graph.status",
               f"取 {sorted(K.RESULT_STATUS)}")

    # ================================================== K24 可序列化
    ser_fail = []
    for name, obj in (("graph.json", graph), ("queries.json", queries_doc)):
        if obj is None:
            ser_fail.append(f"{name} 缺失")
            continue
        try:
            json.loads(json.dumps(obj, ensure_ascii=False))
        except Exception as exc:
            ser_fail.append(f"{name}: {exc}")
    if isinstance(graph, dict) and not {"schema", "case_id", "nodes", "edges"} <= set(graph):
        ser_fail.append("graph.json 缺顶层键（schema/case_id/nodes/edges）")
    F.add("K24", not ser_fail, "；".join(ser_fail) or "可稳定序列化/解析",
          fix="用 kg_lib.write_json 落盘，保证 UTF-8 与可重复序列化")

    # ================================================== K25 冲突一致
    conflicts = ((graph or {}).get("conflicts") or [])
    c_fail = []
    for i, c in enumerate(conflicts):
        refs = K.as_list(c.get("refs") or c.get("edge_ids") or c.get("node_ids") or [])
        if not refs:
            c_fail.append((i, "no_refs"))
            continue
        for r in refs:
            target = edge_by_id.get(r) or node_by_id.get(r)
            if target is None:
                c_fail.append((i, f"unknown_ref:{r}"))
            elif target.get("status") != "conflicted":
                c_fail.append((i, f"{r}_status_not_conflicted"))
    F.add("K25", not c_fail, f"冲突记录不一致 {len(c_fail)} 处" +
          (f"：{c_fail[:3]}" if c_fail else ""),
          fix="conflicts[] 引用的边/节点必须存在且 status=conflicted，并共用 conflict_group")

    # ================================================== K26 不编造段落（反向核）
    fabricated = []
    for n in nodes:
        for m in n.get("mentions") or []:
            if (m.get("source_id"), str(m.get("paragraph_id"))) not in pindex and \
               m.get("source_id") in paper_ids:
                fabricated.append((n.get("node_id"), m.get("source_id"), m.get("paragraph_id")))
    F.add("K26", not fabricated, f"引用了不存在的段落 id {len(fabricated)} 处" +
          (f"：{fabricated[:3]}" if fabricated else ""),
          fix="段落 id 只能来自 anchors.csv / paragraphs.jsonl")

    # ================================================== K27 名称在证据里
    name_fail = []
    for n in nodes:
        nm = n.get("name") or ""
        blob = " ".join(m.get("quote") or "" for m in (n.get("mentions") or []))
        if not nm:
            name_fail.append((n.get("node_id"), "(empty name)"))
            continue
        # 规范名本身，或**显式声明的别名**，出现在它的证据里即可。
        cands = [nm] + [a.get("surface") for a in (n.get("aliases") or []) if a.get("surface")]
        if any(K.find_in_text(c, blob)[0] for c in cands if c):
            continue
        words = [w for w in nm.split() if len(w) > 2]
        if words and any(K.find_in_text(w, blob)[0] for w in words):
            continue
        name_fail.append((n.get("node_id"), nm))
    F.add("K27", not name_fail, f"节点名在其 mention 中找不到 {len(name_fail)} 个" +
          (f"：{name_fail[:3]}" if name_fail else ""),
          fix="节点名要么是原文写法，要么在 aliases 里给出原文写法")

    # ================================================== K28 论文归属一致
    attr_fail = []
    for n in nodes:
        pubs = set(n.get("papers") or [])
        mentioned = {m.get("source_id") for m in (n.get("mentions") or []) if m.get("source_id")}
        if pubs and mentioned and not pubs <= mentioned:
            attr_fail.append((n.get("node_id"), sorted(pubs - mentioned)))
    F.add("K28", not attr_fail, f"{len(attr_fail)} 个节点的 papers 超出其 mention 覆盖范围" +
          (f"：{attr_fail[:3]}" if attr_fail else ""),
          fix="papers 由 mentions 推导，不得手写超出")

    # ================================================== K30 确定性
    order_ok = True
    keys = [(n.get("type"), n.get("norm_key") or K.norm_key(n.get("name") or "")) for n in nodes]
    ids = [n.get("node_id") for n in nodes]
    if ids == sorted(ids) and keys != sorted(keys):
        order_ok = False
    F.add("K30", order_ok, "节点 id 顺序与 (type,norm_key) 排序一致" if order_ok else
          "节点 id 未按 (type,norm_key) 排序分配，重跑结果可能漂移",
          fix="用 kg_lib.assign_node_ids/assign_edge_ids 分配 id")

    # ================================================== K31/K32/K33 minor
    out_dir = os.path.join(os.path.dirname(os.path.abspath(work)), "output")
    alt = os.environ.get("KG_OUT") or out_dir
    have_export = all(os.path.isfile(os.path.join(alt, f)) for f in ("nodes.csv", "edges.csv"))
    F.add("K31", have_export, "导出件齐全" if have_export else
          f"{alt} 下缺 nodes.csv/edges.csv（尚未跑 kg_export.py？）",
          fix="跑 kg_export.py --work <work> --out /app/output")
    report_ok = os.path.isfile(os.path.join(alt, "report.md"))
    F.add("K32", report_ok, "report.md 存在" if report_ok else "report.md 未生成",
          fix="跑 kg_assemble.py 生成人读报告")
    forced = []
    for n in nodes:
        aliases = {a.get("surface") for a in (n.get("aliases") or []) if a.get("surface")}
        if len(aliases) > 1 and len(set(n.get("papers") or [])) > 1:
            kset = {K.norm_key(a) for a in aliases} | {n.get("norm_key")}
            covered = any(set(d.get("basis") or []) for d in decisions
                          if K.norm_key((d.get("left") or {}).get("name", "")) in kset
                          or K.norm_key((d.get("right") or {}).get("name", "")) in kset)
            if not covered:
                forced.append(n.get("node_id"))
    F.add("K33", not forced, f"{len(forced)} 个跨篇多别名节点没有对应合并依据" +
          (f"：{forced[:3]}" if forced else ""),
          fix="每个跨篇别名都要有一条合并或明确不合并的决策记录，不许默认吸收")

    # ================================================== 汇总
    counts = {lvl: len(F.by_level(lvl)) for lvl in ("blocking", "major", "minor")}
    status = "fail" if counts["blocking"] else ("partial" if counts["major"] else "pass")
    total = len(F.items)
    passed = sum(1 for i in F.items if i["status"] == "pass")
    verification = {
        "schema": "litkg/verification/v1",
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
        "generated_at": K.now_iso(),
        "status": status,
        "case_id": cid_corpus,
        "counts": counts,
        "checks_total": total,
        "checks_passed": passed,
        "mechanical_overall": round(passed / total, 4) if total else 0.0,
        "overall_kind": "mechanical_ratio",
        "note": ("mechanical_overall 是机械核验通过率，**不是**图谱语义正确性的概率；"
                 "语义是否等价、合并是否成立仍需人工判断"),
        "blocking_failures": F.by_level("blocking"),
        "major_failures": F.by_level("major"),
        "minor_failures": F.by_level("minor"),
        "checks": F.items,
        "human_only": [
            "实体是否真的对应论文里的科研对象（而不是模型凭常识补全的概念）",
            "关系语义是否被正确理解（共现/综述转述/推测是否被当成直接证据）",
            "跨篇合并是否在生物学/语义上成立（脚本只能查证据与写法，判不了指称）",
            "『无法确定』的判断是否恰当",
        ],
    }
    K.write_json(os.path.join(work, "verification.json"), verification)
    K.write_text(os.path.join(work, "verify_report.md"), _md(verification))
    print(json.dumps({"status": status, "blocking": counts["blocking"],
                      "major": counts["major"], "minor": counts["minor"],
                      "passed": f"{passed}/{total}"}, ensure_ascii=False))
    return 0 if status == "pass" else (1 if status == "partial" else 2)


def _check_quote(item, where, pindex, F, k04, k05, q_len_fail):
    sid = item.get("source_id")
    pid = item.get("paragraph_id")
    if not sid or pid is None:
        k04.append((where, "missing_source_or_paragraph"))
        return
    key = (sid, str(pid))
    if key not in pindex:
        k04.append((where, f"{sid}/{pid}"))
        return
    quote = item.get("quote") or ""
    ok, detail = K.find_in_text(quote, pindex[key]["text"])
    if not ok:
        k05.append((where, detail.get("longest_common_prefix") if isinstance(detail, dict) else 0))
    if len(K.norm_space(quote)) < 20:
        q_len_fail.append((where, len(K.norm_space(quote))))


def _md(v):
    L = [f"# 机械核验报告 — {v['status'].upper()}", ""]
    L.append(f"- case_id: `{v.get('case_id')}`")
    L.append(f"- 通过：**{v['checks_passed']}/{v['checks_total']}**"
             f"（机械通过率 `{v['mechanical_overall']}`，`overall_kind={v['overall_kind']}`）")
    L.append(f"- blocking 未过：**{v['counts']['blocking']}**；"
             f"major 未过：**{v['counts']['major']}**；minor：{v['counts']['minor']}")
    L.append("")
    L.append("> `overall_kind=mechanical_ratio` 表示这是**机械核验通过率**，不是图谱正确的概率。")
    L.append("")
    if not v["counts"]["blocking"] and not v["counts"]["major"]:
        L.append("全部 blocking 与 major 通过。")
        L.append("")
    for level, title in (("blocking", "blocking（必须修，否则不得 success）"),
                         ("major", "major（修不完就在 status_reason 写明）"),
                         ("minor", "minor")):
        fails = [c for c in v["checks"] if c["level"] == level and c["status"] == "fail"]
        L.append(f"## {title} — {len(fails)} 项")
        L.append("")
        if not fails:
            L.append("（无）")
            L.append("")
            continue
        L.append("| 编号 | 问题 | 位置 | 怎么修 |")
        L.append("|---|---|---|---|")
        for c in fails:
            L.append(f"| {c['code']} | {_esc(c['message'])} | {_esc(str(c.get('where') or '—'))} | "
                     f"{_esc(str(c.get('how_to_fix') or '—'))} |")
        L.append("")
    L.append("## 通过项")
    L.append("")
    L.append("| 编号 | 说明 |")
    L.append("|---|---|")
    for c in v["checks"]:
        if c["status"] == "pass":
            L.append(f"| {c['code']} | {_esc(c['message'])} |")
    L.append("")
    L.append("## 只能人工判断（脚本不判）")
    L.append("")
    for h in v["human_only"]:
        L.append(f"- {h}")
    L.append("")
    return "\n".join(L) + "\n"


def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


if __name__ == "__main__":
    sys.exit(main())
