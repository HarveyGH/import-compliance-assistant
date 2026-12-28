"""Regression tests for the evaluation set (step 5).

Quick tier (default, a few seconds, no GPU / services / API):
    python -m pytest benchmark/deepeval/test_eval.py -v

A test fails when something that passed at the baseline no longer passes.
After a deliberate improvement, accept it with:
    python benchmark/deepeval/eval_checks.py --update-baseline
"""
import pytest

import eval_checks as ec

TOLERANCE = 0.001        # evidence recall may not drop at all


@pytest.fixture(scope="session")
def baseline():
    base = ec.load_baseline()
    if base is None:
        pytest.fail("no baseline.json yet: run  python benchmark/deepeval/eval_checks.py --update-baseline")
    return base


@pytest.fixture(scope="session")
def current():
    state, routing = ec.current_state()
    return state, routing


def test_no_routing_regression(baseline, current):
    """Every question that reached the right tool at the baseline still does."""
    state, routing = current
    broken = sorted(set(baseline["routing_pass"]) - set(state["routing_pass"]))
    detail = ", ".join(f"{i} ({routing[i]['type']} -> {routing[i]['got']})" for i in broken)
    assert not broken, f"routing regressions: {detail}"


def test_routing_improvements_are_reported(baseline, current):
    """Never fails: prints questions that pass now but not at the baseline (run with -s to see)."""
    state, _ = current
    better = sorted(set(state["routing_pass"]) - set(baseline["routing_pass"]))
    if better:
        print(f"\nrouting now also passes: {better} -- update the baseline to lock this in")


def test_last_run_has_no_system_errors(current):
    """No answer in the last traced run is an infrastructure failure (e.g. a GPU crash)."""
    lr = current[0]["last_run"]
    if lr is None:
        pytest.skip("no cases.jsonl (run build_cases.py after a traced run)")
    assert not lr["system_errors"], f"answers that are system errors, rerun them: {lr['system_errors']}"


def test_evidence_recall_not_lower(baseline, current):
    """Gold evidence sentences are retrieved at least as often as at the baseline, per question type."""
    lr, base_lr = current[0]["last_run"], baseline.get("last_run")
    if lr is None or base_lr is None:
        pytest.skip("no traced run to compare")
    worse = {k: (base_lr["recall"][k], v) for k, v in lr["recall"].items()
             if k in base_lr["recall"] and v < base_lr["recall"][k] - TOLERANCE}
    assert not worse, f"evidence recall dropped (baseline, now): {worse}"
