# 大纲生成改造方案（v2）

> 状态：已定稿，按 P0 → P1 → P2 → P3 分期实施；P0（世界观与第一卷大纲拆分）、P1（台账/方向/骨架/简报）、P2a（角色/势力需求单 + 简报落库）、P2b（按简报补全势力/角色并回写 must_cast）、P3（伏笔意向注入章节规划 + 差异回执）、台账快照落库、角色前置（大纲前预生成角色、大纲后接入戏份）、第一卷规划向导与开篇策略、简报对照落库、需求单可编辑、阶段档案自动生成、伏笔新埋意向、世界观重写提示、预生成残留复用、角色出场阶段可编辑（分配前置）、规划质量统计、规划链路端点测试、部分复用与残留清理、任务中心化与草稿保存、所有任务统一进度页、子任务分页、任务页紧凑布局、规划任务失败重试、结果页操作与滚动修复、任务页头部精简、候选标签收紧、思考区展示、任务终止、需求单页内分页编辑、长文本字段扩容、章节规划摘要字数约束、正文页摘要按钮化、思考章节 ID 换算、失败任务重试入口、联网角色模板库已完成。
> 本文是设计说明，不是现状描述；当前代码行为以 `PROJECT.md` 为准。
> 最后更新：2026-12-07。

## 1. 要解决的问题

现状有三处黑盒：

1. **开书**：世界观与第一卷大纲捆在同一个 `NovelBlueprint` 里，一次生成、一次保存；
   8 个问答槽位没有一条关于第一卷剧情，第一卷主题还写死为"熟悉规则"。
2. **续卷**：新卷生成只喂项目/世界观/角色，看不到前卷；分支由模型独断；`outline_theme` 前端从未发送。
3. **产物**：大纲页只读、只能整卷重写；校验只看"1 卷 + 字段长度"，不检查是否兑现用户要求。

## 2. 目标与非目标

- 目标：把"一次生成、事后补救"改成 **盘点 → 对齐 → 骨架 → 生成 → 对照** 的闭环；开书与续卷共用一条流水线。
- 非目标：不改任务系统、不引入新依赖、不动正文/审读/一致性核对逻辑。

## 3. 设计原则

1. 台账由代码抽取，模型只归纳，防止"分析"阶段编事实。
2. 分支由用户决定，AI 只提案，每个候选带依据标签。
3. 校验必须确定性，不用模型自评当唯一判据。
4. 对话是小调用（同步）；大纲生成仍是后台任务（`store.start()`）。
5. 旧入口保留，"快速生成"永远可用，规划是增值路径。
6. 一份代码两处用：第一卷与第 N 卷共用流水线，只有台账不同。

## 4. 流水线

```
开书（volume=1）                          续卷（volume≥2）
  世界观（项目/世界/力量/金手指/势力）        台账（前卷）
  主角（按 protagonist_mode）                  ↓
        ↓                                 方向候选 + 自定义循环
     ┌──────────── 共用部分 ────────────┐
     │ 台账 → 方向候选 → 骨架 → 需求单    │
     │ → 势力 → 角色 → 分配 → 大纲 → 校验 │
     └──────────────────────────────────┘
```

| 步 | 产物 | 落库 |
|---|---|---|
| 台账 | 成果/代价/未了事项/人物现状/节奏画像 | 随请求（跨卷状态机后续再说） |
| 方向候选 | 2–3 套方案 + 依据标签 | 随请求 |
| 骨架 | 3–4 阶段（含第一卷开篇策略） | 随请求 |
| 需求单 | 角色需求 + 势力需求 | 随请求 |
| 势力 | 新建 ≤2 / 复用清单 | `novel_faction` |
| 角色 | 角色 + 归属 | `novel_character` |
| 分配 | 阶段 × 角色 | `novel_volume_character` |
| 大纲 | 大纲/分卷/节点 | `novel_outline*` |
| 对照 | 命中/缺失清单 | 任务回执 |

## 5. 关键决策

| # | 决策 | 理由 |
|---|---|---|
| 1 | 世界与第一卷大纲拆成两个产物、两次确认 | 现在捆在 `NovelBlueprint`，改一边另一边漂移 |
| 2 | 第一卷复用续卷流水线（台账为空） | 一份代码，行为一致 |
| 3 | 续卷顺序：需求单 → **势力 → 角色** → 分配 → 大纲 | 角色按 `faction_name` 匹配势力，名单不先定会造重复势力 |
| 4 | 开书顺序：世界（含势力）→ **主角** → 骨架 → 配角需求 → 势力补充 → 配角 → 分配 → 大纲 | 骨架要围绕主角实际能力写 |
| 5 | 禁止自由建势力，只允许需求单声明的；主角建宗作为受控例外 | 现状 `new_factions` 由每批角色各自创建 |
| 6 | 大纲 `beats` 只加 `stage_index`，不加 `character_ids` | 出场分配落 `novel_volume_character` |
| 7 | 第一卷主题不再写死，改为方向候选 | 悬疑/末世/言情不该套同一模板 |
| 8 | 校验全确定性；失败先按简报重试一次，仍失败只标红不阻断 | 与现有逐章 hint 重试一致 |
| 9 | P0/P1 不新增表；简报随任务请求持久化 | 先验证交互 |
| 10 | 旧"快速生成"入口保留 | 降流失、可回滚 |
| 11 | 世界观重写后提示"第一卷可能需要重规划" | 堵住两条重写路径漂移 |

## 6. 数据契约

### 台账

```json
{"volume_number": 2,
 "achievements": [{"kind": "skill", "text": "获得技能·破障", "chapter": 12, "quote": "…"}],
 "costs": [{"text": "身份暴露", "chapter": 18}],
 "open_items": [{"kind": "foreshadow", "id": 5, "title": "…", "planted_chapter": 9}],
 "characters": [{"id": 3, "name": "沈青", "state": "重伤未愈", "arc_stage": "起"}],
 "rhythm": {"chapters": 31, "words": 96000, "climax_chapters": [24, 30]},
 "ending_hook": "…"}
```

### 方向候选

```json
{"digest": "上一卷完成能力获取但未验证；文风冷硬；玄幻节奏偏爽",
 "candidates": [{"id": "A", "function": "兑现/验证", "headline": "…", "main_conflict": "…",
   "opponent": "监察司", "key_events": ["…"], "ending_hook": "…",
   "basis": [{"dimension": "前卷台账", "detail": "第 12 章获得技能，尚未使用"},
             {"dimension": "类型", "detail": "玄幻：发育后需兑现"},
             {"dimension": "世界观", "detail": "动用灵脉会被记录"},
             {"dimension": "文风", "detail": "冷硬短句 → 冲突写实"}],
   "risk": "爽点强、感情线弱"}]}
```

### 骨架

```json
{"function": "兑现/验证", "theme": "…", "opening_strategy": "事件开场（仅第一卷）",
 "stages": [{"index": 1, "goal": "…", "obstacle": "…", "result": "…",
             "payoff": ["skill:破障"], "hook": "…"}],
 "ending_state": "…"}
```

### 需求单

```json
{"characters": [{"slot": "反派", "count": 1, "function": "压制验证", "faction": "监察司",
                 "stages": [2, 3], "traits": ["掌握克制手段"]}],
 "factions": [{"mode": "new", "name": "监察司", "type": "官方监管", "goal": "…", "relation": "…"},
              {"mode": "reuse", "id": 7}]}
```

### 简报

```json
{"volume_number": 2, "function": "兑现/验证", "theme": "…", "main_conflict": "…",
 "stages": [...], "must_events": ["技能首次公开使用"], "must_not": ["主角死亡"],
 "must_cast": [{"character_id": 12, "role": "阻碍者", "stages": [2, 3]}],
 "foreshadow_intent": {"consume": [5], "plant": [{"title": "…", "scope": "…"}]},
 "ending_hook": "…", "word_range": [20000, 30000]}
```

### 结构变更

- `BeatDraft` 增加 `stage_index: int | None`（有简报时必填）。
- P2：`novel_outline_volume.plan_brief` JSON 列（schema.sql / migrate / deployment SQL / 文档四份材料同步）。
- 开书拆产物：`NovelBlueprint` → `WorldBlueprint`（project/world/power/cheat/factions）+ 复用 `OutlineDraft`。

## 7. 接口

### P0（开书解耦）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/novel-assistant/from-form/tasks`、`/from-template/tasks` | 只生成世界观与男女主 |
| POST | `/writing/projects/{id}/outline/tasks` | 第一卷大纲独立生成 |

### P1（续卷规划，不新增表）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/writing/projects/{id}/outline-plan/ledger?volume_number=` | 代码台账 |
| POST | `/writing/projects/{id}/outline-plan/directions` | 方向候选 |
| POST | `.../directions/regenerate` | 带 `custom_text` + `rejected` 重生成 |
| POST | `.../directions/adopt` | 自定义文字结构化 |
| POST | `.../skeleton` | 起草/重起骨架 |
| POST | `.../brief` | 汇总简报 |
| POST | `/writing/projects/{id}/outline/tasks` | 现有接口，请求体加 `brief` |

### P2 / P3

- P2：`.../factions/tasks`、`.../characters/tasks`（按需求单）、`.../allocate`；`plan_brief` 落库。
- P3：章节规划注入 `foreshadow_intent`；生成后差异回执。

## 8. 角色与提示词

| 角色 | 变更 |
|---|---|
| `OUTLINE_DIRECTOR` | 新增：方向候选（digest + candidates） |
| `OUTLINE_SKELETON` | 新增：阶段骨架 |
| `FACTION_DESIGNER` | 新增：按需求单生成势力 |
| `SUPPORTING_CHARACTERS` | 改：支持"按需求单"模式，禁止超额 |
| `OUTLINE` | 改：读简报、beats 带 `stage_index`、遵守 must_events/must_not |
| `WORLD_BUILDER` | 复用：开书的世界单独生成 |
| 世界观蓝图 prompt | 改：只生成世界，不再生成大纲；去掉主题写死 |

技能复用现有目录，不新增。

## 9. 校验

| 检查 | 失败处理 |
|---|---|
| 每个 `stage_index` ≥1 个 beat | 重试一次 |
| `must_events` 归一化子串命中节点标题/摘要 | 列缺失清单 |
| `must_not` 不得出现 | 直接报错 |
| `must_cast` 在 `novel_volume_character` 且阶段重叠 | P2 起 |
| 第一卷：金手指/主角目标出现在节点；开篇策略与前三章不矛盾 | 标红 |

## 10. 分期与验收

| 期 | 内容 | 验收 |
|---|---|---|
| P0 | 世界/第一卷拆产物，世界单独保存 | 世界存完可只生成大纲；现有测试通过 |
| P1 | 台账 + 方向 + 骨架 + 简报 | ≤2 次重生成可出方案；阶段覆盖 100% |
| P2 | 需求单 + 按简报补全势力/角色 + 分配 | 按单生成不超额；归属命中；`must_cast` 回写简报 |
| P3 | 伏笔意向 + 差异回执 + 台账快照 | 伏笔意向进入章节规划；缺失项逐条回执；台账按卷存档 |

## 11. 风险

| 风险 | 对策 |
|---|---|
| 开书路径变长 | 保留"直接生成"；规划标注"推荐长篇" |
| 世界已存、大纲未生成的中间态 | 项目页提供"继续生成第一卷大纲"入口 |
| 模型无视简报 | 确定性校验 + 一次 hint 重试 + 回执标红 |
| 世界观膨胀 | 新建势力 ≤2、角色定额、复用优先 |
| 回滚 | 新入口独立；P1 前无库变更 |

## 12. 成功指标

- 开书完成率、生成后 10 分钟内重写比例、简报必含事件命中率、阶段覆盖率。
