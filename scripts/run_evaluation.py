"""Run the ESTARA evaluation suite and write docs/EVALUATION_REPORT.md and
backend/evals/results.json.

    python scripts/run_evaluation.py

Needs the test database (TEST_DATABASE_URL, default
postgresql+psycopg://estara:estara@localhost:5432/estara_new_test): it is migrated and wiped,
exactly as for the test suite. Never point it at a database you use."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"

if __name__ == "__main__":
    env = {**os.environ, "ESTARA_EVAL_WRITE": "1"}
    code = subprocess.call(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:warnings",
         "tests/test_evaluation.py::test_evaluation_suite"],
        cwd=BACKEND,
        env=env,
    )
    print("Report: docs/EVALUATION_REPORT.md" if code == 0 else "Evaluation below thresholds "
          "(the report was still written: see docs/EVALUATION_REPORT.md)")
    raise SystemExit(code)
