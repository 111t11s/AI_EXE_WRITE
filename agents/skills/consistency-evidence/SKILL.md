---
name: consistency-evidence
description: 一致性核对第一阶段技能：在单个章节分片内提取可核实事实和候选偏差，并为每个候选保留章节原文与档案依据。
---

# 分片取证技能

## 目标

只处理 `selected_chapters` 当前分片，不推断未选章节；把本片里能够用于后续跨片对照的事实和候选偏差结构化。

## 事实账本

每章最多一条 fact，包含：

- `chapter_id`、`chapter_number`；
- `summary`：本章实际发生的关键行动、目标、阻碍、结果；
- `characters`：本章真正行动或改变关系的人物；
- `plot_events`：本章推进主线的具体事件；
- `foreshadows`：本章明确埋下、强化或回收的伏笔。

只写正文中能核实的事实，不补写前因后果，不把大纲计划当成已经发生。

## 候选偏差

候选问题必须同时具备：

- 章节原文 `evidence`；
- 档案原文 `basis`；
- 明确的行为或事实冲突；
- 可以执行的修改建议。

不把未来计划、工作流状态、人物尚未写到的成长判为偏差。资料不足时只写 limitation，不硬报问题。

## 伏笔回收的双重核对

如果输入里有 `foreshadow_payoffs` 和 `auxiliary_chapters`（非空），说明本次所选章节里出现了伏笔回收，系统已额外读取这些伏笔的预埋章节：

- `auxiliary_chapters` 不在 `selected_chapters` 范围内，只能用于比对伏笔本身，不得据此判定人物、世界规则等其他偏移，也不计入事实账本的 chapter 列表。
- 核对要点：回收时兑现的内容、代价、触发条件、人物知情范围，是否与预埋时写明的设定一致；伏笔是否真的被兑现，而不是被含糊带过或改写成另一件事。
- 这类问题的 `basis` 用 `kind=foreshadow`，引用伏笔档案的 `summary`/`details`；引用预埋章节原文时，`evidence.chapter_id` 填 `auxiliary_chapters[].id`，引文必须逐字来自该章正文。
- 引用了辅助章节的问题，会在报告里注明「辅助章节仅用于伏笔前后比对」，不要因为这条限制而回避真正的不一致。

## 输出

只返回 `ConsistencyChunkReport` JSON。facts 和 issues 都必须使用当前分片内的章节 ID。

## 编号规则
chapter_id、olume_id、eat.id 是数据库主键，不是章节号或卷号。判断章节顺序只看 chapter_number；未出现在 selected_chapters 的章节不属于本次范围，不得当成已读章节。
