# Run the whole project with one command:
#
#   python run_all.py                    # data -> instances -> rankers -> search -> breakdown -> SPRT check -> real repo
#   python run_all.py --quick            # skip the slow parts (SPRT check, real-repo clone), reuse instances
#   python run_all.py --use-existing     # keep the instances/ that are already there (no git clones needed)
#
# The LLM ranker (step5) runs only when an LLM is configured, e.g. Ollama:
#   PowerShell:  $env:LLM_PROVIDER="openai"; $env:LLM_BASE_URL="http://localhost:11434/v1"; $env:LLM_MODEL="perf-ranker"
#   bash:        export LLM_PROVIDER=openai LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=perf-ranker
# Without it, the LLM methods are skipped (never faked).

import argparse
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

parser = argparse.ArgumentParser(description="Run the full regression-finder pipeline.")
parser.add_argument("--use-existing", action="store_true", help="reuse instances/ instead of rebuilding them (step1)")
parser.add_argument("--skip-sprt-check", action="store_true", help="skip step6 (5-15 minutes)")
parser.add_argument("--skip-real-repo", action="store_true", help="skip step7 (clones networkx, ~1 minute)")
parser.add_argument("--quick", action="store_true", help="= --use-existing --skip-sprt-check --skip-real-repo")
args = parser.parse_args()
if args.quick:
    args.use_existing = args.skip_sprt_check = args.skip_real_repo = True

ICPE = "data/icpe-data-challenge-jmh/timeseries/"
REPOS = {"data/HdrHistogram": "https://github.com/HdrHistogram/HdrHistogram.git",
         "data/client_java": "https://github.com/prometheus/client_java.git"}
timings = []


def step(title, cmd):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}", flush=True)
    start = time.time()
    result = subprocess.run(cmd)
    seconds = time.time() - start
    timings.append((title, seconds, result.returncode))
    if result.returncode != 0:
        print(f"\nFAILED: {title} (exit code {result.returncode}). Fix the error above and run again.")
        summary()
        sys.exit(result.returncode)


def summary():
    print(f"\n{'=' * 70}\nSummary")
    for title, seconds, code in timings:
        print(f"  {'ok ' if code == 0 else 'ERR'}  {seconds:7.1f} s  {title}")


py = sys.executable
llm = os.environ.get("LLM_PROVIDER", "mock") != "mock"

# ---- data
if not (os.path.isdir(ICPE) and len(glob.glob(ICPE + "*.json")) >= 2):
    step("Download ICPE benchmark noise (2 files)", [py, "download_data.py"])
if not args.use_existing:
    for folder, url in REPOS.items():
        if not os.path.isdir(os.path.join(folder, ".git")):
            step(f"Clone {url}", ["git", "clone", url, folder])
elif not glob.glob("instances/*.json"):
    sys.exit("--use-existing: instances/ is empty, run without it first")

# ---- pipeline
if not args.use_existing:
    step("Step 1: build 24 instances through the PerfHound gateway", [py, "step1_make_instances.py"])
step("Step 4: retrieval quality (BM25, dense, hybrid)", [py, "step4_hybrid_retrieval.py"])
if llm:
    step(f"Step 5: LLM ranking quality ({os.environ.get('LLM_PROVIDER')} / {os.environ.get('LLM_MODEL', '')})",
         [py, "step5_llm_ranker.py"])
else:
    print("\nStep 5 skipped: no LLM configured (set LLM_PROVIDER, see the top of this file).")
step("Step 3: find the culprit with every method", [py, "step3_run.py"])
step("Step 8: results by history length and slowdown", [py, "step8_breakdown.py"])
if not args.skip_sprt_check:
    step("Step 6: SPRT error-rate check (5-15 min)", [py, "step6_sprt_check.py"])
if not args.skip_real_repo:
    step("Step 7: real repository - networkx 3.2 -> 3.3",
         [py, "step7_real_repo.py", "https://github.com/networkx/networkx", "--good", "networkx-3.2",
          "--bad", "networkx-3.3", "--benchmark", "nx.has_path", "--expected", "eec4012"])

summary()
print("\nResults: results.csv / results.png, retrieval_results.csv, breakdown.md / breakdown.png,"
      + (" llm_results.json," if llm else "") + " sprt_check.csv / sprt_check.png, reports/. Summary: RESULTS.md")
