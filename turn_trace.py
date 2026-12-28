"""Per-turn trace for offline evaluation (DeepEval and similar tools).

Two ways to turn it on, which can be combined:
  - TURN_TRACE names a file: every turn of agent.py appends one JSON line
    (offline evaluation; how run_exp3.py uses it).
  - start(..., collect=True): the turn is recorded in memory and flush()
    returns it (the web back end shows it to developers).
A turn holds:

  question          what the user typed
  customer_id       the logged-in customer (from the JWT login)
  question_routed   the question after reference rewriting, as routed
  route             route()'s first decision: tool name and arguments
  refused           why other_party() refused the turn, if it did
  tool_calls        every direct tool call: name, args, raw result or error
  react             tool calls and results inside the ReAct fallback

The final answer is not recorded here: run_exp3.py already stores it in
answers.jsonl, and the two files join on the question text.

Design rule: this module never raises into agent.py. Every public function
catches its own errors, prints a one-line warning and lets the turn carry on,
so a broken trace can cost a trace line but never an answer.
Standard library only, so test_routing.py can still import agent.py anywhere.

The turn in progress lives in a ContextVar, not a plain global. Each asyncio
task (in the web back end: each request) sees its own value, so two users
asking at the same moment never record into each other's trace.
"""
import contextvars
import json
import os
import time

# The turn being recorded in the current task, or None when tracing is off.
_turn = contextvars.ContextVar("turn_trace", default=None)


def _path():
    return os.environ.get("TURN_TRACE", "").strip()


def _warn(where, err):
    try:
        print(f"[trace warning] {where}: {err!r}")
    except Exception:
        pass


def start(question, user_info, collect=False):
    """Begin a new turn. Does nothing unless TURN_TRACE is set or collect is True."""
    try:
        if not (_path() or collect):
            _turn.set(None)
            return
        _turn.set({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "question": question,
            "customer_id": (user_info or {}).get("customer_id"),
            "question_routed": None,
            "route": None,
            "refused": None,
            "tool_calls": [],
            "react": None,
        })
    except Exception as e:
        _turn.set(None)
        _warn("start", e)


def note(**fields):
    """Set top-level fields of the current turn (route=..., refused=...)."""
    try:
        turn = _turn.get()
        if turn is not None:
            turn.update(fields)
    except Exception as e:
        _warn("note", e)


def note_react(messages):
    """Record the tool calls and tool results inside a ReAct run."""
    try:
        turn = _turn.get()
        if turn is None:
            return
        steps = []
        for m in messages or []:
            for tc in getattr(m, "tool_calls", None) or []:
                steps.append({"call": tc.get("name"), "args": tc.get("args")})
            if getattr(m, "type", None) == "tool":
                steps.append({"result_of": getattr(m, "name", None),
                              "content": getattr(m, "content", None)})
        turn["react"] = steps
    except Exception as e:
        _warn("note_react", e)


def _record_tool(name, args, result=None, error=None):
    try:
        turn = _turn.get()
        if turn is None:
            return
        entry = {"name": name, "args": args}
        if error is None:
            entry["result"] = result
        else:
            entry["error"] = error
        turn["tool_calls"].append(entry)
    except Exception as e:
        _warn("record_tool", e)


def flush():
    """End the current turn and return it (None if nothing was recorded).
    With TURN_TRACE set, also append it to that file as one JSON line."""
    turn = _turn.get()
    _turn.set(None)
    if turn is None:
        return None
    path = _path()
    if not path:
        return turn
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        line = json.dumps(turn, ensure_ascii=False, default=str)
        with open(path, "a", encoding="utf-8") as f:   # utf-8: Windows defaults to GBK
            f.write(line + "\n")
    except Exception as e:
        _warn("flush", e)
    return turn


class _RecordingTool:
    """Stands in for one MCP tool: forwards ainvoke and records the call."""

    def __init__(self, tool):
        self._tool = tool

    async def ainvoke(self, args, *rest, **kw):
        name = getattr(self._tool, "name", "?")
        try:
            result = await self._tool.ainvoke(args, *rest, **kw)
        except Exception as e:
            _record_tool(name, args, error=repr(e))
            raise                       # the caller's own error handling runs as before
        _record_tool(name, args, result=result)
        return result

    def __getattr__(self, attr):        # anything else goes to the real tool
        return getattr(self._tool, attr)


class RecordingTools:
    """Wraps agent.py's tools_by_name dict. Supports what agent.py uses on it:
    [] lookup (KeyError as before), `in`, iteration, len, keys and get."""

    def __init__(self, tools_by_name):
        self._tools = tools_by_name

    def __getitem__(self, name):
        return _RecordingTool(self._tools[name])

    def __contains__(self, name):
        return name in self._tools

    def __iter__(self):
        return iter(self._tools)

    def __len__(self):
        return len(self._tools)

    def keys(self):
        return self._tools.keys()

    def get(self, name, default=None):
        return self[name] if name in self._tools else default
