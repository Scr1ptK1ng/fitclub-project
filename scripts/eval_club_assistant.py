#!/usr/bin/env python3
"""ЛЗ12 жергілікті көмекшісін бөлек тексеру жиынымен өлшеу."""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fitclub.club_assistant import answer_question  # noqa: E402


def main() -> int:
    cases = json.loads((ROOT / "docs/product-ai/eval-cases.json").read_text(encoding="utf-8"))
    rows = []
    for case in cases:
        start = time.perf_counter()
        result = answer_question(case["question"])
        elapsed_ms = (time.perf_counter() - start) * 1000
        rows.append({"expected": case["expected"], "actual": result["source"], "correct": case["expected"] == result["source"], "latency_ms": round(elapsed_ms, 3), "question": case["question"]})
    latencies = sorted(row["latency_ms"] for row in rows)
    report = {
        "cases": len(rows),
        "correct": sum(row["correct"] for row in rows),
        "accuracy": round(sum(row["correct"] for row in rows) / len(rows), 4),
        "unknown_cases": sum(row["expected"] is None for row in rows),
        "unknown_rejected": sum(row["expected"] is None and row["actual"] is None for row in rows),
        "latency_median_ms": round(statistics.median(latencies), 3),
        "latency_p95_ms": latencies[max(0, int(0.95 * len(latencies) + 0.999) - 1)],
        "wrong_cases": [row for row in rows if not row["correct"]],
    }
    out = ROOT / "docs/product-ai/eval-results.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "wrong_cases"}, ensure_ascii=True))
    return 0 if report["accuracy"] >= 0.8 and report["unknown_rejected"] == report["unknown_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
