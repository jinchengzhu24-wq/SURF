# 浏览器 E2E 运行手册（给 agent）

测试设计、分层与完整场景目录见 [docs/E2E_TESTING.md](../../docs/E2E_TESTING.md)。本文只写**怎么跑**。

下面的命令以 Linux/macOS 为例。Windows 上把 `python` 换成 `.\.venv\Scripts\python.exe`，命令行参数不变。

## 0. 前提

- 前端已构建且不旧于源码：`npm --prefix web run build`。如果 `stack up` 报 `older than web sources`，先重新构建。
- 在仓库根目录执行所有命令。
- 默认使用 mock 模型，**零付费调用**。只有用户在当次请求里明确授权时，才使用 `--llm live`。
- **Linux 上的已知限制**：仓库里的 `.venv` 和 `web/node_modules` 可能是在 Windows 上建的，Linux 用不了。这时在会话的临时目录另建一个 Python 3.12 虚拟环境（`pip install -e ".[dev]"`）来运行 harness；前端无法在本机重新构建时，把与源码一致的 `web/dist` 构建产物复制到临时目录，用 `--static-dir <dir>` 指定，并在报告里写明 UI 用的是哪份构建。

## 1. 启动与停止

```bash
python -m tests.e2e_browser.harness.stack up              # mock 模型
python -m tests.e2e_browser.harness.stack up --llm live   # 真实模型（需授权）
python -m tests.e2e_browser.harness.stack up --env COCREATION_DEADLINE_SECONDS=90   # 场景参数
python -m tests.e2e_browser.harness.stack status
python -m tests.e2e_browser.harness.stack down
```

- 每次 `up` 都会新建 `tests/e2e_browser/runs/<runId>/`（已加入 `.gitignore`）。目录里有独立的 SQLite 库、`server.log`、`mock.log`，以及包含测试密钥的 `run.json`。**不要把 `run.json` 里的密钥写进聊天。**
- 终端只打印 URL 和端口。浏览器入口在 `status` 输出的 `urls` 字段里。
- 前端产物不在 `web/dist` 时，用 `--static-dir <dir>` 指定。
- live 模式沿用根目录 `.env` 里的模型配置；mock 模式下所有模型密钥都换成每次运行随机生成的假值。

## 2. 两种进入共创的方式

| 场景 | 做法 |
| --- | --- |
| Demo 会话 | 浏览器直接打开 `urls.cocreation` |
| 正式会话（嵌在 `/game/` 宿主里） | `standin match` → `standin formal --player 1` → `standin host-url --player 1`，在浏览器中打开返回的 `openInBrowser` |

`/game/` 是**替身宿主**：真实的 WebGL 模板加真实的 `sokoban-bridge.js`，只有 Unity 运行时是假的。右上角有一个 "E2E Unity stand-in" 面板：

- 工作台发起试玩时，面板显示 `Play: complete / abandon / load failed / sync failed`，选哪个就模拟哪种结果；
- 工作台发起重生成时，面板显示 `Regenerate: complete / fail / ignore`；
- 面板下方的列表记录 Unity 收到的全部 `SendMessage` 调用。

Unity 侧的其余步骤用 `standin` 命令完成：

```bash
python -m tests.e2e_browser.harness.standin match [--language en|zh-CN]   # 建房、加入、准备、DG、草稿
python -m tests.e2e_browser.harness.standin formal --player 2
python -m tests.e2e_browser.harness.standin challenge --player 1            # 定稿后提交挑战
python -m tests.e2e_browser.harness.standin result --player 2 --outcome timed_out
python -m tests.e2e_browser.harness.standin survey-url --phase post --player 1
python -m tests.e2e_browser.harness.standin room --player 1
```

## 3. 浏览器操作要点（踩过的坑）

1. **先 `find`，拿到引用后再点击。** 不要在同一批操作里一边 `find` 一边使用猜测的 `ref`：点错位置会改动地图，或者把消息发到错误的地方。
2. **iframe 里的内容不在可访问性树中。** 正式会话的工作台嵌在 `/game/` 的 iframe 里，`find` 和 `read_page` 都找不到其中的控件，只能先截图，再按坐标点击。只有替身面板在宿主页面上，可以用 `find`。
3. Demo 会话不在 iframe 里，可以用 `find` 和 `get_page_text`，优先用这两种方式。
4. 界面是中英双语。按可见文本定位前，先确认当前界面语言。
5. 每位玩家默认使用一个独立的浏览器上下文。场景 X-01 专门测同一浏览器多会话的情况。

## 4. 每个场景的判定

```bash
python -m tests.e2e_browser.harness.oracles snapshot                      # 场景开始前
python -m tests.e2e_browser.harness.oracles check --scenario C-06         # 场景结束后
python -m tests.e2e_browser.harness.oracles probe-health --seconds 10     # 与慢请求同时运行
```

`check` 检查以下内容，结果追加写入 `runs/<runId>/oracles.jsonl`：

- 服务端日志：没有未处理的异常、Traceback，以及超出预期数量的 5xx；
- 密钥泄漏：日志和导出文件中不出现任何测试密钥（live 模式下还检查真实密钥）；
- 每个地图版本都合法、可解；
- AI 生成的版本只改动了墙和水；
- 没有卡在 `in_progress` 状态的幂等键；
- 问卷没有重复入库；
- 审计表只追加、不删除；
- 模型隔离（mock 模式）：DeepSeek 只收到 DG 请求，共创 prompt 里没有 DG 字段，密钥没有跨模型使用；
- 匹配导出中不含 standalone 问卷和 Demo 会话。

## 5. 故障注入（mock 模式）

```bash
curl -X POST <mockOrigin>/__mock/next -H 'Content-Type: application/json' \
  -d '{"task":"ordinary_chat","fault":"http:500","times":2}'
```

`fault` 可选：`http:<状态码>`、`bad_json`、`schema_violation`、`empty`、`slow:<秒>`、`hang`（睡过任何客户端超时）。也可以用 `"reply": {...}` 指定一次回复的完整内容。`task` 取 15 类任务名之一（见 `harness/llm_responders.py` 的 `TASKS`），或者用 `*` 匹配任意任务；可选 `"provider": "deepseek"|"kimi"` 和 `"times": n`。

其他控制接口：`GET /__mock/log` 查看所有模型请求（提供方、任务、故障、状态、耗时、密钥是否匹配），`POST /__mock/reset` 清空队列和日志，`GET /__mock/level` 返回一张新的可解 12×10 地图（替身宿主模拟草稿重生成时使用），`GET /__mock/health` 健康检查。

`http:<状态码>` 返回的错误体不带 `type`，也没有 `Retry-After` 头，因此**模拟不了**"按 Retry-After 等待"和"配额耗尽"两种 429（设计文档场景 F-11）。

## 6. 脚本化探针

```bash
python -m tests.e2e_browser.harness.probe --language zh-CN --max-llm-turns 12
```

探针用 HTTP 走完一轮完整的 Demo 共创流程，记录每一步的状态、耗时和回复摘要，结果写入 `runs/<runId>/probe-<lang>.jsonl`。mock 模式下用于快速回归；live 模式下用于观察真实模型的行为（重试、慢步骤、回复质量）。`--max-llm-turns` 限制会调用模型的步骤数。

## 7. 真实 WebGL（T4 / T6 的 Unity 画面部分）

`stack` 的 `/game/` 总是替身宿主。要测真实 Unity 构建，另起一个本地隔离服务，让它直接提供 `WebGLBuild/`（真实构建从页面 origin 解析后端，所以只会访问这个本地服务）。PowerShell，仓库根目录：

```powershell
npm --prefix web run build      # 仅当 web/dist 比源码旧时
$run = "tests/e2e_browser/runs/webgl-$(Get-Date -Format yyyyMMddTHHmmss)"
New-Item -ItemType Directory $run | Out-Null
$env:SOKOBAN_DB_PATH = "$run/sokoban.sqlite3"          # 绝不用 server/data/sokoban.sqlite3
$env:SOKOBAN_WEBGL_BUILD_DIR = "WebGLBuild"
$env:COCREATION_PUBLIC_BASE_URL = "http://127.0.0.1:8100/cocreation"
$env:COCREATION_WEBGL_BASE_URL = "http://127.0.0.1:8100/game/"
$env:ALLOWED_ORIGINS = "http://127.0.0.1:8100"
.\.venv\Scripts\python.exe -m uvicorn server.main:create_app --factory --port 8100 *> "$run/server.log"
```

- 进程环境变量优先于根目录 `.env`，模型密钥来自 `.env`，所以这种方式**调用真实模型**，只在用户授权时使用。端口 8100 避开用户常用的 8000 和 `stack` 的随机端口。
- 两名玩家用两个隔离的浏览器上下文（普通窗口 + 无痕窗口，或两个配置文件），都打开 `http://127.0.0.1:8100/game/`。
- **不要在 Unity Editor 的 Play 模式里跑联网流程**：非 WebGL 环境下会回退到生产地址，把测试数据写进正式研究库。Editor 只做静态布局检查。
- 结束后停止 uvicorn，并用 `python -m server.tools.reliability_report "$run/sokoban.sqlite3" --since <开始时间> --format text` 统计首次成功率。

## 8. 已知限制（harness 问题，不算产品 bug）

- 探针假设一个话题只问一轮 A/B：出现第二轮提问时，它的 `alternative` 步骤会收到 409 `PROPOSAL_CHOICE_REQUIRED`。探针也还不会走快捷方向菜单；需要测这些时，另写临时驱动脚本（可继承 `harness/probe.py` 的 `Probe`），放在会话临时目录，不要提交。
- Mock 不支持 `Retry-After` 和配额耗尽类 429（见第 5 节）。
- 前端几乎没有 `data-testid`，正式会话的工作台在 iframe 里只能按截图坐标操作。

## 9. 报告

按 [docs/E2E_TESTING.md](../../docs/E2E_TESTING.md#7-证据与报告格式) 的格式输出 `results.jsonl` 和 `report.md`，并写明以下内容：

- 使用的模型模式（mock 或 live）；
- 真实模型调用次数；
- 被跳过的场景及原因；
- 没有覆盖的部分（Unity 运行时、Game view 等）。

## 10. 维护

- `tests/e2e_browser/test_mock_llm_contract.py` 属于常规 `pytest`。服务端的 schema 或 prompt 变化导致 mock 回复失效时，这个测试会先失败，需要同步修改 `harness/llm_responders.py`。
- 新增 Unity 侧交互时，同步修改 `harness/fake_host/host-controller.js` 和 `harness/standin.py`。
- 改了 harness 的命令、参数、文件或能力，同一提交内更新本文；补上或去掉"已知限制"时，同步更新设计文档第 9 节的实施状态。
