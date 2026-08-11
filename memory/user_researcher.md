---
name: user_researcher
description: Amber 的研究方向与沟通偏好；打分时以 config.yaml 的 research_profile 为准
type: user
---
Amber 是机器人学方向的研究者。**打分用的方向定义以 `config.yaml` 的 `research_profile` 为唯一事实来源**（2026-07-21 版，5 方向），本条只做背景概览：

1. **[motion]** Motion Generation — HumanML3D 系文生动作、物理约束 motion diffusion、角色动画、人物交互生成
2. **[vla]** VLA Robotics — 纯 观测+语言→动作 的策略（π_0/GR00T 系），action tokenizer、双臂/灵巧手；离散动作建模（VQ/RVQ tokenizer、自回归 next-token action、离散 diffusion policy）是**其中一个感兴趣选项** — 仅平分时优先展示，不降分连续方法
3. **[wam]** World-Action Models —（核心方向）同时建模世界动态与动作的机器人策略，vla 与世界模型之间的桥
4. **[wm]** Pure World Models —（只跟踪不做）无机器人动作的视频/latent/交互世界模型
5. **[general]** 通用基础架构 — ViT/DiT/SSM(Mamba)/线性注意力、表征学习、生成建模、foundation model 与 scaling

历史注意：2026-05 前的旧配置还有 mri、efficiency 两个独立方向，已并入或移除；旧数据里这两个标签映射到 general。另有独立的 MRI 重建博士课题（HiFi-Mamba 系）与动作生成论文（SCAMP、MoGeFlow），不属于周报 pipeline 范围。

**⚠️ 离散偏好的边界（Amber 2026-08-05 明确纠偏）：** "可能会做离散 wam，但不只做这个"。离散偏好**只用于打分平局的展示排序**，绝不能延伸到 idea / 路线图 / 点评启发的生成——那些必须覆盖 wam/motion（及 vla）全领域：表示选择、训练配方、接口设计、评测方法、跨论文的普适规律，都在她的关注范围内；离散只在自然相关时作为选项之一提及。首次跨期梳理（2026-08-05）的路线图就因过度偏向离散被打回重做。

**沟通偏好：** 中文交流，技术术语保留英文；偏好实用、能跑通的方案；已 dismiss 的建议不要反复提。
