---
name: project_paper_radar_carryover_abstracts
description: carryover 论文在 candidates 里没有 abstract；复用 carryover.json 的分数 + 从历史输出文件找回摘要
type: project
---
[[project_paper_radar]] 周报里，`carryover.py merge` 把上轮论文追加进 `candidates_YYYY-MM-DD.json` 时 **abstract 字段为空**（carryover 只存元数据），且排在新论文之后。Stage-2 质量打分要读摘要，读不到就默认质量 3，carryover 论文会静默掉出报告。

**How to apply（每周跑 pipeline 时）：**
- 按来源分开打分：新论文（有真实 abstract）→ 正常 Stage-1/Stage-2。
- carryover 论文 → 权威分数就在 `output/carryover.json`（字段：id, title, relevance, quality, combined, directions, carried_from），**直接复用，不要按质量 3 重打**。
- 报告「关键发现」需要摘要时，从历史 `output/raw_papers_*.json` + `output/candidates_*.json` 按 id 并集找回。
- 旧配置的方向标签重映射：`efficiency`/`mri` → `general`（现行方向：motion/vla/wam/wm/general）。

**2026-08-04 起该策略已固化进规范**（起因：当天双跑事故中两个 agent 对此各走一路，65 vs 126 篇，见 [[project_dual_node_timer]]）。Amber 拍板：摘要必须齐全，缺失就补抓。现已写入 SKILL.md Step 3「Abstract backfill (MANDATORY)」+ routine_prompt.md 第 3 步：历史文件找不回的从 arXiv 按 id_list 批量补抓；分数仍复用不重打。agent 不再自行裁量。

**同日第二刀：承接毕业制**。旧 carryover.py 只进不出（池子涨到 ~500 篇、报告 177KB、carried_from 每次被覆盖）。现在 `save` 按 `carried_from` 日期判断：早于今天的毕业出池，等于今天的保留（同日重跑幂等——最初按"在不在上一版池子"判断被审计打回：同日二次 save 会清空池子）。id 比对去掉 v 后缀（v2 不能逃过毕业）。每篇论文最多出现在两期报告。**池子现在直接存 abstract**（save 时从同日 candidates 抓），merge 原样带回——SKILL Step 3 的补抓步骤降级为兜底（只处理 abstract 为空的残留）。scored json 新增必填 `carryover` 字段，Stage 2 深度点评靠它挑"本周新增"。
