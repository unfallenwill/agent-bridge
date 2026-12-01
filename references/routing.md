# Routing rules

## Decision order

Exclude cases first, then assign a tier. Do not change this order:

1. **Not delegable** → do it yourself.
2. **Delegation is not cost-effective** → do it yourself.
3. Check from the top down: evaluate L2 criteria first, then L1; if neither applies, use L0. **The first matching tier is the result**; do not continue downward.

When criteria conflict, use the higher tier. When uncertain, use the lower tier: do part of the work yourself, then escalate if you cannot finish it.

## Not delegable

Do it yourself if any of these conditions applies:

- The core of the task is **the decision itself**: architectural selection, requirements clarification, prioritization, or reviewing someone else's work.
- Exploration costs more than execution: you must read much of the codebase before you can describe what to do.
- Failure is irreversible or has a broad impact: deleting data, changing production configuration, modifying authentication or payment paths, or handling secrets.
- The executing agent lacks the necessary tools or permissions, and granting them would require changing global configuration.

## Cost rules

Delegation adds three costs: writing the brief, reviewing the result, and possible rework. However inexpensive the executing agent is, only the execution portion can be saved.

| Situation | Decision |
|---|---|
| Doing it yourself requires at least 3 tool calls, and the task can be specified clearly in one brief | Delegation is cost-effective |
| Doing it yourself requires only 1–2 edits | Do it yourself; writing the brief costs more than making the change |
| The brief must exceed 80 lines for the executing agent to proceed without questions | The task is not yet sufficiently understood; explore it yourself first |
| Reviewing requires rereading every line changed by the executing agent | The savings are offset; do it yourself or narrow the scope |
| The same task has already required two rounds of rework | Stop delegating and take over the remainder |

## Complexity tiers

If any criterion for a higher tier applies, use that tier; otherwise drop to the next lower tier.

### L0 — Do it directly

- You expect to finish in 1–2 edits, **and** no verification beyond running tests is needed.
- The change location is known; you do not need to read code before describing it.
- No existing caller's behavior changes (adding a keyword argument with a default value is L0; changing a signature or return type is not).

**Resource allocation**: the current agent performs the work itself without invoking an executing agent.

### L1 — Delegate a single-step task

- Doing it yourself requires at least 3 edits or commands, but the change is confined to one module or a few files and can be specified clearly in one brief.
- Acceptance criteria can be expressed as commands (tests, lint, build) or explicit diff checks.
- The executing agent need not make design decisions; only naming and local implementation details remain to be decided.
- Rework risk is low: mistakes are easy to detect and inexpensive to revert.
- **Check L2 first**: if any L2 criterion applies, do not use L1.

**Resource allocation**: one executing agent, one task, no parallelism. Use the configured effort unless explicitly overridden.

### L2 — Delegate a multi-step task

- The task crosses modules or packages and can be split into at least 2 subtasks.
- The executing agent must make implementation decisions within defined bounds (data structures, module decomposition).
- Existing interfaces change (signatures, return types, configuration formats) or data migration is involved.
- One executing agent's context cannot hold the entire change.

**Resource allocation**: one executing agent per subtask. Use the configured effort unless explicitly overridden. The decision-making agent determines the split and order; do not delegate these decisions.

**Subtask decomposition rules**:
- Put dependent steps in the same brief and give them to the same executing agent; do not make one agent's output another agent's input.
- Write an independent brief for each independent subtask; these can run in parallel. The decision-making agent can start multiple `run` commands in the shell with `&`, redirect each to a different output file, then `wait` and read each result. The script itself neither provides parallelism nor limits concurrency.
- Parallel tasks must modify different files; serialize subtasks that would conflict on the same file.

## Three worked examples

| Task | Matching criteria | Tier |
|---|---|---|
| Change the default `retry_count` from 3 to 5 | Known location, one edit, no interface impact | L0 |
| Add a `--verbose` flag to the existing `parse_args`, add one test, and update its 3 call sites | More than 2 edits, one module, acceptance expressible as a command | L1 |
| Change configuration loading from synchronous to asynchronous, affecting 4 call sites and 2 test fixtures | Cross-module, requires subtasks and implementation decisions | L2 |

## Beyond tier assignment

- Assign the tier before writing the brief; do not escalate during execution. If escalation is needed, stop and return to the decision-making agent for reassessment.
- Honor an executing agent explicitly chosen by the user; still determine the tier using these rules.
- Do not delegate when the user explicitly says "do it yourself".
- Adding a keyword argument with a default without changing existing calls is L0; only changing a signature, return type, or configuration format counts as an interface change.
