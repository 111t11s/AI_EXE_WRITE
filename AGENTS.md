# AGENTS.md · 本项目的工作约定

> 本文件面向所有在本仓库工作的智能体与人（Claude Code / Codex / DSH / Cursor 等会自动读取）。
> 详细项目说明在 **[PROJECT.md](PROJECT.md)**，开工前先读它对应的章节。

## 1. 第一步：读文档

任何任务开始前，先读 `PROJECT.md`。至少读：

| 你要做的事 | 必读章节 |
|---|---|
| 任何任务 | §1 定位、§3 架构 |
| 前后端联调 / 加接口 | §5 接口层、§7 任务系统、§8 流水线 |
| 改数据库 | §6 数据层（含迁移 checklist） |
| 改 prompt / 技能 | §10 智能体与技能 |
| 改页面 | §11 前端 |
| 排查生成、核对、审批 | §7、§9、§10.6 |
| 发布 / 打包 | §15 |
| 不知道从哪下手 | §17 常见改动指引 |

不要凭直觉猜项目结构；文档与代码冲突时，**以代码为准**，并顺手修正文档。

## 2. 硬性规则：文档同步

**凡是改变了下列任一项的改动，都必须在同一次提交/同一轮工作里更新 `PROJECT.md`，不允许"下次再补"。**

触发条件：

- 新增/删除/改签名了接口（含 `/tasks`、`/stream`、路由前缀、请求体字段）
- 改了数据库：表、列、索引、外键、迁移脚本、`deployment/*.sql`
- 改了目录/文件职责、入口命令、端口、环境变量
- 改了任务系统、生成流程、技能加载条件、校验阈值
- 改了前端页面结构、导航、弹窗/接口约定
- 解决了或新发现了"已知问题"（见 `PROJECT.md` §16）
- 改了测试布局或运行方式

更新时：

1. 只改**受影响的章节**，别整篇重写。
2. 写**当前事实**，不写"本次改了什么"。变更叙事属于 `README.md`（那是功能日志，按时间追加）。
3. `PROJECT.md` §16 是活的清单：解决一条删一条；新问题加一行，带**证据（`路径:行号`）** 和**影响**。
4. 写完自检：这句描述在代码里能找到依据吗？找不到就删掉或标"未确认"。

## 3. 常用命令

```powershell
# 启动（仓库根目录）
.\.venv\Scripts\python.exe -X utf8 main.py          # http://127.0.0.1:8001/

# 测试：必须 python -m pytest（直接 pytest.exe 会 ModuleNotFoundError: agents）
# 全量会卡在几个挂起用例上，优先按文件跑；现状与已知红/挂起清单见 PROJECT.md §14.3
.\.venv\Scripts\python.exe -m pytest tests\test_accounts.py -q

# 迁移（仅有 DDL 权限时；生产一般让 DBA 执行 deployment/*.sql）
.\.venv\Scripts\python.exe -m db.migrate_character_progress

# Android 打包（勿直接打，先 sync 前端）
python tools/build_android.py --bootstrap
```

> ⚠️ 本机终端是 **Windows PowerShell 5.1**：**不支持 `&&`**（会报"不是有效语句分隔符"）。多命令请分行写或用 `;`；
> `&&` 只适用于服务器上的 bash。**`git push` 需要在你的交互式终端里执行**——凭据管理器在非交互环境取不到密钥，
> 会报 `schannel: AcquireCredentialsHandle failed: SEC_E_NO_CREDENTIALS`；本地 commit 不受影响。
> **改表/改模型字段后必须重启 API**：MCP 子进程按磁盘代码启动，与旧 API 进程版本不一致时，`read_*` 工具会报「数据格式与工具定义不符」，任务会莫名失败。

### 3.1 测试生成账号约定

- **端到端、全流程、批量生成测试统一使用已有的 `admin` 账号**（账号名 `admin`），不再为每次验证注册临时普通账号；管理员权限 `is_admin` 是否启用由当前环境决定。
- 测试项目建在 `admin` 自己的书架下。若该账号启用了管理员权限，它也只能只读查看其他账号的小说、不能修改他人作品，因此不能用 `admin` 去修改其他账号已有的小说来跑生成。
- `admin` 密码不写入仓库、脚本或日志；需要登录时由用户提供，或复用已授权的浏览器会话。

## 4. 代码约定（违反会出问题）

- **数据库**：SQLAlchemy Core + 绑定参数，禁止拼接用户输入；异常交给 `api/database.py` 的 `transaction()` 翻译成 HTTP 码，不要自己 try/except 数据库错误；一次函数调用一个事务。
- **生成**：一律走 `generation_jobs.store.start()`，不要自己 `create_task`；同账号最多 3 个并发、同 key 幂等去重；进度用 `emit_generation_event`。**多章/多条任务必须逐条拆子任务**（`api/batch_jobs.py`），父任务只编排：任务中心每条一行、单条失败不影响其他条；子任务不占并发名额。模型输出必须过校验（长度/JSON/引文）后才落库，失败不写半成品。
- **智能体**：数据只能经 MCP 工具读取（会回调本项目 API），不要让它直连数据库；技能文件路径与加载条件改了就同步 `PROJECT.md` §10。
- **接口**：所有资源必须过 `api/ownership.py` 的 `require_owned`/`require_readable`；不可见一律 404。新增可 CRUD 的表**不要写路由**，改 `CRUD_RESOURCES`。
- **数据库结构**：新库靠 `db/schema.sql`，老库靠 `db/migrate_*.py` + `deployment/*.sql`，四份材料（schema、migrate、部署 SQL、文档）要同步。
- **前端**：无构建、原生 ES Module；弹窗统一 `openAction`，请求统一 `api()`，反馈统一 `notify`；新增页面要同步 `initialState()` / `render()` 分派 / `activate()` / 导航四处。
- **前端路由**：新功能/新页面必须绑定独立 clean URL 路由，不允许把所有功能继续挂在 `/` 下只用 `state.tab` 切换。新增路由要同时改 `parseAppRoute()`、`routePathForState()`、`applyAppRoute()`，并由 `render()` 调用 `syncBrowserRoute()` 同步地址栏；刷新、浏览器前进/后退必须能恢复 `state.screen` / `state.project` / `state.tab`。非项目路由不要为了“恢复上次作品”加载项目数据（`loadLibrary(..., {openTarget:false})`）；任务轮询只在任务页、任务进度页或存在运行中任务时执行。服务端 `core/static.py` 负责 SPA 回退，但 `/api/`、`/docs` 和带扩展名的静态资源必须保持正常 404，不能回退成 `index.html`。
- **风格**：中文注释与用户可见文案；不要为了"更现代"引入框架、构建工具、ORM 或新依赖，除非用户明确要求。

## 5. 数据库变更必须报"三联单"（强制）

**交付说明里必须明确写清"本轮有没有数据库操作"**，不能让部署的人去猜。有则给三段，缺一不可：

1. **执行**：能直接粘贴的命令
   - 应用账号有 DDL 权限：`python -m db.migrate_xxx`
   - 生产常态（无 DDL 权限）：`mysql … < deployment/xxx.sql`
   - 写清新库/老库分别走哪条，以及是否可重复执行

**服务器（`/opt/aitxt`）上的标准形式**，数据库名以 `.env` 的 `DB_NAME` 为准（当前 `AI_TEXT`）：

```bash
cd /opt/aitxt
sudo mysqldump --default-character-set=utf8mb4 AI_TEXT > ~/backup-$(date +%F-%H%M).sql   # 先备份
sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/xxx.sql                   # 执行
sudo mysql --default-character-set=utf8mb4 AI_TEXT -e "SHOW COLUMNS FROM novel_project LIKE 'target_word_count';"  # 验证
```

2. **验证**：对应的检查语句 + 期望结果
   - 列：`SHOW COLUMNS FROM novel_project LIKE 'target_word_count';`（应有一行）
   - 表：`SHOW TABLES LIKE 'novel_character_progress';`（应有一行）
   - 数据：给出 `SELECT COUNT(*) …` 及期望值，例如回填脚本后应为 0
   - 整体体检：`mysql … < deployment/schema-check.sql`（应返回空结果集）
3. **影响与回滚**：是否幂等、是否需要停服、失败怎么恢复（备份/还原点）

无数据库操作时，也要一句话表态：**"本轮 0 个数据库操作，只需覆盖代码 + 重启"**。

### 5.1 交付说明的固定输出格式（强制）

每轮工作的最终回复，必须以「部署」小节收尾；没有数据库操作时标题写「本轮 0 个数据库操作」，格式如下：

````markdown
### 部署（本轮 0 个数据库操作）

```powershell
git add -A
git commit -m "<本次改动的提交说明>"
git push
```

```bash
cd /opt/aitxt
git pull --ff-only
sudo systemctl restart aitxt
curl -s 127.0.0.1:8000/ | grep -c '<本次前端版本串>'
```

前端 Ctrl+F5（版本串 `<本次前端版本串>`）。

<一句话说明本次改动的效果与注意事项>
````

- 提交说明写**本次改动**的事实，不要照抄上一轮。
- `<本次前端版本串>` 必须与 `frontend/index.html` importmap 里的 `?v=` 一致；本轮没改前端就沿用当前版本串。
- 有数据库操作时，标题改为「部署（含数据库操作）」，先按 §5 正文给出「执行 / 验证 / 回滚」三联单，再给上面的命令。
- `git push` 需要在本机交互式终端执行（凭据管理器在非交互环境取不到密钥）；交付说明里给出的命令是给用户照抄的。

## 6. 不要做

- 不要修改 `.env`、`.env.bak` 里的真实密钥，也不要把密钥写进代码或文档。
- 不要删除 `meterials/`、`dist/`、`outputs/`、`logs/`（用户自行管理；`meterials` 运行时从不读取）。
- 不要为了让测试变绿而删掉失败的用例。只有确认用例测的是**已经不存在的模块**时才可删除：先 grep 确认无引用，删完在 `PROJECT.md` §14.3/§16 记录理由与替代覆盖。
- 不要在没验证的情况下声称功能可用；本项目的坑集中在"生成校验"和"任务持久化"，改动后至少跑相关测试。

## 7. UI 修改必须打开浏览器、最大化窗口并截图验证（强制）

凡是改动 `frontend/` 的页面、样式、弹窗或交互（包括只改 CSS），交付前必须：

1. 用 **Playwright（Python，`channel="msedge"`）** 以**非 headless** 方式打开真实运行页面（本地 `http://127.0.0.1:8001/` 或当前部署地址），并用 `--start-maximized` + `no_viewport=True` 将浏览器窗口最大化。
2. 对修改后的页面实际截图并查看结果（必要时保留修改前对照），至少检查最大化窗口下的完整一屏：有无意外滚动条/内容溢出、按钮是否可见可点、交互后页面是否正确。交互类改动要真的点击验证。
3. 不得用本地 mock HTML、`vision_html_screenshot` 或静态检查冒充真实页面截图验证。无法启动浏览器、无法登录或截图失败时，必须在交付说明中明确写“未完成真实页面截图验证”及原因。
4. 登录态使用独立的 Playwright profile（`.tmp-pw/profile`，已加入 `.gitignore`，禁止提交），不要读取、复制或修改用户自己的浏览器配置/凭据；需要登录时由用户在打开的受控窗口里登录一次。运行 Playwright 需要放宽沙箱权限，并把 `TEMP/TMP` 指向工作区临时目录（例如 `$env:TEMP = $env:TMP = "<仓库>\.tmp-pw"`）；Playwright 只作开发期工具，不加入运行时依赖。

## 8. 前端开发铁律（强制）

1. **改 UI 必须截图分析**：任何 UI 调整都要按 §7 打开真实浏览器页面（非 headless、窗口最大化）截图分析，确认调整后是否符合本次要求；没有真实页面截图验证不得声称完成，需要同时保留修改前后对照或关键状态截图。
2. **任何情况下都不允许出现浏览器滚动条**：页面整体固定一屏、锁住视口；不得出现页面级、工作区、侧栏的可见滚动条。内容放不下时用压缩间距/字号、固定高度内部滚动（隐藏滚动条）、分页或弹窗解决，不能靠页面整体滚动或"让浏览器滚动条出现"来承载内容。
3. **卡片必须完整展示信息，不得被其他元素遮挡**：卡片内的标题、标签、正文、按钮任何时刻都要完整可见，不能被相邻元素、固定栏、弹窗或容器裁切/遮挡；内容过长用分页、换行或详情弹窗，不能截断隐藏关键信息。
4. **UI 调整优先简化**：从合并重复/分散的按钮、清理不重要的提示和说明开始，减少界面元素和操作入口，再处理布局与视觉；不要新增冗余按钮、提示和边注。
5. **功能按路由拆分**：每个页面级功能都要有可直接打开、刷新和后退恢复的 clean URL；不允许新增只存在于 `state.tab`、无法从地址栏直达的页面。路由初始加载必须按路由取数，不能为了首页/非项目页顺手加载整本作品或全量后台任务；新增页面必须把路由映射、初始加载和浏览器历史行为一起验证。
