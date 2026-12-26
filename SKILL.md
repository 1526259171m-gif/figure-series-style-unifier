---
name: figure-series-style-unifier
description: 统一一组科研图稿（可编辑 SVG 系列图）的对象画法、图标、配色与字体。读取案例提供的 style.json / assets_map.json / terms.csv 等素材与样式规则，用确定性脚本重映射配色、字体、描边与虚线，并把占位对象替换为指定素材，产出风格统一的 SVG 系列、PNG 预览、可复用的素材映射与样式配置及 result.json。适用于系列图风格统一、增补或替换图稿、素材复用类任务；不创作新科学内容，不改动原图文本、路径数据、viewBox、方向与元素数量。
---

# 系列图风格统一（figure-series-style-unifier）

把一套图稿统一到同一套视觉规则下，且**只改表示层、不动科学内容**。流程是：读案例 → 生成变更计划（可审、可覆盖）→ 确定性应用 → 验证 → 按合同交付。任何一步的产物都落盘，评审可复核。

## 0 铁律（违反即为失败）

1. **内容零改动**：不重写任何文本（标签、标题、图例、数值）、不改任何 `d` 路径数据、不改 `viewBox`/宽高/方向/非占位元素的 `transform`。唯一的元素替换发生在案例明确给的 `assets_map.json` 指定的占位对象上（1 个占位 → 1 个素材组，并在报告中记录）。
2. **只按显式规则改样式**：只有 `style.json` 明确给出的 remap 配色、字体、字号、描边、虚线、素材映射才被应用；未给出的维度保持原样。案例 `output_contract` 与 `task.md` 的规定优先于本 Skill 的默认值。
3. **不造假**：result.json、verification.json 只写实际发生的事实。素材缺失、转换器缺失、合同字段无法绑定都要如实写入 exceptions/status，绝不编造。
4. **不含凭证**：任何输出文件不得写入账号、密码、token、API Key。

## 1 读案例，建交付清单

先完整读取并理解：

- `/input/case.json`：`case_id`、输入文件位置、`output_contract`（逐字段抄下 required 字段名、类型、枚举、位置要求）、对保留内容的显式要求；
- `/input/task.md`（如存在）与 `environment/resources.yaml`：案例补充规则、可用工具与预算；
- 输入目录盘点：`ls -R /input`，确认图稿 SVG、`style.json`、`assets_map.json`、`terms.csv` 的实际路径。若文件名不同，以实际为准。

在 `/app/work/` 下记录：case_id、输入清单、合同必需字段列表、与本 Skill 假设不一致之处。若 `output_contract` 指定了输出文件名、目录或额外字段，必须逐字遵守（必要时用 `deliver.py result --required` 与 bindings 适配）。

## 2 计划：先算后改

设 `S=/skills/weekly-skill`，`W=/app/work`，`O=/app/output`：

```sh
mkdir -p "$W" "$O"
python3 -B "$S/scripts/unify.py" plan \
  --inputs /input \
  --style  /input/inputs/series/style.json \
  --assets /input/inputs/series/assets_map.json \
  --terms  /input/inputs/series/terms.csv \
  --work "$W"
```

（路径按 §1 实际盘点调整；不存在的文件省略对应参数。）`plan` 会扫描每张图稿：

- 收集用色与 remap 命中、文本哈希、元素/路径数（基线）；
- 按 id/class/data-role/data-name/data-asset/aria-label/inkscape:label/<title> 文本（以及 `terms.csv` 别名）匹配素材占位符；
- 输出 `$W/plan.json` 与 `$W/style.canonical.json`。

**必须人工复核 plan.json**：

- 每个 remap 键是否命中、命中数是否合理；未命中的 remap 键会列在 warnings；
- 每个素材键是否匹配到占位符；`unmatched: true` 表示该素材在本图中未找到占位符；
- 占位符识别错误（把数据元素误当占位符，或漏配）时，写 `$W/overrides.json` 纠正（格式见 [docs/GUIDE.md](docs/GUIDE.md)），或在案例允许时直接改 plan。**未经复核不许 apply**。

## 3 应用与导出

```sh
python3 -B "$S/scripts/unify.py" apply \
  --inputs /input --work "$W" --figures-out "$O/figures" \
  --overrides "$W/overrides.json"        # 无 overrides 可省略
python3 -B "$S/scripts/unify.py" preview \
  --figures "$O/figures" --previews-out "$O/previews" --work "$W"
python3 -B "$S/scripts/unify.py" export --work "$W" --output "$O"
```

- 无素材替换的图稿走**外科手术式**变换（只改目标属性，其余字节原样保留）；有素材替换的图稿走 DOM 重建（替换点外内容语义不变）。
- 变更记录在 `$W/changes.json`：每张图的文本哈希前后对比、元素数、替换明细。
- `preview` 自动探测 cairosvg / rsvg-convert / inkscape / magick / chromium；若案例合同**要求** PNG 而环境没有转换器，依次尝试 `pip install cairosvg`（失败也如实记录），再不行就在 result.json 写明 `preview_unavailable_no_converter`。
- `export` 产出**可复用**的 `$O/assets_map.json`（每个素材键 → 文件、用到的图、占位符）与 `$O/style.json`（本批实际应用的统一样式配置），供新增/替换图稿直接沿用。

## 4 验证

```sh
python3 -B "$S/scripts/deliver.py" verify \
  --case /input/case.json --work "$W" --output "$O"
```

逐项看 `$O/verification.json` 的 `issues`：

- 文本哈希不一致、元素数变化（替换点外）→ 回查 changes.json 定位，只允许素材替换造成的差异；
- 字体不统一、调色板外溢色 → 检查 style.json 是否被正确解析（别名表见 GUIDE）；
- 素材未使用 / 替换状态非 ok → 回查占位符匹配与素材文件路径；
- 合同字段缺失 → 见 §5。

**只有 issues 为空（或每一条都能给出案例许可的书面理由）才进入交付。**

## 5 交付 result.json

先逐字读 `case.json` 的 `output_contract`，把每个 required 字段的取值来源写进 `$W/bindings.json`（可引用 `$W/plan.json`、`$W/changes.json`、`$W/verification.json` 中的真实值，用 `{"$from": "路径"}`；也可用 `{"$case": "路径"}` 取 case.json 值）。然后：

```sh
python3 -B "$S/scripts/deliver.py" result \
  --case /input/case.json --work "$W" --output "$O" \
  --bindings "$W/bindings.json" [--required FIELD1,FIELD2,...]
```

result.json 的标准字段：`case_id`、`status`、`figures`（每张图的 input/output_svg/preview_png/text_preserved/mode）、`assets_map`、`style_config`、`verification`、`exceptions`，外加合同要求的全部字段。交付前逐项核对：

- result.json 可解析、无 NaN/Infinity、required 字段全部非空；
- figures/previews/assets_map.json/style.json/verification.json 真实存在且路径正确；
- 每张图都交付（不多不少），PNG 与 SVG 一一对应（合同要求时）；
- 自检表：按 [docs/rubric.md](docs/rubric.md) 过一遍四个评分维度。

## 6 故障与预算

- **PNG 无法渲染**：如实报告而非跳过；合同不强制时允许只交 SVG（在 exceptions 说明）。
- **占位符匹配失败**：先读该图稿 XML，确认占位符的标识属性；用 overrides 指定精确元素，不要为了“凑齐素材”去替换无关对象。
- **样式解析异常**：把 style.json 原样读一遍，按 [docs/GUIDE.md](docs/GUIDE.md) 的别名表手工映射到规范 schema 后写 `$W/plan.json` 的 style 段。
- **预算**：64 次模型请求 / 900 秒。本管线全部脚本确定性执行，正常一次通过；复核 plan、处理 exceptions 才需要模型请求。批量跑命令、少往返。
- 详细规则、接口与示例见 [README.md](README.md) 与 [docs/GUIDE.md](docs/GUIDE.md)。
