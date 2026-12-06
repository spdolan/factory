#!/usr/bin/env bash
# Revision inputs, built from the trusted default-branch checkout before the agent runs.
# Writes revision_feedback.md (the feedback to act on, trusted authors only), then checks out the
# PR's branch at its head so the agent commits on top of it. When there is nothing to act on, it
# writes $FACTORY_INPUTS/skip-agent and the agent doesn't run.
# Env: GH_TOKEN, REPO, ITEM (the PR), HEAD_SHA, FACTORY_INPUTS.
set -euo pipefail
script=.claude/skills/spec-revise/scripts/collect_feedback.py

gh api "repos/$REPO/pulls/$ITEM" > pr_meta.json
test "$(jq -r '.head.sha' pr_meta.json)" = "$HEAD_SHA"
head_ref="$(jq -r '.head.ref' pr_meta.json)"
gh api --paginate --slurp "repos/$REPO/pulls/$ITEM/reviews?per_page=100" | jq '[.[][]]' > reviews.json
gh api --paginate --slurp "repos/$REPO/pulls/$ITEM/comments?per_page=100" | jq '[.[][]]' > review_comments.json
gh api --paginate --slurp "repos/$REPO/issues/$ITEM/comments?per_page=100" | jq '[.[][]]' > issue_comments.json
# Threads resolved on GitHub, by their first comment's id (REST doesn't say which are resolved).
# shellcheck disable=SC2016 # GraphQL variables, not shell
gh api graphql --paginate -F owner="${REPO%/*}" -F name="${REPO#*/}" -F number="$ITEM" -f query='
  query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
    repository(owner: $owner, name: $name) { pullRequest(number: $number) {
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved comments(first: 1) { nodes { databaseId } } } } } } }' \
  | jq -s '[.[].data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved) | .comments.nodes[0].databaseId]' \
  > resolved_threads.json

mkdir -p "$FACTORY_INPUTS"
python3 "$script" --pr-meta pr_meta.json --reviews reviews.json --comments review_comments.json \
  --issue-comments issue_comments.json --resolved resolved_threads.json --out revision_feedback.md \
  --skip-file "$FACTORY_INPUTS/skip-agent"
cp revision_feedback.md "$FACTORY_INPUTS/"
echo revision_feedback.md >> .git/info/exclude # input, never part of the revision
rm -f pr_meta.json reviews.json review_comments.json issue_comments.json resolved_threads.json

# The checkout fetched every branch (fetch-depth: 0). Work on the PR's branch at the head the plan
# resolved; "Record the starting commit" then takes it as the base the revision builds on.
git cat-file -e "$HEAD_SHA^{commit}"
git checkout --quiet -B "$head_ref" "$HEAD_SHA"
echo "on $head_ref at $HEAD_SHA"
