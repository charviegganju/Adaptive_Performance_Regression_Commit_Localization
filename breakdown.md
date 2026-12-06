# Results by history length and slowdown

### By window (commits between good and bad)

| Method | 20 commits | 50 commits | 100 commits |
|---|---|---|---|
| Linear scan, 10 runs | 167.5 runs, 88% | 291.2 runs, 88% | 535.0 runs, 62% |
| Linear scan + SPRT | 47.0 runs, 88% | 127.9 runs, 88% | 224.0 runs, 62% |
| Random order + SPRT | 28.5 runs, 88% | 38.5 runs, 88% | 41.2 runs, 100% |
| Keyword ranker + SPRT | 16.4 runs, 100% | 25.2 runs, 100% | 37.9 runs, 100% |
| BM25 + SPRT | 12.9 runs, 100% | 15.6 runs, 100% | 14.4 runs, 100% |
| Hybrid retrieval + SPRT | 12.9 runs, 100% | 21.8 runs, 100% | 22.6 runs, 100% |
| Oracle order + SPRT (bound) | 12.1 runs, 100% | 14.1 runs, 100% | 13.6 runs, 100% |

Each cell: average benchmark runs, share of instances with the right culprit (8 instances per column).

### By slowdown (delta)

| Method | 1% | 2% | 5% | 10% |
|---|---|---|---|---|
| Linear scan, 10 runs | 373.3 runs, 33% | 360.0 runs, 100% | 268.3 runs, 100% | 323.3 runs, 83% |
| Linear scan + SPRT | 184.0 runs, 83% | 169.5 runs, 67% | 69.8 runs, 67% | 108.5 runs, 100% |
| Random order + SPRT | 43.3 runs, 83% | 46.2 runs, 100% | 29.3 runs, 83% | 25.5 runs, 100% |
| Keyword ranker + SPRT | 42.8 runs, 100% | 24.7 runs, 100% | 21.0 runs, 100% | 17.5 runs, 100% |
| BM25 + SPRT | 25.8 runs, 100% | 11.8 runs, 100% | 9.5 runs, 100% | 10.0 runs, 100% |
| Hybrid retrieval + SPRT | 26.0 runs, 100% | 23.8 runs, 100% | 14.0 runs, 100% | 12.5 runs, 100% |
| Oracle order + SPRT (bound) | 23.3 runs, 100% | 11.8 runs, 100% | 9.0 runs, 100% | 9.0 runs, 100% |

Each cell: average benchmark runs, share of instances with the right culprit (6 instances per column).
