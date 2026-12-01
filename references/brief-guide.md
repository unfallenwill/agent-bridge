# Execution brief writing guide

The decision-making agent writes the brief; the executing agent works solely from it. The executing agent cannot see this conversation. Anything omitted from the brief becomes either a follow-up question or an incorrect guess.

## Determine before writing

1. **Who the executor is**: which agent and effort, and which directories and tools it can access.
2. **What counts as done**: an observable artifact or state that a third party can inspect.
3. **In scope / out of scope**: explicitly exclude adjacent changes that might seem convenient to include.
4. **Permission boundaries**: what may and may not run; irreversible or high-impact operations must be left for human confirmation.
5. **Hard requirements versus preferences**: put hard requirements in the acceptance criteria; put preferences under constraints and label them "negotiable".
6. **Container**: the brief is passed to the wrapper script as a brief file in Markdown format.

Ask questions only when the answers would materially change the brief, and ask at most three at a time. Otherwise make conservative assumptions, write the brief directly, and list the assumptions at the end.

## Structure

Order the brief as "outcome → work → boundaries → format". If the task can be stated clearly in one line, use one line. Length should track uncertainty, not importance.

```markdown
# Task: <short title>

## Goal
<One or two sentences: what must be true when this is complete. Describe the outcome, not the activity.>

## Background
<Information the executor cannot infer from the code: why now, the user's exact request, where to start reading, and related work in progress.>

## Scope
- In scope: <files, behaviors, platforms involved>
- Out of scope: <changes that may look convenient but belong to another task>

## Constraints
<Only rules the executor could violate without being told: interfaces to preserve, performance budgets, files not to touch. Do not repeat conventions already declared by the repository.>

## Acceptance criteria
1. <A statement checkable by a command or by reading the diff.>
2. <Include failure paths.>

## Verification
- `<command>` — <what success looks like>
- <What can only be checked by reading, and where to look>

## Decisions
<Decide matters within the brief's scope yourself and list them in the report. Stop and ask about anything that would change the scope, public interfaces, data formats, or dependencies.>

## Report
<What changed, which files changed, how it was verified, decisions and assumptions made, and open questions. Do not commit or push.>
```

## Make success observable

Every acceptance criterion must be checkable by someone other than its author: name a behavior, an artifact property, or a threshold.

- Vague: "Handle errors correctly."
- Observable: "An unknown order ID returns 404 with an error body consistent with the other endpoints; a missing idempotency key returns 400."

- Vague: "The function should be robust."
- Observable: "`clamp(5, 0, 3) == 3`, `clamp(-1, 0, 3) == 0`, and `clamp(2, 0, 3) == 2`; raise `ValueError` when `low > high`."

- Vague: "Tests pass."
- Observable: "`python3 -m pytest tests/test_clamp.py -q` exits 0 and its output contains `3 passed`."

## Pre-delivery self-check

Read the brief once as the executing agent, using only the information in the brief:

- Can you start without asking questions? If not, add the missing inputs to the brief.
- Can every criterion be checked by someone other than its author?
- Are any terms, abbreviations, or file references undefined?
- Could the executor reasonably do something the brief did not exclude?
- Does the brief require operations outside the granted permissions?

## Tailor to the tier

| Tier | Brief emphasis | Typical length |
|---|---|---|
| L1 | Goal + in-scope files + acceptance criteria + verification commands | 10–30 lines |
| L2 | Full template, emphasizing background, out of scope, constraints, and decision boundaries; an independent brief for each subtask | No more than 80 lines per brief |

When splitting an L2 task, each subtask must have its own definition of done and its own failure modes. Put dependent steps in the same brief and assign them to the same executing agent; split and parallelize only independent subtasks that modify different files.

If a single brief must exceed 80 lines for the executing agent to proceed without questions, the task is not yet sufficiently understood; explore it yourself first (see the cost rules in `routing.md`).
