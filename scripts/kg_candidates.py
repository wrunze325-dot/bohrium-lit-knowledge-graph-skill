#!/usr/bin/env python3
"""kg_candidates.py — 从段落索引里机械挖出**候选关系句**与**候选实体提及**。

    python3 kg_candidates.py --work /app/work

它不是知识图谱。它的作用是：
  1) 让 Agent 不用通读全文就能看到"哪里有关系、关系大概是什么类型、数字是什么"；
  2) 当模型预算耗尽时，仍能给出**有证据绑定的骨架图**（降级但诚实）；
  3) 给出跨篇对齐的原料（同一 surface 在两篇里的出现位置与上下文）。

产物：
  candidates.jsonl  一条候选句一行（带 source_id / paragraph_id / cue / numbers / negation / hedge）
  candidates.md     人读清单（按论文 × 关系族分组）
  mentions.jsonl    候选实体提及（surface / 猜测类型 / 上下文句）
  entities.json     按 (type, norm_key) 聚合的实体候选，含各篇出现次数
  cand_summary.json 统计
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K

# ---------------------------------------------------------------- 关系线索

CUES = [
    # (predicate_hint, 正则, 权重)
    ("outperforms", r"\boutperform(?:s|ed|ing)?\b|\bsuperior to\b|\bbetter than\b|"
                    r"\bexceed(?:s|ed|ing)?\b|\bimprov(?:e|es|ed|ing|ement) (?:over|upon)\b|"
                    r"\bhigher than\b|\bfavorable(?:ly)? compar", 3),
    ("underperforms", r"\bunderperform(?:s|ed)?\b|\binferior to\b|\bworse than\b|"
                      r"\blower than\b|\bpoorer\b|\bfail(?:s|ed) to (?:reach|match)\b", 3),
    ("increases", r"\bincreas(?:e|es|ed|ing)\b|\benhanc(?:e|es|ed)\b|\bup-?regulat(?:e|ed|ion)\b|"
                  r"\bboost(?:s|ed)?\b|\bpromot(?:e|es|ed)\b|\bameliorat(?:e|ed)\b|\baugment", 2),
    ("decreases", r"\bdecreas(?:e|es|ed|ing)\b|\breduc(?:e|es|ed|tion)\b|\bdown-?regulat(?:e|ed|ion)\b|"
                  r"\battenuat(?:e|ed)\b|\binhibit(?:s|ed)?\b|\bsuppress(?:es|ed)?\b|\bdiminish", 2),
    ("causes", r"\bcaus(?:e|es|ed|ing)\b|\bled to\b|\blead(?:s)? to\b|\bresult(?:s|ed)? in\b|"
               r"\bindu(?:ce|ces|ced)\b|\bdriven by\b|\battributable to\b|\bmediat(?:e|ed|es)\b", 3),
    ("correlates_with", r"\bcorrelat(?:e|es|ed|ion)\b", 2),
    ("associated_with", r"\bassociat(?:ed|ion)\b|\brelated to\b|\bco-occur", 1),
    ("supports", r"\bsupport(?:s|ed)?\b|\bconsistent with\b|\bin line with\b|\bconfirm(?:s|ed)?\b|"
                 r"\bdemonstrat(?:e|es|ed)\b|\bindicat(?:e|es|ed)\b|\bsuggest(?:s|ing)?\b", 2),
    ("contradicts", r"\bcontradict(?:s|ed)?\b|\bin contrast\b|\bconflict(?:s|ing)?\b|"
                    r"\bdiscrepan(?:t|cy|cies)\b|\bunlike\b|\bcontrary to\b|\bwhereas\b", 2),
    ("has_limitation", r"\blimitation(?:s)?\b|\blimited by\b|\bremains? (?:unclear|unknown)\b|"
                       r"\bcannot\b|\bdid not\b|\bfurther (?:studies|work) (?:are|is) (?:needed|required)\b|"
                       r"\bwe did not\b|\bfails? to\b", 2),
    ("uses_method", r"\bwe (?:used|employed|applied|performed|conducted|carried out)\b|\busing\b|"
                    r"\bby means of\b|\bassessed (?:by|using)\b|\bmeasured (?:by|using)\b|"
                    r"\bwas (?:performed|analysed|analyzed|measured)\b", 1),
    ("uses_material", r"\b(?:cultured|treated|transfect|transduc|inoculat|inject)\w*\b|"
                      r"\bantibod(?:y|ies)\b|\bplasmid\b|\bserum\b|\breagent\b", 1),
    ("evaluated_on", r"\bdataset\b|\bcohort\b|\bcorpus\b|\bbenchmark\b|\bevaluat(?:ed|ing) on\b|"
                     r"\btested on\b|\bheld-out\b|\btraining set\b|\btest set\b", 2),
    ("measures", r"\bmeasur(?:e|ed|ing)\b|\bquantif(?:y|ied|ication)\b|\bassess(?:ed|ing)\b|"
                 r"\bscore[ds]?\b|\blevels? of\b", 1),
    ("part_of", r"\bconsists? of\b|\bcomposed of\b|\bsubset of\b|\bpart of\b|\bcompris(?:e|es|ed)\b", 1),
    ("instance_of", r"\bis a (?:type|kind|form) of\b|\bbelongs to\b|\bclassif(?:y|ied) as\b", 1),
]

CUES = [(p, re.compile(rx, re.I), w) for p, rx, w in CUES]

# ---------------------------------------------------------------- 实体提及模式

PATTERNS = [
    ("metric", re.compile(
        r"\b(?:accuracy|precision|recall|F1(?:[- ]score)?|AUC|AUROC|AUPRC|sensitivity|specificity|"
        r"IC50|EC50|IC90|p[- ]?value|fold[- ]change|hazard ratio|odds ratio|"
        r"confidence interval|viability|survival rate|expression level|half[- ]life|MAE|RMSE|BLEU|"
        r"ROUGE|mAP|IoU|Dice|MSE|AUC-ROC|detection rate|yield|titer|titre|kDa|latency|throughput)\b",
        re.I)),
    # 基因/蛋白/细胞因子/通路分子（含希腊字母写法）
    ("material", re.compile(
        r"\b(?:NLRP\d*|ASC|Caspase-?\d|IL-?1[βα]?|IL-?18|IL-?6|IL-?4|IL-?10|IL-?33|"
        r"TNF-?[αβ]?|TGF-?β|IFN-?[αβγ]|VEGF|MMP-?\d+|CD\d+|TLR\d?|MyD88|NF-?[κk]B|"
        r"PI3K|AKT\d?|mTOR|MAPK|ERK\d?|JNK|p38|STAT\d?|GSDMD|GAPDH|β-actin|Keap1|Nrf2|"
        r"TP53|BRCA\d?|EGFR|HER2|PD-?L1|COX-?2|iNOS|IGF-?1|HIF-1α)\b")),
    # 细胞系 / 原代细胞
    ("material", re.compile(
        r"\b(?:BMDMs?|BMDCs?|HNEpCs?|PBMCs?|THP-?1|RAW ?264\.7|HeLa|HEK-?293T?|MCF-?7|"
        r"A549|HepG2|Jurkat|U2OS|K562|NIH-?3T3|CHO|SH-?SY5Y|Caco-?2|HCT116)\b")),
    # 小分子/药物名（常见词尾）
    ("material", re.compile(
        r"\b[A-Z][a-z]{3,}(?:ib|ine|one|ol|mycin|flavone|azole|nib|mab|tinib|stat|pril|"
        r"sartan|cillin|cycline|prazole|olol|dipine)\b(?:\s+[A-Z])?")),
    # 通路 / 信号轴
    ("task", re.compile(
        r"\b(?:PI3K|AKT|NF-?[κk]B|MAPK|NLRP3)[-–/]?[A-Za-z0-9\-–/]{0,18}\s+(?:signaling|signalling|pathway|axis)\b")),
    ("method", re.compile(
        r"\b(?:CRISPR[-/ ]?Cas9|CRISPRi|shRNA|siRNA|sgRNA|guide RNA|qPCR|RT-?qPCR|RT-?PCR|PCR|"
        r"Western blot(?:ting)?|immunoblot(?:ting)?|ELISA|flow cytometry|immunofluorescence|"
        r"immunohistochemistry|IHC|RNA-?seq|scRNA-?seq|ChIP-?seq|ATAC-?seq|WGS|WES|"
        r"mass spectrometry|LC-?MS(?:/MS)?|HPLC|NMR|microscopy|confocal microscopy|transfection|"
        r"electroporation|transduction|knockout|knockdown|knock-?in|overexpression|"
        r"immunoprecipitation|co-?IP|gel electrophoresis|molecular docking|CCK-?8|MTT|"
        r"hematoxylin|cresyl violet|"
        r"deep learning|machine learning|random forest|SVM|neural network|transformer|BERT|"
        r"regression model|Cox regression|one-way ANOVA|two-way ANOVA|ANOVA|t-?test|Mann-?Whitney)\b",
        re.I)),
    ("dataset", re.compile(
        r"\b(?:ImageNet|CIFAR-?10|CIFAR-?100|MNIST|COCO|GLUE|SQuAD|TCGA|GTEx|UK Biobank|"
        r"ClinVar|dbGaP|GEO|ArrayExpress|PubMed|SciTLDR|CTD|PDB|UniProt)\b|"
        r"\b[A-Z][A-Za-z0-9_-]{2,}\s+(?:dataset|cohort|corpus|database|biobank)\b")),
    ("organism", re.compile(
        r"\b(?:Homo sapiens|Mus musculus|Rattus norvegicus|Drosophila melanogaster|"
        r"Caenorhabditis elegans|Saccharomyces cerevisiae|Escherichia coli|Danio rerio|"
        r"Arabidopsis thaliana)\b|\b[A-Z][a-z]{2,}\s+[a-z]{3,}\b(?=\s+(?:cells|strains|mice))")),
    ("material", re.compile(
        r"\b(?:antibod(?:y|ies)|plasmid|vector|lentivir(?:us|al)|AAV|serum|FBS|DMEM|RPMI|"
        r"medium|lysate|reagent|primer|probe)\b", re.I)),
    ("condition", re.compile(
        r"\b\d+(?:\.\d+)?\s*(?:%|mg/kg|mg/mL|µg/mL|ug/mL|µM|uM|mM|nM|pM|M|h|hr|hours?|min|minutes?|s\b|"
        r"days?|weeks?|months?|°C|degC|Gy|rpm|fold|×|x)\b")),
]


ABBREV = {"e.g", "i.e", "et al", "fig", "figs", "vs", "approx", "ca", "cf", "ref", "refs",
          "no", "nos", "dr", "prof", "inc", "ltd", "etc", "resp", "suppl", "sec", "tab", "eq"}
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\"'“‘])")


def split_sentences(text: str):
    raw = _SENT_SPLIT.split(text or "")
    out = []
    for piece in raw:
        piece = piece.strip()
        if not piece:
            continue
        if out and out[-1].rstrip(".").lower().split()[-1:] and \
           out[-1].rstrip(".").lower().split()[-1] in ABBREV:
            out[-1] = out[-1] + " " + piece   # 撤回错误切分（et al. / Fig. 等）
        else:
            out.append(piece)
    return out


def cue_of(sentence: str):
    hits = []
    for pred, rx, weight in CUES:
        if rx.search(sentence):
            hits.append((pred, weight))
    if not hits:
        return None, []
    hits.sort(key=lambda x: -x[1])
    return hits[0][0], [h[0] for h in hits]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-sent-chars", type=int, default=600,
                    help="超过此长度的句子不进候选（多半是解析粘连）")
    ap.add_argument("--min-sent-chars", type=int, default=25)
    args = ap.parse_args()

    work = args.work
    paras = K.read_jsonl(os.path.join(work, "paragraphs.jsonl"))
    if not paras:
        print(json.dumps({"ok": False, "reason": "no paragraphs; run kg_parse.py first"},
                         ensure_ascii=False))
        return 2

    cands, mentions = [], []
    ent_index = {}
    per_paper = {}
    seq = 0
    mseq = 0

    for para in paras:
        sid = para["source_id"]
        pid = para["paragraph_id"]
        per_paper.setdefault(sid, {"paragraphs": 0, "sentences": 0, "candidates": 0, "mentions": 0})
        per_paper[sid]["paragraphs"] += 1
        sents = split_sentences(para.get("text", ""))
        per_paper[sid]["sentences"] += len(sents)
        for sent in sents:
            if not (args.min_sent_chars <= len(sent) <= args.max_sent_chars):
                continue
            nums = K.numbers(sent)
            negs = K.negations(sent)
            heds = K.hedges(sent)
            pred, all_preds = cue_of(sent)
            if pred is None and not nums:
                continue
            # 该句里出现的实体提及（供 Agent 直接选用）
            local_ents = []
            for etype, rx in PATTERNS:
                for m in rx.finditer(sent):
                    surface = m.group(0).strip()
                    if len(surface) < 2:
                        continue
                    local_ents.append((etype, surface, m.start()))
                    mseq += 1
                    mentions.append({
                        "mention_id": f"M{mseq:05d}", "surface": surface, "type_guess": etype,
                        "source_id": sid, "paragraph_id": pid, "section": para.get("section"),
                        "offset": m.start(), "sentence": sent[:400],
                    })
                    per_paper[sid]["mentions"] += 1
                    key = (etype, K.norm_key(surface))
                    slot = ent_index.setdefault(key, {
                        "type": etype, "norm_key": K.norm_key(surface), "surface": surface,
                        "surfaces": {}, "papers": {}, "mentions": 0})
                    slot["surfaces"][surface] = slot["surfaces"].get(surface, 0) + 1
                    slot["papers"][sid] = slot["papers"].get(sid, 0) + 1
                    slot["mentions"] += 1
            seq += 1
            cands.append({
                "cand_id": f"CAND{seq:04d}",
                "source_id": sid,
                "paragraph_id": pid,
                "section": para.get("section"),
                "sentence": sent,
                "predicate_hint": pred,
                "predicate_hints": all_preds,
                "numbers": nums,
                "negations": negs,
                "hedges": heds,
                "entities": [{"type": t, "surface": s} for t, s, _ in local_ents][:12],
                "has_number": bool(nums),
            })
            per_paper[sid]["candidates"] += 1

    # 聚合实体候选：默认只留出现 ≥1 次的全部，按 (type, 跨篇数, 次数) 降序
    entities = []
    for (etype, nk), slot in ent_index.items():
        entities.append({
            "type": etype, "norm_key": nk,
            "canonical_surface": max(slot["surfaces"], key=slot["surfaces"].get),
            "variants": slot["surfaces"],
            "papers": slot["papers"],
            "cross_paper": len(slot["papers"]) > 1,
            "mentions": slot["mentions"],
        })
    entities.sort(key=lambda e: (-len(e["papers"]), -e["mentions"], e["type"], e["norm_key"]))

    cross = [e for e in entities if e["cross_paper"]]

    K.write_jsonl(os.path.join(work, "candidates.jsonl"), cands)
    K.write_jsonl(os.path.join(work, "mentions.jsonl"), mentions)
    K.write_json(os.path.join(work, "entities.json"),
                 {"schema": "litkg/entities/v1", "count": len(entities),
                  "cross_paper_count": len(cross), "entities": entities})
    K.write_text(os.path.join(work, "candidates.md"), _md(cands, cross, per_paper))

    summary = {
        "ok": True,
        "paragraphs": len(paras),
        "sentences": sum(v["sentences"] for v in per_paper.values()),
        "candidates": len(cands),
        "mentions": len(mentions),
        "entities": len(entities),
        "cross_paper_entities": len(cross),
        "per_paper": per_paper,
        "hint_histogram": _hist(cands),
    }
    K.write_json(os.path.join(work, "cand_summary.json"), summary)
    print(json.dumps({k: summary[k] for k in
                      ("ok", "candidates", "mentions", "entities", "cross_paper_entities")},
                     ensure_ascii=False))
    return 0


def _hist(cands):
    out = {}
    for c in cands:
        key = c["predicate_hint"] or "(none)"
        out[key] = out.get(key, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _md(cands, cross, per_paper):
    L = ["# 候选关系句与实体（kg_candidates 生成；**这是原料，不是图谱**）", ""]
    L.append("用法：从下面挑句子 → 决定 subject/predicate/object → 把 `sentence` 中**连续的一段**"
             "原文抄进 evidence.quote（必须能在 `paragraphs.jsonl` 里逐字命中）。")
    L.append("")
    L.append("## 规模")
    L.append("")
    L.append("| 论文 | 段数 | 句数 | 候选句 | 提及 |")
    L.append("|---|---|---|---|---|")
    for sid, v in per_paper.items():
        L.append(f"| {sid} | {v['paragraphs']} | {v['sentences']} | {v['candidates']} | {v['mentions']} |")
    L.append("")
    L.append(f"## 跨篇同形实体候选（{len(cross)} 个）")
    L.append("")
    L.append("> 同形 ≠ 同一对象。这些**只是候选**，必须走 `kg_align.py` 的合并/不合并判断。")
    L.append("")
    L.append("| type | 规范写法 | 变体 | 出现于 | 次数 |")
    L.append("|---|---|---|---|---|")
    for e in cross[:120]:
        L.append(f"| {e['type']} | {e['canonical_surface']} | {', '.join(e['variants'])} | "
                 f"{', '.join(e['papers'])} | {e['mentions']} |")
    L.append("")
    L.append("## 候选句（按关系族分组）")
    L.append("")
    by_pred = {}
    for c in cands:
        by_pred.setdefault(c["predicate_hint"] or "(无数值/无线索)", []).append(c)
    for pred, items in sorted(by_pred.items(), key=lambda kv: -len(kv[1])):
        L.append(f"### {pred} — {len(items)} 句")
        L.append("")
        for c in items[:40]:
            flags = []
            if c["numbers"]:
                flags.append("num:" + ",".join(c["numbers"][:4]))
            if c["negations"]:
                flags.append("NEG:" + ",".join(c["negations"][:3]))
            if c["hedges"]:
                flags.append("hedge:" + ",".join(c["hedges"][:3]))
            L.append(f"- `{c['cand_id']}` **{c['source_id']}** `{c['paragraph_id']}` "
                     f"[{c['section']}] {' '.join(f'({f})' for f in flags)}")
            L.append(f"  - {c['sentence']}")
        if len(items) > 40:
            L.append(f"- …（另有 {len(items) - 40} 句，见 candidates.jsonl）")
        L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(main())
