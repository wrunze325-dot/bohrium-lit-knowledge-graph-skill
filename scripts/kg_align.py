#!/usr/bin/env python3
"""kg_align.py — 跨篇实体对齐：**给候选，给依据，也给"不许合并"的理由**。

    python3 kg_align.py --work /app/work

输入（有谁用谁）：
  graph.json        已建好的节点（有则按节点跨篇比较）
  entities.json     kg_candidates.py 的实体候选（无 graph.json 时用它）

输出：
  alignment.json    {decisions:[{action:merge|keep_separate, basis[], evidence[], risk,...}], needs_review[]}

三条硬规矩（本题最容易失分的地方）：
  R1 **同形 ≠ 同一**。同 norm_key 只算"合并候选"，不算结论。
  R2 **instance 级默认不合并**。两篇各自的具体样品/批次/模型实例/数据切片是不同对象，
     除非原文同时提到同一实物（这要求一条跨篇证据，几乎不会自动成立）。
  R3 **缩写冲突先查展开**。同一缩写在两篇展开成不同全称 → `keep_separate` + `different_referent`，
     这是"把不同对象错误合并"的最典型来源。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K

ACRO_DEF = [
    # Full Name (ABC)
    re.compile(r"([A-Z][A-Za-z0-9'\-]*(?:\s+[A-Za-z0-9'\-]+){0,6})\s*\(([A-Z][A-Za-z0-9\-]{1,10})s?\)"),
    # ABC (Full Name)
    re.compile(r"\b([A-Z][A-Z0-9\-]{1,10})s?\s*\(([A-Za-z][A-Za-z0-9'\-]*(?:\s+[A-Za-z0-9'\-]+){1,6})\)"),
]

DESIGNATOR = re.compile(r"([A-Za-z][A-Za-z\-]{1,})[-_ ]?([0-9]{1,3}[A-Za-z]?|[A-Z]{1,3}[0-9]{1,3}[A-Za-z]?)$")

# 目录号 / 品系 / 批次 / 传代：出现这些标记的名字是**具体实例**，不是类型概念。
INSTANCE_MARK = re.compile(
    r"\b(?:ATCC|RRID|CVCL|DSMZ|ECACC|JCRB|CCLV|lot|batch|passage|P\d{1,2})\b"
    r"|\(ATCC[^)]*\)|#\d{2,}", re.I)


def looks_like_instance(name: str) -> bool:
    return bool(INSTANCE_MARK.search(name or ""))


def surface_in(text: str, surface: str):
    """surface 是否出现在 text 里（尽量按词边界，非词边界退化）。"""
    if not surface:
        return False
    if re.fullmatch(r"[A-Za-z0-9 \-_/.+]+", surface):
        pat = r"(?<![A-Za-z0-9])" + re.escape(surface) + r"(?![A-Za-z0-9])"
        return re.search(pat, text, re.I) is not None
    return surface.lower() in text.lower()


def sentence_around(text: str, surface: str, window: int = 260):
    """从段落里截出含 surface 的**连续**子串（保证是原文连续片段，可被 K05 命中）。"""
    n = K.norm_space(text)
    if not n:
        return None
    m = None
    if re.fullmatch(r"[A-Za-z0-9 \-_/.+]+", surface or ""):
        m = re.search(r"(?<![A-Za-z0-9])" + re.escape(surface) + r"(?![A-Za-z0-9])", n, re.I)
    if m is None:
        m = re.search(re.escape(surface), n, re.I) if surface else None
    if m is None:
        return None
    start = max(0, m.start() - window // 2)
    end = min(len(n), m.end() + window // 2)
    # 向标点靠拢，读起来像一句
    left = max(n.rfind(". ", 0, m.start()), n.rfind("; ", 0, m.start()))
    right = n.find(". ", m.end())
    if left != -1 and m.start() - left < window:
        start = left + 2
    if right != -1 and right - m.end() < window:
        end = right + 1
    quote = n[start:end].strip()
    # 再核一次：必须是该段的连续子串
    ok, _ = K.find_in_text(quote, n)
    return quote if ok and len(quote) >= 20 else n[max(0, m.start() - 60):min(len(n), m.end() + 60)].strip()


def acronym_map(paras):
    """每篇论文里 ACRONYM -> 候选展开列表。"""
    out = {}
    for p in paras:
        t = p.get("text", "")
        for rx in ACRO_DEF:
            for m in rx.finditer(t):
                first, second = m.group(1).strip(), m.group(2).strip()
                a, full = (second, first) if (second.isupper() or second.isalnum() and second.upper() == second) \
                    else (first, second)
                if not (2 <= len(a) <= 10) or not a.isalnum():
                    continue
                if a.upper() != a:
                    continue
                bucket = out.setdefault(a, [])
                if full not in bucket:
                    bucket.append(full)
    return out


def name_variant_basis(a: str, b: str):
    """同名不同写法的判定依据（用于给 basis 打标签）。"""
    basis = []
    la, lb = a.strip(), b.strip()
    if la == lb:
        basis.append("exact_string")
        return basis
    if la.lower() == lb.lower():
        basis.append("case_only")
    na = re.sub(r"[\s\-_/]", "", la).lower()
    nb = re.sub(r"[\s\-_/]", "", lb).lower()
    if na == nb and "case_only" not in basis:
        basis.append("hyphenation")
    if na.rstrip("s") == nb.rstrip("s") and na != nb:
        basis.append("plural")
    if (na in nb or nb in na) and na != nb:
        basis.append("same_definition")
    return basis or ["synonym"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--min-jaccard", type=float, default=0.62,
                    help="同 type 不同 norm_key 时的词元重合阈值（低精度，只做 needs_review）")
    args = ap.parse_args()

    work = args.work
    paras = K.read_jsonl(os.path.join(work, "paragraphs.jsonl"))
    if not paras:
        print(json.dumps({"ok": False, "reason": "no paragraphs"}, ensure_ascii=False))
        return 2

    by_paper = {}
    for p in paras:
        by_paper.setdefault(p["source_id"], []).append(p)
    papers = sorted(by_paper)
    acro = {sid: acronym_map(ps) for sid, ps in by_paper.items()}

    graph = K.read_json(os.path.join(work, "graph.json"))
    entities = K.read_json(os.path.join(work, "entities.json")) or {}
    items = []       # 统一成 (source_id, name, type, level, node_id|None, aliases)
    source_kind = None

    if graph and isinstance(graph.get("nodes"), list) and graph["nodes"]:
        source_kind = "graph.nodes"
        for n in graph["nodes"]:
            ps = n.get("papers") or sorted({m.get("source_id") for m in (n.get("mentions") or [])})
            for sid in ps:
                items.append({"source_id": sid, "name": n.get("name") or "",
                              "type": n.get("type") or "", "level": n.get("level") or "type",
                              "node_id": n.get("node_id"),
                              "aliases": [a.get("surface") for a in (n.get("aliases") or []) if a.get("surface")]})
    elif entities.get("entities"):
        source_kind = "entities.json"
        for e in entities["entities"]:
            for sid in e.get("papers", {}):
                items.append({"source_id": sid, "name": e.get("canonical_surface") or "",
                              "type": e.get("type") or "", "level": "type", "node_id": None,
                              "aliases": list(e.get("variants", {}))})

    decisions, review = [], []
    pairs_seen = 0
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if a["source_id"] == b["source_id"]:
                continue
            if a["type"] and b["type"] and a["type"] != b["type"]:
                continue
            # 名字里带目录号/品系/批次 → 升为实例级，交给 R2 处理
            if looks_like_instance(a["name"]):
                a = {**a, "level": "instance"}
            if looks_like_instance(b["name"]):
                b = {**b, "level": "instance"}
            pairs_seen += 1
            ka, kb = K.norm_key(a["name"]), K.norm_key(b["name"])
            basis, verdict, risk = None, None, None

            # ---- R2：instance 级默认不合并
            if (a["level"] == "instance" or b["level"] == "instance") and ka == kb:
                verdict, basis, risk = "keep_separate", ["different_level"], \
                    "两边都指向具体实例；同形不等于同一实物，需要同一批次/同一模型的原文证据才能合并"

            # ---- 同名不同写法
            if verdict is None and ka == kb:
                basis = name_variant_basis(a["name"], b["name"])
                # R3：缩写展开冲突
                conflict = _acro_conflict(a["name"], acro[a["source_id"]], acro[b["source_id"]])
                if conflict:
                    verdict, basis, risk = "keep_separate", ["different_referent"], conflict
                else:
                    verdict = "merge"

            # ---- 一个缩写是另一个的展开
            if verdict is None:
                ab = _is_acronym_of(a["name"], b["name"]) or _is_acronym_of(b["name"], a["name"])
                if ab:
                    conflict = _acro_conflict(a["name"] if ab == 1 else b["name"],
                                              acro[a["source_id"]], acro[b["source_id"]])
                    if conflict:
                        verdict, basis, risk = "keep_separate", ["different_referent"], conflict
                    else:
                        verdict, basis, risk = "needs_review", ["abbreviation"], \
                            "缩写/全称匹配，但需人工确认两篇指同一实体"

            # ---- 别名交叉命中
            if verdict is None:
                a_surfaces = {a["name"], *[x for x in a["aliases"] if x]}
                b_surfaces = {b["name"], *[x for x in b["aliases"] if x]}
                shared = {K.norm_key(s) for s in a_surfaces} & {K.norm_key(s) for s in b_surfaces}
                if shared:
                    verdict, basis, risk = "needs_review", ["synonym"], \
                        f"两篇出现过同一写法 {sorted(shared)[:3]}；需确认是否同一对象"

            # ---- 词元重合（弱候选，只送人工）
            if verdict is None:
                ja = _jac(ka.split("-"), kb.split("-"))
                if ja >= args.min_jaccard and min(len(ka), len(kb)) >= 6:
                    verdict, basis, risk = "needs_review", ["synonym"], \
                        f"词元重合 {ja:.2f}；可能是同一实体的不同写法，也可能是不同对象"

            if verdict is None:
                continue

            ev = _evidence(a, b, by_paper)
            d = {
                "decision_id": None,
                "action": "merge" if verdict == "merge" else
                          ("keep_separate" if verdict == "keep_separate" else "needs_review"),
                "level": "instance" if "instance" in (a["level"], b["level"]) else "type",
                "left": {"source_id": a["source_id"], "node_id": a["node_id"], "name": a["name"]},
                "right": {"source_id": b["source_id"], "node_id": b["node_id"], "name": b["name"]},
                "basis": basis,
                "evidence": ev,
                "reason": _reason(verdict, basis, a, b, risk),
                "risk": risk,
                "merged_into": a["node_id"] if (verdict == "merge" and a.get("node_id")) else None,
                "status": "asserted" if verdict in ("merge", "keep_separate") else "uncertain",
            }
            (review if verdict == "needs_review" else decisions).append(d)

    decisions = _dedupe(decisions)
    review = _dedupe(review)
    K.assign_decision_ids(decisions)
    for i, d in enumerate(review, 1):
        d["decision_id"] = f"R{i:03d}"

    out = {
        "schema": "litkg/alignment/v1",
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
        "source": source_kind,
        "papers": papers,
        "pairs_examined": pairs_seen,
        "merge_count": sum(1 for d in decisions if d["action"] == "merge"),
        "keep_separate_count": sum(1 for d in decisions if d["action"] == "keep_separate"),
        "needs_review_count": len(review),
        "decisions": decisions,
        "needs_review": review,
        "note": ("auto 决策只覆盖**机械可判**的情形（同名变体/缩写冲突/instance 级）；"
                 "needs_review 必须由 Agent 逐条裁定后写进 graph.json 的 alignment.decisions"),
    }
    K.write_json(os.path.join(work, "alignment.json"), out)
    print(json.dumps({"ok": True, "source": source_kind, "pairs_examined": pairs_seen,
                      "auto_decisions": len(decisions), "merge": out["merge_count"],
                      "keep_separate": out["keep_separate_count"],
                      "needs_review": len(review)}, ensure_ascii=False))
    return 0


def _dedupe(ds):
    seen, out = set(), []
    for d in ds:
        key = (d["left"]["source_id"], K.norm_key(d["left"]["name"]),
               d["right"]["source_id"], K.norm_key(d["right"]["name"]), d["action"])
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out


def _jac(x, y):
    sx, sy = set(x), set(y)
    if not sx or not sy:
        return 0.0
    return len(sx & sy) / len(sx | sy)


def _is_acronym_of(short: str, long: str):
    """short 是否像是 long 的缩写。返回 1/0（0 表示否）。

    严格化到能挡住这类误配：`1 µM` 被当成 `15 min` 的缩写（取首字母时把数字也算进去了）。
    规则：缩写必须全大写、2–8 字符、**至少两个字母**；长名的首字母只取**字母开头**的词。
    """
    s = re.sub(r"[^A-Za-z0-9]", "", short or "")
    if not (2 <= len(s) <= 8) or s.upper() != s:
        return 0
    if sum(1 for ch in s if ch.isalpha()) < 2:
        return 0
    words = [w for w in re.split(r"[\s\-_/]+", long or "") if w]
    words = [w for w in words if w[:1].isalpha()]
    if len(words) < 2:
        return 0
    initials = "".join(w[0] for w in words).upper()
    return 1 if initials == s.upper() else 0


def _acro_conflict(name, acro_a, acro_b):
    """同一缩写在两篇里展开成不同全称 → 返回冲突说明。"""
    key = re.sub(r"[^A-Za-z0-9]", "", name).upper()
    if len(key) < 2 or len(key) > 10:
        return None
    ea = {x.lower() for x in acro_a.get(key, [])}
    eb = {x.lower() for x in acro_b.get(key, [])}
    if ea and eb and not (ea & eb):
        return (f"缩写 {key} 在两篇展开不同：A={sorted(ea)[:2]} B={sorted(eb)[:2]}；"
                f"同形不同指，不得合并")
    return None


def _evidence(a, b, by_paper):
    ev = []
    for side in (a, b):
        paras = by_paper.get(side["source_id"], [])
        for surface in [side["name"], *[x for x in side.get("aliases", []) if x]]:
            hit = None
            for p in paras:
                if surface_in(p.get("text", ""), surface):
                    q = sentence_around(p.get("text", ""), surface)
                    if q:
                        hit = {"source_id": side["source_id"], "paragraph_id": p["paragraph_id"],
                               "quote": q, "support": "direct", "strength": "direct",
                               "covers": ["subject"], "surface": surface}
                        break
            if hit:
                ev.append(hit)
                break
    return ev


def _reason(verdict, basis, a, b, risk):
    who = f"`{a['name']}`({a['source_id']}) vs `{b['name']}`({b['source_id']})"
    if verdict == "merge":
        return f"{who}：写法差异可由 {basis} 解释，判为同一实体"
    if verdict == "keep_separate":
        return f"{who}：{risk or '同形不同指，判为不同实体'}"
    return f"{who}：{risk or '需要人工判断'}"


if __name__ == "__main__":
    sys.exit(main())
