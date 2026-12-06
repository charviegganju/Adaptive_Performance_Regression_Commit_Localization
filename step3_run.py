# Step 3: find the culprit in every instance with several methods and compare them.

import csv
import glob
import json
import random

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from step2_sprt import Benchmark, fixed_test, sprt_test
from step4_hybrid_retrieval import bm25_scores, build_query, commit_text, hybrid_rank, ranks
from step5_llm_ranker import PROVIDER, llm_rank

KEYWORDS = ["for (", "while (", "new ", "String.format", "contains(", "synchronized", "Files."]


def rank_commits(instance):
    """Simple ranker: commits whose added lines contain 'slow-looking' code come first.
    (Later this is replaced by the LLM.) It never sees culprit_id or measurements."""
    bench_words = instance["benchmark_context"]["benchmark"].lower()
    scores = []
    for c in instance["commits"]:
        added = [l for l in c["diff"].split("\n") if l.startswith("+")]
        score = sum(k in l for l in added for k in KEYWORDS)
        if any(f.split("/")[-1].replace(".java", "").lower() in bench_words for f in c["files"]):
            score += 2
        scores.append(score)
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    return [instance["commits"][i]["id"] for i in order]


def linear_scan(instance, bench, test):
    """Check commits oldest -> newest: is it slower than its parent?"""
    for c in instance["commits"]:
        if test(bench, c["id"], c["parent_id"])[0] == "slower":
            return c["id"]
    return None


def ranked_search(instance, bench, test, ranker=rank_commits):
    """Our method: test commits in the order the ranker suggests, using SPRT for every test.
    A commit is the culprit if it is slower than good but its parent is not.

    Every test result also rules out other commits (there is one culprit and commits are in
    history order): if commit i is NOT slower than good, the culprit comes after i, so commits
    0..i are eliminated. If commit i IS slower, the culprit is at i or before, so later commits
    are eliminated. The ranker's order is kept; eliminated commits are just skipped."""
    ids = [c["id"] for c in instance["commits"]]
    good = instance["good_id"]
    lo, hi = -1, len(ids) - 1                     # culprit is somewhere in (lo, hi]

    def slower(i):
        return i >= 0 and test(bench, ids[i], good)[0] == "slower"

    for c in ranker(instance):
        i = ids.index(c)
        if not lo < i <= hi:                      # already ruled out by earlier tests
            continue
        if hi - lo == 1:                          # only one commit left: it must be the culprit
            return ids[hi]
        if slower(i):
            hi = i
            if i - 1 == lo or not slower(i - 1):  # parent is good (known or tested) -> found it
                return c
            hi = i - 1
        else:
            lo = i
    return ids[hi] if hi - lo == 1 else None


def bm25_rank(instance):
    """BM25 alone (message, files, gateway function names, added code)."""
    r = ranks(bm25_scores(build_query(instance), [commit_text(c) for c in instance["commits"]]))
    ids = [c["id"] for c in instance["commits"]]
    return [ids[i] for i in sorted(range(len(ids)), key=lambda i: r[i])]


def oracle(instance):
    """Lower bound only: the culprit first. Uses the answer, so it is NOT a method."""
    ids = [c["id"] for c in instance["commits"]]
    return [instance["culprit_id"]] + [i for i in ids if i != instance["culprit_id"]]


def chronological(instance):
    return [c["id"] for c in instance["commits"]]


def random_order(instance):
    ids = chronological(instance)
    random.Random(instance["instance_id"]).shuffle(ids)
    return ids

def main():
    USE_LLM = PROVIDER != "mock"
    if not USE_LLM:
        print("No LLM configured (LLM_PROVIDER not set): LLM methods are skipped, not faked.\n"
              "Set LLM_PROVIDER (see step5_llm_ranker.py) and run again to add them.\n")

    rows = []
    for path in sorted(glob.glob("instances/*.json")):
        instance = json.load(open(path))
        measurements = json.load(open(path.replace("instances", "measurements")))
        delta = max(instance["benchmark_context"]["observed_slowdown"] / 2, 0.01)
        sprt = lambda b, x, y: sprt_test(b, x, y, delta)

        methods = {
            "Linear scan, 10 runs": (linear_scan, fixed_test),
            "Linear scan + SPRT": (linear_scan, sprt),
            "Random order + SPRT": (lambda i, b, t: ranked_search(i, b, t, random_order), sprt),
            "Keyword ranker + SPRT": (ranked_search, sprt),
            "BM25 + SPRT": (lambda i, b, t: ranked_search(i, b, t, bm25_rank), sprt),
            "Hybrid retrieval + SPRT": (lambda i, b, t: ranked_search(i, b, t, hybrid_rank), sprt),
        }
        if USE_LLM:
            methods["LLM rank, 10 runs"] = (lambda i, b, t: ranked_search(i, b, t, llm_rank), fixed_test)
            methods["LLM rank + SPRT (ours)"] = (lambda i, b, t: ranked_search(i, b, t, llm_rank), sprt)
        methods["Oracle order + SPRT (bound)"] = (lambda i, b, t: ranked_search(i, b, t, oracle), sprt)
        for name, (search, test) in methods.items():
            bench = Benchmark(measurements)
            found = search(instance, bench, test)
            correct = found == instance["culprit_id"]
            rows.append({"instance": instance["instance_id"], "delta": instance["meta"]["delta"],
                         "window": instance["meta"].get("window", len(instance["commits"]) - 1),
                         "method": name, "correct": correct, "executions": bench.executions})
            print(f"{instance['instance_id']:14} {name:37} correct={correct}  runs={bench.executions}")

    with open("results.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    print("\nSummary")
    names, avg_runs = [], []
    for name in dict.fromkeys(r["method"] for r in rows):
        mine = [r for r in rows if r["method"] == name]
        accuracy = sum(r["correct"] for r in mine) / len(mine)
        runs = sum(r["executions"] for r in mine) / len(mine)
        worst = max(r["executions"] for r in mine)
        print(f"{name:37} accuracy={accuracy:.0%}  average runs={runs:5.1f}  worst case={worst}")
        names.append(name)
        avg_runs.append(runs)

    plt.figure(figsize=(9, 4.5))
    colors = ["tab:blue" if "(ours)" in n else "lightgrey" if "(bound)" in n else "grey" for n in names]
    plt.barh(names, avg_runs, color=colors)
    plt.gca().invert_yaxis()
    plt.xlabel("average benchmark runs needed")
    plt.title(f"Cost of finding the culprit commit ({len(rows) // len(names)} instances)")
    plt.tight_layout()
    plt.savefig("results.png", dpi=150)
    print("\nSaved results.csv and results.png")


if __name__ == "__main__":
    main()
