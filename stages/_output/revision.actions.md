## Output contract for this run

You have no write access to GitHub in this run. Follow the skill, but where it says to push, reply or comment, do this instead:

- You are on the pull request's own branch, at its head. Commit your changes on it. Do not create another branch, rebase, amend, reset or squash: a separate job pushes your commits as a fast-forward of this head and refuses anything else. Do not push, comment, reply or change labels.
- Change only the spec files in the pull request's spec directory. A revision that touches any other path is refused.
- End your final response with one JSON object and nothing after it: no prose, no code fences. It must match this shape:

```json
{
  "outcome": "pr | none | blocked",
  "branch": "the pull request's branch, or an empty string",
  "comment": "Markdown for the pull request",
  "replies": [{"comment_id": 123, "body": "Markdown reply to that review comment"}]
}
```

Fields:

- `outcome`:
  - `pr`: there are new commits on `branch`. The job pushes them to the pull request, posts each reply, then posts `comment` on the pull request.
  - `none`: nothing in the specs needed to change (every point was declined, or is a question for a person). The job posts the replies and `comment`.
  - `blocked`: something stops the revision. Make no commits you want kept. `comment` says exactly what is missing.
- `branch`: the pull request's branch, the one you are on. Empty unless `outcome` is `pr`.
- `replies`: one per review comment you acted on, keyed by the comment's `id` from `revision_feedback.md`. Only those ids are accepted; a reply to anything else is dropped.
- `comment`: the skill's round summary, in Markdown, with real line breaks. It is posted after the push, so don't say your work is only committed locally. Do not include secrets, environment variables or raw command output. Include {{run_url}} as the follow-along link.

Give real line breaks, not `\n` escapes.
