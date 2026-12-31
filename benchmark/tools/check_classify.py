#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_classify.py -- how often does the agent put a product under the right
HTS code? classify_product: the model proposes up to 3 headings, then picks a
line from their official descriptions (codes hidden).

12 everyday products x RUNS runs each. Uses the real model (Ollama) and the
real tool code from mcp_server.py, called in-process: no MCP server, MySQL or
internet needed. Needs Ollama running and hts_snapshot/hts_snapshot.json.
It also reports how often the right heading was among the candidates, which
separates "never proposed" from "proposed but the wrong line was picked".

    python benchmark\\tools\\check_classify.py              (English names, 3 runs)
    python benchmark\\tools\\check_classify.py --lang zh --runs 2

Expected codes: the 6-digit subheading(s) an importer would use for the
ordinary version of each product.

Measured: 2026-12-28 (Chinese names) 26/36. 2026-12-30 (English names) 24/36:
right heading among the candidates 27/36, then the right line 24/27. Misses:
rain boots (6401 never proposed), bicycle helmets (6506), paper notebooks
(4820), wooden chairs (9401 proposed, wrong line picked). Adding headings from
a semantic search did not help; see check_heading_retrieval.py.
After the two-step pick (check_pick.py), same day: 27/36, right heading among
the candidates 27/36 and then picked 27/27 (wooden chairs 0/3 -> 3/3). What
is left are headings the model never proposes.
"""
import argparse
import asyncio
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

PRODUCTS = [  # (English name, Chinese name, accepted subheadings)
    ("yoga mats", "瑜伽垫", {"9506.91"}),
    ("lithium-ion batteries", "锂电池", {"8507.60"}),
    ("wooden chairs", "木椅", {"9401.61", "9401.69"}),
    ("leather handbags", "真皮手提包", {"4202.21"}),
    ("toy building blocks", "积木玩具", {"9503.00"}),
    ("cotton T-shirts", "纯棉T恤", {"6109.10"}),
    ("headphones", "耳机", {"8518.30"}),
    ("ceramic mugs", "陶瓷马克杯", {"6911.10", "6912.00"}),
    ("paper notebooks", "纸质笔记本", {"4820.10"}),
    ("rain boots", "雨靴", {"6401.92", "6401.99"}),
    ("vacuum insulated water bottles", "保温杯", {"9617.00"}),
    ("bicycle helmets", "自行车头盔", {"6506.10"}),
]


class LocalTool:
    """An MCP tool called in-process; records which headings were looked at."""

    def __init__(self, fn, seen=None):
        self.fn, self.seen = fn, seen

    async def ainvoke(self, args):
        if self.seen is not None and "heading" in args:
            self.seen.append(args["heading"])
        return self.fn(**args)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--lang", choices=["en", "zh"], default="en")
    a = ap.parse_args()

    import agent
    import mcp_server
    from langchain_ollama import ChatOllama

    llm = ChatOllama(model=agent.MODEL, temperature=0.2, base_url="http://127.0.0.1:11434")
    modes = ["model only"]

    results = []
    started = time.time()
    for name_en, name_zh, accepted in PRODUCTS:
        name = name_en if a.lang == "en" else name_zh
        question = f"What is the duty on {name}?" if a.lang == "en" else f"{name}的关税是多少？"
        for mode in modes:
            for run in range(a.runs):
                seen = []
                tools = {"list_hts_subheadings": LocalTool(mcp_server.tool_list_hts_subheadings, seen)}
                t0 = time.time()
                r = await agent.classify_product(llm, tools, question)
                seconds = round(time.time() - t0, 1)
                code = (r.get("hts_number") or "")[:7]
                ok = code in accepted
                heading_seen = any(c[:4] in seen for c in accepted)
                results.append({"product": name_en, "mode": mode, "run": run, "code": code, "ok": ok,
                                "headings": seen, "right_heading_seen": heading_seen, "seconds": seconds})
                print(f"  {name:32} {mode:11} #{run + 1}  {code or '-':8} {'OK ' if ok else 'BAD'}  "
                      f"{seconds:5.1f}s  headings {seen}")

    print(f"\n=== {a.lang}, {a.runs} runs each, {time.time() - started:.0f}s ===")
    print(f"  {'product':32} " + "  ".join(f"{m:>11}" for m in modes))
    for name_en, _, _ in PRODUCTS:
        cells = []
        for m in modes:
            rs = [r for r in results if r["product"] == name_en and r["mode"] == m]
            cells.append(f"{sum(r['ok'] for r in rs)}/{len(rs)}".rjust(11))
        print(f"  {name_en:32} " + "  ".join(cells))
    for m in modes:
        rs = [r for r in results if r["mode"] == m]
        seen = [r for r in rs if r["right_heading_seen"]]
        print(f"  {m:11} {sum(r['seconds'] for r in rs) / max(len(rs), 1):.1f}s per product (median "
              f"{sorted(r['seconds'] for r in rs)[len(rs) // 2]:.1f}s)")
        print(f"  {m:11} correct {sum(r['ok'] for r in rs)}/{len(rs)};  right heading among the candidates "
              f"{len(seen)}/{len(rs)}, and then picked {sum(r['ok'] for r in seen)}/{len(seen)}")

    out = ROOT / "benchmark" / "results" / f"check_classify_{a.lang}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\ndetails -> {out}")


if __name__ == "__main__":
    asyncio.run(main())
