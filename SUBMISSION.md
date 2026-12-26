# 系列图的素材与风格统一 —— 提交说明

## 好任务：解决什么问题，为什么值得做

一套论文图或汇报图里，同类对象常因绘制工具、时期不同而画法各异：同样的试管在一张图
里是蓝色描边、另一张图里是红色填充；标题字体有的 Times 有的 Helvetica；参考线有的
实线有的乱点虚线。新增或替换一张图时，要么手工逐项对齐，要么整套重画，成本随图稿
数量线性上升，且极易在「统一」过程中改坏科学内容（误改标签、数据路径、坐标范围）。

本 Skill 面向的是这类**高频、可规则化、可自动核查**的任务：给定一组可编辑 SVG 图稿 +
样式规则（style.json）+ 素材映射（assets_map.json，可选术语表 terms.csv），把对象画法、
图标、配色、字体、描边、虚线统一到同一套规则，并把占位对象替换为指定素材；产出统一
后的 SVG 系列、PNG 预览、可复用的素材映射与样式配置，以及满足案例合同的 result.json。
新增图稿只需套用已导出的配置即可保持全系列一致。

明确**不处理**：创造新科学内容、重排版面、重绘栅格图像、主观「美化」（顶刊化/去 AI
味）、动态交互。本题评分中的「内容不被篡改」维度决定了方案的取向：能确定性保留的
内容绝不让生成式模型重画。

## 好作品：Skill 怎么设计、怎么复用

提交包入口 `SKILL.md`（YAML frontmatter + 6 节流程），脚本纯 Python 标准库（≥3.8，
零第三方依赖），运行时挂载 `/skills/weekly-skill`、产物写 `/app/output/`。分工：

| 文件 | 职责 |
|---|---|
| `SKILL.md` | 六步流程（读案例→计划→应用→验证→交付→故障）与五条铁律 |
| `scripts/unify.py` | 主管线：`plan`（变更计划）/ `apply`（统一 SVG）/ `preview`（PNG 预览）/ `export`（可复用配置） |
| `scripts/deliver.py` | `verify`（内容/风格/素材/合同四类核验）与 `result`（按 output_contract 组装 result.json，支持 bindings 模板取值） |
| `templates/style.defaults.json` | 规范样式 schema 的文档化默认值 |
| `examples/` | style.json / assets_map.json / terms.csv 最小示例 |
| `docs/GUIDE.md` | 别名表、素材放置约定、overrides 格式、故障手册 |
| `docs/rubric.md` | 对照平台四个评分维度的交付自检表 |

关键设计：

1. **两阶段「先算后改」**。`plan` 先扫描每张图：用色与 remap 命中、文本哈希、元素/路径
   数基线、占位符匹配（id/class/data-*/aria-label/inkscape:label/`<title>` 文本 + 术语
   别名，大小写不敏感、支持序号后缀）。计划落盘 `plan.json` 供复核，可经
   `overrides.json` 纠正，复核通过才 `apply`。计划即证据：remap 键未命中、素材未找到
   占位符都会显式列 warning，绝不静默凑数。
2. **双模式保真**。无素材替换的图走「外科手术式」正则属性替换——只改目标属性
   （fill/stroke/font-family/font-size/stroke-width/stroke-dasharray 与 `<style>` 块内
   精确色值），其余字节原样保留；有素材替换的图走 DOM 重建——占位元素 1:1 换成素材组
   （带 `data-asset-key`），替换点之外语义不变。两种模式都：不改文本、不改 `d` 数据、
   不改 viewBox/宽高/方向、不增删非占位节点；`<defs>` 模板只做颜色 remap、不做角色型
   编辑；`<style>` 块替换严格限定块内，文本字面量中的色值不受影响。
3. **角色继承**。元素角色按 id/class 关键词判定（title/label/tick/annotation/frame/
   axis/data/reference/fit/bounds），子元素无自身角色时继承最近祖先，使
   「frame: 1.2」这类规则能落到框内 rect 上；文本无角色时用 `default` 字号。颜色改动
   唯一入口是 style.json 的显式 remap 表。
4. **可复用输出**。`export` 产出的 `assets_map.json`（每个素材键 → 文件、用到的图、
   占位符清单）与 `style.json`（本批实际应用的完整配置）直接就是下一批图稿的输入，
   这是「新增/替换图稿沿用已确认规则」的机制本身。
5. **合同驱动交付**。`output_contract` 形态不固定，`deliver.py` 自动识别 required 字段，
   代理把每个字段的真实取值来源写进 bindings（`{"$from": "changes..."}` /
   `{"$case": "..."}`），缺失字段显式报告，杜绝编造。PNG 渲染按 cairosvg →
   rsvg-convert → inkscape → magick → chromium 顺序探测，全部不可用时如实写
   `preview_unavailable_no_converter`，并在 `--require-png` 下计入核验问题。

## 好效果：实际做过什么验证、结果如何

平台公开数据集只给出 4 个测试案例的**文件清单**（01-01/01-02 为 SVG×N+style.json；
01-03 另有 assets_map.json 与 3 个素材 SVG；01-04 另有 terms.csv），实际测试图稿在评测
时注入 `/input`。因此本地验证采用按清单结构构造的 5 个模拟案例（4 个对齐清单 + 1 个
边界案例，全部在 `validation/` 目录外、不属于提交包），真实跑通整条管线并做逐项断言：

- **内容保留**（27 项断言全部通过）：全部案例 `text_preserved=true`（文本哈希前后
  一致）；数据路径 `d`、viewBox、宽高逐字节保留；非占位元素数不变；01-04 的中英文
  标签（含术语表别名对应的原文）未被改写；01-05 的文本字面量 `#FF0000` 未被替换、
  `<defs>` 模板未被角色规则修改。
- **风格统一**：01-01 两图红/蓝数据色分别归一到 `#1F77B4/#D62728`，边框黑色统一为
  `#333333`、宽度 1.2，参考线统一灰 `#9E9E9E` 0.8 + 虚线 `4,3`，字体统一 Arial、标题
  16px/轴标 12px/标注 10px；01-02 三图字体收敛为 Arial、全部用色来自统一调色板。
- **素材替换**：01-03 两图各完成 3 处占位符 → 素材替换（状态全部 ok），素材组继承
  占位符的 translate/scale（scale(2) 保留），替换记录含键、位置、变换与源文件。
- **交付**：5 个案例 result.json 均满足合同 required 字段（case_id/status/figures/
  assets_map/style_config/verification/exceptions，01-03 额外绑定 asset_substitutions），
  无 NaN/Infinity，verify 均 0 issues。
- **PNG 预览的如实降级**：本机开发沙箱禁止渲染器子进程（cairosvg 安装被拦、Edge 无头
  崩溃），预览步骤已验证「探测不到转换器 → preview_status.json 如实记录
  `all_rendered:false` → verify/result 如实报告」的完整降级链；PNG 成功路径的渲染调用
  在运行时容器中按探测结果启用，属未在本机实测的部分。

已知限制（如实说明）：公开清单未含真实图稿，素材放置默认约定（fit-bbox/natural-size）
与占位符匹配关键词表按常见 SVG 形态设计，真实案例若采用非常规标识（如纯 `<image>`
占位、符号字体图标），代理需按 SKILL §6 与 GUIDE 的 overrides/plan 修订机制介入；栅格
图像默认跳过（像素级重着色仅在案例明确要求时执行）；SVG 含 DOCTYPE/外部实体的极端
情况在 rebuild 模式下会丢失声明（GUIDE 已列处置方案）。
