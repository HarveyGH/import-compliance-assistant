#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_subject_memory.py
-------------------------------------------------------------------
Offline tests for the in-session subject memory that resolves "这个商品".

No model, no Neo4j, no MCP. Reference resolution is deterministic string work
by design, so it is testable with nothing running -- and it should be, because
this code rewrites the user's question before anything else sees it. A wrong
rewrite does not raise; it quietly answers a different question.

THREE THINGS THIS PINS DOWN

  1. The three outcomes are distinct: none / rewrite / ambiguous. Ambiguity is
     a real answer here, not a failure -- see the comment in subject_memory.
  2. It does NOT steal the existing tariff follow-up. "那 2000 呢" must keep
     reaching last_tariff, which knows how to reuse a rate; a bare 那 or 这 is
     not a product reference.
  3. Remembering nothing leaves the previous subject alone, so an unrelated
     turn in between does not wipe the context the user is still using.

Run: python test_subject_memory.py
"""

import subject_memory as SM

FAILS = []


def check(ok, label, detail=""):
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}" + (f"  -> {detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


def mem(*products):
    m = SM.SubjectMemory()
    m.remember(list(products), "test")
    return m


def test_outcomes():
    print("=== 三种结果彼此分明 ===")
    empty = SM.SubjectMemory()
    check(SM.resolve("这个商品的关税是什么？", empty) == ("none", None),
          "没有记忆时不介入")

    one = mem("Kids Rain Boots")
    status, value = SM.resolve("这个商品的关税是什么？", one)
    check((status, value) == ("rewrite", "Kids Rain Boots的关税是什么？"),
          "单个商品 -> 改写", value)

    many = mem("A", "B", "C")
    status, value = SM.resolve("这个商品的关税是什么？", many)
    check(status == "ambiguous" and value == ["A", "B", "C"],
          "多个商品 -> 反问，且原样带出候选", str(value))

    check(SM.resolve("锂电池关税多少", one) == ("none", None),
          "没有指代词时不介入")


def test_referring_phrases():
    print("\n=== 认得出的指代说法 ===")
    one = mem("Smart Home Hub v3")
    for q, want in [
        ("这个商品的关税是什么？", "Smart Home Hub v3的关税是什么？"),
        ("该商品归哪一章", "Smart Home Hub v3归哪一章"),
        ("这款商品要办什么证", "Smart Home Hub v3要办什么证"),
        ("这个产品受什么法规约束", "Smart Home Hub v3受什么法规约束"),
        ("上述商品的编码", "Smart Home Hub v3的编码"),
        ("上面那个商品的关税", "Smart Home Hub v3的关税"),
        ("刚才那个产品归哪一章", "Smart Home Hub v3归哪一章"),
        ("what is the tariff for this product",
         "what is the tariff for Smart Home Hub v3"),
    ]:
        status, value = SM.resolve(q, one)
        check((status, value) == ("rewrite", want), q, value)


def test_possessive():
    print("\n=== 带所有格的指代不能把「的」吃掉 ===")
    one = mem("Kids Rain Boots")
    for q, want in [
        ("它的合规要求是什么", "Kids Rain Boots的合规要求是什么"),
        ("它们的税号呢", "Kids Rain Boots的税号呢"),
        ("这个商品的关税", "Kids Rain Boots的关税"),   # 说法本身已含「的」
    ]:
        status, value = SM.resolve(q, one)
        check((status, value) == ("rewrite", want), q, value)


def test_does_not_steal_tariff_followup():
    print("\n=== 不许抢走关税追问（那条路径要复用税率，不是换商品）===")
    one = mem("Kids Rain Boots")
    # 上面那个/刚才那个 without a product noun after it is a value follow-up.
    # An early version matched the bare prefix and rewrote "上面那个数再算一次"
    # into "<product>数再算一次" -- resolved to the wrong kind of referent.
    for q in ["那 2000 呢", "那如果货值 1000 呢", "换成 3000 呢",
              "还是一样吗", "上面那个数再算一次", "刚才那个税率对吗",
              "前面那个数字", "如果加上运费 200"]:
        status, _ = SM.resolve(q, one)
        check(status == "none", q)


def test_remember_semantics():
    print("\n=== 记录规则 ===")
    m = mem("A", "B")
    m.remember([], "get_customer_orders")
    check(m.products == ["A", "B"], "空结果不清空已有主体", str(m.products))

    m.remember(["C"], "graph")
    check(m.products == ["C"], "有结果则覆盖", str(m.products))

    m.remember(["X", "X", " X ", "Y"], "graph")
    check(m.products == ["X", "Y"], "去重且去空白", str(m.products))

    m.remember([f"P{i}" for i in range(10)], "graph")
    check(len(m.products) == SM.MAX_SUBJECTS,
          f"最多保留 {SM.MAX_SUBJECTS} 个", str(m.products))

    m.clear()
    check(not m and SM.resolve("这个商品呢", m) == ("none", None),
          "clear 之后不再介入")


def test_extraction():
    print("\n=== 从工具返回里提取主体 ===")
    check(SM.from_rows([{"product": "Kids Rain Boots", "chapter": "64"},
                        {"product": "Cycling Helmet MIPS"}])
          == ["Kids Rain Boots", "Cycling Helmet MIPS"],
          "图模板行：取 product 字段")

    check(SM.from_rows([{"chapter": "85", "related_code": "8507.60"}]) == [],
          "没有商品字段时返回空，而不是抓个别的字段充数")

    check(SM.from_order_payload({"items": [{"name": "Portable SSD 1TB"}]})
          == ["Portable SSD 1TB"], "订单明细：取 name")

    check(SM.from_order_payload({"orders": [{"order_id": 657,
                                             "total_usd": "653.04"}]}) == [],
          "订单列表没有明细，不该编出商品名")

    check(SM.from_rows(None) == [] and SM.from_order_payload(None) == [],
          "None 输入不炸")

    check(SM.from_rows(["not a dict", 42]) == [],
          "非 dict 行被跳过")


def main():
    test_outcomes()
    test_referring_phrases()
    test_possessive()
    test_does_not_steal_tariff_followup()
    test_remember_semantics()
    test_extraction()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED:")
        for f in FAILS:
            print("  -", f)
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
