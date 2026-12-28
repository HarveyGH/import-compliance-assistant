#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
benchmark/tools/check_requirements_template.py
-------------------------------------------------------------------
Runs the my_product_requirements template against the LIVE graph for the 18
cross-source benchmark questions, without any model. Answers two questions
before an hour-long run_exp3:

  1. Does the Cypher run at all, and return what it was designed to return?
     Each customer's rows are compared with EXPECTED, computed offline on
     2026-11-10 from the public-graph export in exp2_workspace (graph 5a231c15)
     plus benchmark/data/customer_purchases.json. A mismatch means either the
     graph changed or the template does not do what the simulation did.

  2. Could a model answer from these rows? Per question:
       gold_hit     the rule appears on every gold product's row
       strong_fp    the rule appears on a distractor at level=matched
       weak_fp      the rule appears on a distractor only at chapter_guess /
                    chapter_general -- the note tells the model to hedge these
     This is an upper bound for the answer, not a score: the model still has to
     read the rows correctly.

Run from the project root (needs graphrag/.env, like mcp_server.py):
  python benchmark/tools/check_requirements_template.py
  python benchmark/tools/check_requirements_template.py --show x004

The expectation switches automatically once the curated kind edges from
graphrag/add_curated_kind_edges.py are in the graph.
"""

import argparse
import collections
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
BENCH = os.path.join(ROOT, "benchmark")

RULE_KEYS = {
    "fda":   ["facility registration", "product listing",
              "modernization of cosmetics"],
    "lacey": ["lacey"],
    "ftc":   ["fibre content", "fiber content"],
    "cpc":   ["children's product certificate"],
    "copy":  ["copyright", "pira"],
    "s232":  ["section 232"],
    "bed":   ["1632", "1633"],
}

# Offline expectation per question: number of rows (one per purchased
# product) and which products carry at least one rule.
EXPECTED_BASE = {
    "x001": {
        "n_rows": 8,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Electric Toothbrush Sonic Pro",
            "Orthopedic Dog Bed Large",
            "Trekking Poles Carbon Fibre"
        ]
    },
    "x002": {
        "n_rows": 11,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Espresso Machine Semi-Auto",
            "Resistance Bands Set 5pc",
            "Robot Vacuum Cleaner",
            "Smart Air Purifier",
            "Smart Home Hub v3"
        ]
    },
    "x003": {
        "n_rows": 5,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Robot Vacuum Cleaner",
            "True Wireless Earbuds"
        ]
    },
    "x004": {
        "n_rows": 4,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Bamboo Cutting Board Set",
            "Wireless Noise-Cancelling Headphones"
        ]
    },
    "x005": {
        "n_rows": 8,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Bamboo Cutting Board Set",
            "Orthopedic Dog Bed Large",
            "Wireless Charging Pad 15W"
        ]
    },
    "x006": {
        "n_rows": 6,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Fitness Tracker Band",
            "Orthopedic Dog Bed Large",
            "Wireless Charging Pad 15W"
        ]
    },
    "x007": {
        "n_rows": 9,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Cycling Helmet MIPS",
            "Electric Toothbrush Sonic Pro",
            "Fitness Tracker Band",
            "Robot Vacuum Cleaner",
            "Stainless Steel Cookware Set 10pc",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x008": {
        "n_rows": 3,
        "products_with_rules": [
            "Kids Rain Boots"
        ]
    },
    "x009": {
        "n_rows": 4,
        "products_with_rules": [
            "Fitness Tracker Band",
            "Kids Rain Boots",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x010": {
        "n_rows": 9,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Kids Rain Boots",
            "Trekking Poles Carbon Fibre",
            "Wireless Charging Pad 15W"
        ]
    },
    "x011": {
        "n_rows": 11,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Cycling Helmet MIPS",
            "Espresso Machine Semi-Auto",
            "Kids Rain Boots",
            "Orthopedic Dog Bed Large",
            "Smart Home Hub v3",
            "Stainless Steel Cookware Set 10pc",
            "Trekking Poles Carbon Fibre",
            "True Wireless Earbuds"
        ]
    },
    "x012": {
        "n_rows": 11,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Electric Toothbrush Sonic Pro",
            "Espresso Machine Semi-Auto",
            "Orthopedic Dog Bed Large",
            "Resistance Bands Set 5pc",
            "Smart Air Purifier",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x013": {
        "n_rows": 7,
        "products_with_rules": [
            "Orthopedic Dog Bed Large",
            "Wireless Charging Pad 15W"
        ]
    },
    "x014": {
        "n_rows": 3,
        "products_with_rules": [
            "Wireless Noise-Cancelling Headphones"
        ]
    },
    "x015": {
        "n_rows": 3,
        "products_with_rules": []
    },
    "x016": {
        "n_rows": 14,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Resistance Bands Set 5pc",
            "Robot Vacuum Cleaner",
            "Smart Air Purifier",
            "Smart Home Hub v3",
            "Stainless Steel Cookware Set 10pc"
        ]
    },
    "x017": {
        "n_rows": 3,
        "products_with_rules": [
            "Smart Air Purifier",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x018": {
        "n_rows": 9,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Cycling Helmet MIPS",
            "Fitness Tracker Band",
            "Kids Rain Boots",
            "Robot Vacuum Cleaner",
            "Stainless Steel Cookware Set 10pc"
        ]
    }
}

# Same, after graphrag/add_curated_kind_edges.py (5 PART_OF edges).
EXPECTED_CURATED = {
    "x001": {
        "n_rows": 8,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Electric Toothbrush Sonic Pro",
            "Natural Shampoo Bar (2-pack)",
            "Orthopedic Dog Bed Large",
            "Trekking Poles Carbon Fibre"
        ]
    },
    "x002": {
        "n_rows": 11,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Espresso Machine Semi-Auto",
            "Men Merino Wool Sweater",
            "Natural Shampoo Bar (2-pack)",
            "Resistance Bands Set 5pc",
            "Retinol Night Cream 50ml",
            "Robot Vacuum Cleaner",
            "Smart Air Purifier",
            "Smart Home Hub v3"
        ]
    },
    "x003": {
        "n_rows": 5,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Robot Vacuum Cleaner",
            "True Wireless Earbuds",
            "Unisex Organic Cotton Tee"
        ]
    },
    "x004": {
        "n_rows": 4,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Bamboo Cutting Board Set",
            "Weighted Blanket 15lb",
            "Wireless Noise-Cancelling Headphones"
        ]
    },
    "x005": {
        "n_rows": 8,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Bamboo Cutting Board Set",
            "Orthopedic Dog Bed Large",
            "Wireless Charging Pad 15W",
            "Women Running Jacket"
        ]
    },
    "x006": {
        "n_rows": 6,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Fitness Tracker Band",
            "Men Merino Wool Sweater",
            "Natural Shampoo Bar (2-pack)",
            "Orthopedic Dog Bed Large",
            "Wireless Charging Pad 15W"
        ]
    },
    "x007": {
        "n_rows": 9,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Cycling Helmet MIPS",
            "Electric Toothbrush Sonic Pro",
            "Fitness Tracker Band",
            "Robot Vacuum Cleaner",
            "Stainless Steel Cookware Set 10pc",
            "Women Running Jacket",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x008": {
        "n_rows": 3,
        "products_with_rules": [
            "Kids Rain Boots",
            "Weighted Blanket 15lb"
        ]
    },
    "x009": {
        "n_rows": 4,
        "products_with_rules": [
            "Fitness Tracker Band",
            "Kids Rain Boots",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x010": {
        "n_rows": 9,
        "products_with_rules": [
            "Electric Toothbrush Sonic Pro",
            "Kids Rain Boots",
            "Natural Shampoo Bar (2-pack)",
            "Trekking Poles Carbon Fibre",
            "Unisex Organic Cotton Tee",
            "Wireless Charging Pad 15W",
            "Women High-Rise Yoga Pants"
        ]
    },
    "x011": {
        "n_rows": 11,
        "products_with_rules": [
            "4K USB-C Monitor 27\"",
            "Cycling Helmet MIPS",
            "Espresso Machine Semi-Auto",
            "Kids Rain Boots",
            "Orthopedic Dog Bed Large",
            "Retinol Night Cream 50ml",
            "Smart Home Hub v3",
            "Stainless Steel Cookware Set 10pc",
            "Trekking Poles Carbon Fibre",
            "True Wireless Earbuds"
        ]
    },
    "x012": {
        "n_rows": 11,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Electric Toothbrush Sonic Pro",
            "Espresso Machine Semi-Auto",
            "Orthopedic Dog Bed Large",
            "Resistance Bands Set 5pc",
            "Smart Air Purifier",
            "Unisex Organic Cotton Tee",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x013": {
        "n_rows": 7,
        "products_with_rules": [
            "Men Slim-Fit Chinos",
            "Orthopedic Dog Bed Large",
            "Unisex Organic Cotton Tee",
            "Wireless Charging Pad 15W"
        ]
    },
    "x014": {
        "n_rows": 3,
        "products_with_rules": [
            "Wireless Noise-Cancelling Headphones"
        ]
    },
    "x015": {
        "n_rows": 3,
        "products_with_rules": [
            "Men Merino Wool Sweater",
            "Natural Shampoo Bar (2-pack)"
        ]
    },
    "x016": {
        "n_rows": 14,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Men Slim-Fit Chinos",
            "Resistance Bands Set 5pc",
            "Robot Vacuum Cleaner",
            "Smart Air Purifier",
            "Smart Home Hub v3",
            "Stainless Steel Cookware Set 10pc",
            "Unisex Organic Cotton Tee",
            "Vitamin C Serum 30ml",
            "Women Running Jacket"
        ]
    },
    "x017": {
        "n_rows": 3,
        "products_with_rules": [
            "Smart Air Purifier",
            "Women Running Jacket",
            "Yoga Mat Premium 6mm"
        ]
    },
    "x018": {
        "n_rows": 9,
        "products_with_rules": [
            "Automatic Cat Feeder Wi-Fi",
            "Cycling Helmet MIPS",
            "Fitness Tracker Band",
            "Kids Rain Boots",
            "Robot Vacuum Cleaner",
            "Stainless Steel Cookware Set 10pc",
            "Vitamin C Serum 30ml",
            "Weighted Blanket 15lb"
        ]
    }
}


def has_rule(obj, rule):
    blob = json.dumps(obj, ensure_ascii=False).lower()
    return any(k in blob for k in RULE_KEYS[rule])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", help="print the raw rows for one question id")
    args = ap.parse_args()

    import graph_search

    curated = graph_search._run(
        "MATCH (:Product)-[r:PART_OF {method:'curated'}]->(:Product) "
        "RETURN count(r) AS n", {})[0]["n"]
    EXPECTED = EXPECTED_CURATED if curated else EXPECTED_BASE
    print(f"curated kind edges in graph: {curated} -> comparing with "
          f"{'EXPECTED_CURATED' if curated else 'EXPECTED_BASE'}\n")

    with open(os.path.join(BENCH, "gold", "questions_master.jsonl"),
              encoding="utf-8") as f:
        qs = [json.loads(l) for l in f if '"cross_source"' in l]

    tally = collections.Counter()
    mismatches = 0
    biggest = 0
    for q in qs:
        note = q["note"]
        rule = note.split(";")[0].split("=")[1]
        distractors = eval(note.split("distractors=")[1].split("]")[0] + "]")
        gold = [e["en"] for e in q["gold_entities"]]

        res = graph_search.search("my_product_requirements", q["customer_id"])
        if res.get("error"):
            print(f"{q['id']}: ERROR {res['error']}")
            tally["ERROR"] += 1
            continue
        rows = res["rows"]
        biggest = max(biggest, len(json.dumps(res, ensure_ascii=False)))
        if args.show == q["id"]:
            print(json.dumps(res, ensure_ascii=False, indent=1))

        exp = EXPECTED.get(q["id"])
        got = {"n_rows": len(rows),
               "products_with_rules": sorted(r["product"] for r in rows
                                             if r["rules"])}
        same = exp == got
        mismatches += not same

        row = {r["product"]: r for r in rows}
        g_hit = all(g in row and has_rule(row[g]["rules"], rule) for g in gold)
        strong = [d for d in distractors if d in row and has_rule(
            [x for x in row[d]["rules"] if x["level"] == "matched"], rule)]
        weak = [d for d in distractors
                if d in row and d not in strong and has_rule(row[d]["rules"], rule)]
        status = ("MISS" if not g_hit else "FALSE+" if strong
                  else "WEAK+" if weak else "OK")
        tally[status] += 1
        print(f"{q['id']} {rule:<5} {status:<6} gold_hit={g_hit} "
              f"strong_fp={strong} weak_fp={weak} "
              f"{'matches offline' if same else 'DIFFERS from offline'}")
        if not same:
            print(f"     expected {exp}\n     got      {got}")

    print(f"\nsummary: {dict(tally)}")
    print("offline expectation: " + ("OK 11, WEAK+ 3, MISS 4" if curated
                                     else "OK 8, WEAK+ 2, MISS 8")
          + ("  (remaining MISS = CPC and piracy: data the graph does not hold)"
             if curated else "  (MISS = data gaps: no path from product to rule)"))
    print(f"rows identical to offline simulation: {len(qs) - mismatches}/{len(qs)}")
    print(f"largest result: {biggest} chars")
    return 1 if tally["ERROR"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
