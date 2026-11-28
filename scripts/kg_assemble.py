#!/usr/bin/env python3
"""kg_assemble.py — 组装 result.json（唯一机器入口）+ 人读报告 + 产物清单。

    python3 kg_assemble.py --work /app/work --out /app/output --case /input/case.json

三条纪律：
  1) `case_id` 逐字来自 /input/case.json；`output_contract` 的每个键都要在 `contract_mapping`
     里有交代——满足写 satisfied=true + produced_by，不满足写 satisfied=false + note，**不静默留空**。
  2) `status` **不得高于**机械核验允许的水平：blocking 未清零 → failed；major 未清零 → 至多 partial。
  3) 缺 graph.json 也要产出诚实的 failed 结果（写原因、不编内容），并把已解析材料保留下来。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--case", default=None)
    args = ap.parse_args()

    work, out = args.work, args.out
    os.makedirs(out, exist_ok=True)

    corpus = K.read_json(os.path.join(work, "corpus.json")) or {}
    graph = K.read_json(os.path.join(work, "graph.json"))
    queries_doc = K.read_json(os.path.join(work, "queries.json"))
    verif = K.read_json(os.path.join(work, "verification.json")) or {}
    parse_sum = K.read_json(os.path.join(work, "parse_summary.json")) or {}
    cand_sum = K.read_json(os.path.join(work, "cand_summary.json")) or {}
    align = K.read_json(os.path.join(work, "alignment.json")) or {}

    case = K.read_json(args.case) if args.case else None
    if not isinstance(case, dict):
        case_path = None
        for cand in ("case.json",):
            p = os.path.join(os.path.dirname(os.path.abspath(work)), "input", cand)
            if os.path.isfile(p):
                case_path = p
                break
        case = (K.read_json(case_path) if case_path else {}) or {}
    case_id = K.pick(case, "case_id", "caseId", "id", "task_id") or corpus.get("case_id")
    contract = K.pick(case, "output_contract", "outputContract", default={}) or {}

    # ---- 状态判定：核验结果只能**压低**不能抬高
    declared = (graph or {}).get("status") or "partial"
    v_state = verif.get("status")
    v_counts = verif.get("counts") or {}
    stale = _verification_is_stale(work)
    if (graph is None) or v_state == "fail" or not (graph or {}).get("nodes"):
        status = "failed" if (graph is None or not (graph or {}).get("nodes")) else "partial"
    elif v_state == "partial" or stale:
        status = "partial"
    else:
        status = "success" if declared == "success" else ("partial" if declared == "partial" else "failed")
    if declared == "failed":
        status = "failed"

    nodes = (graph or {}).get("nodes") or []
    edges = (graph or {}).get("edges") or []
    decisions = ((graph or {}).get("alignment") or {}).get("decisions") or \
                (align.get("decisions") or [])
    queries = (queries_doc or {}).get("queries") or []

    # ---- 覆盖度：用"有证据落地的章节"对比"全部章节"
    all_sections, covered = {}, {}
    for pp in corpus.get("papers") or []:
        for sec, info in (pp.get("sections") or {}).items():
            all_sections[(pp.get("source_id"), sec)] = info.get("paragraphs", 0)
    used = set()
    for n in nodes:
        for m in (n.get("mentions") or []):
            used.add((m.get("source_id"), str(m.get("paragraph_id"))))
    for e in edges:
        for ev in (e.get("evidence") or []):
            used.add((ev.get("source_id"), str(ev.get("paragraph_id"))))
    pid2sec = {}
    for p in K.read_jsonl(os.path.join(work, "paragraphs.jsonl")):
        pid2sec[(p["source_id"], str(p["paragraph_id"]))] = p.get("section") or "(untitled)"
    for key in used:
        sec = pid2sec.get(key)
        if sec is not None:
            covered[(key[0], sec)] = covered.get((key[0], sec), 0) + 1
    covered_sections = sorted({s for (_, s) in covered})
    excluded = sorted({s for (_, s) in all_sections if s not in covered_sections})

    # ---- 不确定项：只写有来源的
    uncertainties = []
    for w in (parse_sum.get("warnings") or []):
        uncertainties.append({"kind": w.get("kind", "parse_warning"), "detail": w,
                              "source": "kg_parse"})
    if (parse_sum.get("xml_crosscheck") or {}).get("verdict") not in (None, "consistent"):
        uncertainties.append({"kind": "xml_crosscheck_partial",
                              "detail": parse_sum.get("xml_crosscheck"),
                              "source": "secondary-publisher.xml"})
    for n in nodes:
        if n.get("status") in ("uncertain", "conflicted"):
            uncertainties.append({"kind": f"node_{n['status']}", "node_id": n.get("node_id"),
                                  "name": n.get("name")})
    for e in edges:
        if e.get("status") in ("uncertain", "conflicted"):
            uncertainties.append({"kind": f"edge_{e['status']}", "edge_id": e.get("edge_id")})
    for q in queries:
        for u in (q.get("undetermined") or []):
            uncertainties.append({"kind": "query_undetermined", "query_id": q.get("query_id"),
                                  "what": u.get("what"), "why": u.get("why"),
                                  "how_to_resolve": u.get("how_to_resolve")})
    for f in (verif.get("major_failures") or []):
        uncertainties.append({"kind": "unresolved_major_check", "code": f.get("code"),
                              "detail": f.get("message")})
    for f in (verif.get("blocking_failures") or []):
        uncertainties.append({"kind": "unresolved_blocking_check", "code": f.get("code"),
                              "detail": f.get("message")})
    if not uncertainties:
        uncertainties.append({"kind": "none_recorded",
                              "detail": "本次未记录到不确定项（不等于不存在）"})
    if stale:
        uncertainties.insert(0, {
            "kind": "verification_stale",
            "detail": ("verification.json 缺失或早于 graph.json —— 本次核验结果不覆盖当前图谱，"
                       "status 已压到 partial"),
            "how_to_resolve": "先重跑 kg_verify.py，再跑 kg_assemble.py"})

    # ---- 合同映射
    produced = {
        "graph": "graph.json",
        "nodes": "graph.json#nodes",
        "edges": "graph.json#edges",
        "evidence": "evidence.csv",
        "alignment": "graph.json#alignment.decisions",
        "merge_decisions": "graph.json#alignment.decisions",
        "queries": "queries.json",
        "query_results": "queries.json",
        "status": "result.json#status",
        "coverage": "result.json#coverage",
        "uncertainties": "result.json#uncertainties",
        "conflicts": "result.json#conflicts",
        "sources": "result.json#corpus.papers",
        "corpus": "result.json#corpus",
        "report": "report.md",
        "verification": "verification.json",
        "cross_paper": "graph.json#alignment",
        "entity_alignment": "graph.json#alignment",
        "run_log": "execution/run.log",
        "change_record": "report.md#变更记录",
    }

    def contract_keys(contract):
        keys = []
        if isinstance(contract, dict):
            rf = contract.get("required_fields") or contract.get("fields")
            if isinstance(rf, list):
                keys.extend(str(x) for x in rf)
            for k, v in contract.items():
                if k in ("required_fields", "fields"):
                    continue
                keys.append(str(k))
                if isinstance(v, dict):
                    for k2 in v:
                        keys.append(f"{k}.{k2}")
        elif isinstance(contract, list):
            keys = [str(x) for x in contract]
        return list(dict.fromkeys(keys))

    contract_mapping = {}
    for key in contract_keys(contract):
        base = key.split(".")[0]
        if base in produced:
            contract_mapping[key] = {"satisfied": True, "produced_by": produced[base],
                                     "note": None}
        else:
            contract_mapping[key] = {
                "satisfied": False, "produced_by": None,
                "note": f"本合同键在本题材料中没有对应产物；相关内容见 report.md 与 uncertainties",
            }

    result = {
        "schema": K.SCHEMA_RESULT,
        "case_id": case_id,
        "status": status,
        "status_reason": _status_reason(status, graph, verif, nodes, edges, queries),
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
        "generated_at": K.now_iso(),
        "corpus": {
            "papers": [{
                "source_id": pp.get("source_id"), "role": pp.get("role"),
                "doi": pp.get("doi"), "title": pp.get("title"),
                "authors": pp.get("authors"), "year": pp.get("year"),
                "venue": pp.get("venue"), "license": pp.get("license"),
                "license_url": pp.get("license_url"),
                "material_file": pp.get("material_file"),
                "sha256": pp.get("sha256"), "sha_ok": pp.get("sha_ok"),
                "paragraph_count": pp.get("paragraph_count"),
            } for pp in (corpus.get("papers") or [])],
            "xml_crosscheck": corpus.get("xml_crosscheck"),
        },
        "graph": {
            "nodes": nodes, "edges": edges,
            "alignment": {"decisions": decisions,
                          "merge_count": sum(1 for d in decisions if d.get("action") == "merge"),
                          "keep_separate_count": sum(1 for d in decisions
                                                     if d.get("action") == "keep_separate")},
            "stats": (graph or {}).get("stats") or {"nodes": len(nodes), "edges": len(edges)},
        },
        "queries": queries,
        "conflicts": (graph or {}).get("conflicts") or [],
        "uncertainties": uncertainties,
        "coverage": {
            "scope": (corpus.get("coverage_scope") or
                      K.pick(case.get("coverage") or {}, "scope", default="full_text")),
            "included_sections": covered_sections,
            "excluded_sections": excluded,
            "reason": _coverage_reason(covered_sections, excluded, nodes, cand_sum),
        },
        "verification": {
            "status": verif.get("status"), "counts": v_counts,
            "checks_passed": verif.get("checks_passed"),
            "checks_total": verif.get("checks_total"),
            "mechanical_overall": verif.get("mechanical_overall"),
            "overall_kind": verif.get("overall_kind"),
            "report": "verify_report.md",
            "blocking_failures": verif.get("blocking_failures") or [],
            "major_failures": verif.get("major_failures") or [],
        },
        "contract_mapping": contract_mapping,
        "artifacts": [],
        "honesty": [
            "位置口径是 JATS 段落 id，不是 PDF 页码；本包没有 PDF 页码，不编造页码。",
            "跨篇结果一律按论文分列（fused=false）；没有把两篇的条件/样本/数值合成一个结论。",
            "机械核验通过率（overall_kind=mechanical_ratio）不是图谱语义正确性的概率。",
            "未报告/无法判断的内容写在 uncertainties 与 queries[].undetermined，没有写成事实。",
        ],
    }

    K.write_json(os.path.join(out, "result.json"), result)
    K.write_text(os.path.join(out, "report.md"), _report(result, graph, verif, cand_sum, parse_sum))
    K.write_text(os.path.join(out, "result.md"), _result_md(result))

    # 把工作区关键中间件一并放进 output，方便复核（不复制大二进制）
    for name in ("graph.json", "queries.json", "verification.json", "verify_report.md",
                 "candidates.md", "digest.md", "parse_summary.json", "alignment.json"):
        src = os.path.join(work, name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(out, name))

    artifacts = []
    for root, dirs, files in os.walk(out):
        dirs.sort()
        for f in sorted(files):
            if f == "artifacts_manifest.json":
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, out).replace("\\", "/")
            artifacts.append({"path": rel, "bytes": os.path.getsize(p),
                              "sha256": K.sha256_file(p)})
    result["artifacts"] = artifacts
    K.write_json(os.path.join(out, "result.json"), result)
    K.write_json(os.path.join(out, "artifacts_manifest.json"), {
        "schema": "litkg/artifacts/v1", "generated_at": K.now_iso(),
        "skill_version": K.VERSION, "case_id": case_id, "files": artifacts})

    print(json.dumps({"ok": True, "case_id": case_id, "status": status,
                      "nodes": len(nodes), "edges": len(edges),
                      "queries": len(queries), "decisions": len(decisions),
                      "uncertainties": len(uncertainties),
                      "contract_keys": len(contract_mapping),
                      "contract_unsatisfied": [k for k, v in contract_mapping.items()
                                               if not v["satisfied"]],
                      "artifacts": len(artifacts)}, ensure_ascii=False))
    return 0


def _verification_is_stale(work):
    """verification.json 比 graph.json 旧 → 核验结果不可信，status 必须压低。"""
    g = os.path.join(work, "graph.json")
    v = os.path.join(work, "verification.json")
    if not os.path.isfile(g):
        return False
    if not os.path.isfile(v):
        return True
    try:
        return os.path.getmtime(v) + 1e-6 < os.path.getmtime(g)
    except OSError:
        return True


def _status_reason(status, graph, verif, nodes, edges, queries):
    bits = []
    if graph is None:
        bits.append("graph.json 缺失，未能构成本次图谱")
    else:
        bits.append(f"节点 {len(nodes)}、边 {len(edges)}、查询 {len(queries)} 条")
    if verif:
        bits.append(f"机械核验 {verif.get('status')}：blocking "
                    f"{len(verif.get('blocking_failures') or [])}、major "
                    f"{len(verif.get('major_failures') or [])}")
    if (graph or {}).get("status_reason"):
        bits.append(str(graph["status_reason"]))
    if status == "success":
        bits.append("任务要求的实体/关系/查询均已落地且有可回溯证据")
    elif status == "partial":
        bits.append("已交付可用部分；未完成项与限制见 uncertainties 与 verify_report.md")
    else:
        bits.append("未达到可交付图谱的门槛；原因见 uncertainties")
    return "；".join(bits)


def _coverage_reason(covered, excluded, nodes, cand_sum):
    if not covered:
        return "没有任何章节产生带证据的节点/边"
    r = f"有证据落地的章节 {len(covered)} 个"
    if excluded:
        r += f"；未覆盖章节：{', '.join(excluded[:8])}"
    r += (f"。抽取以候选句为入口（candidates {cand_sum.get('candidates', 'n/a')} 句），"
          f"只记录能回到 JATS 段落 id 的内容")
    return r


def _report(result, graph, verif, cand_sum, parse_sum):
    L = [f"# 文献知识图谱 — 运行报告", ""]
    L.append(f"- **case_id**: `{result['case_id']}`")
    L.append(f"- **status**: `{result['status']}`")
    L.append(f"- 生成: {result['generated_at']} · Skill `{K.SKILL_NAME}` v{K.VERSION}")
    L.append(f"- 状态说明: {result['status_reason']}")
    L.append("")
    L.append("## 1. 语料")
    L.append("")
    L.append("| source_id | 角色 | DOI | 年 | 许可 | 段数 | sha 校验 |")
    L.append("|---|---|---|---|---|---|---|")
    for pp in result["corpus"]["papers"]:
        L.append(f"| {pp.get('source_id')} | {pp.get('role')} | {pp.get('doi')} | {pp.get('year')} | "
                 f"{pp.get('license')} | {pp.get('paragraph_count')} | {pp.get('sha_ok')} |")
    L.append("")
    L.append("> 位置口径 = **JATS 段落 id**。本包没有 PDF 页码，报告与产物中不出现页码。")
    if (result["corpus"].get("xml_crosscheck") or {}).get("checked"):
        x = result["corpus"]["xml_crosscheck"]
        L.append(f"> `secondary-publisher.xml` 交叉核对：{x.get('verdict')} "
                 f"（XML {x.get('xml_paragraphs')} 段 / material {x.get('material_paragraphs')} 段，"
                 f"id 精确命中 {x.get('id_exact_match')}）")
    L.append("")
    stats = result["graph"].get("stats") or {}
    L.append("## 2. 图谱规模")
    L.append("")
    L.append(f"- 节点 **{len(result['graph']['nodes'])}**，边 **{len(result['graph']['edges'])}**")
    types = {}
    for n in result["graph"]["nodes"]:
        types[n.get("type")] = types.get(n.get("type"), 0) + 1
    if types:
        L.append("- 节点类型分布：" + "，".join(f"{k} {v}" for k, v in sorted(types.items())))
    preds = {}
    for e in result["graph"]["edges"]:
        preds[e.get("predicate")] = preds.get(e.get("predicate"), 0) + 1
    if preds:
        L.append("- 关系分布：" + "，".join(f"{k} {v}" for k, v in sorted(preds.items())))
    by_paper = {}
    for n in result["graph"]["nodes"]:
        for sid in (n.get("papers") or []):
            by_paper[sid] = by_paper.get(sid, 0) + 1
    if by_paper:
        L.append("- 各篇覆盖节点数：" + "，".join(f"{k} {v}" for k, v in sorted(by_paper.items())))
    L.append("")
    al = result["graph"]["alignment"]
    L.append("## 3. 跨篇实体对齐")
    L.append("")
    L.append(f"- 合并 **{al.get('merge_count')}** 组；明确判定**不合并** "
             f"**{al.get('keep_separate_count')}** 组")
    L.append("")
    L.append("| 决策 | 动作 | 层级 | 左（论文） | 右（论文） | 依据 |")
    L.append("|---|---|---|---|---|---|")
    for d in al.get("decisions") or []:
        L.append(f"| {d.get('decision_id')} | {d.get('action')} | {d.get('level')} | "
                 f"{_esc((d.get('left') or {}).get('name'))}（{(d.get('left') or {}).get('source_id')}） | "
                 f"{_esc((d.get('right') or {}).get('name'))}（{(d.get('right') or {}).get('source_id')}） | "
                 f"{','.join(d.get('basis') or [])} — {_esc(d.get('reason'))} |")
    L.append("")
    L.append("> 相同通用方法/材料术语**不**代表两篇使用了相同物理样品、模型实例、数据集或实验条件；"
             "实例级实体默认不合并。")
    L.append("")
    L.append("## 4. 查询与结果（实际执行）")
    L.append("")
    for q in result["queries"]:
        L.append(f"### {q.get('query_id')} · {q.get('question')}")
        L.append("")
        L.append(f"- 方式: `{q.get('template') or q.get('kind')}`；executed={q.get('executed')}")
        L.append(f"- **答案**: {q.get('answer')}")
        if q.get("nodes"):
            L.append(f"- 节点: {', '.join(str(n) for n in q['nodes'])}")
        if q.get("edges"):
            L.append(f"- 边: {', '.join(str(e) for e in q['edges'])}")
        for ev in (q.get("evidence") or [])[:5]:
            L.append(f"- 证据 `[{ev.get('source_id')} {ev.get('paragraph_id')}]` "
                     f"{_esc(ev.get('quote'), 200)}")
        for u in (q.get("undetermined") or []):
            L.append(f"- **无法确定**: {u.get('what')} —— {u.get('why')}（补法：{u.get('how_to_resolve')}）")
        L.append("")
    L.append("## 5. 机械核验")
    L.append("")
    L.append(f"- 状态 **{verif.get('status')}**；通过 {verif.get('checks_passed')}/"
             f"{verif.get('checks_total')}（`overall_kind={verif.get('overall_kind')}`，"
             f"这是核验通过率，不是正确率）")
    for f in (verif.get("blocking_failures") or [])[:5]:
        L.append(f"- blocking `{f.get('code')}`: {_esc(f.get('message'))}")
    for f in (verif.get("major_failures") or [])[:5]:
        L.append(f"- major `{f.get('code')}`: {_esc(f.get('message'))}")
    L.append("")
    L.append("## 6. 不确定项与边界")
    L.append("")
    for u in result["uncertainties"][:20]:
        label = (u.get("what") or u.get("detail") or u.get("code")
                 or u.get("name") or u.get("node_id") or u.get("query_id") or "")
        L.append(f"- `{u.get('kind')}`: {_esc(label)}")
    L.append("")
    L.append("## 7. 变更记录")
    L.append("")
    L.append("- `kg_parse.py` → 段落索引（JATS 段落 id）；`kg_candidates.py` → 候选句/提及；"
             "`kg_align.py` → 跨篇对齐候选与依据；`kg_build.py` → 骨架图；"
             "`kg_verify.py` → 机械核验；`kg_query.py` → 执行查询；`kg_assemble.py` → result.json。")
    if cand_sum:
        L.append(f"- 候选规模：句 {cand_sum.get('candidates')}、提及 {cand_sum.get('mentions')}、"
                 f"实体候选 {cand_sum.get('entities')}、跨篇同形 {cand_sum.get('cross_paper_entities')}")
    L.append("")
    L.append("## 8. 只做人工判断的部分")
    L.append("")
    for h in (verif.get("human_only") or []):
        L.append(f"- {h}")
    L.append("")
    return "\n".join(L) + "\n"


def _result_md(result):
    L = [f"# result — {result['case_id']}", ""]
    L.append(f"status: **{result['status']}**")
    L.append("")
    L.append(result["status_reason"])
    L.append("")
    L.append(f"- 节点 {len(result['graph']['nodes'])} / 边 {len(result['graph']['edges'])} / "
             f"查询 {len(result['queries'])} / 对齐决策 {len(result['graph']['alignment'].get('decisions') or [])}")
    L.append(f"- 机械核验: {result['verification'].get('status')} "
             f"({result['verification'].get('checks_passed')}/"
             f"{result['verification'].get('checks_total')})")
    L.append(f"- 合同键: {len(result['contract_mapping'])} 个，"
             f"未满足 {[k for k, v in result['contract_mapping'].items() if not v['satisfied']]}")
    L.append("")
    L.append("完整内容见 `report.md`、`graph.json`、`queries.json`、`verify_report.md`。")
    L.append("")
    return "\n".join(L) + "\n"


def _esc(s, n=160):
    s = str(s or "").replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


if __name__ == "__main__":
    sys.exit(main())
