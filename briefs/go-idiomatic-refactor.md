# Task: 将 Yifang 重构为原汁原味的 Go 架构

## Goal
在保持现有 CLI、配置、JSON 字段、退出码、adapter 命令和发布安装流程不变的前提下，把 `cmd/yifang` 与 `internal/yifang` 重构为符合 Go 习惯的清晰架构：易于测试、易于新增执行 agent、避免重复造轮子，并继续支持 `go build`、GoReleaser 和安装脚本。

## Background
当前仓库是已经能构建的 Go CLI，核心代码集中在 `internal/yifang/`，包含手写 JSON 树、手写参数解析、帮助文本、配置读写、进程执行和多个 agent adapter。用户明确要求 Go 原生风格、良好包边界、可测试性和可扩展性，并优先使用稳定流行的库。当前工作树有未提交的改名、安装和发布相关改动；直接在此工作树上修改。

## Scope
- In scope: 包边界、Cobra 命令结构、参数与帮助、JSON 编解码、配置存储、进程执行、adapter registry、测试可注入性、相关测试和文档；必要时同步 GoReleaser 与安装脚本。
- Out of scope: 新增 agent/model API、ACP、daemon、改变决定/执行/复核工作流、发布或提交 git、GUI。

## Constraints
- 保留公开契约：`run`、`list`、`status`、`config set`；全部 flag、默认值、`.yifang/config.json` 路径、JSON 字段名与 null 语义、退出码 0/2/3/4/5/6/7/8、dry-run、session/resume 行为，以及 `internal/yifang/testdata/dry_run.json` 中的 adapter argv。
- 使用 `spf13/cobra` + `pflag` 组织命令和参数，使用标准库 `encoding/json`、`os/exec`、`context`、`errors`、`io`；删除手写 JSON 树和手写参数解析。允许 JSON 空白和字段排列变化，但改动前后语义必须一致。
- 采用 Go 习惯：`cmd/yifang/main.go` 只做入口；领域中只导出必要标识符；小接口定义在使用方；用 `context.Context` 传递取消和超时；错误使用 `%w` 包装；用户输入错误返回 error，不 panic；不使用全局可变 registry、`init()` 或隐式全局状态。
- 通过小接口注入进程执行、配置存储和必要环境，禁止测试依赖真实 agent CLI 或调用全局 `os.Chdir`；不要引入 DI 容器或过度抽象。
- 新增 agent 只需增加一个 adapter 并注册，不应修改 run/list 的核心业务分支。保留当前 agent 的启动命令、权限映射、输出解析和 session ID 行为。
- 尽量不增加依赖；新增 Cobra 相关依赖必须固定版本、运行 `go mod tidy`，并在报告中说明。不得破坏 `scripts/install.sh`、`scripts/install.ps1` 和 `.goreleaser.yaml`。
- 不提交、不推送、不创建 release、不修改用户家目录外的持久配置。

## Acceptance criteria
1. `cmd/yifang/main.go` 保持薄入口；命令层、配置/结果模型、执行层和 agent adapter 有清晰边界；目录和包名与职责一致，核心流程没有依赖某个包的隐藏全局状态。
2. `run`、`list`、`status`、`config set` 均由 Cobra/pflag 驱动；`-h/--help` 仍包含文档要求的 section 和 flag，非法参数仍退出 2，四个命令均能执行。
3. 手写 `json.go` 与手写 option parser 被替换为类型化结构、`encoding/json` 和 Cobra/pflag；所有公开 JSON 字段、null 行为、配置校验和原子写入语义保留。
4. adapter 使用确定性 registry/有序列表；新增一个 fake adapter 的测试无需改 run/list 核心逻辑；所有现有 golden argv 完全一致。
5. 进程执行、配置目录、stdout/stderr 和 exit 状态可在测试中注入；测试不使用 `os.Chdir`、不要求安装 mcode/codex/claude/qoder；覆盖成功、timeout、auth、nonzero、bad config、model probe、session ID 和 help/error 路径。
6. `go test -race ./...`、`go test ./...`、`go vet ./...`、`go build ./...` 全部通过；若环境有 GoReleaser，运行 `goreleaser check` 通过；构建后的 `--help`、`status`、`list --no-models`、`run --dry-run` 冒烟测试通过。
7. README、SKILL.md、`references/agents.md` 和安装/发布说明中不存在旧包名、手写 parser/JSON 的误导性描述；仓库内不再引用已删除的旧实现和旧测试路径。

## Verification
- `go test -race ./...` — 所有测试通过且没有 race。
- `go test ./... && go vet ./... && go build ./...` — 全部退出 0。
- `go run ./cmd/yifang --help`、`status`、`list --no-models`、`run --dry-run` — 输出结构正确，命令退出码符合契约。
- 检查 `internal/yifang/testdata/dry_run.json` 的 18 个 golden case 全部仍通过，并阅读 fake adapter 扩展测试。
- 若可用：`goreleaser check` 和一次本地 `make build`；检查安装脚本仍以下载 `yifang_<os>_<arch>` 资产的方式工作。

## Decisions
包名、目录拆分、Cobra 命令树和小接口的具体形状由执行者决定，只要满足以上边界。若 Cobra 的默认 help/error 格式与现有契约冲突，通过 Cobra 配置和兼容测试修正，不要退回手写解析器。若发现无法同时保留契约和采用 Cobra，停止并报告具体冲突，不得静默改变公开行为。

## Report
报告变更文件、新的包/组件边界、新增依赖及理由、兼容性取舍、执行过的验证命令和结果、仍存在的限制或未完成项。不要 commit 或 push。
