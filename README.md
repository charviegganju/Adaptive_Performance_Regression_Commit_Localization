# Finding the commit that made a benchmark slower

Performance measurements are noisy, so to know if a commit made code slower we have to run the
benchmark many times. This project tries to find the slow commit using as few runs as possible:
an LLM decides **which commit to test first**, and a sequential test (SPRT) decides **how many runs
each commit needs**. The verdict always comes from measurements, never from the LLM alone.

Commit data comes from the **PERFHOUND gateway** ([Kanika1779/PERFHOUND](https://github.com/Kanika1779/PERFHOUND),
`perfhound.gateway`): every first-parent commit between `good` and `bad`, with files, diff,
the changed Java/Python **functions** (tree-sitter) and, with a GitHub token, the **pull request**.

## Files

Latest results: **[RESULTS.md](RESULTS.md)**.


| File | What it does |
|---|---|
| `gateway_adapter.py` | Opens the PERFHOUND gateway on a repository and turns its `CandidateCommit`s into the commit format all steps use. |
| `step1_make_instances.py` | 24 test instances (HdrHistogram, prometheus client_java; windows of 20/50/100 commits; slowdowns 1–10 %). The slow commit is a **real git commit**, and real and slow commits are both read through the gateway, so the slow one cannot be spotted by its format. Benchmark runs use real noise from the ICPE 2023 JMH dataset. |
| `step2_sprt.py` | The tests: fixed (always 10 runs + t-test) and SPRT (one run at a time until sure). |
| `step3_run.py` | Finds the culprit with 7 methods (no bisection) and compares accuracy, average runs and worst case. Every test result also rules out commits on one side (candidate elimination). |
| `step4_hybrid_retrieval.py` | BM25 + embeddings ranker (Reciprocal Rank Fusion) over message, files, **changed functions** and added code. |
| `step5_llm_ranker.py` | LLM ranker, one commit per prompt (pointwise, score 0–10 + reason). Model-agnostic: Claude API, any OpenAI-compatible server (e.g. Ollama) or `mock`. Every answer is cached in `llm_cache/`. |
| `step6_sprt_check.py` | Checks SPRT's error rates with 2,000 A/A and A/B tests per setting. |
| `step8_breakdown.py` | Splits the step3 results by history length (20/50/100) and slowdown (1–10 %): `breakdown.md`, `breakdown.png`. |
| `step7_real_repo.py` | **Real repositories**: GitHub link / compare link / local folder + `good`/`bad` → gateway → BM25, hybrid and LLM ranking → `reports/<name>.md`. |

## Run

```
pip install -r requirements.txt            # installs perfhound (the gateway) from GitHub too
python download_data.py                    # the 2 ICPE benchmark files
git clone https://github.com/HdrHistogram/HdrHistogram.git data/HdrHistogram
git clone https://github.com/prometheus/client_java.git data/client_java

python step1_make_instances.py             # 24 instances via the gateway
python step4_hybrid_retrieval.py           # retrieval quality
python step5_llm_ranker.py                 # LLM ranking quality (set LLM_PROVIDER first, see below)
python step3_run.py                        # all methods: accuracy and benchmark runs
python step8_breakdown.py                  # results by window and slowdown
python step6_sprt_check.py                 # SPRT false alarms / detection (5-15 min)
```

LLM (local, free): `ollama pull qwen2.5-coder:7b`, build the `perf-ranker` model with
`num_ctx 16384`, then

```
$env:LLM_PROVIDER = "openai"; $env:LLM_BASE_URL = "http://localhost:11434/v1"; $env:LLM_MODEL = "perf-ranker"
```

Real repository (ranking only, no benchmark runs):

```
python step7_real_repo.py https://github.com/networkx/networkx --good networkx-3.2 --bad networkx-3.3 --benchmark nx.has_path --expected eec4012
python step7_real_repo.py https://github.com/psf/requests/compare/v2.32.3...v2.32.4 --benchmark requests.get --github
```

`--github` attaches pull requests (token: `python -m perfhound.gateway login`). Measuring real commits
(checkout, build, SPRT) is done by `perfhound localize` in the PERFHOUND repo.

## Notes

- The noise is real (ICPE dataset), but the slowdown is injected and replayed, not measured live.
- Injected instances are built **without** GitHub PR data on purpose: real commits often have a PR and
  the injected one never does, which would give the culprit away.
- The slow code is always put into the benchmarked method itself, so the gateway's changed-function names
  make retrieval easy here (BM25 MRR 0.50 → 0.92 with functions). Real culprits often change a method
  the benchmark calls, so treat injected-set ranking numbers as an upper bound.
