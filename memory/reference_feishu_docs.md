---
name: reference_feishu_docs
description: 飞书云文档归档链路：应用凭证位置（/scratch 下不放 home）、文件夹、API 流程、排查入口
type: reference
---
[[project_paper_radar]] 的周报云文档归档（2026-08-04 上线）：

- **应用凭证**：`/scratch/pf2m24/.secrets/feishu_app.json`（dir 700 / file 600），字段 app_id / app_secret / folder_token。**Amber 明确要求凭证不进 home**。headless agent 在 `.claude/settings.json` 里被 deny 读取该路径——排查时不要用 agent 去 cat 它。
- **目标文件夹**：Amber 云空间「Paper Radar 周报」，folder_token 即 URL `/drive/folder/` 后缀；应用机器人是可编辑协作者（换文件夹要重新加协作者）。
- **链路**（`feishu_docs.py`，纯 stdlib）：tenant_access_token → `drive/v1/medias/upload_all`（parent_type=`ccm_import_open`，extra 指明 obj_type=docx/file_extension=md）→ `drive/v1/import_tasks`（point.mount_type=1, mount_key=folder_token）→ 轮询 ticket（job_status 0 成功/1 init/2 处理中，其余失败）→ stdout 最后一行是文档 URL（与 run_radar.sh 的契约）。
- 177KB 中文 md 实测导入正常（表格/链接/格式保留）；归档失败不阻断周报推送。
- 应用后台：open.feishu.cn 开发者后台，权限需 docx:document + drive:drive，改权限要重新发布版本。secret 重置会使旧值失效——重置后要同步更新 `.secrets` 文件。
