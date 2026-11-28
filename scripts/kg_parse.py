#!/usr/bin/env python3
"""kg_parse.py — 读 /input，产出**段落索引**（一切证据的唯一来源）。

    python3 kg_parse.py --input /input --out /app/work

产物（全部落在 --out）：
  corpus.json        语料元数据（source_id / DOI / 许可 / sha256 / 每篇段落数）
  paragraphs.jsonl   每段一行，位置口径 = JATS 段落 id（不产出页码）
  anchors.csv        段落索引表（人读/快速 grep）
  digest.md          结构地图（省 token：先读这个，不要一上来读全文）
  parse_summary.json 解析统计 + 警告 + 失败项

设计原则：
  1) **容错优先**：字段名按别名表匹配，形状按多种布局尝试；匹配不到就降级并记账，不崩。
  2) **不猜内容**：解析不到段落就写 failed + 原因，绝不补写正文。
  3) **不造页码**：本包没有 PDF 页码，位置只用 JATS 段落 id。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K
import kg_jats as J

CASE_KEYS = ("case.json",)
MANIFEST_KEYS = ("corpus-manifest.json", "corpus_manifest.json", "corpusmanifest.json",
                 "manifest.json", "corpus.json")
MATERIAL_KEYS = ("material.json", "materials.json")
PRIMARY_KEYS = ("primary-material.json", "primary_material.json", "primary.json")
SECONDARY_KEYS = ("secondary-material.json", "secondary_material.json", "secondary.json")
TASK_KEYS = ("task.md", "TASK.md", "task.markdown")
XML_KEYS = ("secondary-publisher.xml", "secondary_publisher.xml")

PARA_LIST_KEYS = ("paragraphs", "paras", "paragphs", "p", "body", "text_blocks", "blocks")
PAPER_LIST_KEYS = ("papers", "documents", "docs", "items", "corpus", "sources", "materials")
PID_KEYS = ("paragraph_id", "para_id", "pid", "id", "xml_id", "xml:id", "key")
PTEXT_KEYS = ("text", "content", "paragraph_text", "body", "value", "plain_text", "raw_text")
SECTION_KEYS = ("section", "section_title", "heading", "section_name")
SID_KEYS = ("section_id", "sec_id", "sec")
SRC_KEYS = ("source_id", "paper_id", "doc_id", "document_id", "key", "id", "sourceId")


def find_file(input_dir, names, pattern=None):
    for n in names:
        p = os.path.join(input_dir, n)
        if os.path.isfile(p):
            return p
    if pattern:
        hits = sorted(glob.glob(os.path.join(input_dir, pattern)))
        if hits:
            return hits[0]
    return None


def load_material_file(path, default_source_id=None):
    """把一个 material 文件归一成 [paper,...]。任何形状都试一遍。"""
    data = K.read_json(path)
    if data is None:
        return [], {"file": os.path.basename(path), "error": "unreadable_json"}
    info = {"file": os.path.basename(path), "shape": None, "papers": 0, "paragraphs": 0}

    def norm_paper(obj, fallback_sid):
        if not isinstance(obj, dict):
            return None
        sid = K.pick(obj, *SRC_KEYS, default=fallback_sid)
        paras = None
        for k in PARA_LIST_KEYS:
            if isinstance(obj.get(k), list):
                paras = obj[k]
                break
        if paras is None and isinstance(obj.get("sections"), list):
            paras = []
            for sec in obj["sections"]:
                if not isinstance(sec, dict):
                    continue
                stitle = K.pick(sec, *SECTION_KEYS, default="") or ""
                ssid = K.pick(sec, *SID_KEYS, default="") or ""
                inner = None
                for k in PARA_LIST_KEYS:
                    if isinstance(sec.get(k), list):
                        inner = sec[k]
                        break
                if inner is None:
                    inner = [sec] if any(kk in sec for kk in PTEXT_KEYS) else []
                for sub in inner:
                    if isinstance(sub, dict):
                        sub = dict(sub)
                        sub.setdefault("section", stitle)
                        sub.setdefault("section_id", ssid)
                    paras.append(sub)
        if paras is None and isinstance(obj.get("paragraphs"), dict):
            paras = [{"paragraph_id": k2, "text": v} for k2, v in obj["paragraphs"].items()]
        if paras is None:
            return None
        out = {
            "source_id": str(sid) if sid else None,
            "doi": K.pick(obj, "doi", "DOI"),
            "title": K.pick(obj, "title", "article_title", "article-title"),
            "authors": K.as_list(K.pick(obj, "authors", "author", "author_list", default=[])),
            "year": K.pick(obj, "year", "pub_year", "publication_year"),
            "venue": K.pick(obj, "venue", "journal", "journal_title", "container_title"),
            "license": K.pick(obj, "license", "licence", "license_type", "copyright"),
            "license_url": K.pick(obj, "license_url", "licence_url"),
            "sha256": K.pick(obj, "sha256", "hash", "source_hash", "checksum"),
            "paragraphs": [],
        }
        for i, p in enumerate(paras, 1):
            if not isinstance(p, dict):
                if isinstance(p, str):
                    p = {"text": p}
                else:
                    continue
            text = K.pick(p, *PTEXT_KEYS, default="")
            if not isinstance(text, str) or not text.strip():
                continue
            pid = K.pick(p, *PID_KEYS)
            out["paragraphs"].append({
                "paragraph_id": str(pid) if pid else f"auto-p{i}",
                "section": str(K.pick(p, *SECTION_KEYS, default="") or ""),
                "section_id": str(K.pick(p, *SID_KEYS, default="") or ""),
                "type": str(K.pick(p, "type", "kind", default="body") or "body"),
                "order": int(K.pick(p, "order", "seq", "index", default=i) or i),
                "text": K.norm_space(text),
            })
        return out

    papers = []
    if isinstance(data, list):
        info["shape"] = "list"
        for i, obj in enumerate(data):
            p = norm_paper(obj, f"{default_source_id or 'P'}{i + 1}")
            if p:
                papers.append(p)
    elif isinstance(data, dict):
        for k in PAPER_LIST_KEYS:
            if isinstance(data.get(k), list) and data[k]:
                info["shape"] = f"dict.{k}"
                for i, obj in enumerate(data[k]):
                    p = norm_paper(obj, None)
                    if p:
                        papers.append(p)
                break
        if not papers:
            p = norm_paper(data, default_source_id)
            if p:
                info["shape"] = "single"
                papers.append(p)
    if not papers:
        info["error"] = info.get("error") or "no_paragraphs_found"
    info["papers"] = len(papers)
    info["paragraphs"] = sum(len(p["paragraphs"]) for p in papers)
    return papers, info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/work")
    ap.add_argument("--max-digest-paras", type=int, default=3,
                    help="digest.md 里每节展示的首/末段数")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    summary = {"ok": False, "warnings": [], "failures": [], "input_dir": os.path.abspath(args.input)}
    files_found = {}

    case_path = find_file(args.input, CASE_KEYS, "case*.json")
    manifest_path = find_file(args.input, MANIFEST_KEYS)
    if manifest_path is None:
        cands = [p for p in glob.glob(os.path.join(args.input, "*.json"))
                 if re.search(r"manifest|corpus", os.path.basename(p), re.I)]
        manifest_path = cands[0] if cands else None
    material_path = find_file(args.input, MATERIAL_KEYS)
    primary_path = find_file(args.input, PRIMARY_KEYS)
    secondary_path = find_file(args.input, SECONDARY_KEYS)
    xml_path = find_file(args.input, XML_KEYS, "*publisher*.xml")

    for label, p in (("case", case_path), ("manifest", manifest_path), ("material", material_path),
                     ("primary", primary_path), ("secondary", secondary_path), ("xml", xml_path)):
        if p:
            files_found[label] = {"path": os.path.basename(p), "bytes": os.path.getsize(p),
                                  "sha256": K.sha256_file(p)}
            summary.setdefault("input_files", {})[os.path.basename(p)] = files_found[label]

    if not case_path:
        summary["failures"].append({"what": "case.json", "why": "not found",
                                    "how_to_resolve": "确认 /input 下有 case.json"})
    case = K.read_json(case_path) if case_path else {}
    case = case if isinstance(case, dict) else {}
    case_id = K.pick(case, "case_id", "caseId", "id", "task_id", "taskId")

    # ---- 清单（论文身份的唯一权威）
    manifest = K.read_json(manifest_path) if manifest_path else None
    manifest = manifest if isinstance(manifest, dict) else {}
    man_papers = []
    for k in PAPER_LIST_KEYS:
        if isinstance(manifest.get(k), list) and manifest[k]:
            for obj in manifest[k]:
                if isinstance(obj, dict):
                    man_papers.append(obj)
            break
    if not man_papers and manifest:
        man_papers = [manifest]

    def man_view(obj):
        sid = K.pick(obj, *SRC_KEYS)
        return {
            "source_id": str(sid) if sid else None,
            "role": K.pick(obj, "role", "kind", default=None),
            "doi": K.pick(obj, "doi", "DOI"),
            "title": K.pick(obj, "title", "article_title"),
            "authors": K.as_list(K.pick(obj, "authors", "author", default=[])),
            "year": K.pick(obj, "year"),
            "venue": K.pick(obj, "venue", "journal"),
            "license": K.pick(obj, "license", "licence"),
            "license_url": K.pick(obj, "license_url", "licence_url"),
            "material_file": K.pick(obj, "material_file", "file", "path"),
            "sha256": K.pick(obj, "sha256", "hash", "source_hash", "checksum"),
            "paragraph_count": K.pick(obj, "paragraph_count", "n_paragraphs"),
        }

    manifest_papers = [man_view(o) for o in man_papers]
    manifest_papers = [m for m in manifest_papers if m.get("source_id")]

    # ---- 材料（段落的唯一来源）；manifest 优先决定身份
    loaded, load_info = [], {}
    for label, path, default_sid in (("material", material_path, None),
                                     ("primary", primary_path, "P1"),
                                     ("secondary", secondary_path, "P2")):
        if not path:
            continue
        papers, info = load_material_file(path, default_sid)
        load_info[label] = info
        if info.get("error"):
            summary["warnings"].append({"kind": "material_unreadable", "file": info["file"],
                                        "detail": info["error"]})
        for p in papers:
            loaded.append((label, info["file"], p))

    # 为没有 source_id 的材料按 manifest 顺序或文件名补
    def guess_sid(label, idx):
        if manifest_papers:
            for m in manifest_papers:
                role = str(m.get("role") or "").lower()
                if label == "primary" and role in ("primary", "original", "first"):
                    return m["source_id"]
                if label == "secondary" and role in ("secondary", "new", "added", "second"):
                    return m["source_id"]
            if idx < len(manifest_papers):
                return manifest_papers[idx]["source_id"]
        return f"P{idx + 1}"

    merged = {}   # source_id -> paper dict
    order = []

    def ensure(sid, **meta):
        if sid not in merged:
            merged[sid] = {"source_id": sid, "role": None, "doi": None, "title": None,
                           "authors": [], "year": None, "venue": None, "license": None,
                           "license_url": None, "material_file": None, "sha256": None,
                           "paragraphs": [], "para_ids": set()}
            order.append(sid)
        for k, v in meta.items():
            if v not in (None, "", []) and merged[sid].get(k) in (None, "", []):
                merged[sid][k] = v
        return merged[sid]

    first_of_label = {}
    for idx, (label, fname, p) in enumerate(loaded):
        sid = p.get("source_id") or guess_sid(label, idx)
        rec = ensure(sid)
        rec["material_file"] = rec["material_file"] or fname
        for key in ("doi", "title", "authors", "year", "venue", "license", "license_url"):
            if rec.get(key) in (None, "", []) and p.get(key) not in (None, "", []):
                rec[key] = p[key]
        if label in ("primary", "secondary"):
            # 单篇文件才对这篇负责；若一个"单篇"文件里塞了多篇，只认第一篇并记账。
            if label not in first_of_label:
                first_of_label[label] = sid
                if not rec["role"]:
                    rec["role"] = "primary" if label == "primary" else "secondary"
            elif first_of_label[label] != sid:
                summary["warnings"].append({
                    "kind": "multi_paper_in_single_file", "file": fname, "source_id": sid,
                    "detail": f"{fname} 标注为 {label}，但含多篇；只对第一篇标注 role"})
        for para in p["paragraphs"]:
            pid = para["paragraph_id"]
            if pid in rec["para_ids"]:
                continue
            rec["para_ids"].add(pid)
            rec["paragraphs"].append(para)

    # manifest 是论文身份的唯一权威：有值就覆盖（避免把 A 篇的 DOI 套到 B 篇）
    for m in manifest_papers:
        rec = ensure(m["source_id"])
        for key in ("role", "doi", "title", "authors", "year", "venue", "license",
                    "license_url", "material_file", "sha256"):
            if m.get(key) not in (None, "", []):
                rec[key] = m[key]
        if m.get("paragraph_count") and len(rec["paragraphs"]) and \
           int(m["paragraph_count"]) != len(rec["paragraphs"]):
            summary["warnings"].append({
                "kind": "paragraph_count_mismatch", "source_id": m["source_id"],
                "manifest": m["paragraph_count"], "parsed": len(rec["paragraphs"])})

    # sha 复算（K03 的数据来源）
    for sid, rec in merged.items():
        rec["sha_ok"] = None
        mf = rec.get("material_file")
        if mf:
            cand = mf if os.path.isabs(mf) else os.path.join(args.input, os.path.basename(mf))
            if os.path.isfile(cand):
                actual = K.sha256_file(cand)
                rec["material_sha256_actual"] = actual
                if rec.get("sha256"):
                    rec["sha_ok"] = (actual == rec["sha256"])
                    if not rec["sha_ok"]:
                        summary["failures"].append({
                            "what": "sha256_mismatch", "source_id": sid,
                            "manifest": rec["sha256"], "actual": actual,
                            "how_to_resolve": "以实际文件哈希为准，并在 uncertainties 里写明"})
                else:
                    rec["sha256"] = actual
                    rec["sha_ok"] = None
                    summary["warnings"].append({"kind": "sha_from_file", "source_id": sid,
                                                "detail": "manifest 未给 sha256，用实际文件哈希填充"})

    # 排序：primary 优先，其余按 manifest 顺序
    def rank(sid):
        rec = merged[sid]
        if rec.get("role") == "primary":
            return (0, order.index(sid))
        if rec.get("role") == "secondary":
            return (1, order.index(sid))
        return (2, order.index(sid))

    ordered = [merged[s] for s in sorted(order, key=rank)]
    total_paras = sum(len(p["paragraphs"]) for p in ordered)

    if total_paras == 0:
        summary["failures"].append({"what": "paragraphs", "why": "解析出 0 个段落",
                                    "how_to_resolve": "确认 material*.json 的段落字段名（见 kg_lib 别名表）"})
        K.write_json(os.path.join(args.out, "parse_summary.json"), summary)
        K.write_json(os.path.join(args.out, "corpus.json"),
                     {"schema": K.SCHEMA_IN, "case_id": case_id, "papers": [],
                      "status": "failed", "reason": "no_paragraphs"})
        print("[kg_parse] FAILED: no paragraphs; see parse_summary.json")
        return 2

    # ---- XML 交叉核对（secondary-publisher.xml）
    # 判据是"material 的段落文本是否为该 XML 全文的连续子串"——这才是"有没有改字"。
    # 抽取策略差异（组织方跳过整节、inline 渲染不同）不算不一致，只作为参考计数。
    xml_check = {"checked": False}
    if xml_path:
        try:
            doc = J.parse_jats_file(xml_path, source_id="XML")
            xml_full = K.norm_space(" ".join(p["text"] for p in doc["paragraphs"]))
            # 连被跳过的块一起拼出的"超集文本"：用来区分"原文里根本没有"与"在被跳过的块里"
            try:
                with open(xml_path, "rb") as fh:
                    xml_all = J.all_text(fh.read())
            except Exception:
                xml_all = xml_full
            xml_ids = {p["paragraph_id"] for p in doc["paragraphs"]}
            target = None
            for rec in ordered:
                if rec.get("role") == "secondary":
                    target = rec
                    break
            if target is None:
                target = ordered[-1]
            not_sub, policy_only, id_absent = [], [], []
            for p in target["paragraphs"]:
                text = p["text"]
                if K.find_in_text(text, xml_full)[0]:
                    continue
                if K.find_in_text(text, xml_all)[0]:
                    policy_only.append(p["paragraph_id"])   # 在被跳过的块里 → 策略差异
                else:
                    not_sub.append(p["paragraph_id"])       # 原文里找不到 → 真问题
                if p["paragraph_id"] not in xml_ids:
                    id_absent.append(p["paragraph_id"])
            n = len(target["paragraphs"])
            xml_check = {
                "checked": True, "source_id": target["source_id"],
                "xml_paragraphs": len(doc["paragraphs"]), "material_paragraphs": n,
                "id_exact_match": n - len(id_absent),
                "text_is_contiguous_substring": n - len(not_sub) - len(policy_only),
                "text_in_skipped_block": policy_only[:20],
                "text_not_found_in_xml": not_sub[:20],
                "id_absent_in_xml": id_absent[:20],
                "verdict": "consistent" if not not_sub else "partial",
                "policy_note": ("抽取策略差异不算不一致：①段落落在被跳过的块里（如补充材料模板句）→ "
                                "记入 text_in_skipped_block；②只有『原文里任何位置都找不到这段文字』"
                                "才判 partial。"),
            }
            if not_sub:
                summary["warnings"].append({"kind": "xml_crosscheck", "detail": xml_check})
            elif policy_only:
                summary["warnings"].append({
                    "kind": "xml_crosscheck_policy", "source_id": target["source_id"],
                    "detail": f"{len(policy_only)} 段只出现在被跳过的块里（抽取策略差异，不是数据问题）",
                    "paragraphs": policy_only[:10]})
        except Exception as exc:  # XML 坏了也不能挡住主流程
            xml_check = {"checked": False, "error": repr(exc)[:200]}
            summary["warnings"].append({"kind": "xml_parse_failed", "detail": repr(exc)[:200]})

    # ---- 写产物
    corpus = {
        "schema": K.SCHEMA_IN,
        "case_id": case_id,
        "status": "ok",
        "generated_by": f"{K.SKILL_NAME} {K.VERSION}",
        "papers": [{
            "source_id": rec["source_id"], "role": rec.get("role"),
            "doi": rec.get("doi"), "title": rec.get("title"),
            "authors": rec.get("authors") or [], "year": rec.get("year"),
            "venue": rec.get("venue"), "license": rec.get("license"),
            "license_url": rec.get("license_url"),
            "material_file": rec.get("material_file"),
            "sha256": rec.get("sha256"), "sha_ok": rec.get("sha_ok"),
            "paragraph_count": len(rec["paragraphs"]),
            "sections": _section_map(rec["paragraphs"]),
        } for rec in ordered],
        "input_files": summary.get("input_files", {}),
        "xml_crosscheck": xml_check,
        "coverage_scope": K.pick((case.get("coverage") or {}), "scope", default="full_text"),
        "output_contract": case.get("output_contract") or {},
    }
    K.write_json(os.path.join(args.out, "corpus.json"), corpus)

    rows = []
    for rec in ordered:
        for p in rec["paragraphs"]:
            p2 = dict(p)
            p2["source_id"] = rec["source_id"]
            rows.append(p2)
    K.write_jsonl(os.path.join(args.out, "paragraphs.jsonl"), rows)

    with open(os.path.join(args.out, "anchors.csv"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("source_id,paragraph_id,section,section_id,type,order,chars,head\n")
        for p in rows:
            head = p["text"][:80].replace('"', "'")
            fh.write(f'{p["source_id"]},{p["paragraph_id"]},"{p["section"]}","{p["section_id"]}",'
                     f'{p["type"]},{p["order"]},{len(p["text"])},"{head}"\n')

    K.write_text(os.path.join(args.out, "digest.md"),
                 _digest(corpus, rows, args.max_digest_paras))

    summary.update({"ok": True, "case_id": case_id, "papers": len(ordered),
                    "paragraphs": total_paras, "load_info": load_info,
                    "per_paper": {r["source_id"]: {"role": r.get("role"),
                                                   "paragraphs": len(r["paragraphs"]),
                                                   "doi": r.get("doi"),
                                                   "license": r.get("license")}
                                  for r in ordered}})
    K.write_json(os.path.join(args.out, "parse_summary.json"), summary)
    print(json.dumps({"ok": True, "case_id": case_id, "papers": len(ordered),
                      "paragraphs": total_paras,
                      "warnings": len(summary["warnings"]),
                      "failures": len(summary["failures"])}, ensure_ascii=False))
    return 0


def _section_map(paragraphs):
    out = {}
    for p in paragraphs:
        key = p["section"] or "(untitled)"
        slot = out.setdefault(key, {"section_id": p["section_id"], "paragraphs": 0,
                                    "first_ids": [], "type": p["type"]})
        slot["paragraphs"] += 1
        if len(slot["first_ids"]) < 3:
            slot["first_ids"].append(p["paragraph_id"])
    return out


def _digest(corpus, rows, max_paras):
    lines = ["# 语料结构地图（kg_parse 生成；先读这个，再决定要不要读全文）", ""]
    lines.append(f"- case_id: `{corpus.get('case_id')}`")
    lines.append(f"- 论文数: {len(corpus['papers'])}；段总数: {len(rows)}")
    lines.append("- 位置口径: **JATS 段落 id**（本包无 PDF 页码）")
    lines.append("")
    for paper in corpus["papers"]:
        sid = paper["source_id"]
        lines.append(f"## {sid}  ({paper.get('role') or 'n/a'})")
        lines.append("")
        lines.append(f"- DOI: `{paper.get('doi')}`")
        lines.append(f"- 标题: {paper.get('title')}")
        au = paper.get("authors") or []
        lines.append(f"- 作者: {', '.join(str(a) for a in au[:6])}"
                     f"{' 等' if len(au) > 6 else ''} ({len(au)} 人)")
        lines.append(f"- 年: {paper.get('year')}；许可: {paper.get('license')}")
        lines.append(f"- 文件: `{paper.get('material_file')}`；sha256: `{(paper.get('sha256') or '')[:16]}…`；"
                     f"sha 校验: {paper.get('sha_ok')}")
        lines.append(f"- 段落数: {paper['paragraph_count']}")
        lines.append("")
        lines.append("| 章节 | 段数 | 首个段落 id |")
        lines.append("|---|---|---|")
        for sec, info in paper["sections"].items():
            lines.append(f"| {sec} | {info['paragraphs']} | {', '.join(info['first_ids'])} |")
        lines.append("")
    lines.append("## 各章首末段（用于快速判断该读哪几段）")
    lines.append("")
    per = {}
    for p in rows:
        per.setdefault((p["source_id"], p["section"]), []).append(p)
    for (sid, sec), ps in per.items():
        lines.append(f"### {sid} · {sec or '(untitled)'}")
        for p in ps[:max_paras]:
            lines.append(f"- `{p['paragraph_id']}` {p['text'][:260]}")
        if len(ps) > max_paras * 2:
            lines.append(f"- …（省略 {len(ps) - max_paras * 2} 段）…")
            for p in ps[-max_paras:]:
                lines.append(f"- `{p['paragraph_id']}` {p['text'][:260]}")
        elif len(ps) > max_paras:
            for p in ps[max_paras:]:
                lines.append(f"- `{p['paragraph_id']}` {p['text'][:260]}")
        lines.append("")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
