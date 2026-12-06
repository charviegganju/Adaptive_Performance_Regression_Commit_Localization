# Gateway adapter: get commits through the PERFHOUND gateway instead of calling git ourselves.
#
# The gateway (github.com/Kanika1779/PERFHOUND, perfhound.gateway) gives, for every commit between
# `good` and `bad` (first-parent, oldest first):
#   sha, parent, author, timestamp, message, changed files, diff,
#   changed / added / deleted FUNCTIONS (tree-sitter, Python and Java),
#   and - optionally, with a GitHub token - the pull request (title, body, linked issues).
#
# This file turns that CandidateCommit into the dict our steps already use, so step1 (instances),
# step4 (retrieval), step5 (LLM ranker) and step3 (search) all see commits in ONE format.
#
# Why it matters: the injected slow commit and the real commits now come out of the SAME code path,
# so the slow commit cannot be recognised by its format (the leak we found in October).

import os
import subprocess

from perfhound.gateway import Gateway
from perfhound.gateway.cache import Cache

MAX_DIFF = 2000                                             # characters kept per commit (same for every commit)
CACHE = os.path.abspath("data/gateway_cache.db")           # gateway's own SQLite cache, kept inside data/


def to_commit(c, max_diff=MAX_DIFF):
    """perfhound CandidateCommit -> the commit dict used by step1..step6."""
    return {
        "id": c.sha,
        "parent_id": c.parent,
        "author": c.author,
        "timestamp": c.timestamp.isoformat(),
        "message": c.message,
        "files": [f.path for f in c.files],
        "diff": c.diff[:max_diff],
        "changed_functions": list(c.changed_functions),
        "added_functions": list(c.added_functions),
        "deleted_functions": list(c.deleted_functions),
        "pr": None if c.pr is None else {"number": c.pr.number, "title": c.pr.title,
                                         "body": c.pr.body[:500], "url": c.pr.url},
    }


def github_provider():
    """GraphQL provider (50 commits per request) if a GitHub token is set, else None.
    Token: env PERFHOUND_GITHUB_TOKEN / GITHUB_TOKEN, or `python -m perfhound.gateway login`."""
    from perfhound.gateway.github import GitHubClient, GitHubGraphQLProvider, find_token

    token, _ = find_token()
    return GitHubGraphQLProvider(GitHubClient(token)) if token else None


def open_gateway(repo, github=False, time_rule=True):
    """Gateway on a local clone. github=True attaches PR data when a token is available."""
    provider = github_provider() if github else None
    if github and provider is None:
        print("  (no GitHub token found - PR data skipped; run `python -m perfhound.gateway login`)")
    return Gateway(repo, cache=Cache(CACHE), github=provider, time_rule=time_rule)


def candidates(gw, good, bad):
    """All commits after `good` up to `bad`, as commit dicts (oldest first)."""
    return [to_commit(c) for c in gw.get_candidates(good, bad)]


def single(gw, sha):
    """One commit (e.g. the injected slow commit), described exactly like the others."""
    parent = subprocess.run(["git", "-C", str(gw.repo), "rev-parse", sha + "^"],
                            capture_output=True, text=True, check=True).stdout.strip()
    (c,) = gw.get_candidates(parent, sha)
    return to_commit(c)


def last_n(gw, tag, n):
    """(good commit, the n commits after it up to `tag`) on the first-parent line."""
    shas = subprocess.run(["git", "-C", str(gw.repo), "rev-list", "--first-parent", f"-{n + 1}", tag],
                          capture_output=True, text=True, check=True).stdout.split()
    good = shas[-1]
    good_commit = single(gw, good)
    return good_commit, candidates(gw, good, shas[0])
