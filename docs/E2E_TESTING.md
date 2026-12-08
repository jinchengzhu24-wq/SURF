# SURF 真实浏览器 E2E 测试设计

> 状态：harness（`tests/e2e_browser/`）自 2026-11-30 起可用；本文最后一次与代码核对是 2026-12-07（`24e2e5c`）。
> 分工：本文定义测试目标、分层、场景与判定规则；**怎么跑**（命令、参数、文件位置、环境限制）只写在[运行手册](../tests/e2e_browser/README.md)里，本文不重复。
> 适用对象：在真实浏览器中执行测试的 AI agent（使用内置浏览器或 Playwright MCP），以及审核结果的研究者。

## 1. 目标与原则

1. **把用户的手工回归降到"只看 agent 报告 + 少量 Unity 实机确认"。** agent 在真实浏览器中操作真实前端，后端是真实的 FastAPI 进程和真实的 SQLite 数据库；只有外部模型和 Unity C# 运行时可以被替身取代。
2. **默认零付费调用。** 遵守 AGENTS.md 的 "Routine regression … zero paid model calls"：T0–T2、T4 使用本地 Mock LLM；T3、T6 调用真实模型，每次都需要用户在当次请求中明确授权，并设定调用预算。
3. **每个判定都有机器可查的依据。** 浏览器里看到的现象，必须同时用 API 响应、数据库不变量、服务端日志和浏览器控制台中的至少一项交叉验证。只有页面截图不算通过。
4. **隔离。** 使用临时数据目录、临时端口和合成数据，绝不连接 `server/data/sokoban.sqlite3` 或生产环境（T5 只读冒烟除外，而且需要授权）。见 4.5 节的硬规则。
5. **分工：md 写判断，py 写机械动作。**
   - 场景剧本、判定标准和报告格式写在 md 中，由 agent 阅读后在浏览器里执行并作出判断；
   - 环境启动、Mock、Unity 替身和数据库不变量检查写成 py，保证每次运行条件相同、结果可复现。
   - 不写纯 Playwright 脚本作为主体，原因是：前端几乎没有 `data-testid`，界面中英双语，脚本选择器会很脆弱，而且脚本发现不了视觉和体验类 bug。

## 2. 测试分层

| 层 | 名称 | 模型 | Unity | 成本 | 何时跑 |
| --- | --- | --- | --- | --- | --- |
| T0 | 环境预检 | Mock | 替身 | 0 | 每次运行开始 |
| T1 | 离线全功能 | Mock（脚本化正常回复） | 替身宿主 | 0 | 每次改动前端、后端或协议后 |
| T2 | 故障注入 | Mock（`hang`、`http:<状态码>`、坏 JSON、违反 schema、空回复、慢响应） | 替身宿主 | 0 | 改动对话、恢复、幂等、错误处理后 |
| T3 | 真实模型冒烟 | 真实 Kimi / DeepSeek，预算 ≤ 20 次调用 | 替身宿主，仅 Demo 会话 | 付费 | 改动 prompt、schema 或模型配置后；需授权 |
| T4 | 真实 WebGL 冒烟 | Mock | 真实 `WebGLBuild/`，按截图坐标操作 | 0 | 重新构建 WebGL 后 |
| T5 | 线上只读冒烟 | 不调用 | 线上构建 | 0 | 部署后；需授权，不写入任何数据 |
| T6 | 新手全流程真实模型 E2E | 真实 Kimi / DeepSeek，按授权设预算（参考：约 2 场完整双人匹配） | 替身宿主（共创与 HTTP 部分），和/或真实 `WebGLBuild/`（Unity 画面部分） | 付费 | 真实用户测试前、大改交互或模型行为后；需授权 |

T3 只回答"真实模型还能不能结构正确地走通"；T6 回答"一个第一次来的普通参与者能不能顺利走完、等待和回复是否可以接受"，以体验问题为主要产出（见 5.11 节）。

## 3. 被测范围清单

| 面 | 入口 | 驱动方式 |
| --- | --- | --- |
| 共创工作台 | `/cocreation/`：Demo 模式直接打开；正式模式经 `/game/` 宿主 iframe 打开 | 浏览器 DOM |
| 问卷 | `/survey/?type=pre\|post`：standalone 模式，以及带 Unity 隐藏参数的正式模式；`GET /survey-submission-status` 提交核验 | 浏览器 DOM + HTTP |
| 研究看板 | `/frontend/`（Matches & Sessions、Survey Analytics、导出、删除） | 浏览器 DOM，下载文件交给 py 校验 |
| 玩家指南 | `/tutorial/`（30 秒像素剧场演示） | 浏览器 DOM，并在多种视口下检查 |
| WebGL 桥接 | `/game/` 中的 `sokoban-bridge.js`（协议 v5、iframe 宿主、大厅房间码浮层、看板密码门） | 替身宿主页面（T1/T2）；真实构建（T4/T6） |
| 在线房间、DG、研究记录 | `/online/*`、`/dg/*`、`/generate-level-plan`、`/record-*` | Unity 替身 CLI 按 Unity 的真实调用顺序发 HTTP 请求 |
| 后端横切面 | 错误包络、幂等、事务、模型隔离、日志脱敏、导出一致性、事件循环响应性 | 判定器（部分）+ agent 核对（见 4.4 节） |

**不在自动化范围内，仍需人工**：Unity Game view 里的排版和像素字体、真实键盘操作 Unity 关卡的手感、30 秒挑战计时的观感、Unity 刷新恢复（`OnlineMatchRecovery`）的实际表现。T4 只做"能加载、能握手、主要按钮可达"一类的冒烟检查。

## 4. 测试环境（harness）

harness 由以下部件组成，文件位置、命令和参数见[运行手册](../tests/e2e_browser/README.md)：

| 部件 | 作用 |
| --- | --- |
| 隔离服务（`stack`） | 以子进程启动真实 `server.main:create_app`，只通过环境变量注入：独立数据目录与 SQLite、随机端口、随机 `TOKEN_SECRET` 与删除密码、指向 Mock 的模型地址、本地 `ALLOWED_ORIGINS` 与公开地址。**不修改任何生产代码。** 场景参数（如 `COCREATION_DEADLINE_SECONDS`）用 `--env` 传入。`web/dist` 比源码旧时拒绝启动。 |
| Mock LLM | OpenAI 兼容接口，DeepSeek 与 Kimi 分走不同路径前缀以检查隔离；按请求中的 JSON Schema 顶层键识别 15 类任务；默认回复读取 prompt 中的真实地图和用户原话，保证合法且通过 grounding；提供一次性故障或指定回复的控制接口和请求日志。 |
| Unity 替身宿主（`/game/`） | 用真实 WebGL 模板（`Assets/WebGLTemplates/SokobanPixel/`）和真实 `sokoban-bridge.js` 渲染宿主页，只把 Unity loader 换成桩；右上角面板模拟 Unity 对试玩和草稿重生成请求的各种结果。除 Unity C# 运行时外，从桥接、iframe、postMessage、origin 校验到后端都是生产代码。 |
| Unity 替身 CLI（`standin`） | 按 Unity 的真实请求顺序完成建房、加入、准备、DG、草稿、正式会话、挑战、结果、问卷链接。调用顺序以 `tests/e2e/test_two_player_formal_flow.py` 为蓝本，并与 `Assets/Scripts/Online/*.cs` 核对。 |
| 判定器（`oracles`） | 场景前快照、场景后检查、`/health` 响应性采样，见 4.4 节。 |
| 脚本化探针（`probe`） | 用 HTTP 走完一轮 Demo 共创，mock 下做快速回归，live 下观察真实模型的重试、耗时和回复质量。 |
| Mock 契约测试 | `tests/e2e_browser/test_mock_llm_contract.py` 属于常规 pytest：把 Mock 回复器接到真实应用上跑 DG、Policy 2、质疑、人工编辑审查、翻译等流程，要求每次模型调用一次通过。服务端 schema 或 prompt 变化导致 Mock 失效时，它会先失败。 |

### 4.1 Mock 的默认回复规则

- 路由回复中的 `evidenceSpan` 从最后一条用户消息里截取；聊天回复不带坐标链接。
- 墙和水的坐标从当前 Stage 中选取，外壳判定直接调用服务端的 `outer_shell()`；修订计划不设焦点，候选重复时服务端的 beam search 能找到其他格子。
- 快捷方向（`presetDirection`）话题直接复制服务端给出的两个已验证选项。
- 回复生成后按请求中的 schema 修正：整数收进 min/max 范围，枚举换成合法值，删除未声明的键。

### 4.2 Mock 故障能力与已知缺口

可注入：`http:<状态码>`、`bad_json`、`schema_violation`、`empty`、`slow:<秒>`、`hang`（超过客户端超时），可按任务或 `*`、按次数（`times`）、按提供方排队。

**目前不能模拟**（相关场景标为 `blocked`，补齐 harness 后再执行）：

- 带 `Retry-After` 头的 429（服务端会按它等待，最多 8 秒）；
- 配额耗尽类 429（错误体 `type` 为 `insufficient_quota` 等，服务端应判为不可重试的 `UPSTREAM_QUOTA_EXHAUSTED`）。

### 4.3 替身宿主面板

- 工作台发起试玩时，面板提供 complete / abandon / load failed / sync failed；
- 工作台发起重生成时，面板提供 complete / fail / ignore（ignore 用于测试超时）；
- 面板下方记录 Unity 收到的全部 `SendMessage` 调用。

### 4.4 判定器

每个场景开始前 `oracles snapshot`，结束后 `oracles check --scenario <ID>`，结果写入 `runs/<runId>/oracles.jsonl`。

**`oracles check` 自动检查：**

| 检查 | 判定为失败的条件 |
| --- | --- |
| 服务端日志 | 出现 `Unhandled request error` 或 Traceback；5xx 数量超出 `--expect-5xx` |
| 脱敏 | 服务端日志或匹配导出中出现任一测试密钥（live 模式下还检查真实密钥） |
| Stage 不变量 | 任一 `level_versions` 不合法或不可解（12×10、符号、外壳封闭）；父版本缺失；`current_version_id` 不属于该会话；AI 来源的版本相对父版本改动了墙和水以外的格子 |
| 幂等 | 有幂等键卡在 `in_progress` 超过阈值 |
| 问卷 | 同一 `responseId` 入库多条 |
| 审计 | `audit_events` 行数比快照少 |
| 模型隔离（mock 模式） | DG 任务以外的请求发到 DeepSeek，或反之；请求用了另一提供方的密钥；共创 prompt 中出现 DG 专属字段；出现无法识别的 schema |
| 研究数据 | `standalone` 问卷或 Demo 会话出现在 `/export/matchmaking-research.jsonl` 中 |

**`oracles probe-health`**：以 4 Hz 采样 `/health`，p95 > 300 ms 即失败（与 `slow:8` 同时运行，防止阻塞事件循环的问题再次出现）。

**判定器不检查、由 agent 在相关场景中手动核对：**

- 错误响应带 `{code, message, retryable, requestId}` 包络，且不是 HTML 错误页；
- API 响应和 CSV/NDJSON 导出中没有密钥或原始 token；
- 看板 JSON、NDJSON 导出与 CSV 三者对同一场次的计数一致；
- 已有 `audit_events` 行没有被修改（只比较了行数）；
- 删除后 `study_records` 没有减少（Option A）。

### 4.5 硬规则

- **不要在 Unity Editor 的 Play 模式里跑任何联网流程。** 在 WebGL 以外，`PublicEndpointResolver` 会回退到生产地址 `https://sokobanaidemo.top`，测试房间和问卷会写进正式研究数据库。Editor 和 Game view 只用于静态布局检查。
- 真实 `WebGLBuild/` 从页面 origin 解析后端，所以只能用本地隔离服务提供 `/game/` 来跑 T4/T6，做法见运行手册。
- live 模式只在用户当次授权时使用，报告写明调用次数；不要在聊天、报告或 `AI_Exchange/` 中写入 `run.json` 里的测试密钥、`.env` 的值或像真实参与者的自由文本。

## 5. 场景目录

ID 前缀：`E` 环境，`C` 共创，`S` 问卷，`D` 看板，`T` 指南，`B` 桥接，`R` 房间与研究流程，`F` 故障注入，`X` 跨端与回归疑点，`L` 真实模型冒烟，`U` 新手全流程。每个场景都要运行 4.4 节的判定，表中"判定"一列只写该场景特有的检查。

### 5.1 T0 环境预检

| ID | 步骤 | 判定 |
| --- | --- | --- |
| E-01 | `stack up` | `/health`、`/ready` 返回 200；`/frontend/`、`/cocreation/`、`/survey/`、`/tutorial/`、`/game/` 返回 200 且入口页带 `Cache-Control: no-cache`；`web/dist` 不比源码旧 |
| E-02 | 打开 `standin host-url` 生成的链接 | 替身宿主加载完成，工作台在 iframe 中打开且没有出现拦截状态；控制台无错误 |
| E-03 | 读取 Mock 请求日志 | Mock 可达；日志为空 |

### 5.2 共创工作台（T1）

| ID | 场景 | 关键步骤 | 判定 |
| --- | --- | --- | --- |
| C-01 | Demo 创建与语言 | 打开 `/cocreation/`，分别选择中文和英文，进入 Demo 预览 | 预览中显示 12×10 地图；未锁定语言前不启动计时；`design_sessions.is_demo = 1` |
| C-02 | 正式入场 | 用 `standin` 创建房间和正式会话，在替身宿主中打开工作台 | 握手成功，不出现拦截状态；进入前预览不写 Stage；点击进入后生成 Stage 1，`deadline_at` 约等于进入时间加 1200 秒 |
| C-03 | 入场前重生成 | 正式入场页点击重生成；面板依次选 complete、fail、ignore（超时） | 成功时替换候选；fail 和超时时保留旧候选，并显示提示；`draft_regenerations` 进入终态 |
| C-04 | 普通对话 | 发送 3 条消息（中英各一，加一条 4000 字边界消息） | 回复依次出现；超长消息被拒绝并有提示；刷新后对话完整；同一幂等键重放时不产生新的 LLM 调用（查 Mock 日志） |
| C-05 | 人工编辑与保存 | 用调色板改墙、改水（含墙正下方放水），保存；再故意做一个不可解或外框不封闭的编辑后保存 | 合法编辑生成 `human_edit` 版本；不可解或 `OPEN_OUTER_WALL` 编辑被拒绝，提示可读，不产生新版本；未保存的编辑刷新后能从本地快照恢复 |
| C-06 | Policy 2 自由描述到紫卡采纳 | 打开"AI 方案"菜单选"其他想法"，描述修改，出现 A/B 选择卡，选择后得到提案卡，采纳 | 交付的第一张卡对应所选分支；新版本只改动墙或水；父链正确；拒绝和"换一个"分支各测一次；取消发现后状态复位；卡片和取舍说明里没有内部用语或用户原话回显 |
| C-07 | 质疑闭环 | 对提案发起质疑，选"否，重做"，再采纳 | `revision_challenges` 的状态流转正确；不出现重复卡片 |
| C-08 | 历史 Stage | 选择旧版本：只读聊天、试玩、恢复、直接定稿 | 恢复时创建新的子版本，并记录恢复来源；历史版本不可编辑 |
| C-09 | 试玩 | 对当前版本和历史版本各试玩一次（完成）、一次（中途放弃） | `play_attempts` 依次记录 loaded、started、moves、completed 或 abandoned；返回工作台后，返回提示正确 |
| C-10 | 定稿与意图 | 打开定稿弹窗，填写意图并确认 | 会话完成；`online_room_events` 中有 `final` 事件且 rows 一致；integration API 返回最终 rows 和意图 |
| C-11 | 翻译 | 切换界面语言，触发历史消息翻译 | 两种语言的界面文案完整，没有漏翻的 key 名；翻译失败时有可重试的提示 |
| C-12 | 截止期限 | 设置 `COCREATION_DEADLINE_SECONDS=90`，等待到期 | 到期后聊天、编辑、保存、恢复、试玩和方案操作全部锁定，只剩定稿；当前合法且可解的未保存草稿可以原子保存为最终 `human_edit` |
| C-13 | 双人并行 | P1、P2 使用两个独立的浏览器上下文同时共创 | 两人的数据互不串扰；房间事件按 slot 分开 |
| C-14 | 刷新与多标签 | 工作中刷新页面；用第二个标签页打开同一会话 | 状态可以恢复；并发保存时一方收到 `VERSION_CONFLICT`，提示可读，不丢数据 |
| C-15 | 快捷方向菜单 | 点"AI 方案"打开菜单：鼠标点选、方向键/Home/End/Esc、点击外部关闭；依次选"变简单""变难""更开阔""更逼仄"；"其他想法"开关自由描述模式 | 菜单 5 项，禁用条件与原方案开关相同；方向项不调用需求模型（查 Mock 日志无 `revision_requirements`），直接得到 A/B 选项；"变难/变简单"采纳后最少步数确实按方向变化；没有可用策略时显示 `directions_exhausted` 提示且不调用模型；审计 `proposal_request_requested` 记录 `entry=preset` 与方向；用 API 发送不带 `requestProposal` 的 `presetDirection` 时返回 400 `INVALID_PRESET_DIRECTION`，取值不在 easier/harder/roomier/cramped 内时被请求校验拒绝 |
| C-16 | 外墙隔断可编辑 | 在带内部隔断墙（连着外墙）的 Stage 上请求移除该隔断 | 提案可以移除隔断墙；画布外缘和接触外部空白的外轮廓墙始终不被改动 |
| C-17 | 狐狸桌宠交互与状态联动 | 进入工作台确认顶栏桌宠开关默认开启且 Landing 页不显示；拖动狐狸并松手；隐藏再重新显示；发送消息等待回复并注入一次不可重试失败 | 仅在工作台显示；拖拽后受重力下落并有边界轻弹与底边滑动阻力；关闭再打开开关时保留原坐标与正在进行的跑步/冷却状态；思考期每 4 圈跑步后待机 4 秒循环，收到回复物理跳跃一次，最终失败时切换流汗微晃 2.2 秒 |

### 5.3 问卷（T1）

| ID | 场景 | 判定 |
| --- | --- | --- |
| S-01 | standalone 赛前问卷：中英各填一遍 | 6 道必填题，漏填时阻止提交并定位到该题；`entrySource = "standalone"`；不出现在匹配导出中 |
| S-02 | Unity 赛前问卷（带 `source=unity&studySessionId=…`） | 隐藏参数不显示为表单项；`entrySource = "unity_matchmaking"`；按 `studySessionId` 关联到对应场次 |
| S-03 | 赛后问卷：`opponent_relationship = stranger` | 显示 20 题，6 道关系题被跳过；选择非陌生人时显示 26 题 |
| S-04 | 重复提交与断网 | 双击提交、提交后刷新；提交时注入失败 | 只入库一条（`responseId` 去重）；正式模式下 `localStorage` 防重生效；失败后可以重试 |
| S-05 | `participant_code` 回填 | URL 不带 `participantId` 时，顶层 `participantId` 等于去除首尾空格后的 `participant_code`；URL 带参数时以 URL 为准 |
| S-06 | 手机视口（375×812） | 李克特量表可以点选，不出现横向滚动，文字不被截断 |
| S-07 | 提交核验接口：提交前后分别调用 `GET /survey-submission-status`（赛前按 `studySessionId`，赛后同时带 `studySessionId` 与 `matchId`） | 只返回 `submitted` 布尔值，不含任何作答内容；standalone 提交不算数；赛后缺 `matchId` 返回 400 `MATCH_ID_REQUIRED`，`matchId` 不符时返回未提交 |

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
| T-01 | `/tutorial/` 像素剧场 | 自动播放约 30 秒的演示；章节条可跳转，倍速在 0.75/1/1.25 间切换，可暂停；流程总览弹窗能打开和关闭（打开时暂停）；默认中文，`?lang=en` 切英文且文案完整；静音开关有效；1920、1366、768、375 四种宽度下都不溢出；旧 PDF 地址 307 跳转到 `/tutorial/` |
| B-01 | origin 白名单 | 从另一个端口的页面向宿主 postMessage | 消息被忽略；`null` origin 被拒绝 |
| B-02 | 握手恢复 | 在替身宿主中强制重载 iframe | 握手重新建立；同一 Stage 未保存的编辑可以恢复 |
| B-03 | 大厅浮层与看板密码门 | 调用 `SokobanSetLobbyOverlayVisible`、`SetLobbyRoomCode` 等导出函数；打开看板门并输入错误和正确密码 | 生成的房间码只读、可选中；加入码粘贴后归一化为 6 位；密码正确时新开标签页进入 `/frontend/` |

### 5.6 房间与完整研究流程（T1，以 API 为主，浏览器负责共创和问卷部分）

| ID | 场景 | 判定 |
| --- | --- | --- |
| R-01 | **黄金路径**：赛前问卷 → 建房、加入、准备 → DG → 草稿 → P1 和 P2 共创到定稿 → 双方挑战 → 结果（一方完成，一方 `timed_out`）→ 赛后问卷 | 每一步的房间状态正确；看板和导出中能完整还原整场；全部判定通过 |
| R-02 | 错误房间码、房间已满、无效 token、离开后再查询 | 分别返回 400、409 或 404、401，均带错误包络 |
| R-03 | 不可解或格式错误的挑战地图 | 返回 400，房间状态不变 |
| R-04 | 重复提交结果或挑战 | 幂等，或返回明确的 409；不产生重复事件 |
| R-05 | 房间过期（`ONLINE_ROOM_TTL_SECONDS=20`、`ROOM_REAPER_INTERVAL_SECONDS=5`） | 房间被回收，写入 `room_expired` 事件；有活跃共创会话的房间不被回收 |

### 5.7 故障注入（T2，通过 Mock 控制接口触发）

| ID | 注入方式 | 判定 |
| --- | --- | --- |
| F-01 | `turn_routing` 注入 `hang` ×2 | 路由在约 20 秒内放弃，本轮改由普通对话回复（审计记 `routingFallback`）；不出现固定模板回复，不出现 5xx |
| F-02 | `ordinary_chat` 注入 `http:500` 或 `http:429` ×2 | 服务端在重试前退避（日志 `Structured LLM attempt failed` 之间有 1/2/4 秒间隔），最终交付回复；若注入次数耗尽重试预算，前端用同一幂等键自动重发（最长 3 分钟），显示已等待时长和取消按钮，之后可手动重试；幂等键在失败后被释放 |
| F-03 | `map_operations` 返回违反 schema 的内容 | 走 beam search 兜底，仍然得到合法提案 |
| F-04 | `binary_discovery` 返回 `bad_json` 直到预算耗尽 | 显示 `proposal_search_exhausted` 或可重试状态；话题状态不残留 |
| F-05 | `stage_opening` 持续失败 | 首次失败即显示可读提示和重试按钮；后台按 2/4/8/16/32 秒再试 5 次后提示评审不可用，且不再阻止定稿；手动重试复用幂等键并恢复重试预算；生成 `component_recovery_tasks` |
| F-06 | `translation_verification` 失败 | 原文保留，提示可读 |
| F-07 | DG 汇总失败 | 返回 200；`X-DG-Guide-Source` 不为 `llm`；返回中立的备用文案 |
| F-08 | 任一任务 `slow:8` | `probe-health` 通过；另一名玩家的房间轮询不受影响 |
| F-09 | 请求处理中被中止（浏览器在请求进行中关闭标签页） | 5 秒后幂等键不再是 `in_progress`；重新打开后可以继续 |
| F-10 | 上游过载：60 秒内让两个不同请求都收到 `http:503` | 之后的调用总时长被限制在约 30 秒且不再在调用内重试；任一正常响应或安静一段时间后恢复正常预算 |
| F-11 | 带 `Retry-After` 的 429；配额耗尽 429 | 前者按头部等待（≤ 8 秒）；后者判为不可重试的 `UPSTREAM_QUOTA_EXHAUSTED`。**目前 `blocked`：Mock 不支持（见 4.2 节）** |

### 5.8 跨端与已知疑点（T1，带回归性质）

| ID | 场景 | 说明 |
| --- | --- | --- |
| X-01 | **同一浏览器打开多个会话**（2026-11-30 已修复，作为回归检查） | 依次打开 Demo、正式会话 A、正式会话 B，再回到每个标签页操作：都应返回 200。每个会话使用独立的 cookie `sokoban_cocreation_access_<sessionId>`。另检查：会话已删除或 token 不匹配的 cookie，会在下一次 `browser-access` 时被清除。 |
| X-02 | 双人每秒轮询下的写事务频率 | 房间轮询应只用一次写事务；测量频率作为回归依据。 |
| X-03 | 视口矩阵 | 1920×1080、1366×768、1280×720 下，宿主内的工作台没有元素重叠或被截断；1366×768 下保存按钮和意图输入框可达。 |

### 5.9 T3 真实模型冒烟（需授权，每次运行 ≤ 20 次调用）

仅使用 Demo 会话：

- L-01 DG 汇总与蓝图规划各调用 1 次；
- L-02 普通对话 2 轮；
- L-03 完整走一遍 Policy 2：一次快捷方向、一次自由描述，到紫卡采纳；
- L-04 质疑闭环；
- L-05 翻译。

判定：结构通过；回复语言与界面一致；不出现坐标幻觉（grounding 检查）；语义由 agent 打分并写明理由；记录调用次数和耗时。结果只作为"观察到的模型行为"报告，不作为通过或失败的硬性标准。

### 5.10 T4 真实 WebGL 冒烟

用真实 `WebGLBuild/` 启动本地隔离服务，按截图坐标操作：加载进度完成 → 菜单 → How to play 打开 `/tutorial/` → 进入大厅时房间码浮层与画布对齐 → DATA DASHBOARD 密码门可用。完整的游戏流程仍由人工在 Game view 中验收（见 AGENTS.md 的 Unity authoring 一节）。

### 5.11 T6 新手全流程真实模型 E2E（需授权）

**人设**（判断每个画面时都保持在人设里）：第一次参加、没听说过这个项目、很少玩游戏、不知道推箱子规则也不知道方向键能移动角色、英文界面读得慢、不懂 "Stage""DG""proposal" 是什么、不会打开开发者工具、卡住超过 30 秒就放弃或求助。每个画面都问："这个人知道下一步做什么吗？这段等待能接受吗？"

**分工**：共创工作台和 HTTP 部分用 `stack up --llm live` + 替身宿主；Unity 画面部分（菜单、大厅、DG、挑战、结果）用真实 `WebGLBuild/` + 本地隔离服务，按截图坐标操作。两部分可以由不同 agent 在不同机器上执行。

**场景**（每次等待都记录"操作 → 看到结果"的耗时；每个新画面在 1920×1080 截图，U-03/U-07 另加 1366×768）：

| ID | 步骤 | 关注点 |
| --- | --- | --- |
| U-01 | 加载 `/game/` → 菜单 | 加载耗时和进度反馈；第一步点哪里是否明显；How to play 打开的指南能否教会非玩家操作和目标 |
| U-02 | 从 Unity 打开赛前问卷 | 新标签页能打开（弹窗拦截？）；隐藏参数不显示；提交后新手是否知道回到游戏标签页，游戏是否放行（没有绕过、没有死路） |
| U-03 | 大厅：P1 建房，P2 加入 | 房间码浮层与画布对齐、可选中复制；P2 粘贴或输入后归一化为 6 位；错误码、满房提示可读；准备流程清楚 |
| U-04 | Match_Briefing | 新手是否理解任务（设计关卡、对手来玩、30 秒挑战） |
| U-05 | DG 四道题 → 反馈 | 不懂推箱子也能看懂题目；有等待状态；**从答题到反馈的耗时**；反馈约 2–3 句英文、像伙伴、不离谱、不被截断；两项建议可编辑且含义清楚 |
| U-06 | DG_Level / 首版生成 | 生成等待和进度；首版看起来能玩 |
| U-07 | CoCreation_Entry → 工作台 iframe | 预览可读；重生成的等待和结果（或失败时保留旧图并提示）；进入后不出现拦截；1920/1366/1280 下无重叠或截断；新手在这个尺寸下能用工作台 |
| U-08 | 从工作台在真实 Unity 中试玩 | 操作方式能被发现（方向键/WASD、重开）；能返回工作台且状态完好 |
| U-09 | 定稿 + 意图 → Challenge_Waiting | 定稿弹窗能看懂；先完成的一方在对手还在设计时（最长 20 分钟）是否清楚自己要等待 |
| U-10 | Online_Level 30 秒挑战 | 获得控制后才开始计时；一方完成，另一方超时；超时面板可读 |
| U-11 | Match_Result | 双方结果、移动数、设计意图都显示；继续按钮进入赛后问卷 |
| U-12 | 赛后问卷 | 带场次参数打开；`stranger` 显示 20 题，其他 26 题；提交后返回菜单 |
| U-13 | 新手常见失误 | 共创中和等待对手时刷新 `/game/`；提交前关闭问卷标签页；双击按钮——记录哪些能恢复 |

**交叉核对**：`server.log` 中的 `Structured LLM attempt failed`（被迫重试）和任何 4xx/5xx/Traceback；跑完后用 `python -m server.tools.reliability_report <run 的 sqlite> --since <开始时间> --format text` 统计每类任务的首次成功率。指标不合理时（例如每次调用都重试）要明确指出，不能只报"通过"。

**需要标出的阈值**：超过 15 秒没有可见进度；任一步超过 45 秒；任何需要手动重试的步骤；任何关于地图说错、语言不对、或新手会觉得困惑/居高临下的模型文字。

**报告**：按第 7 节格式，按 P1（流程阻断或数据错误）→ P2（有绕过办法，或长等待、被迫重试）→ P3（打磨与清晰度）分组；写明模型模式、大致真实调用次数、视口、未覆盖的部分。

## 6. agent 执行规程

1. **开始**：按运行手册启动隔离服务，读取 `run.json`（端口、run_id、测试密码的位置）。不要在聊天中复述密码或 token。
2. **每个场景**：
   1. 调用 `oracles snapshot`；
   2. 如场景需要，通过 Mock 控制接口排队故障或回复；
   3. 在浏览器中操作，读取页面时优先用可访问性树和文本，截图只用于视觉判断；
   4. 读取浏览器控制台和网络请求；
   5. 调用 `oracles check --scenario <ID>`，并完成 4.4 节中需要 agent 手动核对的项；
   6. 写一行结果到 `runs/<run_id>/results.jsonl`。
3. **定位元素**：优先按 role 和可访问名称定位，其次按可见文本（注意当前界面语言）。不要依赖 CSS 类名。正式会话的工作台在 `/game/` 的 iframe 里，可访问性树看不到其中的控件，需要先截图再按坐标点击；只有替身面板可以用 `find`。
4. **两名玩家**：P1 和 P2 默认使用两个独立的浏览器上下文，以贴近真实部署；X-01 专门测同一浏览器多会话。只测单人时，另一方用 `standin` 代替。
5. **失败处理**：同一步骤只重试一次。如果重试后通过，标为 `flaky` 并保留两次的证据。不要为了让测试通过而修改代码、配置或数据库。harness 自身的限制（见运行手册"已知限制"）记为 harness 问题，不算产品 bug。
6. **结束**：停止隔离服务，然后汇总 `report.md`。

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

`report.md` 开头必须写明：跑了哪些层、哪些场景被跳过或 `blocked` 及原因、真实模型调用次数（T0–T2、T4 必须为 0）、未覆盖的部分（例如 Unity 运行时、Game view）。

## 8. 维护规则

- 新增或改变前端交互、失败处理、API 或研究字段时，同一提交内在第 5 节新增或修改场景；修复 bug 时补一个能复现该 bug 的场景 ID（AGENTS.md "Verification and reporting" 一节的文档同步要求）。
- harness 的命令、参数、文件位置只在运行手册里维护；本文只写部件职责和判定含义，不写源码行号。
- Mock 的任务识别表由 Mock 契约测试保护；`docs/REPLY_RELIABILITY.md` 中的契约发生变化时，同步更新 Mock 的默认回复与故障场景。
- 后续逐步为关键控件加 `data-testid`（不改变可见 UI），以减少 agent 对双语文本的依赖。属于前端改动，单独提交。

## 9. 实施状态

| 项 | 状态 |
| --- | --- |
| 隔离服务、Mock LLM、替身宿主、Unity 替身 CLI、判定器、脚本化探针 | 已实现（2026-11-30） |
| Mock 契约测试（常规 pytest） | 已实现；快捷方向话题已覆盖（2026-12-05） |
| 浏览器验证：Demo 主路径、替身宿主中的正式入场、草稿重生成往返 | 已手动验证（2026-11-30） |
| live 探针抽测 | 已执行（2026-12-01） |
| T6 新手全流程：替身宿主 + 真实模型 | 已执行（2026-12-02/03，发现的 L14–L22 问题已修复） |
| T6 新手全流程：真实 WebGL + 真实模型（Unity 画面） | 已执行（2026-12-03） |
| Mock 支持 `Retry-After` 和配额耗尽类 429（F-11） | 未做 |
| 探针支持多轮 A/B 提问和快捷方向 | 未做 |
| 关键控件加 `data-testid` | 未做（前端改动，另行提交） |
