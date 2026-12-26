# 系列图的素材与风格统一 —— 提交说明

## 好任务：解决什么问题，为什么值得做

一套论文图或汇报图里，同类对象常因绘制工具、时期不同而画法各异：同样的试管在一张图
里是蓝色描边、另一张图里是红色填充；标题字体有的 Times 有的 Helvetica；参考线有的
实线有的乱点虚线。新增或替换一张图时，要么手工逐项对齐，要么整套重画，成本随图稿
数量线性上升，且极易在「统一」过程中改坏科学内容（误改标签、数据路径、坐标范围）。

本 Skill 面向的是这类**高频、可规则化、可自动核查**的任务：给定一组可编辑 SVG 图稿 +
样式规则（style.json）+ 素材映射（assets_map.json，可选术语表 terms.csv），把对象画法、
图标、配色、字体、描边、虚线统一到同一套规则，把占位对象替换为指定素材、按术语表
归一标签写法；产出统一后的 SVG 系列、PNG 预览、可复用的素材映射与样式配置，以及满足
案例合同的 result.json。新增图稿只需套用已导出的配置即可保持全系列一致。

明确**不处理**：创造新科学内容、重排版面、重绘栅格图像、主观「美化」（顶刊化/去 AI
味）、动态交互。本题评分中的「内容不被篡改」维度决定了方案的取向：能确定性保留的
内容绝不让生成式模型重画。

## 好作品：Skill 怎么设计、怎么复用

提交包入口 `SKILL.md`（YAML frontmatter + 6 节流程），脚本纯 Python 标准库（≥3.8，
零第三方依赖），运行时挂载 `/skills/weekly-skill`、产物写 `/app/output/`。分工：

| 文件 | 职责 |
|---|---|
| `SKILL.md` | 六步流程（读案例→一键管线→产物→验证→交付→故障）与四条铁律 |
| `scripts/run_all.py` | 运行时一键管线：自动发现输入、按案例文本判断 PNG 要求、无转换器时尝试 pip 安装 cairosvg、逐阶段落盘并打印复核要点 |
| `scripts/unify.py` | 主管线：`plan`（变更计划）/ `apply`（统一 SVG）/ `preview`（PNG 预览）/ `export`（可复用配置）/ `report`（人读摘要） |
| `scripts/deliver.py` | `verify`（内容/风格/素材/合同四类核验）与 `result`（按 output_contract 组装 result.json，bindings 模板取值 + 字段名启发式绑定真实产物） |
| `templates/style.defaults.json` | 规范样式 schema 的文档化默认值 |
| `examples/` | style.json / assets_map.json / terms.csv 最小示例 |
| `docs/GUIDE.md` | 别名表、素材放置约定、系列配色、标签归一、overrides 格式、故障手册 |
| `docs/rubric.md` | 对照平台四个评分维度的交付自检表 |

关键设计：

1. **两阶段「先算后改」**。`plan` 先扫描每张图：用色与 remap 命中、文本哈希、元素/路径
   数基线、占位符匹配（id/class/data-*/aria-label/inkscape:label/`<title>` 文本 + 术语
   别名，大小写不敏感、支持序号后缀）。计划落盘 `plan.json` 供复核，可经
   `overrides.json` 纠正，复核通过才 `apply`。计划即证据：remap 键未命中、素材未找到
   占位符都会显式列 warning，绝不静默凑数。
2. **双模式保真（外加自动回退）**。无素材替换的图走「外科手术式」正则属性替换——只改
   目标属性（fill/stroke/font-family/font-size/stroke-width/stroke-dasharray 与
   `<style>` 块内精确色值，含 CDATA），其余字节原样保留；有素材替换的图走 DOM 重建——
   占位元素 1:1 换成素材组（带 `data-asset-key`），替换点之外语义不变；surgical 产出
   解析失败时自动回退 DOM 重建并在 changes 记录原因。两种模式都：不改文本（术语归一
   例外，见下）、不改 `d` 数据、不改 viewBox/宽高/方向、不增删非占位节点；`<defs>` 模板
   只做颜色 remap、不做角色型编辑；`<style>` 块替换严格限定块内，文本字面量中的色值
   不受影响。
3. **角色继承**。元素角色按 id/class 关键词判定（title/label/tick/annotation/frame/
   axis/data/reference/fit/bounds），子元素无自身角色时继承最近祖先，使
   「frame: 1.2」这类规则能落到框内 rect 上；文本无角色时用 `default` 字号。
4. **系列配色分配**。style.json 显式声明 `series_target`/`assign_series` 时，按每张图
   的文档顺序把 `palette.series` 循环赋给命中角色（默认 data）的几何元素，只替换已有
   的非 none、非 `url()` 引用颜色；每图分配从第一个系列重新开始，记录于 changes 的
   `series_assignments`。
5. **术语驱动的标签归一**。术语表不伴随素材映射时（auto），按「整条文本精确匹配」
   把标签别名替换为规范写法（canonical 列优先）；只匹配整条标签、绝不做子串替换，每条
   写入 `label_updates`；文本保留核验改用「输入文本经归一后的期望哈希」口径，保证除
   此之外文本零改动。有素材映射时默认关闭，避免无谓改文。
6. **占位符替换的边界情况**。同一素材键在同一张图的多个占位符逐个替换（按元素 id
   去重，不按键去重）；占位符原 transform（含 rotate/skew）逐字保留；`x/y/width/height`
   占位框按 `preserve_aspect` 缩放居中；`placements` 可显式指定某图某键的放置 transform。
7. **可复用输出**。`export` 产出的 `assets_map.json`（每个素材键 → 文件、用到的图、
   占位符清单）与 `style.json`（本批实际应用的完整配置）直接就是下一批图稿的输入，
   这是「新增/替换图稿沿用已确认规则」的机制本身。
8. **合同驱动交付**。`output_contract` 形态不固定，`deliver.py` 自动识别 required 字段，
   代理可把每个字段的真实取值来源写进 bindings（`{"$from": "changes..."}` /
   `{"$case": "..."}`）；未绑定的字段按名称启发式绑定到真实产物（figures/assets_map/
   style/verification/preview 状态/术语归一汇总），仍缺失则显式报告，杜绝编造。PNG 渲染
   按 cairosvg → rsvg-convert → inkscape → magick → chromium 顺序探测，`run_all` 在合同
   要求 PNG 且无转换器时先尝试 pip 安装 cairosvg；全部不可用时如实写
   `preview_unavailable_no_converter`，并在 `--require-png` 下计入核验问题。

## 好效果：实际做过什么验证、结果如何

平台公开数据集只给出 4 个测试案例的**文件清单**（01-01/01-02 为 SVG×N+style.json；
01-03 另有 assets_map.json 与 3 个素材 SVG；01-04 另有 terms.csv），实际测试图稿在评测
时注入 `/input`。因此本地验证采用按清单结构构造的 7 个模拟案例（4 个对齐清单 + 3 个
边界回归：01-03b 重复/旋转占位符与显式放置、01-05 CDATA 样式块与 defs 保护、01-06
调色板按文档序分配），全部在 `validation/` 目录外、不属于提交包。真实跑通整条管线
（plan→apply→preview→export→verify→result）并做逐项断言，**42 项全部通过**：

- **内容保留**：全部案例 `text_preserved=true`（文本哈希与「输入经术语归一后的期望值」
  一致）；数据路径 `d`、viewBox、宽高逐字节保留；非占位元素数不变；01-05 的文本字面量
  `#FF0000` 未被替换、`<defs>` 模板未被角色规则修改；01-03b 旋转占位符替换后文本与
  结构不受影响。
- **风格统一**：01-01 两图红/蓝数据色分别归一到 `#1F77B4/#D62728`，边框统一 `#333333`
  宽度 1.2，参考线统一灰 `#9E9E9E` 0.8 + 虚线 `4,3`，字体统一 Arial、标题 16px/轴标
  12px/标注 10px；01-02 三图（含子目录图稿）字体收敛为 Arial、全部用色来自统一调色板；
  01-06 两图按文档序分配系列色并正确循环、每图重新计数，非系列元素颜色不受影响。
- **素材替换**：01-03 两图各完成 3 处占位符 → 素材替换（状态全部 ok），素材组继承
  占位符 translate/scale（scale(2) 保留）；01-03b 同一素材键的两个占位符（含
  `rotate(30)`）都完成替换、原变换逐字保留、`placements` 显式放置覆盖生效。
- **术语归一**：01-04 中英文标签别名（test tube/恒温培养箱/酶标仪）按术语表归一为
  规范写法（sample tube/incubator/plate reader），逐条记录 3 处 `label_updates`，
  非整条匹配的标签（"4. wash step"）原样不动。
- **交付**：7 个案例 result.json 均满足合同 required 字段（01-03/01-03b 自动绑定
  asset_substitutions、01-04 自动绑定 term_normalizations），无 NaN/Infinity，
  verify 均 0 issues；`run_all.py` 端到端跑通（含合同完整性检查）。
- **PNG 预览的如实降级**：本机开发沙箱禁止渲染器子进程，预览步骤已验证「探测不到
  转换器 → preview_status.json 如实记录 `all_rendered:false` → verify/result 如实报告」
  的完整降级链；`run_all` 的 pip 安装与 PNG 成功路径在运行时容器中按探测结果启用，
  属未在本机实测的部分。

已知限制（如实说明）：公开清单未含真实图稿，素材放置默认约定与占位符匹配关键词表按
常见 SVG 形态设计，真实案例若采用非常规标识（如纯 `<image>` 占位、符号字体图标），
代理需按 SKILL §6 与 GUIDE 的 overrides/plan 修订机制介入；栅格图像默认跳过（像素级
重着色仅在案例明确要求时执行）；SVG 含 DOCTYPE/外部实体的极端情况在 rebuild 模式下会
丢失声明（GUIDE 已列处置方案）。
