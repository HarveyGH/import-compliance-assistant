#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bench_launch.py -- run agent.py or mcp_server.py unchanged, with the model
swapped underneath them. The program's own files are not edited.

    python benchmark/tools/bench_launch.py agent.py
    python benchmark/tools/bench_launch.py mcp_server.py

BENCH_LLM selects the model:

  live    the real ChatOllama (gemma4-fast), but every prompt/response pair is
          logged to BENCH_DIR/llm_log.jsonl. Experiment 3.
  replay  ChatOllama is replaced by ReplayChat: a prompt whose response file
          exists is answered from it; an unseen prompt is written to
          BENCH_DIR/pending/ and the call returns a placeholder. Experiment 3b:
          Claude Code fills pending/ offline (one shot, no tools), and the
          runner re-runs until nothing is pending. Everything else -- routing,
          templates, guard, prompts -- is the program's own harness.

Both processes import ChatOllama from langchain_ollama, so patching that one
name covers every model call: answer phrasing, HTS classification, the ReAct
fallback (agent.py) and Cypher generation (mcp_server.py).

Two further changes, identical in both modes so experiments 3 and 3b stay
comparable:
  - memory extraction is switched off. Memory is not under test, each
    question runs in a fresh process with an empty profile, and its model
    call would only add noise (and pending prompts) unrelated to the answer.
  - Flask's reloader is switched off, so the patched process is the one that
    serves requests rather than a re-spawned unpatched child.
"""

import os
import re
import sys
import json
import hashlib
import pathlib
import runpy
import datetime

ROOT = pathlib.Path(__file__).resolve().parents[2]          # AI/
MODE = os.environ.get("BENCH_LLM", "live")
BENCH_DIR = pathlib.Path(os.environ.get("BENCH_DIR", ROOT / "benchmark" / "runs" / "scratch"))
PENDING = BENCH_DIR / "pending"
RESPONSES = BENCH_DIR / "responses"
FLAG = BENCH_DIR / "pending_flag"          # set once a question hits an unseen prompt
PLACEHOLDER = "__PENDING__"

sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import langchain_ollama                                     # noqa: E402
from langchain_core.messages import AIMessage                # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402

_RealChatOllama = langchain_ollama.ChatOllama


def _normalise(messages):
    out = []
    for m in messages:
        content = m.content if isinstance(m.content, str) else json.dumps(
            m.content, ensure_ascii=False, sort_keys=True)
        item = {"role": m.type, "content": content}
        # A tool-using turn: what the model asked for, and what came back.
        calls = getattr(m, "tool_calls", None)
        if calls:
            item["tool_calls"] = [{"name": c["name"], "args": c["args"], "id": c.get("id")}
                                  for c in calls]
        if m.type == "tool":
            item["tool_call_id"] = getattr(m, "tool_call_id", None)
        out.append(item)
    return out


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _key(norm):
    """Fingerprint of a prompt. Random ids are masked first: langchain tags
    every tool-result block with a fresh `lc_<uuid>`, so without this the
    same prompt gets a new key on every run and recorded answers never
    match again."""
    blob = json.dumps(norm, ensure_ascii=False, sort_keys=True)
    blob = _UUID.sub("UUID", blob)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _log(entry):
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    entry["ts"] = datetime.datetime.now().isoformat(timespec="seconds")
    entry["process"] = pathlib.Path(sys.argv[1]).name if len(sys.argv) > 1 else "?"
    with (BENCH_DIR / "llm_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


class LoggingChat(_RealChatOllama):
    """Experiment 3: the real local model, with every exchange recorded."""

    def __init__(self, **kw):
        # Streaming would bypass _generate; route everything through it.
        super().__init__(disable_streaming=True, **kw)

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        res = super()._generate(messages, stop=stop, run_manager=run_manager, **kw)
        _log({"prompt": _normalise(messages), "response": res.generations[0].message.content})
        return res

    async def _agenerate(self, messages, stop=None, run_manager=None, **kw):
        res = await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kw)
        _log({"prompt": _normalise(messages), "response": res.generations[0].message.content})
        return res


class ReplayChat(_RealChatOllama):
    """Experiment 3b: answers come from files written by Claude Code."""

    def __init__(self, **kw):
        super().__init__(disable_streaming=True, **kw)

    def _answer(self, messages, tools=None):
        """Return the recorded reply text for this exact prompt, or record it.

        `tools` are the tool schemas the program bound to the model (the
        ReAct fallback binds the MCP tools). They are written into the pending
        file so the offline answerer can call tools exactly as gemma could;
        they are not part of the key because they never vary for a given
        call site."""
        norm = _normalise(messages)
        key = _key(norm)
        resp = RESPONSES / f"{key}.txt"
        if resp.exists():
            text = resp.read_text(encoding="utf-8-sig").strip()
            _log({"key": key, "prompt": norm, "response": text})
            return text
        # Only the FIRST unseen prompt of a question is recorded. Anything
        # after it would be built on the placeholder, i.e. on nothing, and
        # would waste the answering model's effort on a prompt that can
        # never occur in the real run.
        if not FLAG.exists():
            PENDING.mkdir(parents=True, exist_ok=True)
            entry = {"key": key, "messages": norm}
            if tools:
                entry["tools"] = tools
            (PENDING / f"{key}.json").write_text(
                json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
            FLAG.write_text(key, encoding="utf-8")
        return PLACEHOLDER

    def _result(self, text):
        """A tool call becomes a tool-calling message; anything else is text.

        Accepted shapes (answerers phrase this differently, the meaning is
        the same):
            {"tool_calls": [{"name": ..., "args": {...}}]}
            {"tool_calls": [{"name": ..., "arguments": {...}}]}
            {"name": ..., "arguments": {...}}        a single call
            [{"name": ..., "arguments": {...}}, ...]  several calls
        """
        stripped = text.strip()
        if stripped.startswith("```"):
            stripped = stripped.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        calls = None
        if stripped[:1] in "{[" and '"name"' in stripped:
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict) and "tool_calls" in obj:
                    calls = obj["tool_calls"]
                elif isinstance(obj, dict) and "name" in obj:
                    calls = [obj]
                elif isinstance(obj, list) and all(isinstance(c, dict) and "name" in c for c in obj):
                    calls = obj
            except ValueError:
                calls = None
        if calls:
            msg = AIMessage(content="", tool_calls=[
                {"name": c["name"],
                 "args": c.get("args", c.get("arguments", {})) or {},
                 "id": f"call_{i}"}
                for i, c in enumerate(calls)])
            return ChatResult(generations=[ChatGeneration(message=msg)])
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        return self._result(self._answer(messages, kw.get("tools")))

    async def _agenerate(self, messages, stop=None, run_manager=None, **kw):
        return self._result(self._answer(messages, kw.get("tools")))


langchain_ollama.ChatOllama = ReplayChat if MODE == "replay" else LoggingChat

# Memory extraction off (see docstring). Patched on the module object, so the
# agent's own `import memory_extract` sees the same function.
import memory_extract                                         # noqa: E402


async def _no_memory(*a, **kw):
    return []


memory_extract.propose = _no_memory

# Flask reloader off (see docstring).
try:
    import flask                                              # noqa: E402
    _run = flask.Flask.run

    def _run_no_reload(self, *a, **kw):
        kw["use_reloader"] = False
        return _run(self, *a, **kw)

    flask.Flask.run = _run_no_reload
except ImportError:
    pass

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: bench_launch.py agent.py|mcp_server.py")
    script = str(ROOT / sys.argv[1])
    sys.argv = [script] + sys.argv[2:]
    runpy.run_path(script, run_name="__main__")
