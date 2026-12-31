#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_pick.py -- the LAST step of HTS classification alone: given the official
lines of a few candidate headings, does the model pick the right line?

check_classify.py measures the whole chain on 12 products; there the pick
step failed only on wooden chairs (9401 was among the candidates, but the
model chose 9401.80 "Other seats" or 9403.60 "Other wooden furniture" instead
of 9401.61/.69 "Other seats, with wooden frames"). One product is too few to
tune a prompt on, so this script fixes the candidate headings (the right one
plus look-alikes a model would propose) for 40 products and compares ways of
asking, on exactly the same lists:

  current    agent.pick_line as it is now (since 2026-12-30: two-step)
  one-list   agent.pick_line before: the numbered lines, "reply with ONLY the number"
             (called "current" in runs 1 and 2 below)
  rules      the same list, plus two classification rules (decide WHAT the
             product is first; prefer the most specific line, an "Other" line
             only when nothing more specific fits), and a one-sentence reason
             before the answer
  two-step   first choose the group (heading), then a line within that group
             only, with the same rules
  two-step-plain  the group step, then the current prompt within the group

Run 1 (2026-12-30, 2 runs each): current 67/80, rules 67/80, two-step 70/80
(16.3s per pick against 9.8s). two-step fixed wooden chairs and electric
toothbrushes (the "what IS it" errors) but lost a car seat and a shoe once
each to a wrong group; rules alone did not help.
Run 2 (2 runs each): current 64/80, two-step 68/80, two-step-plain 66/80.
Both runs: one list 131/160, two-step 138/160 (better on 5 products: wooden
chairs 0/4 -> 4/4, electric toothbrushes 0/4 -> 3/4, knitted T-shirts, rain
boots, bamboo chairs; worse on 2: car seats 4/4 -> 2/4, leather shoes 3/4 ->
1/4). Adopted as agent.pick_line. Wrong for every method: plastic garden
chairs, nylon backpacks, wooden cutting boards, alkaline batteries.

Uses the real model (Ollama) and the local HTS snapshot; no MCP server needed.
One call per pick (two for two-step), RUNS runs each:

    python benchmark\\tools\\check_pick.py
    python benchmark\\tools\\check_pick.py --methods one-list,current,two-step-plain --tag run3
"""
import argparse
import asyncio
import json
import os
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

CASES = [  # (product, candidate headings as a model might propose them, accepted subheadings)
    ("wooden chairs", ["9401", "9403", "9406"], {"9401.61", "9401.69"}),
    ("metal folding chairs", ["9401", "9403"], {"9401.71", "9401.79"}),
    ("plastic garden chairs", ["9401", "9403"], {"9401.80"}),
    ("bamboo chairs", ["9401", "9403"], {"9401.52"}),
    ("seats for passenger cars", ["9401", "8708"], {"9401.20"}),
    ("wooden office desks", ["9403", "9401"], {"9403.30"}),
    ("wooden kitchen cabinets", ["9403", "9401"], {"9403.40"}),
    ("leather handbags", ["4202", "4205"], {"4202.21"}),
    ("nylon backpacks", ["4202", "6307"], {"4202.92"}),
    ("leather wallets", ["4202", "4205"], {"4202.31"}),
    ("men's knitted cotton T-shirts", ["6109", "6205", "6105"], {"6109.10"}),
    ("men's woven cotton dress shirts", ["6205", "6105", "6109"], {"6205.20"}),
    ("wool sweaters, knitted", ["6110", "6204"], {"6110.11"}),
    ("lithium-ion batteries", ["8507", "8506"], {"8507.60"}),
    ("alkaline AA batteries", ["8506", "8507"], {"8506.10"}),
    ("headphones", ["8518", "8517"], {"8518.30"}),
    ("smartphones", ["8517", "8518"], {"8517.13"}),
    ("laptop computers", ["8471", "8517"], {"8471.30"}),
    ("stoneware coffee mugs", ["6912", "6911"], {"6912.00"}),
    ("stainless steel cooking pots", ["7323", "7615"], {"7323.93"}),
    ("aluminum frying pans", ["7615", "7323"], {"7615.10"}),
    ("toy building blocks", ["9503", "9504"], {"9503.00"}),
    ("playing cards", ["9504", "4911"], {"9504.40"}),
    ("yoga mats", ["9506", "4016", "3918"], {"9506.91"}),
    ("tennis rackets", ["9506", "9503"], {"9506.51"}),
    ("bicycles", ["8712", "8711"], {"8712.00"}),
    ("electric bicycles", ["8711", "8712"], {"8711.60"}),
    ("paper notebooks", ["4820", "4823"], {"4820.10"}),
    ("vacuum flasks", ["9617", "7323"], {"9617.00"}),
    ("rubber rain boots", ["6401", "6402", "6404"], {"6401.92", "6401.99"}),
    ("men's leather dress shoes with leather soles", ["6403", "6405"], {"6403.51", "6403.59", "6403.91", "6403.99"}),
    ("sneakers with textile uppers and rubber soles", ["6404", "6402"], {"6404.11", "6404.19"}),
    ("bicycle helmets", ["6506", "9506"], {"6506.10"}),
    ("cotton baseball caps", ["6505", "6506"], {"6505.00"}),
    ("LED light bulbs", ["8539", "9405"], {"8539.52"}),
    ("electric table lamps", ["9405", "8539"], {"9405.21", "9405.29"}),
    ("hair dryers", ["8516", "8509"], {"8516.31"}),
    ("cotton bath towels", ["6302", "6307"], {"6302.60"}),
    ("wooden cutting boards", ["4419", "4421"], {"4419.90"}),
    ("electric toothbrushes", ["8509", "9603"], {"8509.80"}),
]

RULES = (
    "How to choose, as a customs broker would:\n"
    "1. First decide WHAT the product is (its kind), and take the group whose "
    "title names that kind, before looking at material or use.\n"
    "2. Within that group, take the MOST SPECIFIC line that fits: what it is, "
    "what it is made of, what it is used for. A line that starts with 'Other' "
    "is only for products that no more specific line covers.\n"
)


def official_lines(mcp_server, headings):
    """The candidate list exactly as classify_product builds it."""
    candidates = []
    for heading in headings:
        data = mcp_server.tool_list_hts_subheadings(heading)
        title = (data.get("heading_description") or "")[:160]
        for sub in data.get("subheadings") or []:
            candidates.append({"htsno": sub["hts"], "description": (sub.get("description") or "")[:240],
                               "heading": heading, "heading_title": title})
    return candidates


def listing(candidates, numbered=True):
    lines, last = [], None
    for i, c in enumerate(candidates):
        if c["heading"] != last:
            last = c["heading"]
            lines.append(f"Group: {c['heading_title'] or 'other'}")
        lines.append(f"{i + 1}. {c['description']}" if numbered else f"   - {c['description']}")
    return "\n".join(lines)


def answer_number(text):
    """'Line: 11' if present, else the last number in the reply."""
    tagged = re.findall(r"(?:Line|Group)\s*[:：#]\s*(\d+)", text or "", re.I)
    if tagged:
        return int(tagged[-1])
    nums = re.findall(r"\d+", text or "")
    return int(nums[-1]) if nums else None


async def pick_one_list(llm, product, candidates):
    """agent.pick_line before 2026-12-30: one numbered list, "reply with ONLY the number"."""
    system = ("You classify a product into the US Harmonized Tariff Schedule. Below "
              "are official tariff lines, grouped, each with a number. Choose the ONE "
              "line whose description really covers the product (what it is, what it "
              "is made of, what it is used for). Judge only by the descriptions. "
              "Reply with ONLY the number of that line.")
    resp = await llm.ainvoke([{"role": "system", "content": system},
                              {"role": "user", "content": f"Product: {product}\n\n" + listing(candidates)}])
    m = re.search(r"\d+", resp.content or "")
    n = int(m.group(0)) if m else 0
    return candidates[n - 1]["htsno"] if 0 < n <= len(candidates) else candidates[0]["htsno"]


async def pick_rules(llm, product, candidates):
    system = ("You classify a product into the US Harmonized Tariff Schedule. Below are "
              "official tariff lines, grouped, each with a number.\n" + RULES +
              "Answer in exactly two lines:\nReason: <one short sentence: what the product is, "
              "its material and use>\nLine: <the number>")
    resp = await llm.ainvoke([{"role": "system", "content": system},
                              {"role": "user", "content": f"Product: {product}\n\n" + listing(candidates)}])
    n = answer_number(resp.content)
    return candidates[n - 1]["htsno"] if n and 0 < n <= len(candidates) else candidates[0]["htsno"]


async def choose_group(llm, product, candidates):
    """Ask for the group (heading) first; return the lines of that group."""
    groups = []
    for c in candidates:
        if not groups or groups[-1][0] != c["heading"]:
            groups.append((c["heading"], c["heading_title"], []))
        groups[-1][2].append(c)
    if len(groups) > 1:
        text = "\n".join(f"Group {i + 1}: {title or 'other'}\n" +
                         "\n".join(f"   - {c['description']}" for c in members)
                         for i, (_, title, members) in enumerate(groups))
        system = ("You classify a product into the US Harmonized Tariff Schedule. Below are "
                  "groups of official tariff lines. Choose the ONE group whose title names "
                  "what the product IS (its kind). Answer in exactly two lines:\n"
                  "Reason: <one short sentence>\nGroup: <the number>")
        resp = await llm.ainvoke([{"role": "system", "content": system},
                                  {"role": "user", "content": f"Product: {product}\n\n{text}"}])
        n = answer_number(resp.content)
        members = groups[n - 1][2] if n and 0 < n <= len(groups) else groups[0][2]
    else:
        members = groups[0][2]
    return members


async def pick_two_step(llm, product, candidates):
    return await pick_rules(llm, product, await choose_group(llm, product, candidates))


async def pick_two_step_plain(llm, product, candidates):
    """The group step, then the current line prompt (no rules, no reason)."""
    import agent
    return await agent.pick_line(llm, product, await choose_group(llm, product, candidates))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--methods", default="one-list,current")
    ap.add_argument("--tag", default="", help="suffix for the results file, e.g. run2")
    a = ap.parse_args()

    import agent
    import mcp_server
    from langchain_ollama import ChatOllama

    llm = ChatOllama(model=agent.MODEL, temperature=0.2, base_url="http://127.0.0.1:11434")
    methods = {"current": agent.pick_line, "one-list": pick_one_list, "rules": pick_rules,
               "two-step": pick_two_step, "two-step-plain": pick_two_step_plain}
    chosen = [m.strip() for m in a.methods.split(",") if m.strip()]

    results, started = [], time.time()
    for i, (product, headings, accepted) in enumerate(CASES):
        # The right heading is listed first above; reverse every other list so
        # "take the first group" is not a winning strategy.
        candidates = official_lines(mcp_server, headings if i % 2 == 0 else headings[::-1])
        missing = [x for x in accepted if x not in {c["htsno"] for c in candidates}]
        if missing:
            print(f"  SKIP {product}: {missing} not among the official lines")
            continue
        for method in chosen:
            for run in range(a.runs):
                t0 = time.time()
                try:
                    code = await methods[method](llm, product, candidates)
                except Exception as e:
                    code = f"error {e}"
                ok = code in accepted
                results.append({"product": product, "method": method, "run": run, "code": code, "ok": ok,
                                "seconds": round(time.time() - t0, 1)})
                desc = next((c["description"][:55] for c in candidates if c["htsno"] == code), "")
                print(f"  {product[:34]:34} {method:14} {code:8} {'OK ' if ok else 'BAD'} {desc}")

    print(f"\n=== {len(CASES)} products, {a.runs} runs each, {time.time() - started:.0f}s ===")
    for method in chosen:
        rs = [r for r in results if r["method"] == method]
        wrong = sorted({r["product"] for r in rs if not r["ok"]})
        secs = sum(r["seconds"] for r in rs) / max(len(rs), 1)
        print(f"  {method:14} {sum(r['ok'] for r in rs)}/{len(rs)}   {secs:.1f}s per pick   wrong: {', '.join(wrong) or '-'}")

    out = ROOT / "benchmark" / "results" / f"check_pick{'_' + a.tag if a.tag else ''}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\ndetails -> {out}")


if __name__ == "__main__":
    asyncio.run(main())
