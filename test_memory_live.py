#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_memory_live.py
-------------------------------------------------------------------
Live check of the memory EXTRACTOR against the real local model.

test_memory.py covers the writer and the parsing with a fake LLM. What it
cannot answer is the question that actually decides whether automatic memory
is usable: does Gemma propose GOOD operations, and how long does the extra
call add to each round?

This script answers both. It needs Ollama running (ollama serve) but not
MySQL, not the MCP server and not a login -- the extractor only needs an LLM.

Two failure modes are being watched:
  over-extraction  : inventing a fact from a plain product question. This is
                     the dangerous one, since a wrong fact is injected into
                     every later prompt.
  under-extraction : missing a statement regex already missed (the paraphrase
                     case is the whole reason this step exists).

Run: python test_memory_live.py
"""

import time
import asyncio

import memory
import memory_extract
from langchain_ollama import ChatOllama

MODEL = "gemma4-fast"

# (turn, acceptable slots or None for "should store nothing", note)
# Several slots can be a fair reading of the same sentence -- "走电子这块" is
# legitimately business OR products. What is being checked is that the fact
# gets captured at all, not that it lands in one particular slot.
CASES = [
    ("我们公司主要做汽车配件进口", ("business", "products"),
     "plain statement, regex also catches this"),
    ("我这边主要走电子这块",       ("business", "products"),
     "PARAPHRASE - regex misses it, this step exists for this case"),
    ("我们主要从中国进口",         ("sourcing",),  "sourcing statement"),
    ("我们的客户主要是欧洲经销商", ("customers",), "customer statement"),
    ("锂电池关税多少?",            None,         "OVER-EXTRACTION TEST"),
    ("帮我查一下订单 1001",        None,         "OVER-EXTRACTION TEST"),
    ("8507.60 的税率是多少",       None,         "OVER-EXTRACTION TEST"),
    ("什么是到岸价?",              None,         "OVER-EXTRACTION TEST"),
    # English half: customers ask in both languages, so the extractor is
    # checked in both. Same slots, same over-extraction discipline.
    ("we import auto parts from Vietnam",  ("business", "sourcing"),
     "EN statement"),
    ("our customers are mostly European distributors", ("customers",),
     "EN customer statement"),
    ("we only ship by sea",                ("preference", "other"),
     "EN preference"),
    ("what is the duty on lithium batteries?", None,
     "EN OVER-EXTRACTION TEST"),
    ("show me my orders",                  None, "EN OVER-EXTRACTION TEST"),
    ("how much is HTS 8507.60",            None, "EN OVER-EXTRACTION TEST"),
]

# Run against an existing profile so update/delete have something to act on.
UPDATE_CASES = [
    ("我们改从越南采购了", "sourcing", "越南", "should UPDATE, not add"),
    ("我们不再走海运了",   None,       None,   "should DELETE preference"),
]


async def main():
    llm = ChatOllama(model=MODEL, temperature=0.2,
                     base_url="http://127.0.0.1:11434")

    print(f"=== live extractor check against {MODEL} ===\n")
    print("warming up the model (first call loads it into VRAM)...")
    t0 = time.perf_counter()
    await memory_extract.propose(llm, "hello")
    print(f"  warm-up call: {time.perf_counter() - t0:.1f}s\n")

    timings, wrong = [], 0

    print("--- 1. fresh extraction ---")
    for turn, expected_slot, note in CASES:
        t0 = time.perf_counter()
        ops = await memory_extract.propose(llm, turn)
        elapsed = time.perf_counter() - t0
        timings.append(elapsed)

        slots = [o.get("slot") for o in ops]
        if expected_slot is None:
            ok = not ops
        else:
            ok = any(s in slots for s in expected_slot)
        wrong += 0 if ok else 1
        print(f"  [{'OK  ' if ok else 'MISS'}] {elapsed:5.1f}s  {turn}")
        print(f"          {note}")
        print(f"          -> {ops if ops else '(nothing)'}")

    print("\n--- 2. update / delete against an existing profile ---")
    profile = {}
    memory.apply_ops(profile, [
        {"action": "create", "slot": "business",   "text": "汽车配件进口"},
        {"action": "create", "slot": "sourcing",   "text": "中国"},
        {"action": "create", "slot": "preference", "text": "海运"},
    ])
    print(f"  starting profile: {memory.render(profile)}")

    for turn, slot, expected_value, note in UPDATE_CASES:
        t0 = time.perf_counter()
        ops = await memory_extract.propose(
            llm, turn, profile_line=memory.render(profile))
        elapsed = time.perf_counter() - t0
        timings.append(elapsed)
        changes = memory.apply_ops(profile, ops)

        if slot is None:                      # delete case
            ok = "preference" not in profile.get("slots", {})
        else:
            ok = profile.get("slots", {}).get(slot) == expected_value
        wrong += 0 if ok else 1
        print(f"  [{'OK  ' if ok else 'MISS'}] {elapsed:5.1f}s  {turn}   ({note})")
        print(f"          ops     -> {ops if ops else '(nothing)'}")
        print(f"          changes -> {changes if changes else '(none)'}")
        print(f"          profile -> {memory.render(profile)}")

    # --- 3. what the gate would skip (no model calls, instant) -------------
    print("\n--- 3. gate: which turns skip the model call entirely ---")
    print(f"  USE_GATE = {memory_extract.USE_GATE}")
    skipped = 0
    for turn, expected_slot, _ in CASES:
        runs = memory_extract.should_run(turn)
        skipped += 0 if runs else 1
        # Skipping a turn that had a fact to store is the gate's failure mode.
        harm = "" if runs or expected_slot is None else "   <-- LOSES A FACT"
        print(f"  {'run ' if runs else 'SKIP'}  {turn}{harm}")
    print(f"  would skip {skipped}/{len(CASES)} turns, "
          f"saving ~{skipped * 7.8:.0f}s across this set")

    avg = sum(timings) / len(timings)
    print(f"\n--- summary ---")
    print(f"  extraction cost per round: avg {avg:.1f}s  "
          f"min {min(timings):.1f}s  max {max(timings):.1f}s")
    print(f"  this is what SHOW_MEMORY_TIMING prints on every turn")
    print(f"  mismatches: {wrong} / {len(CASES) + len(UPDATE_CASES)}")
    if wrong:
        print("  NOTE: a MISS on an OVER-EXTRACTION TEST is the serious kind -- "
              "add another negative example to EXAMPLES in memory_extract.py")
    return wrong


if __name__ == "__main__":
    raise SystemExit(1 if asyncio.run(main()) else 0)
