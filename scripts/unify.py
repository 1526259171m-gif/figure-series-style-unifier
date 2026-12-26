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
    "palette": ["palette", "colors", "colours", "colorscheme", "series", "色板", "配色"],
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
    "assign_series": False,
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
            style["assign_series"] = True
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
        elif kn in ("assignseries", "autopalette", "assigncolors"):
            style["assign_series"] = bool(v)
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
    """解析素材映射：{占位键: 素材SVG路径}；兼容 {mappings|objects|assets: {...}} 与列表。
    返回 (mappings, placements)，placements 为 {图稿名: {键: 显式transform}}（可选）。
    placements 可位于顶层（与 mappings 并列）或某个键的值对象内。"""
    raw = load_json(path)
    mappings, placements = {}, {}
    if isinstance(raw, dict):
        # 顶层 placements：{"mappings": {...}, "placements": {"fig.svg": {key: transform}}}
        for pkey in ("placements", "placement"):
            pl = raw.get(pkey)
            if isinstance(pl, dict):
                for fig, spec in pl.items():
                    if isinstance(spec, dict):
                        for k, tr in spec.items():
                            placements.setdefault(str(fig), {})[str(k)] = str(tr)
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
                    pl = v.get("placements") or v.get("placement")
                    if isinstance(pl, dict):
                        for fig, tr in pl.items():
                            placements.setdefault(str(fig), {})[str(k)] = str(tr)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                k = item.get("key") or item.get("name") or item.get("id") or item.get("object")
                f = item.get("file") or item.get("path") or item.get("svg") or item.get("src")
                if k and f:
                    mappings[str(k)] = f
    return mappings, placements


def load_terms(path):
    """解析术语表，返回 (aliases, labels)：
    aliases: {别名(小写): 素材键}，用于占位符匹配；
    labels:  {别名(小写): 规范标签}，仅在启用标签归一（--normalize-labels）时按整条文本精确匹配替换。"""
    aliases, labels = {}, {}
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
        canon_cols = ["canonical", "canonical_label", "规范", "term", "label", "name", "en"]
        for row in reader:
            if not row:
                continue
            key = next((str(row[c]).strip() for c in key_cols if c in row and str(row.get(c, "")).strip()), None)
            if not key:
                continue
            canon = next((str(row[c]).strip() for c in canon_cols if c in row and str(row.get(c, "")).strip()), None) or key.strip()
            aliases[key.strip().lower()] = key.strip()
            labels[key.strip().lower()] = canon
            for c in alias_cols:
                v = str(row.get(c, "")).strip()
                if v:
                    aliases[v.lower()] = key.strip()
                    labels[v.lower()] = canon
    return aliases, labels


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
    assets_map, asset_placements = load_assets_map(assets_path) if assets_path else ({}, {})
    term_aliases, term_labels = load_terms(terms_path) if terms_path else ({}, {})
    # style.json 内嵌的素材映射与文件映射合并（文件优先）
    inline = style.get("asset_map")
    if isinstance(inline, dict):
        for k, v in inline.items():
            if isinstance(v, str) and k not in assets_map:
                assets_map[str(k)] = v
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
        "asset_placements": asset_placements,
        "term_aliases": term_aliases,
        "term_labels": term_labels,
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
        hint["transform"] = tr  # 完整保留原始变换（含 rotate/skew）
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


# ---------- 系列配色分配（仅当 style 显式声明 series_target / assign_series） ----------

def _series_predicate(style):
    """返回 (激活标志, 元素→True/False 判定函数)。"""
    target = style.get("series_target")
    assign = style.get("assign_series")
    if not assign and target is None:
        return False, None
    if target is None:
        target = "data"
    if isinstance(target, str):
        role = target.lower()
        return True, (lambda el: _role_of(el) == role)
    if isinstance(target, dict):
        roles = target.get("roles") or target.get("role")
        class_kw = target.get("class_contains") or target.get("class")
        if isinstance(roles, str):
            roles = [roles]
        roles = {str(r).lower() for r in roles} if roles else set()

        def pred(el):
            if roles and _role_of(el) in roles:
                return True
            if class_kw:
                hay = " ".join(attr_keys(el)).lower()
                if str(class_kw).lower() in hay:
                    return True
            return False

        return True, pred
    return False, None


def _plan_series_assignment(root, style):
    """按文档序给命中的几何元素分配系列色，返回 {(标签名小写, 该标签内序号): 颜色}。
    序号对「该标签名的全部元素」计数（含未命中者），保证与手术式正则游标对齐。"""
    active, pred = _series_predicate(style)
    if not active:
        return {}
    palette = [norm_color(c) for c in style.get("palette", {}).get("series", [])]
    if not palette:
        return {}
    geo = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "g")
    assignments, per_tag, series_i = {}, {}, 0
    for el in root.iter():
        tag = qname(el.tag)
        if tag not in geo:
            continue
        idx = per_tag.get(tag, 0)
        per_tag[tag] = idx + 1
        if pred(el):
            assignments[(tag.lower(), idx)] = palette[series_i % len(palette)]
            series_i += 1
    return assignments


def _placement_transform(hint, vb_w, vb_h, style, explicit=None):
    """素材组的放置变换。优先级：显式覆盖 > 占位框适配 > 原变换逐字保留 > translate/scale。"""
    if explicit:
        return str(explicit)
    tr = hint.get("transform")
    fit = style["placement"].get("mode") != "natural-size"
    if fit and not tr and hint.get("width") is not None and hint.get("height") is not None and vb_w and vb_h:
        sw, sh = hint["width"] / vb_w, hint["height"] / vb_h
        if style["placement"].get("preserve_aspect", True):
            s = min(sw, sh)
            ox = (hint["width"] - vb_w * s) / 2
            oy = (hint["height"] - vb_h * s) / 2
            return f"translate({hint.get('x', 0) + ox},{hint.get('y', 0) + oy}) scale({s})"
        return f"translate({hint.get('x', 0)},{hint.get('y', 0)}) scale({sw},{sh})"
    if tr:
        return tr
    if vb_w and vb_h and hint.get("cx") is not None and hint.get("cy") is not None:
        return f"translate({hint['cx'] - vb_w / 2},{hint['cy'] - vb_h / 2})"
    tx, ty, s = hint.get("tx", 0.0), hint.get("ty", 0.0), hint.get("scale", 1.0)
    return f"translate({tx},{ty}) scale({s})"


def _apply_label_normalization_surgical(text, labels):
    """按术语表对整条文本标签做精确匹配归一（不触碰其它内容）。返回 (text, updates)。"""
    updates = []
    if not labels:
        return text, updates
    for alias, canon in sorted(labels.items(), key=lambda x: -len(x[0])):
        if alias == canon.lower():
            continue
        pattern = re.compile(
            r"(<(?:" + "text|tspan" + r")\b[^>]*>)(\s*)" + re.escape(alias) + r"(\s*)(</(?:" + "text|tspan" + r")>)",
            flags=re.IGNORECASE)
        count = [0]

        def repl(m):
            count[0] += 1
            return m.group(1) + m.group(2) + canon + m.group(3) + m.group(4)

        text = pattern.sub(repl, text)
        if count[0]:
            updates.append({"alias": alias, "canonical": canon, "count": count[0]})
    return text, updates


# ---------- 外科手术式变换（无素材替换时：仅正则改属性，字节级保留其余） ----------

def surgical_transform(path_src, style, labels=None):
    with open(path_src, "r", encoding="utf-8") as f:
        text = f.read()
    stats = {"edits": 0, "replaced_colors": {}, "font_ops": [], "width_ops": [],
             "dash_ops": [], "series_assignments": [], "label_updates": []}

    if labels:
        text, label_updates = _apply_label_normalization_surgical(text, labels)
        stats["label_updates"] = label_updates
        stats["edits"] += len(label_updates)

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
    series_assign = {}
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
        series_assign = _plan_series_assignment(_root, style)
    except ET.ParseError:
        role_index = None  # 原图无法解析时不应用角色规则（apply 后验证会暴露）

    counters = {}

    def tag_edit(m):
        tagname = m.group(1).lower()
        tag = m.group(0)
        role, in_defs = None, False
        idx = None
        if role_index is not None:
            seq = role_index.get(tagname, [])
            i = counters.get(tagname, 0)
            if i < len(seq):
                role, in_defs = seq[i]
            idx = i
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
        # 系列配色分配：只替换已有的非 none、非 url() 引用颜色
        assign = series_assign.get((tagname, idx)) if idx is not None else None
        if assign is not None and not in_defs and is_geo:
            for attr in ("fill", "stroke"):
                m2 = re.search(attr + r"\s*=\s*([\"\'])([^\"\']*?)\1", tag, flags=re.IGNORECASE)
                if m2:
                    v = m2.group(2).strip()
                    if v.lower() not in ("none", "") and not v.lower().startswith("url("):
                        tag = set_attr(tag, attr, assign)
                        stats["series_assignments"].append(attr)
                        stats["edits"] += 1
                        break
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

def rebuild_transform(path_src, path_out, style, assets_map, base_dir, term_aliases,
                      term_labels=None, asset_placements=None, fig_file=None):
    tree, root = iter_svg_elements(path_src)
    edits = {"edits": 0, "replaced_colors": {}, "substitutions": [], "font_ops": [],
             "width_ops": [], "dash_ops": [], "series_assignments": [], "label_updates": []}
    active_series, series_pred = _series_predicate(style)
    palette = [norm_color(c) for c in style.get("palette", {}).get("series", [])] if active_series else []
    series_i = [0]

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
            # 系列配色分配（只替换已有的非 none、非 url() 引用颜色）
            if active_series and palette and is_geo and series_pred(el):
                for a in ("fill", "stroke"):
                    v = el.get(a)
                    if v and v.strip().lower() not in ("none", "") and not v.strip().lower().startswith("url("):
                        el.set(a, palette[series_i[0] % len(palette)])
                        series_i[0] += 1
                        edits["series_assignments"].append(a)
                        edits["edits"] += 1
                        break
            if is_text:
                size = style["typography"]["sizes"].get(role) if role else style["typography"]["sizes"].get("default")
                if size is not None:
                    el.set("font-size", f"{size}px")
                    edits["edits"] += 1
                # 标签术语归一：仅整条文本精确匹配（无子元素时）
                if term_labels and len(list(el)) == 0 and el.text:
                    t = el.text.strip()
                    canon = term_labels.get(t.lower())
                    if canon and canon.lower() != t.lower():
                        lead = el.text[:len(el.text) - len(el.text.lstrip())]
                        trail = el.text[len(el.text.rstrip()):]
                        el.text = lead + canon + trail
                        edits["label_updates"].append({"alias": t.lower(), "canonical": canon, "count": 1})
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
    # 放置覆盖的图稿键匹配：支持完整相对路径、仅文件名、以及正斜杠/反斜杠变体
    placements = {}
    if asset_placements and fig_file:
        cands = []
        for base in (fig_file, os.path.basename(str(fig_file))):
            cands += [str(base), str(base).replace("\\", "/")]
        for c in cands:
            if c in asset_placements:
                placements = asset_placements[c]
                break
            for k, v in asset_placements.items():
                if k.replace("\\", "/") == c:
                    placements = v
                    break
    replaced_ids = set()
    for el in list(root.iter()):
        if id(el) in replaced_ids:
            continue
        hit_key = _match_key(el, key_alias)
        if not hit_key:
            continue
        asset_file = assets_map[hit_key]
        asset_path = asset_file if os.path.isabs(asset_file) else os.path.join(base_dir, asset_file)
        ref = element_ref(el)
        if not os.path.exists(asset_path):
            edits["substitutions"].append({"key": hit_key, "ref": ref, "status": "asset_missing"})
            replaced_ids.add(id(el))
            continue
        try:
            asset_tree = ET.parse(asset_path)
            asset_root = asset_tree.getroot()
        except ET.ParseError as e:
            edits["substitutions"].append({"key": hit_key, "ref": ref, "status": f"parse_error:{e}"})
            replaced_ids.add(id(el))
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
        transform = _placement_transform(hint, vb_w, vb_h, style, placements.get(hit_key))
        asset_group.set("transform", transform)
        parent = root
        for anc in list(root.iter()):
            if el in list(anc):
                parent = anc
                break
        idx = list(parent).index(el)
        parent.remove(el)
        parent.insert(idx, asset_group)
        replaced_ids.add(id(el))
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
    # 标签归一策略：on 强制 / off 关闭 / auto=有术语表且无素材映射时开启
    labels_mode = args.normalize_labels or "auto"
    term_labels = plan.get("term_labels") or {}
    if labels_mode == "auto":
        labels_on = bool(term_labels) and not plan.get("assets_map")
    else:
        labels_on = (labels_mode == "on") and bool(term_labels)
    # 图稿输出保留输入目录的相对结构（公共父目录以下）
    abs_list = [os.path.abspath(f["abs"]) for f in plan["figures"]] or [os.path.abspath(plan["input_dir"])]
    common = os.path.commonpath(abs_list)
    if os.path.isfile(common):
        common = os.path.dirname(common)  # 单图稿时 commonpath 返回文件本身
    for fig in plan["figures"]:
        src = fig["abs"]
        rel_out = os.path.relpath(os.path.abspath(src), common).replace("\\", "/")
        out_path = os.path.join(args.figures_out, rel_out)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        ov = overrides.get(fig["file"], {})
        needs_rebuild = fig["needs_rebuild"] or bool(ov.get("force_rebuild"))
        if needs_rebuild:
            edits = rebuild_transform(src, out_path, plan["style"], plan["assets_map"],
                                      os.path.dirname(os.path.abspath(src)), plan["term_aliases"],
                                      term_labels=term_labels if labels_on else None,
                                      asset_placements=plan.get("asset_placements"),
                                      fig_file=fig["file"])
            mode = "rebuild"
        else:
            text, edits = surgical_transform(src, plan["style"], term_labels if labels_on else None)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(text)
            mode = "surgical"
            # 手术模式产出若解析失败，自动回退到 DOM 重建（无素材替换）
            try:
                ET.parse(out_path)
            except ET.ParseError as e:
                edits = rebuild_transform(src, out_path, plan["style"], {}, os.path.dirname(src),
                                          {}, term_labels=term_labels if labels_on else None)
                edits.setdefault("fallback_reason", str(e))
                mode = "rebuild-fallback"
        _, out_root = iter_svg_elements(out_path)
        text_hash_after, _ = text_content_hash(out_root)
        # 期望文本哈希：手术模式=输入文本按标签归一后的哈希；重建模式=输入哈希
        # （占位符内 <title>/<desc> 随替换移除属预期差异，verification 会显式报告）
        text_hash_expected = fig["text_hash_before"]
        if mode == "surgical":
            _, src_root = iter_svg_elements(src)
            src_texts = _texts_of(src_root)[0]
            expected_texts = src_texts
            if labels_on and term_labels:
                expected_texts = [term_labels.get(t.strip().lower(), t) for t in src_texts]
            text_hash_expected = sha256_text("\n".join(expected_texts))
        rec = {
            "input": fig["file"],
            "output": rel_out,
            "mode": mode,
            "stats_before": fig["stats_before"],
            "stats_after": count_stats(out_root),
            "text_hash_before": fig["text_hash_before"],
            "text_hash_expected": text_hash_expected,
            "text_hash_after": text_hash_after,
            "text_preserved": text_hash_after == text_hash_expected,
            "label_updates": edits.get("label_updates", []),
            "edits": edits,
        }
        changes["figures"].append(rec)
    save_json(os.path.join(args.work, "changes.json"), changes)
    print(json.dumps({"status": "applied", "figures": len(changes["figures"]),
                      "changes": os.path.join(args.work, "changes.json")},
                     ensure_ascii=False, indent=2))


def _texts_of(root):
    texts = []
    for el in root.iter():
        if qname(el.tag) in ("text", "tspan", "textPath", "title", "desc"):
            t = (el.text or "").strip()
            if t:
                texts.append(t)
    return texts, len(texts)


def cmd_preview(args):
    os.makedirs(args.previews_out, exist_ok=True)
    converters = probe_converters()
    plan_path = os.path.join(args.work, "plan.json")
    background = None
    if os.path.exists(plan_path):
        plan = load_json(plan_path)
        background = plan["style"].get("palette", {}).get("background")
    results = []
    for root, _dirs, files in os.walk(args.figures):
        for name in sorted(files):
            if not name.lower().endswith(".svg"):
                continue
            rel = os.path.relpath(os.path.join(root, name), args.figures)
            src = os.path.join(args.figures, rel)
            dst = os.path.join(args.previews_out, rel[:-4] + ".png")
            os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
            if converters:
                try:
                    ok = render_png(src, dst, converters[0], background)
                    results.append({"figure": rel.replace("\\", "/"), "converter": converters[0], "ok": bool(ok)})
                except Exception as e:
                    results.append({"figure": rel.replace("\\", "/"), "converter": converters[0], "ok": False, "error": str(e)})
            else:
                results.append({"figure": rel.replace("\\", "/"), "converter": None, "ok": False})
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
    p.add_argument("--normalize-labels", default="auto",
                   choices=["auto", "on", "off"],
                   help="术语表标签归一：auto=有术语表且无素材映射时开启")

    p = sub.add_parser("preview", help="渲染 PNG 预览")
    p.add_argument("--figures", required=True)
    p.add_argument("--previews-out", required=True)
    p.add_argument("--work", default="")

    p = sub.add_parser("export", help="导出可复用配置")
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)

    p = sub.add_parser("report", help="人类可读的工作进度摘要")
    p.add_argument("--work", required=True)
    p.add_argument("--output", default=None)

    args = ap.parse_args()
    if args.cmd == "plan":
        cmd_plan(args)
    elif args.cmd == "apply":
        cmd_apply(args)
    elif args.cmd == "preview":
        cmd_preview(args)
    elif args.cmd == "export":
        cmd_export(args)
    elif args.cmd == "report":
        cmd_report(args)


def cmd_report(args):
    plan_path = os.path.join(args.work, "plan.json")
    changes_path = os.path.join(args.work, "changes.json")
    lines = []
    if os.path.exists(plan_path):
        plan = load_json(plan_path)
        lines.append(f"[plan] 图稿 {len(plan['figures'])} 张；remap {len(plan['style'].get('remap', {}))} 条；"
                     f"素材 {len(plan['assets_map'])} 个；术语别名 {len(plan.get('term_aliases', {}))} 条")
        for w_ in plan.get("warnings", []):
            lines.append(f"[warn] {w_}")
        for fig in plan["figures"]:
            ph = [p for p in fig["placeholders"] if not p.get("unmatched")]
            un = [p for p in fig["placeholders"] if p.get("unmatched")]
            lines.append(f"[plan] {fig['file']}: remap命中 {len(fig['remap_hits'])}，"
                         f"占位符匹配 {len(ph)}（{', '.join(p['key'] for p in ph)}），"
                         + (f"未匹配素材 {', '.join(p['key'] for p in un)}" if un else ""))
        if plan["style"].get("assign_series"):
            lines.append(f"[plan] 系列配色分配已启用（target={plan['style'].get('series_target')}）")
        if plan.get("term_labels") and plan["style"].get("assign_series") is None:
            lines.append(f"[plan] 术语表可做标签归一（{len(plan['term_labels'])} 条）")
    if os.path.exists(changes_path):
        ch = load_json(changes_path)
        for f in ch["figures"]:
            subs = len(f["edits"].get("substitutions", []))
            labels = len(f["edits"].get("label_updates", []))
            series = len(f["edits"].get("series_assignments", []))
            lines.append(f"[done] {f['input']} -> {f['output']} [{f['mode']}] 文本保留={f['text_preserved']}"
                         f"（元素 {f['stats_before']['elements']}->{f['stats_after']['elements']}，"
                         f"替换 {subs}，标签归一 {labels}，系列配色 {series}）")
    if os.path.exists(os.path.join(args.output or "", "verification.json")):
        v = load_json(os.path.join(args.output, "verification.json"))
        for i in v.get("issues", []):
            lines.append(f"[issue] {i}")
        lines.append(f"[verify] {v.get('status')}")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
