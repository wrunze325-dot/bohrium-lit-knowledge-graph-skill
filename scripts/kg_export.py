#!/usr/bin/env python3
"""kg_export.py — 把工作区的 graph.json / queries.json 导出成可交付的表格、图文件与人读件。

    python3 kg_export.py --work /app/work --out /app/output [--case /input/case.json]

产物（全部落在 --out，UTF-8，LF 换行）：
  nodes.csv / edges.csv / evidence.csv   可解析表格（csv 模块负责引号转义，不手拼）
  graph.graphml                          手写 GraphML 3.1，无第三方依赖
  graph.dot                              Graphviz digraph
  queries.md                             人读版查询与结果
  evidence.jsonl                         与 evidence.csv 同源的逐行证据流（程序消费方便）
  artifacts_manifest.json                产物清单（相对路径 + bytes + sha256）
  外加从 --work 原样复制过来的 graph.json / queries.json（存在才复制）

退出码：0 = 成功（queries.json 缺失也算成功）；2 = graph.json 缺失/不可解析（此时不写任何产物）、
        或产物写完后自校验不通过。

设计口径（与 kg_parse.py 保持一致）：
  1) 只读输入：一切内容来自 graph.json / queries.json / case.json；缺字段就留空，不补写、不猜。
  2) 表格用 csv 模块写；多值用 `|` 连接；qualifiers 用紧凑 JSON；confidence 取 level。
  3) 写完立刻回读自校验（DictReader 重读行数、ElementTree 解析 GraphML 并计数、
     manifest 的 bytes/sha256 复核），结果放进 stdout 唯一一行 JSON 摘要；校验不过就返回 2。
  4) 节点/边 id 缺失或重复时给确定性兜底（N###/E### 与 `-2` 后缀），保证 GraphML 里 id 唯一，
     节点/边数量仍与 graph.json 完全一致。
  5) 节点 mention、边 evidence、query evidence 全部摊平成 evidence.csv 的一行一条证据。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_lib as K

GRAPHML_NS = "http://graphml.graphdrawing.org/xmlns"

NODES_HEADER = ("node_id", "type", "name", "norm_key", "level", "papers", "status",
                "mention_count", "aliases", "first_source_id", "first_paragraph_id")
EDGES_HEADER = ("edge_id", "subject_id", "predicate", "object_id", "polarity", "modality",
                "subject_name", "object_name", "source_ids", "paragraph_ids", "status",
                "confidence", "qualifiers")
EVIDENCE_HEADER = ("owner_kind", "owner_id", "evidence_index", "source_id", "paragraph_id",
                   "quote", "support", "strength", "covers")

# graphml 属性：顺序即 key 编号（type 必须是 d0、predicate 必须是第一条 edge 属性）
NODE_ATTRS = ("type", "name", "norm_key", "level", "papers", "status", "mention_count")
EDGE_ATTRS = ("predicate", "polarity", "modality", "subject_name", "object_name", "status",
              "confidence", "source_ids", "paragraph_ids", "qualifiers")


# ---------------------------------------------------------------- 值归一

def _raw(value) -> str:
    """任意值 -> 单行字符串（None -> ""，bool -> true/false）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _text(value) -> str:
    """任意值 -> 空白归一后的文本（复用 kg_lib.norm_space）。"""
    return K.norm_space(_raw(value))


def _compact(value) -> str:
    """紧凑 JSON（不转义中文），失败时降级为字符串字面量。"""
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return json.dumps(_raw(value), ensure_ascii=False)


def _join(values, sep="|") -> str:
    """列表 -> 去重保序后用 sep 连接的串（空值丢弃）。"""
    out, seen = [], set()
    for value in K.as_list(values):
        text = _text(value)
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return sep.join(out)


def _md_cell(value, limit: int = 0) -> str:
    """Markdown 表格单元格：转义竖线，可选截断。"""
    text = _text(value).replace("|", "\\|")
    if limit and len(text) > limit:
        text = text[:max(1, limit - 1)] + "…"
    return text


def _dot_escape(value) -> str:
    """DOT 字符串转义：反斜杠 -> \\\\，引号 -> \\"，换行 -> \\n。"""
    text = _raw(value)
    text = text.replace("\\", "\\\\")
    text = text.replace('"', '\\"')
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", "\\n")
    return text


_XML_ENTITIES = {'"': "&quot;", "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"}


def _xml_attr(value) -> str:
    return _xml_escape(_raw(value), _XML_ENTITIES)


def _xml_text(value) -> str:
    return _xml_escape(_raw(value))


def _xml_id(value) -> str:
    """node/edge 的图形 id：空白归一，空值给占位（唯一性在外层保证）。"""
    return _text(value)


# ---------------------------------------------------------------- 结构上下文

def _collect_ids(items, key: str, prefix: str):
    """确定性地给每条记录一个图形 id：优先用原 id，缺失按 prefix+序号，重复加 -2/-3 后缀。"""
    used, ids = set(), []
    for index, item in enumerate(items, 1):
        raw = _xml_id(item.get(key)) if isinstance(item, dict) else ""
        base = raw or f"{prefix}{index:03d}"
        candidate, suffix = base, 2
        while candidate in used:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used.add(candidate)
        ids.append(candidate)
    return ids


def _id_map(items, ids, key: str):
    """graph.json 里的原始 id -> 实际写进图文件的 id（重复时首次出现者优先）。"""
    mapping = {}
    for item, ident in zip(items, ids):
        raw = _xml_id(item.get(key)) if isinstance(item, dict) else ""
        if raw and raw not in mapping:
            mapping[raw] = ident
    return mapping


def _build_context(nodes, edges):
    node_ids = _collect_ids(nodes, "node_id", "N")
    edge_ids = _collect_ids(edges, "edge_id", "E")
    return {
        "nodes": nodes,
        "edges": edges,
        "node_ids": node_ids,
        "edge_ids": edge_ids,
        "node_ids_of_raw": _id_map(nodes, node_ids, "node_id"),
        "edge_ids_of_raw": _id_map(edges, edge_ids, "edge_id"),
        "node_by_xml": {ident: node for ident, node in zip(node_ids, nodes)},
        "node_name": {ident: _text(node.get("name")) for ident, node in zip(node_ids, nodes)},
    }


# ---------------------------------------------------------------- 记录读取（容错）

def _mentions(node) -> list:
    return K.as_list(node.get("mentions"))


def _alias_surfaces(node) -> str:
    surfaces = []
    for alias in K.as_list(node.get("aliases")):
        if isinstance(alias, dict):
            surface = _text(K.pick(alias, "surface", "alias", "name", "text", default=""))
        else:
            surface = _text(alias)
        if surface and surface not in surfaces:
            surfaces.append(surface)
    return "|".join(surfaces)


def _first_mention(node):
    """首个带 source/paragraph 的 mention；没有就退到首个 alias；再没有留空。"""
    for item in _mentions(node):
        if isinstance(item, dict):
            source_id = _text(item.get("source_id"))
            paragraph_id = _text(item.get("paragraph_id"))
            if source_id or paragraph_id:
                return source_id, paragraph_id
    for item in K.as_list(node.get("aliases")):
        if isinstance(item, dict):
            source_id = _text(item.get("source_id"))
            paragraph_id = _text(item.get("paragraph_id"))
            if source_id or paragraph_id:
                return source_id, paragraph_id
    return "", ""


def _as_evidence(item) -> dict:
    """一条证据 -> dict（字符串按 quote 处理，其它类型给空 dict）。"""
    if isinstance(item, dict):
        return item
    if isinstance(item, str):
        return {"quote": item}
    return {}


def _edge_evidence(edge) -> list:
    return K.as_list(edge.get("evidence"))


def _edge_sources(edge) -> str:
    return _join([_as_evidence(item).get("source_id") for item in _edge_evidence(edge)])


def _edge_paragraphs(edge) -> str:
    return _join([_as_evidence(item).get("paragraph_id") for item in _edge_evidence(edge)])


def _confidence_level(value) -> str:
    """graph.json 的 confidence 是 {level,basis,reason}；CSV/GraphML 里取 level。"""
    if isinstance(value, dict):
        return _text(K.pick(value, "level", "strength", "basis", default=""))
    return _text(value)


def _qualifier_text(edge) -> str:
    qualifiers = edge.get("qualifiers")
    if qualifiers in (None, {}, "", []):
        return "{}"
    return _compact(qualifiers)


# ---------------------------------------------------------------- 行构造

def _node_row(node, node_id) -> dict:
    first_source, first_paragraph = _first_mention(node)
    return {
        "node_id": node_id,
        "type": _text(node.get("type")),
        "name": _text(node.get("name")),
        "norm_key": _text(node.get("norm_key")),
        "level": _text(node.get("level")),
        "papers": _join(node.get("papers")),
        "status": _text(node.get("status")),
        "mention_count": len(_mentions(node)),
        "aliases": _alias_surfaces(node),
        "first_source_id": first_source,
        "first_paragraph_id": first_paragraph,
    }


def _edge_row(edge, edge_id, ctx) -> dict:
    subject_raw = _text(edge.get("subject_id"))
    object_raw = _text(edge.get("object_id"))
    subject_id = ctx["node_ids_of_raw"].get(subject_raw, subject_raw)
    object_id = ctx["node_ids_of_raw"].get(object_raw, object_raw)
    return {
        "edge_id": edge_id,
        "subject_id": subject_id,
        "predicate": _text(edge.get("predicate")),
        "object_id": object_id,
        "polarity": _text(edge.get("polarity")),
        "modality": _text(edge.get("modality")),
        "subject_name": ctx["node_name"].get(subject_id, ""),
        "object_name": ctx["node_name"].get(object_id, ""),
        "source_ids": _edge_sources(edge),
        "paragraph_ids": _edge_paragraphs(edge),
        "status": _text(edge.get("status")),
        "confidence": _confidence_level(edge.get("confidence")),
        "qualifiers": _qualifier_text(edge),
    }


def _evidence_rows(nodes, edges, queries, ctx) -> list:
    """node mentions + edge evidence + query evidence 各一行；index 从 1 开始按所有者编号。"""
    rows = []

    def push(owner_kind, owner_id, index, item, default_support):
        data = _as_evidence(item)
        rows.append({
            "owner_kind": owner_kind,
            "owner_id": owner_id,
            "evidence_index": index,
            "source_id": _text(data.get("source_id")),
            "paragraph_id": _text(data.get("paragraph_id")),
            "quote": _text(data.get("quote")),
            "support": _text(data.get("support")) or default_support,
            "strength": _text(data.get("strength")),
            "covers": _join(data.get("covers")),
        })

    for node, node_id in zip(nodes, ctx["node_ids"]):
        for index, item in enumerate(_mentions(node), 1):
            push("node", node_id, index, item, "direct")
    for edge, edge_id in zip(edges, ctx["edge_ids"]):
        for index, item in enumerate(_edge_evidence(edge), 1):
            push("edge", edge_id, index, item, "")
    for ordinal, query in enumerate(queries, 1):
        query_id = _text(query.get("query_id")) or f"Q{ordinal}"
        for index, item in enumerate(K.as_list(query.get("evidence")), 1):
            push("query", query_id, index, item, "direct")
    return rows


# ---------------------------------------------------------------- 产物写出

def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n",
                                extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def _write_graphml(path, ctx):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<graphml xmlns="{GRAPHML_NS}">']
    node_key = {attr: f"d{pos}" for pos, attr in enumerate(NODE_ATTRS)}
    offset = len(NODE_ATTRS)
    edge_key = {attr: f"d{offset + pos}" for pos, attr in enumerate(EDGE_ATTRS)}
    for attr, key in node_key.items():
        lines.append(f'  <key id="{key}" for="node" attr.name="{attr}" attr.type="string"/>')
    for attr, key in edge_key.items():
        lines.append(f'  <key id="{key}" for="edge" attr.name="{attr}" attr.type="string"/>')
    lines.append('  <graph edgedefault="directed">')

    for node, node_id in zip(ctx["nodes"], ctx["node_ids"]):
        values = {
            "type": _text(node.get("type")),
            "name": _text(node.get("name")),
            "norm_key": _text(node.get("norm_key")),
            "level": _text(node.get("level")),
            "papers": _join(node.get("papers")),
            "status": _text(node.get("status")),
            "mention_count": str(len(_mentions(node))),
        }
        lines.append(f'    <node id="{_xml_attr(node_id)}">')
        for attr in NODE_ATTRS:
            lines.append(f'      <data key="{node_key[attr]}">{_xml_text(values[attr])}</data>')
        lines.append('    </node>')

    for edge, edge_id in zip(ctx["edges"], ctx["edge_ids"]):
        subject_raw = _text(edge.get("subject_id"))
        object_raw = _text(edge.get("object_id"))
        subject = ctx["node_ids_of_raw"].get(subject_raw, subject_raw)
        target = ctx["node_ids_of_raw"].get(object_raw, object_raw)
        values = {
            "predicate": _text(edge.get("predicate")),
            "polarity": _text(edge.get("polarity")),
            "modality": _text(edge.get("modality")),
            "subject_name": ctx["node_name"].get(subject, ""),
            "object_name": ctx["node_name"].get(target, ""),
            "status": _text(edge.get("status")),
            "confidence": _confidence_level(edge.get("confidence")),
            "source_ids": _edge_sources(edge),
            "paragraph_ids": _edge_paragraphs(edge),
            "qualifiers": _qualifier_text(edge),
        }
        lines.append(f'    <edge id="{_xml_attr(edge_id)}" '
                     f'source="{_xml_attr(subject)}" target="{_xml_attr(target)}">')
        for attr in EDGE_ATTRS:
            lines.append(f'      <data key="{edge_key[attr]}">{_xml_text(values[attr])}</data>')
        lines.append('    </edge>')

    lines.append('  </graph>')
    lines.append('</graphml>')
    K.write_text(path, "\n".join(lines) + "\n")
    return path


def _write_dot(path, ctx):
    node_ids_of_raw = ctx["node_ids_of_raw"]
    lines = ["digraph litkg {",
             '  rankdir="LR";',
             '  node [shape="ellipse", fontsize="10"];',
             '  edge [fontsize="9"];']
    for node, node_id in zip(ctx["nodes"], ctx["node_ids"]):
        label = f'{_text(node.get("name"))}\n({_text(node.get("type"))})'
        lines.append(f'  "{_dot_escape(node_id)}" [label="{_dot_escape(label)}"];')
    for edge in ctx["edges"]:
        subject_raw = _text(edge.get("subject_id"))
        object_raw = _text(edge.get("object_id"))
        subject = node_ids_of_raw.get(subject_raw, subject_raw)
        target = node_ids_of_raw.get(object_raw, object_raw)
        predicate = _text(edge.get("predicate"))
        lines.append(f'  "{_dot_escape(subject)}" -> "{_dot_escape(target)}" '
                     f'[label="{_dot_escape(predicate)}"];')
    lines.append("}")
    K.write_text(path, "\n".join(lines) + "\n")
    return path


# ---------------------------------------------------------------- queries.md

def _id_refs(values) -> list:
    refs = []
    for value in K.as_list(values):
        if isinstance(value, dict):
            ident = _text(K.pick(value, "node_id", "edge_id", "id", "query_id", default=""))
        else:
            ident = _text(value)
        if ident:
            refs.append(ident)
    return refs


def _method_text(query) -> str:
    parts = []
    kind = _text(query.get("kind"))
    if kind:
        parts.append(f"kind=`{kind}`")
    template = query.get("template")
    if template not in (None, "", [], {}):
        parts.append(f"template=`{_text(template)}`")
    for key in ("path", "keyword", "keywords"):
        value = query.get(key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (list, tuple)):
            shown = " → ".join(_raw(item) for item in value)
        elif isinstance(value, dict):
            shown = _compact(value)
        else:
            shown = _raw(value)
        parts.append(f"{key}=`{shown}`")
    params = query.get("params")
    if params not in (None, "", [], {}):
        parts.append(f"params=`{_compact(params)}`")
    return "；".join(parts) if parts else "（未给出）"


def _query_node_line(raw_id, ctx) -> str:
    resolved = ctx["node_ids_of_raw"].get(raw_id, raw_id)
    node = ctx["node_by_xml"].get(resolved)
    if node is None:
        return f"- `{raw_id}`（graph.json 中未找到该 id）"
    name = _text(node.get("name")) or "（无名）"
    node_type = _text(node.get("type"))
    if node_type:
        type_zh = (K.ENTITY_TYPES.get(node_type) or (node_type,))[0] or node_type
        suffix = f"（{type_zh}）"
    else:
        suffix = ""
    return f"- `{resolved}` {name}{suffix}"


def _query_edge_line(raw_id, ctx) -> str:
    resolved = ctx["edge_ids_of_raw"].get(raw_id, raw_id)
    edge = next((candidate for ident, candidate in
                 zip(ctx["edge_ids"], ctx["edges"]) if ident == resolved), None)
    if edge is None:
        return f"- `{raw_id}`（graph.json 中未找到该 id）"
    subject_raw = _text(edge.get("subject_id"))
    object_raw = _text(edge.get("object_id"))
    subject_id = ctx["node_ids_of_raw"].get(subject_raw, subject_raw)
    object_id = ctx["node_ids_of_raw"].get(object_raw, object_raw)
    subject_name = ctx["node_name"].get(subject_id) or subject_id
    object_name = ctx["node_name"].get(object_id) or object_id
    predicate = _text(edge.get("predicate"))
    relation_zh = (K.RELATIONS.get(predicate) or {}).get("zh", "")
    arrow = f"—{predicate}（{relation_zh}）→" if relation_zh else f"—{predicate}→"
    line = f"- `{resolved}`: `{subject_id}` {subject_name} {arrow} `{object_id}` {object_name}"
    flags = []
    polarity = _text(edge.get("polarity"))
    modality = _text(edge.get("modality"))
    if polarity and polarity != "affirm":
        flags.append(f"polarity={polarity}")
    if modality and modality != "asserted":
        flags.append(f"modality={modality}")
    if flags:
        line += "（" + "；".join(flags) + "）"
    return line


def _undetermined_items(query) -> list:
    items = []
    for item in K.as_list(query.get("undetermined")):
        if isinstance(item, dict):
            items.append((_text(K.pick(item, "what", "issue", "question", default="")),
                          _text(K.pick(item, "why", "reason", default="")),
                          _text(K.pick(item, "how_to_resolve", "resolve", "next_step", default=""))))
        else:
            items.append((_text(item), "", ""))
    return items


def _evidence_line(item) -> str:
    data = _as_evidence(item)
    source_id = _text(data.get("source_id")) or "?"
    paragraph_id = _text(data.get("paragraph_id")) or "?"
    quote = _text(data.get("quote"))
    if not quote:
        return f"- [{source_id} {paragraph_id}] （未给出引文）"
    shown = quote[:200] + ("…" if len(quote) > 200 else "")
    return f'- [{source_id} {paragraph_id}] "{shown}"'


def _write_queries_md(path, case_id, queries, queries_state, ctx):
    lines = ["# 查询与结果", ""]
    lines.append(f"- case_id: `{case_id}`" if case_id else "- case_id: （未给出）")
    lines.append(f"- 图谱规模: {len(ctx['nodes'])} 个节点 / {len(ctx['edges'])} 条边")
    executed = sum(1 for query in queries if query.get("executed") is not False)
    lines.append(f"- 查询数: {len(queries)}（executed: {executed}）")
    lines.append("- 位置口径: JATS 段落 id；引文为输入里给出的连续原文，未改写")
    lines.append("")

    if queries_state == "missing":
        lines.append("（本次运行没有 queries.json，查询一节为空）")
        lines.append("")
    elif queries_state == "unreadable":
        lines.append("（queries.json 存在但无法解析，查询一节为空）")
        lines.append("")
    elif not queries:
        lines.append("（queries.json 存在，但 queries 为空）")
        lines.append("")

    if queries:
        lines.append("| 查询 | 问题 | 节点 | 边 | 证据 | 无法确定项 |")
        lines.append("|---|---|---|---|---|---|")
        for ordinal, query in enumerate(queries, 1):
            query_id = _text(query.get("query_id")) or f"Q{ordinal}"
            lines.append("| `{}` | {} | {} | {} | {} | {} |".format(
                query_id,
                _md_cell(query.get("question"), 80) or "（无问题）",
                len(_id_refs(query.get("nodes"))),
                len(_id_refs(query.get("edges"))),
                len(K.as_list(query.get("evidence"))),
                len(_undetermined_items(query)),
            ))
        lines.append("")

    for ordinal, query in enumerate(queries, 1):
        query_id = _text(query.get("query_id")) or f"Q{ordinal}"
        question = query.get("question")
        question_text = (_compact(question) if isinstance(question, (dict, list))
                         else _text(question)) or "（未给出问题）"
        answer = query.get("answer")
        answer_text = (_compact(answer) if isinstance(answer, (dict, list))
                       else _text(answer)) or "（未给出答案）"

        lines += ["", f"## {query_id}", ""]
        lines.append(f"- **问题**: {question_text}")
        lines.append(f"- **方法**: {_method_text(query)}")
        if query.get("executed") is False:
            lines.append("- **执行状态**: executed=false（该查询未执行，答案不可信）")
        lines.append(f"- **答案**: {answer_text}")

        lines += ["", "### 涉及节点", ""]
        node_refs = _id_refs(query.get("nodes"))
        if node_refs:
            lines += [_query_node_line(ref, ctx) for ref in node_refs]
        else:
            lines.append("- （无）")

        lines += ["", "### 涉及边", ""]
        edge_refs = _id_refs(query.get("edges"))
        if edge_refs:
            lines += [_query_edge_line(ref, ctx) for ref in edge_refs]
        else:
            lines.append("- （无）")

        lines += ["", "### 证据", ""]
        evidence_items = K.as_list(query.get("evidence"))
        if evidence_items:
            lines += [_evidence_line(item) for item in evidence_items]
        else:
            lines.append("- （无）")

        lines += ["", "### 无法确定项", ""]
        undetermined = _undetermined_items(query)
        if undetermined:
            for what, why, how in undetermined:
                lines.append(f"- **{what or '（未说明）'}**")
                lines.append(f"  - 原因: {why or '（未说明）'}")
                lines.append(f"  - 如何解决: {how or '（未说明）'}")
        else:
            lines.append("- （无）")

    lines.append("")
    K.write_text(path, "\n".join(lines) + "\n")
    return path


# ---------------------------------------------------------------- manifest / 校验

def _write_manifest(path, out_dir, rel_paths):
    files = []
    for rel in rel_paths:
        target = os.path.join(out_dir, rel.replace("/", os.sep))
        if not os.path.isfile(target):
            continue
        files.append({"path": rel, "bytes": os.path.getsize(target),
                      "sha256": K.sha256_file(target)})
    manifest = {
        "schema": "litkg/artifacts/v1",
        "generated_at": K.now_iso(),
        "skill_version": K.VERSION,
        "files": files,
    }
    K.write_json(path, manifest, indent=2)
    return files


def _read_csv(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            return rows, list(reader.fieldnames or [])
    except OSError:
        return [], []


def _count_graphml(path):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    namespace = {"g": GRAPHML_NS}
    graph = root.find("g:graph", namespace)
    if graph is None:
        return {"nodes": 0, "edges": 0}
    return {"nodes": len(graph.findall("g:node", namespace)),
            "edges": len(graph.findall("g:edge", namespace))}


def _verify(out_dir, expected):
    """回读自校验；返回 (verified 详情, 失败项列表)。"""
    verified, failures = {}, []

    for name, header in (("nodes.csv", NODES_HEADER),
                         ("edges.csv", EDGES_HEADER),
                         ("evidence.csv", EVIDENCE_HEADER)):
        key = name[:-4]
        rows, fieldnames = _read_csv(os.path.join(out_dir, name))
        header_ok = fieldnames == list(header)
        want = expected.get(key)
        rows_ok = want is None or len(rows) == want
        ok = header_ok and rows_ok
        verified[key + "_csv"] = {"rows": len(rows), "expected": want,
                                  "header_ok": header_ok, "ok": ok}
        if not ok:
            failures.append(key + "_csv")

    counts = _count_graphml(os.path.join(out_dir, "graph.graphml"))
    if counts is None:
        verified["graphml"] = {"parsed": False, "nodes": None, "edges": None,
                               "expected_nodes": expected["nodes"],
                               "expected_edges": expected["edges"], "ok": False}
        failures.append("graphml")
    else:
        ok = counts["nodes"] == expected["nodes"] and counts["edges"] == expected["edges"]
        verified["graphml"] = {"parsed": True, "nodes": counts["nodes"], "edges": counts["edges"],
                               "expected_nodes": expected["nodes"],
                               "expected_edges": expected["edges"], "ok": ok}
        if not ok:
            failures.append("graphml")

    manifest = K.read_json(os.path.join(out_dir, "artifacts_manifest.json"))
    entries = manifest.get("files") if isinstance(manifest, dict) else None
    entries = entries if isinstance(entries, list) else []
    mismatched = []
    for entry in entries:
        if not isinstance(entry, dict):
            mismatched.append("<non-object entry>")
            continue
        rel = _raw(entry.get("path")).replace("/", os.sep)
        target = os.path.join(out_dir, rel)
        if (not os.path.isfile(target)
                or os.path.getsize(target) != entry.get("bytes")
                or K.sha256_file(target) != entry.get("sha256")):
            mismatched.append(rel or "<empty path>")
    schema_ok = isinstance(manifest, dict) and manifest.get("schema") == "litkg/artifacts/v1"
    manifest_ok = schema_ok and bool(entries) and not mismatched
    out_files = [name for name in os.listdir(out_dir)
                 if os.path.isfile(os.path.join(out_dir, name))]
    verified["manifest"] = {"files": len(entries), "schema_ok": schema_ok,
                            "mismatched": mismatched[:10],
                            "out_file_count": len(out_files), "ok": manifest_ok}
    if not manifest_ok:
        failures.append("manifest")
    return verified, failures


# ---------------------------------------------------------------- 主流程

def _load_queries(path, warnings):
    """queries.json -> (查询列表, 状态)。状态：present / missing / unreadable。"""
    if not os.path.isfile(path):
        return [], "missing"
    document = K.read_json(path)
    if isinstance(document, list):
        return [query if isinstance(query, dict) else {} for query in document], "present"
    if isinstance(document, dict) and isinstance(document.get("queries"), list):
        return [query if isinstance(query, dict) else {}
                for query in document["queries"]], "present"
    warnings.append({"kind": "queries_unusable",
                     "detail": "queries.json 既不是 {queries:[...]} 也不是 [...]"})
    return [], "unreadable"


def _emit(payload):
    """stdout 只留一行 JSON；Windows 控制台编码不了中文时降级为 ascii 转义。"""
    line = json.dumps(payload, ensure_ascii=False)
    try:
        print(line)
    except UnicodeEncodeError:
        print(json.dumps(payload, ensure_ascii=True))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="把 graph.json / queries.json 导出成 nodes/edges/evidence CSV、GraphML、DOT、queries.md")
    parser.add_argument("--work", default="/app/work", help="含 graph.json / queries.json 的工作目录")
    parser.add_argument("--out", default="/app/output", help="产物输出目录")
    parser.add_argument("--case", default=None, help="可选 case.json，仅用于展示 case_id")
    args = parser.parse_args()

    work = os.path.abspath(args.work)
    out = os.path.abspath(args.out)
    graph_path = os.path.join(work, "graph.json")
    queries_path = os.path.join(work, "queries.json")
    warnings = []

    # ---- 前置：graph.json 是硬依赖；缺失就不写任何东西
    if not os.path.isfile(graph_path):
        _emit({"ok": False, "reason": "graph.json missing"})
        return 2
    graph = K.read_json(graph_path)
    if not isinstance(graph, dict):
        _emit({"ok": False, "reason": "graph.json unreadable"})
        return 2
    raw_nodes, raw_edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        _emit({"ok": False, "reason": "graph.json must contain nodes[] and edges[]"})
        return 2

    nodes = [node if isinstance(node, dict) else {} for node in raw_nodes]
    edges = [edge if isinstance(edge, dict) else {} for edge in raw_edges]

    # ---- queries.json 是软依赖：缺失/坏了都继续
    queries, queries_state = _load_queries(queries_path, warnings)

    # ---- case_id：graph > case.json > queries
    case_id = _text(graph.get("case_id"))
    if args.case:
        if os.path.isfile(args.case):
            case = K.read_json(args.case)
            if isinstance(case, dict):
                picked = K.pick(case, "case_id", "caseId", "id", "task_id", "taskId")
                case_id = _text(picked) or case_id
            else:
                warnings.append({"kind": "case_unreadable",
                                 "path": os.path.basename(args.case)})
        else:
            warnings.append({"kind": "case_missing", "path": args.case})
    if not case_id and queries_state == "present":
        document = K.read_json(queries_path)
        if isinstance(document, dict):
            case_id = _text(document.get("case_id"))

    os.makedirs(out, exist_ok=True)
    ctx = _build_context(nodes, edges)
    written = []

    # ---- 原样复制 graph.json / queries.json（--out 与 --work 同目录时跳过）
    for name, source in (("graph.json", graph_path), ("queries.json", queries_path)):
        if not os.path.isfile(source):
            continue
        target = os.path.join(out, name)
        if os.path.abspath(source) != os.path.abspath(target):
            try:
                shutil.copyfile(source, target)
            except OSError as exc:
                warnings.append({"kind": "copy_failed", "file": name,
                                 "detail": repr(exc)[:160]})
                continue
        if os.path.isfile(target):
            written.append(name)

    # ---- 表格
    node_rows = [_node_row(node, node_id)
                 for node, node_id in zip(nodes, ctx["node_ids"])]
    edge_rows = [_edge_row(edge, edge_id, ctx)
                 for edge, edge_id in zip(edges, ctx["edge_ids"])]
    evidence_rows = _evidence_rows(nodes, edges, queries, ctx)

    _write_csv(os.path.join(out, "nodes.csv"), NODES_HEADER, node_rows)
    written.append("nodes.csv")
    _write_csv(os.path.join(out, "edges.csv"), EDGES_HEADER, edge_rows)
    written.append("edges.csv")
    _write_csv(os.path.join(out, "evidence.csv"), EVIDENCE_HEADER, evidence_rows)
    written.append("evidence.csv")

    # ---- 同一批证据的机器可读镜像（一行一证据）
    K.write_jsonl(os.path.join(out, "evidence.jsonl"), evidence_rows)
    written.append("evidence.jsonl")

    # ---- 图文件
    _write_graphml(os.path.join(out, "graph.graphml"), ctx)
    written.append("graph.graphml")
    _write_dot(os.path.join(out, "graph.dot"), ctx)
    written.append("graph.dot")

    # ---- 人读件
    _write_queries_md(os.path.join(out, "queries.md"), case_id, queries, queries_state, ctx)
    written.append("queries.md")

    # ---- 清单（自身不登记：sha256 不能包含自身哈希）
    manifest_entries = _write_manifest(os.path.join(out, "artifacts_manifest.json"), out, written)

    # ---- 回读自校验
    expected = {"nodes": len(nodes), "edges": len(edges), "evidence": len(evidence_rows)}
    verified, failures = _verify(out, expected)
    summary = {
        "ok": not failures,
        "nodes": len(nodes),
        "edges": len(edges),
        "queries": len(queries),
        "files": len(manifest_entries),
        "verified": verified,
    }
    if failures:
        summary["reason"] = "verification failed: " + ", ".join(failures)
    if warnings:
        summary["warnings"] = warnings
    _emit(summary)
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(main())
