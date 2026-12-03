---
name: consistency-verify
description: 一致性核对第四阶段技能：逐条检查候选问题的正文引文和档案依据是否真实、相关并足以支持结论，剔除无法验证的问题。
---

# 逐条验证技能

## 每条的检查顺序

1. 正文 `evidence.chapter_id` 是否属于本次核对章节（`selected_chapters`，或仅用于伏笔回收比对的 `auxiliary_chapters`）；
2. `evidence.quote` 是否为该章连续原文；
3. `basis.kind`、`basis.record_id` 是否存在；
4. `basis.field` 是否确实是可用于对照的设定字段；
5. `basis.quote` 是否为该字段连续原文；
6. 正文与档案是否真的冲突，而不是未来计划、合理成长或叙述者误解；
7. 修改建议是否基于档案且可执行。

## 处理

- 全部通过：保留；
- 证据或档案无法验证：删除，并写入 limitation；
- 只能部分确认：降级为 minor 或保留为限制说明；
- 引用了 `auxiliary_chapters` 的问题，只放行伏笔回收/前后衔接类，且 `basis.kind` 必须是 `foreshadow`；其他类别引用辅助章节一律删除；
- 不新增候选问题；
- 不修改原文和档案。

## 输出

返回验证后的 `ConsistencyReport` JSON，只保留已确认问题。

## 编号规则
chapter_id 是数据库主键，不是章节号；验证问题前先确认该 ID 属于 `selected_chapters`，或属于 `auxiliary_chapters` 且问题在核对伏笔回收。未选章节（且不是辅助章节）的 ID 只能作为未覆盖限制，不能作为问题证据。
