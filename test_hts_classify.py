"""Offline tests for grounded HTS classification (classify_product in agent.py,
list_hts_subheadings in mcp_server.py). No model, MCP server or internet needed.

    python test_hts_classify.py
"""
import asyncio
import json
import os
import sys
import tempfile
import types

for name in ["langchain_mcp_adapters", "langchain_mcp_adapters.client",
             "langgraph", "langgraph.prebuilt", "langchain_ollama"]:
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["langchain_mcp_adapters.client"].MultiServerMCPClient = object
sys.modules["langgraph.prebuilt"].create_react_agent = lambda *a: None
sys.modules["langchain_ollama"].ChatOllama = object

os.environ.pop("TURN_TRACE", None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memory                            # noqa: E402
memory.MEMORY_FILE = os.path.join(tempfile.mkdtemp(), "memory.json")
import agent                             # noqa: E402
import mcp_server                        # noqa: E402
import turn_trace                        # noqa: E402

agent.USE_SEMANTIC_FALLBACK = False
FAILS = []


def check(label, ok, detail=""):
    print(f"  [{'OK ' if ok else 'BAD'}] {label}" + (f"  -> {detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


# ------------------------------------------------ 1. the USITC line parser
def line(htsno, indent, description, general=""):
    return {"htsno": htsno, "indent": str(indent), "description": description, "general": general}


# Real lines from heading 8507 (USITC exportList, Dec 2026), shortened.
HEADING_8507 = [
    line("8507", 0, "Electric storage batteries, including separators therefor; parts thereof:"),
    line("8507.10.00", 1, "Lead-acid storage batteries, of a kind used for starting piston engines", "3.5%"),
    line("", 2, "12 V batteries:"),
    line("8507.10.00.30", 3, "Not exceeding 6 kg in weight"),
    line("8507.60.00", 1, "Lithium-ion batteries", "3.4%"),
    line("8507.60.00.10", 2, "Of a kind used for electrically powered vehicles"),
    line("8507.90", 1, "Parts:"),
    line("8507.90.40.00", 2, "Of lead-acid storage batteries", "3.5%"),
    line("8508", 0, "Vacuum cleaners; parts thereof:"),
]

# Shaped like heading 9401: the subheading says only "Other"; its meaning is in a parent line.
HEADING_9401 = [
    line("9401", 0, "Seats (other than those of heading 9402):"),
    line("", 1, "Other seats, with wooden frames:"),
    line("9401.61", 2, "Upholstered"),
    line("9401.61.40", 3, "Of teak", "Free"),
    line("9401.69", 2, "Other"),
    line("9401.69.80", 3, "Other", "Free"),
    line("", 1, "Other seats, with metal frames:"),
    line("9401.71.00", 2, "Upholstered", "Free"),
]


def test_parser():
    print("=== 1. USITC lines -> one entry per 6-digit subheading ===")
    subs = mcp_server.hts_subheadings(HEADING_8507, "8507")
    check("one entry per subheading, next heading dropped", [s["hts"] for s in subs] == ["8507.10", "8507.60", "8507.90"],
          [s["hts"] for s in subs])
    check("description and rate kept", subs[1] == {"hts": "8507.60", "description": "Lithium-ion batteries", "general_rate": "3.4%"})
    check("rate found on a deeper line", subs[2]["general_rate"] == "3.5%", subs[2])

    subs = mcp_server.hts_subheadings(HEADING_9401, "9401")
    by_code = {s["hts"]: s["description"] for s in subs}
    check("'Other' carries its parent's meaning", by_code["9401.69"] == "Other seats, with wooden frames > Other", by_code["9401.69"])
    check("a parent does not leak into the next group", by_code["9401.71"] == "Other seats, with metal frames > Upholstered", by_code["9401.71"])
    check("a bad heading is refused without a request", "error" in mcp_server.tool_list_hts_subheadings("95"))


# ------------------------------------------------ the local snapshot
def use_snapshot(items, downloaded="2026-12-27"):
    """Point mcp_server at a small snapshot file and turn its network off."""
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "hts_snapshot.json")
    if items is not None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"downloaded": downloaded, "items": items}, f)
    mcp_server.HTS_SNAPSHOT_FILE = path
    mcp_server._snapshot = None
    mcp_server._tariff_cache.clear()
    calls = []

    def no_network(url, **kwargs):
        calls.append(kwargs.get("params"))
        raise mcp_server.requests.ConnectionError("network is off in this test")
    mcp_server.requests.get = no_network
    return calls


HEADING_9617 = [  # no 4-digit line of its own: starts at 9617.00, at indent 0
    line("9617.00", 0, "Vacuum flasks and other vacuum vessels, complete; parts thereof", "7.2%"),
    line("9617.00.10.00", 1, "Vacuum flasks", ""),
]


def test_snapshot():
    print("=== 5. the local snapshot answers first, the live API only for what it lacks ===")
    index = mcp_server.build_snapshot_index(HEADING_8507 + HEADING_9401 + HEADING_9617)
    check("grouped by heading, the next heading's line not mixed in", sorted(index) == ["8507", "8508", "9401", "9617"], sorted(index))
    check("a line without a code stays in its heading", any(it["description"].startswith("Other seats, with wooden") for it in index["9401"]))

    calls = use_snapshot(HEADING_8507 + HEADING_9401 + HEADING_9617)
    r = mcp_server.tool_list_hts_subheadings("9617")
    check("a heading with no 4-digit line still lists its subheading",
          r["subheadings"] == [{"hts": "9617.00", "description": "Vacuum flasks and other vacuum vessels, complete; parts thereof", "general_rate": "7.2%"}], r["subheadings"])
    check("and says where the data came from", r["source"] == "USITC HTS snapshot (downloaded 2026-12-27)", r.get("source"))
    t = mcp_server.tool_get_tariff_rate(hts_number="8507.60")
    check("a tariff from the snapshot", t.get("count") == 2 and t["tariffs"][0]["ad_valorem_pct"] == 3.4, t.get("count"))
    check("no request was sent for either", calls == [], calls)

    r = mcp_server.tool_list_hts_subheadings("9501")
    check("a heading the full snapshot lacks does not exist: no request", calls == [] and "does not exist" in r.get("error", ""), r)
    t = mcp_server.tool_get_tariff_rate(hts_number="9501.00")
    check("the same for a tariff lookup", calls == [] and "does not exist" in t.get("error", ""), t)

    calls = use_snapshot(None)  # no snapshot file at all
    t = mcp_server.tool_get_tariff_rate(hts_number="8507.60")
    check("no snapshot file: the live API, as before", calls and "error" in t, t)


# ------------------------------------------------ fakes for the agent
class Msg:
    def __init__(self, content):
        self.content, self.tool_calls, self.type = content, [], "ai"


class FakeLLM:
    """Answers each kind of prompt with what the test asks for, and records the prompts."""

    def __init__(self, propose, pick="3", classify='{"hts_number": "9401.71", "clarify": null}', bad_proposals=0,
                 group="Reason: an exercise article.\nGroup: 2"):
        self.propose, self.pick, self.classify, self.group = propose, pick, classify, group
        self.group_listing = None
        self.bad_proposals = bad_proposals   # this many unreadable proposals come first
        self.prompts = []

    async def ainvoke(self, messages):
        system = messages[0]["content"] if messages and isinstance(messages[0], dict) else ""
        self.prompts.append(system[:40])
        if "candidate 4-digit US HTS headings" in system:
            if self.bad_proposals:
                self.bad_proposals -= 1
                return Msg("Sure! The yoga mat is probably")   # not JSON
            return Msg(json.dumps(self.propose))
        if "Choose the ONE group" in system:
            self.group_listing = messages[1]["content"]
            return Msg(self.group)
        if "Line: <the number>" in system:
            self.pick_listing = messages[1]["content"]
            return Msg(self.pick)
        if '"hts_number"' in system:
            return Msg(self.classify)
        return Msg("phrased answer")


SUBHEADINGS = {
    "9401": {"heading": "9401", "heading_description": "Seats", "count": 1,
             "subheadings": [{"hts": "9401.71", "description": "Other seats, with metal frames > Upholstered", "general_rate": "Free"}]},
    "9506": {"heading": "9506", "heading_description": "Articles and equipment for general physical exercise", "count": 2,
             "subheadings": [{"hts": "9506.11", "description": "Snow-skis", "general_rate": "Free"},
                             {"hts": "9506.91", "description": "Articles and equipment for general physical exercise", "general_rate": "4.6%"}]},
}


class FakeTool:
    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls = name, fail, []

    async def ainvoke(self, args):
        self.calls.append(args)
        if self.fail:
            raise ConnectionError("USITC down")
        if self.name == "list_hts_subheadings":
            return json.dumps(SUBHEADINGS.get(args["heading"], {"heading": args["heading"], "subheadings": [], "count": 0}))
        if self.name == "get_tariff_rate":
            return json.dumps({"count": 1, "tariffs": [{"hts_number": args["hts_number"], "description": "x",
                                                         "rate_type": "ad_valorem", "ad_valorem_pct": 4.6}]})
        return json.dumps({"orders": []})


def tools(with_subheadings=True, fail=False):
    names = ["get_tariff_rate", "get_customer_orders"] + (["list_hts_subheadings"] if with_subheadings else [])
    return {n: FakeTool(n, fail and n == "list_hts_subheadings") for n in names}


YOGA = {"product": "yoga mat", "headings": ["9401", "9506"], "clarify": None}


async def test_classify():
    print("=== 2. classify_product: propose headings, check official lines, pick one ===")
    t = tools()
    llm = FakeLLM(YOGA, pick="3")
    r = await agent.classify_product(llm, t, "瑜伽垫的关税是多少")
    check("line 3 picked -> its code", r == {"hts_number": "9506.91", "clarify": None}, r)
    check("looked up both proposed headings", [c["heading"] for c in t["list_hts_subheadings"].calls] == ["9401", "9506"])
    check("the model chose from official descriptions", "Articles and equipment for general physical exercise" in llm.pick_listing)
    check("the codes are hidden from the model", "9401.71" not in llm.pick_listing and "9506.91" not in llm.pick_listing,
          llm.pick_listing)

    r = await agent.classify_product(FakeLLM(YOGA, pick="3. Articles and equipment"), tools(), "瑜伽垫")
    check("a number with words around it still counts", r["hts_number"] == "9506.91", r)

    r = await agent.classify_product(FakeLLM(YOGA, pick="9"), tools(), "瑜伽垫")
    check("a number outside the group -> the group's first line", r["hts_number"] == "9506.11", r)

    print("--- the pick in two steps: the group first, then a line of it ---")
    llm = FakeLLM(YOGA, pick="Reason: a mat for exercise.\nLine: 3")
    r = await agent.classify_product(llm, tools(), "yoga mat")
    check("'Line: 3' after a reason is read", r["hts_number"] == "9506.91", r)
    for reply in ["**Line:** 3", "Reason: fits line 2 best? no.\nLine 3", "Line #3 (exercise)"]:
        r = await agent.classify_product(FakeLLM(YOGA, pick=reply), tools(), "yoga mat")
        check(f"read: {reply!r}", r["hts_number"] == "9506.91", r)
    check("the group step saw every group's title and lines, no codes",
          "Group 1: Seats" in llm.group_listing and "Group 2: Articles" in llm.group_listing
          and "Snow-skis" in llm.group_listing and "9506" not in llm.group_listing, llm.group_listing)
    check("the line step shows only the chosen group, numbers kept from the full list",
          "Seats" not in llm.pick_listing and "2. Snow-skis" in llm.pick_listing
          and "3. Articles" in llm.pick_listing, llm.pick_listing)
    check("the rules are in the line prompt", any("MOST SPECIFIC" in p for p in [agent.PICK_RULES]))

    llm = FakeLLM(YOGA, pick="Line: 1", group="Group: 1")
    r = await agent.classify_product(llm, tools(), "chair")
    check("group 1 chosen -> its line", r["hts_number"] == "9401.71", r)

    llm = FakeLLM(YOGA, pick="Line: 1", group="no idea")
    r = await agent.classify_product(llm, tools(), "x")
    check("an unusable group reply: every line stays choosable", r["hts_number"] == "9401.71"
          and "Seats" in llm.pick_listing and "Snow-skis" in llm.pick_listing, r)

    one = {"product": "yoga mat", "headings": ["9506"], "clarify": None}
    llm = FakeLLM(one, pick="Line: 2")
    r = await agent.classify_product(llm, tools(), "yoga mat")
    check("one heading: no group question, numbering from 1", r["hts_number"] == "9506.91"
          and llm.group_listing is None and "1. Snow-skis" in llm.pick_listing, (r, llm.pick_listing))

    vague = {"product": None, "headings": [], "clarify": "什么样的电池？"}
    r = await agent.classify_product(FakeLLM(vague), tools(), "电池关税")
    check("a vague product: the model's question is asked", r == {"hts_number": None, "clarify": "什么样的电池？"}, r)

    messy = {"product": "x", "headings": ["9506.91", "9506", "abc", "95"], "clarify": "ignored"}
    p = await agent.propose_headings(FakeLLM(messy), "x")
    check("headings cleaned: 4 digits, no repeats, no question when there are headings",
          p == {"product": "x", "headings": ["9506"], "clarify": None}, p)

    print("=== 3. fallbacks: never worse than before ===")
    llm = FakeLLM(YOGA)
    r = await agent.classify_product(llm, tools(with_subheadings=False), "瑜伽垫")
    check("no subheading tool: the old one-step classification", r["hts_number"] == "9401.71" and len(llm.prompts) == 1, llm.prompts)

    r = await agent.classify_product(FakeLLM(YOGA), tools(fail=True), "瑜伽垫")
    check("USITC down: the old one-step classification", r["hts_number"] == "9401.71", r)

    r = await agent.classify_product(FakeLLM(YOGA, bad_proposals=1), tools(), "瑜伽垫")
    check("one unreadable proposal: asked again, then grounded", r["hts_number"] == "9506.91", r)

    llm = FakeLLM(YOGA, bad_proposals=2)
    r = await agent.classify_product(llm, tools(), "瑜伽垫")
    check("two unreadable proposals: the old one-step classification", r["hts_number"] == "9401.71", r)
    check("...after exactly two tries", sum(p.startswith("You are a US import-tariff assistant. Fo") for p in llm.prompts) == 2,
          llm.prompts)

    print("=== 4. through a whole turn ===")
    user = {"customer_id": 1, "email": "a@x.com", "first_name": "A"}
    t = turn_trace.RecordingTools(tools())
    s = agent.Session("tok", user, t, FakeLLM(YOGA, pick="3"), None)
    reply = await agent.ask(s, "瑜伽垫的关税是多少")
    await s.memory_task
    names = [c["name"] for c in reply.trace["tool_calls"]]
    check("the tariff is looked up for the picked line", s.last_tariff["hts"] == "9506.91", s.last_tariff)
    check("the developer trace shows the check", names == ["list_hts_subheadings", "list_hts_subheadings", "get_tariff_rate"], names)


test_parser()
asyncio.run(test_classify())
test_snapshot()
print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
# A non-zero exit code makes the failure visible to CI (GitHub Actions).
raise SystemExit(1 if FAILS else 0)
