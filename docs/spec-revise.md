# Revising specs PRs

Status: built behind the `spec-revise` flag (preview). Turn it on with `features: {on: [spec-revise]}` in `.github/factory/config.yml`, and run `factory update` so the repository has the `factory-spec-revise.yml` stub.

## The problem

The spec stage opens a specs PR (`spec/gh-<n>-<slug>`, with PRODUCT.md, TECH.md and PRIOR_ART.md under `specs/gh-<n>-<slug>/`), and the review stage reviews it. When review requests changes, nothing acted on them: a person had to edit the branch by hand, even for findings an agent could fix from the issue and the code.

## Design

A stage, `spec-revise`, works on the PR itself rather than opening a new one.

```mermaid
flowchart LR
  R["review stage<br/>REJECT on a spec/gh-* PR"] -->|request-revision: dispatch| S
  H["owner, member or collaborator<br/>requests changes"] -->|pull_request_review → relay: dispatch| S
  P["a person"] -->|gh workflow run| S
  subgraph S["spec-revise (workflow_dispatch)"]
    pre["pre.sh: trusted feedback → revision_feedback.md,<br/>check out the PR's branch at its head"] --> agent["agent: edit spec files, commit"]
    agent --> apply["apply: fast-forward push,<br/>reply to each comment, round summary"]
  end
  apply -->|push starts| R
```

**Triggers.** The review stage posts its review with `GITHUB_TOKEN`, and an event that token causes starts no workflow. So review's apply job has a new operation, `request-revision`, that dispatches `factory-spec-revise.yml` when its verdict is REJECT on a `spec/gh-*` branch in the same repository. A person's review that requests changes fires the stub's `pull_request_review` trigger, but that run only relays: it dispatches the stage again, so the agent always runs from `workflow_dispatch` on the default branch's checkout, never from a review event's merge ref. Either way the dispatch carries `source=review`, which marks it automatic.

**Who counts.** Only feedback from the factory review agent (reviews it signed, posted as `github-actions[bot]`, and their inline comments) and from owners, members and collaborators reaches the agent. Everyone else's text is left out and counted in `revision_feedback.md`, the same author rule triage uses for issues. A review only triggers the stage when it requests changes; comment-only reviews from trusted authors are still read as context on the next round. Feedback is dropped once it is settled: a reviewer's latest verdict approves (everything that reviewer gave before the approval), or the thread is resolved on GitHub. With nothing left, the agent doesn't run and nothing is posted.

**What the agent may change.** Only files under the PR's spec directories: those holding a PRODUCT.md, TECH.md or PRIOR_ART.md the PR adds or changes. The apply job checks that, checks that nobody pushed since the run started, and pushes without force, so the remote refuses anything but a fast-forward. Questions only a person can answer become open questions in the spec, not invented answers.

**Replies.** The agent returns one reply per inline comment it acted on, by comment id. Apply posts only replies to comments on that PR, each at most once, and marks them; the next round skips a thread the factory has replied to unless a trusted author answered after the reply.

**Loop guard.** Each round ends with a summary comment carrying `<!-- factory:spec-revise -->`. The plan job counts those, but only the ones `github-actions[bot]` posted, so a commenter can't reset or spend the limit. When an automatic run finds `max_rounds` (3; `stages.spec-revise.max_rounds`) already done, it runs no agent: it adds `factory:awaiting-approval` to the PR and says how to run another round. While that label is on, automatic runs skip.

**Autonomy.** With `autonomy: off`, nothing revises automatically. In every case a person's dispatch (`gh workflow run factory-spec-revise.yml -f pr_number=<n>`, `source` left at `manual`) runs regardless of the label, the policy and the round limit.

**Concurrency.** One run per PR at a time, queued rather than cancelled, so a relay and the run it dispatches never overlap and a push is never cut off.

## Costs and limits

- One balanced-tier run per review that requests changes, at most `max_rounds` automatic ones per PR, plus the review that each pushed revision starts.
- With no `FACTORY_GITHUB_TOKEN`, the revision is pushed with `GITHUB_TOKEN`, which starts no review: the loop then stops after one round until someone pushes or dispatches review.
- The review stub gains `actions: write` (to dispatch); `factory update` renders it.
- Actions runtime only; the `local` runtime doesn't run this stage.
