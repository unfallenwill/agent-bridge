# 执行 agent 参数映射

脚本 `scripts/agent_bridge.py` 按本文件构造命令行。模型名放在 `references/models.json`（留空即用各 CLI 的默认模型），脚本只查表。

已核实版本：mcode 0.7.10 / codex-cli 0.172.0 / claude 2.1.332。

## 统一接口

```
agent_bridge.py run --agent <mcode|codex|claude> --tier <L1|L2> --brief <file.md> --cwd <dir>
                    [--model <id>] [--effort <low|medium|high>] [--permission <workspace|readonly|full>]
                    [--timeout <seconds>] [--no-verify-tools] [--dry-run]
agent_bridge.py list
```

- brief 全文通过 **stdin** 传入，命令行末尾用 `-` 占位；长任务书不会撞参数长度上限，也不会在 `ps` 里暴露。
- `--dry-run` 不执行 agent，但**仍会校验** brief、cwd 和 agent 是否已安装。stderr 打印一行可复制的完整命令（末尾带重定向），stdout 打印 JSON（`command` 是数组）。

## 档位到参数

| 档位 | effort | 并行 |
|---|---|---|
| L1 | low | 否 |
| L2 | medium | 可（脚本本身不提供并行，见下） |

`--effort` 覆盖档位默认值。`--model` 省略时用 CLI 默认模型。

## 权限

| 统一策略 | mcode | codex | claude |
|---|---|---|---|
| `workspace`（默认） | `--permission smart` | `--sandbox workspace-write` | `--permission-mode acceptEdits` + `--allowedTools <验证白名单>` |
| `readonly` | **不支持**，退出码 5 | `--sandbox read-only` | `--permission-mode plan` |
| `full` | `--permission full` | `--dangerously-bypass-approvals-and-sandbox` | `--permission-mode bypassPermissions --allow-dangerously-skip-permissions` |

`full` 必须显式传入，脚本不会从档位推断。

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

## 输出

脚本向 **stdout 输出一个 JSON 对象**，不写文件。字段：

| 字段 | 含义 |
|---|---|
| `exit_code` | 脚本自身的退出码，取值见下表 |
| `agent_exit_code` | 执行 agent 子进程的原始返回码（成功为 0） |
| `error_category` | `null` / `bad_args` / `bad_cwd` / `not_installed` / `unsupported` / `auth` / `agent_failed` / `timeout` |
| `final_message` | 从 agent 输出里提取的最终消息 |
| `duration_seconds` | 运行耗时 |
| `stdout` / `stderr` | agent 子进程的原始输出 |
| `agent` / `tier` / `permission` / `effort` / `model` / `cwd` / `brief` / `command` | 本次调用的参数回显 |

`final_message` 的提取方式：claude 取 JSON 的 `result`；codex 从 JSONL 事件流里取 `item.completed / agent_message`；mcode 按 `final_message` / `finalMessage` / `result` / `message` / `text` 顺序取，都没有则回退为原始 stdout。

## 错误码

| 退出码 | 含义 | 何时出现 |
|---|---|---|
| 0 | 成功 | agent 返回 0 |
| 2 | 参数错误 | brief 不存在、`--effort` 取值非法、argparse 报错 |
| 3 | agent 未安装 | `shutil.which` 找不到 |
| 4 | 鉴权失败 | agent 非零退出且 stderr 含登录/401 类标记 |
| 5 | 不支持的参数 | 目前只有 mcode + `readonly` |
| 6 | 超时 | 超过 `--timeout` |
| 7 | 执行失败 | agent 非零退出，且不是鉴权 |
| 8 | 工作目录无效 | `--cwd` 不是目录 |

agent 返回非零时，脚本自身的退出码是 4 或 7，`agent_exit_code` 里保留 agent 的原始码。
