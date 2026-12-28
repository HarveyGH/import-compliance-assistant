#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memory.py
-------------------------------------------------------------------
Long-term user memory: the STORE and the WRITER.

Split of responsibilities (the proposer/reconciler pattern):
  memory_extract.py : the EXTRACTOR -- asks Gemma "is there anything here
                      worth remembering?" and proposes operations.
  memory.py (here)  : the WRITER    -- validates those operations, reconciles
                      them against what is already stored, and persists.

Nothing here calls an LLM, so the writer stays deterministic and testable
offline. Two proposers feed it:
  1. extract_rules()  -- regex over natural statements. Free, instant, high
     precision, low recall. Also carries the explicit "记住：..." path.
  2. memory_extract.propose() -- Gemma. Slow, costs a call, but understands
     paraphrase, which regex cannot.

STORAGE MODEL: typed slots, not free-form facts. A slot holds one value, so
"update" and "delete" are unambiguous (set it / clear it) instead of needing a
fuzzy match against a growing list. This is the same trade-off already made
for last_tariff in agent.py: structured slots are precise and cheap in tokens,
which matters because the whole profile is injected into a num_ctx 2048 model.
"""

import os
import re
import json
from datetime import datetime

MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "user_memory.json")

# Fixed slots, each holding a single value. Keep this list short: every slot
# with a value costs tokens in every prompt.
#
# Labels are (zh, en). The assistant answers in whatever language the user
# asked in, so the memory it shows and injects has to follow: an English user
# must not be handed "主营业务：auto parts".
SLOT_LABELS = {
    "business":   ("主营业务", "Business"),
    "sourcing":   ("采购",     "Sourcing"),
    "customers":  ("客户",     "Customers"),
    "products":   ("产品",     "Products"),
    "preference": ("偏好",     "Preference"),
}
SLOTS = list(SLOT_LABELS)

# Wording for the two languages: (zh, en).
_HEADER = ("[用户背景]", "[User background]")
_JOIN = ("；", "; ")
_SEP = ("：", ": ")
_REMEMBER = ("记住", "remember")
_FORGET = ("忘记", "forget")

CJK_RE = re.compile(r"[一-鿿]")


def detect_lang(text: str) -> str:
    """Pick the language for user-facing memory output: 'zh' or 'en'.

    Deliberately crude -- one CJK character is enough. A mixed sentence like
    "我们做 auto parts 进口" is Chinese to a Chinese speaker, and guessing by
    character ratio would only make short turns unstable."""
    return "zh" if CJK_RE.search(text or "") else "en"


def _lang_idx(lang: str) -> int:
    return 0 if lang == "zh" else 1
OTHER = "other"                    # free-form list for anything unslotted
MAX_OTHER = 4
MAX_TEXT = 40                      # a stored value longer than this is noise


# ---------------------------------------------------------------------------
# Proposer 1: deterministic regex over natural statements
# ---------------------------------------------------------------------------
# Kept because it is free and precise: it catches the common phrasings with no
# inference cost, so the LLM extractor is a supplement, not the only path.
# Each pattern captures its payload in group 1.
# Order matters: the most specific pattern for a slot must come first, because
# a slot already filled is skipped. "we sell to Europe" has to reach the
# customers rule before the products rule claims "to Europe".
_RULES = [
    # --- sourcing -------------------------------------------------------
    (r"我们(?:主要)?(?:从|在)\s*(.{2,16}?)\s*(?:进口|采购|拿货|订货)", "sourcing"),
    # The optional middle group allows an object between the verb and "from":
    # both "we source from Vietnam" and "we import auto parts from Vietnam".
    (r"(?:we|our company)\s+(?:mainly\s+|primarily\s+|mostly\s+|now\s+)?"
     r"(?:import|buy|source|purchase)\s+(?:[\w\s'-]{0,30}?\s+)?from\s+"
     r"(.{2,30}?)\s*(?:[.,!?]|$)", "sourcing"),
    # --- customers ------------------------------------------------------
    (r"我们(?:的)?客户(?:主要)?(?:是|在)\s*(.{2,20}?)\s*(?:[。，,.!！]|$)",
     "customers"),
    (r"(?:our|we)\s+(?:main\s+|primary\s+)?(?:customers?|clients?|buyers?)"
     r"\s+(?:are|is)\s+(?:mainly\s+|mostly\s+)?(.{2,30}?)\s*(?:[.,!?]|$)",
     "customers"),
    (r"(?:we|our company)\s+sells?\s+to\s+(.{2,30}?)\s*(?:[.,!?]|$)",
     "customers"),
    # --- products -------------------------------------------------------
    (r"我们(?:主要)?卖\s*(.{2,20}?)\s*(?:[。，,.!！]|$)", "products"),
    # (?!to\b) so "we sell to Europe" is a customer fact, not a product one.
    (r"(?:we|our company)\s+(?:mainly\s+|only\s+)?"
     r"(?:sell|make|manufacture|produce)\s+(?!to\b)(.{2,30}?)\s*(?:[.,!?]|$)",
     "products"),
    # --- business (catch-all, so it runs last) ---------------------------
    (r"我们(?:公司)?(?:主要|一直|现在|已经|改|开始|转型|转)*(?:是)?"
     r"(?:做|搞|经营|从事)\s*(.{2,24}?)\s*(?:[。，,.!！?？]|$)", "business"),
    (r"我(?:自己)?(?:主要|一直|现在|已经|改|开始|转型|转)*(?:是)?"
     r"(?:做|搞|经营|从事)\s*(.{2,24}?)\s*(?:[。，,.!！?？]|$)", "business"),
    (r"我们(?:公司)?(?:是)?(?:一家|一个)\s*(.{2,24}?)\s*(?:公司|企业|工厂|厂)",
     "business"),
    # sell/make deliberately absent here: they belong to products above.
    # The \s+from\b boundary stops "we import auto parts from Vietnam" from
    # swallowing the origin into the business slot -- "from Vietnam" is a
    # sourcing fact and is captured by the sourcing rule above.
    (r"(?:we|our company|i)\s+(?:do|run|import|export|specialize in|are in)"
     r"\s+(.{3,40}?)\s*(?:\s+from\b|[.,!?]|$)", "business"),
]

# Explicit save. Highest precision path there is, and the user asked to keep
# it working, so it bypasses both the gate and the LLM entirely.
EXPLICIT_RE = re.compile(r"(?:记住|请记住|remember)\s*[:：]\s*(.{2,60})",
                         re.IGNORECASE)

# Marks that a turn ASKS something rather than only STATING something. Needed
# because a background statement can contain router keywords -- "我们主要从中国
# 进口锂电池" holds 进口, which would otherwise trigger a tariff lookup.
QUESTION_RE = re.compile(
    r"[?？]|吗|呢|多少|几个|什么|怎么|如何|哪|帮我|查一下|查下|告诉我|"
    r"\b(?:what|how|which|when|where|why|who|is|are|do|does|can|could|"
    r"tell me|show me|check)\b",
    re.IGNORECASE)


def has_question(text: str) -> bool:
    """True if the turn asks something. A statement that also asks still gets
    routed and answered normally."""
    return bool(QUESTION_RE.search(text))


def _clean(text: str) -> str:
    """Trim particles and punctuation left on the edges of a capture."""
    text = text.strip()
    text = re.sub(r"^(?:的|了|是|在)+", "", text)
    text = re.sub(r"(?:的|了|吧|呢|啊|哦)+$", "", text)
    return text.strip(" \t，,。.!！?？、;；:：")


def extract_rules(question: str) -> list:
    """Propose operations from one user turn using regex only.

    Returns a list of ops in the same shape the LLM extractor emits, so both
    proposers feed one writer:  {"action","slot","text"}."""
    ops = []

    m = EXPLICIT_RE.search(question)
    if m:
        text = _clean(m.group(1))
        if text:
            ops.append({"action": "create", "slot": OTHER, "text": text})

    seen = set()
    for pattern, slot in _RULES:
        if slot in seen:
            continue
        m = re.search(pattern, question, re.IGNORECASE)
        if m:
            text = _clean(m.group(1))
            if 2 <= len(text) <= MAX_TEXT:
                ops.append({"action": "create", "slot": slot, "text": text})
                seen.add(slot)
    return ops


# ---------------------------------------------------------------------------
# The WRITER: validate + reconcile + report
# ---------------------------------------------------------------------------
def _blank() -> dict:
    return {"slots": {}, OTHER: []}


def _add_other(items: list, text: str) -> bool:
    """Append unless it duplicates. A stored entry that is a substring of the
    new one is replaced by the new (more specific) wording."""
    for i, existing in enumerate(items):
        if text == existing or text in existing:
            return False
        if existing in text:
            items[i] = text
            return True
    items.append(text)
    if len(items) > MAX_OTHER:
        del items[:-MAX_OTHER]
    return True


def _drop_other(items: list, text: str) -> str:
    """Remove the entry matching text (either direction of containment).
    Returns the removed entry, or "" if nothing matched."""
    for i, existing in enumerate(items):
        if text == existing or text in existing or existing in text:
            return items.pop(i)
    return ""


def apply_ops(profile: dict, ops: list, lang: str = "zh") -> list:
    """Reconcile proposed operations into profile, in place.

    Returns human-readable descriptions of what actually changed -- empty when
    a proposal was a duplicate or a no-op. The caller prints these, so a bad
    proposal stays visible instead of silently poisoning every later prompt.

    Operations are validated here rather than trusted: the LLM proposer is an
    8B model and will occasionally emit an unknown slot or an empty value."""
    profile.setdefault("slots", {})
    profile.setdefault(OTHER, [])
    slots = profile["slots"]
    changes = []
    i = _lang_idx(lang)

    for op in ops or []:
        if not isinstance(op, dict):
            continue
        action = str(op.get("action", "")).lower().strip()
        slot = str(op.get("slot", "")).lower().strip()
        text = _clean(str(op.get("text", "") or ""))

        if slot not in SLOTS and slot != OTHER:
            continue
        if action not in ("create", "update", "delete"):
            continue
        if action != "delete" and not (2 <= len(text) <= MAX_TEXT):
            continue

        if slot == OTHER:
            if action == "delete":
                removed = _drop_other(profile[OTHER], text)
                if removed:
                    changes.append(f"{_FORGET[i]} → {removed}")
            elif _add_other(profile[OTHER], text):
                changes.append(f"{_REMEMBER[i]} → {text}")
            continue

        label = SLOT_LABELS[slot][i]
        current = slots.get(slot)
        if action == "delete":
            if current:
                del slots[slot]
                changes.append(f"{_FORGET[i]} {label} → {current}")
        elif current == text:
            continue                              # already known; not a change
        elif current:
            slots[slot] = text
            changes.append(f"{label} {current} → {text}")
        else:
            slots[slot] = text
            changes.append(f"{label} → {text}")

    if changes:
        profile["updated_at"] = datetime.now().isoformat(timespec="seconds")
    return changes


def render(profile: dict, lang: str = "zh") -> str:
    """Render the profile as one compact line for prompt injection.

    Rendered in the language of the turn it will be shown or injected into:
    the stored VALUES stay in the user's own words, only the labels switch.

    Returns "" when nothing is remembered, so callers skip the injection
    instead of spending tokens on an empty header."""
    if not profile:
        return ""
    i = _lang_idx(lang)
    slots = profile.get("slots", {})
    parts = [f"{SLOT_LABELS[s][i]}{_SEP[i]}{slots[s]}"
             for s in SLOTS if slots.get(s)]
    parts += list(profile.get(OTHER) or [])
    return f"{_HEADER[i]} " + _JOIN[i].join(parts) if parts else ""


# ---------------------------------------------------------------------------
# Persistence (one JSON file, keyed by customer_id)
# ---------------------------------------------------------------------------
def _load_all() -> dict:
    if not os.path.exists(MEMORY_FILE):
        return {}
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        # A corrupt store must not stop the agent from starting; the user just
        # loses memory and can restate the facts.
        return {}


def _write_all(data: dict) -> None:
    tmp = MEMORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, MEMORY_FILE)      # atomic, so a crash cannot truncate it


def load_profile(customer_id) -> dict:
    """Return the stored profile for a customer, or an empty one."""
    profile = _load_all().get(str(customer_id)) or _blank()
    profile.setdefault("slots", {})
    profile.setdefault(OTHER, [])
    return profile


def save_profile(customer_id, profile: dict) -> None:
    """Persist one customer's profile, leaving other customers untouched."""
    data = _load_all()
    data[str(customer_id)] = profile
    _write_all(data)


def clear_profile(customer_id) -> None:
    """Forget everything about one customer (used by tests, and available for
    a user asking the agent to forget)."""
    data = _load_all()
    if data.pop(str(customer_id), None) is not None:
        _write_all(data)
