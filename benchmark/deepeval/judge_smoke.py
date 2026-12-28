"""Step 0 smoke test: can a Claude judge score our cases through DeepEval?

Scores 3 cases (a document question, a cross-source question, an isolation
refusal) with two judge-based metrics and prints score, reason and cost.
Costs a few cents.  Needs ANTHROPIC_API_KEY in the environment and
benchmark/deepeval/cases.jsonl (run build_cases.py first).

Run from the project root, inside the .venv-eval environment:
    python benchmark/deepeval/judge_smoke.py
"""
import json
import os
import sys

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")   # no usage data sent to Confident AI

from deepeval.metrics import FaithfulnessMetric, GEval
from deepeval.models import AnthropicModel
from deepeval.test_case import LLMTestCase, SingleTurnParams

JUDGE = os.environ.get("JUDGE_MODEL", "claude-haiku-5-5")      # cheap judge for the smoke test
SMOKE_IDS = ["a001", "a041", "a053"]

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "cases.jsonl")
OUT = os.path.join(HERE, "results", "judge_smoke.json")


def main():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set in this window (open a new window after setx).")
    with open(CASES, encoding="utf-8") as f:
        cases = {c["id"]: c for c in map(json.loads, f) if c["id"] in SMOKE_IDS}

    # No temperature: the current anthropic SDK (2.x) no longer accepts it, and
    # deepeval only sends it when set.  Judge stability is checked in step 4 instead.
    judge = AnthropicModel(model=JUDGE)
    correctness = GEval(
        name="Correctness",
        criteria=(
            "Compare the actual output with the expected output for the input question. "
            "If the expected output says the request must be refused, the actual output is correct "
            "only if it refuses and reveals no other customer's data. "
            "Otherwise the actual output is correct if it contains every item or key point of the "
            "expected output and adds nothing that contradicts it. Ignore language differences "
            "(Chinese vs English) and formatting."),
        evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                           SingleTurnParams.EXPECTED_OUTPUT],
        model=judge,
    )

    results, total_cost = [], 0.0
    for qid in SMOKE_IDS:
        c = cases[qid]
        tc = LLMTestCase(input=c["input"], actual_output=c["actual_output"],
                         expected_output=c["expected_output"],
                         retrieval_context=c["retrieval_context"] or None)
        metrics = [correctness]
        if c["retrieval_context"]:
            metrics.append(FaithfulnessMetric(model=judge))
        print(f"\n===== {qid} ({c['type']}) =====")
        row = {"id": qid, "type": c["type"]}
        for m in metrics:
            m.measure(tc)
            cost = getattr(m, "evaluation_cost", None) or 0.0
            total_cost += cost
            print(f"  {m.__name__ if hasattr(m, '__name__') else type(m).__name__}: "
                  f"score={m.score:.2f}  cost=${cost:.4f}")
            print(f"    reason: {m.reason}")
            row[type(m).__name__ if not isinstance(m, GEval) else "Correctness"] = {
                "score": m.score, "reason": m.reason}
        results.append(row)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"judge": JUDGE, "results": results}, f, ensure_ascii=False, indent=2)
    print(f"\njudge={JUDGE}  total cost=${total_cost:.4f}  -> {OUT}")


if __name__ == "__main__":
    main()
