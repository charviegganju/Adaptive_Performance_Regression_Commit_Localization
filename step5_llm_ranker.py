# Step 5: LLM ranker - ask an LLM how suspicious each candidate commit is.
#
# The LLM only decides the ORDER in which commits are tested (slide 8).
# The accept / reject decision is still made by SPRT on benchmark evidence.
#
# Model-agnostic (slide 6): choose the provider with environment variables
#   LLM_PROVIDER = anthropic | openai | mock      (default: mock)
#   LLM_MODEL    = model name                     (e.g. claude-haiku-4-5-20251001, llama3.1:8b)
#   LLM_BASE_URL = for "openai": any OpenAI-compatible server
#                  (OpenAI, Ollama http://localhost:11434/v1, vLLM, LM Studio ...)
#   ANTHROPIC_API_KEY / OPENAI_API_KEY
#   LLM_MODE     = pointwise (default: one call per commit, best for small local models)
#                | listwise  (one call per instance, all commits at once; needs a strong model)
#
# Every response is cached in llm_cache/, so re-running gives identical results and costs nothing.
# The ranker never sees culprit_id, culprit_range, meta or measurements.

import glob
import hashlib
import json
import os
import random
import re
import time

import numpy as np
import requests

PROMPT_VERSION = "v4"   # v4: commits come from the PERFHOUND gateway (+ changed functions, PR title)        # change this whenever you edit the prompt -> new cache entries
MAX_DIFF_CHARS = 1000        # per commit, keeps the prompt small
CACHE_DIR = "llm_cache"

PROVIDER = os.environ.get("LLM_PROVIDER", "mock")
MODEL = os.environ.get("LLM_MODEL", "claude-haiku-4-5-20251001" if PROVIDER == "anthropic" else "")
BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")
MODE = os.environ.get("LLM_MODE", "pointwise")

SYSTEM_PROMPT = """You are an experienced performance engineer helping to find which commit made a benchmark slower.

A benchmark became slower somewhere between a known-good and a known-bad version.
You get the benchmark name and a list of candidate commits (message, changed files, changed lines).
Exactly one of these commits is believed to have caused the slowdown.

For EVERY commit, estimate the probability that it caused the slowdown of THIS benchmark.
Think about:
- does the change touch code that this benchmark is likely to execute?
- does it add work on that path (computation, allocations, copying, I/O, locking, logging, parsing)?
- changes only to docs, tests, build files or unrelated modules are unlikely culprits.

Rules:
- Give every commit a score between 0 and 1. The scores should add up to about 1.
- Keep each reason under 20 words and base it only on what is shown.
- Answer with JSON only, no other text, in exactly this form:
{"commits": [{"label": "C01", "score": 0.05, "reason": "..."}]}"""

POINTWISE_PROMPT = """You are an experienced performance engineer.
A benchmark became slower after a series of commits. You will see the benchmark and ONE of those commits.
Rate how likely it is that THIS commit made THIS benchmark slower, from 0 to 10:
  0 = cannot affect the benchmark (docs, tests, build files, unrelated code)
  5 = touches related code, but adds no obvious extra work
  10 = adds extra work (loops, allocations, string building, formatting, copying, I/O, locking)
       inside code that the benchmark executes
Judge the CODE, not the commit message: messages can make a costly change sound harmless.
Answer with JSON only, no other text: {"score": <0-10>, "reason": "<under 15 words>"}"""


# ---------------------------------------------------------------- input
def benchmark_description(instance):
    """Turn the raw ICPE file name into something readable, e.g.
    'HdrHistogramEncodingBench.encodeIntoCompressedByteBuffer (latencySeriesName=case3, ...)'."""
    raw = instance["benchmark_context"]["benchmark"].replace(".json", "")
    if "#" not in raw:
        return raw
    parts = raw.split("#")
    name = parts[1] if len(parts) > 1 else parts[0]
    name = ".".join(name.split(".")[-2:])
    params = ", ".join(parts[2].split("&")) if len(parts) > 2 else ""
    return name + (f" ({params})" if params else "")


def commit_block(c):
    files = ", ".join(c["files"][:15]) + (" ..." if len(c["files"]) > 15 else "")
    functions = c.get("changed_functions", []) + c.get("added_functions", []) + c.get("deleted_functions", [])
    block = [f"Message: {c['message']}"]
    if c.get("pr"):                                   # only when the gateway ran with a GitHub token
        block.append(f"Pull request: {c['pr']['title']}")
    block += [f"Files: {files}",
              "Changed functions: " + (", ".join(functions[:12]) + (" ..." if len(functions) > 12 else "")
                                       if functions else "(none found)"),
              "Changes:", clean_diff(c["diff"]) or "(no code changes)"]
    return block

def clean_diff(diff):
    """Keep only what a reviewer needs: file names, hunk context and changed lines.
    This also removes git noise (index lines, line numbers) that differs between commits."""
    out = []
    for line in diff.split("\n"):
        if line.startswith("diff --git"):
            out.append("FILE " + line.split(" b/")[-1])
        elif line.startswith("@@"):
            context = line.split("@@")[2] if line.count("@@") >= 2 else line[2:]
            out.append("IN " + context.strip())
        elif (line.startswith("+") or line.startswith("-")) and not line.startswith(("+++", "---")):
            out.append(line)
    text = "\n".join(out)
    return text[:MAX_DIFF_CHARS] + ("\n[...truncated]" if len(text) > MAX_DIFF_CHARS else "")


def build_prompt(instance):
    """Commits are shuffled (fixed seed per instance) and given short labels, so the LLM
    cannot use position in history or commit hashes. Returns (prompt, label -> commit id)."""
    commits = list(instance["commits"])
    random.Random(instance["instance_id"]).shuffle(commits)
    labels = {f"C{i + 1:02d}": c["id"] for i, c in enumerate(commits)}

    ctx = instance["benchmark_context"]
    parts = [f"Project: {ctx['project']}",
             f"Benchmark: {benchmark_description(instance)}",
             *([f"Observed slowdown (bad vs good): {ctx['observed_slowdown'] * 100:.1f}%"]
               if ctx.get("observed_slowdown") is not None else []),
             f"Number of candidate commits: {len(commits)}", ""]
    for label, c in zip(labels, commits):
        parts += [f"### {label}"] + commit_block(c) + [""]
    return "\n".join(parts), labels


def build_pointwise_prompt(instance, commit):
    ctx = instance["benchmark_context"]
    return "\n".join([f"Project: {ctx['project']}",
                      f"Benchmark: {benchmark_description(instance)}", "",
                      "### Commit"] + commit_block(commit))


# ---------------------------------------------------------------- providers
def call_anthropic(system, prompt):
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 4000, "temperature": 0,
              "system": system, "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"])


def call_openai_compatible(system, prompt):
    r = requests.post(BASE_URL.rstrip("/") + "/chat/completions", timeout=1800, headers={
        "Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', 'none')}"},
        json={"model": MODEL, "temperature": 0,
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": prompt}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def call_mock(system, prompt):
    """No LLM: every commit gets the same score. Use it to test the plumbing.
    It should behave like a random ranker (and weighted bisection like plain bisection)."""
    if system == POINTWISE_PROMPT:
        return '{"score": 5, "reason": "mock"}'
    labels = re.findall(r"^### (C\d+)$", prompt, flags=re.M)
    return json.dumps({"commits": [{"label": l, "score": 1 / len(labels), "reason": "mock"}
                                   for l in labels]})


PROVIDERS = {"anthropic": call_anthropic, "openai": call_openai_compatible, "mock": call_mock}


# ---------------------------------------------------------------- output
def parse_response(text, labels):
    """Returns {label: (score, reason)}. Missing labels get score 0."""
    text = re.sub(r"```(json)?", "", text)
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    out = {}
    for item in data["commits"]:
        if item.get("label") in labels:
            score = min(max(float(item.get("score", 0)), 0.0), 1.0)
            out[item["label"]] = (score, str(item.get("reason", "")))
    missing = [l for l in labels if l not in out]
    if len(missing) == len(labels):
        raise ValueError("no valid labels in response")
    for l in missing:
        out[l] = (0.0, "(not scored by the LLM)")
    return out


def parse_pointwise(text):
    text = re.sub(r"```(json)?", "", text)
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return min(max(float(data["score"]), 0.0), 10.0), str(data.get("reason", ""))


def ask(system, prompt, parse, what):
    """Call the LLM with retries. Returns (raw text, parsed result)."""
    for attempt in range(3):
        try:
            raw = PROVIDERS[PROVIDER](system, prompt)
            return raw, parse(raw)
        except Exception as e:               # bad JSON, rate limit, timeout ...
            print(f"  LLM attempt {attempt + 1} failed for {what}: {e}")
            time.sleep(2 ** attempt)
    raise RuntimeError(f"LLM failed 3 times for {what}")


def cache_path(name, system, prompt):
    key = hashlib.sha256(f"{PROVIDER}|{MODEL}|{PROMPT_VERSION}|{system}|{prompt}"
                         .encode()).hexdigest()[:20]
    return os.path.join(CACHE_DIR, f"{name}_{key}.json")


def save(path, record):
    os.makedirs(CACHE_DIR, exist_ok=True)
    json.dump(record, open(path, "w"), indent=2)


# ---------------------------------------------------------------- main entry
def llm_scores(instance):
    """Returns (probabilities in commit order, reasons in commit order).
    Probabilities are the LLM scores normalised to add up to 1."""
    return pointwise_scores(instance) if MODE == "pointwise" else listwise_scores(instance)


def to_probs(scores):
    scores = np.array(scores, dtype=float)
    return scores / scores.sum() if scores.sum() > 0 else np.full(len(scores), 1 / len(scores))


def pointwise_scores(instance):
    """One short LLM call per commit: much easier for small models than ranking 21 at once."""
    scores, reasons = [], []
    for n, c in enumerate(instance["commits"]):
        prompt = build_pointwise_prompt(instance, c)
        # the prompt depends only on the project, benchmark and commit, so a real commit that
        # appears in several instances (20/50/100 windows) is asked about only once
        name = f"{instance['benchmark_context']['project']}_{c['id'][:12]}"
        path = cache_path(name, POINTWISE_PROMPT, prompt)
        if os.path.exists(path):
            record = json.load(open(path))
        else:
            print(f"  {instance['instance_id']}: commit {n + 1}/{len(instance['commits'])}", end="\r")
            raw, (score, reason) = ask(POINTWISE_PROMPT, prompt, parse_pointwise,
                                       f"{instance['instance_id']} commit {c['id'][:8]}")
            record = {"instance_id": instance["instance_id"], "commit": c["id"], "provider": PROVIDER,
                      "model": MODEL, "prompt_version": PROMPT_VERSION, "mode": "pointwise",
                      "prompt": prompt, "raw_response": raw, "score": score, "reason": reason}
            save(path, record)
        scores.append(record["score"])
        reasons.append(record["reason"])
    return to_probs(scores), reasons


def listwise_scores(instance):
    prompt, labels = build_prompt(instance)
    path = cache_path(instance["instance_id"], SYSTEM_PROMPT, prompt)
    if os.path.exists(path):
        record = json.load(open(path))
    else:
        raw, parsed = ask(SYSTEM_PROMPT, prompt, lambda t: parse_response(t, labels),
                          instance["instance_id"])
        record = {"instance_id": instance["instance_id"], "provider": PROVIDER, "model": MODEL,
                  "prompt_version": PROMPT_VERSION, "prompt": prompt, "raw_response": raw,
                  "scores": {labels[l]: s for l, (s, _) in parsed.items()},
                  "reasons": {labels[l]: r for l, (_, r) in parsed.items()}}
        save(path, record)
    ids = [c["id"] for c in instance["commits"]]
    return to_probs([record["scores"][i] for i in ids]), [record["reasons"][i] for i in ids]


def llm_rank(instance):
    """Commit ids, most suspicious first (used by step3_run.py).
    Ties are broken in the shuffled prompt order, so equal scores do not favour any position."""
    probs, _ = llm_scores(instance)
    ids = [c["id"] for c in instance["commits"]]
    _, labels = build_prompt(instance)
    shuffled_pos = {cid: n for n, cid in enumerate(labels.values())}
    order = sorted(range(len(ids)), key=lambda i: (-probs[i], shuffled_pos[ids[i]]))
    return [ids[i] for i in order]


# ---------------------------------------------------------------- evaluation
def expected_calibration_error(confidences, correct, bins=10):
    """How far the stated probabilities are from how often they are right (0 = perfect)."""
    confidences, correct = np.asarray(confidences), np.asarray(correct, dtype=float)
    edges = np.linspace(0, 1, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (confidences > lo) & (confidences <= hi) if lo > 0 else (confidences <= hi)
        if mask.any():
            ece += mask.mean() * abs(confidences[mask].mean() - correct[mask].mean())
    return ece


if __name__ == "__main__":
    from step4_hybrid_retrieval import bm25_scores, build_query, commit_text, hybrid_rank, ranks

    print(f"Provider: {PROVIDER}   model: {MODEL or '-'}   mode: {MODE}   prompt: {PROMPT_VERSION}\n")
    rows, all_conf, all_hit = [], [], []
    for path in sorted(glob.glob("instances/*.json")):
        instance = json.load(open(path))
        ids = [c["id"] for c in instance["commits"]]
        culprit = ids.index(instance["culprit_id"])

        probs, reasons = llm_scores(instance)
        llm_pos = llm_rank(instance).index(instance["culprit_id"]) + 1
        hybrid_pos = hybrid_rank(instance).index(instance["culprit_id"]) + 1
        bm25_pos = ranks(bm25_scores(build_query(instance), [commit_text(c) for c in instance["commits"]]))[culprit]
        all_conf += list(probs)
        all_hit += [i == culprit for i in range(len(ids))]

        rows.append({"instance": instance["instance_id"], "bm25": bm25_pos, "hybrid": hybrid_pos,
                     "llm": llm_pos, "p_culprit": round(float(probs[culprit]), 3)})
        print(f"{instance['instance_id']:15} culprit rank -> bm25 {bm25_pos:2}  hybrid {hybrid_pos:2}  "
              f"llm {llm_pos:2}   p(culprit)={probs[culprit]:.2f}")
        print(f"{'':15} LLM reason: {reasons[culprit]}")

    sizes = [len(json.load(open(p))["commits"]) for p in sorted(glob.glob("instances/*.json"))]
    print(f"\nRanker    top-1   top-3   MRR      (random guessing: top-1 {np.mean([1 / n for n in sizes]):.0%}, "
          f"top-3 {np.mean([3 / n for n in sizes]):.0%}, "
          f"MRR {np.mean([sum(1 / k for k in range(1, n + 1)) / n for n in sizes]):.2f})")
    for name in ["bm25", "hybrid", "llm"]:
        r = [row[name] for row in rows]
        print(f"{name:8} {sum(x == 1 for x in r) / len(r):6.0%} {sum(x <= 3 for x in r) / len(r):7.0%}"
              f"   {sum(1 / x for x in r) / len(r):.2f}")
    print(f"\nLLM calibration: ECE = {expected_calibration_error(all_conf, all_hit):.3f}   "
          f"mean p(culprit) = {np.mean([r['p_culprit'] for r in rows]):.2f}")

    with open("llm_results.json", "w") as f:
        json.dump(rows, f, indent=2)
    print("Saved llm_results.json")
