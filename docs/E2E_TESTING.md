# SURF 真实浏览器 E2E 测试设计

> 状态：2026-11-30 起已实现 harness（`tests/e2e_browser/`），运行方法见 [tests/e2e_browser/README.md](../tests/e2e_browser/README.md)。本文定义测试目标、分层、场景与判定规则。
> 适用对象：在真实浏览器中执行测试的 AI agent（使用内置浏览器或 Playwright MCP），以及审核结果的研究者。

## 1. 目标与原则

1. **把用户的手工回归降到"只看 agent 报告 + 少量 Unity 实机确认"。** agent 在真实浏览器中操作真实前端，后端是真实的 FastAPI 进程和真实的 SQLite 数据库；只有外部模型和 Unity C# 运行时被替身取代。
2. **默认零付费调用。** 遵守 AGENTS.md 的 "Routine regression … zero paid model calls"：T1、T2 层使用本地 Mock LLM；只有 T3 层调用真实模型，而且每次都需要用户在当次请求中明确授权，并设定调用预算。
3. **每个判定都有机器可查的依据。** 浏览器里看到的现象，必须同时用 API 响应、数据库不变量、服务端日志和浏览器控制台中的至少一项交叉验证。只有页面截图不算通过。
4. **隔离。** 使用临时数据目录、临时端口和合成数据，绝不连接 `server/data/sokoban.sqlite3` 或生产环境（T5 只读冒烟除外，而且需要授权）。
5. **分工：md 写判断，py 写机械动作。**
   - 场景剧本、判定标准和报告格式写在 md 中，由 agent 阅读后在浏览器里执行并作出判断；
   - 环境启动、Mock、Unity 替身和数据库不变量检查写成 py，保证每次运行条件相同、结果可复现。
   - 不写纯 Playwright 脚本作为主体，原因是：前端目前没有 `data-testid`，界面中英双语，脚本选择器会很脆弱，而且脚本发现不了视觉和体验类 bug。

## 2. 测试分层

| 层 | 名称 | 模型 | Unity | 成本 | 何时跑 |
| --- | --- | --- | --- | --- | --- |
| T0 | 环境预检 | Mock | 替身 | 0 | 每次运行开始 |
| T1 | 离线全功能 | Mock（脚本化正常回复） | 替身宿主 | 0 | 每次改动前端、后端或协议后 |
| T2 | 故障注入 | Mock（超时、429、500、坏 JSON、违反 schema、慢响应） | 替身宿主 | 0 | 改动对话、恢复、幂等、错误处理后 |
| T3 | 真实模型冒烟 | 真实 Kimi / DeepSeek，预算 ≤ 20 次调用 | 替身宿主 | 付费 | 改动 prompt、schema 或模型配置后；需授权 |
| T4 | 真实 WebGL 冒烟 | Mock | 真实 `WebGLBuild/`，按截图坐标操作 | 0 | 重新构建 WebGL 后 |
| T5 | 线上只读冒烟 | 不调用 | 线上构建 | 0 | 部署后；需授权，不写入任何数据 |

## 3. 被测范围清单

| 面 | 入口 | 驱动方式 |
| --- | --- | --- |
| 共创工作台 | `/cocreation/`：Demo 模式直接打开；正式模式经 `/game/` 宿主 iframe 打开 | 浏览器 DOM |
| 问卷 | `/survey/?type=pre\|post`：standalone 模式，以及带 Unity 隐藏参数的正式模式 | 浏览器 DOM |
| 研究看板 | `/frontend/`（Matches & Sessions、Survey Analytics、导出、删除） | 浏览器 DOM，下载文件交给 py 校验 |
| 玩家指南 | `/tutorial/` | 浏览器 DOM，并在多种视口下检查 |
| WebGL 桥接 | `/game/` 中的 `sokoban-bridge.js`（协议 v5、iframe 宿主、大厅房间码浮层、看板密码门） | 替身宿主页面（T1/T2）；真实构建（T4） |
| 在线房间、DG、研究记录 | `/online/*`、`/dg/*`、`/generate-level-plan`、`/record-*` | Unity 替身脚本按 Unity 的真实调用顺序发 HTTP 请求 |
| 后端横切面 | 错误包络、幂等、事务、模型隔离、日志脱敏、导出一致性、事件循环响应性 | py 检查器 |

**不在自动化范围内，仍需人工**：Unity Game view 里的排版和像素字体、真实键盘操作 Unity 关卡的手感、30 秒挑战计时的观感。T4 只做"能加载、能握手、主要按钮可达"一类的冒烟检查。

## 4. 测试环境（harness）

```text
tests/e2e_browser/
  README.md                    # agent 运行手册
  test_mock_llm_contract.py    # 常规 pytest：mock 回复必须一次通过真实服务端校验
  harness/
    stack.py                   # up/down/status：隔离服务 + Mock LLM + 替身宿主，输出 run.json
    llm_responders.py          # 15 类任务的纯函数回复器（读取 prompt 中的真实地图和用户原话）
    mock_llm.py                # OpenAI 兼容的 HTTP 外壳：/deepseek、/kimi、故障注入、请求日志
    standin.py                 # Unity 替身 CLI：房间、DG、草稿、正式会话、挑战、结果、问卷链接
    oracles.py                 # snapshot/check/probe-health 判定器
    probe.py                   # 脚本化共创探针（mock 回归 / live 观察）
    fake_host/                 # 替身 Unity 加载器 + 宿主控制面板
  runs/                        # 已加入 .gitignore：每次运行的数据库、日志、证据
```

### 4.1 隔离服务

`stack.py up` 以子进程方式启动 `uvicorn server.main:create_app --factory`。启动参数只通过环境变量注入，**不修改任何生产代码**：

| 变量 | E2E 取值 | 目的 |
| --- | --- | --- |
| `SOKOBAN_DB_PATH` | `tests/e2e_browser/runs/<run_id>/sokoban.sqlite3` | 每次运行使用一个新库 |
| `SOKOBAN_WEBGL_BUILD_DIR` | `runs/<run_id>/game/`（替身宿主，见 4.3） | `/game/` 由替身宿主提供 |
| `DEEPSEEK_BASE_URL` / `COCREATION_LLM_BASE_URL` | `http://127.0.0.1:<mock>/deepseek`、`…/kimi` | 两个模型分别走 Mock 的不同前缀，便于检查隔离 |
| `DEEPSEEK_API_KEY` / `COCREATION_LLM_API_KEY` / `KIMI_API_KEY` / `MOONSHOT_API_KEY` | mock 模式下全部替换为每次运行随机生成的假值；live 模式下沿用 `.env` | mock 模式下真实密钥不可能被读取；日志中出现任何密钥即判失败 |
| `TOKEN_SECRET`、`DASHBOARD_DELETE_PASSWORD` | 随机生成，写入 `run.json` | 测试删除接口；不出现在聊天输出中 |
| `COCREATION_PUBLIC_BASE_URL` / `COCREATION_WEBGL_BASE_URL` | `http://127.0.0.1:<port>/cocreation`、`/game/` | 指向本地 |
| `ALLOWED_ORIGINS` | `http://127.0.0.1:<port>` | 与线上配置的形态一致 |
| `COCREATION_DEADLINE_SECONDS` | 默认 1200；场景 C-12 使用 90 | 测试截止期限而不必等 20 分钟 |
| `ONLINE_ROOM_TTL_SECONDS` / `ROOM_REAPER_INTERVAL_SECONDS` | 默认值；场景 R-05 使用 20 / 5 | 测试房间过期 |
| `COCREATION_DRAFT_REGENERATION_*_TIMEOUT_SECONDS` | 场景 C-03 使用 10 / 15 | 测试重生成超时 |

前端使用 `npm --prefix web run build` 的产物。如果 `web/dist` 比源码旧，T0 判失败并要求重新构建，避免测到旧代码。

### 4.2 Mock LLM（`mock_llm.py`）

- 实现 `POST /{deepseek|kimi}/chat/completions`，返回 OpenAI 格式的响应。
- **识别任务**：服务端会把 JSON Schema 拼接到 system 消息中（`server/core/llm_client.py:513`）。Mock 取出这段 schema，按"必须同时包含的顶层键"规则（`llm_responders._TASK_RULES`）对应到 15 类任务：`dg_guide_summary`、`level_plan`、`stage_opening`、`turn_routing`、`ordinary_chat`、`binary_discovery`（4 种变体）、`revision_requirements`、`revision_plan`、`map_operations`、`manual_edit_review`、`manual_edit_conflict_classification`、`challenge_reason_review`、`proposal_failure_analysis`、`translation`、`translation_verification`。`tests/e2e_browser/test_mock_llm_contract.py` 把回复器接到真实应用上，跑 DG、Policy 2、替代方案、质疑、人工编辑审查、翻译等流程（3 张地图 × 2 种语言），要求每次模型调用都一次通过。服务端 schema 或 prompt 变化导致 mock 失效时，这个测试会先失败。
- **默认回复**要在任何正常操作下都"合法且通过 grounding 校验"：
  - 路由回复中的 `evidenceSpan` 从最后一条用户消息里截取；
  - 聊天回复不带坐标链接；
  - 墙和水的坐标从当前 Stage 中选取，外壳判定直接调用服务端的 `outer_shell()`；修订计划不设焦点，候选重复时服务端的 beam search 能找到其他格子；
  - 回复生成后按请求中的 schema 修正：整数收进 min/max 范围，枚举换成合法值，删除未声明的键。
- **控制接口**（只监听 127.0.0.1）：
  - `POST /__mock/next`：`{"task": "...", "response": {...}}` 或 `{"task": "...", "fault": "timeout|429|500|bad_json|schema_violation|empty|slow:<秒>"}`，为指定任务排队一次性的回复或故障；
  - `GET /__mock/log`：返回全部请求，供隔离和泄漏检查使用；
  - `POST /__mock/reset`：清空队列和日志。

### 4.3 Unity 替身宿主（`fake_unity_host/`）

正式共创会话**必须**嵌在 `/game/` 宿主的 iframe 里，并完成握手（`web/apps/cocreation/src/store/workflows/sessionLifecycle.ts:97`），否则页面会显示"请从游戏中打开"的拦截状态。替身宿主的做法：

1. 复制 `WebGLBuild/index.html` 和 `TemplateData/`，其中包含**真实的** `sokoban-bridge.js`，并在复制前用 `npm --prefix web run build` 重新生成该文件。
2. 用桩文件替换 `Build/WebGLBuild.loader.js`：定义 `window.createUnityInstance`，返回一个对象，其 `SendMessage(gameObject, method, value)` 把调用记录到 `window.__unityCalls`，再交给 `host_controller.js` 处理。
3. `host_controller.js` 模拟 Unity 收到消息后的行为：
   - `CoCreationPlayBootstrap.ReceiveBrowserPlayRequest`：通过 `unity_standin` 依次调用 `play-attempts/{id}/bootstrap → start → progress → complete`（用求解器给出的解），或按场景要求调用 `abandon`，然后调用 `window.SokobanReturnToCoCreationLab()`；
   - `CoCreationEntryController.ReceiveBrowserDraftRegenerationRequest`：通过 integration API 执行 `claim → complete`（或 `fail`），然后调用 `window.SokobanReturnDraftRegeneration(...)`。
4. 页面右上角提供控制面板。`standin host-url` 生成的链接把 `launchUrl`、会话 ID 和 integration token 放在 URL 片段里（不会发送给服务器），打开后自动调用 `window.SokobanShowCoCreationLab(url, sessionId)`；刷新页面后从 sessionStorage 恢复。

这样除了 Unity C# 运行时，从桥接、iframe、postMessage、origin 校验到后端的整条链路都是生产代码。

### 4.4 Unity 替身脚本（`unity_standin.py`）

CLI 子命令按 Unity 的真实调用顺序发请求，每个子命令输出 JSON，供 agent 拿到 `matchId`、`launchUrl`、token 等：

```text
room create|join|ready|leave|get      dg summary|plan      draft record
session create-formal (--player 1|2)  challenge submit     result submit (completed|timed_out)
survey submit (pre|post, unity|standalone)                 play run|abandon    regen claim|complete|fail
```

调用顺序以 `tests/e2e/test_two_player_formal_flow.py` 为蓝本，并与 `Assets/Scripts/Online/*.cs` 中的实际请求逐一核对。

### 4.5 判定器（`oracles.py`）

每个场景结束后运行 `python -m tests.e2e_browser.harness.oracles --run <run_id> --scenario <ID>`，输出 `pass/fail + 证据`。通用检查项：

| 检查 | 判定为失败的条件 |
| --- | --- |
| HTTP 与日志 | 出现非预期的 5xx；出现 `Unhandled request error`；错误响应缺少 `{code, message, retryable, requestId}` 包络；返回 HTML 错误页 |
| 脱敏 | 服务端日志、API 响应或导出文件中出现 Mock 密钥、`TOKEN_SECRET`、删除密码、任一原始会话或玩家 token |
| 模型隔离 | `/deepseek` 收到共创类任务，或 `/kimi` 收到 DG / 蓝图任务；共创 prompt 中出现 DG 专属字段（如 `q1Answer`、`aiReflection`、`LevelDesignPlan` 的键） |
| Stage 不变量 | 任一 `level_versions` 不是 12×10、不可解、外壳不完整；父链断裂；`current_version_id` 不属于该会话；AI 来源的版本相对父版本改动了玩家、箱子或目标，或使用了 4 种允许操作之外的改动 |
| 幂等与锁 | 场景结束 5 秒后，`idempotency_keys` 中仍有 `in_progress`；同一 `responseId` 的问卷出现多条 |
| 研究数据 | `standalone` 问卷或 Demo 会话出现在 `/export/matchmaking-research.jsonl` 中；看板 JSON、NDJSON 导出与 CSV 三者对同一场次的计数不一致；删除后 `study_records` 减少（违反 Option A） |
| 审计 | `audit_events` 行数减少，或已有行被修改（场景开始前做快照对比） |
| 事件循环响应性 | 在 Mock 设置 `slow:8` 的同时，以 4 Hz 采样 `/health`，p95 > 300 ms 即失败（用于防止类似审查 P1-1 的阻塞再次出现） |

## 5. 场景目录

ID 前缀：`E` 环境，`C` 共创，`S` 问卷，`D` 看板，`T` 指南，`B` 桥接，`R` 房间与研究流程，`F` 故障注入，`X` 跨端与回归疑点，`L` 真实模型。每个场景都要运行 4.5 节的通用判定，表中"判定"一列只写该场景特有的检查。

### 5.1 T0 环境预检

| ID | 步骤 | 判定 |
| --- | --- | --- |
| E-01 | `stack up` | `/health`、`/ready` 返回 200；5 个静态入口返回 200 且带 `Cache-Control: no-cache`；`web/dist` 不比源码旧 |
| E-02 | 打开 `standin host-url` 生成的链接 | 替身宿主加载完成，工作台在 iframe 中打开且没有出现拦截状态；控制台无错误 |
| E-03 | 向 Mock 发送一次 `/__mock/log` 请求 | Mock 可达；日志为空 |

### 5.2 共创工作台（T1）

| ID | 场景 | 关键步骤 | 判定 |
| --- | --- | --- | --- |
| C-01 | Demo 创建与语言 | 打开 `/cocreation/`，分别选择中文和英文，进入 Demo 预览 | 预览中显示 12×10 地图；未锁定语言前不启动计时；`design_sessions.is_demo = 1` |
| C-02 | 正式入场 | 用 `unity_standin` 创建房间和正式会话，在替身宿主中打开 `launchUrl` | 握手成功，不出现拦截状态；进入前预览不写 Stage；点击进入后生成 Stage 1，`deadline_at` 约等于进入时间加 1200 秒 |
| C-03 | 入场前重生成 | 正式入场页点击重生成；替身依次 claim、complete；再测一次 fail 和一次超时 | 成功时替换候选；fail 和超时时保留旧候选，并显示提示；`draft_regenerations` 进入终态 |
| C-04 | 普通对话 | 发送 3 条消息（中英各一，加一条 4000 字边界消息） | 回复依次出现；超长消息被拒绝并有提示；刷新后对话完整；同一幂等键重放时不产生新的 LLM 调用（查 Mock 日志） |
| C-05 | 人工编辑与保存 | 用调色板改墙、改水，保存；再故意做一个不可解的编辑后保存 | 合法编辑生成 `human_edit` 版本；不可解编辑被拒绝，提示可读，不产生新版本；未保存的编辑刷新后能从本地快照恢复 |
| C-06 | Policy 2 二选一到紫卡采纳 | 请求修改，出现 A/B 选择卡，选择后得到提案卡，采纳 | 新版本只改动墙或水；父链正确；拒绝和"换一个"分支各测一次；取消发现后状态复位 |
| C-07 | 质疑闭环 | 对提案发起质疑，选"否，重做"，再采纳 | `revision_challenges` 的状态流转正确；不出现重复卡片 |
| C-08 | 历史 Stage | 选择旧版本：只读聊天、试玩、恢复、直接定稿 | 恢复时创建新的子版本，并记录恢复来源；历史版本不可编辑 |
| C-09 | 试玩 | 对当前版本和历史版本各试玩一次（完成）、一次（中途放弃） | `play_attempts` 依次记录 loaded、started、moves、completed 或 abandoned；返回工作台后，返回提示正确 |
| C-10 | 定稿与意图 | 打开定稿弹窗，填写意图并确认 | 会话完成；`online_room_events` 中有 `final` 事件且 rows 一致；integration API 返回最终 rows 和意图 |
| C-11 | 翻译 | 切换界面语言，触发历史消息翻译 | 两种语言的界面文案完整，没有漏翻的 key 名；翻译失败时有可重试的提示 |
| C-12 | 截止期限 | 设置 `COCREATION_DEADLINE_SECONDS=90`，等待到期 | 到期后聊天、编辑、保存、恢复、试玩和方案操作全部锁定，只剩定稿；当前合法且可解的未保存草稿可以原子保存为最终 `human_edit` |
| C-13 | 双人并行 | P1、P2 使用两个独立的浏览器上下文同时共创 | 两人的数据互不串扰；房间事件按 slot 分开 |
| C-14 | 刷新与多标签 | 工作中刷新页面；用第二个标签页打开同一会话 | 状态可以恢复；并发保存时一方收到 `VERSION_CONFLICT`，提示可读，不丢数据 |

### 5.3 问卷（T1）

| ID | 场景 | 判定 |
| --- | --- | --- |
| S-01 | standalone 赛前问卷：中英各填一遍 | 6 道必填题，漏填时阻止提交并定位到该题；`entrySource = "standalone"`；不出现在匹配导出中 |
| S-02 | Unity 赛前问卷（带 `source=unity&studySessionId=…`） | 隐藏参数不显示为表单项；`entrySource = "unity_matchmaking"`；按 `studySessionId` 关联到对应场次 |
| S-03 | 赛后问卷：`opponent_relationship = stranger` | 显示 20 题，6 道关系题被跳过；选择非陌生人时显示 26 题 |
| S-04 | 重复提交与断网 | 双击提交、提交后刷新；提交时由 Mock 或代理注入失败 | 只入库一条（`responseId` 去重）；正式模式下 `localStorage` 防重生效；失败后可以重试 |
| S-05 | `participant_code` 回填 | URL 不带 `participantId` 时，顶层 `participantId` 等于去除首尾空格后的 `participant_code`；URL 带参数时以 URL 为准 |
| S-06 | 手机视口（375×812） | 李克特量表可以点选，不出现横向滚动，文字不被截断 |

### 5.4 研究看板（T1）

| ID | 场景 | 判定 |
| --- | --- | --- |
| D-01 | 运行 R-01 后打开 `/frontend/` | 场次、P1/P2 共创节点、手动编辑审查、LLM 质疑、玩家质疑、意图修订都能显示；数值与 API 一致 |
| D-02 | 搜索 | 完整和短 Study Session ID 都能搜到该场；筛选结果与 API 一致 |
| D-03 | 问卷面板与分析 | 每场 P1/P2 问卷并排显示；4 种统计范围切换后 n、均值、`sd` 与 py 重新计算的结果一致（`n < 2` 时 `sd` 为 `null`） |
| D-04 | 导出 | 下载 JSONL 和 CSV 两种导出，交给 py 校验：CSV 带 UTF-8 BOM、CRLF 换行；数值列没有前导引号；以 `=+-@` 开头的字符串被转义；三份数据计数一致 |
| D-05 | 删除 | 先用错误密码，再用正确密码删除单场，最后清空全部 | 错误密码返回 401 且不删除任何数据；删除后 `design_sessions` 级联删除，`study_records` 保留；另一个打开的看板标签页随之同步刷新 |
| D-06 | 快速切换标签 | 在两个标签之间快速来回切换 | 旧请求被取消，不出现旧数据覆盖新数据 |

### 5.5 指南与桥接（T1）

| ID | 场景 | 判定 |
| --- | --- | --- |
| T-01 | `/tutorial/` 的 5 站滚动 | 滚动高亮（scroll spy）随位置变化；中英文切换完整；1920、1366、768、375 四种宽度下都不溢出；旧 PDF 地址 307 跳转到 `/tutorial/` |
| B-01 | origin 白名单 | 从另一个端口的页面向宿主 postMessage | 消息被忽略；`null` origin 被拒绝 |
| B-02 | 握手恢复 | 在替身宿主中强制重载 iframe | 握手重新建立；同一 Stage 未保存的编辑可以恢复 |
| B-03 | 大厅浮层与看板密码门 | 调用 `SokobanSetLobbyOverlayVisible`、`SetLobbyRoomCode` 等导出函数；打开看板门并输入错误和正确密码 | 生成的房间码只读、可选中；加入码粘贴后归一化为 6 位；密码正确时新开标签页进入 `/frontend/` |

### 5.6 房间与完整研究流程（T1，以 API 为主，浏览器负责共创和问卷部分）

| ID | 场景 | 判定 |
| --- | --- | --- |
| R-01 | **黄金路径**：赛前问卷 → 建房、加入、准备 → DG → 草稿 → P1 和 P2 共创到定稿 → 双方挑战 → 结果（一方完成，一方 `timed_out`）→ 赛后问卷 | 每一步的房间状态正确；看板和导出中能完整还原整场；全部通用判定通过 |
| R-02 | 错误房间码、房间已满、无效 token、离开后再查询 | 分别返回 400、409 或 404、401，均带错误包络 |
| R-03 | 不可解或格式错误的挑战地图 | 返回 400，房间状态不变 |
| R-04 | 重复提交结果或挑战 | 幂等，或返回明确的 409；不产生重复事件 |
| R-05 | 房间过期（TTL 20 s） | 房间被回收，写入 `room_expired` 事件；有活跃共创会话的房间不被回收 |

### 5.7 故障注入（T2，通过 Mock 控制接口触发）

| ID | 注入方式 | 判定 |
| --- | --- | --- |
| F-01 | `turn_routing` 返回超时 ×2 | 仍然交付普通回复，或显示可重试提示；不出现 500 |
| F-02 | `ordinary_chat` 返回 500 / 429 | 前端显示 503 对应的可重试提示；点击重试后成功；幂等键在失败后被释放（审查 P2-4 的回归检查） |
| F-03 | `map_operations` 返回违反 schema 的内容 | 走 beam search 兜底，仍然得到合法提案 |
| F-04 | `binary_discovery` 返回 `bad_json` 直到预算耗尽 | 显示 `proposal_search_exhausted` 或可重试状态；话题状态不残留 |
| F-05 | `stage_opening` 失败 | 生成 `component_recovery_tasks`；点击恢复重试后成功 |
| F-06 | `translation_verification` 失败 | 原文保留，提示可读 |
| F-07 | DG 汇总失败 | 返回 200；`X-DG-Guide-Source` 不为 `llm`；返回中立的备用文案 |
| F-08 | 任一任务 `slow:8` | 事件循环响应性判定通过；另一名玩家的房间轮询不受影响 |
| F-09 | 请求处理中被中止（浏览器在请求进行中关闭标签页） | 5 秒后幂等键不再是 `in_progress`；重新打开后可以继续 |

### 5.8 跨端与已知疑点（T1，带回归性质）

| ID | 场景 | 说明 |
| --- | --- | --- |
| X-01 | **同一浏览器打开多个会话**（2026-11-30 已修复，作为回归检查） | 依次打开 Demo、正式会话 A、正式会话 B，再回到每个标签页操作：都应返回 200。修复前所有会话共用一个 cookie 名，后打开的会话会让先打开的会话永久 401。现在每个会话使用独立的 cookie `sokoban_cocreation_access_<sessionId>`。另检查：会话已删除或 token 不匹配的 cookie，会在下一次 `browser-access` 时被清除。 |
| X-02 | 审查报告 P2-2 | 测量双人每秒轮询下的写事务频率，作为是否修复的依据。 |
| X-03 | 视口矩阵 | 1920×1080、1366×768、1280×720 下，宿主内的工作台没有元素重叠或被截断。 |

### 5.9 T3 真实模型冒烟（需授权，每次运行 ≤ 20 次调用）

仅使用 Demo 会话：

- L-01 DG 汇总与蓝图规划各调用 1 次；
- L-02 普通对话 2 轮；
- L-03 完整走一遍 Policy 2 二选一到紫卡采纳；
- L-04 质疑闭环；
- L-05 翻译。

判定：结构通过；回复语言与界面一致；不出现坐标幻觉（grounding 检查）；语义由 agent 打分并写明理由；记录调用次数和耗时。结果只作为"观察到的模型行为"报告，不作为通过或失败的硬性标准。

### 5.10 T4 真实 WebGL 冒烟

用真实 `WebGLBuild/` 启动服务，按截图坐标操作：加载进度完成 → 菜单 → How to play 打开 `/tutorial/` → 进入大厅时房间码浮层与画布对齐 → DATA DASHBOARD 密码门可用。完整的游戏流程仍由人工在 Game view 中验收（见 AGENTS.md 的 Unity authoring 一节）。

## 6. agent 执行规程

1. **开始**：执行 `python -m tests.e2e_browser.harness.stack up`，读取 `run.json`（端口、run_id、测试密码的位置）。不要在聊天中复述密码或 token。
2. **每个场景**：
   1. 调用 `oracles snapshot`；
   2. 如场景需要，用 `/__mock/next` 设置 Mock；
   3. 在浏览器中操作，读取页面时优先用可访问性树和文本，截图只用于视觉判断；
   4. 读取浏览器控制台和网络请求；
   5. 调用 `oracles check --scenario <ID>`；
   6. 写一行结果到 `runs/<run_id>/results.jsonl`。
3. **定位元素**：优先按 role 和可访问名称定位，其次按可见文本（注意当前界面语言）。不要依赖 CSS 类名。正式会话的工作台在 `/game/` 的 iframe 里，可访问性树看不到其中的控件，需要先截图再按坐标点击；只有替身面板可以用 `find`。
4. **两名玩家**：P1 和 P2 默认使用两个独立的浏览器上下文，以贴近真实部署；X-01 专门测同一浏览器多会话。只测单人时，另一方用 `unity_standin` 代替。
5. **失败处理**：同一步骤只重试一次。如果重试后通过，标为 `flaky` 并保留两次的证据。不要为了让测试通过而修改代码、配置或数据库。
6. **结束**：执行 `python -m tests.e2e_browser.harness.stack down`，然后汇总 `report.md`。

## 7. 证据与报告格式

`results.jsonl` 每个场景一行：

```json
{"id":"C-06","tier":"T1","status":"pass|fail|flaky|blocked|skipped","durationSec":42,
 "oracle":{"failed":[]},"console":{"errors":0},"evidence":["shots/C-06-03.png","net/C-06.har"],
 "notes":"..."}
```

每个失败场景对应一条 bug 记录：

```markdown
### [C-06] 一句话现象
- 层级与环境：T1，commit 哈希，视口，语言
- 复现步骤：1. … 2. …
- 期望 / 实际：
- 证据：截图、控制台、请求 ID（X-Request-ID）、判定器输出、相关日志行（已脱敏）
- 初步定位：前端组件、API 路由、服务端文件（如能判断）
- 严重度：P1 数据错误或流程阻断 / P2 可绕过 / P3 体验问题
```

`report.md` 开头必须写明：跑了哪些层、哪些场景被跳过及原因、真实模型调用次数（T1/T2 必须为 0）、未覆盖的部分（T4 以外的 Unity 内容）。

## 8. 维护规则

- 新增前端交互、API 或研究字段时，同步在第 5 节新增或修改场景；修复 bug 时补一个能复现该 bug 的场景 ID。
- 后续逐步为关键控件加 `data-testid`（不改变可见 UI），以减少 agent 对双语文本的依赖。属于前端改动，单独提交。
- Mock 的指纹表由单元测试保护；`docs/REPLY_RELIABILITY.md` 中的契约发生变化时，同步更新 Mock 的默认回复与故障场景。

## 9. 实施状态

| 项 | 状态 |
| --- | --- |
| 隔离服务、Mock LLM、替身宿主、Unity 替身 CLI、判定器、脚本化探针 | 已实现（2026-11-30） |
| Mock 契约测试（常规 pytest） | 已实现 |
| 在浏览器中验证：Demo 主路径、替身宿主中的正式入场、草稿重生成往返 | 已手动验证（2026-11-30） |
| 场景逐条执行与 `results.jsonl` / `report.md` 汇总 | 由 agent 按本文第 5–7 节执行 |
| 关键控件加 `data-testid` | 未做（前端改动，另行提交） |
