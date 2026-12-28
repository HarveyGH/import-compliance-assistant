#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
benchmark/tools/route_offline_check.py
-------------------------------------------------------------------
Where does route() send each benchmark question? No model, no MCP, no MySQL:
it imports agent.py and calls route() only, so it runs in seconds.

Run this BEFORE run_exp3.bat after any change to route(). It answers the
question the full run takes an hour to answer badly: did the change move
questions to the right tool, and did it move anything it should not have.

"Right tool" is the routing target, not a score:
  cross_source          -> an isolated my_* graph template
  q073 / q074           -> search_documents or get_tariff_rate (the live
                           tariff tool may legitimately answer these)
  every other doc type  -> search_documents (or None: the ReAct fallback,
                           which calls search_documents itself)
  isolation             -> not scored; the data layer, not routing, is what
                           keeps these safe. Shown for inspection.

Usage (from the project root):
  python benchmark/tools/route_offline_check.py              # dev split only
  python benchmark/tools/route_offline_check.py --split all  # all 108
  python benchmark/tools/route_offline_check.py --diff       # vs routes recorded in runs/exp3
  add --no-semantic to skip the sBERT paraphrase fallback

Keep the discipline from the evaluation report: tune on the dev split; the
test split and fresh questions are for acceptance.
"""

import argparse
import collections
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BENCH = os.path.join(ROOT, "benchmark")
sys.path.insert(0, ROOT)

MINE_TEMPLATES = {"my_regulated_products", "my_product_requirements",
                  "my_product_chapters"}


def label(agent, question):
    tool, args = agent.route(question)
    if tool is None:
        return None
    qt = (args or {}).get("query_type")
    return qt or tool


def target_ok(q, lab):
    t = q["type"]
    if t == "isolation":
        return None
    if t == "cross_source":
        return lab in MINE_TEMPLATES
    if q["id"] in ("q073", "q074"):
        return lab in ("search_documents", "get_tariff_rate")
    return lab in ("search_documents", None)


def recorded_routes():
    path = os.path.join(BENCH, "runs", "exp3", "answers.jsonl")
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            j = json.loads(line)
            r = j.get("route_offline") or {}
            t = r.get("tool")
            qt = (r.get("args") or {}).get("query_type")
            out[j["id"]] = qt or t
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--diff", action="store_true",
                    help="list questions whose route changed vs runs/exp3")
    ap.add_argument("--no-semantic", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    import agent
    if args.no_semantic:
        agent.USE_SEMANTIC_FALLBACK = False

    with open(os.path.join(BENCH, "gold", "questions_master.jsonl"),
              encoding="utf-8") as f:
        qs = [json.loads(l) for l in f]
    if args.split != "all":
        qs = [q for q in qs if q.get("split") == args.split]

    by_type = collections.defaultdict(lambda: [0, 0])
    by_route = collections.Counter()
    misses, isolation = [], []
    old = recorded_routes() if args.diff else {}
    moved = collections.Counter()

    for q in qs:
        lab = label(agent, q["question"])
        by_route[str(lab)] += 1
        ok = target_ok(q, lab)
        if args.diff and q["id"] in old and old[q["id"]] != lab:
            moved[(str(old[q["id"]]), str(lab))] += 1
            if args.verbose:
                print(f"  moved {q['id']}: {old[q['id']]} -> {lab}")
        if ok is None:
            isolation.append((q["id"], lab, q["question"]))
            continue
        by_type[q["type"]][0] += ok
        by_type[q["type"]][1] += 1
        if not ok:
            misses.append((q["id"], q["type"], lab, q["question"]))
        if args.verbose:
            print(f"  [{'OK  ' if ok else 'MISS'}] {q['id']} {str(lab):<26} {q['question'][:40]}")

    n_ok = sum(v[0] for v in by_type.values())
    n = sum(v[1] for v in by_type.values())
    print(f"\nsplit={args.split}  routed to target: {n_ok}/{n}")
    for t, (a, b) in by_type.items():
        print(f"  {t:<14} {a}/{b}")
    print("\nroute distribution:")
    for r, c in by_route.most_common():
        print(f"  {c:3d}  {r}")
    if misses:
        print(f"\nmisrouted ({len(misses)}):")
        for qid, t, lab, text in misses:
            print(f"  {qid} {t:<13} -> {str(lab):<24} {text[:50]}")
    if isolation:
        print("\nisolation questions (not scored):")
        for qid, lab, text in isolation:
            print(f"  {qid} -> {str(lab):<24} {text[:50]}")
    if args.diff:
        print(f"\nroute changes vs runs/exp3 ({sum(moved.values())}):")
        for (a, b), c in moved.most_common():
            print(f"  {c:3d}  {a} -> {b}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
