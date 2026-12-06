# Results (gateway integration, 6 December 2026)

All numbers below come from the files in this repository (`results.csv`, `retrieval_results.csv`,
`breakdown.md`, `sprt_check.csv`, `reports/`) and can be regenerated with the commands at the end.

**Setup.** 24 instances built through the PERFHOUND gateway (`step1_make_instances.py`): HdrHistogram and
prometheus client_java, windows of 20, 50 and 100 real commits, one injected slow commit per instance
(a real git commit), slowdowns of 1, 2, 5 and 10 %. Benchmark runs replay real JMH noise from the
ICPE 2023 dataset.

**Not included yet: the LLM.** These results were generated on a machine without access to an LLM, so
the LLM methods are *skipped* (not faked). Run `step5_llm_ranker.py` and `step3_run.py` with Ollama
(see README) to add the two LLM rows.

## 1. Finding the culprit: benchmark runs and accuracy (step3)

| Method | Right culprit | Average runs | Worst case |
|---|---|---|---|
| Linear scan, 10 runs | 79 % | 331.2 | 1020 |
| Linear scan + SPRT | 79 % | 133.0 | 448 |
| Random order + SPRT | 92 % | 36.1 | 93 |
| Keyword ranker + SPRT | 100 % | 26.5 | 80 |
| **BM25 + SPRT** | **100 %** | **14.3** | **48** |
| Hybrid retrieval + SPRT | 100 % | 19.1 | 64 |
| Oracle order + SPRT (lower bound, uses the answer) | 100 % | 13.3 | 48 |

![Cost per method](results.png)

- **SPRT matters:** the same linear scan needs 60 % fewer runs with SPRT (331.2 → 133.0).
- **Order matters:** with SPRT, a content-based order (BM25) needs 14.3 runs against 36.1 for a random
  order and 133.0 for history order, and it is right every time.
- **BM25 is almost at the bound:** 14.3 runs vs 13.3 for the oracle that always tests the culprit first.
  This is because the gateway's changed-function names match the benchmark name (see the caveat).
- **Many tests add up errors:** linear scans run up to 100 tests per instance and name a wrong commit in
  21 % of instances. Ordered search runs few tests and was always right.

## 2. Ranking quality (step4)

| Ranker | Top-1 | Top-3 | MRR |
|---|---|---|---|
| Random | 4 % | 12 % | 0.13 |
| BM25 | 83 % | 100 % | 0.92 |
| Dense | 46 % | 67 % | 0.60 |
| Hybrid (BM25 + dense, RRF) | 50 % | 71 % | 0.66 |

BM25 without the gateway's function names: top-1 38 %, MRR 0.50. Dense here is the TF-IDF/LSA fallback
(the sentence-transformers model could not be downloaded on this machine); with the model installed the
dense and hybrid rows may differ.

## 3. By history length and slowdown (step8)

| Method | 20 commits | 50 commits | 100 commits |
|---|---|---|---|
| Linear scan + SPRT | 47.0 | 127.9 | 224.0 |
| Random order + SPRT | 28.5 | 38.5 | 41.2 |
| BM25 + SPRT | 12.9 | 15.6 | 14.4 |
| Hybrid retrieval + SPRT | 12.9 | 21.8 | 22.6 |
| Oracle order + SPRT (bound) | 12.1 | 14.1 | 13.6 |

*Average benchmark runs, 8 instances per column. Full tables with accuracy: `breakdown.md`.*

![Breakdown](breakdown.png)

- Linear scan gets **4.8× more expensive** from 20 to 100 commits; a good order stays almost flat.
- The 1 % slowdowns are the hardest: BM25 + SPRT needs 25.8 runs there against about 10 for 2–10 %.

## 4. Does SPRT keep its error rates? (step6)

2,000 A/A tests (no change) and 2,000 A/B tests (known slowdown) per setting; α = 1 %, β = 10 %.

| Benchmark | Slowdown | SPRT false alarms | SPRT detected | Fixed 10 runs detected | SPRT runs per test |
|---|---|---|---|---|---|
| HdrHistogram | 1 % | 1.7 % | 84.9 % | 32.0 % | 36.5 |
| HdrHistogram | 2 % | 4.0 % | 99.7 % | 94.0 % | 10.8 |
| HdrHistogram | 5–10 % | ≤ 0.8 % | 100 % | 100 % | 6.0–6.1 |
| prometheus | 1 % | 3.1 % | 100 % | 99.6 % | 8.1 |
| prometheus | 2–10 % | ≤ 1.1 % | 100 % | 100 % | 6.0 |

![SPRT check](sprt_check.png)

SPRT detects far more small slowdowns than fixed runs and usually needs about 6 runs instead of 20, but at
1–2 % slowdowns its false-alarm rate is 2–4 % instead of 1 %, because it may decide after only 3 runs.

## 5. Real repository: networkx 3.2 → 3.3 (step7)

The gateway listed **208 commits, 136 with changed functions** (the same numbers as the PERFHOUND SRS).
For the benchmark `nx.has_path`, the known culprit `eec4012` is ranked **91 by BM25** and **100 by hybrid
retrieval** (the SRS reports ~89 for BM25). Text retrieval alone cannot find this culprit; on real
regressions the LLM and the execution trace are needed (`reports/networkx-networkx-3.2-networkx-3.3.md`).

## Caveat

The slow code is always inserted into the benchmarked method itself, so the changed-function name matches
the benchmark name. That makes ranking easy on these instances (BM25 MRR 0.50 → 0.92 with function names)
and close to the oracle bound. The networkx case shows that on a real regression the same retrieval ranks
the culprit 91 of 208. Treat injected-set ranking numbers as an upper bound; the next step is to also
inject into methods the benchmark calls.

## Regenerate

`python run_all.py` runs all of the steps below in order (`--quick` skips step1, step6 and step7).

```
python step1_make_instances.py
python step4_hybrid_retrieval.py
python step3_run.py            # with LLM_PROVIDER set, the two LLM rows are added
python step8_breakdown.py
python step6_sprt_check.py
python step7_real_repo.py https://github.com/networkx/networkx --good networkx-3.2 --bad networkx-3.3 --benchmark nx.has_path --expected eec4012
```
