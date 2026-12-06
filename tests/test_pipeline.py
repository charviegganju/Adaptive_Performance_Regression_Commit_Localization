"""Tests for our own pipeline: gateway adapter, SPRT, search, rankers and LLM answer parsing.

Run all tests (these + the copied gateway tests):  python -m pytest
"""

import json

import numpy as np
import pytest

import gateway_adapter as ga
import step3_run as s3
import step4_hybrid_retrieval as s4
import step5_llm_ranker as s5
from step2_sprt import Benchmark, fixed_test, sprt_test


# ---------------------------------------------------------------- helpers
def make_instance(n=12, culprit=7, slowdown=0.10, noise=0.01, runs=40, seed=0):
    """Synthetic instance: commits c00..c{n-1}; the culprit and every later commit are slower."""
    rng = np.random.default_rng(seed)
    ids = [f"{i:040x}" for i in range(1, n + 1)]
    good = "f" * 40
    commits = []
    for i, cid in enumerate(ids):
        is_culprit = i == culprit
        commits.append({
            "id": cid, "parent_id": ids[i - 1] if i else good, "author": "a", "timestamp": "",
            "message": "Add trace id" if is_culprit else f"Refactor module {i}",
            "files": ["src/main/java/org/x/Summary.java" if is_culprit else f"docs/page{i}.md"],
            "diff": "+        String label = String.format(\"%s\", x);" if is_culprit else f"+ text {i}",
            "changed_functions": ["org.x.Summary.observe(double)"] if is_culprit else [],
            "added_functions": [], "deleted_functions": [], "pr": None,
        })
    measurements = {good: list(np.exp(rng.normal(0, noise, runs)))}
    for i, cid in enumerate(ids):
        factor = 1 + slowdown if i >= culprit else 1.0
        measurements[cid] = list(factor * np.exp(rng.normal(0, noise, runs)))
    instance = {"instance_id": f"synthetic-{seed}", "good_id": good, "bad_id": ids[-1], "culprit_id": ids[culprit],
                "commits": commits,
                "benchmark_context": {"project": "x", "benchmark": "x__x#io.x.SummaryBenchmark.observe#.json",
                                      "observed_slowdown": slowdown},
                "meta": {"delta": slowdown, "window": n - 1}}
    return instance, measurements


def sprt(delta):
    return lambda b, x, y: sprt_test(b, x, y, delta)


# ---------------------------------------------------------------- gateway adapter
def test_adapter_reads_fixture_repo(fixture_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(ga, "CACHE", str(tmp_path / "cache.db"))
    gw = ga.open_gateway(fixture_repo.path)
    commits = ga.candidates(gw, fixture_repo.good, fixture_repo.bad)
    assert commits, "gateway returned no commits"
    for key in ("id", "parent_id", "author", "timestamp", "message", "files", "diff",
                "changed_functions", "added_functions", "deleted_functions", "pr"):
        assert key in commits[0]
    for prev, cur in zip(commits, commits[1:]):         # first-parent chain, oldest first
        assert cur["parent_id"] == prev["id"]
    assert ga.single(gw, commits[-1]["id"]) == commits[-1]
    json.dumps(commits)                                  # instance files must be JSON
    gw.close()


def test_adapter_keeps_diff_short(fixture_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(ga, "CACHE", str(tmp_path / "cache.db"))
    gw = ga.open_gateway(fixture_repo.path)
    for c in gw.get_candidates(fixture_repo.good, fixture_repo.bad):
        assert len(ga.to_commit(c, max_diff=50)["diff"]) <= 50
    gw.close()


# ---------------------------------------------------------------- SPRT
def test_sprt_detects_clear_slowdown():
    _, m = make_instance()
    ids = list(m)
    decision, n, _ = sprt_test(Benchmark(m), ids[-1], ids[0], 0.05)
    assert decision == "slower" and n < 30


def test_sprt_accepts_no_change():
    _, m = make_instance()
    ids = list(m)
    decision, _, _ = sprt_test(Benchmark(m), ids[2], ids[0], 0.05)
    assert decision == "same"


def test_benchmark_counts_only_new_runs():
    _, m = make_instance()
    bench, cid = Benchmark(m), list(m)[1]
    bench.runs(cid, 5)
    bench.runs(cid, 5)
    bench.runs(cid, 8)
    assert bench.executions == 8


def test_fixed_test_uses_ten_runs_each():
    _, m = make_instance()
    bench, ids = Benchmark(m), list(m)
    fixed_test(bench, ids[-1], ids[0])
    assert bench.executions == 20


# ---------------------------------------------------------------- search
@pytest.mark.parametrize("culprit", [0, 5, 11])
def test_every_search_finds_the_culprit(culprit):
    instance, m = make_instance(culprit=culprit)
    for search in (s3.linear_scan,
                   lambda i, b, t: s3.ranked_search(i, b, t, s3.oracle),
                   lambda i, b, t: s3.ranked_search(i, b, t, s3.random_order),
                   lambda i, b, t: s3.ranked_search(i, b, t, s3.bm25_rank)):
        assert search(instance, Benchmark(m), sprt(0.05)) == instance["culprit_id"]


def test_good_order_needs_fewer_runs_than_linear_scan():
    instance, m = make_instance(n=30, culprit=24)
    linear, ordered = Benchmark(m), Benchmark(m)
    s3.linear_scan(instance, linear, sprt(0.05))
    s3.ranked_search(instance, ordered, sprt(0.05), s3.oracle)
    assert ordered.executions < linear.executions


def test_elimination_skips_ruled_out_commits():
    instance, m = make_instance(n=20, culprit=10)
    ids = [c["id"] for c in instance["commits"]]
    tested = []

    def spy(bench, a, b):
        tested.append(a)
        return sprt_test(bench, a, b, 0.05)

    # worst order: newest first; once a late commit is slower, everything after it is ruled out
    s3.ranked_search(instance, Benchmark(m), spy, lambda inst: list(reversed(ids)))
    assert len(set(tested)) < len(ids)


# ---------------------------------------------------------------- retrieval
def test_build_query_reads_benchmark_names():
    instance, _ = make_instance()
    assert "observe" in s4.build_query(instance)
    instance["benchmark_context"]["benchmark"] = "nx.has_path"
    assert "has_path" in s4.build_query(instance)


def test_bm25_ranks_the_matching_commit_first():
    instance, _ = make_instance()
    assert s3.bm25_rank(instance)[0] == instance["culprit_id"]


def test_commit_text_includes_gateway_functions():
    instance, _ = make_instance()
    culprit = next(c for c in instance["commits"] if c["id"] == instance["culprit_id"])
    assert "observe" in s4.commit_text(culprit)


# ---------------------------------------------------------------- LLM ranker (no model needed)
def test_parse_pointwise_handles_code_fences():
    assert s5.parse_pointwise('```json\n{"score": 12, "reason": "loop"}\n```') == (10.0, "loop")


def test_parse_listwise_fills_missing_labels():
    out = s5.parse_response('{"commits": [{"label": "C01", "score": 0.9, "reason": "x"}]}', {"C01": "a", "C02": "b"})
    assert out["C01"][0] == 0.9 and out["C02"][0] == 0.0


def test_to_probs_is_uniform_when_all_zero():
    assert np.allclose(s5.to_probs([0, 0, 0, 0]), 0.25)


def test_prompt_shows_functions_and_pr():
    instance, _ = make_instance()
    c = dict(instance["commits"][0], pr={"title": "Speed up observe", "number": 1, "body": "", "url": ""})
    block = "\n".join(s5.commit_block(c))
    assert "Changed functions" in block and "Pull request: Speed up observe" in block


def test_mock_llm_gives_equal_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(s5, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(s5, "PROVIDER", "mock")
    instance, _ = make_instance(n=6, culprit=3)
    probs, reasons = s5.llm_scores(instance)
    assert np.allclose(probs, 1 / 6) and reasons == ["mock"] * 6
