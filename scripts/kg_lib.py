#!/usr/bin/env python3
"""kg_lib.py — 文献知识图谱 Skill 的共享内核。

只做四件事，别的一律不放这里：
  1) 受控词表（实体类型 / 关系 / 极性 / 情态 / 状态）与合法方向；
  2) 文本与证据的机械工具（空白归一、连续子串判定、数字/否定/情态探测）；
  3) 路径、JSON、sha256、稳定序列化；
  4) 节点/边 id 的**确定性**分配。

所有脚本都 `import kg_lib`，词表变更只改这里 + resources/*.json（两处必须一致）。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import unicodedata

VERSION = "1.0.0"
SKILL_NAME = "lit-knowledge-graph"

SCHEMA_IN = "litkg/input/v1"
SCHEMA_GRAPH = "litkg/graph/v1"
SCHEMA_QUERIES = "litkg/queries/v1"
SCHEMA_RESULT = "litkg/result/v1"

# ---------------------------------------------------------------- 词表

# id -> (中文名, 是否默认必抽, 说明)
ENTITY_TYPES = {
    "researcher": ("研究者", True, "作者、通讯作者、被引研究者；区分作者自述与他人转述"),
    "material":   ("材料",   True, "试剂、细胞系、菌株、样品、物理材料"),
    "method":     ("方法",   True, "实验/计算方法、算法、流程"),
    "task":       ("任务",   True, "研究问题、任务、目标"),
    "metric":     ("指标",   True, "指标名与单位（准确率、IC50、p 值、fold change…）"),
    "conclusion": ("结论",   True, "作者主张、机制解释、推断"),
    "dataset":    ("数据集", False, "具名数据集/队列/语料"),
    "finding":    ("结果",   False, "带方向或数值的具体发现"),
    "limitation": ("局限",   False, "作者承认或证据支持的局限"),
    "model":      ("模型",   False, "计算/统计模型，与 method 区分"),
    "organism":   ("物种",   False, "物种、品系（拉丁名）"),
    "condition":  ("条件",   False, "剂量、时长、温度、培养基等实验条件"),
}

REQUIRED_TYPES = [k for k, v in ENTITY_TYPES.items() if v[1]]

# predicate -> dict(zh, subj, obj)；subj/obj 为 None 表示不限
# 方向恒为 subject -> object；反向叙述必须换 subject/object 或换谓词。
RELATIONS = {
    "uses_method":     {"zh": "使用",   "subj": None, "obj": ["method"]},
    "uses_material":   {"zh": "使用材料", "subj": None, "obj": ["material", "organism"]},
    "evaluated_on":    {"zh": "在…上评测", "subj": ["method", "model"], "obj": ["dataset", "task"]},
    "measures":        {"zh": "测量",   "subj": None, "obj": ["metric"]},
    "reports_value":   {"zh": "报告数值", "subj": ["finding", "conclusion"], "obj": ["metric"]},
    "outperforms":     {"zh": "优于",   "subj": ["method", "model"], "obj": ["method", "model"]},
    "underperforms":   {"zh": "劣于",   "subj": ["method", "model"], "obj": ["method", "model"]},
    "supports":        {"zh": "支持",   "subj": ["finding", "conclusion"], "obj": ["conclusion"]},
    "contradicts":     {"zh": "矛盾",   "subj": ["finding", "conclusion"], "obj": ["finding", "conclusion"]},
    "has_limitation":  {"zh": "有局限", "subj": ["method", "conclusion", "task"], "obj": ["limitation"]},
    "causes":          {"zh": "导致",   "subj": ["condition", "material", "method"], "obj": ["finding", "conclusion"]},
    "correlates_with": {"zh": "相关",   "subj": None, "obj": None},
    "associated_with": {"zh": "关联",   "subj": None, "obj": None},
    "increases":       {"zh": "提高",   "subj": ["condition", "method"], "obj": ["metric", "finding"]},
    "decreases":       {"zh": "降低",   "subj": ["condition", "method"], "obj": ["metric", "finding"]},
    "part_of":         {"zh": "属于",   "subj": None, "obj": None},
    "instance_of":     {"zh": "实例",   "subj": None, "obj": None},
    "same_as":         {"zh": "同一",   "subj": None, "obj": None},
}

POLARITY = ("affirm", "negate", "unknown")
MODALITY = ("asserted", "hedged", "hypothesis")
NODE_STATUS = ("asserted", "uncertain", "conflicted")
EDGE_STATUS = NODE_STATUS
NODE_LEVEL = ("type", "instance")
ALIGN_ACTION = ("merge", "keep_separate")
ALIGN_BASIS = (
    "exact_string", "case_only", "abbreviation", "hyphenation", "plural",
    "synonym", "same_definition", "same_identifier", "greek_variant",
    "different_referent", "different_level", "different_condition",
    "different_dataset", "different_organism", "different_strain",
    "ambiguous_surface", "insufficient_evidence",
)
RESULT_STATUS = ("success", "partial", "failed")
CONF_LEVEL = ("high", "medium", "low")
CONF_BASIS = ("direct_quote", "multi_mention", "single_mention", "inference", "cross_paper_alignment")
SUPPORT = ("direct", "indirect", "contextual")
STRENGTH = ("direct", "indirect")
QUERY_KIND = ("template", "path", "keyword", "aggregate")

# 普通边（跨篇禁止）：一条边的证据只能来自同一篇论文。
CROSS_PAPER_PREDICATES = ("same_as", "contradicts")

# ---------------------------------------------------------------- 文本工具

_WS = re.compile(r"\s+")


def norm_space(text: str) -> str:
    """把一切空白（含全角空格、换行、制表）压成单空格并 strip。

    仅此一种归一，不做大小写、不做同义替换 —— 证据匹配必须可解释。
    """
    if text is None:
        return ""
    text = text.replace("\u00a0", " ").replace("\u2007", " ").replace("\u202f", " ")
    text = text.replace("\xad", "")  # soft hyphen
    text = unicodedata.normalize("NFKC", text) if _looks_mojibake(text) else text
    return _WS.sub(" ", text).strip()


_MOJIBAKE = re.compile("[\uff21-\uff3a\uff41-\uff5a\uff10-\uff19\uff66-\uff9f]")


def _looks_mojibake(text: str) -> bool:
    """只在出现**全角拉丁字母/数字/半角片假名**时才做 NFKC。

    关键：全角中文标点（，。：；？！）与全角括号**不**触发归一——否则中文正文会被
    改写成半角标点，'逐字连续子串'的前提就没了。
    """
    return bool(_MOJIBAKE.search(text[:400]))


def find_in_text(quote: str, text: str):
    """返回 (ok, detail)。quote 必须是 text 的连续子串（空白归一后）。"""
    q = norm_space(quote)
    t = norm_space(text)
    if not q:
        return False, "empty_quote"
    idx = t.find(q)
    if idx >= 0:
        return True, {"offset": idx, "text_len": len(t), "quote_len": len(q)}
    # 诊断：最长公共前缀，帮定位是改写还是截断
    lo = 0
    for a, b in zip(q, t):
        if a != b:
            break
        lo += 1
    return False, {"longest_common_prefix": lo, "quote_head": q[:60], "text_head": t[:60]}


_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_NEG = re.compile(
    r"\b(?:not|no|none|never|without|neither|nor|cannot|can't|didn't|doesn't|"
    r"failed to|absence of|free of|lack(?:s|ed)?|unable)\b", re.I)
_HEDGE = re.compile(
    r"\b(?:may|might|could|suggest(?:s|ed|ing)?|appear(?:s|ed)?|seem(?:s|ed)?|"
    r"likely|possibly|probably|potentially|putative|presumably|we hypothesi[sz]e|"
    r"is thought to|is believed to|tends? to)\b", re.I)
_HYPOTHESIS = re.compile(r"\b(?:we hypothesi[sz]e|hypothesi[sz]ed|we speculate|speculat(?:e|ed|ion))\b", re.I)


def numbers(text: str):
    """抽取数字 token（保序去重）。用于数字保真核验。"""
    out, seen = [], set()
    for m in _NUM.finditer(text or ""):
        tok = m.group(0).rstrip(".,")
        if tok and tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def negations(text: str):
    return sorted({m.group(0).lower() for m in _NEG.finditer(text or "")})


def hedges(text: str):
    return sorted({m.group(0).lower() for m in _HEDGE.finditer(text or "")})


def has_hypothesis(text: str) -> bool:
    return bool(_HYPOTHESIS.search(text or ""))


_KEEP = re.compile(r"[a-z0-9]+")


def norm_key(name: str) -> str:
    """归一键：NFKC → 小写 → 只留 [a-z0-9] → 压缩。

    刻意**不**做同义/缩写替换：那是 kg_align.py 的判断，必须留证据。
    """
    s = unicodedata.normalize("NFKC", name or "").lower()
    s = s.replace("α", "alpha").replace("β", "beta").replace("γ", "gamma")
    s = s.replace("δ", "delta").replace("κ", "kappa").replace("μ", "micro")
    parts = _KEEP.findall(s)
    return "-".join(parts) if parts else (s.strip() or "unnamed")


def acronym_of(name: str):
    """生成可能的缩写形态，供 kg_align 提候选（不做判定）。"""
    words = [w for w in re.split(r"[\s\-_/]+", (name or "").strip()) if w]
    if len(words) < 2:
        return []
    caps = "".join(w[0] for w in words if w[:1].isalnum()).upper()
    return [caps] if len(caps) >= 2 else []


# ---------------------------------------------------------------- IO

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except Exception:
        return default


def write_json(path: str, obj, indent: int = 1) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def read_jsonl(path: str):
    out = []
    try:
        with open(path, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return out


def write_jsonl(path: str, rows) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=False) + "\n")
    return path


def write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


# ---------------------------------------------------------------- 确定性 id

def assign_node_ids(nodes):
    """按 (type, norm_key) 排序后编号 N001…，保证同输入同输出。"""
    order = sorted(
        range(len(nodes)),
        key=lambda i: (str(nodes[i].get("type", "")), str(nodes[i].get("norm_key",
                        norm_key(str(nodes[i].get("name", ""))))), str(nodes[i].get("name", ""))),
    )
    for seq, i in enumerate(order, 1):
        nodes[i]["node_id"] = f"N{seq:03d}"
    return nodes


def assign_edge_ids(edges):
    """按 (subject_id, predicate, object_id) 排序后编号 E001…。"""
    order = sorted(
        range(len(edges)),
        key=lambda i: (str(edges[i].get("subject_id", "")),
                       str(edges[i].get("predicate", "")),
                       str(edges[i].get("object_id", ""))),
    )
    for seq, i in enumerate(order, 1):
        edges[i]["edge_id"] = f"E{seq:03d}"
    return edges


def assign_decision_ids(decisions):
    order = sorted(
        range(len(decisions)),
        key=lambda i: (str(decisions[i].get("action", "")),
                       str((decisions[i].get("left") or {}).get("name", "")),
                       str((decisions[i].get("right") or {}).get("name", ""))),
    )
    for seq, i in enumerate(order, 1):
        decisions[i]["decision_id"] = f"A{seq:03d}"
    return decisions


def assign_query_ids(queries):
    for seq, q in enumerate(queries, 1):
        q.setdefault("query_id", f"Q{seq}")
    return queries


# ---------------------------------------------------------------- 结构校验小工具

def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def pick(d: dict, *keys, default=None):
    """按候选键名取第一个非 None 值（容错输入用）。"""
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None and d[k] != "":
            return d[k]
    return default


def relation_allowed(predicate: str, subj_type: str, obj_type: str):
    """返回 (ok, reason)。"""
    spec = RELATIONS.get(predicate)
    if not spec:
        return False, f"unknown_predicate:{predicate}"
    if spec["subj"] and subj_type not in spec["subj"]:
        return False, f"subject_type_not_allowed:{subj_type}"
    if spec["obj"] and obj_type not in spec["obj"]:
        return False, f"object_type_not_allowed:{obj_type}"
    return True, "ok"


def die(msg: str, code: int = 2):
    raise SystemExit(f"[{SKILL_NAME}] {msg}")


def banner(title: str) -> str:
    return f"{'=' * 6} {title} {'=' * 6}"
