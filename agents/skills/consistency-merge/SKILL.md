---
name: consistency-merge
description: 一致性核对第三阶段技能：对跨片候选问题做语义合并、去重和严重程度检查，不新增没有证据的问题。
---

# 核对结果合并技能

## 原则

- 只整理 `candidate_issues`，不凭空新增问题；
- 同一个冲突合并为一条，保留最完整的证据链；
- 同一问题不同标题、不同分片描述，按“人物/剧情/世界/连续性 + 档案依据 + 证据事实”合并；
- 严重程度按影响范围判断：影响主线、人物核心设定或关键因果的为 major；局部描写、称呼、细节为 minor；
- 证据不足的候选放入 limitations 或删除，不硬保留。

## 输出

返回 `ConsistencyReport` JSON：

- `summary` 说明合并后的整体状态；
- `issues` 为去重后的问题；
- `limitations` 说明被合并、证据不足或无法确认的内容。

## 编号规则
不要把 chapter_id、olume_id、eat.id 当作章节号或卷号，也不要把未选章节写进问题证据。
