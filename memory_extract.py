#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memory_extract.py
-------------------------------------------------------------------
The EXTRACTOR half of the memory pipeline (the writer lives in memory.py).

After each round it asks Gemma one question: does this contain anything worth
remembering about the user? It answers with operations, not prose:

    {"memories": [{"action": "create|update|delete",
                   "slot": "business|sourcing|customers|products|preference|other",
                   "text": "<short fact in the user's own language>"}]}

An empty list is the expected answer for most turns and is not a failure.

Why this exists alongside the regex proposer in memory.py: regex cannot see
that "我这边主要走电子这块" states a line of business. The cost is one extra
model call per round, which is why:
  - the prompt is small and the output is capped (short JSON, not prose),
  - the current memory is included so the model can propose update/delete
    rather than piling up contradictory duplicates,
  - a GATE can skip turns with no first-person marker at all (see should_run),
  - everything is wrapped in a timeout: memory is a nice-to-have, and must
    never be able to hang the assistant.

Parsing is defensive for the same reason classify_hts() in agent.py is: an 8B
model wraps JSON in code fences, adds commentary, or emits an unknown slot.
Anything unparseable degrades to "no memories", never to an exception.
"""

import re
import json
import asyncio

# Wall-clock ceiling for one extraction. On this hardware a short JSON answer
# takes a few seconds; anything far past that means something is wrong and the
# user should not be kept waiting for it.
TIMEOUT_S = 30.0

# Skip the model call on turns that say nothing about the user.
#
# The original justification for this was wrong, and the correction is worth
# recording. It was first measured at ~7.8s per no-op extraction, which made
# the gate look essential. That number came from a machine whose discrete GPU
# had silently dropped out (Ollama was at 100% CPU with the model paging
# against 2 GB of free RAM). Re-measured on healthy hardware:
#
#     extraction, healthy     0.9 - 1.6s   (avg 1.1s)
#     extraction, degraded    7.8 - 11s
#
# So the gate saves ~0.36s per turn, not ~8s. It is kept anyway because an
# A/B showed it costs NOTHING in recall: every turn it skips was one the
# extractor found nothing in. Free, but no longer load-bearing -- if it ever
# starts blocking a phrasing that matters, drop it without hesitation.
USE_GATE = True

FIRST_PERSON_RE = re.compile(r"我|咱|俺|\b(?:we|our|i|my|us)\b", re.IGNORECASE)

# "帮我查一下订单 1001" contains 我, but only inside a request for help -- the
# user is not talking about themselves. Stripped before the gate looks for a
# first-person marker, otherwise every 帮我... turn pays for an extraction.
REQUEST_RE = re.compile(r"帮我|给我|替我|让我|帮忙|麻烦你|"
                        r"\b(?:help me|for me|show me|tell me|get me)\b",
                        re.IGNORECASE)

SYSTEM = """You maintain a long-term memory about ONE user of an import and \
e-commerce assistant. Given the latest round, decide whether it contains \
anything about the USER or their BUSINESS that will still be true next week.

STORE only durable facts the user states about themselves or their company.
DO NOT store: questions, products they merely asked about, tariff rates, HTS \
codes, order ids, one-time requests, or anything the assistant said.

Slots (each holds ONE value):
  business   - what the user's company does
  sourcing   - where they buy or import from
  customers  - who they sell to
  products   - what they sell or make
  preference - a standing preference (shipping mode, currency, language)
  other      - anything durable that fits no slot above

Actions:
  create - the slot is empty and the user just stated it
  update - the slot already has a value and the user changed it
  delete - the user says a stored fact is no longer true

Respond with ONLY a JSON object, no markdown and no commentary:
{"memories":[{"action":"...","slot":"...","text":"..."}]}
Keep "text" under 20 characters, in the user's own language, a bare fact with \
no verb of stating. If there is nothing to store, respond {"memories":[]}."""

# Few-shot examples matter more than instructions for an 8B model. Two things
# are being taught here, and both need BOTH languages or the model skews to
# whichever it was shown:
#   - the negative case (a product question stores nothing), without which the
#     model invents a fact from every tariff lookup it sees;
#   - that "text" comes back in the language the user wrote in.
EXAMPLES = """Examples:
Round: 我们公司主要做汽车配件进口
{"memories":[{"action":"create","slot":"business","text":"汽车配件进口"}]}
Round: 锂电池关税多少?
{"memories":[]}
Round: 我们后来改从越南采购了
{"memories":[{"action":"update","slot":"sourcing","text":"越南"}]}
Round: 我们不再走海运了
{"memories":[{"action":"delete","slot":"preference","text":"海运"}]}
Round: we import auto parts from Vietnam
{"memories":[{"action":"create","slot":"business","text":"auto parts import"},\
{"action":"create","slot":"sourcing","text":"Vietnam"}]}
Round: what is the duty on lithium batteries?
{"memories":[]}
Round: our customers are mostly European distributors
{"memories":[{"action":"create","slot":"customers","text":"European distributors"}]}"""


def should_run(question: str) -> bool:
    """Cheap gate in front of the model call. Always True unless USE_GATE.

    Deliberately high-recall: it only skips turns with no first-person marker
    left after request phrasings are removed. Missing a fact costs one
    restatement; the gate exists purely to stop paying ~8s on questions that
    were never about the user."""
    if not USE_GATE:
        return True
    return bool(FIRST_PERSON_RE.search(REQUEST_RE.sub(" ", question)))


def _parse(raw: str) -> list:
    """Pull the operations list out of whatever the model returned."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except (TypeError, ValueError):
        return []
    memories = data.get("memories") if isinstance(data, dict) else None
    if not isinstance(memories, list):
        return []
    # Shape only; memory.apply_ops() does the real validation against the
    # slot list, so an unknown slot here is dropped there rather than stored.
    return [m for m in memories if isinstance(m, dict)]


async def propose(llm, question: str, answer: str = "",
                  profile_line: str = "") -> list:
    """Ask the model what to remember from this round.

    Returns a list of operation dicts for memory.apply_ops(); [] means nothing
    worth storing, which is the common case. Never raises: a failed extraction
    degrades to no memory, never to a broken turn."""
    round_text = f"User: {question}"
    if answer:
        # Truncated on purpose. The user's own words carry almost all of the
        # signal; the assistant's reply is mostly there to resolve a terse
        # answer to a clarifying question, and a full tariff reply would eat
        # the num_ctx 2048 budget on its own.
        round_text += f"\nAssistant: {answer[:200]}"

    user_msg = ""
    if profile_line:
        user_msg += f"Current memory: {profile_line}\n\n"
    user_msg += f"{EXAMPLES}\n\nRound:\n{round_text}"

    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user",   "content": user_msg},
    ]
    try:
        resp = await asyncio.wait_for(llm.ainvoke(messages), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        return []
    except Exception:
        return []
    return _parse(resp.content or "")
