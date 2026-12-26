# figure-series-style-unifier

让一套科研图稿（可编辑 SVG）共享同一套对象画法、图标、配色与字体的可复用 Skill。
入口是 [SKILL.md](SKILL.md)，平台运行时挂载于 `/skills/weekly-skill`，测试材料在
`/input/`，产物写入 `/app/output/`。

## 它解决什么

一篇论文或一套汇报中的多张插图常来自不同工具或不同时期，同类对象的画法、配色、
字体互不一致；新增或替换一张图时又要重新调视觉细节。本 Skill 把「素材复用 + 样式
统一」固化成确定性管线：

1. 读取案例输入的 `style.json`（配色 remap/字体/描边/虚线/系列配色分配等显式规则）、
   `assets_map.json`（占位对象 → 素材 SVG，含可选显式放置）、`terms.csv`（占位符别名；
   无素材映射时兼作整条标签的术语归一表）；
2. 生成**可复核的变更计划**（plan），只动表示层、不动科学内容；
3. 应用变换：无素材替换的图走「外科手术式」属性替换（未改动处字节原样保留），
   有素材替换的图走 DOM 重建（占位对象 1:1 换成素材组，原 transform 含旋转逐字保留，
   同一素材键的多个占位符逐个替换）；手术模式产出解析失败时自动回退 DOM 重建；
4. 渲染 PNG 预览、导出**可复用**的 `assets_map.json` 与 `style.json`；
5. 逐项验证（文本哈希含「期望值」口径、元素数、viewBox、字体与调色板一致性、
   素材使用、合同字段），组装 `result.json`（合同字段按名称启发式绑定真实产物）。

## 快速调用（运行时）

一键管线（推荐）：

```sh
python3 -B /skills/weekly-skill/scripts/run_all.py \
  --case /input/case.json --inputs /input --output /app/output --work /app/work
```

run_all 自动发现 style/assets/terms、按案例文本判断是否要求 PNG（可 `--require-png yes|no`）、
无转换器且要求 PNG 时先 `pip install cairosvg` 再重试，并在结尾打印复核要点。
需要人工干预时：写 `$W/overrides.json`、`$W/bindings.json` 或 `--series-target data`，
见 [SKILL.md](SKILL.md) §2/§5 与 [docs/GUIDE.md](docs/GUIDE.md)。

分步管线（排查用）：

```sh
S=/skills/weekly-skill; W=/app/work; O=/app/output
mkdir -p "$W" "$O"
python3 -B "$S/scripts/unify.py" plan \
  --inputs /input --style /input/inputs/series/style.json \
  --assets /input/inputs/series/assets_map.json \
  --terms /input/inputs/series/terms.csv --work "$W"
python3 -B "$S/scripts/unify.py" apply \
  --inputs /input --work "$W" --figures-out "$O/figures"
python3 -B "$S/scripts/unify.py" preview \
  --figures "$O/figures" --previews-out "$O/previews" --work "$W"
python3 -B "$S/scripts/unify.py" export --work "$W" --output "$O"
python3 -B "$S/scripts/deliver.py" verify \
  --case /input/case.json --work "$W" --output "$O"
python3 -B "$S/scripts/deliver.py" result \
  --case /input/case.json --work "$W" --output "$O" --bindings "$W/bindings.json"
```

脚本只用 Python 标准库（≥3.8），无第三方依赖；PNG 渲染按 cairosvg →
rsvg-convert → inkscape → magick → chromium 顺序探测，环境都没有时如实报告
`preview_unavailable_no_converter`。

## 输入约定

| 文件 | 作用 | 缺省行为 |
|---|---|---|
| `*.svg` | 系列图稿（输入目录内全部处理，输出保留相对子目录结构） | 必须 |
| `style.json` | 显式样式规则（remap 配色、字体、字号、描边、虚线、系列配色分配、放置方式） | 无则全按默认（不改任何样式） |
| `assets_map.json` | 占位对象 → 素材 SVG 的映射（可带 `placements` 显式放置覆盖） | 无则跳过素材替换 |
| `terms.csv` | 占位符别名；无素材映射时（auto）兼作整条标签术语归一（精确匹配、逐条记录） | 无则只按元素属性匹配 |

键名与颜色写法兼容多种别名（colors/fonts/linewidths/…），详见
[docs/GUIDE.md](docs/GUIDE.md)。

## 铁律

- 不改任何文本内容、`d` 路径数据、`viewBox`、宽高、方向、非占位元素的变换与数量；
  文本仅两处合法例外：素材映射指定的占位对象 1:1 整体替换、术语表驱动的整条标签精确归一；
- 只应用 `style.json` 显式给出的规则，案例合同优先于本 Skill 默认值；
- 报告只写实际发生的事实，不编造；不含任何凭证。

## 目录

```
SKILL.md                    入口（YAML frontmatter + 6 节流程与铁律）
SUBMISSION.md               提交说明（好任务/好作品/好效果）
scripts/unify.py            plan / apply / preview / export / report 管线
scripts/deliver.py          verify + result.json 组装（含合同字段启发式绑定）
scripts/run_all.py          运行时一键管线
templates/style.defaults.json  规范样式 schema 默认值（文档化参考）
examples/                   样式、素材映射、术语表的最小示例
docs/GUIDE.md               详细规则、别名表、故障手册
docs/rubric.md              交付自检表（对应平台四个评分维度）
```

## 本地复现验证

```sh
cd figure-series-style-unifier
python3 scripts/run_all.py --case <case.json> --inputs <案例输入目录> \
  --output out --work work   # 或按上面「分步管线」逐条执行
python3 scripts/unify.py report --work work --output out   # 人读摘要
```
