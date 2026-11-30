---
name: agent-bridge
description: 把编码任务按认知复杂度分流：当前 agent 做决策（理解需求、拆解、写任务书、审查），把执行委派给低成本的 agent CLI（mcode / codex / claude），通过统一脚本驱动。适用于多文件改动、需要跑测试验证的实现任务，或用户要求节省 token / 用便宜模型 / "用 agent-bridge"时。Route coding work by cognitive complexity and delegate execution to a cheaper agent CLI. Not for one-line edits or tasks whose core is the decision itself.
---

# AgentBridge

把决策和执行分开：当前 agent 负责理解需求、判定复杂度、写任务书、审查结果；执行 agent 只凭任务书干活。目标是降低总 token 成本，同时保持交付质量。

脚本位于本 skill 目录下 `scripts/agent_bridge.py`。下文用 `$AB` 代指其绝对路径；skill 加载时 cwd 是用户项目目录，不要用相对路径调用。

## 流程

第一次使用先确认执行 agent 可用：`python3 $AB list`。然后：

1. **判定档位**：按 `references/routing.md` 的顺序——先排除不可委派，再算成本，再从 L2 到 L0 取第一个命中的档位，全不命中为 L0。
2. **L0 直接做**：自己编辑、自己验证，不再往下走。
3. **写任务书**：按 `references/brief-guide.md` 写。L2 先拆成子任务，每份子任务一份独立任务书。
4. **委派执行**：

   ```bash
   python3 $AB run --agent <mcode|codex|claude> --tier <L1|L2> \
     --brief <brief.md> --cwd <工作目录>
   ```

   第一次用某个 agent 或改过参数映射时，先加 `--dry-run` 看生成的命令行（stderr 那行可直接复制执行）。各 CLI 的参数差异全部封装在脚本里，映射表见 `references/agents.md`。
5. **审查结果**：读脚本 stdout JSON 里的 `final_message` 和 `exit_code`（后者是脚本自身的退出码，取值见 `references/agents.md` 的错误码表；执行 agent 的原始返回码在 `agent_exit_code`）。对照任务书的验收标准逐条检查，并**自己跑一遍**任务书里的验证命令，不要只信执行方的自述。
6. **返工或接受**：不通过就把失败的标准和实际输出写进返工任务书，重新调用 `run`（每次调用都是新会话；执行方没有跨调用的记忆，返工任务书要自带上下文）。**同一任务最多返工两次**，第三次失败由决策方接手。

## 边界

- 执行 agent 的权限用 `--permission` 指定，默认 `workspace`；`full` 只在已隔离的环境使用。
- `claude` 在 `workspace` 下默认放行文件编辑和常见的测试/构建命令（`python3`、`pytest`、`npm`、`go` 等，白名单见 `references/agents.md`）；需要收紧时加 `--no-verify-tools`，但那样 claude 只能改不能验，验证要由决策方来做。
- `mcode` 没有只读模式，`--permission readonly` 会直接报错（退出码 5）。
- 执行 agent 不 commit、不 push；任务书里要写明。
- 拆分方式、子任务顺序、验收标准由决策方决定，不下放给执行方。
- 用户指定了执行 agent 时遵从用户，档位仍按 routing 规则判定。

## 参考

- `references/routing.md` — 不可委派的情形、成本规则、L0/L1/L2 判据、走读样例。
- `references/brief-guide.md` — 任务书模板、可观察验收标准的写法、交付前自检。
- `references/agents.md` — 三种 CLI 的参数映射、权限对应、输出格式、错误码。
