# Step 8: break the step3 results down by history length (window) and by slowdown size (delta).
#
# Question: WHEN does a good testing order help, and when does SPRT struggle?
#   - longer windows -> more commits to search -> the order should matter more
#   - smaller slowdowns -> closer to the noise -> SPRT needs more runs and errs more often
#
# Reads results.csv (run step3_run.py first). Writes breakdown.md and breakdown.png.

import csv
from collections import defaultdict

import matplotlib.pyplot as plt

rows = list(csv.DictReader(open("results.csv")))
for r in rows:
    r["correct"] = r["correct"] == "True"
    r["executions"] = int(r["executions"])
    r["delta"] = float(r["delta"])
    r["window"] = int(r["window"])

methods = list(dict.fromkeys(r["method"] for r in rows))
windows = sorted({r["window"] for r in rows})
deltas = sorted({r["delta"] for r in rows})


def summary(key):
    """{method: {value: (accuracy, average runs, n)}}"""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["method"], r[key])].append(r)
    out = defaultdict(dict)
    for (m, v), g in groups.items():
        out[m][v] = (sum(x["correct"] for x in g) / len(g), sum(x["executions"] for x in g) / len(g), len(g))
    return out


by_window, by_delta = summary("window"), summary("delta")


def table(title, by, values, label):
    lines = [f"### {title}", "", "| Method | " + " | ".join(label(v) for v in values) + " |",
             "|---|" + "---|" * len(values)]
    for m in methods:
        cells = []
        for v in values:
            acc, runs, _ = by[m][v]
            cells.append(f"{runs:.1f} runs, {acc:.0%}")
        lines.append(f"| {m} | " + " | ".join(cells) + " |")
    n = by[methods[0]][values[0]][2]
    return lines + ["", f"Each cell: average benchmark runs, share of instances with the right culprit ({n} instances per column).", ""]


md = ["# Results by history length and slowdown", ""]
md += table("By window (commits between good and bad)", by_window, windows, lambda v: f"{v} commits")
md += table("By slowdown (delta)", by_delta, deltas, lambda v: f"{v:.0%}")
open("breakdown.md", "w", encoding="utf-8").write("\n".join(md))
print("\n".join(md))

# ---- figure
show = [m for m in methods if "10 runs" not in m]          # fixed-10 methods are far off the scale
fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
for m in show:
    style = dict(lw=2.5, color="tab:blue") if "(ours)" in m else dict(ls=":", color="grey") if "(bound)" in m else {}
    axes[0].plot(windows, [by_window[m][w][1] for w in windows], marker="o", label=m, **style)
    axes[1].plot([d * 100 for d in deltas], [by_delta[m][d][0] * 100 for d in deltas], marker="o", label=m, **style)
axes[0].set_xlabel("commits between good and bad")
axes[0].set_ylabel("average benchmark runs")
axes[0].set_yscale("log")
axes[0].set_yticks([10, 20, 50, 100, 200])
axes[0].set_yticklabels(["10", "20", "50", "100", "200"])
axes[0].minorticks_off()
axes[0].set_xticks(windows)
axes[0].set_title("Cost grows with history length")
axes[1].set_xlabel("real slowdown (%)")
axes[1].set_ylabel("right culprit (% of instances)")
axes[1].set_xticks([d * 100 for d in deltas])
axes[1].set_ylim(0, 105)
axes[1].set_title("Accuracy by slowdown size")
for ax in axes:
    ax.grid(alpha=0.3)
axes[1].legend(fontsize=8, loc="lower right")
plt.tight_layout()
plt.savefig("breakdown.png", dpi=150)
print("Saved breakdown.md and breakdown.png")
