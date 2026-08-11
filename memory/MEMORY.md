# Paper Radar 服务器记忆索引

- [project_paper_radar.md](project_paper_radar.md) — pipeline 全貌与服务器部署事实（timer/脚本/认证/首跑记录）
- [project_dual_node_timer.md](project_dual_node_timer.md) — 双节点双跑事故与现行架构：X001 主跑（ConditionHost）+ X002 周二 05:00 看门狗兜底；禁用 disable 停单节点
- [project_paper_radar_carryover_abstracts.md](project_paper_radar_carryover_abstracts.md) — carryover 论文缺 abstract：复用 carryover.json 分数 + 从历史文件找回摘要
- [feedback_openreview_captcha.md](feedback_openreview_captcha.md) — OpenReview 匿名 API 被 CAPTCHA 墙挡死（UA 伪装已失效），会议抓取不可用
- [reference_cvpr_cvf_scraping.md](reference_cvpr_cvf_scraping.md) — CVPR 从 openaccess.thecvf.com 抓取的完整方法（requests + Chrome UA）
- [reference_feishu_docs.md](reference_feishu_docs.md) — 飞书云文档归档：凭证在 /scratch/pf2m24/.secrets/（不放 home，agent 被 deny 读取）、md→docx 导入链路与排查
- [user_researcher.md](user_researcher.md) — Amber 的研究方向与沟通偏好（config.yaml research_profile 为打分事实来源）
- [incident_arxiv_export_blocked_2026-08-11.md](incident_arxiv_export_blocked_2026-08-11.md) — arXiv search API 被 WAF 按程序化特征选择性限流；已修复：fetch 改走 OAI-PMH（oaipmh.arxiv.org）优先
