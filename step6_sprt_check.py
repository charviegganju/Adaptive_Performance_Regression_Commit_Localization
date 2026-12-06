# Step 6: check that SPRT keeps the error rates it promises.
#
# SPRT is set up with alpha = 0.01 and beta = 0.10, which promises:
#   - false alarm:  saying "slower" when nothing changed      -> at most about 1% of the time
#   - miss:         saying "same" when there IS a slowdown    -> at most about 10% of the time
#
# We test this many times on benchmark runs made from the same real ICPE noise as step 1:
#   A/A test: both commits have the same speed           -> every "slower" is a false alarm
#   A/B test: commit A is really slower by a known amount -> every "same" is a miss
# The old fixed test (always 10 runs + t-test) is checked the same way for comparison.

import csv
import json
import random

import matplotlib.pyplot as plt
import numpy as np

from step2_sprt import Benchmark, fixed_test, sprt_test

random.seed(7)

DATASET = "data/icpe-data-challenge-jmh/timeseries/"
BENCHMARKS = {
    "HdrHistogram": "HdrHistogram__HdrHistogram#bench.HdrHistogramEncodingBench.encodeIntoCompressedByteBuffer#latencySeriesName=case3&numberOfSignificantValueDigits=3.json",
    "prometheus": "prometheus__client_java#io.prometheus.benchmark.SummaryBenchmark.prometheusSimpleSummaryChildBenchmark#.json",
}
SLOWDOWNS = [0.01, 0.02, 0.05, 0.10]   # the real slowdowns used in step 1
TRIALS = 2000                          # tests per setting (more = more precise, slower)
ALPHA, BETA = 0.01, 0.10               # must match the defaults in step2_sprt.py
WARMUP, MAX_RUNS = 500, 30


def one_run(steady):
    """Same as step 1: one benchmark run = average of 1000 iterations from a random real fork."""
    fork = random.randrange(steady.shape[0])
    start = random.randrange(steady.shape[1] - 1000)
    return float(steady[fork, start:start + 1000].mean())


def trial(steady, true_slowdown, design_delta, test):
    """One comparison of commit A against commit B. Returns (decision, runs used)."""
    runs = {"A": [one_run(steady) * (1 + true_slowdown) for _ in range(MAX_RUNS)],
            "B": [one_run(steady) for _ in range(MAX_RUNS)]}
    bench = Benchmark(runs)
    if test == "sprt":
        decision, _, _ = sprt_test(bench, "A", "B", design_delta, alpha=ALPHA, beta=BETA, max_runs=MAX_RUNS)
    else:
        decision, _, _ = fixed_test(bench, "A", "B")
    return decision, bench.executions


rows = []
for project, file in BENCHMARKS.items():
    steady = np.array(json.load(open(DATASET + file)))[:, WARMUP:]
    for slowdown in SLOWDOWNS:
        design_delta = slowdown / 2          # step 3 tells SPRT to look for half the observed slowdown
        for test in ["sprt", "fixed"]:
            for kind, true_slowdown in [("A/A", 0.0), ("A/B", slowdown)]:
                results = [trial(steady, true_slowdown, design_delta, test) for _ in range(TRIALS)]
                decisions = [d for d, _ in results]
                rows.append({
                    "project": project, "slowdown": slowdown, "test": test, "kind": kind,
                    "said_slower": decisions.count("slower") / TRIALS,
                    "said_same": decisions.count("same") / TRIALS,
                    "unsure": decisions.count("unsure") / TRIALS,
                    "avg_runs": float(np.mean([r for _, r in results])),
                })
        print(f"{project}: {slowdown:.0%} done")

with open("sprt_check.csv", "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)


def get(project, slowdown, test, kind):
    return next(r for r in rows if (r["project"], r["slowdown"], r["test"], r["kind"]) ==
                (project, slowdown, test, kind))


print(f"\nSPRT promises: false alarm <= {ALPHA:.0%}, miss <= {BETA:.0%}   ({TRIALS} tests per cell)")
print(f"{'project':13} {'slowdown':>8} | {'test':5} | {'false alarm':>11} {'detected':>9} {'missed':>7}"
      f" {'unsure':>7} | {'runs (A/A)':>10} {'runs (A/B)':>10}")
for project in BENCHMARKS:
    for slowdown in SLOWDOWNS:
        for test in ["sprt", "fixed"]:
            aa, ab = get(project, slowdown, test, "A/A"), get(project, slowdown, test, "A/B")
            flag = " <- above alpha" if test == "sprt" and aa["said_slower"] > 2 * ALPHA else ""
            flag += " <- above beta" if test == "sprt" and ab["said_same"] > 1.5 * BETA else ""
            print(f"{project:13} {slowdown:8.0%} | {test:5} | {aa['said_slower']:11.1%} "
                  f"{ab['said_slower']:9.1%} {ab['said_same']:7.1%} {ab['unsure'] + aa['unsure']:7.1%} | "
                  f"{aa['avg_runs']:10.1f} {ab['avg_runs']:10.1f}{flag}")

# ---- figure: error rates and cost, SPRT vs fixed 10 runs
fig, axes = plt.subplots(1, 3, figsize=(14, 4))
x = np.arange(len(SLOWDOWNS))
labels = [f"{s:.0%}" for s in SLOWDOWNS]
for p, project in enumerate(BENCHMARKS):
    marker = ["o", "s"][p]
    for test, style in [("sprt", "-"), ("fixed", "--")]:
        name = f"{project} ({'SPRT' if test == 'sprt' else 'fixed 10'})"
        axes[0].plot(x, [get(project, s, test, "A/A")["said_slower"] for s in SLOWDOWNS], style, marker=marker, label=name)
        axes[1].plot(x, [get(project, s, test, "A/B")["said_slower"] for s in SLOWDOWNS], style, marker=marker, label=name)
        axes[2].plot(x, [get(project, s, test, "A/B")["avg_runs"] for s in SLOWDOWNS], style, marker=marker, label=name)
axes[0].axhline(ALPHA, color="red", lw=1, ls=":", label=f"alpha = {ALPHA}")
axes[1].axhline(1 - BETA, color="red", lw=1, ls=":", label=f"1 - beta = {1 - BETA}")
titles = ["False alarms (no real change)", "Slowdowns detected", "Benchmark runs per test (A/B)"]
for ax, title in zip(axes, titles):
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_xlabel("real slowdown of commit A")
    ax.set_title(title)
axes[0].set_ylabel("share of tests")
axes[2].legend(fontsize=7)
axes[0].legend(fontsize=7)
plt.tight_layout()
plt.savefig("sprt_check.png", dpi=150)
print("\nSaved sprt_check.csv and sprt_check.png")
