# Routing rules

Apply these steps in order: **exclusions → cost → tier**. The first step that resolves the task wins, and the outcome is one of: **do it yourself**, **explore first, then re-route**, or **delegate at L0 / L1 / L2**.

## Step 1 — Exclusions: do it yourself

Do it yourself if any of these applies:

- **The decision is the work**: architectural selection, requirements clarification, prioritization, or reviewing someone else's work.
- **Exploration outweighs execution**: you must read much of the codebase before you can describe what to do.
- **Failure is irreversible or broad**: deleting data, changing production config, or touching authentication, payment, or secret-handling paths.
- **The executor lacks a tool or permission**, and granting it would require changing global configuration.
- **The user said "do it yourself."**

## Step 2 — Cost: only execution can pay for delegation

Delegation adds three costs — writing the brief, reviewing the result, and possible rework — and only the execution portion can be saved. Delegation pays only when execution would take **≥3 edits or commands**; below that, L0 already covers it. Apply these overrides before choosing a tier:

| Situation | Outcome |
|---|---|
| You cannot specify the task in ≤80 brief lines without asking questions | **Explore first, then re-route** — the task is not yet understood. |
| Reviewing would require rereading every line the executor changes | **Do it yourself**, or narrow the scope until review is cheap. |
| The same task has already needed two rounds of rework | **Do it yourself** for the remainder. |

## Step 3 — Tier

Evaluate **L2 → L1 → L0**. The first matching tier is the outcome; do not fall through once one matches.

| Tier | Use when | Resource |
|---|---|---|
| **L2** | The task crosses modules or packages and splits into ≥2 subtasks; **or** the executor must make design decisions within bounds (data structures, module decomposition); **or** existing interfaces change (signatures, return types, config formats) or data must migrate; **or** one executor's context cannot hold the change. | One executor per subtask. |
| **L1** | Doing it yourself needs ≥3 edits or commands; the change is confined to one module or a few files; acceptance can be stated as commands (tests, lint, build) or explicit diff checks; no design decisions remain beyond naming and local implementation; rework is cheap and easy to spot. | One executor, one brief, no parallelism. |
| **L0** | The change is 1–2 edits, the location is known without reading code first, and no existing caller's behavior changes. | Do it yourself. No executor. |

**Count units.** "Edits" are file modifications; "commands" are state-changing or verification shell commands. Reads, searches, and listings do not count — a task needing three reads but one edit is still L0.

**Adding a keyword argument with a default is L0; changing a signature or return type is not.**

**Ties and uncertainty.** When criteria from different tiers both apply, choose the higher tier. When uncertain, choose the lower tier; if the work outgrows it, **stop and re-run this procedure** — do not escalate mid-execution.

## L2 — subtask decomposition

- Put dependent steps in one brief for one executor; never make one executor's output another's input.
- Give each independent subtask its own brief; these may run in parallel. Start several `run` commands with `&`, redirect each to its own output file, then `wait` and read them. The script neither parallelizes nor limits concurrency.
- Parallel subtasks must touch different files; serialize any that would conflict on the same file.
- The decision-making agent owns the split and its order — do not delegate those decisions.

## Worked examples

| Task | Matching step / tier | Outcome |
|---|---|---|
| Change the default `retry_count` from 3 to 5 | Known location, one edit, no interface impact | L0 — do it yourself |
| Add `--verbose` to `parse_args`, one test, update its 3 call sites | ≥3 edits, one module, acceptance is a command | L1 — one executor |
| Make config loading async; 4 call sites and 2 test fixtures change | Cross-module, needs subtasks and design decisions | L2 — one executor per subtask |

## Boundaries

- Assign the tier before writing the brief. Never escalate mid-execution; if the task outgrows the tier, stop and re-route.
- Honor an executing agent the user names, but still choose the tier with these rules.
