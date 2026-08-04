---
name: feedback_openreview_captcha
description: OpenReview 匿名 API 被 CAPTCHA 墙挡死（403 ChallengeRequiredError），UA 伪装已失效，会议匿名抓取不可用
type: feedback
---
时间线（都验证过，别重试）：

1. 2025-11 ICLR 安全事件后，api2.openreview.net 加了 nginx 层 UA 过滤 —— `openreview-py` 默认 UA 被 403。当时的解法：`client.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"`。
2. **2026-07-10 起 UA 伪装不再够用**：`/notes?content.venueid=...` 对匿名请求返回 `403 {"name":"ChallengeRequiredError","message":"Challenge verification required"}`，带 Chrome UA 也一样（ICML 2025/2026、ICLR 2026 均确认）。这是 CAPTCHA/challenge 墙，不是 UA 过滤。

**后果：** `fetch_conference.py`（匿名）抓不了任何 OpenReview 会议；周报 config 里 `openreview.enabled: false` 保持关闭。可能的出路是登录态 `OpenReviewClient(baseurl, username, password)`，未验证。

另：OpenReview 会议 submission 的 `cdate` 是数月前的（如 ICLR 2026 是 2025-09），对 OpenReview 来源不要按日期过滤。CVPR 本来就不在 OpenReview，走 CVF 抓取，见 [[reference_cvpr_cvf_scraping]]。
