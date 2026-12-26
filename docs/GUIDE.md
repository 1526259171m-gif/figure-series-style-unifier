# 详细规则与故障手册（GUIDE）

本文档是 SKILL.md 的细则补充。运行时代理不必通读，遇到异常时按需查阅对应小节。

## 1 规范样式 schema（unified-style/1）

脚本把任何形态的 style.json 归一化到以下结构；**值为 null 的维度 = 不动作**（保持原图原样）。

| 类别 | 键 | 含义 | 不写时的行为 |
|---|---|---|---|
| palette | `series` | 数据系列色（列表） | 不主动重排系列颜色 |
| palette | `reference` / `annotation` / `background` | 参考线色 / 标注色 / 画布底色 | 不动 |
| typography | `font_family` | 全系列统一字体 | 不改字体 |
| typography | `sizes.title/label/tick/annotation/default` | 按元素角色设定的字号（数值=px） | 不改字号 |
| strokes | `frame/axis/data/reference/annotation` | 按角色设定的描边宽 | 不改描边 |
| dash_patterns | `reference/fit/bounds` | 按角色设定的虚线样式（如 "4,3"） | 不动 |
| markers / icon_style | 形状、尺寸、图标描边等 | 预留字段，当前版本仅透传 | 不动 |
| remap | `{旧色: 新色}` | 显式颜色替换 | 不改颜色 |
| font_map | `{旧字体: 新字体}` | 显式字体名替换 | 不改 |
| placement | `mode: fit-bbox|natural-size`，`preserve_aspect` | 素材放入占位框的方式 | fit-bbox + 保持宽高比 |
| series_target / assign_series | 系列配色分配（见 §1.2） | 显式声明才启用 | 不分配 |
| asset_map | style.json 内嵌素材映射 | 与 assets_map.json 合并（文件优先） | — |

### 1.1 输入键别名（自动识别）

脚本对键名做「去非字母数字后小写」比较，以下同义键均可：

- palette ← colors/colours/colorscheme/series/色板/配色
- typography ← fonts/font/typeface/字体
- strokes ← strokewidths/linewidths/描边/线宽
- dash_patterns ← dashes/dash/虚线
- remap ← colorreplace/colorremap/replacements/颜色替换/映射
- asset_map ← assets/objects/materials/素材/素材映射
- background ← bg/背景
- placement ← fitmode/放置
- series_target ← seriestarget/applyto/系列配色

扁平键 `font_family`、`font_size`、`bgcolor`、`assign_series`/`auto_palette`/`assign_colors` 也直接识别；remap 允许 `[{from,to}]` 列表形式。颜色写法兼容 `#RGB`、`#RRGGBB`、`#RRGGBBAA`、`rgb()/rgba()` 与常用英文色名，比较时统一为 `#RRGGBB` 大写。无法解析的维度按「不动作」处理并在 plan warnings 中说明。

### 1.2 系列配色分配（series_target / assign_series）

只有 style.json **显式**给出 `series_target`（或 `assign_series: true`）时才启用：按每张图的文档顺序，把 `palette.series` 的颜色循环赋给命中的几何元素，只替换已有的、非 `none`、非 `url()` 引用的 `fill`（无 fill 则 `stroke`）。

- `"series_target": "data"` → 命中角色为 data 的元素（id/class 含 series/curve/data 等关键词）；
- `"series_target": {"roles": ["data"], "class_contains": "bar"}` → 命中角色在列表内、或 class 含指定子串的元素；
- 未写 target 只写 `assign_series: true` → 默认目标 `data`。

命令行等价：`unify.py plan` 后重跑 `apply` 前把 `$W/plan.json` 的 style 段设置如上；或 `run_all.py --series-target data`。分配记录在 changes.json 的 `series_assignments`。

## 2 素材映射（assets_map.json）

标准形态：

```json
{"mappings": {"sample_tube": "sample_tube.svg", "incubator": "incubator.svg"}}
```

也接受 `{"objects": ...}`、`{"assets": ...}`、顶层平铺 `{key: file}`、或 `[{key,file}]` 列表。值为字符串时是该素材的 SVG 相对路径（相对输入目录）。

### 2.1 占位符匹配顺序

对每个 SVG 元素，依次在以下字符串池中查找素材键（大小写不敏感；键长 ≥3 时允许子串互含，避免带序号后缀漏配，如 `sample_tube_01`）：

1. `id`、`class`
2. `data-role`、`data-name`、`data-asset`、`role`、`aria-label`、`name`
3. `inkscape:label`
4. 子元素 `<title>`/`<desc>` 的文本
5. `terms.csv` 提供的别名（见 §3）

匹配到即停；**同一个键可在同一张图命中多个占位符，每个占位元素各替换一次**（只跟踪已替换的元素 id，不按键去重）。plan 中 `unmatched: true` 的条目表示该键在图稿中未找到占位符，**不要**为了凑数去替换无关对象——在 overrides 里指定或如实报告。

### 2.2 素材放置（placement）

优先级从高到低：

1. `assets_map.json` 键的 `placements: {"<图稿文件名>": {"<键>": "<transform>"}}` 显式放置 → 逐字使用该 transform；
2. 占位元素带 `x/y/width/height` 且无 transform、素材 SVG 有 `viewBox`：默认 `fit-bbox`，按 `preserve_aspect` 取最小比例缩放并居中，锚到占位框左上角；`preserve_aspect: false` 时非等比拉伸；
3. 占位元素**带 transform**（含 `rotate`/`skewX` 等）：整个 transform **逐字保留**，素材放入原坐标系；
4. 占位元素只有 `cx/cy`（圆形占位）：素材以其 viewBox 中心锚到 `(cx,cy)`；
5. 其余情况：`translate(tx,ty) scale(s)`（由原 transform 提取）；`placement.mode = natural-size` 时不缩放只平移。

替换后的素材组带 `data-asset-key="<键>"` 属性，便于复核。

## 3 术语表（terms.csv）

两个用途：

1. **占位符匹配**：术语作为素材键的别名（`别名 → 键`），始终生效；
2. **标签归一**（可选，`apply --normalize-labels auto|on|off`）：当术语表**不伴随素材映射**时（auto 模式），按「整条文本精确匹配」把 `<text>`/`<tspan>` 的标签文本由别名替换为规范写法。规范写法取 `canonical/canonical_label/规范` 列，缺省取 `term/label/name/en`，再缺省取素材键。**只匹配整条标签（忽略首尾空白），绝不做子串替换**；每条替换写入 changes.json 的 `label_updates`，verification 按「输入文本经归一后的期望哈希」校验，确保除此之外文本零改动。有素材映射时默认关闭（占位替换的术语无需改写文本），可用 `--normalize-labels on` 显式开启。

识别列：键列 `asset_key/asset/key/id/object/name/term/素材/对象`，别名列 `alias/aliases/synonym/label/term/name/en/zh/标签/别名/名称`。列名不符时用表头行自行推导并在 work 目录记录。

## 4 两种变换模式（外加一种回退）

| 模式 | 触发条件 | 手段 | 保真度 |
|---|---|---|---|
| surgical（外科手术） | 该图稿无素材替换 | 正则级属性替换（fill/stroke/font-family/font-size/stroke-width/stroke-dasharray 与 `<style>` 块内整词颜色） | 未改动处字节原样保留 |
| rebuild（重建） | 该图稿有素材替换 | DOM 解析后重写（保留全部命名空间声明） | 语义一致；未替换节点 1:1 保留，属性顺序与序列化格式会变 |
| rebuild-fallback | surgical 产出解析失败 | 自动改用 DOM 重建（不替换素材） | 同 rebuild，changes 记录 `fallback_reason` |

两种模式都：不改 `d` 数据、不改文本内容（术语归一除外）、不改 viewBox/宽高/方向、不增删非占位节点。changes.json 对每张图记录文本哈希（before/期望值/after）与元素数前后对比，verification.json 复核。输出图稿保留输入目录相对结构（公共父目录以下），同名文件不会互相覆盖。

## 5 overrides.json（人工纠正占位符/强制重建）

```json
{
  "inputs/series/series_a.svg": {
    "force_rebuild": false,
    "note": "可选说明"
  }
}
```

当前版本支持 `force_rebuild`（强制 DOM 重建）。更细粒度的元素级覆盖（指定某 id 用某素材、指定放置坐标）按案例需要由代理直接改 `$W/plan.json` 的对应条目后重跑 apply——plan 是 apply 的唯一输入。

## 6 合同与 bindings.json

`output_contract` 的形态不固定。deliver.py 尽力识别：

- `{"required": [...]}`、`{"required_fields": [...]}`、`{"mandatory": [...]}`、`{"fields": [...]}`（字符串或含键的对象）
- `{"properties": {字段: {...}}}`（非 optional 即必需）
- 顶层非元信息键、或整个列表/字符串

bindings.json 每条绑定可为字面值、`{"$from": "changes.figures.0.stats_after"}`（work 目录 JSON 的圆点路径）或 `{"$case": "case_id"}`。若合同还规定输出文件的具体目录/文件名（如 figures 必须叫别的名字），代理按合同调整 `--figures-out` 与 result.json 中的路径，**以合同为准**。

## 7 故障排查

| 症状 | 处置 |
|---|---|
| plan 报「remap 键未命中」 | 读原图确认该色是否真的存在（可能带 alpha、`url()` 渐变或写在 `<style>` 类里）；确实没有就删掉该条或保留并在报告说明 |
| 素材替换后跑偏/大小不对 | 检查占位元素是否有 `x/y/width/height` 或 transform；按 §2.2 调整 placement 或改 plan 的 position 字段 |
| 素材替换后旋转/斜切丢失 | 占位元素带 transform 时应当逐字保留；确认 plan 的 position.transform 存在，或按 §2.2 用显式 placement |
| 同一素材两个占位只换了一个 | 新版本按键计数已修复；确认使用本包最新 unify.py（`python3 -B unify.py report --work $W` 核对 substitutions 数量） |
| 输出 SVG 打不开 | 原图可能含 DOCTYPE/实体引用，rebuild 后丢失；surgical 失败会自动回退 rebuild-fallback（见 §4）；必要时手工补齐声明 |
| 字体没有生效 | SVG 的 `font-family` 需要写在元素或根上；确认 style.json 的 typography 被识别（§1.1），`<style>` 块替换只对精确匹配生效 |
| 系列配色没分配 | 确认 style.json 显式写了 `series_target` 或 `assign_series`（§1.2），且调色板 `palette.series` 非空；分配只替换已有非 none/非 url() 颜色 |
| 术语标签没归一 | 确认 `--normalize-labels` 为 on/auto 且术语表列被识别；只做整条标签精确匹配，标签内混有其他文字的不会改 |
| PNG 全失败 | 见 SKILL §6；先试 `pip install cairosvg`，容器离线则如实写 `preview_unavailable_no_converter` |
| 合同字段缺失 | 用 `--required` 补齐字段名并在 bindings 中给出真实来源；result 会先按字段名启发式绑定真实产物；找不到来源就写 null 并在 exceptions 说明，不得编造 |

## 8 本 Skill 明确不做的事

- 不创作新科学内容、不重排图面布局、不改数据；
- 不改任何文本，**仅两个例外**：案例素材映射指定的占位对象整体替换为素材（1:1），以及术语表驱动的整条标签精确归一（逐条记录）；两者都只在案例给出对应输入时发生；
- 不重绘栅格图像（案例若给 PNG/位图输入，仅在案例要求时按相同 remap 规则做像素级颜色替换，默认跳过并在 exceptions 说明）；
- 不做「顶刊化」「去 AI 味」等主观美化；
- 不处理音频、视频或动态交互。
