---
name: figure-series-style-unifier
description: 统一一组科研图稿（可编辑 SVG 系列图）的对象画法、图标、配色与字体。读取案例提供的 style.json / assets_map.json / terms.csv 等素材与样式规则，用确定性脚本重映射配色、字体、描边与虚线，按调色板为数据系列上色，把占位对象替换为指定素材并做术语标签归一，产出风格统一的 SVG 系列、PNG 预览、可复用的素材映射与样式配置及 result.json。适用于系列图风格统一、增补或替换图稿、素材复用类任务；不创作新科学内容，除案例术语表驱动的整条标签归一外不改动原图文本、路径数据、viewBox、方向与元素数量。
---

# 系列图风格统一（figure-series-style-unifier）

把一套图稿统一到同一套视觉规则下，且**只改表示层、不动科学内容**。流程是：读案例 → 一键管线 → 复核计划与验证 → 按合同交付。任何一步的产物都落盘，评审可复核。

## 0 铁律（违反即为失败）

1. **内容零改动**：不改任何 `d` 路径数据、`viewBox`、宽高、方向、非占位元素的 `transform`。文本仅有两类合法改动：案例 `assets_map.json` 指定的占位对象整体替换为素材（1 个占位 → 1 个素材组），以及术语表（terms.csv）驱动的**整条标签精确匹配**归一（逐条记录）。其余文本、标签、图例、数值一律不动。
2. **只按显式规则改样式**：只有 `style.json` 明确给出的 remap 配色、字体、字号、描边、虚线、系列配色分配（series_target/assign_series）、素材映射才被应用；未给出的维度保持原样。案例 `output_contract` 与 `task.md` 的规定优先于本 Skill 的默认值。
3. **不造假**：result.json、verification.json 只写实际发生的事实。素材缺失、转换器缺失、合同字段无法绑定都要如实写入 exceptions/status，绝不编造。
4. **不含凭证**：任何输出文件不得写入账号、密码、token、API Key。

## 1 读案例，建交付清单

先完整读取并理解：

- `/input/case.json`：`case_id`、输入文件位置、`output_contract`（**逐字段**抄下 required 字段名、类型、枚举、位置要求）、对保留内容的显式要求、是否需要 PNG 预览；
- `/input/task.md`（如存在）与 `environment/resources.yaml`：案例补充规则、可用工具与预算；
- 输入目录盘点：`ls -R /input`，确认图稿 SVG、`style.json`、`assets_map.json`、`terms.csv` 的实际路径。若文件名不同，以实际为准（显式传给 run_all）。

在 `/app/work/` 下记录：case_id、输入清单、合同必需字段列表、与本 Skill 假设不一致之处。若 `output_contract` 指定了输出文件名、目录或额外字段，必须逐字遵守。

## 2 一键管线（默认路径）

```sh
S=/skills/weekly-skill; W=/app/work; O=/app/output
python3 -B "$S/scripts/run_all.py" \
  --case /input/case.json --inputs /input --output "$O" --work "$W"
```

run_all 依次执行：plan → apply → preview → export → verify → result，并自动：

- 发现 style.json / assets_map.json / terms.csv（也可 `--style/--assets/--terms` 显式指定）；
- 按 case.json/task.md 是否提到 png/preview/预览 决定 `--require-png`；
- 无 SVG→PNG 转换器且合同要求 PNG 时，先 `pip install cairosvg` 再重试；
- 术语表标签归一默认 `auto`（有术语表且无素材映射时开启，可 `--normalize-labels on|off`）。

**必读输出中的复核要点**，特别是 plan 的 warnings：remap 键未命中、素材未匹配到占位符（`unmatched`）、素材文件缺失。需要人工纠正时：

- 写 `$W/overrides.json`（`{"<图稿>": {"force_rebuild": true}}`，格式见 [docs/GUIDE.md](docs/GUIDE.md)）后重跑 `apply` 及后续命令；
- 案例明确要求按顺序为数据系列上色、而 style.json 只给调色板时，重跑 `run_all --series-target data`（见 GUIDE §1.2）。

分步执行与本地复现命令见 [README.md](README.md)。

## 3 产出的东西

- `$O/figures/*.svg`：统一后的图稿（保留输入相对目录结构）；无素材替换的图走字节级手术式变换，有素材替换的图走 DOM 重建（占位对象 1:1 换素材组、带 `data-asset-key`、保留占位符原变换含旋转）；
- `$O/previews/*.png` + `preview_status.json`：PNG 预览与如实的状态记录；
- `$O/assets_map.json`：可复用素材映射（键 → 文件、用到的图、占位符清单）；
- `$O/style.json`：本批实际应用的可复用样式配置；
- `$O/verification.json`：内容保留 / 风格一致 / 素材使用 / 合同四类核验；
- `$O/result.json`：`case_id` + 标准字段 + 合同全部必需字段（缺失时 run_all 会报出，见 §5）。

## 4 验证与复核

`verification.json` 的 `issues` 必须为空（或每条都有案例许可的书面理由）：

- 文本哈希与「期望值」比对（期望=输入文本按术语归一后的值；素材替换造成的差异显式列出）；
- 元素/路径数、viewBox、宽高、字体、调色板外溢色、素材使用与替换状态；
- result.json 合同字段齐全、无 NaN/Infinity、所有引用文件真实存在。

单步重跑（排查时）：

```sh
python3 -B "$S/scripts/unify.py" report --work "$W" --output "$O"   # 人读摘要
python3 -B "$S/scripts/unify.py" apply --inputs /input --work "$W" --figures-out "$O/figures"
python3 -B "$S/scripts/deliver.py" verify --case /input/case.json --work "$W" --output "$O"
```

## 5 交付 result.json

result.json 由 `deliver.py result` 生成：标准字段 + 合同 required 字段，未绑定的字段按名称启发式绑定到真实产物（figures/assets_map/style/verification/preview 状态）。**run_all 结束时若报「合同字段缺失」**：

1. 逐字读 `case.json` 的 `output_contract`，为每个缺失字段写 `$W/bindings.json`（取值可用 `{"$from": "changes.figures.0"}` 引 work 目录 JSON、`{"$case": "..."}` 引 case.json，或字面值）；
2. `python3 -B "$S/scripts/deliver.py" result --case /input/case.json --work "$W" --output "$O" --bindings "$W/bindings.json"`；
3. 无法取到真实值的字段写 null 并在 exceptions 说明，不得编造。

交付前按 [docs/rubric.md](docs/rubric.md) 自检表逐项核对（对应平台四个评分维度）。

## 6 故障与预算

- **PNG 无法渲染**：pip 安装失败且环境无转换器时，如实写 `preview_unavailable_no_converter`；合同不强制时允许只交 SVG（exceptions 说明）。
- **占位符匹配失败/误配**：先读该图稿 XML，确认占位符标识属性；用 overrides 或直接改 `$W/plan.json` 的 placeholders 条目后重跑 apply。不要为了「凑齐素材」替换无关对象。
- **样式解析异常**：把 style.json 原样读一遍，按 [docs/GUIDE.md](docs/GUIDE.md) 的别名表手工映射到规范 schema 后改 `$W/plan.json` 的 style 段。
- **预算**：64 次模型请求 / 900 秒。整条管线确定性执行、一次 run_all 即可；复核 plan、处理 exceptions 才需要模型请求。批量跑命令、少往返。
- 详细规则、接口与示例见 [README.md](README.md) 与 [docs/GUIDE.md](docs/GUIDE.md)。
