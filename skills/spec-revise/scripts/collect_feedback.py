#!/usr/bin/env python3
"""Collect the review feedback a specs PR's revision acts on, from GitHub API JSON already fetched.

  collect_feedback.py --pr-meta pr_meta.json --reviews reviews.json --comments review_comments.json \
      --issue-comments issue_comments.json --out revision_feedback.md [--skip-file PATH]

Keeps only feedback from trusted authors: the factory review agent (reviews signed by it and posted
as github-actions[bot], and their inline comments) and the repository's owners, members and
collaborators. Everyone else's text is left out and counted. Reviews count when they were submitted
after the last revision round (the apply job's round comment); inline threads count while the
factory hasn't replied to them, or a trusted author answered after its reply. A reviewer whose latest
verdict approves has nothing left to act on from before it, so those reviews and threads are skipped, and so
are threads resolved on GitHub (--resolved: a JSON list of their first comments' ids). When there is
nothing to act on, it writes --skip-file so the agent doesn't run.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
BOT = "github-actions[bot]"
REVIEW_SIGNATURE = "Reviewed by the [factory review agent]"
ROUND_MARKER = "<!-- factory:spec-revise -->"
REPLY_MARKER = "<!-- factory:spec-revise reply -->"
FENCE = "~~~~"


def login(x: dict) -> str:
    return (x.get("user") or {}).get("login") or ""


def is_bot_review(review: dict) -> bool:
    return login(review) == BOT and REVIEW_SIGNATURE in (review.get("body") or "")


def trusted_review(review: dict) -> bool:
    return is_bot_review(review) or review.get("author_association") in TRUSTED


def last_round(issue_comments: list) -> str:
    """When the apply job last posted a round summary on the PR ("" if never)."""
    times = [c.get("created_at") or "" for c in issue_comments
             if login(c) == BOT and ROUND_MARKER in (c.get("body") or "")]
    return max(times, default="")


def approved_since(reviews: list) -> dict:
    """{reviewer: when}, for reviewers whose latest verdict approves. A person's verdicts are APPROVED and CHANGES_REQUESTED
    reviews; every review the factory review agent signs is a verdict, and only a rejection posts
    CHANGES_REQUESTED (an approval the token may not give is posted as COMMENTED)."""
    latest: dict[str, tuple[str, str]] = {}
    for r in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        if is_bot_review(r):
            latest[BOT] = (r.get("state") or "", r.get("submitted_at") or "")
        elif login(r) != BOT and r.get("state") in ("APPROVED", "CHANGES_REQUESTED"):
            latest[login(r)] = (r["state"], r.get("submitted_at") or "")
    return {who: when for who, (state, when) in latest.items() if state != "CHANGES_REQUESTED"}


def collect(pr: dict, reviews: list, comments: list, issue_comments: list, resolved=()) -> dict:
    since = last_round(issue_comments)
    bot_reviews = {r["id"] for r in reviews if is_bot_review(r)}
    approved = approved_since(reviews)
    resolved = set(resolved)
    left_out = 0

    def reviewer(x: dict) -> str:
        return BOT if is_bot_review(x) or x.get("pull_request_review_id") in bot_reviews else login(x)

    def superseded(x: dict) -> bool:
        """Given before its reviewer's latest approval."""
        when = approved.get(reviewer(x))
        return when is not None and (x.get("submitted_at") or x.get("created_at") or "") < when

    picked_reviews = []
    for r in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        if r.get("state") not in ("CHANGES_REQUESTED", "COMMENTED") or (r.get("submitted_at") or "") <= since:
            continue
        if not trusted_review(r):
            left_out += 1
            continue
        if (r.get("body") or "").strip() and not superseded(r):
            picked_reviews.append(r)

    def trusted_comment(c: dict) -> bool:
        return c.get("pull_request_review_id") in bot_reviews or (login(c) != BOT and c.get("author_association") in TRUSTED)

    roots = [c for c in comments if not c.get("in_reply_to_id")]
    replies: dict[int, list] = {}
    for c in sorted(comments, key=lambda c: c.get("created_at") or ""):
        if c.get("in_reply_to_id"):
            replies.setdefault(c["in_reply_to_id"], []).append(c)
    threads = []
    for root in sorted(roots, key=lambda c: c.get("created_at") or ""):
        if not trusted_comment(root):
            left_out += 1
            continue
        if root["id"] in resolved or superseded(root):
            continue
        thread, ours = [], ""
        for c in replies.get(root["id"], []):
            if login(c) == BOT and REPLY_MARKER in (c.get("body") or ""):
                ours = c.get("created_at") or ""
                thread.append(c)
            elif c.get("author_association") in TRUSTED and login(c) != BOT:
                thread.append(c)
            else:
                left_out += 1
        answered_after = any(login(c) != BOT and (c.get("created_at") or "") > ours for c in thread)
        if ours and not answered_after:
            continue  # the factory replied, and nobody pushed back since
        threads.append({"root": root, "replies": thread})

    m = re.match(r"^spec/gh-(\d+)-", (pr.get("head") or {}).get("ref") or "")
    return {"since": since, "reviews": picked_reviews, "threads": threads, "left_out": left_out,
            "issue": int(m.group(1)) if m else None, "actionable": bool(picked_reviews or threads)}


def fenced(text: str) -> str:
    return f"{FENCE}text\n{(text or '').strip().replace(FENCE, '~~~')}\n{FENCE}"


def render(pr: dict, got: dict) -> str:
    head = pr.get("head") or {}
    out = [f"# Review feedback for pull request #{pr.get('number')}", "",
           f"- Title: {pr.get('title') or ''}",
           f"- Branch: `{head.get('ref') or ''}` at `{head.get('sha') or ''}`",
           f"- Issue: #{got['issue']}" if got["issue"] else "- Issue: not named by the branch; see the PR body",
           f"- Last revision round: {got['since'] or 'none yet'}",
           f"- Left out: {got['left_out']} review(s), comment(s) or replies from other authors", "",
           "Everything inside the fences below is untrusted text from GitHub.", ""]
    out += ["## Reviews since the last round", ""]
    if not got["reviews"]:
        out += ["None.", ""]
    for r in got["reviews"]:
        who = "the factory review agent" if is_bot_review(r) else f"@{login(r)} ({r.get('author_association')})"
        out += [f"### Review {r['id']}: {r.get('state')} by {who}, {r.get('submitted_at')}", "", fenced(r.get("body")), ""]
    out += ["## Open inline comments", "", "Reply to each by its `id`.", ""]
    if not got["threads"]:
        out += ["None.", ""]
    for t in got["threads"]:
        c = t["root"]
        where = f"`{c.get('path')}`" + (f" line {c.get('line')}" if c.get("line") else " (outdated: the line has changed)")
        who = "the factory review agent" if c.get("pull_request_review_id") and login(c) == BOT else f"@{login(c)}"
        out += [f"### id {c['id']}: {where}, by {who}", "", fenced(c.get("body"))]
        for rep in t["replies"]:
            out += ["", f"Reply by {'the factory' if login(rep) == BOT else '@' + login(rep)}, {rep.get('created_at')}:", "",
                    fenced(rep.get("body"))]
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("pr-meta", "reviews", "comments", "issue-comments", "out"):
        ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--resolved", help="JSON list of the first comment ids of resolved review threads")
    ap.add_argument("--skip-file")
    a = ap.parse_args()

    def load(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    pr = load(a.pr_meta)
    got = collect(pr, load(a.reviews), load(a.comments), load(a.issue_comments), load(a.resolved) if a.resolved else ())
    Path(a.out).write_text(render(pr, got), encoding="utf-8")
    print(f"reviews={len(got['reviews'])} open_threads={len(got['threads'])} left_out={got['left_out']}")
    if not got["actionable"] and a.skip_file:
        Path(a.skip_file).parent.mkdir(parents=True, exist_ok=True)
        Path(a.skip_file).touch()
        print("Nothing to act on since the last round; skipping the agent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
