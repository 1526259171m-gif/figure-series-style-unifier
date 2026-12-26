#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_all.py — 系列图风格统一的一键管线（纯标准库）。

用法（运行时）：
  python3 -B /skills/weekly-skill/scripts/run_all.py \
      --case /input/case.json [--inputs /input] [--output /app/output] [--work /app/work]

按顺序执行：plan → apply → preview → export → verify → result，
并在最后打印复核要点与 result.json 的合同完整性检查结果。
可选：--style/--assets/--terms/--figures 指定具体文件；--normalize-labels auto|on|off；
--series-target ROLE 启用系列配色分配；--require-png 强制 PNG 要求（默认按 case.json/task.md 自动判断）。
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
UNIFY = os.path.join(HERE, "unify.py")
DELIVER = os.path.join(HERE, "deliver.py")


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def run(args, **kw):
    r = subprocess.run([sys.executable, "-B"] + args, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, **kw)
    if r.returncode != 0:
        print(f"[run_all] 命令失败 (exit {r.returncode}): {' '.join(args)}")
        print(r.stdout[-2000:])
        sys.exit(r.returncode)
    return r.stdout


def _optional(path, label):
    if not path:
        return []
    if not os.path.exists(path):
        print(f"[run_all] 提示：未找到 {label}，跳过：{path}")
        return []
    return [path]


def main():
    ap = argparse.ArgumentParser(description="系列图风格统一一键管线")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--inputs", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--style", default=None)
    ap.add_argument("--assets", default=None)
    ap.add_argument("--terms", default=None)
    ap.add_argument("--figures", default=None)
    ap.add_argument("--normalize-labels", default="auto", choices=["auto", "on", "off"])
    ap.add_argument("--series-target", default=None)
    ap.add_argument("--require-png", default=None, choices=["yes", "no"])
    ap.add_argument("--skip-preview", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)

    case = load_json(args.case)
    case_id = case.get("case_id", "")
    print(f"[run_all] case_id={case_id}  inputs={args.inputs}")

    # 自动判断是否要求 PNG：case.json / task.md 文本中出现 png / preview / 预览
    require_png = args.require_png == "yes"
    if args.require_png is None:
        blob = json.dumps(case, ensure_ascii=False)
        task_md = os.path.join(os.path.dirname(args.case), "task.md")
        if os.path.exists(task_md):
            with open(task_md, "r", encoding="utf-8-sig") as f:
                blob += f.read()
        require_png = bool(re.search(r"png|preview|预览|位图", blob, flags=re.IGNORECASE))
    print(f"[run_all] require_png={require_png}")

    # 自动发现 style/assets/terms（未显式指定时）
    style_args = _optional(args.style, "style.json")
    assets_args = _optional(args.assets, "assets_map.json")
    terms_args = _optional(args.terms, "terms.csv")
    if not style_args or not assets_args or not terms_args:
        cand = {}
        for root, _dirs, files in os.walk(args.inputs):
            for name in files:
                low = name.lower()
                if low == "style.json" and "style" not in cand:
                    cand["style"] = os.path.join(root, name)
                elif low in ("assets_map.json", "asset_map.json", "assets.json") and "assets" not in cand:
                    cand["assets"] = os.path.join(root, name)
                elif low in ("terms.csv", "term.csv", "terms.tsv") and "terms" not in cand:
                    cand["terms"] = os.path.join(root, name)
        if not style_args and cand.get("style"):
            style_args = [cand["style"]]
        if not assets_args and cand.get("assets"):
            assets_args = [cand["assets"]]
        if not terms_args and cand.get("terms"):
            terms_args = [cand["terms"]]

    plan_cmd = [UNIFY, "plan", "--inputs", args.inputs, "--work", args.work]
    plan_cmd += ["--style"] + style_args if style_args else []
    plan_cmd += ["--assets"] + assets_args if assets_args else []
    plan_cmd += ["--terms"] + terms_args if terms_args else []
    if args.figures:
        plan_cmd += ["--figures", args.figures]
    out = run(plan_cmd)
    print(out)

    # 计划复核提示
    plan = load_json(os.path.join(args.work, "plan.json"))
    if not plan["figures"]:
        print("[run_all] 计划中没有图稿，检查 --inputs 路径后重试")
        sys.exit(2)
    # 系列配色：case 文本提到 palette/配色 且 style 有调色板但无 remap 时给出提示
    if args.series_target:
        style_json = os.path.join(args.work, "style.canonical.json")
        st = load_json(style_json)
        st["series_target"] = args.series_target
        st["assign_series"] = True
        with open(style_json, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        print(f"[run_all] 已启用系列配色分配（target={args.series_target}）")
    elif not plan["style"].get("assign_series") and plan["style"].get("palette", {}).get("series") \
            and not plan["style"].get("remap"):
        print("[run_all] 注意：style.json 只给了调色板而没有显式 remap；若案例要求按顺序为数据系列上色，"
              "请用 --series-target data 重跑")

    apply_cmd = [UNIFY, "apply", "--inputs", args.inputs, "--work", args.work,
                 "--figures-out", os.path.join(args.output, "figures"),
                 "--normalize-labels", args.normalize_labels]
    if os.path.exists(os.path.join(args.work, "overrides.json")):
        apply_cmd += ["--overrides", os.path.join(args.work, "overrides.json")]
    out = run(apply_cmd)
    print(out)

    # PNG 预览：先探测转换器；合同要求且没有转换器时尝试 pip 安装 cairosvg 后重探测
    preview_args = [UNIFY, "preview", "--figures", os.path.join(args.output, "figures"),
                    "--previews-out", os.path.join(args.output, "previews"),
                    "--work", args.work]
    if args.skip_preview:
        print("[run_all] 跳过 PNG 预览")
    else:
        out = run(preview_args)
        print(out)
        status = json.loads(out)
        if require_png and not status.get("all_rendered"):
            if not status.get("converters_detected"):
                print("[run_all] 无 SVG→PNG 转换器，尝试 pip 安装 cairosvg …")
                subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "cairosvg"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=240)
            out = run(preview_args)
            print(out)

    out = run([UNIFY, "export", "--work", args.work, "--output", args.output])
    print(out)

    verify_cmd = [DELIVER, "verify", "--case", args.case, "--work", args.work, "--output", args.output]
    if require_png:
        verify_cmd.append("--require-png")
    out = run(verify_cmd)
    print(out)

    out = run([DELIVER, "result", "--case", args.case, "--work", args.work, "--output", args.output])
    print(out)
    res = json.loads(out)
    if res.get("missing_contract_fields"):
        print(f"[run_all] 合同字段缺失：{res['missing_contract_fields']}。"
              "请读 case.json 的 output_contract，用 --required 与 bindings 补齐后重跑 deliver.py result。")
        sys.exit(3)

    print(f"[run_all] 完成。产物在 {args.output}（figures/、previews/、assets_map.json、style.json、verification.json、result.json）")
    print(f"[run_all] 复核要点：")
    print("  1. 读 verification.json 的 issues 是否为空（空=通过）。")
    print("  2. 读 result.json，确认 figures 与合同字段全部非空。")
    print("  3. 计划中的 warnings 是否都已处理或有书面理由。")


if __name__ == "__main__":
    main()
