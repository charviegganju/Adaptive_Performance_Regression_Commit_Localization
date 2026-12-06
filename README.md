# Adaptive Performance-Regression Commit Localization

**Find the commit that made a benchmark slower, with as few noisy benchmark runs as possible.**

Benchmark measurements are noisy, so deciding whether one commit is slower takes many runs, and a
release range can hold hundreds of commits. This project combines two ideas:

- a **ranker** (BM25, hybrid retrieval or an LLM) decides **which commit to test first**, and
- a **sequential probability ratio test (SPRT)** decides **how many runs each commit needs**.

The verdict always comes from measurements, never from the ranker alone. Commit data comes from the
**PerfHound gateway** (by Kanika Bhardwaj), which is included in this repository (`perfhound/gateway`).

UPES Major Project · Team: Kanika Bhardwaj, Saksham Pundir, Tulip Sharma, Charvie Ganjoo · Mentor: Dr. Sonam Saluja

## Results at a glance

24 instances (2 Java projects, 20/50/100-commit histories, 1–10 % slowdowns, real JMH noise):

| Method | Right culprit | Average benchmark runs |
|---|---|---|
| Linear scan, 10 runs per commit | 79 % | 331.2 |
| Linear scan + SPRT | 79 % | 133.0 |
| Random order + SPRT | 92 % | 36.1 |
| **BM25 order + SPRT** | **100 %** | **14.3** |
| Oracle order + SPRT (lower bound) | 100 % | 13.3 |

Full results, breakdowns, the SPRT error-rate check and the real networkx case: **[RESULTS.md](RESULTS.md)**.
The LLM rows are added when the pipeline is run with an LLM (see below).

## How it works

```mermaid
flowchart LR
    R[(git repository)] --> G[PerfHound gateway<br/>commits, diff,<br/>changed functions, PRs]
    G --> I[step1: instances<br/>+ injected slow commit]
    G --> X[step7: real range]
    I --> K[rankers<br/>BM25 · hybrid · LLM]
    X --> K
    K -->|testing order| S[step3: ranked search<br/>+ candidate elimination]
    N[(ICPE 2023<br/>JMH noise)] --> S
    S -->|run A vs B| T{SPRT}
    T -->|slower / same| S
    T -->|need more evidence| N
    S --> O[culprit + number of runs]
```

1. **Gateway** (`perfhound/gateway`, via `gateway_adapter.py`): every first-parent commit between `good`
   and `bad`, with files, diff, changed Java/Python functions (tree-sitter) and, with a GitHub token,
   the pull request.
2. **Instances** (`step1`): a costly code pattern is inserted into the benchmarked method as a real git
   commit; real and injected commits are read through the same gateway code path, so the culprit cannot
   be spotted by its format. Benchmark runs replay real JMH noise; the culprit and later commits are
   `(1 + δ)` slower.
3. **Rankers** (`step4`, `step5`): BM25 over message, files, function names and added code; hybrid BM25 +
   dense (reciprocal rank fusion); an LLM that scores one commit at a time (0–10 + reason).
4. **Search** (`step3`): test commits in ranked order against `good` with SPRT; a commit is the culprit
   when it is slower and its parent is not; every result also rules out the commits on one side.

## Quick start

Requirements: Python 3.10+, git.

```
git clone https://github.com/charviegganju/Adaptive_Performance_Regression_Commit_Localization.git
cd Adaptive_Performance_Regression_Commit_Localization
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python run_all.py --quick           # ~30 s: rankers, search, breakdown on the included instances
python run_all.py                   # everything: rebuild instances, SPRT check, networkx (~15 min)
python -m pytest                    # 280 tests (gateway + pipeline)
```

`run_all.py` downloads the two ICPE benchmark files and clones HdrHistogram and prometheus client_java
into `data/` when they are missing.

### With an LLM (free, local)

```
ollama pull qwen2.5-coder:7b
```

Create a file `Modelfile`:

```
FROM qwen2.5-coder:7b
PARAMETER num_ctx 16384
PARAMETER temperature 0
```

```
ollama create perf-ranker -f Modelfile
$env:LLM_PROVIDER = "openai"; $env:LLM_BASE_URL = "http://localhost:11434/v1"; $env:LLM_MODEL = "perf-ranker"
python run_all.py --use-existing
```

The first LLM run takes a few hours on a laptop CPU (one call per commit); every answer is cached in
`llm_cache/`, so later runs are instant. Claude works too: `LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY`.

### On a real repository (ranking only)

```
python step7_real_repo.py https://github.com/networkx/networkx --good networkx-3.2 --bad networkx-3.3 --benchmark nx.has_path --expected eec4012
python step7_real_repo.py https://github.com/psf/requests/compare/v2.32.3...v2.32.4 --benchmark requests.get --github
```

`--github` adds pull requests (token: `python -m perfhound.gateway login`). The report is written to
`reports/<name>.md`.

## Project structure

| Path | What it is |
|---|---|
| `run_all.py` | Runs the whole pipeline with one command |
| `gateway_adapter.py` | PerfHound gateway → the commit format used by every step |
| `step1_make_instances.py` | Builds the 24 instances (real git commits, gateway, ICPE noise) |
| `step2_sprt.py` | SPRT and the fixed 10-run test |
| `step3_run.py` | Compares all search methods: accuracy, average runs, worst case → `results.csv`, `results.png` |
| `step4_hybrid_retrieval.py` | BM25, dense and hybrid rankers → `retrieval_results.csv` |
| `step5_llm_ranker.py` | Model-agnostic LLM ranker (Ollama / OpenAI-compatible, Claude, mock), cached |
| `step6_sprt_check.py` | SPRT false alarms and detection with 2,000 A/A and A/B tests → `sprt_check.*` |
| `step7_real_repo.py` | Rank the commits of any real repository range → `reports/` |
| `step8_breakdown.py` | Results by history length and slowdown → `breakdown.*` |
| `download_data.py` | Downloads the two ICPE benchmark files |
| `perfhound/gateway/` | PerfHound gateway (copied from Kanika1779/PERFHOUND, commit e2ed8c2) |
| `instances/`, `measurements/` | The 24 instances and their replayed benchmark runs |
| `tests/` | `tests/gateway/` (PerfHound's gateway tests) and `tests/test_pipeline.py` (this project) |
| `RESULTS.md` | All results with figures |

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `LLM_PROVIDER` | `openai` (any OpenAI-compatible server, e.g. Ollama), `anthropic`, `mock` | `mock` (LLM skipped) |
| `LLM_MODEL` | model name, e.g. `perf-ranker`, `qwen2.5-coder:7b` | — |
| `LLM_BASE_URL` | OpenAI-compatible endpoint | `https://api.openai.com/v1` |
| `LLM_MODE` | `pointwise` (one commit per prompt) or `listwise` | `pointwise` |
| `PERFHOUND_GITHUB_TOKEN` / `GITHUB_TOKEN` | GitHub token for pull requests | — |
| `PERFHOUND_CACHE_DIR` | where the gateway keeps clones and caches | `~/.perfhound` |

## Limitations

- Slowdowns are injected and replayed on real JMH noise, not measured live.
- The slow code is always inserted into the benchmarked method, which makes function-name matching easy;
  on the real networkx regression BM25 ranks the culprit 91 of 208. Injected-set ranking numbers are an
  upper bound.
- At 1–2 % slowdowns the SPRT's false-alarm rate is 1.7–4.0 % instead of 1 %, because it may decide
  after only 3 runs.
- Injected instances are built without GitHub PR data on purpose: only real commits would have a PR.

## Credits

- **PerfHound gateway:** Kanika Bhardwaj, [Kanika1779/PERFHOUND](https://github.com/Kanika1779/PERFHOUND).
  The full PerfHound system (live benchmarking, paired SPRT, probabilistic bisection) lives there.
- **Benchmark noise:** ICPE 2023 Data Challenge, [SEALABQualityGroup/icpe-data-challenge-jmh](https://github.com/SEALABQualityGroup/icpe-data-challenge-jmh).
- **Projects:** [HdrHistogram](https://github.com/HdrHistogram/HdrHistogram), [prometheus client_java](https://github.com/prometheus/client_java), [networkx](https://github.com/networkx/networkx).
