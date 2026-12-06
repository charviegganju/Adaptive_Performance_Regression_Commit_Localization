# Step 1: make test instances.
# Commits are read through the PERFHOUND gateway (gateway_adapter.py): files, diff and the
# changed Java functions come from the same code path for real commits and for the slow commit.
# For each project and window size: take the last N real commits before a release, insert one
# slow commit at a random position, and create benchmark measurements using real noise from the
# ICPE 2023 JMH dataset.
#
# The slow commit is a REAL git commit: we check out its parent, edit the real source file,
# and commit it with an author and date that fit between its neighbours. Its diff is then made
# by `git diff`, exactly like the real commits, so it cannot be recognised by its format.

import json
import os
import random
import re
import shutil
import subprocess
from datetime import datetime

import numpy as np

import gateway_adapter as ga

random.seed(42)

DATASET = "data/icpe-data-challenge-jmh/timeseries/"
WORK = os.path.abspath("data/_worktrees")     # scratch checkouts used to create the slow commits

PROJECTS = [
    {
        "name": "HdrHistogram",
        "repo": "data/HdrHistogram",
        "tag": "HdrHistogram-2.1.12",
        "benchmark": "HdrHistogram__HdrHistogram#bench.HdrHistogramEncodingBench.encodeIntoCompressedByteBuffer#latencySeriesName=case3&numberOfSignificantValueDigits=3.json",
        "file": "src/main/java/org/HdrHistogram/AbstractHistogram.java",
        "method": "encodeIntoCompressedByteBuffer",
    },
    {
        "name": "prometheus",
        "repo": "data/client_java",
        "tag": "parent-0.9.0",
        "benchmark": "prometheus__client_java#io.prometheus.benchmark.SummaryBenchmark.prometheusSimpleSummaryChildBenchmark#.json",
        "file": "simpleclient/src/main/java/io/prometheus/client/Summary.java",
        "method": "observe",
    },
]

WINDOWS = [20, 50, 100]               # how many real commits between good and bad
DELTAS = [0.01, 0.02, 0.05, 0.10]     # how much slower the culprit makes the benchmark

# Slow code patterns (several commit messages each, picked at random). The messages sound
# harmless on purpose: in real projects, costly changes rarely say "this makes it slower".
PATTERNS = [
    (["Add consistency check", "Validate internal state", "Add sanity check"],
     ["long checksum = 0;", "for (int i = 0; i < 1000; i++) { checksum += i * 31; }"]),
    (["Add debug context", "Improve diagnostics", "Track caller for debugging"],
     ["StringBuilder context = new StringBuilder();",
      "context.append(getClass().getName()).append(System.identityHashCode(this));"]),
    (["Normalize order", "Keep ordering stable", "Deduplicate entries"],
     ["java.util.List<Integer> order = new java.util.ArrayList<>();",
      "for (int i = 0; i < 50; i++) { if (!order.contains(i)) order.add(i); }"]),
    (["Add label for logs", "Tag operations for tracing", "Add trace id"],
     ["String label = String.format(\"%s-%d\", getClass().getSimpleName(), System.nanoTime());"]),
    (["Defensive copy of buffer", "Avoid sharing internal array", "Copy state before use"],
     ["long[] snapshot = new long[256];", "System.arraycopy(new long[256], 0, snapshot, 0, 256);"]),
    (["Check name format", "Validate identifier", "Stricter name validation"],
     ["boolean valid = java.util.regex.Pattern.compile(\"[a-zA-Z_:][a-zA-Z0-9_:]*\")",
      "        .matcher(getClass().getSimpleName()).matches();"]),
]

WARMUP = 500           # ignore first 500 iterations of every fork
RUNS_PER_COMMIT = 40   # how many benchmark runs we prepare per commit


def git(repo, *args, env=None):
    result = subprocess.run(["git", "-c", "core.autocrlf=false", "-C", repo, *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env={**os.environ, **(env or {})})
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout


def authors_of(repo, tag, n):
    """(name, email) of people who committed in the window: the slow commit gets one of them."""
    log = git(repo, "log", "--first-parent", f"-{n + 1}", "--format=%an|%ae", tag)
    return sorted({tuple(line.split("|", 1)) for line in log.strip().split("\n")})


def insert_slow_code(source, method, code_lines):
    """Put the slow code at the start of the body of the benchmarked method."""
    lines = source.split("\n")
    declaration = re.compile(rf"^\s*(public|protected|private|static|final|synchronized)\b[^;=*]*\b{method}\s*\(")
    for i, line in enumerate(lines):
        if declaration.search(line):
            j = i
            while "{" not in lines[j]:            # signature can span several lines
                j += 1
            body = lines[j + 1]
            indent = body[:len(body) - len(body.lstrip())] or "        "
            new = [indent + c for c in code_lines]
            return "\n".join(lines[:j + 1] + new + lines[j + 1:])
    return None


def make_slow_commit(gw, project, parent, next_commit, authors, messages, code_lines):
    """Create a real git commit on top of `parent` that adds the slow code,
    then describe it through the gateway, exactly like every real commit."""
    path = os.path.join(WORK, project["name"])
    if not os.path.exists(path):
        git(project["repo"], "worktree", "add", "--detach", path, parent["id"])
    git(path, "checkout", "--detach", "--force", parent["id"])

    file_path = os.path.join(path, project["file"])
    with open(file_path, encoding="utf-8", newline="") as f:
        source = f.read()
    newline = "\r\n" if "\r\n" in source else "\n"
    edited = insert_slow_code(source.replace("\r\n", "\n"), project["method"], code_lines)
    if edited is None:
        return None
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        f.write(edited.replace("\n", newline))

    # a date between the parent and the next commit, an author who works on this project
    start = datetime.fromisoformat(parent["timestamp"])
    end = datetime.fromisoformat(next_commit["timestamp"]) if next_commit else start
    date = (start + (end - start) * random.uniform(0.2, 0.8)) if end > start else start
    author, email = random.choice(authors)
    env = {"GIT_AUTHOR_DATE": date.isoformat(), "GIT_COMMITTER_DATE": date.isoformat(),
           "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": email}
    git(path, "commit", "--quiet", "--no-verify", "-a", "-m", random.choice(messages), env=env)
    sha = git(path, "rev-parse", "HEAD").strip()
    return ga.single(gw, sha)


def one_run(steady):
    """One benchmark run = average of 1000 iterations from a random real fork."""
    fork = random.randrange(steady.shape[0])
    start = random.randrange(steady.shape[1] - 1000)
    return float(steady[fork, start:start + 1000].mean())


for folder in ["instances", "measurements"]:
    shutil.rmtree(folder, ignore_errors=True)     # remove instances from older versions
    os.makedirs(folder)

for project in PROJECTS:
    data = np.array(json.load(open(DATASET + project["benchmark"])))  # 10 forks x 3000 iterations
    steady = data[:, WARMUP:]
    gw = ga.open_gateway(project["repo"])
    good_commit, later = ga.last_n(gw, project["tag"], max(WINDOWS))
    history = [good_commit] + later
    authors = authors_of(project["repo"], project["tag"], max(WINDOWS))
    with_functions = sum(bool(c["changed_functions"] or c["added_functions"] or c["deleted_functions"]) for c in later)
    print(f"{project['name']}: {len(later)} commits from the gateway "
          f"({with_functions} with changed Java functions, {gw.last_stats.seconds:.1f} s)")

    for window_size in WINDOWS:
        all_commits = history[-(window_size + 1):]
        good, window = all_commits[0], all_commits[1:]

        for d, delta in enumerate(DELTAS):
            messages, code = random.choice(PATTERNS)
            for _ in range(20):                        # try positions until the method is found
                pos = random.randint(0, len(window))  # where the culprit goes
                parent = good if pos == 0 else window[pos - 1]
                next_commit = window[pos] if pos < len(window) else None
                slow = make_slow_commit(gw, project, parent, next_commit, authors, messages, code)
                if slow:
                    break
            else:
                raise RuntimeError(f"could not insert slow code into {project['method']}")

            commits = window[:pos] + [slow] + window[pos:]
            if pos < len(window):
                commits[pos + 1] = dict(commits[pos + 1], parent_id=slow["id"])

            culprit_range = [c["id"] for c in commits[pos:]]
            runs = {}
            for c in [good] + commits:
                factor = (1 + delta) if c["id"] in culprit_range else 1.0
                runs[c["id"]] = [one_run(steady) * factor for _ in range(RUNS_PER_COMMIT)]

            alert = np.mean(runs[commits[-1]["id"]][:10]) / np.mean(runs[good["id"]][:10]) - 1
            instance_id = f"{project['name']}-w{window_size}-{d + 1}"
            instance = {
                "instance_id": instance_id,
                "good_id": good["id"],
                "bad_id": commits[-1]["id"],
                "culprit_id": slow["id"],          # hidden from ranker and SPRT
                "culprit_range": culprit_range,    # hidden from ranker and SPRT
                "commits": commits,
                "benchmark_context": {"project": project["name"], "benchmark": project["benchmark"],
                                      "observed_slowdown": round(float(alert), 4)},
                "meta": {"noise": "real, from ICPE 2023 JMH dataset",
                         "effect": "injected and replayed (real samples x (1 + delta)), not measured live",
                         "culprit": "real git commit created on top of its parent (not pushed anywhere)",
                         "commit_source": "perfhound gateway (files, diff, changed functions); no GitHub PR data",
                         "delta": delta, "window": window_size, "culprit_position": pos + 1,
                         "pattern": messages[0]},
            }
            json.dump(instance, open(f"instances/{instance_id}.json", "w"), indent=2)
            json.dump(runs, open(f"measurements/{instance_id}.json", "w"))
            print(f"  {instance_id:22} delta={delta:<5} culprit at #{pos + 1:>3} of {len(commits)}"
                  f"  ({slow['message']})")

    git(project["repo"], "worktree", "remove", "--force", os.path.join(WORK, project["name"]))
    gw.close()

print("\nDone. The slow commits exist only in your local clones, nothing is pushed.")
