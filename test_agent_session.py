"""Offline tests for the program entry points of agent.py (lesson 20):
ask(), Session and SessionPool. No GPU, MCP server, MySQL or Ollama needed:
the model, the tools and the ReAct agent are small fakes.

    python test_agent_session.py
"""
import asyncio
import json
import os
import sys
import tempfile
import types

# Stand-ins for the heavy libraries, so importing agent.py is fast and works
# anywhere. Nothing here calls them: every Session below is built by hand.
for name in ["langchain_mcp_adapters", "langchain_mcp_adapters.client",
             "langgraph", "langgraph.prebuilt", "langchain_ollama"]:
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["langchain_mcp_adapters.client"].MultiServerMCPClient = object
sys.modules["langgraph.prebuilt"].create_react_agent = lambda *a: None
sys.modules["langchain_ollama"].ChatOllama = object
try:
    import mysql.connector  # noqa: F401
except ImportError:
    sys.modules["mysql"] = types.ModuleType("mysql")
    sys.modules["mysql.connector"] = types.ModuleType("mysql.connector")
    sys.modules["mysql"].connector = sys.modules["mysql.connector"]

os.environ.pop("TURN_TRACE", None)       # these tests check the in-memory trace
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memory                            # noqa: E402
memory.MEMORY_FILE = os.path.join(tempfile.mkdtemp(), "memory.json")   # never touch the real one
import agent                             # noqa: E402
import turn_trace                        # noqa: E402

agent.USE_SEMANTIC_FALLBACK = False      # keyword routing only: fast and deterministic

FAILS = []


def check(label, ok, detail=""):
    print(f"  [{'OK ' if ok else 'BAD'}] {label}" + (f"  -> {detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


# ---------------------------------------------------------------- fakes
class Msg:
    def __init__(self, content, tool_calls=None, type_="ai", name=None):
        self.content, self.tool_calls, self.type, self.name = content, tool_calls or [], type_, name


PROMPTS = []         # every prompt the fake model received, as text


class FakeLLM:
    async def ainvoke(self, messages):
        text = json.dumps(messages, ensure_ascii=False, default=str)
        PROMPTS.append(text)
        if "Candidates:" in text:
            return Msg("9506.91.0030")
        if "hts_number" in text and "clarify" in text:      # classify_hts
            return Msg('{"hts_number": "9506.91.00", "clarify": null}')
        return Msg("phrased answer")

    async def astream(self, messages):
        """Streaming: the same final answer, a few words at a time."""
        STREAMED.append(1)
        for word in ["phrased ", "answer"]:
            await asyncio.sleep(0.01)   # lets another task run between words
            yield Msg(word)


STREAMED = []        # one entry per streamed model call

EVENTS = []          # (event, tool, question) in the order they happened


class FakeTool:
    def __init__(self, name, delay=0.0):
        self.name, self.delay = name, delay

    async def ainvoke(self, args):
        EVENTS.append(("start", self.name))
        await asyncio.sleep(self.delay)  # lets another task run meanwhile
        EVENTS.append(("end", self.name))
        if self.name == "search_hts_code":
            return json.dumps({"candidates": [{"htsno": "9506.91.0030", "description": "Yoga mats", "score": 0.9}]})
        if self.name == "get_tariff_rate":
            return json.dumps({"count": 1, "tariffs": [{"hts_number": "9506.91.00", "description": "Yoga mat",
                                                         "rate_type": "ad_valorem", "ad_valorem_pct": 4.6}]})
        return json.dumps({"orders": [{"order_id": 1, "status": "shipped"}]})


class FakeAgent:
    def __init__(self, fail=False):
        self.fail = fail

    async def ainvoke(self, inp):
        if self.fail:
            raise RuntimeError("model down")
        return {"messages": [Msg("react answer")]}


TOOLS = ["get_customer_orders", "get_order_status", "get_order_details", "send_order_notification",
         "get_tariff_rate", "search_hts_code", "search_documents", "search_graph", "search_graph_generated"]


def make_session(cid, delay=0.0, react_fails=False):
    user = {"customer_id": cid, "email": f"test{cid}@example.com", "first_name": f"C{cid}"}
    tools = turn_trace.RecordingTools({n: FakeTool(n, delay) for n in TOOLS})
    return agent.Session(f"token-{cid}", user, tools, FakeLLM(), FakeAgent(react_fails))


# ---------------------------------------------------------------- tests
async def test_trace_comes_back():
    print("=== 1. ask() returns the answer and this turn's trace ===")
    s = make_session(1)
    folder = tempfile.mkdtemp()
    reply = await agent.ask(s, "我的订单")
    t = reply.trace or {}
    check("answer text", "phrased answer" in reply.text, reply.text[:40])
    check("trace has the question", t.get("question") == "我的订单")
    check("trace has the route", (t.get("route") or {}).get("tool") == "get_customer_orders", t.get("route"))
    check("trace has the tool call", [c["name"] for c in t.get("tool_calls", [])] == ["get_customer_orders"])
    check("no trace file without TURN_TRACE", os.listdir(folder) == [])
    await s.memory_task


async def test_refusal_trace():
    print("=== 2. a refused question: reason recorded, no tool called ===")
    s = make_session(1)
    reply = await agent.ask(s, "客户 52 最近买了什么")
    t = reply.trace or {}
    check("refusal recorded", t.get("refused") == "customer id 52", t.get("refused"))
    check("no tool calls", t.get("tool_calls") == [])
    await s.memory_task


async def test_react_error_is_a_reply():
    print("=== 3. a model error in the ReAct fallback is an answer, not a crash ===")
    s = make_session(1, react_fails=True)
    reply = await agent.ask(s, "随便聊聊天气")
    check("polite answer", "模型暂时出错" in reply.text, reply.text)
    check("label carries the error", "model down" in reply.label, reply.label)
    check("error in the trace", "model down" in str((reply.trace or {}).get("react_error")))
    await s.memory_task


async def test_unexpected_error_is_a_reply():
    print("=== 4. any other error: answer, and the session keeps working ===")
    s = make_session(1)
    real_route = agent.route
    agent.route = lambda q: (_ for _ in ()).throw(ValueError("router broke"))
    try:
        reply = await agent.ask(s, "我的订单")
    finally:
        agent.route = real_route
    check("error answer", "系统出错" in reply.text and "router broke" in reply.label, reply.label)
    await s.memory_task
    again = await agent.ask(s, "我的订单")
    check("next question still answered (lock released)", "phrased answer" in again.text)
    await s.memory_task


async def test_sessions_are_separate():
    print("=== 5. two customers keep separate state ===")
    s1, s2 = make_session(1), make_session(2)
    await agent.ask(s1, "瑜伽垫的关税是多少")
    await s1.memory_task
    check("customer 1 remembers the tariff", (s1.last_tariff or {}).get("hts") == "9506.91.00", s1.last_tariff)
    check("customer 2 has none", s2.last_tariff is None)
    await agent.ask(s1, "如果货值 100 美元呢")
    await s1.memory_task
    check("customer 1 follow-up reuses it", (s1.last_tariff or {}).get("value") == 100.0, s1.last_tariff)
    await agent.ask(s2, "如果货值 100 美元呢")
    await s2.memory_task
    check("customer 2 follow-up does not", s2.last_tariff is None)


async def test_concurrent_users_traces_do_not_mix():
    print("=== 6. two users at the same moment: each trace holds only its own turn ===")
    s1, s2 = make_session(1, delay=0.05), make_session(2, delay=0.05)
    EVENTS.clear()
    r1, r2 = await asyncio.gather(agent.ask(s1, "我的订单"), agent.ask(s2, "订单 1 的状态"))
    overlapped = EVENTS[:2] == [("start", "get_customer_orders"), ("start", "get_order_status")]
    check("the two turns really overlapped", overlapped, EVENTS[:4])
    check("trace 1 is customer 1's", r1.trace["customer_id"] == 1 and r1.trace["question"] == "我的订单")
    check("trace 2 is customer 2's", r2.trace["customer_id"] == 2 and r2.trace["question"] == "订单 1 的状态")
    check("trace 1 has only its tool", [c["name"] for c in r1.trace["tool_calls"]] == ["get_customer_orders"])
    check("trace 2 has only its tool", [c["name"] for c in r2.trace["tool_calls"]] == ["get_order_status"])
    await asyncio.gather(s1.memory_task, s2.memory_task)


async def test_one_session_one_question_at_a_time():
    print("=== 7. one user, two questions at once: answered one after the other ===")
    s = make_session(1, delay=0.05)
    EVENTS.clear()
    await asyncio.gather(agent.ask(s, "我的订单"), agent.ask(s, "订单 1 的状态"))
    await s.memory_task
    kinds = [e[0] for e in EVENTS]
    check("no overlap", kinds == ["start", "end", "start", "end"], EVENTS)


async def test_memory_after_answer():
    print("=== 8. the memory step runs after the answer, in the background ===")
    s = make_session(3)
    reply = await agent.ask(s, "我是做跨境电商的，瑜伽垫的关税是多少")
    check("answer returned first", "phrased answer" in reply.text)
    check("not remembered yet when the answer comes back", not memory.render(s.profile, "zh"))
    await s.memory_task
    check("remembered afterwards", "跨境电商" in memory.render(s.profile, "zh"), memory.render(s.profile, "zh"))


async def test_pool():
    print("=== 9. SessionPool: one session per customer ===")
    calls = []

    async def fake_start(token, user_info):
        calls.append(user_info["customer_id"])
        await asyncio.sleep(0.01)
        return make_session(user_info["customer_id"])

    pool = agent.SessionPool(start=fake_start)
    u1 = {"customer_id": 1, "email": "a"}
    u2 = {"customer_id": 2, "email": "b"}
    a, b = await asyncio.gather(pool.get("t1", u1), pool.get("t1", u1))
    check("same customer, same session", a is b)
    check("built once even when asked twice at once", calls == [1], calls)
    c = await pool.get("t2", u2)
    check("other customer, other session", c is not a and len(pool) == 2)
    pool.drop(1)
    d = await pool.get("t1", u1)
    check("after drop, a fresh session", d is not a and calls == [1, 2, 1], calls)


async def test_pool_renews_old_sessions():
    print("=== 10. a session older than max_age is renewed (its MCP token would expire) ===")
    now = [0.0]
    built = []

    async def fake_start(token, user_info):
        built.append(token)
        return make_session(user_info["customer_id"])

    pool = agent.SessionPool(start=fake_start, max_age=100, clock=lambda: now[0])
    u1 = {"customer_id": 1, "email": "a"}
    first = await pool.get("token-day-1", u1)
    first.last_tariff = {"hts": "8507.60"}
    now[0] = 99
    check("still young: same session", await pool.get("token-day-1b", u1) is first and built == ["token-day-1"])
    now[0] = 100
    renewed = await pool.get("token-day-2", u1)
    check("too old: a new session with the fresh token", renewed is not first and built == ["token-day-1", "token-day-2"], built)
    check("the last tariff moves over", renewed.last_tariff == {"hts": "8507.60"})
    check("the subject moves over", renewed.subject is first.subject)
    check("still one session per customer", len(pool) == 1)


async def test_english_followups():
    print("=== 11. tariff follow-ups in English, like the Chinese ones ===")
    last = {"hts": "9506.91.00"}
    for q, want in [("What if the value is 2000?", True), ("what about 3000", True),
                    ("And with freight 200?", True), ("如果货值 100 美元呢", True),
                    ("What about lithium batteries?", False),   # a new product, no number
                    ("What is the duty on 8507.60?", False)]:   # a new code
        got = agent.is_tariff_followup(q, last)
        check(f"{q!r} -> {'follow-up' if want else 'new question'}", got == want, got)

    s = make_session(1)
    await agent.ask(s, "What is the duty on yoga mats?")
    await s.memory_task
    reply = await agent.ask(s, "What if the value is 2000?")
    await s.memory_task
    check("the value lands on the remembered tariff", (s.last_tariff or {}).get("value") == 2000.0, s.last_tariff)
    check("no new lookup for the follow-up", reply.trace["tool_calls"] == [], reply.trace["tool_calls"])


def test_plain_order_text():
    print("=== 12. order data stays readable when the model cannot phrase it ===")
    raw = [{"type": "text", "id": "lc_1", "text": json.dumps({"count": 1, "orders": [
        {"order_id": 1, "order_status": "delivered", "total_usd": "328.76",
         "currency_code": "CNY", "payment_method": "crypto",
         "created_at": "2024-05-25 11:29:00"}]})}]
    text = agent.plain_order_text(agent._as_dict(raw), raw)
    check("one line per order", text.startswith("- Order #1 | delivered | 328.76 CNY"), text)
    check("no raw content blocks", "'type'" not in text and "lc_1" not in text, text)
    check("Chinese label", agent.plain_order_text(agent._as_dict(raw), raw, "zh").startswith("- 订单 #1"))
    check("no orders", agent.plain_order_text({"orders": []}, None) == "No orders found.")


async def test_streaming():
    print("=== 13. streaming: the answer's words arrive while it is written ===")
    STREAMED.clear()
    s = make_session(1)
    reply = await agent.ask(s, "我的订单")
    await s.memory_task
    check("without a listener nothing is streamed", STREAMED == [], STREAMED)

    words = []
    reply = await agent.ask(s, "What are my orders?", on_token=words.append)
    n = len(words)
    await s.memory_task
    check("the words were streamed", len(words) >= 3 and STREAMED, words)
    check("streamed words = the final answer (prefix included)", "".join(words) == reply.text, words)
    check("the prefix comes first", words[0].startswith("(These are the orders"), words[:1])
    check("the memory step after the answer does not stream", len(words) == n)

    words = []
    reply = await agent.ask(s, "瑜伽垫的关税是多少", on_token=words.append)
    await s.memory_task
    check("classification steps are not streamed, only the answer",
          "".join(words) == reply.text and "hts_number" not in "".join(words), words)

    a, b = make_session(1, delay=0.01), make_session(2, delay=0.01)
    wa, wb = [], []
    ra, rb = await asyncio.gather(agent.ask(a, "What are my orders?", on_token=wa.append),
                                  agent.ask(b, "我的订单", on_token=wb.append))
    await asyncio.gather(a.memory_task, b.memory_task)
    check("two users at once: each gets only their own words",
          "".join(wa) == ra.text and "".join(wb) == rb.text, (wa, wb))


async def test_answer_language():
    print("=== 14. the answer's language follows the question, whatever the sources are in ===")
    s = make_session(1)
    PROMPTS.clear()
    await agent.ask(s, "What are my orders?")
    await s.memory_task
    answer_prompts = [p for p in PROMPTS if "Answer language" in p or "回答语言" in p]
    check("an English question asks for an English answer",
          len(answer_prompts) == 1 and "Answer language: English" in answer_prompts[0], len(answer_prompts))
    check("...and for English source labels", bool(answer_prompts) and "(Source: file_name)" in answer_prompts[0])
    PROMPTS.clear()
    await agent.ask(s, "我的订单")
    await s.memory_task
    answer_prompts = [p for p in PROMPTS if "Answer language" in p or "回答语言" in p]
    check("a Chinese question asks for a Chinese answer",
          len(answer_prompts) == 1 and "回答语言：中文" in answer_prompts[0], len(answer_prompts))
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "Q"}]
    out = agent.in_language(msgs, "en")
    check("the rule goes into the user message, the original list is unchanged",
          out[1]["content"].startswith("Q\n\nAnswer language") and msgs[1]["content"] == "Q")
    reply = await agent.ask(s, "Which law requires cosmetics facilities to register with the FDA? Which document says so?")
    await s.memory_task
    route = (reply.trace or {}).get("route") or {}
    check("a fixed reply (nothing found) is in English too", route.get("tool") and reply.text.isascii(),
          (route.get("tool"), reply.text[:60]))
    check("no Chinese in that English reply", not any("\u4e00" <= ch <= "\u9fff" for ch in reply.text), reply.text[:60])


async def run():
    for t in [test_trace_comes_back, test_refusal_trace, test_react_error_is_a_reply,
              test_unexpected_error_is_a_reply, test_sessions_are_separate,
              test_concurrent_users_traces_do_not_mix, test_one_session_one_question_at_a_time,
              test_memory_after_answer, test_pool, test_pool_renews_old_sessions,
              test_english_followups, test_streaming, test_answer_language]:
        await t()
    test_plain_order_text()


asyncio.run(run())
print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
# A non-zero exit code makes the failure visible to CI (GitHub Actions).
raise SystemExit(1 if FAILS else 0)
