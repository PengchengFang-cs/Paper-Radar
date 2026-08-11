---
name: incident_arxiv_export_blocked_2026-08-11
description: 2026-08-11 周报本周 export.arxiv.org 对本节点 IP 持续 429/503，只有最简单查询能过，fetch_papers.py 完全抓不到数据，当周被迫跳过
type: feedback
---

**时间线：** 2026-08-11 02:10 BST 周二定时任务（loginX001，本 session 就是 Stage 1 进程本体）启动后，`fetch_papers.py --raw --days 7` 两次都拿到 0 篇，日志清一色 `HTTP 429`/`503`。手动 curl 排查约 50 分钟（含多轮退避重试，单次最长退避链 ~19 分钟仍未恢复），结论：

- 最简单的 `search_query=cat:cs.AI&max_results=1`（无 `id_list`、无 `sortBy`、无 `start`）稳定 200。
- 只要加上 `id_list=`（哪怕是空的，`arxiv` python 库默认必带）、或 `sortBy`/`sortOrder`、或真实 `id_list` 内容，几乎每次都是 429 或 503。
- `start=0` 单独加不受影响。
- arXiv 官方 status 页显示 export.arxiv.org "Up"，无公开 incident——**这不是全站故障，大概率是这台 HPC 登录节点共享出口 IP 被 export.arxiv.org 的 WAF/Varnish 按"程序化查询特征"（id_list/sortBy）限流或拉黑**，跟 [[feedback_openreview_captcha]] 的反爬逻辑同源但触发条件不同。
- 没找到当场的绕过办法：换 query 形状（先试的"不带 submittedDate range，client 端按日期过滤"workaround，见 `output/fetch_workaround.py`，事后已删）一开始怀疑是 date-range 查询本身的问题，后来隔离测试证明其实是 `id_list=`/`sortBy` 触发的，不是 date range。

**后果：** 2026-08-11 这次 Stage 1 主动放弃（未生成 `report_2026-08-11.md`），让 `run_radar.sh` 的失败分支走完（飞书失败推送），赌 X002 05:00 兜底跑时该 IP 限流已经解除。

**已解决（同日 03:30-04:20 跟进，主会话处理）：**

- 复测发现事态升级：X001（出口 .129）连最简单查询都超时（完全拖死）；X002（出口 .130）简单查询 200，但 `sortBy`/`id_list` 静默超时、**`submittedDate` 范围查询立即返回 "Rate exceeded."**——上面第 2 条设想的"requests 手写最小 query"路线也走不通，因为周报必须要日期窗口。
- **最终修复：改走 OAI-PMH**（arXiv 官方批量收割接口，`https://oaipmh.arxiv.org/oai`，注意旧域名 export.arxiv.org/oai2 只会 301 且跟不过去，必须直连新域名）。`verb=ListRecords&metadataPrefix=arXiv&set=cs&from=…&until=…`，只带这些无害参数；日期/类目/关键词过滤全部本地做；resumptionToken 分页 + 4s 间隔 + 503 Retry-After 流控。单页 ~1300 条含摘要。
- `fetch_papers.py` 已改为 **OAI 优先、旧 search API 兜底**（`fetch_papers_oai()`）。X002 实测：2 天窗口 3 页 3248 条 → 过滤后 1029 篇 ✓。
- 注意 OAI 的 `from/until` 匹配的是 datestamp（含老论文的更新），所以必须像现在这样在本地再按 `created` 过滤一遍，否则会混入大量旧论文的 v2。OAI 返回的 id 无版本号（`2608.01234`），与 carryover 的 base_id 去重天然兼容。
1. 先用本文件里的最小/加参数对照 curl 快速定位（不要再重新摸索 20-30 分钟）：
   ```
   curl -s -o /dev/null -w "%{http_code}\n" "https://export.arxiv.org/api/query?search_query=cat:cs.AI&max_results=1"          # 对照组
   curl -s -o /dev/null -w "%{http_code}\n" "https://export.arxiv.org/api/query?search_query=cat:cs.AI&id_list=&max_results=1"  # 常见触发点
   ```
   如果对照组也 429，是真全站/全 IP 限流，等待更久；如果只有带 id_list/sortBy 的失败，是这次同款的选择性限流。
2. 选择性限流目前没有已知的干净绕过（`arxiv` python 库的 `client.results()` 内部总会拼 `id_list=`），硬调 `arxiv.Client` 底层请求也拼不掉这个参数（库源码写死）。若要临时抢救当周报告，只能：**直接用 `requests` 手写最小 query（只带 `search_query`，不带 `id_list`/`sortBy`），分页靠 `start` 参数手动翻页，返回后在 Python 里按 `published` 日期 + 排序自己做**——这条路当时没来得及验证，是下次真正的第一步，不要再走 arxiv 库。
3. 别把大量 curl 探测和 script 自身的重试并行触发——两边一起发请求会让退避计时失真，不利于判断是否真的恢复。
4. 单次重试不要指望 backoff 几分钟就能恢复：这次连续 19 分钟 6 次退避重试（60/120/240/240/240/240s）全部失败，说明这类限流窗口可能是小时级的，别在 Stage 1 的 150 分钟超时里赌上全部预算——给一个明确的时间上限（比如 20-25 分钟）测不出来就放弃，把机会让给 X002 05:00 的兜底跑。
