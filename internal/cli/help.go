package cli

// The help pages follow the man page structure of the original tool:
// SYNOPSIS, NAME, DESCRIPTION, OPTIONS, EXAMPLES, EXIT STATUS, SEE ALSO,
// plus COMMANDS and FILES where they apply.

const exitStatusCommon = `EXIT STATUS
    0   success
    2   bad arguments, not initialized, or missing brief
    3   the agent CLI is not installed
    4   authentication failed
    5   the request is not supported by the selected agent
    6   the agent run timed out
    7   the agent run failed
    8   the working directory is invalid
`

const exitStatusAlwaysOK = `EXIT STATUS
    0   always; the command never fails
`

const topLevelHelp = `SYNOPSIS: yifang [-h] {run,list,status,config} ...

NAME
    yifang - run briefs on mcode, codex, claude or qoder through
    one interface

DESCRIPTION
    yifang drives the mcode, codex, claude and qoder command line
    agents through a single interface. The execution agent and the
    effort level are chosen once at initialization time and stored in
    .yifang/config.json under the working directory; the --agent
    and --effort flags are per-call overrides.

    The brief is a UTF-8 text file whose full content is handed to the
    agent on stdin, so long briefs never hit the command line length
    limit and never show up in the process list.

    Every subcommand accepts -h/--help and prints a man style page
    with the sections NAME, SYNOPSIS, DESCRIPTION, OPTIONS, EXAMPLES,
    EXIT STATUS and SEE ALSO.

OPTIONS:
  -h, --help            show this help page and exit

COMMANDS:
  {run,list,status,config}
    run                 run one brief with one execution agent
    list                show which agent CLIs are installed and probe their
                        model lists
    status              report whether the project config
                        (.yifang/config.json) exists and is valid
    config              read or write the persistent agent/effort settings

EXAMPLES
    yifang status
    yifang list --no-models
    yifang config set --agent codex --effort medium
    yifang run --brief brief.md --cwd /path/to/project
    yifang run -h

` + exitStatusCommon + `
FILES
    ./.yifang/config.json
        Persistent selection of the execution agent and the effort
        level, resolved against the current working directory (the
        invoking project, not the skill directory). The file is created
        by "yifang config set" and is read by "yifang run"
        and "yifang status". It holds personal settings; add
        .yifang/ to the project's .gitignore.

SEE ALSO
    yifang run -h - run one brief with one execution agent
    yifang list -h - list the installed agent CLIs and models
    yifang status -h - check the persistent configuration
    yifang config -h - read or write the persistent settings
    SKILL.md - the workflow of this skill
    references/agents.md - agent flags, output fields and exit codes
`

const runHelp = `SYNOPSIS: yifang run [-h] [--agent {mcode,codex,claude,qoder}]
                           --brief BRIEF [--cwd CWD] [--model MODEL]
                           [--effort {low,medium,high}]
                           [--permission {workspace,readonly,full}]
                           [--resume SESSION_ID] [--timeout SECONDS]
                           [--dry-run] [--no-verify-tools]

NAME
    yifang run - run one brief with one execution agent

DESCRIPTION
    Runs a single brief file with a single execution agent and prints
    the result as JSON on stdout.

    The agent and the effort level are resolved in this order: an
    explicit --agent or --effort wins, then the value stored in the
    project config (.yifang/config.json), and a missing value is
    an error (exit code 2, error_category "not_initialized").

    --brief is required. The file must exist and be readable as UTF-8
    text; its full content is passed to the agent on stdin. --cwd must
    be an existing directory; it is the working directory of the agent
    process and the directory a resumed session is bound to.

    The output JSON carries "session_id": the id of the session the
    agent ran in, to be handed to a later --resume. It is null for a
    dry run and for agents that report no session id.

    --dry-run still validates the brief, the cwd and the agent
    installation. It prints the generated command line on stderr and
    the JSON payload on stdout, but never starts the agent.

OPTIONS:
  -h, --help            show this help page and exit
  --agent {mcode,codex,claude,qoder}
                        execution agent; an explicit value wins over the agent
                        stored in the project config (.yifang/config.json);
                        one of mcode, codex, claude,
                        qoder
  --brief BRIEF         path to the brief file; required; UTF-8 text, its full
                        content is passed to the agent on stdin
  --cwd CWD             working directory of the agent process; defaults to
                        the current directory; a resumed session must use the
                        same cwd
  --model MODEL         model id for this run; when omitted the agent CLI uses
                        its own default model
  --effort {low,medium,high}
                        reasoning effort; an explicit value wins over the
                        effort stored in the project config (.yifang/config.json);
                        one of low, medium, high
  --permission {workspace,readonly,full}
                        permission mode: workspace (default, the agent may
                        edit inside the workspace), readonly (no writes;
                        rejected by mcode with exit code 5) or full (no
                        sandbox at all; use only in an isolated environment)
  --resume SESSION_ID   id of an earlier session to continue; the session must
                        belong to the same agent and the same cwd; without it
                        a new session is started
  --timeout SECONDS     seconds before the agent subprocess is killed; default
                        1800
  --dry-run             print the generated command line without executing the
                        agent; the brief, the cwd and the agent installation
                        are still validated
  --no-verify-tools     claude only: do not pre-approve the test and build
                        commands; the agent can edit but cannot verify its
                        own work

EXAMPLES
    yifang run --brief brief.md --cwd /path/to/project
    yifang run --brief brief.md --cwd . --agent codex --effort high
    yifang run --brief brief.md --cwd . --model gpt-5-codex
    yifang run --brief brief.md --cwd . --permission readonly
    yifang run --brief brief.md --cwd . --dry-run
    yifang run --brief brief.md --cwd . --resume 0199abcd

` + exitStatusCommon + `
SEE ALSO
    yifang status - check whether the configuration is usable
    yifang list - list the installed agent CLIs and their models
    yifang config set - store the agent and the effort level
    SKILL.md - the workflow of this skill
    references/agents.md - agent flags, output fields and exit codes
`

const listHelp = `SYNOPSIS: yifang list [-h] [--no-models]

NAME
    yifang list - show the installed agent CLIs and their models

DESCRIPTION
    Prints a JSON array to stdout with one row per known agent CLI, in
    the fixed order mcode, codex, claude, pi, qoder, codebuddy.

    The "supported" field says whether the agent can be executed by
    "yifang run": true for mcode, codex, claude and qoder, false
    for pi and codebuddy, which are discovery only.

    With --no-models no child process is started at all; the command
    only checks whether each CLI is on PATH. Without it the model list
    of every installed agent is probed with the agent's own command,
    and a probe that fails or times out leaves models null with
    models_error explaining why.

    The command never fails.

OPTIONS:
  -h, --help            show this help page and exit
  --no-models           only report whether each agent CLI is installed; do
                        not probe the model lists and do not start any child
                        process

EXAMPLES
    yifang list
    yifang list --no-models

` + exitStatusAlwaysOK + `
SEE ALSO
    yifang run -h - run one brief with one execution agent
    yifang status -h - check the persistent configuration
    references/agents.md - the discovery table and the output fields
`

const statusHelp = `SYNOPSIS: yifang status [-h]

NAME
    yifang status - report whether the project config exists and is valid

DESCRIPTION
    Prints a JSON object to stdout describing the persistent
    configuration in ./.yifang/config.json.

    The object has four keys: "initialized", true when the file exists
    and holds valid values; "path", the absolute path of the
    configuration file; "config", the parsed object, or null when the
    configuration is unusable; and "errors", the list of reasons why
    the configuration is unusable, empty when it is valid.

    A missing file, broken JSON, a missing field or an invalid value
    all count as not initialized and are explained in "errors".

    The command never fails.

OPTIONS:
  -h, --help            show this help page and exit

EXAMPLES
    yifang status

` + exitStatusAlwaysOK + `
SEE ALSO
    yifang config set -h - store the agent and the effort level
    yifang run -h - run one brief with one execution agent
    references/agents.md - the configuration fields and their values
`

const configHelp = `SYNOPSIS: yifang config [-h] {set} ...

NAME
    yifang config - read or write the persistent agent settings

DESCRIPTION
    Groups the operations on the configuration file that stores the
    execution agent and the default effort level.

    "yifang config set" writes the file, "yifang status"
    reports whether it is usable.

    This command is a group only: it has no action of its own and
    exits with code 2 when no subcommand is given.

OPTIONS:
  -h, --help            show this help page and exit

COMMANDS:
  {set}
    set                 write agent and effort into .yifang/config.json

EXAMPLES
    yifang config set --agent codex --effort medium
    yifang config set -h

EXIT STATUS
    0   success
    2   no subcommand given, or an invalid value for --agent or --effort

SEE ALSO
    yifang config set -h - store the agent and the effort level
    yifang status -h - check the persistent configuration
    references/agents.md - the configuration fields and their values
`

const configSetHelp = `SYNOPSIS: yifang config set [-h] --agent {mcode,codex,claude,qoder}
                             --effort {low,medium,high}

NAME
    yifang config set - store the execution agent and effort level

DESCRIPTION
    Writes the execution agent and the default effort level into the
    configuration file and prints the stored values as JSON.

    Both options are required and their values are validated before
    anything is written. --agent must be one of mcode, codex, claude
    or qoder, --effort must be one of low, medium or high. An invalid
    value exits with code 2 and leaves the file untouched.

    The file is written atomically: the content goes to a temporary
    file in the same directory and is then moved into place with an
    atomic rename, so the configuration is never left half written.

OPTIONS:
  -h, --help            show this help page and exit
  --agent {mcode,codex,claude,qoder}
                        execution agent to store; one of mcode, codex, claude,
                        qoder
  --effort {low,medium,high}
                        default effort level to store; one of low, medium, high

EXAMPLES
    yifang config set --agent mcode --effort low
    yifang config set --agent codex --effort medium
    yifang config set --agent claude --effort high
    yifang config set --agent qoder --effort medium

EXIT STATUS
    0   success
    2   invalid value for --agent or --effort

SEE ALSO
    yifang status -h - check the persistent configuration
    yifang run -h - run one brief with one execution agent
    references/agents.md - the configuration fields and their values
`
