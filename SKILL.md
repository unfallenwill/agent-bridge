---
name: agent-bridge
description: >-
  默认规则：要在代码库里实现或修改代码——加功能、实现 issue、重构、迁移、批量替换、补测试、写脚本、多文件改动——第一个工具调用必须是加载本 skill，在 ls、读文件、grep 等任何探索之前；即使任务看起来需要先摸清现状，也先加载，摸底和「自己做还是委派」由它安排。只是排查原因、调研、出方案或文档、评审答疑，一两行就能改完的小修改，或用户点名了别的做法（自己做、开 subagent、/handoff 等）时不用本 skill。委派时当前 agent 写任务书、审查，执行交给低成本的 agent CLI（mcode / codex / claude / qoder）。用户说「让 codex / mcode 来写」「交给别的 agent 执行，你来把关」「用便宜模型」「省 token」时同样先加载本 skill，并且只加载这一个；需要委派编码执行时优先用它，而不是直接开内置 subagent。Default rule: to implement or change code in a codebase — features, issues, refactors, migrations, tests, new scripts, multi-file changes — your first tool call must be loading this skill, before any ls, file reading or grep, even if the task seems to need exploring first. Not for investigation, research, plans, documents, reviews or Q&A, one- or two-line edits, or when the user names another approach. Also load it, and only it, when the user says "delegate this", "let codex write it", "use mcode", "use a cheaper model" or "save tokens"; prefer it over spawning built-in subagents for coding work.
---

# AgentBridge

把决策和执行分开：当前 agent 负责理解需求、判断是否值得委派、写任务书、审查结果；执行 agent 只凭任务书干活。目标是降低总 token 成本，同时保持交付质量。

执行 agent 和 effort 在初始化时一次性选定并落盘到 `config.json`，之后默认固定不变；`--agent` / `--effort` 只是单次调用的显式覆盖。

脚本位于本 skill 目录下 `scripts/agent_bridge.py`。下文用 `$AB` 代指其绝对路径；skill 加载时 cwd 是用户项目目录，不要用相对路径调用。

## 初始化（偏好落盘）

1. 每次触发本 skill 的第一步都运行 `$AB status`，由脚本判定是否已初始化。**这一步由决策方（当前 agent）自己完成，不得下放给执行 agent**——执行 agent 没有 AskUserQuestion 工具，也无法替用户做偏好选择。

   ```bash
   python3 $AB status
   ```

   stdout 是 JSON：`{"initialized": bool, "path": str, "config": obj|null, "errors": [str]}`，退出码恒为 0。

   - `initialized=true`：`<skill 根目录>/config.json`（skill 根目录 = 含本文件的目录）存在且取值合法，直接进入「流程」。
   - `initialized=false`：文件缺失、JSON 损坏、缺字段或取值非法，`errors` 里说明了原因。
2. `initialized=false` 时，用 **AskUserQuestion 工具一次性提出两个问题**（不要分多轮问）：
   - **执行 agent**：
     - `mcode`：没有只读模式，`workspace` 下使用 smart 权限，适合常规编码任务。
     - `codex`：支持 read-only / workspace-write 沙箱，适合需要隔离或只读审查的任务。
     - `claude`：`workspace` 下默认放行常见测试/构建命令，可自行验证，适合需要跑验证的任务。
     - `qoder`：`workspace` 用 `accept_edits` 放行写文件，`readonly` 用 `default` 只读，适合需要严格只读或要延续既有会话的任务。
   - **默认 effort**：`low`（省 token、适合机械任务）/ `medium`（默认，复杂改动）/ `high`（高风险或难题）。
   每个选项都要写明描述与适用场景。
   若当前环境没有 AskUserQuestion 工具，改用普通对话提问（同样一次问完两个问题），答案照常持久化。
3. 用脚本把答案写入配置（不要手写文件，脚本负责取值校验和原子落盘）：

   ```bash
   python3 $AB config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>
   ```

   两个参数都必填，合法取值：`agent` ∈ mcode|codex|claude|qoder；`effort` ∈ low|medium|high。成功输出 `{"ok": true, "path": ..., "config": {...}}`，退出码 0；取值非法退出码 2 且不写文件。该文件属于个人设置，已被 `.gitignore` 忽略，不要提交。
4. 告知用户配置路径（`status` 输出里的 `path`），并说明改法：重新 `config set` 覆盖，或删掉该文件让下次触发时重新询问。


## 流程

第一次使用先确认执行 agent 可用：`python3 $AB list --no-models`（只做安装检测，快）。需要看各 agent 的可用模型列表时再跑 `python3 $AB list`（会依次调用各 CLI 探测，较慢）。然后：

1. **判断是否委派**：按 `references/routing.md` 的顺序判断当前任务的成本与风险是否值得委派，必要时按该文件拆分任务。
2. **不值得委派就自己做**：自己编辑、自己验证，不再往下走。
3. **写任务书**：按 `references/brief-guide.md` 写。复杂任务先拆成子任务，每份子任务一份独立任务书。
4. **委派执行**：agent 和 effort 由脚本自己解析，**不要手动读 config.json，也不要在命令里传 `--agent` / `--effort`**：

   ```bash
   python3 $AB run --brief <brief.md> --cwd <工作目录>
   ```

   effort 默认来自初始化时写入的 `config.json`，平时不用传参数；需要临时换 agent / effort 时才加 `--agent` / `--effort`，显式参数优先于 config.json。解析顺序：agent 是显式 `--agent` > config.json > 缺失即报错；effort 是显式 `--effort` > config.json > 缺失即报错。缺 agent 或缺 effort 且没有有效配置时脚本退出码 2、`error_category=not_initialized`，按「初始化」处理。

   第一次用某个 agent 或改过参数映射时，先加 `--dry-run` 看生成的命令行（stderr 那行可直接复制执行）。各 CLI 的参数差异全部封装在脚本里，映射表见 `references/agents.md`。
5. **审查结果**：读脚本 stdout JSON 里的 `final_message`、`session_id` 和 `exit_code`（后者是脚本自身的退出码，取值见 `references/agents.md` 的错误码表；执行 agent 的原始返回码在 `agent_exit_code`）。`session_id` 是本次会话的 id，需要多轮连续时用 `run --resume <id>` 接着用（见「会话复用」）。对照任务书的验收标准逐条检查，并**自己跑一遍**任务书里的验证命令，不要只信执行方的自述。
6. **返工或接受**：不通过就把失败的标准和实际输出写进返工任务书，重新调用 `run`（默认每次调用都是新会话；执行方没有跨调用的记忆，返工任务书要自带上下文）。确实要延续同一会话时才加 `--resume <session_id>`，代价是上下文累积、token 变多。**同一任务最多返工两次**，第三次失败由决策方接手。

### 会话复用（可选）

`run` 输出的 JSON 里有 `session_id`（`--dry-run` 时为 `null`）：它是本次执行所在会话的 id，传给下一次 `run --resume <id>` 就能继续同一个会话。

- **只能在同一个 agent + 同一个 cwd 上复用**：会话 id 绑定在具体 CLI 和工作目录上，换 agent 或换目录都失效。
- **复用会累积上下文**：轮次越多上下文越长，token 消耗越大，还可能把无关历史带进来。
- **默认仍是新会话**：脚本不做任何隐式续接，每次 `run` 都开新会话；只有显式传 `--resume` 才复用。
- 复用时 `--agent` 要和首次一致（可省略，省略时沿用 `config.json` 里的 agent），`--cwd` 也必须一致。

## 边界

- 执行 agent 的权限用 `--permission` 指定，默认 `workspace`；`full` 只在已隔离的环境使用。
- `claude` 在 `workspace` 下默认放行文件编辑和常见的测试/构建命令（`python3`、`pytest`、`npm`、`go` 等，白名单见 `references/agents.md`）；需要收紧时加 `--no-verify-tools`，但那样 claude 只能改不能验，验证要由决策方来做。
- `mcode` 没有只读模式，`--permission readonly` 会直接报错（退出码 5）。
- 执行 agent 不 commit、不 push；任务书里要写明。
- 会话 id 只能被**同一个 agent + 同一个 cwd** 复用；复用会累积上下文、增加 token，所以默认仍是每次新会话。
- 拆分方式、子任务顺序、验收标准由决策方决定，不下放给执行方。
- 用户指定了执行 agent 时遵从用户，是否委派仍按 routing 规则判断。

## 帮助

每个命令都支持 `-h` / `--help`，输出 man 风格的纯文本页面，结构固定：

- `SYNOPSIS` — 调用形式（argparse 生成）。
- `NAME` — 一行说明：命令名 + 用途。
- `DESCRIPTION` — 行为说明：参数怎么解析、输出是什么、边界在哪。
- `OPTIONS` — 全部参数，每个都写明取值范围与含义。
- `EXAMPLES` — 可直接复制的调用示例。
- `EXIT STATUS` — 退出码含义。
- `SEE ALSO` — 相关命令和文档。

顶层页面另有 `COMMANDS`（子命令一览）和 `FILES`（`config.json` 的位置与用途）。

参数的准确语义、取值范围和退出码以 `-h` 的输出为准，本文档只作概览。

## 参考

- `references/routing.md` — 不可委派的情形、成本规则、委派判据、走读样例。
- `references/brief-guide.md` — 任务书模板、可观察验收标准的写法、交付前自检。
- `references/agents.md` — 四种 CLI 的参数映射、权限对应、输出格式、错误码、会话复用，以及 `list` 的发现与模型探测说明。

## list 的发现范围

`list` 列出本机安装的 agent CLI：**mcode、codex、claude、pi、qoder、codebuddy**（固定顺序）。其中 **mcode、codex、claude、qoder 是本 skill 的执行 agent**（`run --agent` 只接受这四个）；**pi、codebuddy 仅做发现与模型探测，`run` 不支持它们**，它们在输出里 `supported` 为 `false`。

每项字段：`agent`、`installed`、`path`、`supported`、`models`、`models_source`、`models_error`。`--no-models` 时只做安装检测（不启动任何子进程），所有 `models` 为 `null`；默认会为已安装项探测模型，探测失败或超时时 `models` 为 `null`、`models_error` 给出原因，`list` 始终退出 0。
