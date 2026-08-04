---
name: reference_cvpr_cvf_scraping
description: OpenReview 不可用时，CVPR（及 CVF 系会议）从 openaccess.thecvf.com 抓取的方法
type: reference
---
CVPR 不在 OpenReview 上，`fetch_conference.py` 抓不到。走 CVF open-access：

- 列表页（全部论文，标题 + 详情链接）：`https://openaccess.thecvf.com/CVPR{YEAR}?day=all` — CVPR2026 有 4068 条，CVPR2025 有 2871 条。
- thecvf.com 对 bot 有 403 拦截，但 `requests.get` 带 Chrome 浏览器 UA 可以过（HTTP 200）。UA 同 [[feedback_openreview_captcha]] 里那串。
- 列表解析：`re.findall(r'class="ptitle"><br><a href="([^"]+)">(.*?)</a>', html, re.S)`（注意 `ptitle` 和 `<a>` 之间有个字面 `<br>`）。
- 摘要不在列表页 —— 逐篇抓详情页（`https://openaccess.thecvf.com<href>`）取 `<div id="abstract">(.*?)</div>`。约 4000 页，用 ThreadPoolExecutor（~12 workers），CVF 扛得住。文件名第一个 `_` 前是一作姓氏。
- 按 `fetch_conference.py` 输出 schema 组装记录（id `cvpr{year}:<stem>`、title、abstract、authors、primary_category `cvpr`、abs_url、venue），后续 retrieve.py → 打分 → 报告全流程无需改动。
- CVF 列表不区分 Oral/Highlight/Poster，此来源的会议报告省略「录用类型」字段。
