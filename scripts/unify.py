#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unify.py — 系列科研图稿的确定性风格统一管线（纯标准库，Python >= 3.8）。

设计原则：
  * 科学内容零改动：不重写任何文本、路径数据、viewBox、宽高、方向、变换；
    只按 style.json 的显式规则修改表示层属性（fill/stroke/字体/描边/虚线），
    并按 assets_map.json 把占位对象替换为指定素材。
  * 两阶段：plan（计算将要发生的变化，可审、可覆盖）-> apply（落盘）。
  * 输出可复用：assets_map.json 与 style.json 可直接作为下一批图稿的输入。

子命令：
  plan     读取输入（图稿+样式+素材映射+术语表），产出 work/plan.json
  apply    按计划把每张图稿统一为 SVG，产出 figures/*.svg 与 work/changes.json
  preview  把统一后的 SVG 渲染为 PNG 预览（探测可用转换器，无则如实报告）
  export   导出可复用的 assets_map.json 与 style.json
"""

import argparse
import copy
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
_NS_PREFIXES = {
    "xlink": "http://www.w3.org/1999/xlink",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd",
    "dc": "http://purl.org/dc/elements/1.1/",
    "cc": "http://creativecommons.org/ns#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
}
for _p, _u in _NS_PREFIXES.items():
    ET.register_namespace(_p, _u)

INK_LABEL = "{http://www.inkscape.org/namespaces/inkscape}label"

# ------------------------------------------------------------------ 通用工具

NAMED_COLORS = {
    "white": "#FFFFFF", "black": "#000000", "red": "#FF0000", "green": "#008000",
    "lime": "#00FF00", "blue": "#0000FF", "yellow": "#FFFF00", "cyan": "#00FFFF",
    "aqua": "#00FFFF", "magenta": "#FF00FF", "fuchsia": "#FF00FF", "gray": "#808080",
    "grey": "#808080", "orange": "#FFA500", "purple": "#800080", "navy": "#000080",
    "teal": "#008080", "olive": "#808000", "maroon": "#800000", "silver": "#C0C0C0",
    "brown": "#A52A2A", "pink": "#FFC0CB", "gold": "#FFD700", "transparent": "none",
}


def norm_color(c):
    """颜色规整为 #RRGGBB 大写（用于比较）；无法识别则原样大写返回。"""
    if c is None:
        return None
    c = c.strip()
    low = c.lower()
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", low)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) >= 6:
            return "#" + h[:6].upper()
    m = re.fullmatch(r"rgba?\((\d{1,3})[,\s]+(\d{1,3})[,\s]+(\d{1,3})(?:[,\s/]+[\d.]+)?\)", low)
    if m:
        return "#%02X%02X%02X" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return c.upper()


def qname(tag):
    return tag.rsplit("}", 1)[-1]


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ 样式规范化

KEY_NORM = re.compile(r"[^a-z0-9]+")

CANONICAL_ALIASES = {
    "palette": ["palette", "colors", "colours", "colorscheme", "色板", "配色"],
    "typography": ["typography", "fonts", "font", "typeface", "字体"],
    "strokes": ["strokes", "strokewidths", "linewidths", "描边", "线宽"],
    "dashpatterns": ["dashpatterns", "dashes", "dash", "虚线"],
    "markers": ["markers", "marker", "标记"],
    "iconstyle": ["iconstyle", "icons", "图标"],
    "remap": ["remap", "colorreplace", "colorremap", "replacement", "replacements", "颜色替换", "映射"],
    "assetmap": ["assetmap", "assets", "assetmapping", "objects", "materials", "素材", "素材映射"],
    "fontmap": ["fontmap", "fontreplace", "字体映射"],
    "seriestarget": ["seriestarget", "seriestyles", "applyto", "系列配色"],
    "background": ["background", "bg", "背景"],
    "placement": ["placement", "fitmode", "放置"],
}

DEFAULT_STYLE = {
    "schema_version": "unified-style/1",
    "palette": {
        "series": ["#1F77B4", "#D62728", "#2CA02C", "#FF7F0E", "#9467BD", "#8C564B"],
        "reference": "#9E9E9E",
        "annotation": "#616161",
        "background": "none",
    },
    "typography": {
        "font_family": None,
        "sizes": {"title": None, "label": None, "tick": None, "annotation": None, "default": None},
    },
    "strokes": {"frame": None, "axis": None, "data": None, "reference": None, "annotation": None},
    "dash_patterns": {"reference": None, "fit": None, "bounds": None},
    "markers": {"shape": None, "size": None, "outline": None},
    "icon_style": {"outline_width": None, "fill_opacity": None, "corner_radius": None},
    "remap": {},
    "font_map": {},
    "series_target": None,
    "asset_map": None,
    "background": None,
    "placement": {"mode": "fit-bbox", "preserve_aspect": True},
}


def _num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else f
    except (TypeError, ValueError):
        return v


def _find_category(obj, cat):
    """在任意嵌套的 dict 中查找属于指定类别的第一个 (键, 值)。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kn = KEY_NORM.sub("", str(k).lower())
            for alias in CANONICAL_ALIASES[cat]:
                if kn == KEY_NORM.sub("", alias):
                    return (k, v)
    return None


def _walk_flat(obj):
    """递归产出 (键, 值) 对（含嵌套层），供扁平键识别。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _walk_flat(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_flat(v)


def normalize_style(raw, source_desc):
    """把任意形态的 style.json 归并到规范 schema；未给出的维度保持 None（不动作）。"""
    style = copy.deepcopy(DEFAULT_STYLE)
    if not isinstance(raw, dict):
        return style, [f"style.json 不是对象，按默认配置处理（{source_desc}）"]
    warnings = []

    def set_cat(cat, value):
        if cat in ("remap", "font_map") and isinstance(value, dict):
            for k, v in value.items():
                style[cat][norm_color(str(k)) or k] = v
        elif cat == "palette":
            if isinstance(value, list):
                style["palette"]["series"] = [norm_color(x) for x in value]
            elif isinstance(value, dict):
                if isinstance(value.get("series"), list):
                    style["palette"]["series"] = [norm_color(x) for x in value["series"]]
                for k in ("reference", "annotation", "background"):
                    if k in value:
                        style["palette"][k] = norm_color(value[k])
        elif cat == "typography":
            if isinstance(value, str):
                style["typography"]["font_family"] = value
            elif isinstance(value, dict):
                fam = value.get("font_family") or value.get("family") or value.get("name")
                if fam:
                    style["typography"]["font_family"] = fam
                sizes = value.get("sizes") or value.get("size")
                if isinstance(sizes, dict):
                    for k in style["typography"]["sizes"]:
                        if k in sizes:
                            style["typography"]["sizes"][k] = _num(sizes[k])
        elif cat == "strokes" and isinstance(value, dict):
            for k in style["strokes"]:
                if k in value:
                    style["strokes"][k] = _num(value[k])
        elif cat == "dashpatterns" and isinstance(value, dict):
            for k in style["dash_patterns"]:
                if k in value:
                    style["dash_patterns"][k] = str(value[k])
        elif cat == "markers" and isinstance(value, dict):
            for k in style["markers"]:
                if k in value:
                    style["markers"][k] = value[k]
        elif cat == "iconstyle" and isinstance(value, dict):
            for k in style["icon_style"]:
                if k in value:
                    style["icon_style"][k] = _num(value[k])
        elif cat == "assetmap":
            style["asset_map"] = value
        elif cat == "seriestarget":
            style["series_target"] = value
        elif cat == "background":
            style["background"] = norm_color(value)
        elif cat == "placement":
            if isinstance(value, dict):
                style["placement"].update({k: v for k, v in value.items() if k in style["placement"]})
            elif isinstance(value, str):
                style["placement"]["mode"] = value

    for cat in CANONICAL_ALIASES:
        hit = _find_category(raw, cat)
        if hit:
            set_cat(cat, hit[1])

    # 扁平键（font_family / font_size / background 等）与列表形式 remap
    for k, v in _walk_flat(raw):
        kn = KEY_NORM.sub("", str(k).lower())
        if kn in ("fontfamily", "family", "fontname"):
            style["typography"]["font_family"] = v
        elif kn in ("fontsize", "defaultfontsize"):
            style["typography"]["sizes"]["default"] = _num(v)
        elif kn in ("bgcolor", "canvascolor"):
            style["background"] = norm_color(v)
        elif kn in ("fitmode",):
            style["placement"]["mode"] = v
        if kn in ("remap", "colorreplace", "replacements") and isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    src = item.get("from") or item.get("source") or item.get("old")
                    dst = item.get("to") or item.get("target") or item.get("new")
                    if src and dst:
                        style["remap"][norm_color(str(src)) or src] = dst

    if style["background"] is not None:
        style["palette"]["background"] = style["background"]
    style["remap"] = {
        norm_color(str(k)) or k: (norm_color(str(v)) if str(v).lower() in NAMED_COLORS or str(v).startswith("#") else v)
        for k, v in style["remap"].items()
    }
    style["remap"] = {k: v for k, v in style["remap"].items() if k and v}
    return style, warnings


# ------------------------------------------------------------------ 输入盘点

def discover_inputs(input_dir):
    found = {"figures": [], "style": None, "assets_map": None, "terms": None, "others": []}
    for root, _dirs, files in os.walk(input_dir):
        for name in sorted(files):
            p = os.path.join(root, name)
            rel = os.path.relpath(p, input_dir)
            low = name.lower()
            if low.endswith(".svg"):
                found["figures"].append((rel, p))
            elif low == "style.json" and found["style"] is None:
                found["style"] = (rel, p)
            elif low in ("assets_map.json", "asset_map.json", "assets.json") and found["assets_map"] is None:
                found["assets_map"] = (rel, p)
            elif low in ("terms.csv", "term.csv", "terms.tsv") and found["terms"] is None:
                found["terms"] = (rel, p)
            else:
                found["others"].append(rel)
    return found


def load_assets_map(path):
    """解析素材映射：{占位键: 素材SVG路径}；兼容 {mappings|objects|assets: {...}} 与列表。"""
    raw = load_json(path)
    mappings = {}
    if isinstance(raw, dict):
        for wrap in ("mappings", "objects", "assets", "asset_map", "mapping"):
            if isinstance(raw.get(wrap), dict):
                raw = raw[wrap]
                break
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, str):
                    mappings[str(k)] = v
                elif isinstance(v, dict):
                    f = v.get("file") or v.get("path") or v.get("svg") or v.get("src")
                    if f:
                        mappings[str(k)] = f
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                k = item.get("key") or item.get("name") or item.get("id") or item.get("object")
                f = item.get("file") or item.get("path") or item.get("svg") or item.get("src")
                if k and f:
                    mappings[str(k)] = f
    return mappings


def load_terms(path):
    """解析术语表，返回 {别名(小写): 素材键}。仅用于占位符匹配，绝不改写标签文本。"""
    aliases = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample) if sample.strip() else csv.excel
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        key_cols = ["asset_key", "asset", "key", "id", "object", "name", "term", "素材", "对象"]
        alias_cols = ["alias", "aliases", "synonym", "label", "term", "name", "en", "zh", "标签", "别名", "名称"]
        for row in reader:
            if not row:
                continue
            key = next((str(row[c]).strip() for c in key_cols if c in row and str(row.get(c, "")).strip()), None)
            if not key:
                continue
            aliases[key.strip().lower()] = key.strip()
            for c in alias_cols:
                v = str(row.get(c, "")).strip()
                if v:
                    aliases[v.lower()] = key.strip()
    return aliases


# ------------------------------------------------------------------ SVG 结构分析

def iter_svg_elements(path):
    tree = ET.parse(path)
    return tree, tree.getroot()


def element_ref(el):
    tag = qname(el.tag)
    parts = [tag]
    for attr in ("id", "class", "data-role", "data-name", "data-asset", "role", "aria-label"):
        v = el.get(attr)
        if v:
            parts.append(f"{attr}={v}")
    label = el.get(INK_LABEL)
    if label:
        parts.append(f"inkscape:label={label}")
    return "<" + " ".join(parts) + ">"


def attr_keys(el):
    """用于占位符匹配的字符串池。"""
    pool = [el.get(a) or "" for a in ("id", "class", "data-role", "data-name", "data-asset", "role", "aria-label", "name")]
    pool.append(el.get(INK_LABEL) or "")
    for child in list(el):
        if qname(child.tag) in ("title", "desc"):
            pool.append((child.text or "").strip())
    return pool


def text_content_hash(root):
    texts = []
    for el in root.iter():
        if qname(el.tag) in ("text", "tspan", "textPath", "title", "desc"):
            t = (el.text or "").strip()
            if t:
                texts.append(t)
    return sha256_text("\n".join(texts)), len(texts)


def count_stats(root):
    return {
        "elements": sum(1 for _ in root.iter()),
        "paths": sum(1 for el in root.iter() if qname(el.tag) == "path"),
        "text_elements": sum(1 for el in root.iter() if qname(el.tag) in ("text", "tspan", "textPath")),
    }


def collect_colors(root):
    order, counts = [], {}
    attrs = ("fill", "stroke", "color", "stop-color", "flood-color", "background-color")
    for el in root.iter():
        for a in attrs:
            v = el.get(a)
            if v and v.strip() and v.strip() != "none":
                c = norm_color(v)
                if c and c != "NONE":
                    if c not in counts:
                        counts[c] = 0
                        order.append(c)
                    counts[c] += 1
        st = el.get("style")
        if st:
            for part in st.split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip() in attrs:
                        c = norm_color(v.strip())
                        if c and c != "NONE":
                            if c not in counts:
                                counts[c] = 0
                                order.append(c)
                            counts[c] += 1
    return {"order": order, "counts": counts}


# ------------------------------------------------------------------ 计划阶段

def build_plan(input_dir, style_path, assets_path, terms_path, figure_filter):
    style_raw = load_json(style_path) if style_path else {}
    style, style_warnings = normalize_style(style_raw, style_path or "defaults")
    assets_map = load_assets_map(assets_path) if assets_path else {}
    term_aliases = load_terms(terms_path) if terms_path else {}
    figs = discover_inputs(input_dir)["figures"]
    base_dir = os.path.dirname(os.path.abspath(style_path)) if style_path else input_dir
    # 素材映射引用的 SVG 是源素材，不是待统一的图稿，从清单排除
    asset_abs = set()
    for f in assets_map.values():
        ap = f if os.path.isabs(f) else os.path.join(base_dir, f)
        asset_abs.add(os.path.normpath(os.path.abspath(ap)))
    figs = [f for f in figs if os.path.normpath(os.path.abspath(f[1])) not in asset_abs]
    if figure_filter:
        figs = [f for f in figs if f[0] in figure_filter]
    plan = {
        "schema_version": "unify-plan/1",
        "input_dir": os.path.abspath(input_dir),
        "style": style,
        "style_source": style_path,
        "assets_map": assets_map,
        "term_aliases": term_aliases,
        "figures": [],
        "warnings": list(style_warnings),
    }
    for key, f in assets_map.items():
        p = f if os.path.isabs(f) else os.path.join(base_dir, f)
        if not os.path.exists(p):
            plan["warnings"].append(f"assets_map[{key}] 指向的素材不存在: {f}")
    if not figs:
        plan["warnings"].append("输入目录中未发现任何 SVG 图稿")
    key_alias = {str(k).strip().lower(): str(k) for k in assets_map}
    key_alias.update({a.lower(): k for a, k in term_aliases.items() if k in assets_map})
    for rel, p in sorted(figs, key=lambda x: x[0]):
        tree, root = iter_svg_elements(p)
        text_hash, n_text = text_content_hash(root)
        fig = {
            "file": rel,
            "abs": os.path.abspath(p),
            "stats_before": count_stats(root),
            "text_hash_before": text_hash,
            "text_count": n_text,
            "colors": collect_colors(root),
            "remap_hits": {},
            "placeholders": [],
            "needs_rebuild": False,
        }
        for c in fig["colors"]["order"]:
            if c in style["remap"]:
                fig["remap_hits"][c] = style["remap"][c]
        seen = set()
        for el in root.iter():
            if id(el) in seen:
                continue
            hit_key = _match_key(el, key_alias)
            if hit_key:
                seen.add(id(el))
                fig["placeholders"].append({
                    "ref": element_ref(el),
                    "key": hit_key,
                    "asset_file": assets_map[hit_key],
                    "tag": qname(el.tag),
                    "position": _position_hint(el),
                })
        used_keys = {p["key"] for p in fig["placeholders"]}
        for k in assets_map:
            if k not in used_keys:
                fig["placeholders"].append({
                    "ref": None, "key": k, "asset_file": assets_map[k],
                    "tag": None, "position": None, "unmatched": True,
                })
        if fig["placeholders"] and any(not p.get("unmatched") for p in fig["placeholders"]):
            fig["needs_rebuild"] = True
        plan["figures"].append(fig)
    for c in style["remap"]:
        if not any(c in f["remap_hits"] for f in plan["figures"]):
            plan["warnings"].append(f"remap 键 {c} 在所有图稿中都未命中")
    return plan


def _match_key(el, key_alias):
    """按元素标识串匹配素材键；返回键名或 None。"""
    for token in attr_keys(el):
        tl = token.strip().lower()
        if not tl:
            continue
        if tl in key_alias:
            return key_alias[tl]
        for alias, key in key_alias.items():
            if alias and len(alias) >= 3 and (alias in tl or tl in alias):
                return key
    return None


def _position_hint(el):
    hint = {}
    for a in ("x", "y", "width", "height", "cx", "cy", "r"):
        if el.get(a) is not None:
            try:
                hint[a] = float(el.get(a))
            except ValueError:
                hint[a] = el.get(a)
    tr = el.get("transform")
    if tr:
        m = re.search(r"translate\(([-\d.eE+]+)[,\s]+([-\d.eE+]+)\)", tr)
        if m:
            hint.setdefault("tx", float(m.group(1)))
            hint.setdefault("ty", float(m.group(2)))
        s = re.search(r"scale\(([-\d.eE+]+)(?:[,\s]+([-\d.eE+]+))?\)", tr)
        if s:
            hint.setdefault("scale", float(s.group(1)))
    return hint


# ------------------------------------------------------------------ 应用阶段

REMAP_ATTRS = ("fill", "stroke", "color", "stop-color", "flood-color", "background-color")

ROLE_KEYWORDS = {
    "title": ("title", "标题"),
    "label": ("label", "axislabel", "xlabel", "ylabel", "legend", "标签"),
    "tick": ("tick", "刻度"),
    "annotation": ("annotation", "note", "注释"),
    "reference": ("reference", "ref", "baseline", "grid", "参考"),
    "fit": ("fit", "拟合"),
    "bounds": ("bound", "limit", "errorbar", "误差"),
    "frame": ("frame", "border", "边框"),
    "axis": ("axis", "axes", "坐标轴"),
    "data": ("series", "curve", "data", "数据"),
}


def _role_of_attrs(attr_str_list):
    hay = " ".join(attr_str_list).lower()
    for role, kws in ROLE_KEYWORDS.items():
        for kw in kws:
            if kw in hay:
                return role
    return None


def _role_of(el):
    return _role_of_attrs(attr_keys(el))


# ---------- 外科手术式变换（无素材替换时：仅正则改属性，字节级保留其余） ----------

def surgical_transform(path_src, style):
    with open(path_src, "r", encoding="utf-8") as f:
        text = f.read()
    stats = {"edits": 0, "replaced_colors": {}, "font_ops": [], "width_ops": [], "dash_ops": []}

    def rep_color_str(v):
        c = norm_color(v)
        if c in style["remap"]:
            stats["edits"] += 1
            stats["replaced_colors"].setdefault(c, style["remap"][c])
            return str(style["remap"][c])
        return v

    if style["remap"]:
        for attr in REMAP_ATTRS:
            # fill="#ABC" / fill='#ABC'
            text = re.sub(
                rf'({attr}\s*=\s*["\'])([^"\']*?)(["\'])',
                lambda m: m.group(1) + rep_color_str(m.group(2)) + m.group(3),
                text, flags=re.IGNORECASE)
            # style="fill:#ABC;"（同键多次出现时逐个替换）
            text = re.sub(
                rf'({attr}\s*:\s*)([^;"]+?)(;)',
                lambda m: m.group(1) + rep_color_str(m.group(2)) + m.group(3),
                text, flags=re.IGNORECASE)
        # <style> 块内的整词颜色替换（严格限定在 style 块内，避免误改文本/路径数据）
        def _style_block_repl(m):
            block = m.group(0)
            for src, dst in style["remap"].items():
                if src.startswith("#") and len(src) == 7:
                    block = re.sub(re.escape(src), str(dst), block, flags=re.IGNORECASE)
            return block

        text = re.sub(r"<style\b[^>]*>.*?</style>", _style_block_repl, text,
                      flags=re.IGNORECASE | re.DOTALL)

    if style["typography"]["font_family"]:
        fam = style["typography"]["font_family"]
        m = re.search(r"<svg\b[^>]*>", text, flags=re.IGNORECASE)
        if m:
            tag = m.group(0)
            if re.search(r"font-family\s*=", tag, flags=re.IGNORECASE):
                tag2 = re.sub(r'(font-family\s*=\s*["\'])[^"\']*(["\'])', rf"\g<1>{fam}\g<2>", tag, flags=re.IGNORECASE)
            elif tag.endswith("/>"):
                tag2 = tag[:-2] + f' font-family="{fam}" />'
            else:
                tag2 = tag[:-1] + f' font-family="{fam}">'
            text = text.replace(tag, tag2)
            stats["font_ops"].append("root-font-family")
            stats["edits"] += 1
        text = re.sub(r'(<text\b[^>]*?font-family\s*=\s*["\'])[^"\']*?(["\'])',
                      rf"\g<1>{fam}\g<2>", text, flags=re.IGNORECASE)
        text = re.sub(r"(font-family\s*:\s*)[^;\"']+", rf"\g<1>{fam}", text, flags=re.IGNORECASE)

    # 角色继承：用 ET 解析一次，按文档序为每个元素算出角色（自身角色优先，否则继承最近祖先）
    role_index = None
    try:
        _, _root = iter_svg_elements(path_src)

        def _collect_roles(el, inherited, in_defs):
            own = _role_of(el)
            role = own or inherited
            tag = qname(el.tag).lower()
            if tag == "defs":
                in_defs = True
            role_index.setdefault(tag, []).append((role, in_defs))
            for ch in list(el):
                _collect_roles(ch, role, in_defs)

        role_index = {}
        _collect_roles(_root, None, False)
    except ET.ParseError:
        role_index = None  # 原图无法解析时不应用角色规则（apply 后验证会暴露）

    counters = {}

    def tag_edit(m):
        tagname = m.group(1).lower()
        tag = m.group(0)
        role, in_defs = None, False
        if role_index is not None:
            seq = role_index.get(tagname, [])
            i = counters.get(tagname, 0)
            if i < len(seq):
                role, in_defs = seq[i]
            counters[tagname] = i + 1

        def set_attr(tag, name, value):
            if re.search(name + r"\s*=", tag, flags=re.IGNORECASE):
                return re.sub(rf'({name}\s*=\s*["\'])[^"\']*?(["\'])',
                              rf"\g<1>{value}\g<2>", tag, flags=re.IGNORECASE)
            if tag.endswith("/>"):
                return tag[:-2] + f' {name}="{value}" />'
            return tag[:-1] + f' {name}="{value}">'

        is_text = tagname in ("text", "tspan", "textpath")
        is_geo = tagname in ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "g")
        if not in_defs:  # defs 模板（marker/渐变/复用路径）不做角色型编辑，颜色 remap 仍全局生效
            if is_text:
                size = style["typography"]["sizes"].get(role) if role else style["typography"]["sizes"].get("default")
                if size is not None:
                    tag = set_attr(tag, "font-size", f"{size}px")
                    stats["edits"] += 1
            if is_geo and role:
                width = style["strokes"].get(role)
                dash = style["dash_patterns"].get(role)
                if width is not None and role in ("frame", "axis", "data", "reference", "annotation"):
                    tag = set_attr(tag, "stroke-width", f"{width}")
                    stats["width_ops"].append(role)
                    stats["edits"] += 1
                if dash is not None and role in ("reference", "fit", "bounds"):
                    tag = set_attr(tag, "stroke-dasharray", str(dash))
                    stats["dash_ops"].append(role)
                    stats["edits"] += 1
        return tag

    for tagname in ("text", "tspan", "textPath", "path", "rect", "circle", "ellipse",
                    "line", "polyline", "polygon", "g"):
        text = re.sub(rf"<({tagname})\b[^>]*?/?>", tag_edit, text, flags=re.IGNORECASE)
    return text, stats


# ---------- DOM 重建（有素材替换时） ----------

def rebuild_transform(path_src, path_out, style, assets_map, base_dir, term_aliases):
    tree, root = iter_svg_elements(path_src)
    edits = {"edits": 0, "replaced_colors": {}, "substitutions": [], "font_ops": [], "width_ops": [], "dash_ops": []}

    def rep_color_value(v):
        c = norm_color(v)
        if c in style["remap"]:
            edits["edits"] += 1
            edits["replaced_colors"].setdefault(c, style["remap"][c])
            return str(style["remap"][c])
        return v

    for st_el in list(root.iter()):
        if qname(st_el.tag) == "style" and st_el.text:
            t = st_el.text
            for src, dst in style["remap"].items():
                if src.startswith("#") and len(src) == 7:
                    t = re.sub(re.escape(src), str(dst), t, flags=re.IGNORECASE)
            if style["typography"]["font_family"]:
                t = re.sub(r"(font-family\s*:\s*)[^;\"']+",
                           rf"\g<1>{style['typography']['font_family']}", t, flags=re.IGNORECASE)
            st_el.text = t

    if style["typography"]["font_family"]:
        root.set("font-family", style["typography"]["font_family"])
        edits["font_ops"].append("root-font-family")
        edits["edits"] += 1

    def _apply_style(el, inherited_role, in_defs):
        own = _role_of(el)
        role = own or inherited_role
        tag = qname(el.tag)
        if tag == "defs":
            in_defs = True
        is_text = tag in ("text", "tspan", "textPath")
        is_geo = tag in ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "g")
        for a in REMAP_ATTRS:
            v = el.get(a)
            if v and v.strip() and v.strip() != "none":
                nv = rep_color_value(v)
                if nv != v:
                    el.set(a, nv)
        st = el.get("style")
        if st:
            parts = []
            for part in st.split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip() in REMAP_ATTRS:
                        v = rep_color_value(v.strip())
                    part = f"{k.strip()}:{v}"
                parts.append(part)
            el.set("style", ";".join(parts))
        if not in_defs:  # defs 模板不做角色型编辑
            if is_text:
                size = style["typography"]["sizes"].get(role) if role else style["typography"]["sizes"].get("default")
                if size is not None:
                    el.set("font-size", f"{size}px")
                    edits["edits"] += 1
            if is_geo and role:
                width = style["strokes"].get(role)
                dash = style["dash_patterns"].get(role)
                if width is not None and role in ("frame", "axis", "data", "reference", "annotation"):
                    el.set("stroke-width", f"{width}")
                    edits["width_ops"].append(role)
                    edits["edits"] += 1
                if dash is not None and role in ("reference", "fit", "bounds"):
                    el.set("stroke-dasharray", str(dash))
                    edits["dash_ops"].append(role)
                    edits["edits"] += 1
        for ch in list(el):
            _apply_style(ch, role, in_defs)

    _apply_style(root, None, False)

    key_alias = {str(k).strip().lower(): str(k) for k in assets_map}
    key_alias.update({a.lower(): k for a, k in term_aliases.items() if k in assets_map})
    substituted = set()
    for el in list(root.iter()):
        if id(el) in substituted:
            continue
        hit_key = _match_key(el, key_alias)
        if not hit_key or hit_key in substituted:
            continue
        asset_file = assets_map[hit_key]
        asset_path = asset_file if os.path.isabs(asset_file) else os.path.join(base_dir, asset_file)
        ref = element_ref(el)
        if not os.path.exists(asset_path):
            edits["substitutions"].append({"key": hit_key, "ref": ref, "status": "asset_missing"})
            continue
        try:
            asset_tree = ET.parse(asset_path)
            asset_root = asset_tree.getroot()
        except ET.ParseError as e:
            edits["substitutions"].append({"key": hit_key, "ref": ref, "status": f"parse_error:{e}"})
            continue
        asset_group = ET.Element("g")
        asset_group.set("data-asset-key", hit_key)
        for child in list(asset_root):
            _recolor_tree(child, rep_color_value, style)
            asset_group.append(child)
        hint = _position_hint(el)
        vb = asset_root.get("viewBox")
        vb_w = vb_h = None
        if vb:
            try:
                vb_w, vb_h = float(vb.split()[2]), float(vb.split()[3])
            except (ValueError, IndexError):
                vb_w = vb_h = None
        tx, ty, s = hint.get("tx", 0.0), hint.get("ty", 0.0), hint.get("scale", 1.0)
        fit = style["placement"].get("mode") != "natural-size"
        if fit and hint.get("width") and hint.get("height") and vb_w and vb_h:
            sw, sh = hint["width"] / vb_w, hint["height"] / vb_h
            if style["placement"].get("preserve_aspect", True):
                s = min(sw, sh)
            else:
                s = (sw, sh)
            tx, ty = hint.get("x", 0.0), hint.get("y", 0.0)
        if isinstance(s, (float, int)):
            transform = f"translate({tx},{ty}) scale({s})"
        else:
            transform = f"translate({tx},{ty}) scale({s[0]},{s[1]})"
        asset_group.set("transform", transform)
        parent = root
        for anc in list(root.iter()):
            if el in list(anc):
                parent = anc
                break
        idx = list(parent).index(el)
        parent.remove(el)
        parent.insert(idx, asset_group)
        substituted.add(hit_key)
        substituted.add(id(asset_group))
        edits["substitutions"].append({
            "key": hit_key, "ref": ref, "status": "ok",
            "transform": transform, "asset_file": asset_file,
        })
        edits["edits"] += 1

    tree.write(path_out, encoding="utf-8", xml_declaration=True)
    return edits


def _recolor_tree(el, rep_color_value, style):
    for a in REMAP_ATTRS:
        v = el.get(a)
        if v and v.strip() and v.strip() != "none":
            nv = rep_color_value(v)
            if nv != v:
                el.set(a, nv)
    st = el.get("style")
    if st:
        parts = []
        for part in st.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                if k.strip() in REMAP_ATTRS:
                    v = rep_color_value(v.strip())
                part = f"{k.strip()}:{v}"
            parts.append(part)
        el.set("style", ";".join(parts))
    if style["typography"]["font_family"]:
        el.set("font-family", style["typography"]["font_family"])
    for child in list(el):
        _recolor_tree(child, rep_color_value, style)


# ------------------------------------------------------------------ PNG 预览

def probe_converters():
    probes = []
    try:
        import cairosvg  # noqa: F401
        probes.append("cairosvg")
    except ImportError:
        pass
    for name, cmd in [("rsvg-convert", ["rsvg-convert", "--version"]),
                      ("inkscape", ["inkscape", "--version"]),
                      ("magick", ["magick", "-version"]),
                      ("convert", ["convert", "-version"]),
                      ("chromium", ["chromium", "--version"])]:
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=10, check=False)
            out = (r.stdout + r.stderr).decode("utf-8", errors="ignore")
            if name in ("magick", "convert") and "imagemagick" not in out.lower():
                continue  # 排除 Windows 系统的 convert.exe 等同名程序
            if r.returncode == 0:
                probes.append(name)
        except (OSError, subprocess.SubprocessError):
            continue
    return probes


def render_png(svg_path, png_path, converter, background=None):
    if converter == "cairosvg":
        import cairosvg
        bg = background if background and background not in ("none", "transparent") else None
        cairosvg.svg2png(url=svg_path, write_to=png_path, background_color=bg, scale=2.0)
        return True
    if converter == "rsvg-convert":
        subprocess.run(["rsvg-convert", "-w", "2048", "-o", png_path, svg_path], check=True)
        return True
    if converter == "inkscape":
        subprocess.run(["inkscape", svg_path, "--export-type=png",
                        f"--export-filename={png_path}", "-w", "2048"], check=True)
        return True
    if converter in ("magick", "convert"):
        subprocess.run([converter, "-density", "144", svg_path, png_path], check=True)
        return True
    if converter == "chromium":
        subprocess.run(["chromium", "--headless", "--disable-gpu", "--no-sandbox",
                        f"--screenshot={png_path}", "--window-size=2048,2048",
                        "--hide-scrollbars", f"file://{os.path.abspath(svg_path)}"], check=True)
        return True
    return False


# ------------------------------------------------------------------ CLI

def _optional(path, label):
    if not path:
        return None
    if not os.path.exists(path):
        print(f"[warn] 未找到 {label}，跳过：{path}", file=sys.stderr)
        return None
    return path


def cmd_plan(args):
    fig_filter = [x.strip() for x in args.figures.split(",")] if args.figures else None
    style = _optional(args.style, "style.json")
    assets = _optional(args.assets, "assets_map.json")
    terms = _optional(args.terms, "terms.csv")
    plan = build_plan(args.inputs, style, assets, terms, fig_filter)
    os.makedirs(args.work, exist_ok=True)
    save_json(os.path.join(args.work, "plan.json"), plan)
    save_json(os.path.join(args.work, "style.canonical.json"), plan["style"])
    print(json.dumps({
        "status": "planned",
        "figures": len(plan["figures"]),
        "remap_rules": len(plan["style"]["remap"]),
        "assets": len(plan["assets_map"]),
        "warnings": plan["warnings"],
        "plan": os.path.join(args.work, "plan.json"),
    }, ensure_ascii=False, indent=2))


def cmd_apply(args):
    plan_path = os.path.join(args.work, "plan.json")
    if not os.path.exists(plan_path):
        print("先运行 plan", file=sys.stderr)
        sys.exit(2)
    plan = load_json(plan_path)
    overrides = load_json(args.overrides) if args.overrides and os.path.exists(args.overrides) else {}
    os.makedirs(args.figures_out, exist_ok=True)
    changes = {"schema_version": "unify-changes/1", "figures": []}
    for fig in plan["figures"]:
        src = fig["abs"]
        out_name = os.path.basename(fig["file"])
        out_path = os.path.join(args.figures_out, out_name)
        ov = overrides.get(fig["file"], {})
        needs_rebuild = fig["needs_rebuild"] or bool(ov.get("force_rebuild"))
        if needs_rebuild:
            edits = rebuild_transform(src, out_path, plan["style"], plan["assets_map"],
                                      os.path.dirname(os.path.abspath(src)), plan["term_aliases"])
            mode = "rebuild"
        else:
            text, edits = surgical_transform(src, plan["style"])
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(text)
            mode = "surgical"
        _, out_root = iter_svg_elements(out_path)
        text_hash_after, _ = text_content_hash(out_root)
        rec = {
            "input": fig["file"],
            "output": out_name,
            "mode": mode,
            "stats_before": fig["stats_before"],
            "stats_after": count_stats(out_root),
            "text_hash_before": fig["text_hash_before"],
            "text_hash_after": text_hash_after,
            "text_preserved": fig["text_hash_before"] == text_hash_after,
            "edits": edits,
        }
        changes["figures"].append(rec)
    save_json(os.path.join(args.work, "changes.json"), changes)
    print(json.dumps({"status": "applied", "figures": len(changes["figures"]),
                      "changes": os.path.join(args.work, "changes.json")},
                     ensure_ascii=False, indent=2))


def cmd_preview(args):
    os.makedirs(args.previews_out, exist_ok=True)
    converters = probe_converters()
    plan_path = os.path.join(args.work, "plan.json")
    background = None
    if os.path.exists(plan_path):
        plan = load_json(plan_path)
        background = plan["style"].get("palette", {}).get("background")
    results = []
    for name in sorted(os.listdir(args.figures)):
        if not name.lower().endswith(".svg"):
            continue
        src = os.path.join(args.figures, name)
        dst = os.path.join(args.previews_out, name[:-4] + ".png")
        if converters:
            try:
                ok = render_png(src, dst, converters[0], background)
            except Exception as e:
                ok = False
                results.append({"figure": name, "converter": converters[0], "ok": False, "error": str(e)})
                continue
            results.append({"figure": name, "converter": converters[0], "ok": bool(ok)})
        else:
            results.append({"figure": name, "converter": None, "ok": False})
    status = {
        "converters_detected": converters,
        "previews": results,
        "all_rendered": bool(results) and all(r["ok"] for r in results),
    }
    save_json(os.path.join(args.previews_out, "preview_status.json"), status)
    print(json.dumps(status, ensure_ascii=False, indent=2))


def cmd_export(args):
    plan_path = os.path.join(args.work, "plan.json")
    if not os.path.exists(plan_path):
        print("先运行 plan", file=sys.stderr)
        sys.exit(2)
    plan = load_json(plan_path)
    os.makedirs(args.output, exist_ok=True)
    asset_map_out = {"schema_version": "assets-map/1", "mappings": {}}
    for key, f in plan["assets_map"].items():
        entry = {"file": f}
        used_in, placeholders = [], []
        for fig in plan["figures"]:
            for p in fig["placeholders"]:
                if p["key"] == key:
                    used_in.append(fig["file"])
                    if p.get("ref"):
                        placeholders.append({"figure": fig["file"], "placeholder": p["ref"]})
        entry["used_in"] = used_in
        entry["placeholders"] = placeholders
        asset_map_out["mappings"][key] = entry
    save_json(os.path.join(args.output, "assets_map.json"), asset_map_out)
    style_out = copy.deepcopy(plan["style"])
    style_out["source"] = plan.get("style_source")
    save_json(os.path.join(args.output, "style.json"), style_out)
    print(json.dumps({
        "status": "exported",
        "assets_map": os.path.join(args.output, "assets_map.json"),
        "style_config": os.path.join(args.output, "style.json"),
    }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="系列图稿确定性风格统一管线")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="读取输入并生成变更计划")
    p.add_argument("--inputs", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--style", default=None)
    p.add_argument("--assets", default=None)
    p.add_argument("--terms", default=None)
    p.add_argument("--figures", default=None, help="逗号分隔的图稿相对路径过滤")

    p = sub.add_parser("apply", help="按计划产出统一后的 SVG")
    p.add_argument("--inputs", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--figures-out", required=True)
    p.add_argument("--overrides", default=None)

    p = sub.add_parser("preview", help="渲染 PNG 预览")
    p.add_argument("--figures", required=True)
    p.add_argument("--previews-out", required=True)
    p.add_argument("--work", default="")

    p = sub.add_parser("export", help="导出可复用配置")
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)

    args = ap.parse_args()
    if args.cmd == "plan":
        cmd_plan(args)
    elif args.cmd == "apply":
        cmd_apply(args)
    elif args.cmd == "preview":
        cmd_preview(args)
    elif args.cmd == "export":
        cmd_export(args)


if __name__ == "__main__":
    main()
