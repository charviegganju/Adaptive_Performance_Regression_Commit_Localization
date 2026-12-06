# Step 7: rank the commits of a REAL repository range, using the PERFHOUND gateway.
#
# Steps 1-6 work on injected regressions. This step runs our rankers on any real git history:
#   python step7_real_repo.py https://github.com/networkx/networkx --good networkx-3.2 --bad networkx-3.3 \
#          --benchmark nx.has_path --expected eec4012
#   python step7_real_repo.py https://github.com/psf/requests/compare/v2.32.3...v2.32.4 --benchmark "requests.get"
#   python step7_real_repo.py data/HdrHistogram --good HdrHistogram-2.1.11 --bad HdrHistogram-2.1.12 \
#          --benchmark AbstractHistogram.encodeIntoCompressedByteBuffer
#
# What happens:
#   1. gateway: clone (partial, only what is needed) -> every first-parent commit good..bad with files, diff,
#      changed functions, and with --github (token) the pull request title/body.
#   2. rankers: BM25, hybrid retrieval (step4) and - if LLM_PROVIDER is set - the LLM ranker (step5).
#   3. report: reports/<name>.md (top suspects per ranker, reasons from the LLM) and real_cases/<name>.json
#      (the candidate list in our instance format, ready for measurement).
#
# This step does NOT run the benchmark: measuring real commits (checkout, build, SPRT) is what
# `perfhound localize` does in the PERFHOUND repo. Here we only produce the testing order.

import argparse
import json
import os
import re

from perfhound.gateway.fetcher import RepoFetcher, is_remote
from perfhound.gateway.github.links import is_github, parse_compare

import gateway_adapter as ga
from step4_hybrid_retrieval import bm25_scores, build_query, commit_text, hybrid_rank, ranks
from step5_llm_ranker import MODEL, PROVIDER, llm_rank, llm_scores

parser = argparse.ArgumentParser(description="Rank the commits of a real range with our rankers.")
parser.add_argument("repo", help="GitHub link, compare link (…/compare/GOOD...BAD) or local folder")
parser.add_argument("--good", help="last fast commit / tag (not needed with a compare link)")
parser.add_argument("--bad", help="first slow commit / tag (not needed with a compare link)")
parser.add_argument("--benchmark", required=True, help="what got slower, e.g. nx.has_path or Class.method")
parser.add_argument("--expected", help="known culprit sha (prefix), only to report its rank")
parser.add_argument("--github", action="store_true", help="attach pull requests (needs a GitHub token)")
parser.add_argument("--top", type=int, default=10, help="suspects shown per ranker")
args = parser.parse_args()

# ---------------------------------------------------------------- 1. gateway
repo, good, bad = args.repo, args.good, args.bad
if is_github(repo) and "/compare/" in repo:
    ref, good, bad = parse_compare(repo)
    repo = f"https://github.com/{ref.slug}"
if not good or not bad:
    parser.error("give --good and --bad, or a compare link")

if is_remote(repo):
    fetcher = RepoFetcher()
    print(f"fetching {repo} (partial clone, first time can take a minute) ...")
    path = fetcher.fetch(repo)
    missing = fetcher.ensure_commits(path, [good, bad])
    if missing:
        raise SystemExit(f"not found in {repo}: {missing}")
else:
    path = repo

gw = ga.open_gateway(path, github=args.github, time_rule=True)
commits = ga.candidates(gw, good, bad)
stats = gw.last_stats
gw.close()
if not commits:
    raise SystemExit("no commits between good and bad")

name = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{os.path.basename(str(path).rstrip('/'))}-{good}-{bad}")[:80]
instance = {
    "instance_id": f"real-{name}",
    "good_id": commits[0]["parent_id"],
    "bad_id": commits[-1]["id"],
    "commits": commits,
    "benchmark_context": {"project": os.path.basename(str(path).rstrip("/")), "benchmark": args.benchmark,
                          "observed_slowdown": None},
    "meta": {"source": "real repository via perfhound gateway", "repo": args.repo, "good": good, "bad": bad},
}
os.makedirs("real_cases", exist_ok=True)
json.dump(instance, open(f"real_cases/{name}.json", "w"), indent=2)

with_fn = sum(bool(c["changed_functions"] or c["added_functions"] or c["deleted_functions"]) for c in commits)
with_pr = sum(c["pr"] is not None for c in commits)
print(f"gateway: {len(commits)} commits, {with_fn} with changed functions, {with_pr} with a PR "
      f"({stats.seconds:.1f} s, {stats.github_requests} GitHub requests)")
for w in stats.github_warnings:
    print("  github:", w)

# ---------------------------------------------------------------- 2. rankers
docs = [commit_text(c) for c in commits]
query = build_query(instance)
ids = [c["id"] for c in commits]
bm25_rank = ranks(bm25_scores(query, docs))
order = {
    "BM25": [ids[i] for i in sorted(range(len(ids)), key=lambda i: bm25_rank[i])],
    "Hybrid retrieval": hybrid_rank(instance),
}
reasons = {}
if PROVIDER != "mock":
    print(f"LLM ranker: {PROVIDER} / {MODEL} - one call per commit, cached in llm_cache/ ...")
    order["LLM"] = llm_rank(instance)
    _, why = llm_scores(instance)
    reasons = dict(zip(ids, why))
else:
    print("LLM ranker skipped (set LLM_PROVIDER, see step5_llm_ranker.py)")

expected = None
if args.expected:
    match = [i for i in ids if i.startswith(args.expected)]
    expected = match[0] if match else None
    if expected is None:
        print(f"note: expected commit {args.expected} is not in the range")

# ---------------------------------------------------------------- 3. report
by_id = {c["id"]: c for c in commits}


def short(text, n=70):
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1] + "…"


lines = [f"# Suspects for `{args.benchmark}` in {args.repo}", "",
         f"Range `{good}` → `{bad}`: **{len(commits)} commits** from the PERFHOUND gateway "
         f"({with_fn} with changed functions, {with_pr} with a pull request).", ""]
if expected:
    lines += ["| Ranker | Rank of the expected culprit |", "|---|---|"]
    lines += [f"| {r} | {o.index(expected) + 1} of {len(o)} |" for r, o in order.items()]
    lines.append("")
for ranker, o in order.items():
    lines += [f"## {ranker}: top {min(args.top, len(o))}", "",
              "| # | Commit | Message | Changed functions |" + (" LLM reason |" if ranker == "LLM" else ""),
              "|---|---|---|---|" + ("---|" if ranker == "LLM" else "")]
    for k, sha in enumerate(o[:args.top], 1):
        c = by_id[sha]
        fns = c["changed_functions"] + c["added_functions"] + c["deleted_functions"]
        mark = " ✔" if sha == expected else ""
        row = (f"| {k} | `{sha[:8]}`{mark} | {short(c['message'], 60)} | "
               f"{short(', '.join(f.split('(')[0].split('.')[-1] for f in fns[:4]) or '—', 50)} |")
        if ranker == "LLM":
            row += f" {short(reasons.get(sha, ''), 60)} |"
        lines.append(row)
    lines.append("")
lines += ["Next: measure the suspects in this order with `perfhound localize` (PERFHOUND repo), or replay "
          "recorded runs through step3's SPRT search.", ""]

os.makedirs("reports", exist_ok=True)
open(f"reports/{name}.md", "w", encoding="utf-8").write("\n".join(lines))
print("\n".join(lines[:4 + (len(order) + 3 if expected else 0)]))
print(f"Saved reports/{name}.md and real_cases/{name}.json")
