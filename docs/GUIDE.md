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
| remap | `{旧色: 新色}` | 显式颜色替换（**唯一**的颜色改动入口） | 不改颜色 |
| font_map | `{旧字体: 新字体}` | 显式字体名替换 | 不改 |
| placement | `mode: fit-bbox|natural-size`，`preserve_aspect` | 素材放入占位框的方式 | fit-bbox + 保持宽高比 |
| series_target | 任意 | 系列配色目标选择器（预留） | — |

### 1.1 输入键别名（自动识别）

脚本对键名做「去非字母数字后小写」比较，以下同义键均可：

- palette ← colors/colours/colorscheme/色板/配色
- typography ← fonts/font/typeface/字体
- strokes ← strokewidths/linewidths/描边/线宽
- dash_patterns ← dashes/dash/虚线
- remap ← colorreplace/colorremap/replacements/颜色替换/映射
- asset_map ← assets/objects/materials/素材/素材映射
- background ← bg/背景
- placement ← fitmode/放置

扁平键 `font_family`、`font_size`、`bgcolor` 也直接识别；remap 允许 `[{from,to}]` 列表形式。颜色写法兼容 `#RGB`、`#RRGGBB`、`#RRGGBBAA`、`rgb()/rgba()` 与常用英文色名，比较时统一为 `#RRGGBB` 大写。无法解析的维度按「不动作」处理并在 plan warnings 中说明。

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

匹配到即停；每个键在每个元素上只替换一次，避免素材自身内容被二次替换。plan 中 `unmatched: true` 的条目表示该键在图稿中未找到占位符，**不要**为了凑数去替换无关对象——在 overrides 里指定或如实报告。

### 2.2 素材放置（placement）

- 占位元素带 `x/y/width/height` 且素材 SVG 有 `viewBox`：默认 `fit-bbox`，按 `preserve_aspect` 取最小比例缩放居中，锚到占位框左上角；
- 占位元素只有 `translate/scale` 变换：素材按 `translate(tx,ty) scale(s)` 原样放置；
- `placement.mode = natural-size`：不缩放，只平移；
- 替换后的素材组带 `data-asset-key="<键>"` 属性，便于复核。

## 3 术语表（terms.csv）

仅用于**占位符匹配**（术语 → 素材键的别名），**绝不用于改写任何标签文本**。识别列：键列 `asset_key/asset/key/id/object/name/term/素材/对象`，别名列 `alias/aliases/synonym/label/term/name/en/zh/标签/别名/名称`。列名不符时用表头行自行推导并在 work 目录记录。

## 4 两种变换模式

| 模式 | 触发条件 | 手段 | 保真度 |
|---|---|---|---|
| surgical（外科手术） | 该图稿无素材替换 | 正则级属性替换（fill/stroke/font-family/font-size/stroke-width/stroke-dasharray 与 `<style>` 块内整词颜色） | 未改动处字节原样保留 |
| rebuild（重建） | 该图稿有素材替换 | DOM 解析后重写（保留全部命名空间声明） | 语义一致；未替换节点 1:1 保留，属性顺序与序列化格式会变 |

两种模式都：不改 `d` 数据、不改文本内容、不改 viewBox/宽高/方向、不增删非占位节点。changes.json 对每张图记录文本哈希与元素数前后对比，verification.json 复核。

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
| 输出 SVG 打不开 | 原图可能含 DOCTYPE/实体引用，rebuild 后丢失；改用 surgical（把该图的 placeholders 清空）或手工补齐声明 |
| 字体没有生效 | SVG 的 `font-family` 需要写在元素或根上；确认 style.json 的 typography 被识别（§1.1），`<style>` 块替换只对精确匹配生效 |
| PNG 全失败 | 见 SKILL §6；先试 `pip install cairosvg`，容器离线则如实写 `preview_unavailable_no_converter` |
| 合同字段缺失 | 用 `--required` 补齐字段名并在 bindings 中给出真实来源；找不到来源就写 null 并在 exceptions 说明，不得编造 |

## 8 本 Skill 明确不做的事

- 不创作新科学内容、不重排图面布局、不改数据；
- 不重绘栅格图像（案例若给 PNG/位图输入，仅在案例要求时按相同 remap 规则做像素级颜色替换，默认跳过并在 exceptions 说明）；
- 不做「顶刊化」「去 AI 味」等主观美化；
- 不处理音频、视频或动态交互。
