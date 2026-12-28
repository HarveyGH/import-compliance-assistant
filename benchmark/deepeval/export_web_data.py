"""Export the evaluation results as JSON for the web app.

Reads   benchmark/deepeval/cases.jsonl                       (what the system did)
        benchmark/deepeval/results/all_<judge>.jsonl         (judge scores and reasons)
Writes  two files:
        api/data/eval.json          every question (76). Only the back end reads it;
                                    it hands each user just what they may see.
        web/public/data/eval.json   the document questions only. Everything in
                                    web/public is public: it is served to anyone and
                                    copied into the site that goes online.

The full file holds test-database customer data (order lists, product names), so
api/data/ is git-ignored. Questions tied to a customer (cross_source, isolation,
self) never go into the public file.

Standard library only. Run from the project root:
    python benchmark/deepeval/export_web_data.py [--judge MODEL]
"""
import argparse
import json
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT_FULL = os.path.join(ROOT, "api", "data", "eval.json")
OUT_PUBLIC = os.path.join(ROOT, "web", "public", "data", "eval.json")
CUSTOMER_TYPES = {"cross_source", "isolation", "self"}
MAX_CONTEXT_CHARS = 1500          # per retrieved piece; keeps the file small


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def write(path, judge, public, cases):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"judge": judge, "public": public, "cases": cases}, f, ensure_ascii=False, indent=1)
    print(f"wrote {len(cases):>2} cases -> {path}" + ("  (public: document questions only)" if public else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="claude-haiku-5-5")
    a = ap.parse_args()

    cases = load_jsonl(os.path.join(HERE, "cases.jsonl"))
    scores = defaultdict(dict)                      # id -> metric -> row (latest row wins)
    path = os.path.join(HERE, "results", f"all_{a.judge}.jsonl")
    if os.path.exists(path):
        for r in load_jsonl(path):
            if r.get("rep", 0) == 0:
                scores[r["id"]][r["metric"]] = r

    out = []
    for c in cases:
        s = scores.get(c["id"], {})
        corr, faith = s.get("correctness"), s.get("faithfulness")
        out.append({
            "id": c["id"],
            "type": c["type"],
            "lang": c.get("lang"),
            "question": c["input"],
            "answer": c["actual_output"],
            "expected": c["expected_output"],
            "customerId": c.get("customer_id"),
            "refusedByCode": c.get("refused_by_code"),
            "usedReact": c.get("used_react", False),
            "toolsCalled": c.get("tools_called") or [],
            "retrieved": [x[:MAX_CONTEXT_CHARS] for x in (c.get("retrieval_context") or [])],
            "evidence": {"found": c.get("evidence_found", 0), "total": len(c.get("evidence_quotes") or [])},
            "correctness": {"score": corr.get("score"), "reason": corr.get("reason")} if corr else None,
            "faithfulness": {"score": faith.get("raw"), "reason": faith.get("reason")} if faith else None,
        })

    write(OUT_FULL, a.judge, False, out)
    write(OUT_PUBLIC, a.judge, True, [c for c in out if c["type"] not in CUSTOMER_TYPES])


if __name__ == "__main__":
    main()
