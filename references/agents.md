# 执行 agent 参数映射

脚本 `scripts/agent_bridge.py` 按本文件构造命令行。执行 agent 与 effort 在初始化时固定并存进 `config.json`，`--agent` / `--effort` 只是单次覆盖。

`references/models.json` 文件保留，但当前不再参与模型选择：脚本不按任何分级挑模型，只在显式传 `--model` 时使用该值，不传就用各 CLI 的默认模型。

已核实版本：mcode 0.7.10 / codex-cli 0.172.0 / claude 2.1.332 / qodercli 1.1.95。

## list：发现与模型探测

`list` 列出本机安装的 agent CLI，固定顺序 **mcode、codex、claude、pi、qoder、codebuddy**，并为已安装项探测可用模型列表。

| agent | supported | 探测命令 | 解析方式 |
|---|---|---|---|
| mcode | 是（可 `run`） | `mcode provider list --json` | JSON `providers[].models`，逐个取模型 id；本机为空数组属正常 |
| codex | 是（可 `run`） | `codex debug models` | JSON `models[].slug`，取 slug 列表 |
| claude | 是（可 `run`） | `claude --help` | `--model` 选项描述里的别名 `fable` / `opus` / `sonnet` |
| pi | **否（仅发现）** | `pi --list-models` | 表格，跳过表头，每行前两列拼成 `provider/model` |
| qoder | 是（可 `run`） | `qoder --list-models` | 跳过首行 `MODEL` 头，其余每行一个模型 |
| codebuddy | **否（仅发现）** | `codebuddy --help` | `--model` 行里 `Currently supported: (...)` 括号内的逗号分隔列表 |

**pi / codebuddy 只做发现与模型探测，`run` 不支持它们**：`run --agent` 只接受 mcode / codex / claude / qoder。

### 输出字段

`list` 向 stdout 输出一个 JSON **数组**，恒定退出 0。每项字段：

| 字段 | 含义 |
|---|---|
| `agent` | agent 名 |
| `installed` | 是否在 PATH 上找到 |
| `path` | 可执行文件绝对路径；未安装为 `null` |
| `supported` | 能否被 `run` 执行；mcode / codex / claude / qoder 为 `true`，pi / codebuddy 为 `false` |
| `models` | 模型 id 数组；未探测、失败或未安装为 `null` |
| `models_source` | 探测用的命令（未安装项也标注来源） |
| `models_error` | 探测失败原因；成功为 `null` |

### 行为约束

- `--no-models`：只做安装检测，**不启动任何子进程**，所有 `models` 为 `null`。
- 仅对已安装项探测；未安装项 `path` 和 `models` 均为 `null`。
- 子进程超时 30 秒；Windows 下 `.cmd` / `.bat` 通过 `cmd.exe /d /c <resolved>` 启动，输出按 UTF-8 + `errors="replace"` 解码，并清理 ANSI 控制符。
- 探测失败、超时、解析失败**不会**让 `list` 失败：该项 `models` 为 `null`，`models_error` 写明原因，其余项照常输出，退出码仍为 0。

## 统一接口

```
agent_bridge.py run [--agent <mcode|codex|claude|qoder>] --brief <file.md> --cwd <dir>
                    [--model <id>] [--effort <low|medium|high>] [--permission <workspace|readonly|full>]
                    [--resume <session_id>] [--timeout <seconds>] [--no-verify-tools] [--dry-run]
agent_bridge.py list [--no-models]
agent_bridge.py status
agent_bridge.py config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>
agent_bridge.py -h
agent_bridge.py run -h
agent_bridge.py list -h
agent_bridge.py status -h
agent_bridge.py config -h
agent_bridge.py config set -h
```

每条命令都支持 `-h` / `--help`，输出 man 风格的纯文本页面：`SYNOPSIS`（调用形式）、`NAME`（一行说明）、`DESCRIPTION`（行为说明）、`OPTIONS`（全部参数）、`EXAMPLES`（调用示例）、`EXIT STATUS`（退出码）、`SEE ALSO`（相关命令与文档）；顶层页面另有 `COMMANDS` 和 `FILES`。参数语义、取值范围和退出码以 `-h` 的输出为准，本文件只作概览，不重复整份帮助文本。

- brief 全文通过 **stdin** 传入，命令行末尾用 `-` 占位（qoder 例外：`-p` 直接读 stdin，命令行里没有位置参数）；长任务书不会撞参数长度上限，也不会在 `ps` 里暴露。
- `--agent` 和 `--effort` 都是**可选**的，缺省时脚本从 `<skill 根目录>/config.json` 读取；两项都取不到时直接报错，不再有兜底默认值。
- `status` 恒定退出 0，stdout 输出 `{"initialized": bool, "path": str, "config": obj|null, "errors": [str]}`；文件缺失、JSON 损坏、缺字段、取值非法都记为 `initialized=false` 并在 `errors` 里说明原因。
- `config set` 的两个参数都必填，取值非法退出码 2 且不写文件；成功时先写同目录临时文件再 `os.replace` 原子落盘，输出 `{"ok": true, "path": ..., "config": {...}}`。
- `--dry-run` 不执行 agent，但**仍会校验** brief、cwd 和 agent 是否已安装。stderr 打印一行可复制的完整命令（末尾带重定向），stdout 打印 JSON（`command` 是数组）。
- `--resume <session_id>` 是可选的：不给就是新会话，给了就在该会话里继续（见「会话复用」）。

## agent / effort 的解析顺序

| 取值 | 顺序（先到先得） |
|---|---|
| agent | 显式 `--agent` > config.json 的 `agent` > 缺失（报错） |
| effort | 显式 `--effort` > config.json 的 `effort` > 缺失（报错） |

- 没有有效 config 且没给 `--agent` / `--effort` 时，run 退出码 2，`error_category` 为 `not_initialized`，message 提示先执行 `config set`。
- `--model` 省略时用 CLI 默认模型；显式传 `--model` 才覆盖，脚本不做任何分级选模型。
- 显式参数齐全时不依赖 config.json：即使配置文件损坏或非法，run 照常执行。

## 权限

| 统一策略 | mcode | codex | claude | qoder |
|---|---|---|---|---|
| `workspace`（默认） | `--permission smart` | `--sandbox workspace-write` | `--permission-mode acceptEdits` + `--allowedTools <验证白名单>` | `--permission-mode accept_edits` |
| `readonly` | **不支持**，退出码 5 | `--sandbox read-only` | `--permission-mode plan` | `--permission-mode default`（print 模式下拒绝写文件） |
| `full` | `--permission full` | `--dangerously-bypass-approvals-and-sandbox` | `--permission-mode bypassPermissions --allow-dangerously-skip-permissions` | `--permission-mode bypass_permissions` |

`full` 必须显式传入，脚本不会自动推断。

claude 的 `--allowedTools` 白名单：`Bash(python3:*), Bash(python:*), Bash(pytest:*), Bash(npm:*), Bash(pnpm:*), Bash(npx:*), Bash(yarn:*), Bash(node:*), Bash(go:*), Bash(cargo:*), Bash(make:*), Bash(git diff:*), Bash(git status:*), Bash(git ls-files:*)`。只放行测试/构建/查看类命令，不放行任意 Bash。`--no-verify-tools` 关闭白名单，claude 将只能编辑不能自验。

## 每个 agent 的完整命令行

**mcode**
```
mcode exec --cwd <dir> --output-format json --effort <effort> --permission <policy> --prompt-mode coding --timeout <n>s [--model <id>] -
```
`--prompt-mode coding` 是固定的；`readonly` 不支持。

**codex**
```
codex exec --cd <dir> --json --skip-git-repo-check [--sandbox <mode> | --dangerously-bypass-approvals-and-sandbox] -c model_reasoning_effort=<effort> [--model <id>] -
```
`--skip-git-repo-check` 允许在非 git 目录运行。effort 通过 `-c` 配置覆盖传入。

**claude**
```
claude -p --output-format json --permission-prompts none --permission-mode <mode> [--allow-dangerously-skip-permissions] --effort <effort> [--model <id>] [--allowedTools <白名单>] -
```
没有 `--cwd` 参数，工作目录由子进程的 cwd 决定；脚本以 `cwd=<dir>` 启动子进程，dry-run 打印的命令行在别的目录下直接复制执行时**不会**切换目录。

**qoder**
```
qoder -p --output-format json --permission-mode <mode> --reasoning-effort <effort> --cwd <dir> [--model <id>]
```
提示词从 **stdin** 读（`-p` 模式），命令行里没有位置参数，也没有末尾的 `-`；`--cwd` 由脚本直接传给它。三种权限模式都支持，不需要 `UnsupportedPermission`。

## 会话复用（`--resume <session_id>`）

四个执行 agent 的 `run` 输出里都有 `session_id`：本次执行所在会话的 id（`--dry-run` 时为 `null`）。把它交给下一次 `run --resume <id>` 就能接着同一个会话说下去。

| agent | 续接写法 |
|---|---|
| mcode | 在 `--prompt-mode coding` 之后加 `--session <id>` |
| codex | 改成 `codex exec resume <id> --json --skip-git-repo-check ...`，**不带 `--cd`** |
| claude | 在 `--effort <effort>` 之后加 `--resume <id>` |
| qoder | 在命令末尾加 `--resume <id>` |

要点：

- **只能同一个 agent + 同一个 cwd 复用**：会话 id 绑定在具体 CLI 和工作目录上，换 agent 或换目录就失效。
- **复用会累积上下文**：轮次越多上下文越长，token 消耗越大，还可能把无关的历史带进来。
- **默认仍然是新会话**：脚本不做任何隐式续接，每次 `run` 都开新会话；只有显式传 `--resume` 才复用。
- codex 续接时沙箱用 `-c sandbox_mode=workspace-write` / `-c sandbox_mode=read-only` 表达（不再是 `--sandbox`），`full` 仍用 `--dangerously-bypass-approvals-and-sandbox`。

## 输出

脚本向 **stdout 输出一个 JSON 对象**，不写文件。字段：

| 字段 | 含义 |
|---|---|
| `exit_code` | 脚本自身的退出码，取值见下表 |
| `agent_exit_code` | 执行 agent 子进程的原始返回码（成功为 0） |
| `error_category` | `null` / `bad_args` / `bad_cwd` / `not_initialized` / `not_installed` / `unsupported` / `auth` / `agent_failed` / `timeout` |
| `final_message` | 从 agent 输出里提取的最终消息 |
| `session_id` | 本次执行所在会话的 id；`--dry-run` 或 agent 没报告时为 `null` |
| `duration_seconds` | 运行耗时 |
| `stdout` / `stderr` | agent 子进程的原始输出 |
| `agent` / `permission` / `effort` / `model` / `cwd` / `brief` / `command` | 本次调用的参数回显 |

`final_message` 的提取方式：claude 取 JSON 的 `result`；qoder 取 JSON 的 `result`（JSON 解析失败则回退为原始 stdout）；codex 从 JSONL 事件流里取 `item.completed / agent_message`；mcode 按 `final_message` / `finalMessage` / `result` / `message` / `text` 顺序取，都没有则回退为原始 stdout。

`session_id` 的提取方式：mcode 取 JSON 的 `sessionId`（再退回 `session_id`）；codex 逐行读 JSONL，取 `type == "thread.started"` 事件的 `thread_id`；claude / qoder 取 JSON 的 `session_id`。解析不出来一律为 `null`，永远不抛异常。

## 错误码

| 退出码 | 含义 | 何时出现 |
|---|---|---|
| 0 | 成功 | agent 返回 0 |
| 2 | 参数错误 | brief 不存在、`--effort` 取值非法、argparse 报错，以及未初始化（`not_initialized`：缺 agent 或缺 effort 且无有效 config.json） |
| 3 | agent 未安装 | `shutil.which` 找不到 |
| 4 | 鉴权失败 | agent 非零退出且 stderr 含登录/401 类标记 |
| 5 | 不支持的参数 | 目前只有 mcode + `readonly` |
| 6 | 超时 | 超过 `--timeout` |
| 7 | 执行失败 | agent 非零退出，且不是鉴权 |
| 8 | 工作目录无效 | `--cwd` 不是目录 |

agent 返回非零时，脚本自身的退出码是 4 或 7，`agent_exit_code` 里保留 agent 的原始码。

## 扩展：新增一个 agent

`scripts/agent_bridge.py` 里每个 agent 一个 adapter 类，模块级 `ADAPTERS` 注册表是唯一真源。
新增可执行 agent：写一个继承 `ExecutableAdapter` 的类，实现 `name` / `models_source` / `build_command(...)` / `extract_final_message(...)` / `probe_command()` / `parse_models(text)`，再登记进 `ADAPTERS`。该 CLI 支持续接会话的话，再实现 `extract_session_id(stdout_text)`（解析不出来返回 `None`，永远不要抛异常），并在 `build_command` 里处理 `resume` 参数。
只做发现的 agent：继承 `AgentAdapter`，不实现 `build_command`。
权限映射写在 adapter 自己的 `PERMISSION` 字典里；不支持的权限模式抛 `UnsupportedPermission`，`run` 统一映射成退出码 5 / `unsupported`。
`AGENTS`（可执行）和 `DISCOVERY_AGENTS`（发现顺序）都从注册表派生，`run` / `list` 主流程不需要再改。
