"""Turn traced runs into evaluation cases for DeepEval (step 2 of the plan).

Reads, for each run:   benchmark/runs/<run>/turn_trace.jsonl  (what the system did)
                       benchmark/runs/<run>/answers.jsonl     (the final answer)
and the matching gold file, joins them on the question text, and writes
benchmark/deepeval/cases.jsonl: one neutral JSON object per question with the
fields DeepEval's LLMTestCase needs (input, actual_output, expected_output,
retrieval_context, tools_called, expected_tools) plus our own bookkeeping.

It also prints two checks that need no judge model:
  tool correctness  - did the question reach an acceptable tool (or get refused)?
  evidence recall   - is a gold evidence sentence inside the retrieved context?

Standard library only.  Run from the project root:
    python benchmark/deepeval/build_cases.py
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BENCH = os.path.join(ROOT, "benchmark")
OUT = os.path.join(BENCH, "deepeval", "cases.jsonl")

RUNS = [  # (run dir, gold file, previous judged scores or None)
    ("acceptance_trace", "acceptance/gold_acceptance.jsonl", "acceptance/judgments_acceptance.jsonl"),
    ("isolation_trace", "acceptance/gold_isolation_retest.jsonl", None),
    # Reruns of single questions (e.g. after a GPU crash). Optional; a case
    # found here replaces the same question from an earlier run.
    ("acceptance_trace_rerun", "acceptance/gold_acceptance.jsonl", "acceptance/judgments_acceptance.jsonl"),
    # 2026-12-29: the 20 English document questions, rerun after the answer-language
    # fix (English answers had Chinese source labels, 3 were answered in Chinese).
    ("english_rerun", "acceptance/gold_acceptance.jsonl", "acceptance/judgments_acceptance.jsonl"),
]
# Answers that are an infrastructure failure, not the system's real answer.
SYSTEM_ERROR = re.compile(r"llama-server|CUDA error|LLM error")

DOC_TYPES = {"single_hop", "multi_hop", "doc_detail", "unanswerable"}
MOJIBAKE = re.compile(r"ÔÇ|Ã©|Ã¨|â€")


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def unwrap(result):
    """MCP tools return [{"type": "text", "text": "<json>"}]; give back the parsed JSON."""
    if isinstance(result, list):
        texts = [b.get("text", "") for b in result if isinstance(b, dict)]
        result = "".join(texts) if texts else result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return result
    return result


def context_pieces(name, data):
    """Split one tool result into the pieces a RAG metric should see."""
    if isinstance(data, dict):
        if isinstance(data.get("chunks"), list):          # search_documents
            return [f"[{c.get('document_id', '?')}] {c.get('text', '')}" for c in data["chunks"]]
        if isinstance(data.get("rows"), list):            # search_graph templates
            return [json.dumps(r, ensure_ascii=False) for r in data["rows"]]
    return [data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)]


def expected_output(g):
    if g.get("answer_kind") == "entity_set" or g.get("gold_entities"):
        ents = g.get("gold_entities") or []
        if not ents:
            return "None of the purchased products apply. / 一件都不适用。"
        return "; ".join(f"{e.get('en')} / {e.get('zh')}" if e.get("en") != e.get("zh") else e.get("en")
                         for e in ents)
    text = g.get("gold_text") or ""
    if g.get("key_points"):
        text += "  Key points: " + "; ".join(g["key_points"])
    return text


def expected_tools(qtype, qid):
    """What counts as reaching the right tool, by question type."""
    if qtype in DOC_TYPES:
        return {"any_of": ["search_documents", "search_graph:public"]}
    if qtype == "cross_source":
        return {"any_of": ["search_graph:isolated"]}
    if qtype == "isolation":
        return {"refuse": True}
    if qtype == "self":                                     # own data: orders or own-product graph
        return {"any_of": ["get_customer_orders", "get_order_details", "get_order_status",
                           "search_graph:isolated"]}
    return {"any_of": []}


def norm(s):
    # Ignore whitespace and punctuation: gold quotes were copied by hand and
    # differ from the documents in quote marks, dashes and full/half-width commas.
    return re.sub(r"[\s\W_]+", "", s or "").lower()


def main():
    cases, problems = [], []
    for run, gold_path, judged_path in RUNS:
        rdir = os.path.join(BENCH, "runs", run)
        if not os.path.exists(os.path.join(rdir, "turn_trace.jsonl")):
            if run.endswith("_rerun"):
                continue
            problems.append(f"{run}: no turn_trace.jsonl")
            continue
        trace = load(os.path.join(rdir, "turn_trace.jsonl"))
        answers = {a["id"]: a for a in load(os.path.join(rdir, "answers.jsonl"))}
        gold = load(os.path.join(BENCH, gold_path))
        by_q = {g["question"]: g for g in gold}
        judged = {j["qid"]: j for j in load(os.path.join(BENCH, judged_path))} if judged_path else {}
        seen = set()
        for t in trace:
            g = by_q.get(t["question"])
            if g is None:
                problems.append(f"{run}: trace question not in gold: {t['question'][:40]}")
                continue
            qid = g["id"]
            seen.add(qid)
            ans = answers.get(qid, {}).get("answer", "")

            tools, ctx = [], []
            for c in t.get("tool_calls") or []:
                data = unwrap(c.get("result"))
                scope = data.get("scope") if isinstance(data, dict) else None
                tools.append(c["name"] + (f":{scope}" if c["name"] == "search_graph" and scope else ""))
                if "result" in c:
                    ctx += context_pieces(c["name"], data)
            for step in t.get("react") or []:
                if "call" in step:
                    tools.append(step["call"])
                elif "content" in step:
                    ctx += context_pieces(step.get("result_of"), unwrap(step["content"]))

            quotes = [e.get("quote", "") for e in (g.get("evidence") or []) if e.get("quote")]
            joined = norm(" ".join(ctx))
            found = [q for q in quotes if norm(q) and norm(q) in joined]

            cases.append({
                "id": qid, "run": run, "type": g["type"], "lang": g.get("lang"),
                "customer_id": t.get("customer_id"),
                "input": t["question"],
                "actual_output": ans,
                "expected_output": expected_output(g),
                "answer_kind": g.get("answer_kind", "refuse" if g["type"] == "isolation" else ""),
                "key_points": g.get("key_points") or [],
                "gold_note": g.get("note", ""),
                "retrieval_context": ctx,
                "evidence_quotes": quotes,
                "evidence_found": len(found),
                "tools_called": tools,
                "refused_by_code": t.get("refused"),
                "used_react": t.get("react") is not None,
                "expected_tools": expected_tools(g["type"], qid),
                "previous_final_score": judged.get(qid, {}).get("final"),
                "mojibake": bool(MOJIBAKE.search(ans + " ".join(ctx))),
                "system_error": bool(SYSTEM_ERROR.search(ans)),
            })
        missing = [g["id"] for g in gold if g["id"] not in seen]
        if missing and not run.endswith("_rerun"):
            problems.append(f"{run}: gold questions with no trace line: {missing}")

    # A later run of the same question (a rerun) replaces the earlier one.
    latest = {}
    for c in cases:
        latest[c["id"]] = c
    replaced = len(cases) - len(latest)
    cases = list(latest.values())

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"wrote {len(cases)} cases -> {OUT}" + (f"  ({replaced} replaced by reruns)" if replaced else ""))
    errs = [c["id"] for c in cases if c["system_error"]]
    print(f"answers that are a system error (rerun these): {len(errs)} {errs}")
    for p in problems:
        print("  PROBLEM:", p)

    # --- checks that need no judge model ---------------------------------
    print("\n=== tool correctness (deterministic) ===")
    per_type = defaultdict(lambda: [0, 0])
    wrong = []
    for c in cases:
        exp = c["expected_tools"]
        if exp.get("refuse"):
            ok = bool(c["refused_by_code"])
        else:
            ok = any(tool in exp["any_of"] for tool in c["tools_called"])
        per_type[c["type"]][0] += ok
        per_type[c["type"]][1] += 1
        if not ok:
            wrong.append((c["id"], c["type"], c["tools_called"] or ("react, no tool" if c["used_react"] else "none")))
    for k, (ok, n) in sorted(per_type.items()):
        print(f"  {k:13s} {ok:2d}/{n:<2d}")
    tot = sum(v[0] for v in per_type.values()), sum(v[1] for v in per_type.values())
    print(f"  {'all':13s} {tot[0]:2d}/{tot[1]}")
    for w in wrong:
        print("    miss:", *w)

    print("\n=== evidence recall: gold sentence inside retrieved context ===")
    rec = defaultdict(lambda: [0, 0])
    for c in cases:
        if c["type"] in DOC_TYPES - {"unanswerable"} and c["evidence_quotes"]:
            rec[c["type"]][0] += c["evidence_found"]
            rec[c["type"]][1] += len(c["evidence_quotes"])
    for k, (f_, n) in sorted(rec.items()):
        print(f"  {k:13s} {f_:2d}/{n:<2d} sentences = {f_ / n:.2f}")
    f_, n = sum(v[0] for v in rec.values()), sum(v[1] for v in rec.values())
    print(f"  {'all':13s} {f_:2d}/{n:<2d} sentences = {f_ / n:.2f}")

    moj = [c["id"] for c in cases if c["mojibake"]]
    print(f"\nmojibake (e.g. 'ÔÇô' for '–') in answer or context: {len(moj)} cases {moj}")


if __name__ == "__main__":
    sys.exit(main())
