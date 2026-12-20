"""CLI script to execute the 50-scenario evaluation suite and print measured results."""

import json
from app.evaluator import run_evaluation_suite


if __name__ == "__main__":
    report = run_evaluation_suite()
    print(json.dumps({
        "total_scenarios": report["total_scenarios"],
        "passed_scenarios": report["passed_scenarios"],
        "pass_rate_pct": report["pass_rate_pct"],
        "execution_time_ms": report["execution_time_ms"],
        "by_category": report["by_category"],
        "coverage_benchmark": report["coverage_benchmark"],
        "known_failure_modes": report["known_failure_modes"],
    }, indent=2))
