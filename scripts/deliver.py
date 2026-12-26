#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deliver.py — 验证统一结果并组装 /app/output/result.json（纯标准库）。

子命令：
  verify   --case CASE_JSON --work WORK_DIR --output OUTPUT_DIR [--figures DIR] [--previews DIR]
           生成 OUTPUT_DIR/verification.json：
             * 内容保留核验（文本哈希、元素数、viewBox/宽高/方向、路径数）
             * 风格一致性核验（字体、调色板、描边/虚线约定的覆盖）
             * 素材使用核验（每个映射键的使用情况、替换状态）
             * 合同核验（result.json 必需字段齐备、文件真实存在）
  result   --case CASE_JSON --work WORK_DIR --output OUTPUT_DIR
           [--bindings FILE] [--required FIELD[,FIELD...]]
           组装 result.json：标准字段 + 案例 output_contract 要求的字段
           （bindings 中可用 {"$from": "path.to.value"} 从 work/ 下 JSON 取值，
             或 {"$case": "path"} 从 case.json 取值，其余为字面值）。
"""

import argparse
import copy
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

INK_LABEL = "{http://www.inkscape.org/namespaces/inkscape}label"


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


def _dig(obj, path):
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def resolve_binding(binding, work, case):
    if isinstance(binding, dict) and "$from" in binding:
        return _dig(work, binding["$from"])
    if isinstance(binding, dict) and "$case" in binding:
        return _dig(case, binding["$case"])
    return binding


def _find_required_contract(case):
    """尽力从 case.json 的 output_contract 中提取必需字段名。"""
    names = []
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        for k in ("required", "required_fields", "mandatory", "fields"):
            v = oc.get(k)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, str):
                        names.append(item)
                    elif isinstance(item, dict):
                        for kk in item:
                            names.append(kk)
            elif isinstance(v, dict):
                names.extend(v.keys())
        if "properties" in oc and isinstance(oc["properties"], dict):
            for k, spec in oc["properties"].items():
                if isinstance(spec, dict) and "optional" not in spec:
                    names.append(k)
        # 顶层 schema 键（非元信息）也可作为字段
        for k in oc:
            if k in ("required", "required_fields", "mandatory", "fields", "properties",
                     "type", "schema", "$schema", "description", "additionalProperties"):
                continue
            names.append(k)
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                names.append(item)
    elif isinstance(oc, str):
        names.append(oc)
    # 去重、保序
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _colors_of(root):
    attrs = ("fill", "stroke", "color", "stop-color", "flood-color", "background-color")
    colors = set()
    for el in root.iter():
        for a in attrs:
            v = el.get(a)
            if v and v.strip() and v.strip() not in ("none", ""):
                colors.add(v.strip().upper())
        st = el.get("style")
        if st:
            for part in st.split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip() in attrs:
                        colors.add(v.strip().upper())
    return colors


def _svg_meta(path):
    tree = ET.parse(path)
    root = tree.getroot()
    return {
        "viewBox": root.get("viewBox"),
        "width": root.get("width"),
        "height": root.get("height"),
        "font_family": root.get("font-family"),
        "elements": sum(1 for _ in root.iter()),
        "paths": sum(1 for el in root.iter() if qname(el.tag) == "path"),
        "text_elements": sum(1 for el in root.iter() if qname(el.tag) in ("text", "tspan", "textPath")),
    }


def cmd_verify(args):
    case = load_json(args.case)
    plan = load_json(os.path.join(args.work, "plan.json"))
    changes = load_json(os.path.join(args.work, "changes.json"))
    output = os.path.abspath(args.output)
    figures_dir = os.path.abspath(args.figures) if args.figures else os.path.join(output, "figures")
    previews_dir = os.path.abspath(args.previews) if args.previews else os.path.join(output, "previews")
    style = plan.get("style", {})
    issues = []

    # 1) 内容保留核验
    content = []
    for rec in changes.get("figures", []):
        meta = _svg_meta(os.path.join(figures_dir, rec["output"]))
        expected = rec.get("text_hash_expected")
        if expected is None:
            expected = rec["text_hash_before"]
        preserved = rec["text_hash_after"] == expected
        item = {
            "figure": rec["output"],
            "text_preserved": preserved,
            "elements_before": rec["stats_before"]["elements"],
            "elements_after": rec["stats_after"]["elements"],
            "paths_before": rec["stats_before"]["paths"],
            "paths_after": rec["stats_after"]["paths"],
            "mode": rec["mode"],
            "label_updates": rec.get("label_updates", []),
            "substitutions": [s for s in rec["edits"].get("substitutions", [])],
        }
        if not preserved:
            issues.append(f"{rec['output']} 文本内容哈希不一致（除素材替换/术语归一外不应发生；"
                          f"替换 {len(item['substitutions'])} 处、归一 {len(item['label_updates'])} 处）")
        content.append(item)

    # 2) 风格一致性核验
    style_checks = {"font_unified": True, "palette": [], "outliers": []}
    allowed = set()
    for src, dst in style.get("remap", {}).items():
        allowed.add(str(dst).upper())
    pal = style.get("palette", {})
    if pal.get("series"):
        allowed |= {str(c).upper() for c in pal["series"]}
    for key in ("reference", "annotation", "background"):
        v = pal.get(key)
        if v and v not in ("none", "transparent"):
            allowed.add(str(v).upper())
    # 素材文件自身的颜色属于已批准的素材设计，不算越界
    asset_colors = set()
    for key, spec in plan.get("assets_map", {}).items():
        base = os.path.dirname(os.path.abspath(plan.get("style_source") or "."))
        f = spec if os.path.isabs(spec) else os.path.join(base, spec)
        if os.path.exists(f):
            try:
                asset_colors |= _colors_of(ET.parse(f).getroot())
            except ET.ParseError:
                pass
    allowed |= asset_colors
    fonts = set()
    for rec in changes.get("figures", []):
        meta = _svg_meta(os.path.join(figures_dir, rec["output"]))
        fonts.add(meta["font_family"])
        root_colors = _colors_of(ET.parse(os.path.join(figures_dir, rec["output"])).getroot())
        if allowed:
            stray = {c for c in root_colors if c not in allowed and not c.startswith("URL(") and "GRADIENT" not in c}
            style_checks["outliers"].append({"figure": rec["output"], "colors": sorted(stray)})
    style_checks["fonts"] = sorted([f for f in fonts if f])
    if style.get("typography", {}).get("font_family") and len([f for f in fonts if f]) > 1:
        style_checks["font_unified"] = False
        issues.append("输出图稿间 font-family 不一致")
    style_checks["palette"] = sorted(allowed)
    style_checks["remap_applied"] = bool(any(rec["edits"].get("replaced_colors") for rec in changes.get("figures", [])))

    # 3) 素材使用核验
    asset_checks = {}
    for key, spec in plan.get("assets_map", {}).items():
        used = []
        statuses = []
        for rec in changes.get("figures", []):
            for s in rec["edits"].get("substitutions", []):
                if s["key"] == key:
                    used.append(rec["output"])
                    statuses.append(s["status"])
        asset_checks[key] = {"file": spec, "used_in": used, "statuses": statuses}
        if not used:
            issues.append(f"素材 {key} 未在任何图稿中使用")
        if any(st != "ok" for st in statuses):
            issues.append(f"素材 {key} 存在非 ok 替换状态: {sorted(set(statuses))}")

    # 4) 交付物存在性
    missing = []
    for rec in changes.get("figures", []):
        p = os.path.join(figures_dir, rec["output"])
        if not os.path.exists(p):
            missing.append(p)
    pv = os.path.join(previews_dir, "preview_status.json")
    png_ok = False
    if os.path.exists(pv):
        pvj = load_json(pv)
        png_ok = bool(pvj.get("all_rendered", False))
        if not png_ok and getattr(args, "require_png", False):
            issues.append("合同要求 PNG，但预览未全部渲染成功（见 preview_status.json）")
    elif getattr(args, "require_png", False):
        issues.append("合同要求 PNG，但 previews/preview_status.json 未生成")
    for m in missing:
        issues.append(f"缺失输出文件: {m}")

    # 5) 合同核验（result.json 尚不存在时只记录，不视为问题——按流程其后生成）
    contract_ok = None
    required = _find_required_contract(case)
    result_path = os.path.join(output, "result.json")
    if os.path.exists(result_path):
        result = load_json(result_path)
        contract_missing = [f for f in required if f not in result or result[f] is None]
        contract_ok = not contract_missing
        if contract_missing:
            issues.append(f"result.json 缺合同字段: {contract_missing}")

    verification = {
        "schema_version": "unify-verification/1",
        "case_id": case.get("case_id"),
        "content_preservation": content,
        "style_consistency": style_checks,
        "asset_usage": asset_checks,
        "preview_png_all_rendered": png_ok,
        "contract_required_fields": required,
        "contract_satisfied": contract_ok,
        "issues": issues,
        "status": "ok" if not issues else "partial",
    }
    save_json(os.path.join(output, "verification.json"), verification)
    print(json.dumps({"status": verification["status"], "issues": issues,
                      "verification": os.path.join(output, "verification.json")},
                     ensure_ascii=False, indent=2))


def cmd_result(args):
    case = load_json(args.case)
    work = {}
    for name in ("plan.json", "changes.json", "style.canonical.json"):
        p = os.path.join(args.work, name)
        if os.path.exists(p):
            work[name[:-5]] = load_json(p)
    output = os.path.abspath(args.output)
    bindings = load_json(args.bindings) if args.bindings and os.path.exists(args.bindings) else {}
    extra_required = [x.strip() for x in args.required.split(",")] if args.required else []

    changes = work.get("changes", {}).get("figures", [])
    figures = []
    for rec in changes:
        expected = rec.get("text_hash_expected") or rec["text_hash_before"]
        png = os.path.join("previews", rec["output"][:-4] + ".png")
        figures.append({
            "input": rec["input"],
            "output_svg": os.path.join("figures", rec["output"]),
            "preview_png": png if os.path.exists(os.path.join(output, png)) else None,
            "text_preserved": rec["text_hash_after"] == expected,
            "mode": rec["mode"],
        })
    verification = load_json(os.path.join(output, "verification.json")) if os.path.exists(
        os.path.join(output, "verification.json")) else {}
    assets_map_obj = load_json(os.path.join(output, "assets_map.json")) if os.path.exists(
        os.path.join(output, "assets_map.json")) else {}
    style_obj = load_json(os.path.join(output, "style.json")) if os.path.exists(
        os.path.join(output, "style.json")) else {}
    preview_status = load_json(os.path.join(output, "previews", "preview_status.json")) if os.path.exists(
        os.path.join(output, "previews", "preview_status.json")) else {}

    result = {
        "case_id": case.get("case_id"),
        "status": verification.get("status", "unknown"),
        "figures": figures,
        "assets_map": "assets_map.json",
        "style_config": "style.json",
        "verification": "verification.json",
        "exceptions": [i for i in verification.get("issues", [])],
    }
    if not os.path.exists(os.path.join(output, "assets_map.json")):
        result["exceptions"].append("assets_map.json 未导出（先运行 unify.py export）")
    if not os.path.exists(os.path.join(output, "style.json")):
        result["exceptions"].append("style.json 未导出（先运行 unify.py export）")

    # 合同字段：bindings 优先，其次案例字段，再按字段名启发式绑定真实产物
    term_updates = []
    for rec in changes:
        for u in rec.get("label_updates", []):
            term_updates.append({"figure": rec["output"], **u})
    term_norm_summary = {"count": sum(u.get("count", 0) for u in term_updates),
                         "updates": term_updates}

    def heuristic_bind(f):
        low = f.lower()
        if low in ("case_id", "caseid"):
            return case.get("case_id")
        if "status" in low:
            return result.get("status")
        if "figure" in low or "图" in low:
            return result.get("figures")
        if "term" in low or "label" in low or "normaliz" in low or "术语" in low or "标签" in low:
            return term_norm_summary
        if "asset" in low or "map" in low or "素材" in low:
            return assets_map_obj
        if "style" in low or "config" in low or "样式" in low:
            return style_obj
        if "verif" in low or "check" in low or "audit" in low or "核查" in low or "校验" in low:
            return verification
        if "preview" in low or "png" in low or "预览" in low:
            return preview_status
        if "exception" in low or "issue" in low or "异常" in low:
            return result.get("exceptions")
        if low in ("summary", "report", "报告"):
            return {"status": result.get("status"), "exceptions": result.get("exceptions")}
        return None

    for f in _find_required_contract(case) + extra_required:
        if f in result and result[f] is not None:
            continue
        b = bindings.get(f)
        if b is not None:
            result[f] = resolve_binding(b, work, case)
        elif f in case:
            result[f] = case[f]
        elif f in verification:
            result[f] = verification[f]
        else:
            hv = heuristic_bind(f)
            if hv is not None:
                result[f] = hv
    # bindings 中的自定义顶层字段
    for k, v in bindings.items():
        if k not in ("required", "artifacts", "template"):
            result[k] = resolve_binding(v, work, case)
    if "template" in bindings and isinstance(bindings["template"], dict):
        for k, v in bindings["template"].items():
            result[k] = resolve_binding(v, work, case)

    # 序列化安全检查：不允许 NaN/Infinity
    def _clean(o):
        if isinstance(o, dict):
            return {k: _clean(v) for k, v in o.items()}
        if isinstance(o, list):
            return [_clean(v) for v in o]
        if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
            return None
        return o

    save_json(os.path.join(output, "result.json"), _clean(result))
    missing = [f for f in _find_required_contract(case) + extra_required if f not in result or result[f] is None]
    print(json.dumps({
        "status": "ok" if not missing else "partial",
        "result": os.path.join(output, "result.json"),
        "contract_required": _find_required_contract(case) + extra_required,
        "missing_contract_fields": missing,
    }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="验证与 result.json 组装")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("verify", help="生成 verification.json")
    p.add_argument("--case", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--figures", default=None)
    p.add_argument("--previews", default=None)
    p.add_argument("--require-png", action="store_true",
                   help="合同要求 PNG 预览时开启（缺失/渲染失败记为问题）")

    p = sub.add_parser("result", help="组装 result.json")
    p.add_argument("--case", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--bindings", default=None)
    p.add_argument("--required", default=None)

    args = ap.parse_args()
    if args.cmd == "verify":
        cmd_verify(args)
    elif args.cmd == "result":
        cmd_result(args)


if __name__ == "__main__":
    main()
