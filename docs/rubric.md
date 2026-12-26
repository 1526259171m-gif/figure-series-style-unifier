# 交付自检表（rubric）

对应平台四个评分维度。交付 `result.json` 前逐项核对，每项写明「通过 / 例外及理由」。

## A 指定对象和素材是否用对

- [ ] `assets_map.json` 中的每个素材键都出现在 ≥1 张图稿的占位符中（或 plan 记录未匹配原因）；
- [ ] 每个素材键实际替换的占位符与该键语义一致（核对 id/label/<title> 文本），无误替换；
- [ ] 同一素材键在同一张图的多个占位符全部替换（changes 的 substitutions 数量核对）；
- [ ] 素材数量要求（案例若指定每图用几个素材）与 changes.json 的 substitutions 数量一致；
- [ ] 素材文件全部真实存在、可解析、替换状态为 ok；占位符原 transform（含旋转）逐字保留，
      `placements` 显式放置已生效。

## B 系列图画法、配色、字体是否统一

- [ ] 所有输出图稿的根 `font-family` 一致（style.json 指定了字体时）；
- [ ] remap 配色在每张图命中情况一致，无漏图；调色板外溢色（除渐变/引用外）为 0；
- [ ] 系列配色分配（series_target/assign_series 显式声明时）按文档序正确循环、
      每图重新计数，记录于 series_assignments；
- [ ] 描边宽/虚线按角色一致（style.json 指定了相应维度时）；
- [ ] 同一素材在同一系列不同图稿中的画法一致（同一素材 SVG 复用，不重复绘制）。

## C 需保留的内容是否完整准确

- [ ] 每张图 `text_preserved = true`（文本哈希与「输入经术语归一后的期望值」一致；
      素材替换点除外，见 GUIDE）；
- [ ] 术语归一（启用时）只做整条标签精确匹配，逐条记录 label_updates，非整条匹配的标签不动；
- [ ] 非占位元素数量、路径数前后一致；viewBox/宽高/方向未动；
- [ ] 未重写任何标签、数值、图例、单位；未删改数据点/曲线；
- [ ] 未启用归一时 terms.csv 只用于匹配，未改写任何文本。

## D 图稿和配置是否符合交付要求

- [ ] 图稿数量与输入一致，输出路径在 `/app/output/` 下且真实存在；
- [ ] 案例要求 PNG 时，PNG 与 SVG 一一对应且渲染成功；无转换器时如实写入 exceptions；
- [ ] `assets_map.json` / `style.json` 可复用（schema_version 正确、相对路径可解析、被下一批图稿直接消费）；
- [ ] `result.json` 含 `case_id` 且 `output_contract` 的 required 字段全部非空，无 NaN/Infinity；
- [ ] `verification.json` 的 issues 为空或每一条都有案例许可的书面理由；
- [ ] 提交包只含文本文件（无 .pyc/.png/.pdf 等二进制），无凭证。
