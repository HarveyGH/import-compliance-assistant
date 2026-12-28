"""Offline tests for turn_trace.py and its wiring into agent.py.

Needs no GPU, MySQL, Ollama or MCP server: the tools are fakes.
Run:  python test_turn_trace.py
"""
import ast
import asyncio
import json
import os
import tempfile

import turn_trace

FAILS = []


def check(name, ok, detail=""):
    print(f"  [{'OK ' if ok else 'BAD'}] {name}" + (f"  -> {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


class FakeTool:
    def __init__(self, name, result=None, error=None):
        self.name, self.result, self.error = name, result, error
        self.description = f"fake {name}"

    async def ainvoke(self, args):
        if self.error:
            raise self.error
        return self.result


class FakeMsg:
    def __init__(self, type_, tool_calls=None, name=None, content=None):
        self.type, self.tool_calls, self.name, self.content = type_, tool_calls, name, content


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


async def run():
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "sub", "turn_trace.jsonl")
    tools = turn_trace.RecordingTools({
        "search_documents": FakeTool("search_documents", result='{"chunks": ["锂电池需要 UN38.3 测试报告"]}'),
        "get_tariff_rate": FakeTool("get_tariff_rate", error=RuntimeError("db down")),
    })

    print("=== 1. off by default: nothing is written ===")
    os.environ.pop("TURN_TRACE", None)
    turn_trace.start("锂电池要什么证", {"customer_id": 39})
    await tools["search_documents"].ainvoke({"query": "x"})
    turn_trace.flush()
    check("no file when TURN_TRACE is unset", not os.path.exists(path))

    print("=== 2. the wrapper behaves like the dict agent.py used ===")
    check("`in` works", "search_documents" in tools and "nope" not in tools)
    try:
        tools["nope"]
        check("missing tool raises KeyError", False)
    except KeyError:
        check("missing tool raises KeyError", True)
    check("attributes pass through", tools["search_documents"].description == "fake search_documents")
    check("len / iteration", len(tools) == 2 and set(tools) == {"search_documents", "get_tariff_rate"})
    r = await tools["search_documents"].ainvoke({"query": "x"})
    check("result returned unchanged", r == '{"chunks": ["锂电池需要 UN38.3 测试报告"]}')

    print("=== 3. on: one line per turn, utf-8, with tool calls ===")
    os.environ["TURN_TRACE"] = path
    turn_trace.start("锂电池要什么证", {"customer_id": 39})
    turn_trace.note(question_routed="锂电池要什么证", route={"tool": "search_documents", "args": {}})
    await tools["search_documents"].ainvoke({"query": "锂电池"})
    try:
        await tools["get_tariff_rate"].ainvoke({"hts": "8507.60"})
        check("tool error still reaches the caller", False)
    except RuntimeError:
        check("tool error still reaches the caller", True)
    turn_trace.flush()
    lines = read_lines(path)
    check("exactly one line written", len(lines) == 1, f"{len(lines)} lines")
    t = lines[0] if lines else {}
    check("question and customer recorded", t.get("question") == "锂电池要什么证" and t.get("customer_id") == 39)
    check("route recorded", (t.get("route") or {}).get("tool") == "search_documents")
    calls = t.get("tool_calls") or []
    check("both tool calls recorded", [c["name"] for c in calls] == ["search_documents", "get_tariff_rate"])
    check("result kept, Chinese intact", "UN38.3 测试报告" in (calls[0].get("result") if calls else ""))
    check("error recorded", "db down" in (calls[1].get("error", "") if len(calls) > 1 else ""))

    print("=== 4. refusal and ReAct turns ===")
    turn_trace.start("客户 42 买过什么", {"customer_id": 39})
    turn_trace.note(refused="customer id 42")
    turn_trace.flush()
    turn_trace.start("show me my purchases", {"customer_id": 39})
    turn_trace.note_react([
        FakeMsg("human", content="show me my purchases"),
        FakeMsg("ai", tool_calls=[{"name": "get_customer_orders", "args": {}}]),
        FakeMsg("tool", name="get_customer_orders", content='{"orders": []}'),
        FakeMsg("ai", content="You have no orders."),
    ])
    turn_trace.flush()
    lines = read_lines(path)
    check("three lines in total", len(lines) == 3, f"{len(lines)} lines")
    check("refusal reason recorded", len(lines) > 1 and lines[1].get("refused") == "customer id 42")
    react = lines[2].get("react") if len(lines) > 2 else None
    check("ReAct call and result recorded",
          react == [{"call": "get_customer_orders", "args": {}},
                    {"result_of": "get_customer_orders", "content": '{"orders": []}'}], react)

    print("=== 5. a broken trace never breaks the turn ===")
    os.environ["TURN_TRACE"] = tmp            # a folder, not a file: open() will fail
    turn_trace.start("q", {"customer_id": 39})
    try:
        turn_trace.flush()
        check("flush to an unwritable path does not raise", True)
    except Exception as e:
        check("flush to an unwritable path does not raise", False, repr(e))
    turn_trace.flush()                          # nothing pending: must be a no-op
    turn_trace.note(route="x")                  # no turn: must be a no-op
    turn_trace.note_react(None)
    check("calls with no turn in progress are no-ops", True)
    os.environ.pop("TURN_TRACE", None)


def check_wiring():
    print("=== 6. agent.py wiring ===")
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "agent.py"), encoding="utf-8") as f:
        src = f.read()
    try:
        ast.parse(src)
        check("agent.py parses", True)
    except SyntaxError as e:
        check("agent.py parses", False, repr(e))
    for needle in ["import turn_trace",
                   "tools_by_name = turn_trace.RecordingTools(tools_by_name)",
                   "turn_trace.start(q, user_info, collect=turn.collect_trace)",
                   "turn_trace.note(refused=other)",
                   "turn_trace.note(question_routed=q,",
                   "turn_trace.note_react("]:
        check(f"present: {needle}", src.count(needle) == 1, f"{src.count(needle)}x")
    # Two flushes since lesson 20: finish_turn() for the command line, and
    # ask() for programs, which hands the flushed turn back with the answer.
    check("flush() called twice: finish_turn and ask", src.count("turn_trace.flush()") == 2,
          f"{src.count('turn_trace.flush()')}x")
    check("ask() returns the flushed trace", "reply.trace = turn_trace.flush()" in src)
    # Since lesson 19 one turn is answer_turn() + finish_turn(); main() calls
    # finish_turn() in a finally block, so the trace is flushed on every path.
    src = src.replace("\r\n", "\n")
    fin_fn = src.find("async def finish_turn(")
    check("flush() is in finish_turn(), before the memory step",
          fin_fn != -1 and fin_fn < src.find("turn_trace.flush()")
          < src.find("await s.memory_step(turn.question)", fin_fn))
    loop = src.find("            reply = await answer_turn(session, turn)")
    fin = src.find("        finally:", loop)
    check("main() calls finish_turn() in a finally block after answer_turn()",
          loop != -1 and fin != -1
          and src.find("await finish_turn(session, turn)", fin) != -1)
    ans = src.find("async def answer_turn(")
    check("start() comes first in answer_turn(), before any answer",
          ans < src.find("turn_trace.start(q, user_info, collect=turn.collect_trace)")
          < src.find("    if not memory.has_question(q):", ans))


asyncio.run(run())
check_wiring()
print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
# A non-zero exit code makes the failure visible to CI (GitHub Actions).
raise SystemExit(1 if FAILS else 0)
