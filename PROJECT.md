# 项目说明 · 墨间小说工作台（AITXT）

> 本文件是**给后续任务（新会话、新智能体、新同事）看的项目全貌**。开工前先读完对应的章节，不要靠猜。
> 维护规则见文末 §19；`README.md` 是**功能变更日志**（按时间追加的"做了什么"），本文件是**当前状态的说明书**（"现在是什么样"），两者不要混写。
> 最后核对：2026-12-20，基线提交 `5c9213f`（`master`）。文中 `路径:行号` 便于定位，行号会随改动漂移，优先按符号名搜索。

---

## 1. 这个项目是什么

**墨间**是一个 AI 网文创作平台：用户建书 → 生成世界观 → 分卷大纲 → 配角 → 章节规划 → 正文 → 审读 → 一致性核对 → 修复，每一步都是**落库的后台任务**，可在"任务中心"查看进度与结果。

- 形态：FastAPI 单体应用，同时提供 `/api/v1/*` JSON 接口和托管在 `/` 的原生 JS 工作台（无构建步骤）。
- 多账号：每个账号独立书架；管理员可只读查看全部账号的作品。
- 两种客户端：Web（同源）、Android（Capacitor 壳，指向远程 API）。
- 可选：作品发布到"公共书库"，未登录可只读阅读。

它的技术特点不在"调用大模型写作"，而在三点，改代码前必须理解：

1. **一切生成都经后台任务**：同步接口只负责快速返回 job id，重活跑在 `asyncio` 任务里，进度通过 SSE 推送并持久化到 `app_generation_job`。
2. **生成结果必须过程序校验**：字符数区间、JSON 结构、引文逐字命中，校验不过就不落库；一致性报告里对不上原文的问题会被丢弃而不是采信。
3. **写作方法被"蒸馏"成技能文件**，按题材、任务、章序条件自动注入 prompt，运行时不再读原始教程资料。

---

## 2. 快速开始

```powershell
# 启动（仓库根目录，Windows PowerShell）
.\.venv\Scripts\python.exe -X utf8 main.py

# 浏览器打开
#   http://127.0.0.1:8001/        工作台
#   http://127.0.0.1:8001/docs    Swagger（ENABLE_API_DOCS 为真时）
#   http://127.0.0.1:8001/healthz 健康检查
```

- 端口来自 `.env` 的 `PORT`（当前 8001），改端口以终端打印的"工作台"链接为准。
- 启动时会把 `AITXT_API_BASE_URL` 设为 `http://127.0.0.1:<PORT>/api/v1`（`main.py:156`），供 MCP 自调用；若已在 `.env` 配了 `AITXT_API_BASE_URL`，必须指向同一个 API。
- 前端无需单独启动：`main.py:142` 用 `StaticFiles` 把 `frontend/` 挂在 `/`。
- `.env` 缺 `DB_*` 时：静态页仍能打开，但数据接口返回 503「数据库连接未配置」；缺模型密钥时：页面可用，生成接口报模型未配置。
- 服务启动会做三件事：幂等补 `novel_project.target_word_count`（`main.py:28`，失败仅告警）、从数据库恢复任务历史并把上次未完成的任务标记为中断（`main.py:159`）、起一个小时后执行的回收站过期清理任务（`main.py:32`）。

测试（**必须**用 `python -m pytest`，直接调 `pytest.exe` 会因 `sys.path` 缺少仓库根而 `ModuleNotFoundError: agents`）：

```powershell
# 全量（⚠️ 会卡在几个挂起用例上，见 §14.3；先按文件跑更稳）
.\.venv\Scripts\python.exe -m pytest tests -q
# 单文件
.\.venv\Scripts\python.exe -m pytest tests\test_accounts.py -q
# 根目录两个冒烟脚本（不属于 tests/）
.\.venv\Scripts\python.exe -m pytest test_deployment.py test_writing_workflow.py -q
```

测试默认使用**内存 sqlite**（把 `db/schema.sql` 的 MySQL DDL 正则翻译过去），不碰真实 MySQL；但 `TestClient` 会触发 lifespan，其中 `ensure_expected_words` 会尝试连 `.env` 里的真实库并失败告警。跑测试前把 `DB_*` 指向本地或置空更干净。`$env:LOG_FILE` 可指向仓库外避免写 `logs/ai_write.log`。

---

## 3. 总体架构

```
浏览器 / Android(WebView)
        │  HTTP + Bearer token
        ▼
FastAPI app (main.py)
  ├── /api/v1/*        26 个 router：CRUD、写作、一致性、任务、审批、模板库、创作工作台、选题…
  ├── /                frontend/ 静态文件（no-cache）
        │
        ├── api/* 服务层 ────► db/* 数据层（SQLAlchemy Core，无 ORM）──► MySQL 8
        │        │
        │        └── JobStore（内存字典 + app_generation_job 持久化）
        │                 └── asyncio 任务 → agents/* → OpenAI 兼容网关
        │
        └── agents/mcp/server.py（stdio MCP server）
                 ▲ 智能体经 MCP 调工具
                 └── 工具内部用 httpx 回调本项目自己的 /api/v1（带用户 token）
```

最反直觉的一点：**智能体不直接读数据库**。`agents/` 里的 CrewAI Agent 通过 stdio MCP 工具拿到"读世界观/读大纲/读角色"等能力，这些工具其实是 `agents/mcp/server.py` 用 httpx 请求本项目自己的 REST 接口，token 由 ContextVar `core/identity.AUTH_TOKEN` 透传。所以：改数据访问逻辑时，API 和 MCP 会一起变；调试智能体"读到什么"等价于调试 API 返回什么。

分层职责：

| 层 | 目录 | 只做这些事 |
|---|---|---|
| 入口/装配 | `main.py`、`core/` | 创建 app、挂路由、中间件、日志、配置、模型清单 |
| 接口 | `api/` | 鉴权、参数校验、权限、任务编排、错误码翻译 |
| 数据 | `db/` | 表定义、SQL、事务、迁移脚本 |
| 智能体 | `agents/` | 角色 prompt、技能加载、模型调用、输出解析 |
| 前端 | `frontend/` | 纯原生 JS 的单页工作台 + 公共阅读页 |
| 部署 | `deployment/`、`mobile/`、`tools/` | systemd/nginx、安装脚本、Capacitor 壳、打包 |

---

## 4. 目录与文件职责

### 4.1 根目录

| 路径 | 说明 |
|---|---|
| `main.py` | 应用入口：26 个 router 装配、lifespan（迁移补列、任务恢复、回收站清理）、`uvicorn.run` |
| `README.md` | **功能变更日志**，120 条左右按时间追加的功能说明，也含部分部署指引 |
| `docs/outline-plan.md` | 大纲生成改造设计：开书拆分、方向/骨架/需求单/分配、分期与验收（P0 已落地） |
| `数据架构新.md` | ⚠️ **已严重过时**的历史设计稿（说 10 张表、根表 `novel_book`），与代码不符，只作溯源参考，见 §16 |
| `test_deployment.py` | 独立冒烟：旧访问口令/CORS、前端缓存头、版本号 |
| `test_writing_workflow.py` | **共享测试基建**：`create_test_db()` 把 schema.sql 翻译成 sqlite，被 28 个测试文件 import；含一条 MCP 端到端冒烟 |
| `requirements.txt` / `requirements-server.txt` | 全量依赖 / 服务器最小依赖（发布包用后者） |
| `logs/`、`outputs/`、`dist/`、`meterials/` | 运行日志、开发临时脚本与截图、发布产物、写作原始资料（**运行时从不读取**） |

### 4.2 `core/`

| 文件 | 职责 |
|---|---|
| `config.py` | Pydantic Settings，`.env` 驱动；HOST/PORT/DB_*/模型密钥/日志/请求限额/CORS/`AUTH_SESSION_HOURS` |
| `model_config.py` | **模型清单唯一来源**：DeepSeek/GPT/Qwen/Loonlink 四组共 16 个档位，强制"恰好一个 `main_model`"（当前 `DEEPSEEK_FLASH`），`THINKING_CAPABLE_MODELS` 标记实测可返回思考内容的 7 个档位（含 `thinking` 布尔值），密钥只从环境变量注入 |
| `models.py` | 把模型清单转成 `ModelProfile`；`resolve_profile(id)` 解析档位、`default_profile_id()` 回退主模型、`safe_error_reason()` 脱敏 `sk-*` |
| `identity.py` | ContextVar `AUTH_TOKEN`，把当前用户令牌传给 MCP 子进程 |
| `app_logging.py` | 单例日志、轮转、JSON 格式、请求 ID、`configure_external_logging()` |
| `middleware.py` / `static.py` / `exceptions.py` | 请求日志中间件 / 静态文件强制 `Cache-Control: no-cache` / 自定义异常 |

### 4.3 `api/`（51 个文件）

按职责分四类：

- **通用 CRUD 与契约**：`novel_contracts.py`（18 个资源的声明式定义）、`novel_crud_api.py`（据此自动生成 5×18 条路由）、`novel_schemas.py`、`novel_tables.py`、`ownership.py`（归属校验）、`database.py`（事务 + MySQL 错误码翻译）。
- **写作与生成**：`novel_writing_api.py`（最大，约 144 KB，所有生成类接口）、`writing_schemas.py`（约 63 KB，请求/回执模型与长度校验）、`novel_writing_store.py`（落库：大纲/章节/正文/人物进展）、`chapter_contract.py`（从规划派生章节契约，不落库）、`character_progress.py`、`character_profiles.py`、`novel_assistant_api.py`（设定问答、新建小说阶段对话与草稿、新建作品、世界观模板解析）、`outline_plan_api.py`（P1 大纲规划：台账/方向/骨架/简报）、`outline_plan.py`（台账抽取、简报组装与生成后对照）。
- **核对与治理**：`novel_consistency_api.py`（约 120 KB，四阶段核对 + 修复 + 新实体审核）、`consistency_scope.py`（上下文预算与检索）、`generation_jobs.py`（任务中心 + SSE）、`generation_stream.py`（SSE 编码与心跳）、`approvals_api.py`（审批中心聚合）、`entity_reviews.py`。
- **周边**：`account_api.py`、`model_api.py`、`document_topics_api.py`、`story_notes_api.py`（伏笔/杂记）、`novel_export_api.py`、`public_library_api.py`、`project_trash_api.py`、`project_stats_api.py`、`novel_character_progress_api.py`、`novel_canon_api.py`（正典账本与 L0 检查）、`novel_issue_api.py`（一致性问题生命周期）、`novel_character_profile_api.py`、`trends_api.py`（热点榜单/搜索/选题）。

### 4.4 `agents/`（无 `__init__.py`，是 namespace package）

| 文件 | 职责 |
|---|---|
| `writing_agents.py` | **业务主体**：`WritingRole` 声明 39 个角色 → `create_agent()` 转 CrewAI Agent（挂 MCP 工具）→ `generate()` 装配 prompt、调模型、解析校验。是技能正文**唯一拼接点**；含 P1 的 `OUTLINE_DIRECTOR` / `OUTLINE_DIRECTION_ADOPT` / `OUTLINE_SKELETON` |
| `worldbuilding_agent.py` | 设定收集 → 生成/校验 `WorldBlueprint`（项目 + 世界观 + 力量体系 + 金手指 + 势力，**不含大纲**）；另含"粘贴文本 → 模板字段"拆解 |
| `prose_skills.py` | 通用技能读取器 `_skill_text()`（被 4 个模块复用）+ 正文技能 + 黄金三章 |
| `outline_skills.py` | 题材 → 大纲技能注册表（12 专项 + 通用）与匹配 |
| `webnovel_skills.py` | 网文基础技能，按 blueprint/outline/characters/plan/draft/rewrite/continue/polish 8 种模式选文件 |
| `consistency_skills.py` / `chapter_conformance_skills.py` / `setting_expansion_skills.py` | 各自任务的技能读取 |
| `llm_streaming.py` | OpenAI 兼容网关的流式收集：正文与 reasoning 分流、截断/空响应/HTML 网关判定、SSE 事件回调 |
| `novel_preview.py` / `trends.py` | 番茄参考作品预览（字体混淆解码）/ 榜单抓取与政治内容过滤 |
| `master_agent.py` | 独立演示脚本（`python -m agents.master_agent`），业务不引用 |
| `mcp/` | stdio MCP server：把 CRUD + 写作接口包成工具；`worldbuilding.py` 负责起进程、透传 token |
| `skills/` | 24 个技能目录，见 §10 |

### 4.5 `db/`（63 个 migrate 脚本 + 数据层模块）

`connection.py`（PyMySQL + SQLAlchemy Core，`get_engine()` 带 `lru_cache`，`pool_pre_ping/pool_recycle=1800/pool_timeout=5`，可选 TLS 复核 `Ssl_cipher`）、`schema.sql`（**45 张表的全量建表语句，新库唯一正源**）、`README.md`（数据层说明，部分清单已过时）、`accounts.py`、`foreshadows.py`、`misc_notes.py`、`character_progress.py`、`chapter_characters.py`、`foreshadow_chapters.py`、`entity_reviews.py`、`consistency_approvals.py`、`generation_jobs.py`、`document_topics.py`、`setting_expansion.py`、`novel_analysis.py`、`project_*` 迁移、`manage_admin.py`、`reset_password.py`。

### 4.6 `frontend/`（11 个文件，无构建）

见 §11。

---

## 5. 后端：接口层

### 5.1 路由装配

`main.py:116-141` 依次挂载 26 个 router，统一前缀 `/api/v1`（`CRUD_PREFIX`，定义在 `api/novel_contracts.py:12`）。路径前缀：

| 前缀 | router | 主要用途 |
|---|---|---|
| `/auth` | `account_api` | 注册/登录/登出/改密/`me`（`/api/v1/access` 为旧客户端兼容别名） |
| `/models` | `model_api` | 可用模型清单（不下发密钥）与账号主模型：`GET /models` 返回 `items/default/system_default/account_default`，`items` 每项包含 `thinking` 布尔值，`PUT /models/default`（`{"model": id|null}`）设置或清除当前账号主模型 |
| `/trends` | `trends_api` | 热点榜单、按关键词搜相关作品、选题分析（`/analyze`、`/analyze/tasks`、`/analyze/stream`） |
| `/novel-assistant` | `novel_assistant_api` | 设定问答会话、`outline-skills` 查询、新建小说四阶段（关键势力生成与体系检查/关键角色生成/完整大纲流程图生成，同步模型调用）、草稿（`GET/POST /novel-assistant/drafts`、`GET/PUT/DELETE /novel-assistant/drafts/{id}`）、新建小说四阶段原子创建（`POST /novel-assistant/new-novel/projects`，带模板引用与阶段构造）、新建作品（表单/模板，只生成世界观与男女主）、世界观文本拆解、选题预填 |
| `/generation-jobs` | `generation_jobs` | 任务中心：列表（分类/项目/状态/日期窗口，默认当天，`since`/`until` 传 ISO；分类与状态可用逗号分隔多选，如 `category=draft,outline`）/详情/删除/子任务/SSE `events`/终止（`POST /generation-jobs/{id}/cancel`） |
| `/character-templates` | `character_template_api` | 账号级角色模板库卡片页：`/character-templates/chat` 持续对话并由 `CHARACTER_TEMPLATE_CHAT` 实时更新人物总结；`/character-templates/analyze` 同步分析（兼容接口），`/analyze/tasks` 后台分析并自动保存到模板库、`/analyze/batch/tasks` 批量分析（并行拆子任务）、`/{id}/extend/tasks` 按扩展对话在后台重新分析并更新该模板；六卡分页、共享/角色定位/功能标签/作品筛选、保存、共享、删除；角色分类使用 `role_position`（主角/核心角色/配角/背景群像）、`role_functions`（功能标签多选）与 `lead_candidate`（可作主角候选布尔值），旧 `category` 字段保留并反向兼容映射；`PATCH /{id}` 可更新共享状态或角色分类；人物详情含「角色魅力」`charm` 字段（分析/对话生成，扩展时随其他字段更新）、「技能档案」`skills` 字段（可选，没有技能可留空）与「势力」`factions` 字段（多势力；无势力自动加「散人」标签），保存/扩展后同步势力成员，发现势力模板库缺少同作品同名势力时自动发起 `faction_template` 创建任务；`summary/motivation/conflict/arc/appeal/charm/skills/analysis` 每个关键字段上限 2500 字（模型提示词允许充分展开） |
| `/plot-templates` | `plot_template_api` | 剧情模板库（只保留完整剧情）：按作品/关键剧情分析剧情范围/作用/适用阶段/冲突层级、预计正文字数、发起、推进、冲突构造、伏笔构造、剧情关联、结局、出场势力、出场人数、剧情使用建议与多节点分布；`/plot-templates/analyze` 同步分析（兼容接口），`/analyze/tasks` 后台分析并自动保存完整剧情到模板库、`/analyze/batch/tasks` 批量分析（并行拆子任务）；列表过滤完整剧情、保存只接受完整剧情、删除 |
| `/world-templates` | `world_template_api` | 世界观模板库：对话整理世界规则、力量代价、地理与限制，`/analyze/batch/tasks` 批量分析（并行拆子任务，同批最多 5 并发）、列表、保存、删除 |
| `/faction-templates` | `faction_template_api` | 势力模板库：对话整理势力目标/理念/资源/结构/历史/敌友/冲突、成员名单 `members`、立场 `alignment` 与行事方式 `behavior`，`/analyze/batch/tasks` 批量分析（并行拆子任务，同批最多 5 并发）、列表、保存、删除；保存后按同作品角色模板自动双向同步成员与角色势力栏，成员档案可点击跳转角色模板，作品筛选 |
| `/creation-plans` | `creation_plan_api` | 创作工作台：计划/世界观种子；`CreationPlanReceipt` 返回新建阶段构造 `stage_constructs`；实体草稿列表/保存/删除；保存逐题草稿、逐步生成种子选项、后台生成种子（`creation_world_seed`）、按上一卷生成续接方向、势力（`creation_factions`）、角色（`creation_characters`）、剧情分配（`creation_allocation`，含定稿实体覆盖校验）、按分配生成单卷大纲（`creation_outline`/`creation_outline_batch`，工作台简报严格校验失败不落库）、前10章校准（`creation_calibration`）、单实体重写、讨论（`creation_entity_discuss`）、定稿/解锁、版本回退 |
| `/writing/*` | `novel_writing_api` + `novel_consistency_api` + `novel_import_api` + `story_notes_api` + `project_stats_api` + `outline_plan_api` + 角色进展/档案 | 全部生成接口、伏笔杂记、统计、TXT 导入（`/writing/imports`、`/writing/imports/preview`）、大纲规划（`/writing/projects/{id}/outline-plan/{ledger,directions,requirements,skeleton,brief,metrics,draft}`、`/writing/projects/{id}/outline-plan/{directions,skeleton,requirements,brief}/tasks`（任务式规划）、`/writing/projects/{id}/outline-plan/directions/{regenerate,adopt}/tasks`、`/writing/volumes/{id}/cast/{factions,characters}/tasks`、`/writing/projects/{id}/outline-plan/cast/{factions,characters}/tasks`（大纲前预生成）、`/writing/projects/{id}/outline-plan/cast/{unbound,cleanup}`）（共用 `/writing` 前缀，靠各自子路径区分） |
| `/projects/*` | `project_trash_api` | 回收站查看/恢复/彻底删除 |
| `/public/projects` | `public_library_api` | 公共书库（**免登录**） |
| `/document-topics` | `document_topics_api` | 文件选题、设定补全、历史 |
| `/approvals` | `approvals_api` | 审批中心聚合与状态 |
| 18 个小说资源路径（见下） | `novel_crud_api` | **声明式 CRUD**：每资源 5 条路由 |

CRUD 路径（`/api/v1` 之后）：`/projects`、`/design-sessions`、`/design-messages`、`/worlds`、`/regions`、`/power-systems`、`/power-ranks`、`/cheat-systems`、`/factions`、`/characters`、`/character-aliases`、`/character-relationships`、`/outlines`、`/outline-volumes`、`/plot-beats`、`/volume-characters`、`/chapters`、`/facts`。注意 `/projects` 前缀同时被回收站 router 使用（子路径不同，不冲突）。

### 5.2 声明式 CRUD（改表时最常碰的地方）

`api/novel_contracts.py` 里 `CRUD_RESOURCES` 元组声明 18 个资源（项目、会话、消息、世界观、地域、力量体系、等级、金手指、势力、角色、角色别名、角色关系、大纲、分卷、剧情节点、分卷戏份、章节、事实词典），`api/novel_crud_api.py:215-216` 遍历它自动注册 5 条路由（列表/新增/读取/更新/删除），并按 `create_schema` 动态生成 Patch/Read/Page/Filter 模型。

**加一张可 CRUD 的表怎么做**：`novel_schemas.py` 加 Create 模型 → `novel_tables.py` 的 `tables` 注册表名 → `novel_contracts.py` 追加 `CrudResource` → `ownership.py` 的 `LINKS` 补父表关系（否则跨账号可越权）。不需要写路由。

约定细节：
- 列表默认 `limit=20, offset=0`；响应含 `total`（在加排序/分页前统计，供前端分页器）、`has_more`（由 `limit+1` 判断）；排序 `order + ("id",)`。
- `PATCH` 只更新显式传入的字段（`exclude_unset`），空请求 422。
- 删 `novel_project` 不是真删，是进回收站（`move_project_to_trash`）。
- 世界观 `is_current` 有互斥逻辑（加行锁 + 清其它 current）。
- 章节的 `content/chapter_number/volume_id` 变更会**级联删除该章人物进展**（`novel_crud_api.py:181-184`）。
- JSON 列在 MySQL 由驱动解码、在 sqlite/旧文本列是字符串，读时两种都兼容（`response_row`），写前按列类型 `json.dumps`。

### 5.3 鉴权与权限

- 登录：`POST /auth/login` → 返回 `access_token`，前端存 `localStorage['mojian-session']`，之后所有请求带 `Authorization: Bearer <token>`。
- 存储：密码 scrypt 加盐；会话表 `app_auth_session` 存 token 的 SHA256，带 `expires_at`；有效期 `AUTH_SESSION_HOURS`（**默认 720 小时 = 30 天**；注意 README 写"7 天"，是旧值，以配置为准）。登录/改密会撤销旧会话。
- 鉴权依赖：`api/account_api.py` 的 `bearer` → `authenticate` → `CurrentAccount`；失败 401。前端收到 401 会清 token 并广播 `aitxt:unauthorized`，回登录框。
- 授权：`api/ownership.py` 用 SQL 把任意小说子资源解析回 `account_id`（`LINKS` 映射父表，没有 `account_id` 的表递归上溯）。管理员 `readable_condition` 放行一切，**唯独设定问答会话/消息仍只对本人可见**。写操作一律 `require_owned`，读操作 `require_readable`，不可见一律 404（不泄露存在性）。
- 公共书库路由完全不走鉴权，只暴露阅读所需字段。

### 5.4 账号与偏好接口

- `GET /api/v1/auth/preferences`：返回 `preferences`（手动设置 ∪ 历史作品归纳：genres/styles/tones/lengths/dislikes/typical_chapters）；归纳部分不落库，读时合并。
- `PATCH /api/v1/auth/preferences`：保存**手动部分**（数组会去重、截断 12 项；`typical_chapters` 1–500），返回 `preferences` 与 `stored`。
- 前端登录后 `loadPreferences()` 缓存到 `state.preferences`：新建小说向导按首个题材/前两个风格预填，`typical_chapters` 预填章节数；概览页「创作偏好」面板展示这些偏好。

### 5.5 事务与错误码

`api/database.py` 的 `transaction(engine)` 就是 `engine.begin()`，并把 MySQL 错误码翻译成 HTTP：

| MySQL 码 | HTTP | 文案 |
|---|---|---|
| 1062 | 409 | 记录与现有数据冲突 |
| 1451/1452 | 409 | 关联记录不存在或仍被引用 |
| 1048/1264/1366/1406/3140/3141 | 422 | 字段值超出数据库允许的范围 |
| 1044/1045/1049/1054/1146/1205/1213/2002/2003/2006/2013/2026 或连接失效 | 503 | 数据库暂时不可用，请确认已执行数据库迁移 |
| 连接池等待超时 | 503 | 数据库连接池暂时繁忙 |

**写接口不要自己 try/except 数据库异常**，交给它翻译；也不要拼接 SQL 字符串。

### 5.6 生成请求的公共字段（`api/writing_schemas.py::WritingInput`）

所有写作类请求都继承 `WritingInput`，字段与生成链路的关系：

| 字段 | 作用 | 落点 |
|---|---|---|
| `model` | 选模型配置（`GET /api/v1/models` 的 id）；省略时用当前账号主模型，未设置或已不可用时回退系统主模型 | `resolve_profile()` |
| `instruction` | 用户补充要求，拼进 prompt | `request.instruction` |
| `thinking` | 前端总是显式下发：`true` = 请求模型输出思考过程（网关支持 `enable_thinking` 时），`false` = 请模型不要输出 | `THINKING_MODE` ContextVar → `thinking_request_params()` → `extra_body={"enable_thinking": false}`；网关返回 400（BadRequest）时自动去掉该参数重试一次（不再依赖报错是否带参数名）；仍失败的 4xx 会在任务错误里带状态码、模型、服务主机与上游原因，便于定位 |

`model` / `thinking` 都会在 `api/novel_writing_api.py::generate()` 里从 `request` 中弹出，**不进入发给模型的资料**。

模型解析顺序：请求显式 `model` → 当前账号主模型（`app_account.default_model`，需仍在可用模型清单内）→ 系统默认（`core/model_config.py` 的 `main_model`，其密钥缺失时取第一个可用模型）。`get_current_account` 把账号主模型写入 `ACCOUNT_DEFAULT_MODEL` ContextVar，随请求与后台任务上下文传递，因此未带 `model` 的同步/后台生成也按账号主模型解析；系统默认模型由 `default_profile_id()` 返回。

任务结束后进度页会补拉一次任务详情，把 `thinking` 折叠展示为「思考过程」；没有收到思考内容时说明原因（开关关闭或模型不返回）；模型不支持深度思考时直接说明并隐藏「开启深度思考并重试」。规划任务（`outline-plan/*`）在所选模型支持深度思考时固定请求思考内容；结构化任务的原始 JSON 不再占用思考区，思考区显示流式思考或等待提示。思考内容只用于任务进度展示：其中的 `chapter_id` 会按当前项目章节表换算成「第 N 章《标题》」（找不到时保留原 ID），避免用户面对数据库主键。`agents/llm_streaming.py` 的 `THINKING_CHAR_LIMIT = 20_000`，超过后不再向前端转发（仍统计总量），避免几十万字思考把任务页撑爆。前端开关存 `localStorage['aitxt.thinking']`（默认开），只对 `/writing/`、`/trends/`、`/novel-analysis/`、`/document-topics/` 的 `openAction` 任务注入；`/novel-assistant/*` 走独立的世界观智能体（请求体 `extra="forbid"`），暂不接收该开关，但它的请求也会读同一个 `THINKING_MODE`。

### 5.7 TXT 导入（`api/txt_import.py` + `api/novel_import_api.py`）

把网络下载的 txt 解析成「书籍详情 + 分卷 + 章节」，预览后一键建成项目。

| 接口 | 作用 |
|---|---|
| `POST /api/v1/writing/imports/preview` | 只解析返回（书名/作者/简介/分卷章节清单/字数/提示），**不写库** |
| `POST /api/v1/writing/imports` | 建 项目 + 大纲 v1 + 分卷 + 章节（正文直接落库，`status=draft`、`word_count` 已算） |

解析规则（`parse_novel`）：

- 编码依次尝试 `utf-8-sig` / `utf-8` / `gb18030` / `gbk` / `utf-16`，支持 BOM。
- 书名取首个非空短行（≤40 字、排除「作者」「简介」）；作者取 `作者: xxx`；文件名兜底。
- 简介从 `简介:` / `简介：` 开始，**跳过点击/收藏/更新时间/书友群等统计行**（`NOISE_PREFIXES` + `☁👻` 标记）。
- 章节标题：`第X章|回|节` + 标题，序号支持中文数字（十二/一百零五）与全角阿拉伯数字；`第X卷` / `卷X` 分卷；`Chapter 12` 兼容。
- 正文逐行去全角缩进、压掉多余空行；`chars` 与正文保存口径一致（非空白字符数）。
- 缺号只写进 `warnings`（「章号不连续：缺 N 章（926、927…）」），不补章。
- 章号必须严格递增：`第0章`、重复号、倒序会按文件顺序局部重排（只影响冲突点之后），并在提示里说明，避免整本书因为一个 `第0章` 导入失败。
- 正文/标题会去掉 NUL 等控制字符（MySQL utf8mb4 会因此整批写入失败）。
- 预览提示最多 4 条、每条 160 字，整本缺号几百个也不会把弹窗刷满。
- 请求上限：文本 25,000,000 字符（约 25 MB 中文 txt）；前端文件上限 25 MB，超出提示按卷拆分；章节按 200 行一批写入，整本几千章也能一次导入。

导入结果：项目 `status=writing`、`imported_from=原文件名`、`target_word_count=总字数`、`premise=原书简介`；大纲 v1 `status=active`；分卷写入 `planned_chapter_start/end`；另建一个占位世界观用于展示。**导入作品只开放拆解分析**（见 §11.3 与 `api/import_guard.py`），续写/润色/生成/一致性核对等一律 409。

### 5.8 新建小说四阶段（草稿与原子创建）（`api/novel_assistant_api.py`）

「新建小说」四阶段页的任意一步都可保存草稿，之后从书架或新建页的「草稿箱」续接。流程为**作品基础（1）→关键势力构造（2）→关键角色构造（3）→大纲构造（4）**。所选世界观/势力/角色/剧情模板只作结构、功能与气质参考，生成结果必须改名改写，不得复用模板名称、来源作品名、专有名词或原文设定。世界观模板前移到阶段 2 与势力模板一起选择（恰好 1 个世界观模板），阶段 2 只生成关键势力并执行势力体系检查；阶段 3 只选角色模板并在已构造势力上生成角色；阶段 4 先选一个或多个完整剧情模板并生成前期/中期/后期三阶段宏观剧情骨架，三阶段审查通过后再生成从开始到结束的树形分卷大纲。草稿是**账号级**数据，存在 `app_novel_creation_draft`，不依赖项目；`title`/`stage` 列供列表展示，完整内容在 `payload`（LONGTEXT JSON）。`payload.flow_version` 标记流程版本：新保存的草稿为 `4`，`flow_version=3` 的旧三阶段草稿续接时映射为阶段 1→1、2→2、3→4（旧阶段 2 同时构造的势力/角色拆成 `faction_roster` 与 `character_roster`，旧势力需重新检查后才能进入角色构造），更旧草稿按原有映射折算后合并到新阶段；阶段切换、发送对话、生成构造、修改势力/角色和保存模板选择后前端会静默自动保存草稿（「保存草稿」按钮仍可手动保存）。作品创建走 `POST /novel-assistant/new-novel/projects`：项目、创作计划、模板引用、阶段构造与删除草稿在**同一事务**完成；任一步失败整体回滚并保留草稿。

阶段 2 由 `POST /novel-assistant/faction-roster` 生成关键势力：必须且只能选 1 个世界观模板（`selected_names`/`selected_templates` 长度=1），势力数量等于已选势力模板数（未选模板时固定 4 个，最多 12 个），每个模板对应一个势力（`template_source` 写模板名；无模板写“原创”）；返回 `factions`（`name/template_source/alignment/behavior/power_rank/base_power/special_power/special_limit/goal/resources/conflict/relation`）与阶段 `summary`/`key_points`。生成结果必须改名并改写设定，不得沿用所选世界观/势力模板及来源作品的名称、专有名词或原文设定；`context.avoid_template_names` 收集所选模板名称与来源作品名，服务端对势力/角色/大纲生成结果做原创性校验，发现复用名称或来源名称时自动重试一次，仍不合规返回 502（旧“关键势力与角色”合并分支同样校验）。阶段 2 生成后及每次势力修改后自动调用 `POST /novel-assistant/faction-audit` 做多个势力的体系检查：`basic_power`（基础力量一致性）、`special_power`（特殊力量合理性）、`alignment_behavior`（行为与阵营合理性）；返回 `verdict`（`pass`/`needs_revision`）、`summary`、`findings`（`severity=fix/advise`、`category`、涉及势力、逐字引文 `evidence`、`suggestion`）、`limitations`、`factions_hash`。服务端同时做确定性预检（缺少立场/力量梯队/基础力量/特殊力量/特殊力量限制、势力名重复）并校验模型结论的引文是否逐字出现在对应势力字段、世界观模板或作品基础中，核验不上的结论会被丢弃并写入 `limitations`；存在未解决的 `fix` 时前端禁用「下一步：关键角色构造」，`advise` 不阻断。审核以作品基础与生成势力自身设定为基准，世界观模板只作规则类型与结构参考，不因未沿用模板名称或原文设定而报错；`template_source` 只记录来源模板名，不算复用证据。阶段 3 由 `POST /novel-assistant/character-roster`（请求带 `roster_mode=characters_only` 与已构造 `factions`）生成角色图鉴：新流程必须至少选择 1 个 `lead_candidate=true` 的角色模板（即模板库中的「可作主角候选」），角色数量等于已选角色模板数（最多 30 个；未选模板或无主角候选模板返回 422）；返回 `characters`（姓名/定位/身份/动机/冲突/弧线/特征/所属势力，以及 `template_category`/`template_role_position`/`template_functions`/`can_be_protagonist`）与 `summary`/`key_points`。服务端按所选模板的 `role_position`/`role_functions`/`lead_candidate` 权威回填新角色字段（`can_be_protagonist` 只在模板 `lead_candidate=true` 时为 true，不再用 `category` 的「主角/女主」推断），校验角色与已选模板一一对应、角色名称不复制模板名称或来源作品名；角色 `faction` 只能来自已构造势力名称或“散人”，非法归属或模板映射不一致返回 502；前端只允许 `can_be_protagonist` 为 true 的角色设为主角，其他模板产生的角色显示「非主角模板」。不带 `roster_mode` 的旧请求仍走原有的“势力+角色合并生成”兼容分支（未选模板时角色仍固定 16 个）。大纲阶段由 `POST /novel-assistant/outline-flow` 生成树形流程图：`plot_names`/`plot_templates` 传入至少 1 个、最多 12 个完整剧情模板；输入主角、角色图鉴、关键势力、已选世界观模板、作品基础与大纲字段，返回从开始到结束的完整大纲 `start`/`end`/`volumes`（卷数必须等于 `ratio` 位数，每卷 3—4 个节点，覆盖全书所有卷）与 `paths`（角色全程/阶段/过客的出场信息）以及阶段 `summary`/`key_points`。每个节点必须带 `node_type`（小剧情/大剧情/转折切换）：小剧情负责日常推进、支线、探测与伏笔，大剧情负责阶段性冲突与高潮，转折切换是按比例切换卷/阶段的边界节点；除最后一卷外每卷最后一个节点必须是转折切换，最后一卷最后节点收束到 end。大纲提示词改为只抽取模板的功能位、母题与节奏比例，不直接融合模板事件序列，并要求依据作品基础、已构造势力/角色与 `adaptation_mode` 先立本书自己的核心矛盾、主角目标与关键转折；世界、地域、势力、力量体系、功法、人物关系与剧情名称仍须改名改写，不照搬模板专有名词与原文；所有已生成关键势力至少出现在一个卷或节点。前端把势力/角色图鉴、检查报告与流程图存到草稿 payload 的 `faction_roster`/`faction_audit`/`character_roster`/`outline_flow`，主角名与开始/结束覆盖存 `protagonist_name`/`outline_start`/`outline_end`；每轮对话、模板变化、势力编辑、主角变化、开始/结束修改后重新生成相应内容。阶段 4 的完整剧情模板选择是唯一入口，也是最终阶段；生成完整大纲后直接创建作品。

世界观融合变种：阶段 2 的世界观选择默认单选；可选最多 3 个世界观，第一个为主世界观，其余最多 2 个为辅助世界观。请求体中 `selected_names`/`selected_templates` 仍只放主世界观（因此既有“恰好 1 个世界观”的势力/角色/大纲校验不变），辅助世界观的模板快照与 `borrow_dimensions` 放在 `auxiliary_world_templates`；`borrow_dimensions` 可选值为地理结构、势力生态、社会风俗、历史传说、冲突母题、力量代价。前端草稿用 `selected.world_ids` 保存全部所选世界观（主世界观在首位），并用 `world_borrow`（模板 ID → 维度数组）保存辅助借鉴维度；辅助借鉴维度在世界观模板选择弹窗右侧详情下方直接勾选并随「保存选择」写入，阶段 2 不再显示融合配置面板；旧草稿缺省空对象。生成上下文 `_stage_context` 携带 `auxiliary_world_templates`，势力/角色/大纲提示词统一带 `WORLD_FUSION_GUIDE`：主世界观决定时代、力量体系、境界/等级、代价、禁区与力量上限，辅助世界观只能按所选维度提供抽象要素，不得引入第二套完整力量体系/境界表/货币体系，规则冲突以主世界观为准，且仍不得照搬辅助模板专名、人物与事件。`template_avoid_names` 与 `template_source_groups` 也纳入辅助世界观。大纲结构审查增加 `world_fusion` 类别，检查超范围融合、规则冲突、辅助专名/事件照搬；只有按维度融合且冲突已解决时不报问题。

大纲结构原创性审查：大纲生成后前端自动调用 `POST /novel-assistant/outline-audit`，传入 `outline_flow`、`reference_templates`（所选世界观/势力/角色/剧情模板及 `template_kind`）、作品基础与 `adaptation_mode`，审查 `opening_hook`（开局事件）、`golden_finger`（金手指/导师功能位）、`character_function`（角色功能与关系）、`faction_antagonist`（势力/反派结构）、`escalation_route`（升级地图与卷级桥段）、`ending`（终局解法）和 `name_swap`（换名不改结构）；返回 `verdict`（`pass`/`needs_revision`）、`summary`、`findings`（`severity=fix/advise`、`category`、`template_refs`、`node_titles`、逐字引文 `evidence`、`suggestion`）、`limitations`、`outline_hash`。服务端丢弃无法逐字核验或缺少“模板 + 大纲/作品基础”双边引文的结论并写入 `limitations`；`reconstruct`/`elements` 严格检查，`close` 仅在直接照搬事件链/标志性桥段组合时判 fix。存在未解决的 `fix` 时前端禁用「创建并进入世界观向导」，`advise` 不阻断。生成上下文同时携带 `adaptation_mode` 与 `same_source_groups`（同源模板分组），提示模型主动改写；前端阶段 1 增加「改编强度」选择，阶段 2/3/4 在已选模板同源数量 ≥2 时显示同源风险提示。

| 接口（均在 `/api/v1` 下） | 作用 |
|---|---|
| `GET /novel-assistant/drafts?limit=100` | 列出当前账号草稿（按 `updated_at` 倒序，只返回摘要：`id/title/stage/flow_version/created_at/updated_at`） |
| `POST /novel-assistant/faction-roster` | 按作品基础、唯一世界观模板、已选势力模板和对话只生成关键势力；结果须改名改写，复用模板名称时自动重试后 502（同步模型调用） |
| `POST /novel-assistant/faction-audit` | 检查多个势力的基础力量一致性、特殊力量合理性与行为/阵营合理性，返回检查报告（同步模型调用） |
| `POST /novel-assistant/character-roster` | `roster_mode=characters_only` 时按作品基础、已构造势力和已选角色模板只生成关键角色（须至少 1 个 `lead_candidate=true` 的角色模板，返回 `template_role_position`/`template_functions`/`can_be_protagonist` 主角候选标记）；缺省 `combined` 为旧客户端兼容的势力+角色合并生成（同步模型调用） |
| `POST /novel-assistant/outline-flow` | 按主角、角色图鉴、关键势力、世界观与完整剧情模板、大纲字段、已通过的 `plot_skeleton` 和对话生成树形大纲流程图（同步模型调用） |
| `POST /novel-assistant/plot-skeleton` | 根据作品基础、唯一主世界观、完整剧情模板、主角、角色与势力生成前期/中期/后期三阶段宏观剧情骨架（同步模型调用） |
| `POST /novel-assistant/plot-skeleton/audit` | 校验剧情骨架阶段结构、节点目标/阻力/代价/关系/伏笔、最终决战与结局；按阶段返回 `phase_verdicts`，`fix` 阻断下一阶段 |
| `POST /novel-assistant/plot-skeleton/rework` | 只重写指定阶段，其余阶段保持原样；返回完整骨架（同步模型调用） |
| `POST /novel-assistant/outline-audit` | 对照所选模板审查大纲是否只换了名字/设定而复刻剧情骨架；返回 `verdict`/`summary`/`findings`/`limitations`/`outline_hash`，引文须同时覆盖模板与大纲/作品基础（同步模型调用） |
| `POST /novel-assistant/drafts` | 新建草稿，201，返回 `{item}` |
| `GET /novel-assistant/drafts/{id}` | 读取草稿，含完整 `payload`；非本人一律 404 |
| `PUT /novel-assistant/drafts/{id}` | 覆盖更新草稿，返回 `{item}`；非本人一律 404 |
| `DELETE /novel-assistant/drafts/{id}` | 删除草稿（204）；非本人一律 404 |
| `POST /novel-assistant/new-novel/projects` | 原子创建新建小说作品（201，返回 `{project, plan}`）：请求体 `project`（`ProjectCreate`）+ `template_refs` + `stage_constructs` + 可选 `draft_id`；保存失败不删除草稿 |

`payload` 结构（`NovelDraftPayload`，`extra="forbid"`）：`draft`（`title/genre/styles/tags/audience/perspective/words/ratio/requirements/outline_notes/outline_mode/character_mode/adaptation_mode`）、`flow_version`（≤4）、`stage`（1–5）、`completed_stages`、`selected`（`world_ids/character_ids/plot_ids/faction_ids`）、`chats`（`world/faction/character/plot` 各 ≤200 条、每条的 `role+content`）、`summaries`（每阶段 `summary+key_points` 或 `null`）、`chat_input`（对话输入框里尚未发送的文字，≤2000）、`faction_roster`、`faction_audit`、`character_roster`、`outline_flow`、`outline_audit`、`world_borrow`（辅助世界观模板 ID → 借鉴维度数组）、`protagonist_name`、`outline_start`、`outline_end`。保存时后端用 `draft.title` 回填 `title` 列。`character_mode` 取 `auto/single/dual/ensemble`，默认 `auto`（按受众换算 `protagonist_mode`）；`adaptation_mode` 取 `reconstruct/elements/close`，默认 `reconstruct`；`selected.world_ids` 最多 3 个，首位为主世界观，其余为辅助世界观。

- 命名质量：`agents/writing_agents.py` 新增 `NAME_QUALITY_GUIDE`，注入核心/配角/势力设计、创作工作台世界观候选/势力/角色、新建小说关键势力/角色/大纲等生成提示词：要求名称符合中文大众审美，优先常见汉字、自然意象、清晰身份/职能词与熟悉的组织后缀（宗、军、商会、堂、司、院、行会等），采用直白或一眼能懂的隐喻；避免生僻字、生造词、冷僻意象硬拼和需要解释才能明白的拗口组合。
`stage_constructs` 是 `POST /novel-assistant/new-novel/projects` 的字段，写入 `app_creation_plan.stage_constructs`（LONGTEXT JSON）并由 `CreationPlanReceipt.stage_constructs` 返回，包含 `world/faction/character/plot` 各阶段的 `summary/key_points` 与 `outline_mode/outline_notes/perspective/audience/character_mode`。前端创建时把第 4 阶段世界观/大纲总结写入项目 `setting`、第 3 阶段角色总结写入 `protagonist_goal`，并按显式「主角结构」计算 `protagonist_mode`；创作工作台读取该字段预填世界观种子的规则与总览（跳过占位值），世界观/势力/角色/种子生成通过 `context.creation_plan.stage_constructs` 沿用已确认构造。大纲未生成时工作台不显示「返回大纲」。

---

## 6. 数据层

### 6.1 表清单（45 张，正源 `db/schema.sql`）

| 域 | 表 |
|---|---|
| 体检 | `app_health_snapshot`（报告 JSON + 章节/字数/结论计数，用于历史与对比） |
| 账号 | `app_account`（scrypt 哈希、`is_admin`、`default_model` 账号主模型 ID，NULL 跟随系统默认）、`app_auth_session` |
| 作品根 | `novel_project`（`account_id`、`target_word_count`、`volume_ratio`、`is_public`、`deleted_at`/`purge_at` 软删） |
| 设定问答 | `novel_design_session`（UUID 主键、`collected_data` JSON）、`novel_design_message` |
| 世界观 | `novel_world`（`template` JSON、`is_current`）、`novel_region`、`novel_power_system`、`novel_power_rank`、`novel_cheat_system`、`novel_faction`（含 `alignment` 势力立场、`behavior` 行事方式） |
| 角色 | `novel_character`（含 `gender/age/appearance/speech_style/arc_stage`、`profile_stale`）、`novel_character_relationship`（关系边，`status` active/ended）、`app_character_alias`（别名/称谓）、`novel_volume_character`（分卷戏份）、`novel_chapter_character`（章节出场）、`novel_character_progress`（逐章进展 + 引文 + 正文哈希） |
| 正典账本 | `novel_canon_assertion`（实体/属性/值、生效章区间、来源章节与逐字引文、origin、validity_kind fact/belief/rumor/plan、status candidate/established/superseded/rejected、confidence、supersedes_id、幂等 fingerprint） |
| 全书蓝图 | `novel_book_plan`（项目级版本号、自然语言 end_condition、终章必需/禁入短语 JSON；完本门禁读取最新版本） |
| 项目 | `novel_project`（含 `author` 作者署名、`imported_from` 导入来源、`style_baseline` 全书文风基准、`protagonist_mode` 主角配置、`target_word_count`、`volume_ratio`、`is_public`） |
| 大纲/章节 | `novel_outline`（多版本）、`novel_outline_volume`（含伏笔/字数规划列、`plan_brief` 规划简报 JSON、`planned_chapter_start/end` 记录章节规划覆盖区间）、`novel_plot_beat`、`novel_chapter`（正文，含 `actual_summary` 事后摘要、`opening_type/hook_type/hook_strength` 开篇钩子形态、`check_state` 保存初稿字数区间/自校验/审读/符合度状态） |
| 设定/事实词典 | `novel_fact`（年龄、时间线、金额、物品归属、承诺；`project_id` 级，正文生成时注入，自报数字核对） |
| 伏笔/杂记 | `novel_foreshadow`、`novel_foreshadow_chapter`（跨章链路）、`novel_misc_note` |
| 体检 | `app_health_snapshot`（报告 JSON + 章节/字数/结论计数，用于历史与对比） |
| 账号 | `app_account`（含 `preferences` JSON：题材/风格/基调/篇幅/避开项/常用章数） |
| 任务/审批 | `app_generation_job`、`app_entity_review`、`app_consistency_approval` |
| 一致性生命周期 | `app_consistency_issue`（指纹去重、severity/category、完整 payload、证据章节 ID、open/accepted/fixing/resolved/waived/stale、首次/最近任务、豁免人/原因/时间） |
| 规划快照 | `app_outline_ledger`（按项目+卷号保存规划时抽取的台账 JSON，用于回看"这版大纲基于哪些事实"） |
| 规划草稿 | `app_outline_plan_draft`（按项目+卷号保存方向/骨架/需求单/简报的中间状态，供任务式规划保存与续做） |
| 角色模板 | `app_character_template`（含 `is_shared`、`analysis`、旧兼容 `category`、`role_position` 角色定位、`role_functions` 功能标签 JSON、`lead_candidate` 可作主角候选、`genre` 出处作品类型、`charm` 角色魅力、`skills` 技能档案、`factions` 所属势力 JSON；`role_position` 取 主角/核心角色/配角/背景群像，`role_functions` 取 男主/女主/红颜·道侣/反派·对手/导师·引路人/亲人·羁绊/盟友·战友/组织·阵营核心/特殊存在/其他，`lead_candidate` 独立控制新小说主角候选资格；旧 `category` 由新分类反向推导，仅作旧客户端兼容；`charm` 是人物详情字段，与 `appeal` 记忆点分开，`skills` 可为空，`factions` 与 `app_faction_template.members` 同作品自动双向同步）（按作品区分的经典人物构造库；自己的模板与全账号共享模板可读，角色生成时自动注入参考） |
| 剧情模板 | `app_plot_template`（账号级剧情结构模板，保存 `plot_scope` 剧情范围、`plot_functions` 剧情作用 JSON、`applicable_stages` 适用阶段 JSON、`conflict_scale` 冲突层级、`expected_words_min/max` 预计正文字数、`expected_words_basis` 估算依据、`initiation` 发起、`progression` 推进、`conflict_construction` 冲突构造、`foreshadowing` 伏笔构造、`connections` 剧情关联（承上启下）、`ending` 结局、`faction_analysis` 出场势力 JSON、`cast_analysis` 出场人数 JSON、`usage_advice` 剧情使用建议、`analysis` 结构分析与节点 JSON；库内只展示与生成完整剧情，表中历史非完整剧情行保留但被列表过滤、不再可保存/展示） |
| 世界观模板 | `app_world_template`（账号级世界规则模板，保存核心概念/时代/规则/力量代价/分析） |
| 势力模板 | `app_faction_template`（账号级势力结构模板，保存类型、立场 `alignment`、行事方式 `behavior`、目标/资源/结构/历史/敌友/冲突/成员名单 `members` JSON；成员按同作品角色模板的 `factions` 自动同步，`members` 可跳转角色档案） |
| 创作工作台 | `app_creation_plan`（项目级阶段/总字数/比例/世界观种子/逐题草稿/新建阶段构造/模板引用/剧情分配）、`app_creation_entity`（势力与角色草稿、版本、定稿锁、正式档案同步版本）、`app_creation_entity_version`（历史快照/回退）、`app_creation_message`（多轮讨论记录） |
| 周边报告 | `app_document_topic`、`app_setting_expansion` |
| 新建小说草稿 | `app_novel_creation_draft`（账号级新建小说草稿：`title`、`stage`、`payload` JSON、时间戳；payload 含 `flow_version=4`、`draft.adaptation_mode`、`faction_roster`、`faction_audit`、`character_roster`、`outline_flow`、`outline_audit`、`world_borrow`、`protagonist_name`、`outline_start`、`outline_end`；旧三阶段/四阶段/五阶段草稿续接时映射到四阶段，旧阶段 2 的势力需重新检查；旧草稿缺省 `adaptation_mode=reconstruct`、`outline_audit=null`、`world_borrow={}`；创建作品后前端清理） |

「章节契约」不是表：由章节规划 + 出场角色 + 伏笔 + 人物进展实时派生（`api/chapter_contract.py`），缺失项显式写进 `limitations`。

### 6.2 级联与软删除

- 只有 `novel_project` 是软删除（保留 7 天，`main.py` 起小时级清理任务；彻底删除才触发 FK 级联）。
- 硬删级联：project → world → region/power_system/power_rank/cheat_system/faction；project → character → relationship/volume_character/chapter_character/progress；outline → volume → plot_beat；chapter → chapter_character/progress/foreshadow_chapter/entity_review/正典来源断言；project → foreshadow/misc_note/consistency_approval/正典断言/一致性问题。
- 置空外键：`novel_chapter.volume_id`（删卷不删章）、`novel_character.faction_id`、伏笔的 6 个定位列、杂记的首末章节、`novel_design_session.project_id`（所以彻底删项目前要显式删会话）。
- ⚠️ `app_generation_job.project_id` **不是外键**，项目删除时只靠进程内 `store.remove_project()` 清理；`api/novel_tables.py` 用 `table()` 现搭轻量定义，**不含外键元数据**，级联只能靠数据库，任何删除行为要在 MySQL 上验证（sqlite 测试里 `PRAGMA foreign_keys` 只在单连接池生效）。

### 6.3 写库惯例

- 纯 SQLAlchemy Core，无 ORM；`db/` 层每个函数自己 `with engine.begin()`（一次调用 = 一个事务），异常不吞，交给 `api/database.py` 翻译。
- 时间统一 `utcnow()` = 去掉 tzinfo 的 UTC，存 MySQL DATETIME，输出时 `_iso()` 补回 `Z`。注意 schema 里还有一套 SQL 侧 `DEFAULT CURRENT_TIMESTAMP`，走会话时区，与 UTC 约定不完全一致。
- 判断"是否命中"统一用 `rowcount`，为 0 由 API 层转 404。
- 并发靠 `with_for_update()`（世界观互斥、审批修复按项目串行锁）。
- 读操作也常开 `engine.begin()`（历史原因），只读页也会开写事务。
- 命名：表 `novel_*` / `app_*`，字段 snake_case，约束 `uk_`/`fk_`，索引多为 `idx_`（有少量 `ix_` 不统一）。

### 6.4 迁移体系（两条路，别选错）

**新库**：手工导入 `db/schema.sql`（全部 `CREATE TABLE IF NOT EXISTS`，但不给老表补列）。

**老库升级**两条等价路线：

1. 应用账号**有** DDL 权限 → `python -m db.migrate_<feature>`（幂等，用 `inspect(engine).get_columns()/has_table()` 判断；注意入口函数名不统一，有 `ensure()` / `migrate()` / `migrate_schema()` / `main()` 四种，多在文件第 8 行附近）。**只有 `migrate_expected_words` 会在启动时自动执行**，其余都要手工跑。
2. 应用账号**没有** DDL 权限（生产常态）→ 由 DBA 导入 `deployment/*.sql`（与迁移脚本基本一一对应）。注意部分 SQL 是裸 `ALTER TABLE`，只能执行一次。`deployment/schema-check.sql` 是只读体检脚本，随时可跑。

67 个迁移脚本、66 个部署 SQL（含体检/辅助脚本）；部分迁移只有脚本没有 SQL（如 `migrate_accounts` 由 schema.sql 覆盖；`migrate_project_trash`、`migrate_public_library`、`migrate_volume_characters` 需临时 DDL 权限）。另有只读体检脚本 `deployment/schema-check.sql` 与 `deployment/creation-chain-status.sql`（不建不改，只查出缺哪些表和列），以及用于删除已下线拆解模块的 `deployment/drop-novel-analysis.sql`。`migrate_widen_text_limits`（`deployment/widen-text-limits.sql`）只放宽角色/势力/任务消息等文本列，可重复执行。

**交付约定**：任何改动都要明确说"本轮有没有数据库操作"；有则按 `AGENTS.md` §5 给「执行 / 验证 / 回滚」三联单，验证可直接用 `mysql … < deployment/schema-check.sql`（返回空结果集＝结构齐全）。

**改表 checklist**：`db/schema.sql`（新库）→ `db/migrate_xxx.py`（有 DDL 权限）→ `deployment/xxx.sql`（DBA）→ `db/README.md` 的表清单 → 本文件 §6.1。

---

## 7. 后台任务系统

核心在 `api/generation_jobs.py`（`JobStore` + `GenerationJob`），这是全项目最需要先理解的机制。

### 7.1 生命周期

```
提交 /xxx/tasks  →  store.start(...)  立即返回 job 摘要（202）
                     ├─ 同 key 的未完成任务已存在 → 直接返回它（幂等去重）
                     ├─ 该账号未完成任务 ≥3 → 429「已有3个任务正在生成」
                     └─ asyncio.create_task(operation())
                              └─ 进度：emit_generation_event(status/delta/thinking)
                              └─ 成功：status=completed, result=operation 返回值
                              └─ 失败：status=failed, error={message,status}
                              └─ finally：写 app_generation_job（含 request 原文）
前端 GET /generation-jobs/{id}/events  ← SSE：snapshot + 增量 + 心跳

- 终止：任务中心对 `running` 任务显示「终止」，调用 `POST /generation-jobs/{id}/cancel`；后端取消 asyncio 任务、标记 `failed`（message=任务已终止）并推送 error 事件，已保存内容不回滚。父任务终止时会级联取消所有运行中的子任务，子任务同样标记 `failed`；父任务异常/取消的 `finally` 也兜底取消子任务，避免父任务结束后子任务继续运行。任务失败页对已结束任务隐藏「重新连接进度」，改为「重试本步骤」（规划及 `cast_*` 任务可用）。
```

- `kind` 是细分任务类型（`worldbuilding`/`outline`/`draft`/`consistency`/`trends`…），页面上归并成 12 个分类（`CATEGORY_KINDS`/`KIND_CATEGORY`）。模板分析任务：`character_template` / `character_template_extend` / `plot_template`（完成后自动保存到对应模板库）以及批量父任务 `character_template_batch` / `plot_template_batch` / `faction_template_batch` / `world_template_batch`，统一归入新增的 `templates`（页面显示「模板」）分类；世界观批量子任务为 `world_template_analyze`（与创建小说时文本拆解的 `world_template` 区分），同样归入 `templates`。角色模板发现缺失势力时自动发起 `faction_template` 任务（标题「势力模板创建 · 势力名（作品名）」，`request.auto_created=true`，任务中心可见，不占账号 3 个并发名额；操作成功后保存势力模板并同步成员）。
- **所有分批任务的子任务都不进任务中心列表**（判定是 `request.parent_job_id`，含一致性分片、逐章规划/正文/消痕/体检修复），列表里只有父任务，行内显示「含 N 个子任务」（`page()` 汇总 `child_count`）；子任务只在父任务页看（`GET /{id}/children`）。
- 逐章子任务 `kind="plan_chapter"`（章节规划）/ `kind="draft_chapter"`（批量正文）**进任务中心列表**：每章一行、独立进度页、独立状态，失败只影响该章；父任务带着 `request.parent_job_id` 串起它们，`GET /{id}/children` 在父任务页显示逐章列表。子任务由父任务串行驱动，**不占每账号 3 个并发名额**（`JobStore.start` 对带 `parent_job_id` 的任务跳过上限检查）。
- 进度文本上限 250000 字符（超出标记 `truncated` 保留尾部）；事件环形缓冲 1000 条，消费者落后太多会收到一次全量 `snapshot` 重新对齐。
- 持久化不阻塞事件循环：写入走 `asyncio.Queue` + `_drain()` 线程；服务重启时 `bind()` 把数据库里 `running` 的行标成中断，并恢复历史。
- 移入回收站会 `store.remove_project()`：取消在跑的 asyncio 任务 + 删除任务记录，防止迟到完成写入已删项目。

### 7.2 三种提交形态

同一业务通常提供三条路由：同步（`/xxx`，阻塞到完成，少用）、后台（`/xxx/tasks`，前端默认）、流式（`/xxx/stream`，SSE 直出 token）。流式接口同样是"流式生成 → 校验 → 落库"，不是纯展示。

⚠️ 不要绕过 `store.start()` 自己起 `asyncio` 任务，否则进度、持久化、并发上限、回收站清理全部失效。

### 7.3 多条目任务的分批约定

凡是「一次处理多章 / 多条」的任务，父任务只负责编排，**每条一个子任务**，统一走 `api/batch_jobs.py::start_child` / `run_child`：

- 任务中心每条一行（`kind` 明确到条目，如 `plan_chapter` / `draft_chapter` / `humanize` / `health_fix`），父任务页看逐条状态；
- 子任务失败会自动重试（`api/batch_jobs.py::retry_operation`），最多尝试 3 次：前两次失败会更新该子任务消息为「第 N/3 次失败：…正在自动重试…」并等待后重试，第 3 次仍失败才判定该子任务失败；普通异常与 HTTP 408/409/425/429/5xx 会重试，其他 4xx 不重试，任务被取消时立即停止重试；
- 单条最终失败只跳过该条，父任务继续，回执汇总成功/失败与逐条说明；
- 子任务带 `request.parent_job_id`，不占每账号 3 个并发名额；父任务用 `store.wait()` 等待（模板批量任务并行发起，其余按原有串行策略）。

已分批：章节规划、批量正文、批量 AI 消痕、体检修复、一致性分片、模板批量分析（角色/剧情/势力/世界观各一条子任务，角色/剧情/势力/世界观批量任务的子任务一次性并行发起，父任务只等待汇总）。角色模板保存/扩展时，如果其势力字段引用了同作品不存在的势力模板，会额外自动发起 `faction_template` 任务补建（同一作品+势力名在当前活动任务内幂等去重）。单个模板分析任务（角色/角色扩展/剧情/自动创建的势力）也使用 `retry_operation` 做最多 3 次尝试，避免网关抖动直接失败。
**例外**：一致性修复（`consistency_repair`）仍是单任务——它按报告顺序更新审批状态与章节指纹，必须串行持锁；拆成子任务会互相覆盖同一份报告状态。

---


## 8. 创作流水线

> 大纲生成改造（开书拆分 + 方向/骨架/需求单流水线）的设计与分期见 [`docs/outline-plan.md`](docs/outline-plan.md)；当前已落地 P0：世界观与第一卷大纲拆成两个产物。

### 8.1 顺序与产物

| # | 步骤 | 入口 | 产物（落库） | 关键技术约束 |
|---|---|---|---|---|
| 1 | 设定问答 / 新建作品 | `POST /novel-assistant/sessions/*/messages`、`/from-form/tasks`、`/from-template/tasks` | `novel_design_session/message`、`novel_project`、`novel_world`、`novel_faction`、男主女主 `novel_character`（**不写大纲**） | 8 槽位问答；世界观模板 14 字段；模板优先于模型自由发挥；第一卷大纲由第 3 步独立生成 |
| 2 | 生成/重写世界观 | `POST /writing/projects/{id}/world/generate/tasks` | `novel_world`（新版本，旧版保留） | 结构化模板 5 板块；`is_current` 互斥 |
| 3 | 生成一卷大纲（由创作工作台发起；旧大纲页入口已移除） | `POST /writing/projects/{id}/outline/tasks` | `novel_outline` + `volume` + `plot_beat` + 伏笔 | **每次只准 1 卷**，支持 `total_word_count + volume_ratio`（343/352/3223）自动折算本卷预算，多卷返回 502 不保存；`target_word_max < min` 直接报错；带 `brief` 时按阶段覆盖/必含事件/违禁项做确定性对照，不合规带提示重试一次，结果写入回执 `brief_check` 并合并回分卷 `plan_brief.brief_check`；简报里的开篇策略会注入大纲与章节规划（仅第一卷）；有预生成角色时自动提交该卷阶段档案任务（简报 `auto_profiles` 可关）；旧规划向导的方向/骨架/需求单/简报走后台任务（`.../outline-plan/*/tasks`，无新建 UI 入口），结果页可保存草稿到 `app_outline_plan_draft` 或下载 JSON |
| 4 | 本卷配角 | `POST /writing/outlines/{id}/characters/supporting/tasks`；按简报补全走 `POST /writing/volumes/{id}/cast/{factions,characters}/tasks` | `novel_faction`、`novel_character`、`novel_volume_character` | 数量由 AI 定（按简报补全时由需求单定额）；同名/人数/复用 ID/势力归属校验失败整批不保存；规划向导可勾选"先生成角色"，大纲保存后自动接入分卷戏份；之前残留的未接入配角会按槽位职能优先复用（部分命中则其余重新生成），也可在需求单里清理完全未使用的残留 |
| 5 | 章节规划 | `POST /writing/volumes/{id}/chapter-plan/tasks` | `novel_chapter`（只有规划，无正文） | 章数由分卷字数预算预规划（`chapter_plan_range.target`），**逐章生成 → 校验 → 保存**，每章一个 `plan_chapter` 子任务（任务中心单独一行、独立进度）；单章失败重试 2 次后跳过，不影响整卷；`fill_gaps=true` 时只补本卷缺号（已有章节保留，区间取自 `planned_chapter_start/end`，含末尾没规划成功的章）；每章同时产出 `opening_type`（七式）/`hook_type`（十三式）/`hook_strength`（1–5），写作与核对按它执行；无预算的分卷仍整卷一次生成；章号全书唯一，默认取 `max+1`；分卷 `plan_brief.foreshadow_intent` 里的回收伏笔（ID+标题）与新埋伏笔（标题+简介）都会注入 PLAN/PLAN_CHAPTER 的 prompt；章节规划摘要字数必须落在本章正文目标字数的 1/5—2/5（`chapter_plan_summary_range`），不合规逐章重试，整卷生成时直接拒绝 |
| 6 | 正文初稿 | `POST /writing/chapters/{id}/draft/tasks`、批量 `.../batch-draft/tasks` | `novel_chapter.content` + `actual_summary` + `check_state`（状态 draft） | 正文落库后自动补 300–500 字**事后摘要**并登记新硬事实到 `novel_fact`（`CHAPTER_SUMMARY` 角色），失败只加提示；批量生成每章一个 `draft_chapter` 子任务（任务中心单独一行、独立进度），**单章失败只跳过该章**（记 `failed_count`/`warning`），全部失败才 502；单章初稿保存后不自动分析人物进展，批量生成时每个子任务在正文保存后立即分析该章人物进展（失败只记 warning）；正文 100–30000 字符；生成后按有效字数区间校验并自动修复（§8.2），区间与自校验结果写入 `check_state`；单章立即做 `CHAPTER_SELF_CHECK` 与单章实体发现，完整一致性按批量/阈值/增量策略另行自动发起（§9.0） |
| 7 | 人物进展 | `POST /writing/chapters/{id}/character-progress/tasks` | `novel_character_progress` | 引文必须逐字命中正文且含角色姓名，否则 502 不保存 |
| 8 | 审读 | `POST /writing/chapters/{id}/review/tasks`；事后摘要 `POST /writing/chapters/{id}/summary/tasks` | 报告写入 `novel_chapter.check_state.review`，并从任务结果返回 | 只给建议，不改正文；报告含模型 `issues`、八维 `scores`（总分 <60 自动改判「建议修改」）+ **确定性 `checks`**（引号配对/字数区间/章末钩子形态，`api/chapter_health.py`）；全书体检 `GET /writing/projects/{id}/health` 只做统计不调模型（`api/novel_health.py`） |
| 9 | 一致性核对 | 批量完成、变更阈值或遗留手动触发；遗留手工 `POST /writing/projects/{id}/consistency/tasks` | 报告在 `app_generation_job.result` | 自动范围=触发章节所属大纲全部已写章节；批量后一次、平时按指纹阈值增量重查，同一大纲活动任务合并并补跑一次（§9.0）；其余见 §9 |
| 10 | 修复 | `POST .../consistency/{job_id}/repairs/tasks` | 替换章节正文（状态回 draft） | 默认指纹校验：核对后被手工改过的章节拒绝覆盖（409）；请求带 `allow_stale=true` 时改为按当前正文修复，回执 `warning` 标出被改过的章号并提醒复核 |
| 11 | 章节契约 / 符合度 | `GET .../chapters/{id}/contract`、`POST .../conformance/tasks` | 契约即时派生；报告随任务 | 只查"本章是否完成契约"，不改正文 |
| 14 | 体检 AI 修复 | `POST /writing/projects/{id}/health/fixes/tasks` | `novel_chapter.content`（状态回 draft） | 把体检结论按章交给 `HEALTH_FIX` 角色修：引号、字数、摘要、事实矛盾、人物声音、钩子、节奏、对话占比、重复短语、形态标注可自动修；章号连续性等跨章结构问题只提示不自动改；缺摘要的章直接补摘要不重写正文 |
| 13 | 减弱 AI 痕迹（去 AI 味） | `GET /writing/chapters/{id}/ai-tells`、`POST .../humanize`、`POST .../humanize/tasks` | `novel_chapter.content`（状态回 draft） | 沿用 `agents/skills/humanizer/SKILL.md`（改编自 humanizer v4，中文版）：只改表达不改事实；回执给改写前后 AI 痕迹数量与逐条改动；`api/ai_tells.py` 确定性扫描（对比句/总结腔/套路神态/惯性副词/泛化比喻/破折号/单句成段），审读的机器检查也会报 `ai_tells`；正文初稿与润色的提示词已内置精简版规则 |

**贯穿项**：全书文风基准（`POST /writing/projects/{id}/style-baseline[/tasks]`）存在 `novel_project.style_baseline`，正文类 prompt 末尾按「文风基准 → 语态锚」顺序注入；第 1 章正文保存后自动回填校准段落（失败只记日志）。`novel_chapter.check_state` 以 JSON 保存生成时有效 `word_range`、保存后自校验、审读报告与符合度报告；正文改动会清掉旧的自校验/审读/符合度记录。全站统一字数口径为 `visible_length`（去空白后字符数，含标点）。全书体检（`GET /writing/projects/{id}/health`）是只读统计接口，不写库、不调模型（一致性核对会先读它，见下），但会读取 `check_state`，把自校验差异、审读建议、符合度报告和每章有效字数区间并入结论（MySQL 以 JSON 文本返回的 `fact_conflicts` / `check_state` 会先解析）；`POST .../health/snapshots` 保存快照并与上次对比（新出现/已解决/字数变化），`GET .../health/snapshots` 列历史，`GET .../health/export?format=md|json` 导出报告（`app_health_snapshot`）。体检与一致性核对互相注入：核对前先把体检的 fix/advise 结论作为 `known_health_issues` 传入（scope_notes 声明「不要重复上报」）；体检优先读取最近一次成功**全书级**一致性任务，把 `issues` 并成第 14 项「一致性核对」（major→必须处理），并返回 `consistency.scope=book` 与章节覆盖；没有书级结果时回退最近一次章节/卷级任务。设定与事实词典（`novel_fact`，CRUD `/api/v1/facts`）由事后摘要自动登记，正文生成前注入 `context.facts`；事后摘要还会对照已登记事实检查矛盾（`fact_conflicts` 列），体检以「事实矛盾」项报出；「自报数字」检查会实地数一遍引文字数。

### 8.2 正文字数校验与修复

初稿生成（单章 `draft` 与批量 `batch-draft`，两者走同一 `write_draft`）在保存前做字数校验：

- **区间来源**：有分卷预算时，区间为 `target_word_min/target_word_max` ÷ 该卷已规划章节数（`chapter_word_range()`），只有一边预算时另一边取 100 / 30000；分卷没有预算时，用本次 `target_characters` 生成 ±10% 的区间（`TARGET_LENGTH_TOLERANCE`）；最终都夹在 100–30000。有分卷预算时 `target_characters` 不再进入 DRAFT 请求，`word_range` 是唯一权威目标。
- **生成时**：区间以 `word_range` 注入上下文，`DRAFT` 角色被要求整章落在区间内。
- **字数口径**：全站用 `visible_length(content)`（去掉空白后的字符数，含标点）统计正文长度；`word_count`、`DraftReceipt.word_count`、审读/体检的字数判断与体检总字数都使用这一口径。
- **生成后**：不在区间就调 `DRAFT_LENGTH_FIX` 角色按章节规划**扩写/压缩**，最多 2 次（`LENGTH_FIX_ATTEMPTS`）；每次修复失败（模型报错、输出不合规）都保留上一版正文，绝不丢稿。
- **仍不达标**：按实际字数保存，`DraftReceipt.warning` 带上「不在 X—Y 区间，可重写或手动调整篇幅」，任务结果与前端提示都会显示。
- 重写/润色/续写不走这套逻辑，它们本来就有 `target_characters` 自己控制篇幅。

### 8.3 重写/润色/续写

`/outlines/{id}/rewrite`、`/chapters/{id}/rewrite|polish|continue`（及其 `/tasks`、`/stream`）。共同点：基于原文，保留旧版本或旧正文，失败不覆盖；成功后清空该章旧的人物进展，正文保存后同样生成事后摘要并运行自校验（差异写入 `check_state.self_check`）。续写是把新文本**追加**到原正文，追加后总长超过 30000 → 502 且原文不动。


### 8.4 正文生成策略总览

正文初稿的目标是“把章节规划摘要落实成可读场景”，不是让模型自由创作。主链路以 `write_draft()` 为准：

- **资料与事实优先级**：用户本次要求与已确认项目设定 → 唯一当前世界观、角色档案与阶段计划 → 分卷/章节计划（标题、规划摘要、`opening_type`/`hook_type`/`hook_strength`）→ 本卷前 12 个剧情节点 → 第 N−1 章摘要（优先 `actual_summary`，没有时回退计划摘要）及结尾原文最后 1200 字 → 本章出场角色与人物最新正文进展 → 已登记事实（最多 60 条）→ 文风基准。
- **提示词顺序**：角色任务 → 输出格式（正文纯文本；其余严格 JSON）→ 网文基础技能（按初稿/重写/续写/润色取文件）→ `prose-writing` 技能（重写/润色/字数修复追加 `revision.md`）→ 黄金三章技能（仅全书第 1–3 章）→ 资料 JSON → 文风基准 → **语态锚**（初稿用上一章结尾最后 800 字，续写用本章末尾 800 字，放在 prompt 最后）。初稿角色还内置去 AI 腔规则。
- **模型与工具**：请求可选模型 ID 和 `thinking`；正文智能体可经 MCP 工具读取章节/分卷/剧情节点，最多 3 轮；正文允许旧版 `{"content": ...}` JSON 兼容解析。
- **篇幅控制**：分卷有预算时按 `target_word_min/max ÷ 分卷章节数` 折算 `word_range`；没有分卷预算时用 `target_characters` 生成 ±10% 的区间。DRAFT 只接收 `word_range`，必须落在区间内，生成后最多 2 次 `DRAFT_LENGTH_FIX`。
- **落库后闭环**：`save_draft()` 先校验章节计划未变；`CHAPTER_SUMMARY` 生成 300–500 字事后摘要、登记最多 8 条硬事实、对照已登记事实写 `fact_conflicts`；`CHAPTER_SELF_CHECK` 读取完整正文及事实、前章、卷资料，再查设定/人物/前文冲突，将重要事件写入杂记并把差异保存到 `check_state.self_check`；单章级再运行 `discover_chapter_entities()`，只读本章验证新角色/势力证据并自动写入档案（杂记仍由自校验负责）；第 1 章在存在文风基准时回填校准段落；完整一致性核对通过 `schedule_auto_consistency()` 在批次/阈值/增量策略下另行发起（§9.0）。摘要/自校验/实体发现失败只加提示或日志，不丢正文；自动一致性任务失败只影响该任务。
- **后续独立任务**：人物进展（批量时每章正文保存后自动分析，单章需另启动）、审读、去 AI 味、全书体检、体检修复、一致性修复均独立于初稿保存；完整一致性自动任务在批量结束或单章变更累计达到阈值后发起，并优先做增量重查，但不阻塞正文任务；重写/润色/续写用 `target_characters` 控制篇幅，健康修复/去 AI 味/一致性修复以保留原情节与篇幅为原则。

---

## 9. 一致性核对与修复

这是全项目最复杂的子系统（`api/novel_consistency_api.py` 约 120 KB + `consistency_scope.py` + 4 个技能）。

### 9.0 自动发起与分层范围

一致性核对拆为**单章轻量校验**和**大纲完整核对**两层，前端不再有选章/选大纲入口。

**单章结束（正文生成后的即时阶段）**

- 初稿（含批量逐章）、重写、润色、续写保存成功后，先运行 `CHAPTER_SELF_CHECK`，再运行 `discover_chapter_entities()`。
- `discover_chapter_entities()` 只读当前章，运行 `ENTITY_DISCOVERY`，把证据逐字校验通过的新角色/势力写入 `app_entity_review` 并自动写入可落库的档案；不再处理杂记（杂记由 `CHAPTER_SELF_CHECK` 负责，避免重复写入）。
- 这两个步骤都不发起大纲完整核对；失败只记 warning/日志，不影响正文。

**大纲完整核对的自动触发**

- **批量结束**：`write_batch_drafts()` 在整批章节都完成（或部分成功后）按受影响大纲分组，每个大纲只强制发起一次全量核对，不再由每个子章节触发。
- **单章/重写/润色/续写**：`schedule_auto_consistency()` 先用 `auto_consistency_due()` 比较当前大纲章节指纹与最近一次自动核对结果；没有自动基线时发起首轮全量，之后只有变更章节数达到 `AUTO_FULL_CHANGE_THRESHOLD=3` 才再发起。
- **同一大纲合并**：`active_auto_consistency()` 检测该大纲是否有运行中的自动核对；若有，本次触发只记录一次待补跑（`AUTO_CONSISTENCY_PENDING`），旧任务结束后再发起一次全量补跑。任务 key 仍是唯一值；自动任务仍带 `auto_created=true`。
- **范围**：触发章节所属大纲版本下所有已有正文的章节；未绑定分卷时回退最新大纲（触发章未绑定则把它自身补入）；没有大纲不发起。手工选章 API 的 20 章/12 万字符限制仍保留。

**增量重查**

- `auto_consistency_plan()` 读取最近一次成功的自动核对和当前章节指纹；有基线且非强制全量时，本次核对范围是**变更章节 + 前后相邻章节**；变更太多或强制全量时退回全大纲。
- 增量任务只把变更范围交给 `check_consistency(auto=True)`；完成后由 `merge_incremental_auto_report()` 把本次核对结果与基线合并成覆盖全大纲的最新报告：保留未重查章节的旧问题、追加/替换重查范围的问题，合并章节列表、引用和章节指纹，并在 `limitations` 中明确这是增量重查。
- 报告新增 `auto_scope`（`full`/`incremental`/`book`）、`audited_chapter_ids`、`baseline_job_id`；任务标题区分「自动一致性核对」「自动一致性增量核对」和「全书一致性核对」。
- 自动完整核对不再运行 `discover_new_entities()`；实体发现已由单章阶段负责。手动 API/MCP 一致性路径仍保留原实体发现，避免破坏旧调用。

**全书级核对与书级 baseline（当前为手动触发，尚非完本门禁）**

- `POST /writing/projects/{id}/consistency/book/tasks`：读取项目全部已有正文章节及全部大纲/分卷/分卷角色，运行一次书级核对；任务标题「全书一致性核对 · N 章」，`auto_scope=book`，`audited_chapter_ids` 为全书已写章节；不运行实体发现。任务 request 保存 `book_scope=true`。
- `GET /writing/projects/{id}/consistency/book`：读取最近一次成功书级任务（`app_generation_job.request.book_scope` 识别），用章节指纹对比当前正文，返回 `coverage`（current / stale / never、stale/never 章号、逐章状态）及问题列表；`latest_book_result()` 只取书级任务。
- `GET /writing/projects/{id}/health` 优先使用书级结果并返回 `consistency.scope=book` 与覆盖；没有书级结果时回退最近一次章节/卷级任务。健康接口读取前会 flush 任务持久化队列，避免刚完成的任务因异步落库延迟不可见。
- 书级核对当前与按大纲自动核对并存：按大纲任务继续负责生成过程中的触发、增量与补跑；书级任务用于项目级覆盖基线。跨卷依赖失效和问题生命周期属于后续阶段。

**完本门禁与统一失效（P0）**

- 书级 baseline 按当前章节指纹实时比对，因此任何会改正文/标题/摘要/章节状态/分卷或章号的路径都会自动让对应章节成为 `stale`，不依赖某个写入入口单独失效。健康体检会为 `stale` / `never` 章节生成“全书一致性核对已过期 / 章节尚未纳入书级核对”类 `fix` 结论。
- `GET /writing/projects/{id}/consistency/book` 同时返回 `completion`（ready/blockers/coverage/major_count）。`PATCH /api/v1/projects/{id}` 将项目改为 `completed` 时执行门禁：无书级 baseline、有未写正文的章节、coverage 有 stale/never、或仍有 major 一致性问题时返回 409 和 blocker 文案；新建项目不能直接以 `completed` 状态创建。导入作品保留只读生成流程，不走该门禁。
- 体检页仍用“全书一致性覆盖 x/y”和“待复核”提示；作品概览新增“标记完本”按钮，调用同一 PATCH，通过后项目状态变为已完成。
- 当前尚未实现显式豁免留痕；正文变化不会自动把已完成项目改回写作中（只让书级 results 变 stale），自动派发书级核对也仍是手动触发。

**正典账本 v1 与 L0 确定性检查（P1）**

- 新表 `novel_canon_assertion` 保存结构化断言：`entity_type/entity_key/entity_name`、`attribute/value`、`valid_from_chapter/valid_to_chapter`、`source_chapter_id/source_quote`、`origin`、`validity_kind`（fact/belief/rumor/plan）、`status`（candidate/established/superseded/rejected）、`confidence`、`supersedes_id`、幂等 `fingerprint`。正典表独立于 `novel_fact` 与自然语言人物进展；新表需要迁移 `db/migrate_canon_ledger` / `deployment/canon-ledger.sql`（缺失时体检会查不到表，先迁移后重启）。
- `POST /writing/projects/{id}/canon/extract/tasks` 异步回填候选：读取当前正文哈希匹配的 `novel_character_progress` 和 active `novel_fact`，生成 `current_state`、`life_status`、`presence` 及事实候选；同章节/人物/属性/来源/指纹去重。抽取只产生 candidate（`presence` 为 structural established），不自动确认成 canon。
- `GET /writing/projects/{id}/canon/assertions`、`POST .../canon/assertions`（手工断言；有来源章节时引文必须逐字命中正文）、`POST /writing/canon/assertions/{id}/status`（确认/废弃/拒绝）；`GET .../canon/check` 运行 L0；体检把结果并入 `canon` 检查项，未初始化时给出 note 级“正典账本未初始化”。
- L0 v1 只使用 `status=established` 且 `validity_kind=fact` 的客观断言：`L0.CANON.DEAD_APPEARS_LATER`（死亡确认后，后续章节出现且非回忆/幻象/传闻等标记的人物进展）、`L0.ITEM.OWNER_CONFLICT`、`L0.ITEM.QUANTITY_CONFLICT`、`L0.DEADLINE.CONFLICT`、`L0.IDENTITY.CONFLICT`（同实体同属性同章/重叠区间的已确认客观值冲突）、`L0.CANON.IDENTITY_PROFILE_MISMATCH`（性别/姓名与人物档案不符）、`L0.CANON.DEADLINE_OVERDUE`（`deadline_chapter/deadline_at` 过期且无结清断言）。belief/rumor/plan 不参与硬冲突；`completion_readiness` 会把这些 fix 级问题计入完本门禁（未初始化只记 note，不阻塞旧项目）。
- v1 限制：抽取只覆盖人物进展与事实词典，暂不做 LLM 全文正典抽取；物品归属/期限/数量等结构化规则值需要手工断言或后续抽取；页面已提供补记/废弃断言，但不是原子 retcon，也没有影响范围预览。

**依赖失效与问题生命周期（P2）**

- 书级任务在结果中保存 `chapter_entities` 索引（章节 → 人物进展实体 + 正典来源断言的实体）；`book_coverage_snapshot` 先按章节指纹标直接 stale，再让后续章节中与变更章节共享实体者进入 stale（含跨卷），并返回 `stale_reasons`、`dependency_stale_chapter_numbers`、`baseline_entity_index_available`。旧 baseline 没有索引时只按变更章节失效。
- 新增 `app_consistency_issue` 持久问题表；书级核对完成后把本次问题按指纹（severity/category/title/证据/basis）upsert，保留 open/accepted/fixing/waived 状态；上次未再出现且非 waived/resolved 的问题标 resolved，已 resolved 的问题再次出现时重新 open。
- `GET /writing/projects/{id}/consistency/issues` 分页列出问题，可按 status/severity/category 过滤；根据当前书级覆盖返回 `effective_status=stale` 和 `stale_chapter_ids`。`POST /writing/projects/{id}/consistency/issues/{issue_id}/status` 支持 open/accepted/fixing/resolved/waived/stale；豁免必须填原因并记录 `waived_by/waived_at`。问题接口不截断 30 条；`ConsistencyReport.issues` 上限从 30 提到 300，增量合并也不再丢弃第 30 条以后的问题。
- 完本门禁改用问题生命周期表判断 major：仍有 open/accepted/fixing/stale 的 major 时阻塞；resolved/waived 放行；没有生命周期记录的旧项目回退到 baseline `major_count`。健康体检会把已 resolved/waived 的问题从当前一致性结论中过滤。
- `GET /writing/projects/{id}/consistency/coverage` 返回卷→章节矩阵（含 current/stale/never 与 stale 原因）；前端新增“全书一致性”项目页：顶部显示书级 baseline/覆盖/问题/正典计数与完本阻断，提供“全书核对”“最终核对”“刷新”、覆盖矩阵、一致性问题分页及接受/修复/豁免操作、正典断言确认/废弃、回填正典和手工补记断言。导入作品隐藏该页；只读账号隐藏写操作。
- 当前仍缺原子 retcon（补记新断言与废弃旧断言分开操作）和依赖变更自动升级书级任务；书级重查仍由“全书核对/最终核对”按钮触发。

**章前正典预检与修复范围门禁（P3）**

- `chapter_plan_precheck()` 读取已确认的客观正典断言：若后续章节计划仍让已确认死亡的角色在无回忆/幻象等标记的情况下出场，或推进已过期且未结的明确期限，则预检失败；正典账本未初始化时预检直接通过并标记 skipped。
- 新增 `GET /writing/chapters/{chapter_id}/plan/precheck`；`write_draft`、`rewrite`、`polish`、`continue` 在调用模型前执行同一预检（路由统一调用 `enforce_chapter_plan_precheck`），失败直接 409，不进入正文生成；批量写作的子任务失败会按现有批量逻辑记 warning 并跳过该章。预检针对章节计划摘要/标题，不按当前正文单独判断；死亡断言与计划同章时不按“死亡后”阻断，后续章节才阻断。
- 一致性修复按问题 `basis.kind` / category 分类：`project/world/region/power_system/power_rank/cheat_system/faction/outline/volume/plot_beat` 或 `category=world` 属全局修复，其余（如 character/chapter）属局部修复。`POST /writing/projects/{id}/consistency/{job_id}/issues/{index}/repair/plan` 返回 scope、requires_confirmation 和现有修复建议，不调用模型也不改正文；单条/批量修复对全局问题要求 `confirm_global=true`，否则 409；局部修复保持原流程。
- `POST /writing/projects/{id}/consistency/book/final/tasks` 运行两轮独立全书核对，按问题指纹合并去重（同指纹保留更严格 severity），结果标记 `audit_mode=final`、`audit_passes=2`；issues 上限提高到 600，合并结果保存审批记录/问题生命周期并更新书级 baseline。
- 新增版本化全书蓝图 `novel_book_plan`：`GET/POST /writing/projects/{id}/book-plan` 读取最新版本、每次 POST 创建新版本；字段 `end_condition`、`required_end_phrases`、`forbidden_end_phrases`。完本门禁读取最新版本：终章正文缺少必需短语或出现禁入短语均拒绝 completed；原项目没有蓝图时不额外阻塞。前端“全书一致性”页提供“完结约束”按钮，弹窗按行填写必需/禁入短语。终章按“最后一章有正文”的章节判断，短语按原文逐字匹配。
- 当前全局“方案”仍复用问题自带的 suggestion，没有单独生成多步修复方案或预览 diff。

**其他**

- 自动 payload 仍用 `ConsistencyRequest.model_construct()` 绕过请求模型的 20 章上限；`check_consistency(auto=True)` 跳过 120000 字符手写限制与 800000 字符上下文硬上限；增量/全量都由分片或简单路径处理。
- 旧的手动选章/修复 API、`consistencyView()`、`consistencyDialog()` 继续作为兼容代码保留，但当前界面没有入口；自动核对问题继续写入审批记录并汇总体检。
- 完成后的「打开小说查看结果」进入全书体检；体检优先取最近一次成功书级一致性任务，回退最近一次普通一致性任务。

### 9.1 伏笔回收的双重核对

若核对范围里存在**伏笔回收**（某条伏笔的 `consumed_chapter_id` 在范围内、`planted_chapter_id` 在范围外），系统会自动补读该伏笔的**预埋章节**，用于「回收是否兑现了预埋」的双重核对（自动全量任务的范围是该大纲全部已写章节，增量任务是变更章节及相邻章节，手工路径是所选章节）：

- 上限：最多 8 条伏笔、单章正文 4000 字符、合计 18000 字符（`MAX_PAYOFF_PAIRS` / `PAYOFF_CHAPTER_CHARS` / `TOTAL_PAYOFF_CHARS`）。
- 上下文新增 `foreshadow_payoffs`（伏笔 id、标题、类别、简介、预埋/回收章号）与 `auxiliary_chapters`（预埋章的 id/章号/标题/正文/对应伏笔标题）。
- **辅助章节不算核对范围**：只用于伏笔前后比对，不能据此判定人物、世界规则等其他偏移；报告若引用了它们，`limitations` 会补一句「辅助章节仅用于伏笔前后比对」。
- 引文校验：`validate_report` 的可用章节 = `selected_chapters ∪ payoff_chapters`，引文仍须逐字命中；`reference_records` 同步收录这些章节，允许 `basis.kind=chapter` 指向前一章。
- 分片路径同样生效：每个分片的 scope 都带这批辅助章节；预算不够时按 3000 → 1500 → 600 字符逐级压缩，最后才丢弃正文、只留章号。
- 技能措辞在 `agents/skills/consistency-evidence`（如何比对）和 `consistency-verify`（只放行伏笔类问题引用辅助章节）。

### 9.2 两条路径

- **简单路径**：选中章数 ≤5 **且**能装进一个分片（分片上限 18000 字符 / 6 章）→ 单次 `CONSISTENCY` 智能体。判定在 `api/novel_consistency_api.py:698-700`。（常量 `STAGED_TEXT_LIMIT=30000` 已定义但当前分支没用上，别拿它当阈值。）
- **分片路径**：否则四阶段 map-reduce，每个阶段是独立子任务、独立技能、独立进度条。

```
阶段1 分片取证（每片一个子任务）  切片规则：≤18000 字符 / ≤6 章，片间保留 1 章重叠；单次核对上下文预算 60000 字符，超出先自动删体检已知项、再放宽到 80000，仍装不下才提示缩小范围
   ↓  每片产出：结构化 facts + 本片 issues
阶段2 跨片对照（1 个子任务）      只用 facts 找跨片矛盾，不重读正文
   ↓
阶段3 程序合并 + 合并智能体       代码先按 (category,title,依据字段,引文) 去重、截断 30 条，
   ↓                             再由 CONSISTENCY_MERGE 复核去重与排序
阶段4 逐条验证（1 个子任务）      只验证候选问题，不允许新增事实
   ↓  父任务汇总最终报告 + 限制说明
```

- 手工选章 API 仍限制单次正文总量 120000 字符（超了 422）和 20 章；自动任务（§9.0）不设这两个上限，全量覆盖该大纲全部已写章节、增量只覆盖变更章节及相邻章节，并自动分片。
- 分片覆盖不完整会直接 500 停止（`"分片覆盖不完整，已停止核对"`），宁可不核对也不给残缺结论。
- 每一阶段都**可降级**、不拖垮整体：阶段1 失败 → 该片退回单分片核对；阶段2 失败 → 只保留分片候选；阶段3 失败 → 保留程序合并结果；阶段4 失败 → 退回程序校验。降级原因写进 `limitations`。
- 父任务的 `request.children_plan` 驱动前端 4 条进度条；`GET /generation-jobs/{id}/children` 取子任务。

### 9.3 防幻觉的硬校验

- 每条问题的 `evidence[].quote` 必须在本次读取的正文里**逐字**出现；`basis` 必须是白名单字段且引文在对应档案里逐字出现；章节不能用自身正文自证矛盾。
- 核对不上的问题逐条丢弃并在 limitations 注明条数；若报告声称有偏移但问题全被丢弃 → 结论降级为"资料不足"。
- 上下文按实体检索并限预算（`consistency_scope.py`），只加载当前分片相关的人物/分卷/伏笔/规则，不是全书灌进去。
- 报告明确标注"数据库主键不是章节号/卷号"、不连续章号的范围限制。

### 9.4 修复与审批联动

- 报告里的问题可编辑修复意见 → 采纳 → 后台修复任务（按书籍串行，`repair_lock`）。
- 修复前校验 `chapter_fingerprints`：核对之后被改过的章节拒绝覆盖。
- 一个问题涉及多章时，全部成功且原文校验通过才一并保存；成功后正文状态回 `draft`，并清除该章人物进展。
- 审批项 `app_consistency_approval`：采纳后保持 `pending`，**修复成功自动转 `approved`，失败退回 `pending`**（`api/novel_consistency_api.py:1197-1208`）。
- 正文生成后的单章阶段会运行实体发现：引文逐字校验通过的新角色/势力写入 `app_entity_review`，能在当前世界观落库的通过 `auto_approve_pending()` 自动写入档案，其余保留待审；杂记由 `CHAPTER_SELF_CHECK` 写入。自动完整一致性任务不再重复执行实体发现，手工一致性接口保留兼容执行。

---

## 10. 智能体与技能体系

### 10.1 技能文件格式

`agents/skills/<name>/SKILL.md`：

```
---
name: <与目录同名的 id>
description: <中文一句话>
---
（正文，注入 prompt 的部分）
```

- **不做 YAML 解析**：切成 header/body，只校验 `name: <id>` 存在且正文非空；`description` 运行时不读（页面标题来自代码常量）。
- `references/` 子目录**不会自动扫描**，由各 `*_skills.py` 白名单逐文件读取；多文件以空行拼接。
- 文件缺失/为空/名称不符 → `*SkillError` → API 转 503。
- `distillation.json` / `sources.json` / `complementary-distillation.json` / `serial-writing-workflow` 只作溯源与维护用，不进运行时 prompt。

### 10.2 24 个技能

| 类别 | 技能 |
|---|---|
| 题材大纲（12 专项 + 1 通用） | `outline-general`（**总是加载**）+ `outline-xuanhuan/urban/wuxia/xianxia/history/scifi/mystery/fantasy/romance/game/apocalypse/supernatural` |
| 正文写作 | `prose-writing`（SKILL + `references/scene-craft.md`、`story-rhythm.md`，重写再加 `revision.md`） |
| 开篇 | `opening-chapters`（SKILL + `references/opening-methods.md`） |
| 网文基础 | `webnovel-basics`（按 8 种模式选文件；新增题材/受众、人物心理、场景描写三份白名单引用） |
| 一致性四阶段 | `consistency-evidence` / `consistency-compare` / `consistency-merge` / `consistency-verify` |
| 其他 | `chapter-conformance`、`setting-expansion`、`humanizer`（去 AI 味，仅"减弱 AI 痕迹"任务加载）、`serial-writing-workflow`（不自动注入） |
### 10.3 题材匹配规则

`outline_skills.select_outline_skills(genre)`：去空格后为空 → 只 通用；否则凡"别名子串命中"即入选，**按别名在 genre 中出现的位置升序**叠加（所以"玄幻+都市"两个专项都会加载，顺序按用户写法），同一技能只加一次，结果恒为 `(GENERAL, *命中项)`。未知题材回退通用，并提示"暂无专项蒸馏资料"。修真/修仙→仙侠，架空历史→历史，单独"架空"不匹配历史。

### 10.4 条件加载（最容易写错的点）

- `opening-chapters` 只在**全书第 1–3 章**加载，判定是 `type(chapter_number) is int and chapter_number in (1,2,3)`（`agents/prose_skills.py:50-53`）。用全书章序，**不用数据库 ID、不用卷内序号**；新卷第一章不算全书开篇。
- 世界观蓝图加载 `outline_* + webnovel(blueprint)`；项目页"生成/重写世界观"**不加载任何技能**；审读、一致性简单路径、选题不加载技能。
- `webnovel-basics` 新增三份按任务读取的引用：`genre-and-audience`（蓝图/大纲）、`character-psychology`（蓝图/大纲/角色/章节规划）、`scene-and-description`（正文初稿/续写/重写/润色）；它们同样由 `agents/webnovel_skills.py` 的 `MODE_FILES` 白名单加载，不改变其他角色不加载技能的约束。

### 10.5 模型调用

- `core/model_config.py` 定义 16 个档位，强制恰好一个 `main_model`（当前 `DEEPSEEK_FLASH`）；`THINKING_CAPABLE_MODELS` 标记 7 个实测可返回思考内容的档位（DeepSeek Flash/Pro、Gemini 4 Neon、Grok 4.7/4.6、Qwen 3.8 Flash、GLM 5.4），`/models` 下发 `thinking` 布尔值；profile id 是小写键名（`deepseek_flash`），`resolve_profile` 兼容旧 id `deepseek`/`gemini-pro`。
- 请求体可选 `model`，省略时使用账号主模型（`app_account.default_model`，由 `GET/PUT /api/v1/models` 读写），账号未设置或所设模型已不可用时回退系统 `main_model`；未知或未配置完整（缺密钥/地址）的显式模型在调用前就失败（不浪费一次生成）。
- `agents/llm_streaming.py` **不管重试、超时、temperature**：超时来自 `ModelProfile.timeout`（默认 120 s），重试在调用方（`max_retries=0`，仅在"空内容/只有思考"时回退一次非流式；工具返回 5xx 时回退无工具请求）。未设置 `max_tokens`。

### 10.6 输出校验与兜底

| 检查 | 规则 |
|---|---|
| 正文长度 | 100–30000 字符（`api/writing_schemas.py`）；初稿还要落在分卷预算折算的每章区间内，否则自动修复（§8.2） |
| 单章处理上限 | 重写/润色/审读/符合度 >30000 → 422；续写后总长 >30000 → 502 不动原文 |
| 资料容量 | 序列化上下文 >200000 → 422；人物上下文单独 150000 |
| 章节摘要 | >8000 → 422 |
| 大纲卷数 | 只能 1 卷 |
| 章节规划章数 | 必须落在区间内 |
| 截断 | `finish_reason ∈ {length, content_filter}` → 不完整错误，不落库 |
| 空响应/只有思考 | 报错，不落库 |
| HTML 冒充 API | 识别并提示检查服务地址（常见于网关地址填成网页） |
| JSON 提取 | 取首个 `{`/`[` 后 `raw_decode`，容忍前后说明文字 |
| 代码围栏 | 闭合的剥掉；未闭合直接判定失败，绝不保存半截 |
| 纯文本正文 | 仅正文允许非 JSON，其余结构化任务必须 JSON |
| 新建小说模板原创性 | 所选模板只作结构参考；势力/角色/大纲生成结果不得复用模板名称、来源作品名或原文设定（`template_source` 元数据除外），自动重试一次后仍不合规返回 502；新流程角色构造须至少 1 个 `lead_candidate=true` 的角色模板，主角只能从 `can_be_protagonist` 为 true 的角色中选择（新角色字段 `template_role_position`/`template_functions`）。除名称校验外，大纲阶段增加 `outline-audit` 结构原创性审查：对照所选模板检查开局、金手指、角色功能、势力/反派、升级路线、结局是否复刻；每条结论必须有模板与大纲（或作品基础）双边引文；`fix` 项阻断创建。生成提示词携带 `adaptation_mode`（`reconstruct` 默认 / `elements` / `close`）与 `same_source_groups`，反克隆规则要求至少改写开局事件、金手指/导师功能、势力关系/反派结构、升级路线、主角目标、终局解法中的 4 项，禁止原顺序复现退婚三年之约、戒指老爷爷、收集异火、外院灵火值、丹会、魂殿分殿总殿、献祭成神、帝焰斩魔、异族女王强行结契等标志性桥段组合。前端阶段 1 提供「改编强度」，阶段 2/3/4 显示同源模板风险提示，大纲面板显示结构审查结果并提供「重新审查」；旧草稿首次打开时自动补做审查。阶段 2 可选最多 3 个世界观（1 主 + 最多 2 辅）并按维度融合；`auxiliary_world_templates` 与 `WORLD_FUSION_GUIDE` 约束辅助世界观只提供地理/势力/风俗/历史/冲突母题/力量代价；大纲结构审查新增 `world_fusion` 类别。 |

### 10.7 写作知识库与补充技能引用

- `agents/knowledge/` 是独立的结构化写作知识库，不默认注入运行时 prompt；与 `agents/skills/` 的技能规则分工维护。目录含 `novel_categories.json`（12 个主类别 + 12 个常见标签，记录读者承诺、开局/大纲/人物抓手、常见冲突与偏离信号）、`scene_bank_index.json`（15 套场景文案与 13 个已抽取描写词汇类别的索引）、`psychology_index.json`（23 个心理学文档的主题索引及抽取状态）与 `README.md`。
- 这三份索引只记录结构、来源和使用规则，不把大体量素材整库拼接；`novel_categories.json` 已有完整的 12 类结构，但尚未接入前端题材选择器或运行时检索接口。
- `agents/skills/webnovel-basics` 新增 `references/genre-and-audience.md`、`references/character-psychology.md`、`references/scene-and-description.md`，由 `MODE_FILES` 按任务加载；`distillation.json` 的 `runtime_files` 与 `automatic_modes` 同步更新，`complementary-distillation.json` 记录本轮 200 个已抽取文档的覆盖、取舍与缺口。现有 `sources.json` 的 37 条大纲溯源记录保持不变。
- 当前素材抽取覆盖 521 个清理后文件中的 200 个 `.txt/.docx`（约 232 万字符）；`.doc` 263 个仍是主要缺口，尤其是男频/女频与部分大纲、类型专题资料。
- 原创科幻模板套装（账号模板库）：世界观 8 个（地球停转前，我们开了家维修站；时间管理局临时工；火星没有墓地；记忆二手市场；月球背面的收费站；人类最后的快递员；冬眠舱房东；深空灯塔守夜人），完整剧情 8 个（同名，来源 `原创·科幻剧情`），势力 8 个（赤道维修联合站；时间管理局；火星殡葬与回收站；记忆交易所；月背航道收费站；最后一公里快递站；深眠公寓租客联盟；深空灯塔守夜人协会，来源 `原创·科幻势力`），角色 10 个（林河；苏禾；贺川；周岚；沈青禾；陈渡；陆小满；顾长明；宁舟；许棠，来源 `原创·科幻角色`，其中 8 个主角候选、2 个核心角色，角色与势力的 `factions`/`members` 双向同步）。

---

## 11. 前端工作台

### 11.1

- **视觉基线（2026-12-19，起点读书风格）**：浅灰背景 `#f5f6f7`、白色内容卡片、红色品牌 `#d8261c`；顶部白色导航（品牌/栏目/账号与模型工具），作品页二级导航横排；标题衬线、UI 无衬线（PingFang SC / Microsoft YaHei）；作品书架使用书封卡片网格，作品概览使用左侧书封 + 右侧标题/简介/标签。新增 `frontend/qidian.css` 作为最终覆盖层，加载顺序在 `workbench.css` 之后；新页面优先复用这些令牌，不再逐页写紫色/渐变。
- **UI 改动验证（强制，见 AGENTS.md §7）**：改任何前端页面/样式/弹窗/交互后，必须用 Playwright（`channel="msedge"`、非 headless、`--start-maximized` + `no_viewport=True`）打开真实运行页面并最大化窗口截图核对，不能用 mock 或静态检查代替；专用登录态目录 `.tmp-pw/profile`（已 gitignore），截图失败需在交付说明中明确写出。
- **前端开发铁律（强制，见 AGENTS.md §8）**：改 UI 必须真实浏览器最大化截图分析并按需对照修改前；任何情况下不得出现页面/工作区/侧栏滚动条；卡片信息必须完整展示、不得被遮挡或裁切；UI 调整从合并按钮、清理不重要提示和说明开始。
 文件与加载顺序

`index.html`（唯一页面，静态声明全部容器与 8 个 `<dialog>`）→ `runtime-config.js`（同步注入 `window.AITXT_CONFIG.apiBaseUrl`，空串 = 同源 `/api/v1`）→ importmap（给模块加统一 `?v=`）→ `bootstrap.js`（动态 import `workbench.js`，等 `ready`，摘启动遮罩，失败显示错误与重试）。

| 文件 | 职责 |
|---|---|
| `workbench.js` | 13180 行 / 约 679 KB，工作台全部行为 |
| `generation-stream.js` | SSE 增量解析（跨包 UTF-8/CRLF 都能拼）+ 生成视图组件（思考/正文/状态）+ 字段中文映射 |
| `api-client.js` | base 解析、token 存取（`mojian-session`）、带 Bearer 的 fetch、401 广播 |
| `public-library.js` / `public.html` / `public.css` | 公共书库 + 在线阅读器，独立入口，`?book=&chapter=&offset=` 路由，30 秒轮询 |
| `workbench.css` | 全部样式，按功能块**增量追加**（同一选择器可能被后文覆盖，改样式要按文件顺序判断优先级） |
| `qidian.css` | 起点读书风格覆盖层（顶部导航、作品书架书封卡片、红色主操作、字体与圆角、隐藏滚动条）；必须在 `workbench.css` 之后加载 |

### 11.2 导航结构（两级）

- 顶栏账号主模型控件：`#current-model` 原生下拉改为 `#current-model-button` 按钮 + `openModelPicker()` 弹窗（`openAction`，按「默认 / 支持深度思考 / 不支持深度思考」分组展示，显示模型名、标签与当前选中态），确认后调用 `PUT /models/default` 并刷新；只展示 `GET /models` 返回的已配置档案。当前模型不支持深度思考时，顶栏 `#thinking-toggle` 禁用且取消勾选，请求层不再下发 `thinking=true`；切换回支持思考的模型后恢复用户原有开关偏好。`core/model_config.get_model()` 已合并 `set_loonlink_claude_model()` 与 `set_loonlink_grok_model()`，共 16 个档位（Claude Sonnet 5-5/Sonnet 5/Haiku 5-5、Grok 4.7/4.6）。
- **顶部 `.topnav`**（`index.html` 内、`<header class="rail">` 中，品牌与工具之间）：项目书架 / 角色模板库 / 剧情模板 / 世界观模板 / 势力模板 / 任务中心（进行中数）/ 审批中心（待审数）。**始终可见**——任务页与审批页会隐藏 `.topline`，但不隐藏 `#topnav`，否则那两页无法切走。
- **顶部 `header.rail`** 同时承载品牌、账号主模型选择、深度思考、账号切换/修改密码/退出、公共书架外链和「＋ 创作工作台」红色按钮；页脚 `.rail-footer` 单独显示连接状态与接口文档。旧的深色左栏已移除。模型下拉的“系统默认”选项表示清除账号主模型、跟随系统默认；选择具体模型会调用 `PUT /models/default` 保存到当前账号，按账号而不是浏览器隔离。模型弹窗分类与深度思考开关禁用均由 `/models` 的 `thinking` 字段驱动。
- **顶部 `#section-submenu`**（header 第二行）：显示当前栏目的子菜单。
  - `activeSection()` 把 `state.screen` 映射为栏目：`trends/document-report/setting-report → files`；`analysis/analysis-report/analysis-library/analysis-review → analysis`；`tasks/progress → tasks`；`approvals`；其余（项目页、回收站、未知状态）→ `library`。
  - 文件选题 → 文件选题 / 历史选题 / 设定补全，由 `state.fileSection`（`compose|history|setting`）控制，`trendsView()` 按它只渲染对应区块。
  - 
  - 任务中心 → 全部任务 + 各分类，计数来自 `state.taskMeta.counts.category`；顶部的种类/生成状态/日期三项筛选在同一行，条件收进下拉浮层，种类与状态可多选（`state.taskCategoryFilter` / `state.taskStatusFilter` 两个 Set，空集 = 全部），日期为预设单选（`state.taskDatePreset`：今天/昨天/近 7 天/近 30 天/全部/自定义）。
  - 审批中心 → 待审批（带总数）。
  - 项目书架 → 子菜单区隐藏，主内容区由 `libraryView()` 承载书封卡片网格，旧的 `#library-block` 永久隐藏（`renderSectionMenu()` 固定 `hidden = true`，保留 ID 供 JS 兼容）。
- **作品页二级导航**（`renderProjectNavigation`，位于主内容区顶部）：项目切换器 + 9 个页面入口（作品概览、角色档案、创作工作台、正文创作、全书体检、全书一致性、AI 消痕、伏笔档案、杂记），横向排列；起点皮肤隐藏图标、只保留文字，选中项为红色下划线。说明保留在按钮 `title` 中；全书体检/AI 消痕的顶栏标题补齐为对应页面名。9 个入口均可正常切换（导入作品隐藏全书体检/全书一致性/AI 消痕）；伏笔档案/杂记的下拉兜底常量 `foreshadowStatusFallback`、`foreshadowCategoryFallback`、`miscTypeFallback` 已在 `workbench.js` 补齐，首帧不再因 ReferenceError 停在上一页。
- **书架页**：`state.project` 为空时主区渲染 `libraryView()`（书封卡片网格 + 创作工作台/草稿箱/导入/回收站/刷新）；点顶部「项目书架」调用 `openLibrary()` 清空当前作品回到该页，书架页隐藏 `.topline`；打开作品后主区换成 `hero + xxxView()`。
- **前端 clean URL 路由**：`parseAppRoute()` / `routePathForState()` / `applyAppRoute()`，默认 `/` 归一到 `/library`；支持 `/project/{id}/{tab}`、`/tasks`、`/tasks/progress/{jobId}`、`/approvals`、`/templates/{characters|plots|worlds|factions}`、`/files/{compose|history|setting}`、`/trash`、`/new-novel`。`render()` 在 `routeReady` 后通过 `syncBrowserRoute()` 把当前状态 push 到地址栏，`popstate` 重新应用路由；初始加载按路由决定是否打开作品，非项目路由不会额外加载 remembered project（`loadLibrary(..., {openTarget:false})`）。服务端 `core/static.py` 对未知无扩展名路径回退 `index.html`，但 `/api/`、`/docs` 与带扩展名资源仍正常 404。
- `/new-novel` 隐藏 `.topline`（避免与页面自有标题重复并腾出内容高度）；`.new-novel-center` 把 `.new-novel-scroll` 与 `.new-novel-create-bar` 分成上下两部分，底部操作条不再覆盖中间表单。四阶段流程为作品基础（1）→关键势力构造（2，世界观模板+势力模板）→关键角色构造（3，角色模板+主角）→剧情骨架与大纲构造（4，完整剧情模板+三阶段剧情骨架+分卷大纲）。阶段 2/3/4 为聊天阶段：`.new-novel-page.chat-stage` 隐藏右栏“已完成阶段”、隐藏中栏“工作空间”面板头并压缩页头标题。模板只借鉴结构与功能，生成结果改名并改写设定，不复用模板名称与原文；模板选择弹窗说明和三个聊天阶段的初始助手消息都明确提示这一点。阶段 2 顶部选择恰好 1 个世界观模板与势力模板，生成的关键势力包含立场/行事方式/力量梯队/基础力量/特殊力量/特殊力量限制等字段，生成后自动调用势力体系检查；检查存在必须修正项时禁用下一步，可编辑相关势力并重新检查，通过后进入阶段 3。阶段 3 先选角色模板；新流程必须至少选择 1 个 `lead_candidate=true`（标记为「可作主角候选」）的角色模板才自动生成，角色势力只能来自阶段 2 的势力清单或“散人”；只有主角候选模板产生的角色显示「设为主角」并可点选，其他模板产生的角色显示「非主角模板」，不能设为主角；未选择主角候选模板时禁用生成并显示提示。阶段 4 显示已选世界观（不可在本阶段修改），只选择完整剧情模板（至少 1 个、最多 12 个），生成完整大纲流程图后由页脚「创建并进入世界观向导」原子创建作品。请求携带第一轮作品基础、所选模板名称与截断后的模板内容（角色模板最多 30、势力模板最多 12、完整剧情模板最多 12、世界观模板 1 个）及当前阶段已构造数据；聊天区、图鉴/流程图与检查报告滚动区隐藏内部滚动条。草稿 payload 写入 `flow_version=4`，保存 `faction_roster`、`faction_audit`、`character_roster`、`outline_flow`、`selected`（含 `faction_ids`）、`chats/summaries.faction` 等；旧 `flow_version=3` 草稿续接时拆分势力/角色并映射到新阶段（旧阶段 2 势力需重新检查），创建作品时写入项目 `setting`/`protagonist_goal` 与 `stage_constructs.world/faction/character/plot`。
- 新增栏目要同时改三处：`topNavSections`、`activeSection()`、`renderSectionMenu()`；菜单渲染挂在 `renderJobSummary()` 里，因此 `render()` 一定会刷新它。
- **顶栏吸顶**：`header.rail{position:sticky;top:0}` + 白色不透明背景，内容滚动时从其下方穿过；桌面 900px 以下 header 改为 static。
- **页面锁一屏** `.shell` 保持 `height:100dvh; overflow:hidden`，主要滚动发生在 `.workspace` 内部；滚动条通过 `qidian.css` 全局隐藏。项目导航与作品书架必须放在 `.workspace` 内，不要再放回顶部 header 或 `.shell` 外。

### 11.3 `workbench.js` 的组织方式（改前端必读）

- 全局 `const state = initialState()` + 少量模块级变量；**所有视图从 state 同步读**。
- 全量重绘：`render()` 包装 `renderView()`，按 `state.screen`（12 种）与 `state.tab` 分派到 `xxxView()`，`view.replaceChildren(...)` 整体替换 `#view`。DOM 引用不保留；但同一「项目+tab」内重绘会保留 `#workspace` 和 `.chapter-list` 的滚动位置（异步加载期间把目标位置挂起，内容高度恢复后再落位），切换项目/页面时重置到顶部。项目页按一屏处理，`#workspace` 在 1528×694 下不应溢出（项目页 `scrollbar-gutter:auto`），内容超出时用分页而不是隐藏滚动条：作品概览分 3 页（概览 / 参数与偏好 / 创作路线）；全书体检每页 2 条结论；AI 消痕每页 2 章；伏笔档案内分「伏笔档案 / 设定与事实词典」页签（分别 5 / 3 条一页）；杂记 5 条一页；角色档案 3 位一页；正文页左栏 3 章一页、正文约 270 字一页。`notify` 默认 3 秒 toast，`#activity` 为固定浮层，状态条不再挤压页面或触发跳顶。
- **clean URL 路由**：`parseAppRoute()` / `routePathForState()` / `applyAppRoute()` 支持 `/library`、`/project/{id}/{tab}`（tab 取 `projectRouteTabs`：`overview/characters/workshop/chapters/outline/health/bookconsistency/humanize/foreshadows/misc/consistency`，缺省 `overview`）、`/tasks`、`/tasks/progress/{jobId}`、`/approvals`、`/trash`、`/new-novel`、`/templates/{characters|plots|worlds|factions}`、`/files/{compose|history|setting}`；`syncBrowserRoute()` 在 `render()` 后同步地址栏，`popstate` 重新应用路由，刷新/前进/后退可恢复页面；未知路径回退项目书架。
- 竞态守卫：`key(name)` / `current(name, token)`，异步回包前检查 token 是否过期。
- 加一个新页面要同步改：`initialState()`、`renderView()` 分派、`activate()`/加载函数、顶部导航与子菜单（见 §11.2）、`projectPages` 导航；页面级功能还必须绑定 clean URL 路由（`parseAppRoute()`/`routePathForState()`/`applyAppRoute()`，见 §11.2）——漏一处就是空白页或死入口。创作工作台现在同时是「新书入口」和项目内主页面：顶部栏/书架的空按钮叫「创作工作台」，项目导航里 `workshop` 替换了原来的「章节大纲」入口；大纲页仍可通过工作台的「返回大纲」访问。
- 新建小说入口进入 `new-novel` 页（`openNewNovelWorkbench()`）：四阶段三栏固定高度、面板内部滚动，无页面级滚动条；左侧阶段进度（阶段名可点击跳转）、中间当前阶段工作区、右侧已完成阶段卡片（点击弹窗查看详情），阶段依次为作品基础（名称/受众/题材/文风/标签/视角/字数/分卷比例/改编强度/补充要求）、关键势力构造（世界观模板多选：最多 3 个，第一个为主世界观，其余为辅助融合参考；辅助世界观的借鉴维度已移到世界观模板选择弹窗内，勾选后在弹窗右侧详情下方按地理结构/势力生态/社会风俗/历史传说/冲突母题/力量代价直接选择，阶段 2 不再显示融合面板；势力模板多选+左对话/右势力卡片与势力体系检查报告，自动检查并支持编辑相关势力/重新检查）、关键角色构造（角色模板多选+左对话/右角色卡片与设为主角；只允许主角候选模板产生的角色设为主角，其余标记非主角模板）、大纲构造（完整剧情模板多选+大纲策略/补充要求+左对话/右完整大纲流程图与大纲结构原创性审查）。阶段切换、发送对话、生成构造、模板选择变化、势力编辑后自动保存草稿到 `app_novel_creation_draft`（`flow_version=4`，含 `draft.adaptation_mode`/`world_borrow`/`faction_roster`/`faction_audit`/`character_roster`/`outline_flow`/`outline_audit`/`chats.faction` 等）；书架与页头「草稿箱」可续接旧草稿。阶段 2 选完世界观/势力模板后自动生成关键势力并自动检查，修改势力后重新检查并清空下游角色/大纲；阶段 3 选择至少 1 个主角候选模板后生成角色图鉴；阶段 4 生成完整大纲流程图后自动调用大纲结构原创性审查，`fix` 项未解决前页脚「创建并进入世界观向导」禁用，审查通过后由该按钮进入原子创建。阶段 2/3/4 顶部在已选模板同源数量 ≥2 时显示同源风险提示；阶段 4 大纲面板显示结构审查摘要/问题并提供「重新审查」，阶段详情弹窗也包含审查结果。阶段 2/3/4 右侧面板右上角提供「查看」按钮，点击打开 960px 宽弹窗展示该阶段完整内容：势力检查报告与全部势力字段、全部角色完整卡片、展开的全部卷/节点与角色走向；弹窗内容区内滚动，隐藏编辑/设主角按钮。左侧已完成阶段卡片和聊天头部「查看详情」打开同一完整内容弹窗。
- 剧情模板分类与预计字数：`plot_scope`（整书主线/卷级主线/阶段篇章/支线副本）、`plot_functions`（剧情作用多选）、`applicable_stages`（开局/前期/中期/后期/通用/卷级）、`conflict_scale`（个人/组织/体制/世界/规则）用于分类；`expected_words_min`/`expected_words_max` 以正文字数为单位估算完成该剧情核心弧线所需字数，`expected_words_basis` 记录估算依据；库页面按范围/作用/阶段/字数筛选，并显示预计正文字数。旧模板预计字数为 0，重新分析后写入。
- 剧情模板布局分析字段：`conflict_construction`（冲突构造）记录核心冲突、升级链、阶段阻力/代价、反转与终局；`foreshadowing`（页面标题改为「伏笔构造」）记录埋设、强化/误导、揭示回收与作用；`faction_analysis`（出场势力 JSON）逐项记录势力名/立场/目标/剧情作用/使用建议；`cast_analysis`（出场人数 JSON）记录人数概况及主角/核心角色/配角/背景群像分组作用；`usage_advice`（剧情使用建议）记录适用阶段、可借功能位、组合方式与改写提醒。以上字段随 `creation_template_prompt` 注入 AI 上下文，并随剧情模板快照进入新建小说阶段 4；旧模板字段为空，重新分析后写入。
- 剧情模板分析字段：剧情模板的 `foreshadowing`（伏笔揭示）记录伏笔埋设、揭示方式与对局势/前文理解的影响；`connections`（剧情关联/承上启下）记录模板承接的前情、过渡/转折节点、向下一阶段/续作的钩子；两者随 `creation_template_prompt` 注入大纲/章节规划，并随剧情模板快照进入新建小说阶段 4 的骨架与分卷大纲提示词；剧情模板卡片、详情与新建小说模板详情展示这两个分析区。旧模板字段为空，重新分析后会写入。
- 阶段 2/3 自动选取模板：选择/切换世界观后，系统按模板来源系列、同源关键词、题材与世界观名称匹配自动选取最多 4 个势力模板；进入关键角色构造时，按世界观来源、已选势力名称、题材与主角候选标记自动选取最多 6 个角色模板。自动选取只在当前选择为空或世界观切换时发生，用户可在模板弹窗中调整；阶段 2/3 顶部同时提供「自动选取势力」「自动选取角色」按钮。自动选取结果会随草稿保存，世界观或势力变化后自动重新计算。
- 阶段 4 剧情骨架：阶段 4 拆成「剧情骨架 / 分卷大纲」两个页签；`plot_skeleton` 存在草稿 payload 中（`phases` 固定为前期/中期/后期 + `ending`），每个节点含 `size`（小/大）、`title`、`summary`、`goal`、`obstacle`、`cost`、`relationship_change`、`foreshadowing`、`characters`、`factions`。`/novel-assistant/plot-skeleton` 生成、`/plot-skeleton/audit` 审查并按阶段写入 `phase_verdicts`、`/plot-skeleton/rework` 只返工指定阶段；剧情模板支持多选，生成时必须综合全部已选完整剧情模板，不能只使用其中一个；阶段审查存在 `fix` 时不能进入分卷大纲；三阶段全部通过后 `/outline-flow` 接收 `plot_skeleton` 作为硬约束；旧草稿没有骨架时继续兼容旧大纲流程。
- 作品基础的小说题材与文风：改为点击字段按钮打开选项弹窗（复用 `tag-picker-dialog`），弹窗内分组标签自动换行展示全部题材（不横向裁切），支持输入自定义值、单选确认后回填 `newNovelDraft.genre/styles` 并自动保存；题材为 16 组 117 个可选项（玄幻/奇幻/武侠/仙侠/都市/历史/军事/科幻/悬疑/灵异/游戏/末世/言情/轻小说/抽象/其他），文风为 3 组 34 个可选项（叙事质感/情绪气质/节奏与题材感）；保留旧草稿中不在列表里的自定义值。默认仍为东方玄幻/平实自然，选择后写入 `newNovelDraft.genre/styles`。
- 新建小说草稿箱：每条草稿有选择框，顶部提供「全选当前」「已选 N 个」和「批量删除」；单条/批量删除后先清除删除态再刷新列表，修复删除一份后所有删除按钮持续置灰的问题（删除按钮只在当前删除或加载中禁用）。批量删除按每批 6 条调用 DELETE，失败计数提示，刷新后清理已选集合。实现见 `frontend/workbench.js` 的 `openNovelDraftBox` 与 `frontend/workbench.css`。
- 分页与批量清理：新建小说草稿箱和回收站都使用 `localPaging`，草稿箱每页 6 条、回收站每页 4 条；草稿箱 `page`、回收站 `state.trashPage` 分别保存页码，`全选当前`只勾选当前页，已选集合跨页保留。回收站每条新增选择框，工具栏提供「全选当前 / 已选 N 个 / 批量删除 / 全部删除」；批量删除按每批 6 条调用 `DELETE /projects/{id}/purge`，全部删除遍历当前回收站全部项目，失败计数提示，刷新后清理已选集合。草稿箱分页页脚使用 `.novel-draft-pager`，回收站页脚直接使用 `localPaging`。
- 模板选择弹窗（世界观/角色/完整剧情/势力）：左侧为搜索框 + 单行类别下拉筛选 + 可滚动模板列表，右侧为可滚动详情；世界观模板弹窗在右侧详情下方增加「世界融合」区域（主世界观说明 + 辅助世界观六维复选框），列表保持独立滚动，不挤占左侧模板浏览高度；弹窗宽 min(1180px, calc(100% - 24px))、高 calc(100dvh - 24px)，页脚只保留右对齐的「保存选择」，不再让多行类别标签挤占列表高度。移动端筛选换行、底部按钮全宽。实现见 `frontend/workbench.js` 的 `openNewNovelTemplatePicker` 与 `frontend/qidian.css`。
- 剧情模板库只保留完整剧情：分析只输出 1 个完整剧情模板、列表过滤非完整剧情、保存接口拒绝其他类型，页面移除类型筛选与类型统计。角色/剧情/世界观/势力模板库头部都有「批量删除」：弹窗检索、全选当前、勾选后只删除当前账号可删除模板；逐条调用现有 DELETE，失败计数返回。角色/剧情模板库的分析改为后台任务：角色点「分析人物构造」调用 `POST /character-templates/analyze/tasks`，剧情点「分析剧情结构」调用 `POST /plot-templates/analyze/tasks`，提交后进入任务进度页；任务完成后自动保存到对应模板库（同名同来源更新）。任务中心新增「模板」分类。角色详情「扩展角色」的聊天追问仍即时调用 `/character-templates/chat`，右侧总结点「提交扩展」改用 `POST /character-templates/{id}/extend/tasks` 在后台重新分析并更新该模板。两个库头部的「批量分析」弹窗接受多行列表（每行一条、字段用 `｜` 分隔；角色：`角色名｜作品名｜题材`，剧情：`作品/剧情名｜关键剧情｜题材｜模板来源`，可留空），前端解析后调用对应的 `/analyze/batch/tasks`，后端父任务一次性并行发起全部子任务（不占账号 3 并发名额）、同一批最多同时执行 5 条（超出排队）、用 `asyncio.gather` 等待汇总，单条失败不影响其他条；这类批量父任务在任务进度页不显示模型思考流面板，直接展示子任务列表（每页 8 条，只有一页时不显示分页器）。角色/势力模板库都增加「作品」多选筛选（按 `source`）；角色/势力/剧情/世界观库都有批量分析弹窗，势力模板库右上角「批量分析」走 `/faction-templates/analyze/batch/tasks`，每行格式 `势力名｜作品名｜切入目标｜补充说明`（后三列可留空），父任务 `faction_template_batch` 并行拆子任务（同批最多 5 条）、子任务 `faction_template` 完成后自动保存到势力模板库；势力批量结果弹窗显示成功/失败条数、每条势力保存结果与成员，并提供「打开势力模板库」按钮。世界观模板库右上角「批量分析」走 `/world-templates/analyze/batch/tasks`，每行格式 `世界/作品名｜分析方式｜模板来源｜补充说明`（后三列可留空），父任务 `world_template_batch` 并行拆子任务（同批最多 5 条）、子任务 `world_template_analyze` 完成后自动保存到世界观模板库；批量结果弹窗显示成功/失败条数、每条世界观保存结果，并提供「打开世界观模板库」按钮。角色/剧情/势力/世界观模板库的搜索框与筛选/类型按钮改为同一行，面板用 flex 占满工作区剩余高度；卡片网格不再被固定高度裁切，窗口较矮时只在卡片网格内部滚动且隐藏滚动条，分页器固定在卡片区下方且不覆盖卡片；角色模板卡片展示势力/散人标签，列表所有卡片完整可见；角色档案新增「势力」栏（可多个，无势力显示并落库为「散人」标签），势力档案新增「成员档案」，成员与势力胶囊可互相点击跳转；角色/势力/剧情/世界观四类模板详情统一为同一详情壳（返回/操作栏 + 紧凑 hero + 双栏卡片网格），角色详情补齐功能定位、标签与「技能档案」（`skills` 为空时不渲染该卡片），势力/剧情/世界观详情补齐元信息卡与全部已有字段；详情页用 flex 占满工作区剩余高度，页面/工作区不滚动（内容过长时仅详情内部滚动且隐藏滚动条），顶部提示条出现时自动压缩详情高度；模板保存/删除反馈改为 3 秒 toast，不再作为常驻提示条挤压页面；角色模板保存/扩展后后台按同作品自动同步（角色势力→势力成员、势力 AI 成员→角色势力）；角色势力在同作品没有对应势力模板时自动发起 `faction_template` 任务补建，新建/保存势力时自动取同作品角色模板按势力栏填入成员。
- 角色模板库分类改为两层：`role_position`（主角/核心角色/配角/背景群像）+ `role_functions`（男主/女主/红颜·道侣/反派·对手/导师·引路人/亲人·羁绊/盟友·战友/组织·阵营核心/特殊存在/其他，多选）+ `lead_candidate`（可作主角候选）；列表卡片与详情显示角色定位、功能标签、主角候选标记，支持按角色定位/功能标签多选筛选；详情新增「编辑分类」弹窗（`PATCH /character-templates/{id}`），保存后刷新列表与详情。旧 `category` 字段保留并反向兼容映射，不再作为界面主分类。
- 大纲页只展示与编辑已有大纲，不再提供「规划第一卷/规划下一卷」「生成新一卷大纲」入口；大纲生成统一由创作工作台发起：无大纲项目在工作台的种子/势力/角色/剧情分配阶段生成全部卷或单卷大纲，已有大纲项目进入「续接上一卷」并可通过「采用此方向生成下一卷大纲」提交。旧任务式规划（方向/骨架/需求单/简报）的入口已移除，历史任务仍可按结果继续；相关后端接口和 `outlinePlanDialog()` 等旧前端函数保留但不再是新建大纲的入口。大纲页按前端约束固定一屏：`.outline-layout` 下左栏分卷目录与右栏 `.chapter-main-body` 各自内部滚动并隐藏滚动条，阶段头不吸顶、不覆盖正文。任务进度页对所有任务统一为左侧「任务流程/当前任务/下一任务」+ 右侧展示「模型思考内容（可收起）/子任务」，最终生成结果放在固定高度、内部滚动的弹窗里，通过左侧「最终结果」按钮打开，`TASK_FLOWS` 按任务类型给流程，未知类型用默认四步，非规划任务结果底部提供「下载结果」；子任务列表分页显示，每页 8 条（上一页/下一页，只有一页时不显示分页器；批量父任务页隐藏模型思考流面板）；子任务行与总进度行不显示进度条和「查看」按钮，移除右上角「0 个进行中 · 共 N 个阶段」提示，点击整行打开任务详情，状态用文字颜色区分（完成绿/失败红/进行中蓝），任务进度页隐藏页面滚动条，左侧任务面板可「收起/展开」当前与下一任务（`#task-flow-detail[hidden]` 显式 `display:none`），并通过「最终结果」按钮打开结果弹窗（批量结果列表每页 5 条）；任务进度页固定一屏，工作区不滚动，左侧任务面板与右侧内容区各自内部滚动且滚动条隐藏（侧栏滚动条也隐藏）；进度页卡片做过紧凑压缩（页头/任务流程卡片/子任务行高度与字号缩小，子任务标题与状态行内并排），批量分析页隐藏思考区后 8 条子任务可在 1536×730 视口内一屏完整显示，无需鼠标滚轮；标题显示为「《书名》：任务名」且字号缩小，状态并入「生成进度」后；结果页操作按钮固定在一行顶部，方向候选用紧凑标签切换（超长标题省略、可横向滚动），内容区可独立滚动且不横向溢出；需求单任务完成后在结果区直接内嵌可编辑表单（角色槽位/势力需求/生成选项分页），不再打开弹窗；简报弹窗可勾选回收伏笔、填写新埋伏笔（标题｜简介）、调整预生成角色出场阶段和"自动生成角色阶段档案"；需求单弹窗可勾选"先生成角色"（默认开），会在大纲生成前按确认后的清单预生成势力与配角，大纲保存后自动接入本卷戏份。
- 分卷面板在 `plan_brief` 有角色/势力需求时显示「按简报补全角色与势力」：先后运行 `cast_factions`、`cast_characters` 两个任务并轮询等待，完成后刷新本卷戏份（`completeVolumeCast`）。大纲任务结果会用「规划简报对照」面板列出阶段覆盖、未出现的必含事件、禁止内容与角色接入情况（`brief_check`）；该结果同时合并回分卷 `plan_brief`，之后在分卷详情里也能看到。
- 正文创作是**主从两栏**：`chapterView()` 输出 `.chapter-layout`；左栏 `.chapter-side` 是章节列表（`chapterPageSize=3`/页，`position:sticky`，底部固定分页器 `第 N / M 页` + 跳转输入，条目不显示字数）；右栏 `.chapter-main` 的**标题→按钮整块吸顶**（`top:66px`），正文在 `.chapter-main-body` 里按约 270 字分页显示（`splitChapterPages`，页面右上角可翻页；编辑、重写、审读等操作仍针对整章 `content`）；「批量生成正文」是整本书的操作，放在顶部工具条的 `#topline-action` 槽位（仅正文创作页显示），不再挤进单章操作行；弹窗里的章节勾选是**行列表格**（5 列 × 4 行 = 每页 20 个，带分页与「本页全选/清空已选」，选中态跨页保留），提交时按 `selection` 而不是表单字段收集 chapter_ids；窄屏（≤900px）取消吸顶并堆叠单列。
- 伏笔档案页下方新增「设定与事实词典」面板（`factsView()`）：列出 `novel_fact` 条目、首现章与状态，可删除；进入该页时 `loadFacts()` 拉取。
- 顶部导航为「项目书架 / 角色模板库 / 剧情模板 / 世界观模板 / 势力模板 / 任务中心 / 审批中心」；`/files/{compose|history|setting}` 路由仍可用。小说拆解与写作技法模块已整体移除。
- 势力分类展示与编辑：势力模板卡片/详情/创建总结、角色档案的势力树与「新建势力」表单、创作工作台的势力草稿卡片/候选/编辑表单、新建小说阶段 2 的关键势力卡片都会显示或选择 `alignment`（绝对正义/结果正义/中立/利己之恶/绝对邪恶）与 `behavior`（守序/务实/混乱，可留空）；旧数据或未设置时显示「未标注」。
- 导入的书籍在书架卡片与作品头部显示「导入」标识（`novel_project.imported_from`），**只开放阅读**：`importedBook()` 让 `mutationButton` 全部返回 null，旧一致性页签隐藏；后端 `api/import_guard.py` 在任务启动、CRUD 写入、保存正文三处统一拒绝（409，自动一致性任务同样被拒绝），拆解任务 `kind="analysis"` 放行，移入回收站/导出仍可用。
- 章节规划弹窗的「本次规划章数」留空按分卷字数预算，填写则按指定章数逐章规划（自建作品的续写 N 章用它）；导入作品被上面的限制拦住，不走这条路径。
- **AI 消痕是独立页签**（`projectPages` 的 `humanize`）：进入即调 `GET /writing/projects/{id}/ai-tells` 整本扫描（确定性、不调模型），按每千字密度降序列出章节；**默认只显示「痕迹条数 > 3」的章节**（阈值可改、记在本机 `localStorage`，取消勾选可看全部），可勾选后「批量消痕（≤20 章）」或单章「消痕」；批量走 `POST /writing/projects/{id}/humanize/tasks`（kind=`humanize_batch`）：和批量正文一样**每章一个 `humanize` 子任务**（任务中心各占一行、父任务页显示逐章进度），串行执行、单章失败只跳过该章，回执给每章改前/改后处数与改动条数。导入作品不显示该页签。\r\n- **全书体检是独立页签**（`projectPages` 的 `health`）：顶部工具条的「全书体检」只负责切页，不再把报告嵌在正文页。页面里可按级别/检查项/章节区间/关键词筛选，检查项胶囊本身就是筛选按钮；每条结论可「AI 修复」（`POST /writing/projects/{id}/health/fixes/tasks`，按章把结论交给 `HEALTH_FIX` 角色改写，回执notes 写改了哪里）、跳转到对应章节（`chapter_id` 由 `build_health_report` 补在 findings 上，前提是 `load_health_chapters` 选中了 `id`）、或「标记已处理」（存本机 `localStorage`，不动作品数据）；批量勾选后也能一次提交 AI 修复；「保存快照并对比 / 导出 Markdown / 导出 JSON / 重新体检 / 刷新历史」都在这一页。
- 正文创作顶部工具条依次是「全书体检」「拆解所选章节」「生成/文风基准」「批量生成正文」；章节操作行有「减弱 AI 痕迹」（`humanizeDialog()`：先调 `GET /chapters/{id}/ai-tells` 显示当前处数，再按力度提交 `.../humanize/tasks`，回执展示前后对比与逐条改动）；体检已是独立页签（`healthPage()`），正文页工具条的「全书体检」只负责切页arkdown / 导出 JSON / 刷新历史」，历史快照列表内嵌展示。
- 章节右栏顶部用「章节规划 / 事后摘要」两个按钮展示，点击后在只读弹窗中查看全文；不再在正文上方展开折叠块。操作行有「生成事后摘要」按钮（`POST /writing/chapters/{id}/summary/tasks`），完成后自动刷新章节列表；审读结果里先列机器检查（`check.level === 'fix'` 显示"必须处理"）。
- 正文标题区会显示「大纲：第 N 卷」标签（`chapterVolume()` 经 `state.volumeIndex` 反查），点击调 `openOutlineVolume()` 跳到该卷大纲；分卷索引由 `ensureVolumeIndex()` 懒加载，进入正文页时自动补齐。
- 一致性核对不再有手动选章页签入口。单章生成后先做自校验和单章实体发现；完整一致性在批量结束、章节变更累计到阈值或手动触发时自动发起，并优先做增量重查；在任务中心查看报告，任务结果里的「打开小说查看结果」进入全书体检，体检会合并最近一次一致性核对结论。全书体检提供「全书一致性核对」按钮并显示书级覆盖（当前/待复核章数）；作品概览提供「标记完本」并通过书级门禁；“全书一致性”项目页提供覆盖矩阵、问题生命周期、正典断言、手工补记/废弃与完结约束操作。`consistencyView()` / `consistencyDialog()` 及 `/consistency` 路由作为旧代码/兼容接口保留，但当前界面没有入口。版本串 `new-novel-view-20261220`。
- 章节大纲**复用同一套两栏类**（`.chapter-layout/.chapter-side/.chapter-list/.chapter-main`）：左栏分卷目录（卷号/标题/字数区间，`loadVolume()` 点选），右栏 `outlineVolumePane()` 的吸顶头是「第 N 卷 · 标题 + 字数区间/节点数/角色数 + 生成本卷配角、角色阶段档案、规划章节」，正文区依次是分卷摘要与规划、剧情节点、本卷角色阶段档案、大纲总览；`loadOutline()` 会自动选中 `preferredVolume` 或第一卷，卷内动作不再走弹窗；标题区的「章节规划：第 X–Y 章」由该卷已生成章节的章号范围**推导**（旧数据同样适用，不需要新增列或回填）。
- `$('id').onclick = ...` 在模块加载时绑定，id 改名会静默失效（`$()` 返回 null 时后续赋值会抛错，整页起不来）。

### 11.4 接口约定

- 所有请求走 `api(path, {filters, method, body})`，拼 `${API_BASE_URL}${path}` + `URLSearchParams`，`cache:'no-store'`。
- 错误统一取响应 `detail`（数组则拼 `.msg`）抛 `Error`（带 `status`），调用方 `notify(msg, 'error')`。
- 后台任务：`openAction({taskPath})` → 表单提交 `post(taskPath)` → `recordJob(job)` → 任务中心。任务列表登录后每 4 秒轮询一次。
- 进度：`GET /generation-jobs/{id}/events` 的 SSE，`Accept: text/event-stream`，`AbortController` 可取消；子任务进度仍是 1.2 s / 800 ms 轮询。
- 静态文件由服务端强制 `Cache-Control: no-cache`（含 304），所以 `?v=` 只是辅助，真正保证新鲜的是响应头。

### 11.5 组件复用

- **唯一**通用表单弹窗 `openAction({title, description, fields, submit, taskPath|send, success, after, wide, leftHeader})`，字段描述符 `{name, label, type, value, choices, required, maxlength}` 自动生成控件；只读弹窗传空 `send`。
- DOM 一律用 `element(tag, props, ...children)` 构造，配 `button/panel/empty/details/actions/stack/pill/muted` 语义助手。
- 弹窗关闭保护：`state.busy` 时拒绝关闭；固定头部 `.dialog-head{position:sticky}`。
- 批量勾选现有任务 `taskSelection`、审批 `approvalSelection`；原一致性手动选章 `consistencySelection` 仅在遗留 `consistencyView()` 中保留，当前无入口；危险操作统一 `window.confirm`。
- 分页三套并存：任务中心客户端分页、伏笔/杂记服务端分页、公共书架 offset 分页。
- 任务中心筛选浮层统一由 `taskFilterDropdown(name, label, summary, options, footer)` 生成：触发器显示当前摘要（如「全部任务（7）」），浮层内是复选框（种类/状态，带计数与全选/清空）或单选预设（日期）；`state.openTaskFilter` 记住展开项，点浮层外或按 Esc 收起（document 级监听，见 `frontend/workbench.js`）。任一项变化都会 `render()` 并重新 `loadJobs()`。

---

## 12. 周边功能

| 功能 | 接口 | 要点 |
|---|---|---|
| 文件选题 | `POST /document-topics/analyze/tasks` | 上传 TXT/MD/DOCX（≤5 个，单个 10 MB，合计约 6 万字）或粘贴（≤25000 字）；产出 3–5 个可写方案；推荐卡「用此题材新建小说」会打开**世界观构造**并把方案拆解进模板：书名→标题、一句话梗概→核心概念、金手指/话题点→最特殊之处、类型/基调/时代背景→同名字段、力量体系→超凡力量、篇幅→预期字数；其余空字段由 AI 拆解任务补全（`/novel-assistant/world-template/parse/tasks`），只填空、不覆盖已填 |
| 设定补全 | `POST /document-topics/expand/tasks` | 把输入当既定设定补全世界观，不重写核心概念 |
| 热点选题 | `GET /trends`、`/trends/sources`、`/trends/search`、`POST /trends/analyze*` | 后端接口完整（榜单抓取、站内搜作品、过滤政治内容、分析产 3–5 个方案，`kind=trends`）。⚠️ **当前前端没有入口**：热度面板已随"文件选题"改版移除，`trendRow`/`loadTrendSources`/`startTrendAnalysis`/`searchManualTrends` 都只有定义、无调用点，见 §16 |
| 伏笔档案 | `/writing/projects/{id}/foreshadows` | 分类（身份/秘宝/事件/关系/能力/世界/预言/人情债/地点），记录预埋与消费章节；只在大纲/章节规划落表，核对不再自动新增 |
| 杂记 | `/writing/projects/{id}/misc-notes` | 关键事件、物品、灵兽、路人、功法、地点；一致性核对会自动整理更新 |
| 导出 | `GET/POST /projects/{id}/export` | ZIP，一章一文件（`第00001章_标题.txt`），可全量或按 `chapter_ids` 导出；TXT 带 BOM；不调模型 |
| 公共书库 | `GET /public/projects...` | 免登录只读；取消发布/入回收站立即撤权 |
| 回收站 | `/projects/trash`、`/restore`、`/purge` | 软删保留 7 天；移入时清理该项目的任务并取消在跑生成 |
| 审批中心 | `GET /approvals`、`POST /approvals/consistency/{id}/status` | 按书籍汇总待审：新角色/势力、一致性修复意见；支持批量，部分失败会汇总提示 |

---

## 13. 配置

| 项 | 位置 | 说明 |
|---|---|---|
| 应用配置 | `.env` → `core/config.py` | HOST/PORT、DB_*、日志、CORS、`AUTH_REGISTRATION_ENABLED`、`AUTH_SESSION_HOURS`（默认 720 h） |
| 模型清单 | `core/model_config.py`（**只此一处**） | 16 档：DeepSeek Flash/Pro、GPT 6 Luna/Sol、6.1 Sol、6 Astra、Gemini 4 Carbon/hydrogen/neon（Loonlink）、Claude Sonnet 5-5/Sonnet 5/Haiku 5-5（Loonlink）、Grok 4.7/4.6（Loonlink）、Qwen 3.8 Flash、GLM 5.4；其中支持思考的 7 档带 `thinking=true`，`main_model` 必须恰好 1 个 |
| 模型密钥/地址 | `.env` | `GPT_API_KEY`（兼容旧 `API_KEY`）/`GPT_BASE_URL`、`DEEPSEEK_*`、`QWEN_*`、`LOONLINK_*`；旧 `GEMINI_*` 不再用于模型清单 |
| 榜单来源 | `.env` `TREND_NOVEL_SOURCE_URLS`（`网站名\|URL` 逗号分隔）+ `TREND_CACHE_MINUTES`（30）、`TREND_TIMEOUT`（8） | 仅热点选题使用 |
| MCP 自调用 | `AITXT_API_BASE_URL`、`AITXT_AUTH_TOKEN` | 默认由 `main.py` 按端口生成；MCP 超时 300 s |
| 请求限额 | `MAX_TOKENS`(4096)、`REQUEST_TIMEOUT`(120) | 注意 `MAX_TOKENS` 当前未用于生成请求 |

`.env.example` 在 `deployment/.env.example`；仓库根的 `.env.bak` **已被 git 跟踪**（见 §16）。

**接入/改名模型提供方三步**（少任一步都会「配了却看不到」）：`core/config.py` 加或保留 `XXX_API_KEY`/`XXX_BASE_URL` 字段 → `core/model_config.py` 写/改 `set_xxx_model()` → 在 `get_model()` 里同步 `**self.set_xxx_model()` 合并；改名时如果 `get_model()` 还引用旧方法名，`/api/v1/models` 会 500 且前端模型下拉被隐藏。`/api/v1/models` 只返回密钥、地址、模型名都非空的档位。

**模型调用 401 的排查**：`invalid_api_key` 是上游拒绝凭据，不是代码问题（`Authorization: Bearer <key>` 与 `/compatible-mode/v1/chat/completions` 由 `ModelProfile.connection()` 生成）。先确认 key 与端点同账号/同业务空间（阿里云专属部署 `*.maas.aliyuncs.com` 的 key 不能用于公有 `dashscope.aliyuncs.com`，反之亦然），再确认 `model_name` 与网关一致；用 httpx/curl 直连同一 URL 可复现。

---

## 14. 测试

### 14.1 布局

- `tests/` 87 个 `test_*.py`，`pytest tests --collect-only` 当前收集 917 例；按域分组：账号/偏好/权限（accounts、account_default_model、account_preferences、project_trash、public_library、import_guard）、任务（background_jobs、generation_job_persistence、generation_stream、llm_streaming、batch_draft_isolation、job_list_filters）、生成（writing_generation、plain_body_generation、chapter_*、chapter_word_range、chapter_plan_stepwise、world_*、character_*、outline_single_volume、rewriting、txt_import、style_baseline、thinking_switch）、一致性（consistency_generation、consistency_issues、consistency_outline_match、consistency_payoff、consistency_repair_stale、consistency_scope_budget、canon_ledger、story_notes、setting_expansion）、模板与工作台（faction_alignment、character/plot/world/faction_templates、template_links、creation_plans、new_novel_flow、new_novel_split）、选题（document_topics、trends*、novel_preview）、技能（prose/opening/webnovel/outline）、大纲规划（outline_plan、outline_plan_api、outline_volume_budget、volume_budget）、体检与修复（novel_health、health_consistency_bridge、health_fix、health_snapshots、ai_tells、humanize、chapter_health、chapter_shape、chapter_self_check、chapter_summary、fact_conflicts、novel_facts）、数据与运维（project_stats、novel_export、model_profiles、logging、linux_installer）。
- 根目录 `test_writing_workflow.py` **不是**遗留脚本：提供 `create_test_db()`（把 `db/schema.sql` 的 MySQL DDL 正则翻译成 sqlite）和 `outline` 夹具，被 29 个测试文件 import；裸跑 `pytest` 会连它和 `test_deployment.py` 一起收集（共 926 例）。
- `tests/scripts/` 被 `.gitignore` 忽略，`test_ssh_shell.py` 本机存在但没入库。
- **测试生成账号约定**：端到端、全流程、批量生成测试统一使用已有账号名为 `admin` 的账号及其自己的项目，不再注册临时普通账号；`is_admin` 权限是否启用由环境决定。若启用管理员权限，它也只能只读查看其他账号的小说，不能用 admin 修改他人作品来跑生成。admin 密码不写入仓库/脚本/日志，由用户提供或复用已授权会话。

### 14.2 隔离手法（写新测试照抄）

- 内存 sqlite + `app.dependency_overrides[get_database]` 换 engine。
- `monkeypatch.setattr(agents, "generate", fake)` 造假模型；`httpx.MockTransport` 注入 OpenAI 客户端。
- MCP 用内存会话（`create_connected_server_and_client_session` + `ASGITransport`），不真的起子进程。
- 任务存储替换成新的 `JobStore()`，避免污染全局。
- 断言的是"校验与落库行为"，不是模型文风。

### 14.3 当前状态（重要：别把"跑不过"当成自己改坏了）

- **收集阶段干净**：`pytest tests` 收集 917 例、0 错误。2026-12-03 之前有 3 个文件导入即失败（引用早已删除的 `agent.skill`、`api.novel_chapter_api`、`api.novel_story_memory_api`、`db.sql`），已作为废弃用例删除。
- **但整套仍不是全绿**，分三类（均为存量问题，与近期改动无关）：
  1. **沙箱/环境型**：`tests/test_logging.py` 9 例在受限沙箱里因 `tmp_path` 不可写而 `PermissionError`；`.pytest_cache` 也可能无写权限（仅告警）。在普通 shell、可写临时目录下不出现。
  2. **挂起型**：`tests/test_llm_streaming.py::test_crewai_native_provider_consumes_sse` 会一直阻塞；含 MCP stdio 会话的批次（`writing_stream_api`、`consistency_generation` 等）常超时。根因未确认，疑似子进程/原生 provider 在本机环境下不返回。
  3. **代码漂移型（真需要修）**：`tests/test_character_generation.py` 大量用例仍按旧策略断言（例如核心批次 1 位主角 + 3 位重要角色、不校验性别）；在 HEAD 上就是 32 failed / 6 passed，改角色策略后为 25 failed / 13 passed——失败是存量断言过期，不是新回归。`tests/test_accounts.py` 的两个 MCP 世界观用例已随 P0 拆分修正：`_generate_with_crewai` 猴补签名改为 `(values, profile=None)` 并改用 `WorldBlueprint`（2026-12-20 复跑该文件为 33 passed / 1 failed，失败为 `test_writing_rejects_foreign_ids_before_model_or_mcp_work`，见 §16 #14）。`tests/test_outline_single_volume.py` 的 3 个章节规划用例（`test_chapter_plan_*`）在 P0 基线上就返回 502（后台任务 AttributeError，日志只记录异常类型），与大纲规划改造无关，待单独排查。
   - `tests/test_trends.py` 有 13 例仍在测已移除的百度热搜解析（`parse_baidu`/`fetch_baidu`/`parse_search_results`/`brief_queries`）；`tests/test_html_gateway.py` 断言错误信息含 `PROXY_URL`，而实际文案已改为"模型服务返回了网页或非接口内容"；`tests/test_model_profiles.py` 6 例的期望受 `.env` 实际配置影响；`tests/test_accounts.py::test_migration_upgrades_tables_that_do_not_yet_have_account_columns` 已修：`migrate_accounts` 只对账号表执行 `create_all`，不再因共用 metadata 缺 `novel_outline` 占位表而报 `NoReferencedTableError`。
- 跑单文件最稳：`.\.venv\Scripts\python.exe -m pytest tests\test_accounts.py -q`；跑全量前先排除第 2 类，否则会一直卡住。
- 2026-12-10 删除小说拆解/写作技法模块时，同步删除 `test_novel_analysis.py`、`test_auto_techniques.py`、`test_technique_feedback.py`、`test_technique_selection.py`、`test_range_analysis.py`（对应实现、接口、表均已删除，grep 确认无引用）；覆盖由模板/规划/写作主链路测试承接。
- 无 `pytest.ini`/`pyproject.toml`/`conftest.py`，也没有 CI 跑测试；唯一的 workflow 是手动触发的 Android 打包。

---

## 15. 部署与 Android

### 15.1 服务端（Linux）

- 目标环境：Ubuntu 24.04 / Python 3.12（支持 3.10–3.13，**不支持 3.14**）/ MySQL 8 / Nginx。
- 拓扑：后端只监听 `127.0.0.1:8000`，Nginx 80 反代；**单进程单 worker**，不用 supervisor。
- 安装：解压到 `/opt/aitxt` → `sudo bash deployment/install.sh`（必须 root 且当前目录为 `/opt/aitxt`；建 `aitxt` 系统用户、`/var/log/aitxt`、`/var/lib/aitxt`；`.env` 从 `deployment/.env.example` 复制并设 `root:aitxt 0640`；建 venv 装 `requirements-server.txt`；装 systemd unit **但不启动**）。
- 数据库：建 utf8mb4 库 + 专用账号 → 导入 `db/schema.sql` → 按需导入 `deployment/*.sql` 或跑 `python -m db.migrate_*`。
- 启动/检查：`systemctl enable --now aitxt`，`curl 127.0.0.1:8000/healthz`。Nginx 配置见 `deployment/nginx.conf`（`client_max_body_size 55m`、`proxy_buffering off`、读写超时 360 s——上传与长任务都依赖这几项）。
- 升级：停服 → 覆盖 `/opt` → 跑迁移 → 启服。**官方 README 没有回滚章节**，只能靠事先备份 `.env` 与数据库。
- 发布包：`tools/package_release.py` 白名单只含 `main.py`、`requirements-server.txt`、`api`、`agents`、`core`、`db`、`frontend`、`deployment`（根目录 test 脚本、`tests/`、`mobile/` 都不进服务端包）。

### 15.2 Android

- Capacitor 7.4.3，`appId com.aitxt.mojian`，`webDir=www`，minSdk 23 / target 35，Gradle 8.11.1。
- `mobile/www/` 是**构建产物**（由 `scripts/prepare-web.mjs` 从 `../frontend` 复制 9 个文件 + 生成 `runtime-config.js`），已被 gitignore，当前落后于 `frontend/`，打包前必须重新 sync。
- 服务端地址：构建时 `AITXT_PUBLIC_API_URL`，默认 `http://49.232.132.111/api/v1`；只允许该 IP 的 http，禁止环回，必须以 `/api/v1` 结尾。Android 清单只对 `49.232.132.111` 放行明文。
- 打包：`cd mobile; npm.cmd ci; npm.cmd run sync:android; cd android; .\gradlew.bat assembleDebug`，或根目录 `python tools/build_android.py --bootstrap`（自动下载 JDK21/SDK35/Gradle 到 `.build-tools`）。
- 产物：`mobile/android/app/build/outputs/apk/debug/app-debug.apk`，脚本再复制成 `dist/mojian-android-<version>-debug.apk` 并校验 APK 内前端与 `frontend/` 一致、不含 `.env`。
- **只有 debug 签名**，release 未配 `signingConfig`；CI `.github/workflows/android-apk.yml` 仅手动触发。

---

## 16. 已知问题与技术债

> 这一节由后续任务维护：解决一条就删一条，新发现就加一条，并写明证据与影响。

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| 1 | **测试套件非全绿**（细节见 §14.3）：13 例 `test_trends.py` 仍测已移除的百度热搜解析、`test_html_gateway.py` 断言过期文案 `PROXY_URL`、6 例 `test_model_profiles.py` 期望受 `.env` 影响；另有 `test_llm_streaming` 的原生 provider 用例挂起 | `tests/test_trends.py`；`tests/test_html_gateway.py:16`；`tests/test_llm_streaming.py` | 全量跑会卡住或大量标红，容易误判为新引入的回归 |
| 2 | `.env.bak` 已取消跟踪，但历史提交仍包含 DB/模型凭据 | `git log -- .env.bak`；`.env.bak` | 密钥仍可能被历史检出，需轮换密钥；彻底清除需重写历史 |
| 3 | 前端残留热点选题 UI（死代码）：`trendRow`/`loadTrendSources`/`startTrendAnalysis`/`searchManualTrends` 无任何调用点，`$('trend-analysis-button')` 对应元素也不存在（有 null 保护所以不报错） | `frontend/workbench.js`；`frontend/index.html` | `/trends` 接口虽已挂载，界面却调不到；容易误以为页面有热点榜单。要么重建入口，要么删除这段死代码 |
| 4 | `mobile/www/` 落后 `frontend/` | 目录修改时间；`.gitignore:120` | 直接打包 Android 会打出旧界面，需先 `sync:android` |
| 5 | 无回滚方案、release 未签名、无 CI 测试 | `deployment/README.md`；`mobile/android/app/build.gradle` | 发布风险靠人工 |
| 6 | **更新代码后不重启会踩的坑**：MCP 子进程每次按磁盘代码启动，API 进程是旧的时，`read_*` 工具会报「数据格式与工具定义不符」（典型场景：给 CRUD 模型加字段后只重启了一部分，或根本没重启） | `agents/mcp/server.py`；本次分卷新增 `planned_chapter_start/end` 即诱发过一次 | 表现为任务莫名失败、错误码 503；改表或改 schema 后**必须先加列再重启 API** |
| 7 | `api/novel_crud_api.py` 与 `api/novel_writing_api.py` 均为超大单文件（约 14 KB / 144 KB），前端 `workbench.js` 13180 行无拆分 | — | 改动易冲突、review 困难；新增功能优先放进新文件 |
| 8 | **新建小说阶段构造与创作工作台世界观种子向导仍有操作重复**：阶段构造现已写入 `app_creation_plan.stage_constructs`，会预填种子规则/总览并被世界观/势力/角色生成 prompt 读取；但创建后仍需逐张确认 9 张世界观种子卡片，其中时代/力量体系/禁区/禁忌/钩子等字段没有结构化映射，可能需要手填 | `frontend/workbench.js`（`openWorkshop` 预填与 `creationSeedSteps`）；`agents/writing_agents.py`（`CREATION_WORLD_SEED` 等） | 用户仍需在种子向导确认一轮；后续可考虑更完整映射，或把三阶段与种子向导合并 |
| 9 | **新建小说阶段确认同步调用失败时无自动重试**：线上复验时第 5 阶段一次 `stage-summary` 请求超过 4 分钟未返回，前端没有自动重试入口，需退出后从草稿续接再点一次确认；第二次请求正常返回 200 | `api/novel_assistant_api.py:160`/`:179`（`stage-chat`/`stage-summary` 直接调 `generate`，未接入后台任务的 `retry_operation`）；`frontend/workbench.js` 的 `sendNewNovelStageChat`/`confirmNewNovelStage` | 模型网关抖动时阶段构造可能失败或长时间等待；建议对同步阶段对话/总结加失败重试与「正在重试」提示 |
| 10 | **批量生成正文弹窗与提交反馈**：提交任务后页面不自动进入任务进度，失败/进度需手动去任务中心查看（弹窗表单区已在内部滚动并隐藏滚动条，底部操作条固定可见） | `frontend/workbench.js` 的 `batchDraftDialog`、`openAction` 的 `taskPath` 分支只 `recordJob` | 批量任务失败时用户不容易第一时间发现；操作条遮挡问题已修复 |
| 11 | **新建小说阶段 2/3/4 左对话区较窄**：拆成四阶段后左对话 + 右关键势力检查/角色图鉴/大纲流程图，聊天约四成宽，长回复需要内部滚动；检查报告、势力卡片与卷节点同样在右栏滚动 | `frontend/workbench.js` 的 `newNovelChatBlock` / `newNovelFactionBlock` / `newNovelRosterBlock` / `newNovelOutlineFlowBlock`；`frontend/qidian.css` 的 `.new-novel-flow-split` | 当前无裁切/可见滚动条，不阻断流程；后续可提供折叠右栏或放大流程图阅读 |
| 12 | **角色图鉴/大纲流程图同步生成较慢**：16 角色图鉴本地约 38—45 秒，16 角色 + 3 卷流程图约 63—78 秒；模型偶发超时 | `frontend/workbench.js` 的 `refreshNewNovelRoster` / `refreshNewNovelOutlineFlow`；`api/novel_assistant_api.py` 的 `character_roster` / `outline_flow` | 失败后保留旧图并显示错误，可点「重新生成」；后续可拆批生成或改为后台任务 |
| 12 | **续接大纲弹窗提交后无反馈**：大纲页旧生成入口已移除，但创作工作台「续接上一卷」点击「采用此方向生成下一卷大纲」仍调用 `outlineDialog()`；表单区已改为内部滚动、底部操作条固定可见；提交成功后 `openAction` 的 `taskPath` 分支只 `recordJob`，页面仍停留原处，无 toast、不自动进入任务进度，生成完成后需刷新/切页才看到新大纲 | `frontend/workbench.js`（`outlineDialog`、`openAction` 的 `taskPath` 分支）| 弹窗滚动/操作条遮挡问题已修复；提交后进入任务进度或至少 toast + 刷新大纲仍待补 |
| 13 | **角色/章节规划生成没有自动重试**：全流程实测中 `deepseek_flash` 的核心角色生成两次因模型输出未过校验失败（`arc_stage` 超过 40 字、返回非 `protagonist` 层级），章节规划连续两次失败（引用剧情节点序号而非真实 ID、输出编译错误），任务直接失败，只能人工重试或手工落章节计划 | `api/novel_writing_api.py` 的 `validate_character_counts`、`write_chapter_plan` 及对应 `/tasks` 路由；验证记录 `.tmp-pw/shortflow-stage-a.log`、`.tmp-pw/chapter-plan-status.json` | 全流程可能在大纲/规划环节中断；三万字短篇验证中最终用 AI 大纲的剧情节点手工补建了 10 章计划后继续，正文与一致性流程不受影响 |
| 14 | **同步正文初稿路由装饰器错位**：`POST /api/v1/writing/chapters/{id}/draft` 实际绑定到 `enforce_chapter_plan_precheck` 而非生成处理函数，FastAPI 先做参数校验并返回 422，尚未走到归属校验或生成；`write_draft()` 没有自己的路由装饰器 | `api/novel_writing_api.py:1156-1162`；`tests/test_accounts.py::test_writing_rejects_foreign_ids_before_model_or_mcp_work` 因此期望 404 实得 422 | 同步初稿接口不可用；`/draft/stream` 与 `/draft/tasks` 不受影响；待单独修复 |

---

## 17. 常见改动指引

| 想做什么 | 需要动的地方 |
|---|---|
| 加一张可 CRUD 的表 | `novel_schemas.py`（Create 模型）→ `novel_tables.py`（注册表名）→ `novel_contracts.py`（`CrudResource`）→ `ownership.py`（`LINKS` 父表）→ `db/schema.sql` + 迁移脚本 + `deployment/*.sql` → 本文件 §6.1 |
| 加一个生成类接口 | `writing_schemas.py`（请求/回执）→ `novel_writing_api.py`（同步 + `/tasks`，必要时 `/stream`）→ `agents/writing_agents.py`（角色与技能映射）→ 前端 `openAction({taskPath})` |
| 改 prompt / 加写作方法 | 只改 `agents/skills/<name>/SKILL.md` 或其 references，**不需要数据库迁移**；确认加载条件是否要一起改（`*_skills.py`） |
| 加任务分类 | `api/generation_jobs.py` 的 `KIND_CATEGORY`/`CATEGORY_KINDS` + 前端 `taskCenterView` 的分类标签 |
| 加审批类型 | `db/entity_reviews.py` 或 `consistency_approvals.py` 模式 → `approvals_api.py` 聚合 → 前端 `approvalsView` |
| 改前端交互 | 先读 `render()`/`initialState()`/`activate()` 三处分派；弹窗统一走 `openAction`；遵守 AGENTS.md §7/§8（真实浏览器最大化截图验证、无滚动条、卡片完整展示、先合并按钮与清理不重要提示）；改完记得刷新 `index.html` 的 importmap 版本（缓存有 no-cache 兜底） |
| 改数据库结构 | 见 §6.4 的 checklist，四份材料要同步 |
| 排查生成失败 | 任务中心看 `job.error` → 日志（`logs/ai_write.log`）→ 对照 §10.6 的校验表 → 确认 `.env` 的 base_url 不是网页地址（HTML 网关） |

---

## 18. 术语表

| 术语 | 含义 |
|---|---|
| 作品 / 项目 | `novel_project`，一本书 |
| 世界观版本 | `novel_world`，`is_current` 标记当前生效版本，可保留多版 |
| 大纲版本 | `novel_outline`，一卷可重写成新版本，旧版保留 |
| 卷 / 分卷 | `novel_outline_volume`，含卷目标、字数区间、伏笔规划 |
| 剧情节点 | `novel_plot_beat`，分卷内的情节点 |
| 分卷戏份 | `novel_volume_character`，某角色在该卷的计划与阶段档案 |
| 章节出场 | `novel_chapter_character`，本章实际出场角色 |
| 人物进展 | `novel_character_progress`，从正文校验后提取的"已发生"事实，带原句 |
| 章节契约 | 由规划+角色+伏笔+进展派生的"本章必须完成什么"，不落库 |
| 伏笔 | `novel_foreshadow`，分类 + 预埋/消费章节；跨章链路见 `novel_foreshadow_chapter` |
| 杂记 | `novel_misc_note`，正文中出现的物品/路人/地点等零散设定 |
| 技能 | `agents/skills/*/SKILL.md`，自动注入的写作方法论 |
| 任务 | `app_generation_job` + 内存 `JobStore`，所有生成的载体 |
| 审批 | 新角色/势力、修复意见的人工审核队列 |
| 势力立场（alignment） | 主分类：绝对正义（目标为众生/秩序且手段严守底线、拒绝与邪恶妥协）、结果正义（目标仍正义，但为最终胜利可接纳黑暗手段、与恶势力合作或牺牲少数）、中立（不以善恶为目标，以自身存续/利益/秩序/信仰/知识等为先）、利己之恶（以自身或族群利益为先、惯用掠夺/支配/压迫，但仍有底线、承诺或重情护短）、绝对邪恶（目标高于一切，可牺牲盟友/亲人/自己，不受道德或承诺约束）；按行为判定，重情不等于邪恶减档 |
| 行事方式（behavior） | 可选标签，独立于善恶立场：守序（重契约/律法/传统/等级）、务实（灵活看结果）、混乱（随性反规则/破坏）；与 alignment 一起写入 `novel_faction` 与 `app_faction_template` |

---

## 19. 本文件的维护规则

见 `AGENTS.md`（同目录）。摘要：

1. 任何改变**行为、接口、表结构、目录结构、启动/测试命令、约定**的改动，必须**同一次改动内**更新本文件对应章节，不允许"下次再补"。
2. 解决 §16 的问题就删掉对应行；新发现的问题（尤其是"文档与代码不一致""已知不可用""性能/安全风险"）加一行，必须写证据与影响。
3. 只写**当前事实**，不写"本次修改了什么"（那是 `README.md` 的职责）。写完自检：这段描述在代码里找不到依据吗？找不到就删。
4. 引用代码用 `路径` 或 `路径:行号`；不确定的标"未确认"，不要编。
