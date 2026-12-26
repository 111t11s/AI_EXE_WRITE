# Novel data model v1.1

> ⚠️ 部分清单已过时（表别名列表缺表）。以 `db/schema.sql` 与 `PROJECT.md` §6 为准。

This is the new canonical structure for the novel-design workflow. The legacy XML mapper and `DataBaseManager` have been removed from the project.

## Files

- `models.py`: Pydantic contract used by generation, API responses, and persistence code.
- `schema.sql`: fresh MySQL 8 schema. Apply it to an empty database; it does not migrate or alter an existing database.
- `accounts.py`: account/session tables and salted password hashing.
- `migrate_accounts.py`: idempotent ownership migration for existing databases.
- `migrate_project_trash.py`: additive, idempotent migration for project recycle-bin timestamps and the purge index. Run `python -m db.migrate_project_trash` when upgrading an existing database.
- `migrate_public_library.py`: opt-in book publication and the public-library index. Run `python -m db.migrate_public_library` before upgrading an existing installation; existing books remain private.
- `migrate_volume_characters.py`: additive, idempotent migration for per-volume character scenes. Run `python -m db.migrate_volume_characters` when upgrading an existing MySQL database.
- `migrate_character_relationships.py`: additive, idempotent migration for character relationship edges. Run `python -m db.migrate_character_relationships` when upgrading an existing MySQL database; `deployment/character-relationships.sql` is the equivalent schema-admin migration.
- `character_progress.py` / `migrate_character_progress.py`: chapter-scoped, evidence-backed character facts. Run `python -m db.migrate_character_progress` before enabling automatic body-to-profile synchronization; `deployment/character-progress.sql` is the equivalent schema-admin migration.
- `generation_jobs.py` / `migrate_generation_jobs.py`: task-center history stored in `app_generation_job`, restored on service start and removed only by the user. Run `python -m db.migrate_generation_jobs` when upgrading an existing database; `deployment/generation-jobs.sql` is the equivalent schema-admin migration.
- document_topics.py / migrate_document_topics.py: uploaded/pasted text topic reports stored in app_document_topic. Run deployment/document-topics.sql as a database administrator when upgrading; deployment/document-topics.sql is the schema-admin equivalent.
- setting_expansion.py / migrate_setting_expansion.py: existing-setting expansion reports stored in app_setting_expansion. Run deployment/setting-expansion.sql as a database administrator when upgrading.
- entity_reviews.py / migrate_entity_reviews.py: pending new character/faction reviews from consistency checks stored in app_entity_review; approving writes novel_character/novel_faction, replacing rewrites the chapter with an existing entity.
- foreshadows.py / misc_notes.py / migrate_story_notes.py: foreshadow planting/consumption and misc notes stored in novel_foreshadow/novel_misc_note; deployment/story-notes.sql is the schema-admin migration.
- migrate_foreshadow_misc_scope.py / deployment/foreshadow-misc-scope.sql: adds foreshadow level + target volume and misc scope/volume/merge/manual-override columns and replaces the misc unique key with a lookup index.
- migrate_world_template.py: adds novel_world.template JSON for the structured world template; deployment/world-template.sql is the schema-admin migration.
- migrate_foreshadow_planning.py: adds volume-level minimum foreshadows, categories, target word range and plot progression; deployment/foreshadow-planning.sql is the schema-admin migration.
- migrate_chapter_cast.py: creates novel_chapter_character for chapter-level supporting cast allocation; deployment/chapter-cast.sql is the schema-admin migration.
- migrate_chapter_check_state.py: adds novel_chapter.check_state JSON for the effective draft word range, self-check notes, review report and conformance report; deployment/chapter-check-state.sql is the schema-admin migration.
- migrate_chapter_plan_structured.py: adds novel_chapter.plan JSON for structured theme/contract/cast/scenes chapter plans; deployment/chapter-plan-structured.sql is the schema-admin migration.
- migrate_foreshadow_chapters.py: creates novel_foreshadow_chapter for cross-chapter foreshadow planting links; deployment/foreshadow-chapters.sql is the schema-admin migration.
- migrate_consistency_approvals.py: creates app_consistency_approval so consistency repair suggestions appear in the approval center; deployment/consistency-approvals.sql is the schema-admin migration.
- migrate_expected_words.py: adds novel_project.target_word_count for the whole-book expected word budget; deployment/expected-words.sql is the schema-admin migration.
- migrate_volume_ratio.py: adds novel_project.volume_ratio for 343/352/3223 volume splitting; deployment/volume-ratio.sql is the schema-admin migration.
- migrate_generation_requests.py: adds app_generation_job.request so failed generation tasks can restore their original form input; deployment/generation-requests.sql is the schema-admin migration.
- migrate_character_template_roles.py: adds app_character_template.role_position, role_functions and lead_candidate, and maps legacy category values; deployment/character-template-roles.sql is the schema-admin migration.
- `reset_password.py`: interactive administrator password reset that revokes all sessions.

小说和问答会话使用 `account_id` 绑定账号，所有子资源沿外键链继承小说归属。API 自动填写账号 ID，不接受客户端指定或修改归属。已有小说统一绑定 `admin` 的命令见 [部署说明](../deployment/README.md#账号与旧小说迁移)。

## Entity flow

```text
design session -> project -> world version
                         ├── regions
                         ├── power system -> ordered ranks
                         ├── cheat system
                         ├── factions
                         ├── characters -> character relationships
                         ├── outline version -> volumes -> plot beats
                         └── chapters
```

The generation boundary is `NovelBlueprint`: one project, one world setting, a power system, a cheat system, factions, characters, and a versionable multi-volume outline. The assistant's collected questionnaire answers are stored in `DesignSessionData` until the user confirms generation.

描述型内容统一使用 `LONGTEXT`，包括世界规则、地域资源、力量机制、等级能力、金手指限制、势力关系、人物性格、角色能力、主题和伏笔。这样便于保存自然语言段落、Markdown 或带层次的长篇说明，不需要在构建阶段拆成 JSON 数组。只有问答会话的 `collected_data` 保留 JSON，因为它需要按字段逐项更新。

## Table aliases

Every table in `schema.sql` carries the matching Chinese name as a MySQL table comment. Every data column also has a MySQL `COMMENT` describing its meaning in Chinese. MySQL clients show these as table and column remarks.

Primary keys, foreign keys, ordering/version fields, status values, timestamps, and long-text descriptions are all annotated. `collected_data` is the only JSON payload in the schema.

| Table | 中文别名 |
|---|---|
| `novel_project` | 小说项目表 |
| `novel_design_session` | 设定问答会话表 |
| `novel_design_message` | 设定问答消息表 |
| `novel_world` | 世界观版本表 |
| `novel_region` | 世界地域表 |
| `novel_power_system` | 力量体系表 |
| `novel_power_rank` | 力量等级表 |
| `novel_cheat_system` | 金手指设定表 |
| `novel_faction` | 势力阵营表 |
| `novel_character` | 小说角色表 |
| `novel_character_relationship` | 角色关系表 |
| `novel_outline` | 小说大纲版本表 |
| `novel_outline_volume` | 大纲分卷表 |
| `novel_plot_beat` | 剧情节点表 |
| `novel_volume_character` | 分卷角色戏份表 |
| `novel_chapter` | 小说章节表 |
| `novel_character_progress` | 正文人物进展档案表 |

## CRUD 接口

启动 `python main.py` 后可在 `http://localhost:8000/docs` 查看和调用接口。连接读取项目 `.env` 中的 `DB_HOST`、`DB_PORT`、`DB_USER`、`DB_PASSWORD`、`DB_NAME`，使用已经创建的表。

如果远程 MySQL 账户设置了 `REQUIRE SSL`，在项目 `.env` 中添加 `DB_TLS_REQUIRED=true`，然后重启应用。可设置 `DB_TLS_CA` 为可信 MySQL CA 的 PEM 文件路径以验证服务端证书；填写 CA 也会启用 TLS。未填写 CA 时，连接会加密，但不会验证服务端证书。后端与 MySQL 同机、使用本地账户时，可以保留默认设置。

这些接口也可通过 [小说数据 MCP 服务](../agents/mcp/README.md) 调用。

描述字段的 API 类型是文本。对于旧版数据库中仍为 `JSON` 的描述列，接口会把文本写成 JSON 字符串；已有数组或对象会以 JSON 文本返回，更新其他字段时保留其原始结构。`collected_data` 仍直接接收和返回 JSON 对象。数据库字段类型变更后应重启应用以刷新识别结果。

每个资源的路径前缀为 `/api/v1`。集合支持 `POST`（新增，返回 `201` 和完整记录）及 `GET`（列表）；在集合路径后加 `/{id}`，支持 `GET`（详情）、`PATCH`（局部更新，返回更新后的记录）及 `DELETE`（成功返回 `204`）。除问答会话使用服务端生成的 UUID 外，记录 ID 均为数据库生成的整数。

| 集合路径 | 可选筛选字段 |
|---|---|
| `/projects` | `status` |
| `/design-sessions` | `project_id`、`status` |
| `/design-messages` | `session_id` |
| `/worlds` | `project_id`、`is_current` |
| `/regions` | `world_id` |
| `/power-systems` | `world_id` |
| `/power-ranks` | `power_system_id` |
| `/cheat-systems` | `world_id` |
| `/factions` | `world_id` |
| `/characters` | `project_id`、`faction_id`、`role`、`status` |
| `/character-relationships` | `source_character_id`、`target_character_id` |
| `/outlines` | `project_id`、`status` |
| `/outline-volumes` | `outline_id` |
| `/plot-beats` | `volume_id` |
| `/chapters` | `project_id`、`volume_id`、`chapter_number`、`status` |

列表使用 `limit`（默认 20，最大 100）和 `offset`（默认 0）分页，返回 `items`、`limit`、`offset` 和 `has_more`。分卷、章节、剧情节点、等级、消息和版本按各自的业务序号排序。例如，`GET /api/v1/chapters?project_id=12&status=draft&limit=10` 查询项目 12 的草稿章节。

`PATCH` 只修改提交的字段，允许给可空字段传 `null` 来解除关联，例如 `PATCH /api/v1/chapters/34` 传 `{"volume_id": null}`。记录 ID、时间戳和所属父记录不可修改。角色所属势力、章节所属分卷以及关系两端的角色必须属于同一小说项目。将一个世界观版本设为当前版本会取消该项目其他版本的当前状态。普通删除会先将项目移入回收站并保留七天；期间可恢复或立即彻底删除，七天后后台自动彻底删除。彻底删除会清理项目关联的问答会话、世界观、章节、角色、大纲、人物进展档案及其下级数据。

回收站接口为 `GET /api/v1/projects/trash`、`POST /api/v1/projects/{id}/restore` 和 `DELETE /api/v1/projects/{id}/purge`。

## 书籍发布与公共书架

作者在小说概览点击「发布书籍」后，任何人都可以在 `/public.html` 阅读。发布默认关闭；只有所属账号可以通过 `PATCH /api/v1/projects/{id}` 的 `{"is_public": true}` 发布，或用 `false` 取消发布。管理员查看他人的小说时同样没有发布和编辑权限。

公共只读接口无需登录：`GET /api/v1/public/projects`（分页书架）、`GET /api/v1/public/projects/{id}`（书籍简介）、`GET /api/v1/public/projects/{id}/chapters`（分页目录）和 `GET /api/v1/public/projects/{id}/chapters/{chapter_id}`（正文）。公共接口仅提供书名、类型、简介、作者昵称、连载状态、更新时间和已有正文，不公开世界观、大纲、角色档案、章节规划或问答记录。正文为空的章节不出现在目录中，所有非空正文都会随书籍公开，包括草稿和审读后的正文。

公开阅读直接读取作者的原始数据，修改正文、标题、简介及增删章节会自动同步，无需重复发布。书架更新时间取书籍与已有正文的最近更新时间；已打开的公共页面每 30 秒检查更新，也可点击「刷新内容」。取消发布或移入回收站后，公共接口立即停止提供书籍和正文；移入回收站不改变发布开关，恢复后保留原发布状态。

不存在的记录返回 `404`，重复序号、版本号或无效关联返回 `409`，请求字段校验失败返回 `422`，数据库不可用时返回 `503`。`/novel-assistant` 的问答会话仍保存在内存中；确认生成后，助手通过 MCP 将验证通过的项目和世界观写入数据库。
- migrate_creation_plans.py: creates app_creation_plan and app_creation_entity for the creation workshop (world seed, faction/character drafts, lock state); deployment/creation-plans.sql is the schema-admin migration.
- creation_plans.py: project-scoped creation plan, world-seed JSON and draft-entity CRUD; only locked entities are intended to participate in later plot allocation.
- migrate_creation_discussions.py: creates app_creation_entity_version and app_creation_message, and backfills the current snapshot for existing creation entities; deployment/creation-discussions.sql is the schema-admin migration.
- migrate_creation_allocation.py: adds app_creation_plan.allocation for the volume plot allocation; deployment/creation-allocation.sql is the schema-admin migration.
- migrate_creation_finalized_version.py: adds app_creation_entity.finalized_version so changed drafts update formal novel_faction/novel_character rows; deployment/creation-finalized-version.sql is the schema-admin migration.
- migrate_creation_seed_draft.py: adds app_creation_plan.seed_draft for resumable world-seed cards; deployment/creation-seed-draft.sql is the schema-admin migration.
- migrate_creation_stage_constructs.py: adds app_creation_plan.stage_constructs for new-novel five-stage constructs and settings; deployment/creation-stage-constructs.sql is the schema-admin migration.
- novel_creation_drafts.py / migrate_novel_creation_drafts.py: account-scoped new-novel five-stage drafts stored in app_novel_creation_draft; deployment/novel-creation-drafts.sql is the schema-admin migration.
- migrate_character_template_shared.py: adds app_character_template.is_shared for account-wide template sharing; deployment/character-template-shared.sql is the schema-admin migration.
- migrate_plot_template_classification.py: adds app_plot_template.plot_scope, plot_functions, applicable_stages, conflict_scale, expected_words_min/max and expected_words_basis; deployment/plot-template-classification.sql is the schema-admin migration.
- migrate_plot_template_layout.py: adds app_plot_template.conflict_construction, faction_analysis, cast_analysis and usage_advice for plot-layout analysis; deployment/plot-template-layout.sql is the schema-admin migration.
- migrate_plot_template_analysis.py: adds app_plot_template.foreshadowing and connections for plot-layout analysis; deployment/plot-template-analysis.sql is the schema-admin migration.
- migrate_character_template_analysis.py: adds app_character_template.analysis for visible analysis notes; deployment/character-template-analysis.sql is the schema-admin migration.
- migrate_character_template_category.py: adds app_character_template.category for card filters; deployment/character-template-category.sql is the schema-admin migration.
- migrate_character_template_charm.py: adds app_character_template.charm for character-charm details; deployment/character-template-charm.sql is the schema-admin migration.
- migrate_template_factions.py: adds app_character_template.factions (character's faction names) and app_faction_template.members (member character names) for the character↔faction template link; deployment/template-factions.sql is the schema-admin migration.
- migrate_character_template_skills.py: adds app_character_template.skills for the optional character skill archive; deployment/character-template-skills.sql is the schema-admin migration.
- migrate_account_default_model.py: adds app_account.default_model for the per-account default model; deployment/account-default-model.sql is the schema-admin migration.
- migrate_faction_alignment.py: adds alignment（绝对正义/结果正义/中立/利己之恶/绝对邪恶）and behavior（守序/务实/混乱）to novel_faction and app_faction_template; deployment/faction-alignment.sql is the schema-admin migration.
