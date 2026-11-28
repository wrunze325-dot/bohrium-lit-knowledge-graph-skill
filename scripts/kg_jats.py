#!/usr/bin/env python3
"""kg_jats.py — JATS XML → 段落列表（供 fixture 构建与 secondary-publisher.xml 的交叉核对）。

只用标准库（xml.etree），不依赖 lxml。
位置口径：**JATS 段落 id**，与 PDF 页码无关；本模块不产出任何页码字段。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

SKIP_TAGS = {
    "ref-list", "table-wrap", "table", "fig", "fig-group", "supplementary-material",
    "ack", "author-notes", "fn-group", "back", "app-group", "disp-formula-group",
    "boxed-text", "graphic", "media", "chem-struct-wrap", "inline-supplementary-material",
}
INLINE_TAGS = {
    "italic", "bold", "sup", "sub", "sc", "monospace", "underline", "styled-content",
    "xref", "ext-link", "inline-formula", "tex-math", "named-content", "roman",
    "strike", "overline", "sans-serif", "break", "inline-graphic", "label",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _text_of(el) -> str:
    """把元素内的可见文本线性化：行内标签取其文本，跳过 label/fn/xref 里的编号噪声。"""
    parts = []

    def walk(node):
        tag = _local(node.tag)
        if tag in SKIP_TAGS:
            return
        if node.text:
            parts.append(node.text)
        for child in list(node):
            ctag = _local(child.tag)
            if ctag == "xref":
                # 保留引文/图表编号：删掉它会让 quote 与出版方文本不一致
                # （"Perturb-seq []" vs 原文 "Perturb-seq [1]"），证据就不再是逐字原文。
                txt = "".join(child.itertext()).strip()
                if txt:
                    parts.append(txt)
            elif ctag == "fn":
                pass
            elif ctag == "label":
                pass
            else:
                walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(el)
    text = "".join(parts)
    text = text.replace("\u00ad", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _find_title(sec) -> str:
    for child in list(sec):
        if _local(child.tag) == "title":
            t = _text_of(child)
            if t:
                return t
    return ""


def parse_jats(xml_bytes: bytes, source_id: str = "P1", max_para_chars: int = 4000):
    """返回 dict(source_id, meta{...}, paragraphs[...], skipped{tag: count}, synthetic_ids[...])."""
    root = ET.fromstring(xml_bytes)
    meta = _front_meta(root)
    paragraphs, skipped, synthetic = [], {}, []
    counter = {"n": 0}

    def add(text, section, section_id, ptype, para_id):
        counter["n"] += 1
        if not text:
            return
        truncated = False
        if max_para_chars and len(text) > max_para_chars:
            text = text[:max_para_chars]
            truncated = True
        if not para_id:
            base = section_id or f"sec{counter['n']:02d}"
            para_id = f"{base}-p{_next_index(paragraphs, base)}"
            synthetic.append(para_id)
        paragraphs.append({
            "paragraph_id": str(para_id),
            "section": section or "",
            "section_id": section_id or "",
            "type": ptype,
            "order": len(paragraphs) + 1,
            "text": text,
            "truncated": truncated,
        })

    body = _first(root, "body")
    abstract = _first(root, "abstract")
    if abstract is not None:
        aid = abstract.get("id") or "abstract"
        for i, p in enumerate(_children_named(abstract, "p"), 1):
            add(_text_of(p), "Abstract", aid, "abstract", p.get("id") or f"{aid}-p{i}")

    if body is not None:
        _walk_body(body, "", "", add, skipped)

    return {
        "source_id": source_id,
        "meta": meta,
        "paragraphs": paragraphs,
        "skipped": skipped,
        "synthetic_ids": synthetic,
    }


def _next_index(paragraphs, base):
    n = 0
    for p in paragraphs:
        if str(p.get("section_id") or "") == str(base):
            n += 1
    return n + 1


def _walk_body(node, section, section_id, add, skipped):
    for child in list(node):
        tag = _local(child.tag)
        if tag in SKIP_TAGS:
            skipped[tag] = skipped.get(tag, 0) + 1
            continue
        if tag == "sec":
            sid = child.get("id") or ""
            title = _find_title(child) or section
            _walk_body(child, title, sid or section_id, add, skipped)
        elif tag == "p":
            add(_text_of(child), section, section_id, "body", child.get("id"))
        elif tag in ("title", "caption", "label", "disp-formula"):
            if tag in ("caption", "disp-formula"):
                skipped[tag] = skipped.get(tag, 0) + 1
        elif tag in ("list", "def-list"):
            for li in child.iter():
                if _local(li.tag) in ("p", "list-item"):
                    add(_text_of(li), section, section_id, "list", li.get("id"))
        elif tag in ("disp-quote", "statement", "boxed-text"):
            for p in _children_named(child, "p"):
                add(_text_of(p), section, section_id, "body", p.get("id"))
        else:
            # 未知块：找里面的 p，别静默丢
            found = False
            for p in child.iter():
                if _local(p.tag) == "p":
                    add(_text_of(p), section, section_id, "body", p.get("id"))
                    found = True
            if not found:
                skipped[tag] = skipped.get(tag, 0) + 1


def _children_named(el, name):
    return [c for c in list(el) if _local(c.tag) == name]


def _first(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def _front_meta(root):
    meta = {"doi": None, "title": None, "authors": [], "journal": None, "year": None,
            "license": None, "license_url": None}
    front = _first(root, "front")
    scope = front if front is not None else root
    for el in scope.iter():
        tag = _local(el.tag)
        if tag == "article-id" and el.get("pub-id-type") == "doi" and not meta["doi"]:
            meta["doi"] = (el.text or "").strip()
        elif tag == "article-title" and not meta["title"]:
            meta["title"] = _text_of(el)
        elif tag == "journal-title" and not meta["journal"]:
            meta["journal"] = _text_of(el)
    # 作者（surname + given-names，保持顺序）
    for contrib in (scope.iter() if scope is not None else []):
        if _local(contrib.tag) != "contrib":
            continue
        surname = given = None
        for c in contrib.iter():
            t = _local(c.tag)
            if t == "surname":
                surname = _text_of(c)
            elif t == "given-names":
                given = _text_of(c)
        if surname:
            meta["authors"].append(f"{surname} {given}".strip() if given else surname)
    for el in scope.iter():
        tag = _local(el.tag)
        if tag == "pub-date":
            y = None
            for c in list(el):
                if _local(c.tag) == "year":
                    y = _text_of(c)
            if y and not meta["year"]:
                meta["year"] = int(y) if y.isdigit() else None
        if tag == "license":
            href = el.get("{http://www.w3.org/1999/xlink}href") or el.get("xlink:href") or el.get("href")
            txt = _text_of(el)
            if href and not meta["license_url"]:
                meta["license_url"] = href
            if txt:
                if not meta["license"]:
                    meta["license"] = txt[:200]
                if not meta["license_url"]:
                    # 多数出版商把 CC 链接写成正文，需要从文本里捞出来。
                    # 只取到版本号为止：JATS 里链接与说明常无空格相连，贪婪匹配会带上尾随文字。
                    m = re.search(r"https?://creativecommons\.org/licenses/[A-Za-z\-]+/[0-9]+\.[0-9]+/?", txt)
                    if not m:
                        m = re.search(r"https?://(?:www\.)?[A-Za-z0-9.\-]+/[^\s\"'<>]*", txt)
                    if m:
                        meta["license_url"] = m.group(0).rstrip(".,;)")
    return meta


def all_text(xml_bytes: bytes) -> str:
    """把整个 XML 的可见文本拼起来（**包括**被 SKIP_TAGS 跳过的块）。

    用途：交叉核对时区分"这段文字在原文里根本不存在"（篡改/编造）与
    "这段文字在被跳过的块里"（抽取策略差异，例如补充材料模板句）。
    """
    root = ET.fromstring(xml_bytes)
    parts = []
    for el in root.iter():
        if el.text:
            parts.append(el.text)
        if el.tail:
            parts.append(el.tail)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def parse_jats_file(path: str, source_id: str = "P1", **kw):
    with open(path, "rb") as fh:
        return parse_jats(fh.read(), source_id=source_id, **kw)


if __name__ == "__main__":
    import json
    import sys
    doc = parse_jats_file(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "P1")
    print(json.dumps({"source_id": doc["source_id"], "meta": doc["meta"],
                      "paragraphs": len(doc["paragraphs"]),
                      "skipped": doc["skipped"],
                      "synthetic": len(doc["synthetic_ids"])}, ensure_ascii=False, indent=1))
