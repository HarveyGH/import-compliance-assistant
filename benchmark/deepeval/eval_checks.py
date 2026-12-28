"""Quick regression checks for the evaluation set (step 5, quick tier).

No GPU, no services, no API calls, a few seconds:

  routing   Runs the CURRENT other_party() + route() offline on all 76
            evaluation questions and checks each reaches an acceptable tool
            (or is refused). Reflects the code as it is now.
  last run  From cases.jsonl (the last traced GPU run): no answer is a system
            error, and gold evidence sentences are still being retrieved.

A baseline (baseline.json, committed) records what passes today. The tests
fail when something that passed before now fails -- a regression -- and
report improvements, so the baseline only moves when you choose:

    python benchmark/deepeval/eval_checks.py                    # report
    python benchmark/deepeval/eval_checks.py --update-baseline  # accept current state
    python -m pytest benchmark/deepeval/test_eval.py            # the tests

Run in the environment that runs the system (it imports agent.py), not .venv-eval.
"""
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
ROOT = os.path.dirname(BENCH)
BASELINE = os.path.join(HERE, "baseline.json")
CASES = os.path.join(HERE, "cases.jsonl")
GOLD_FILES = ["gold_acceptance.jsonl", "gold_isolation_retest.jsonl"]

sys.path.insert(0, HERE)
from build_cases import DOC_TYPES, expected_tools  # noqa: E402  (same definition of "right tool")


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def questions():
    out = []
    for name in GOLD_FILES:
        out += load_jsonl(os.path.join(BENCH, "acceptance", name))
    return out


def _label(tool, args):
    if tool is None:
        return "react"                       # route() gave up: the ReAct fallback decides at run time
    if tool == "search_graph":
        qt = (args or {}).get("query_type", "")
        return "search_graph:" + ("isolated" if qt.startswith("my_") else "public")
    return tool


def offline_routing(agent=None):
    """{id: {"type", "got", "ok"}} for the current routing code."""
    if agent is None:
        sys.path.insert(0, ROOT)
        import agent  # noqa: F811  (the real system)
    res = {}
    for g in questions():
        cid = g.get("customer_id") or 1          # run_exp3 logs in as customer 1 when none is given
        exp = expected_tools(g["type"], g["id"])
        refused = agent.other_party(g["question"], cid, f"test{cid}@example.com")
        if refused:
            got = "refused"
        else:
            got = _label(*agent.route(g["question"]))
        ok = (got == "refused") if exp.get("refuse") else (got in exp["any_of"])
        res[g["id"]] = {"type": g["type"], "got": got, "ok": ok}
    return res


def last_run():
    """Checks on the last traced run, or None if cases.jsonl does not exist."""
    if not os.path.exists(CASES):
        return None
    cases = load_jsonl(CASES)
    recall = defaultdict(lambda: [0, 0])
    for c in cases:
        if c["type"] in DOC_TYPES - {"unanswerable"} and c["evidence_quotes"]:
            recall[c["type"]][0] += c["evidence_found"]
            recall[c["type"]][1] += len(c["evidence_quotes"])
    found = sum(v[0] for v in recall.values())
    total = sum(v[1] for v in recall.values())
    return {
        "system_errors": [c["id"] for c in cases if c.get("system_error")],
        "recall": {k: round(f / n, 3) for k, (f, n) in recall.items()} | {"all": round(found / max(total, 1), 3)},
        "missed_evidence": sorted(c["id"] for c in cases
                                  if c["evidence_quotes"] and c["evidence_found"] < len(c["evidence_quotes"])
                                  and c["type"] in DOC_TYPES),
    }


def current_state(agent=None):
    routing = offline_routing(agent)
    return {"routing_pass": sorted(i for i, r in routing.items() if r["ok"]),
            "routing_total": len(routing),
            "last_run": last_run()}, routing


def load_baseline():
    if not os.path.exists(BASELINE):
        return None
    with open(BASELINE, encoding="utf-8") as f:
        return json.load(f)


def main():
    state, routing = current_state()
    base = load_baseline()
    by_type = defaultdict(lambda: [0, 0])
    for r in routing.values():
        by_type[r["type"]][0] += r["ok"]
        by_type[r["type"]][1] += 1
    print("=== offline routing (current code) ===")
    for k, (ok, n) in sorted(by_type.items()):
        print(f"  {k:13s} {ok:2d}/{n}")
    print(f"  {'all':13s} {len(state['routing_pass']):2d}/{state['routing_total']}")
    for i, r in sorted(routing.items()):
        if not r["ok"]:
            print(f"    miss: {i} {r['type']:12s} -> {r['got']}")
    lr = state["last_run"]
    if lr:
        print("\n=== last traced run (cases.jsonl) ===")
        print(f"  system errors: {lr['system_errors'] or 'none'}")
        print(f"  evidence recall: {lr['recall']}")
    if base:
        was, now = set(base["routing_pass"]), set(state["routing_pass"])
        print("\n=== compared with baseline ===")
        print(f"  routing: newly failing {sorted(was - now) or 'none'}; newly passing {sorted(now - was) or 'none'}")
    if "--update-baseline" in sys.argv:
        with open(BASELINE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        print(f"\nbaseline written -> {BASELINE}")
    elif not base:
        print("\nno baseline yet: run again with --update-baseline to record the current state")


if __name__ == "__main__":
    main()
