#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_memory.py
-------------------------------------------------------------------
Offline check of the memory pipeline. No MySQL, no Ollama, no MCP server.

The LLM extractor is tested against a FAKE llm that replays canned replies,
so the writer, the JSON parsing and the create/update/delete reconciliation
are all verified without loading a model. What this cannot check is whether
the real Gemma produces good proposals -- that needs the on-machine run.

Run: python test_memory.py
"""

import asyncio

import memory
import memory_extract

TEST_CID = 999999          # scratch id, removed at the end
failures = 0


def check(ok: bool, label: str, detail: str = ""):
    global failures
    failures += 0 if ok else 1
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}" + (f"  -> {detail}" if detail else ""))


class FakeLLM:
    """Stands in for ChatOllama: replays queued replies in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        text = self.replies.pop(0) if self.replies else '{"memories":[]}'
        if isinstance(text, Exception):
            raise text
        return type("Resp", (), {"content": text})()


# ---------------------------------------------------------------------------
def test_rules():
    print("=== 1. regex proposer: plain statements, no 'remember' needed ===")
    cases = [
        ("我们公司主要做汽车配件进口", "business",  "汽车配件进口"),
        ("我是做外贸的",              "business",  "外贸"),
        ("我们是一家电子产品公司",     "business",  "电子产品"),
        ("我们主要从中国进口锂电池",   "sourcing",  "中国"),
        ("我们的客户主要是欧洲经销商", "customers", "欧洲经销商"),
        ("记住：我们只走海运",         "other",     "我们只走海运"),
    ]
    for text, slot, value in cases:
        ops = memory.extract_rules(text)
        got = next((o for o in ops if o["slot"] == slot), None)
        check(got is not None and got["text"] == value, text,
              f"{slot}={got['text']!r}" if got else f"no {slot} op: {ops}")

    print("\n=== 2. questions must propose nothing ===")
    for text in ["锂电池关税多少?", "帮我查一下订单 1001", "什么是到岸价?",
                 "把我的订单发到我邮箱", "8507.60 的税率是多少"]:
        ops = memory.extract_rules(text)
        check(not ops, text, f"wrongly proposed {ops}" if ops else "")


def test_writer():
    print("\n=== 3. writer: create / update / delete ===")
    profile = {}

    changes = memory.apply_ops(profile, [
        {"action": "create", "slot": "business", "text": "汽车配件进口"},
        {"action": "create", "slot": "sourcing", "text": "中国"},
    ])
    check(len(changes) == 2 and profile["slots"]["business"] == "汽车配件进口",
          "create two slots", str(changes))

    changes = memory.apply_ops(profile, [
        {"action": "create", "slot": "business", "text": "汽车配件进口"}])
    check(not changes, "re-stating a known fact is not a change", str(changes))

    changes = memory.apply_ops(profile, [
        {"action": "update", "slot": "sourcing", "text": "越南"}])
    check(profile["slots"]["sourcing"] == "越南" and len(changes) == 1,
          "update overwrites, old value not kept", str(changes))

    changes = memory.apply_ops(profile, [
        {"action": "delete", "slot": "sourcing", "text": "越南"}])
    check("sourcing" not in profile["slots"] and len(changes) == 1,
          "delete clears the slot", str(changes))

    print("\n=== 4. writer rejects malformed proposals from an 8B model ===")
    before = memory.render(profile)
    bad = [
        {"action": "create", "slot": "favourite_colour", "text": "蓝色"},
        {"action": "create", "slot": "business", "text": ""},
        {"action": "frobnicate", "slot": "business", "text": "x"},
        {"action": "create", "slot": "business", "text": "x" * 200},
        "not a dict",
        {},
    ]
    changes = memory.apply_ops(profile, bad)
    check(not changes and memory.render(profile) == before,
          "all 6 malformed ops rejected", str(changes))


def test_parsing():
    print("\n=== 5. extractor parsing survives messy model output ===")
    cases = [
        ('{"memories":[]}', 0),
        ('```json\n{"memories":[{"action":"create","slot":"business",'
         '"text":"外贸"}]}\n```', 1),
        ('Sure! Here you go:\n{"memories":[{"action":"create",'
         '"slot":"business","text":"外贸"}]}', 1),
        ('总之没有什么要记的', 0),
        ('', 0),
        ('{"memories": "not a list"}', 0),
    ]
    for raw, expected in cases:
        got = memory_extract._parse(raw)
        check(len(got) == expected, repr(raw[:44]), f"got {got}")


def test_extractor_end_to_end():
    print("\n=== 6. extractor -> writer, with a fake model ===")
    profile = {}

    llm = FakeLLM(['{"memories":[{"action":"create","slot":"business",'
                   '"text":"电子产品出口"}]}'])
    ops = asyncio.run(memory_extract.propose(llm, "我这边主要走电子这块"))
    changes = memory.apply_ops(profile, ops)
    check(profile.get("slots", {}).get("business") == "电子产品出口",
          "paraphrase regex would miss is captured", str(changes))

    # The turn the regex proposer CANNOT handle is the point of this step.
    check(not memory.extract_rules("我这边主要走电子这块"),
          "...and regex alone indeed proposes nothing on it")

    llm = FakeLLM(['{"memories":[]}'])
    ops = asyncio.run(memory_extract.propose(llm, "锂电池关税多少?"))
    check(not memory.apply_ops(profile, ops), "a question stores nothing")

    llm = FakeLLM([RuntimeError("ollama down")])
    ops = asyncio.run(memory_extract.propose(llm, "我们做外贸"))
    check(ops == [], "a model failure degrades to no memory, not a crash")

    llm = FakeLLM(['{"memories":[{"action":"update","slot":"business",'
                   '"text":"医疗器械"}]}'])
    ops = asyncio.run(memory_extract.propose(
        llm, "我们改做医疗器械了", profile_line=memory.render(profile)))
    changes = memory.apply_ops(profile, ops)
    check(profile["slots"]["business"] == "医疗器械", "update lands", str(changes))
    check("电子产品出口" not in memory.render(profile),
          "superseded value is gone, not duplicated", memory.render(profile))


def test_persistence():
    print("\n=== 7. persistence: survives a restart ===")
    memory.clear_profile(TEST_CID)
    profile = memory.load_profile(TEST_CID)
    memory.apply_ops(profile, memory.extract_rules("我们公司主要做汽车配件进口"))
    memory.apply_ops(profile, memory.extract_rules("我们主要从中国进口锂电池"))
    memory.save_profile(TEST_CID, profile)

    reloaded = memory.load_profile(TEST_CID)          # simulates a new session
    check(reloaded.get("slots", {}).get("business") == "汽车配件进口"
          and reloaded.get("slots", {}).get("sourcing") == "中国",
          "reloaded in a fresh session", memory.render(reloaded))
    memory.clear_profile(TEST_CID)
    check(not memory.load_profile(TEST_CID).get("slots"), "clear_profile forgets")


def test_english():
    print("\n=== 9. English parity: same slots, English wording ===")
    # Each pair must land in the SAME slot in both languages. The assistant
    # answers customer questions in both, so memory cannot be Chinese-only.
    pairs = [
        ("我们公司主要做汽车配件进口", "we import auto parts",           "business"),
        ("我们主要从越南进口",         "we mainly source from Vietnam",  "sourcing"),
        ("我们的客户主要是欧洲经销商", "our customers are European distributors",
         "customers"),
        ("我们主要卖锂电池",           "we sell lithium batteries",      "products"),
        ("记住：我们只走海运",         "remember: we only ship by sea",  "other"),
    ]
    for zh, en, slot in pairs:
        zh_slots = [o["slot"] for o in memory.extract_rules(zh)]
        en_slots = [o["slot"] for o in memory.extract_rules(en)]
        check(slot in zh_slots and slot in en_slots,
              f"{slot}: {en}", f"zh={zh_slots} en={en_slots}")

    print("\n  -- English questions still store nothing --")
    for text in ["what is the duty on lithium batteries?",
                 "show me my orders", "how much is HTS 8507.60"]:
        ops = memory.extract_rules(text)
        check(not ops, text, f"wrongly proposed {ops}" if ops else "")

    print("\n  -- 'we sell to X' is a customer fact, not a product --")
    slots = [o["slot"] for o in memory.extract_rules("we sell to Europe")]
    check(slots == ["customers"], "we sell to Europe", str(slots))

    print("\n  -- a 'from X' clause is sourcing, not part of the business --")
    ops = {o["slot"]: o["text"]
           for o in memory.extract_rules("we import auto parts from Vietnam")}
    check(ops.get("business") == "auto parts" and ops.get("sourcing") == "Vietnam",
          "we import auto parts from Vietnam", str(ops))

    print("\n  -- output language follows the turn --")
    profile = {}
    memory.apply_ops(profile, [{"action": "create", "slot": "business",
                                "text": "auto parts import"}])
    en_line = memory.render(profile, "en")
    zh_line = memory.render(profile, "zh")
    check("Business: auto parts import" in en_line, "English render", en_line)
    check("主营业务：auto parts import" in zh_line, "Chinese render", zh_line)
    check(not any("一" <= c <= "鿿" for c in en_line),
          "English render has no CJK at all", en_line)

    changes = memory.apply_ops(profile, [{"action": "update", "slot": "business",
                                          "text": "medical devices"}], "en")
    check(changes and not any("一" <= c <= "鿿" for c in changes[0]),
          "English change message", str(changes))

    print("\n  -- detect_lang --")
    for text, expected in [("锂电池关税多少?", "zh"),
                           ("what is the duty?", "en"),
                           ("我们做 auto parts 进口", "zh"),
                           ("", "en")]:
        check(memory.detect_lang(text) == expected, f"{text!r} -> {expected}")


def test_gate():
    print("\n=== 8. has_question routes statements vs questions ===")
    for text, expected in [("我们主要从中国进口锂电池", False),
                           ("我们公司主要做汽车配件进口", False),
                           ("锂电池关税多少?", True),
                           ("我们做汽车配件进口,帮我查下关税", True)]:
        check(memory.has_question(text) == expected, text)


if __name__ == "__main__":
    test_rules()
    test_writer()
    test_parsing()
    test_extractor_end_to_end()
    test_persistence()
    test_english()
    test_gate()
    print(f"\n{'ALL PASSED' if failures == 0 else str(failures) + ' FAILED'}")
    raise SystemExit(1 if failures else 0)
