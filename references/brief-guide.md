# Execution brief writing guide

The decision-making agent writes the brief; the executing agent works solely from it. The executing agent cannot see this conversation. Anything omitted from the brief becomes either a follow-up question or an incorrect guess.

## Determine before writing

1. **Who the executor is**: which agent and effort, and which directories and tools it can access.
2. **What counts as done**: an observable artifact or state that a third party can inspect.
3. **In scope / out of scope**: explicitly exclude adjacent changes that might seem convenient to include.
4. **Permission boundaries**: what may and may not run; irreversible or high-impact operations must be left for human confirmation.
5. **Hard requirements versus preferences**: put hard requirements in the acceptance criteria; put preferences under constraints and label them "negotiable". Every acceptance criterion must trace back to an explicit requirement, an applicable constraint, or something necessary to demonstrate the requested outcome; a criterion with no such basis is a preference, not a must-have.
6. **Open prerequisites**: treat access or approval that is not yet confirmed as an open prerequisite whenever the work depends on it, and mark in the brief which work waits on it.
7. **Container**: the brief is passed to the wrapper script as a brief file in Markdown format.

Ask questions only when the answers would materially change the brief, and ask at most three at a time. Otherwise make conservative assumptions, write the brief directly, and list the assumptions at the end. Surface a contradiction or infeasible objective before drafting around it. Include any decision or reference the next executor would otherwise have to recover from this conversation.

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
<Only rules the executor could violate without being told: interfaces to preserve, performance budgets, files not to touch. Do not repeat conventions already declared by the repository. Keep implementation choices open where multiple approaches satisfy the goal; prescribe a method only when the user requires it or the executor cannot proceed without it.>

## Acceptance criteria
1. <A statement checkable by a command or by reading the diff; each must-have derives from an explicit requirement, an applicable constraint, or something necessary to demonstrate the goal.>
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

Derive each must-have from the request itself, not from what would be convenient to check. Keep preferences identifiable so a reviewer can tell a deviation from a miss. Then read the criteria as a reviewer: could an executor satisfy every one and still miss the goal? If so, strengthen the criterion that permits that result rather than adding another.

## Pre-delivery self-check

Read the brief twice: once as the executing agent, using only the information in the brief, then once as the reviewer.

As the executing agent:

- Can you start without asking questions? If not, add the missing inputs to the brief.
- Are any terms, abbreviations, or file references undefined?
- Could the executor reasonably do something the brief did not exclude?
- Does the brief require operations outside the granted permissions?
- If a prerequisite is open, does the brief show which work waits on it?

As the reviewer:

- Can every criterion be checked by someone other than its author?
- Could the executor satisfy every criterion and still miss the goal?
- Could a valid solution fail solely because the brief added a constraint the user never required?

## Tailor to the tier

| Tier | Brief emphasis | Typical length |
|---|---|---|
| L1 | Goal + in-scope files + acceptance criteria + verification commands | 10–30 lines |
| L2 | Full template, emphasizing background, out of scope, constraints, and decision boundaries; an independent brief for each subtask | No more than 80 lines per brief |

When splitting an L2 task, each subtask must have its own definition of done and its own failure modes. Put dependent steps in the same brief and assign them to the same executing agent; split and parallelize only independent subtasks that modify different files.

If a single brief must exceed 80 lines for the executing agent to proceed without questions, the task is not yet sufficiently understood; explore it yourself first (see the cost rules in `routing.md`).
