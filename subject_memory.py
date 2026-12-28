#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
subject_memory.py
-------------------------------------------------------------------
In-session memory of WHAT THE LAST ANSWER WAS ABOUT, so a follow-up like
"这个商品的关税是什么" resolves to the product the previous turn named.

WHY A SECOND CONTEXT MEMORY.

agent.py already keeps last_tariff, but that remembers one specific SHAPE of
answer: a tariff lookup, with its HTS code and rate, so "那如果货值 1000 呢"
can be recomputed without re-querying. It cannot help here, because the
product the user is now asking about came from an ORDER answer, not a tariff
one, and there is no rate to reuse -- only a name to substitute.

So this holds the subject rather than the result: the product names the last
answer actually mentioned, whichever tool produced them.

HOW THE REFERENT IS RESOLVED.

By rewriting the question, deterministically, before routing:

    turn 1  "我最新订单是什么商品"   -> ... 答案含 Smart Home Hub v3
    turn 2  "这个商品的关税是什么"   -> "Smart Home Hub v3 的关税是什么"
                                        -> route() 照常处理

No model is involved in deciding what "这个商品" points at, and the rewritten
question is printed, so a wrong resolution is visible in the transcript rather
than buried inside an answer. That is the same rule the rest of the project
follows: anything written automatically gets shown.

WHAT IT DELIBERATELY DOES NOT DO.

It does not fire on a bare referential word. "那 2000 呢" after a tariff
answer must keep going to the existing tariff follow-up path, which knows how
to reuse the rate. Only a phrase that names a THING -- 这个商品 / 该产品 /
这款 -- triggers substitution, and only when a subject was actually recorded.

It also keeps at most a handful of names and only from the most recent turn.
A longer history would need a notion of which subject the user means, and
guessing that is exactly the kind of judgement this project keeps out of the
hot path.
"""

import re

# Phrases that stand in for a previously named product. A bare 那/这 is not
# enough: "那 2000 呢" is a value follow-up, not a reference to a product.
PRODUCT_REF_RE = re.compile(
    r"这个商品|这件商品|该商品|这款商品|这个产品|该产品|这款产品|这个东西|"
    r"这件东西|这个货|该货物|这批货|上述商品|它的|它们的|"
    # 上面那个 / 刚才那个 / 前面那个 must be followed by a product noun. Bare
    # "上面那个数再算一次" is a value follow-up belonging to last_tariff, and
    # an earlier version rewrote it to "<product>数再算一次" -- a reference
    # resolved to the wrong kind of thing. Caught by test_subject_memory.
    r"(?:上面|刚才|前面|上述)那?[个款件]?(?:商品|产品|东西|货物?)|"
    r"this product|that product|this item|that item|these items|it's|its\b",
    re.IGNORECASE)

MAX_SUBJECTS = 4        # more than this and "这个商品" is ambiguous anyway


class SubjectMemory:
    """The products the previous answer was about. One turn deep, on purpose."""

    def __init__(self):
        self.products = []
        self.source = None

    def remember(self, products, source):
        """Record what the answer just named. Silently ignores empties so a
        turn that produced no products leaves the previous subject intact --
        otherwise a single unrelated question would wipe the context the user
        is still talking about."""
        clean = []
        for p in products or []:
            p = str(p).strip()
            if p and p not in clean:
                clean.append(p)
        if clean:
            self.products = clean[:MAX_SUBJECTS]
            self.source = source

    def clear(self):
        self.products = []
        self.source = None

    def __bool__(self):
        return bool(self.products)

    def describe(self):
        return "、".join(self.products)


def resolve(question: str, memory: "SubjectMemory"):
    """Resolve a referring question against the remembered subject.

    Returns (status, value):
        ("none", None)         no reference, or nothing remembered
        ("rewrite", text)      resolved to exactly one product
        ("ambiguous", [...])   the reference is real, but several products
                               were named and the user did not single one out

    The ambiguous case is a first-class outcome, not a failure to handle.
    Substituting all of them produces "A、B、C、D 的关税是什么", which no tool
    answers well and which quietly changes the user's question. Picking the
    first silently answers about something they may not have meant. Asking is
    the only option that neither guesses nor pretends -- and it costs one
    turn, against an answer that would have been wrong.
    """
    if not memory:
        return ("none", None)
    m = PRODUCT_REF_RE.search(question)
    if not m:
        return ("none", None)
    if len(memory.products) > 1:
        return ("ambiguous", list(memory.products))

    referent = memory.products[0]

    # Some referring phrases carry the possessive with them -- 它的 / its --
    # so substituting the bare name would drop it and leave "X 合规要求是什么".
    # The rewritten question is read by route() and by the phrasing model, so
    # it should be a sentence, not a splice.
    tail = question[m.end():]
    if m.group(0).endswith(("的", "'s")) and not tail.startswith(("的", " ")):
        referent_out = referent + "的"
    else:
        referent_out = referent
    return ("rewrite", question[:m.start()] + referent_out + tail)


# ---------------------------------------------------------------------------
# Extracting the subject from a tool result
# ---------------------------------------------------------------------------

# Keys that hold a product name in the various tool payloads. Listed rather
# than guessed: a key named "product" in one tool and "name" in another is a
# fact about those tools, and inferring it would quietly pick up unrelated
# strings such as a regulation id.
PRODUCT_KEYS = ("product", "product_name", "name", "description", "item")


def from_rows(rows, keys=PRODUCT_KEYS):
    """Pull product names out of a list of row dicts."""
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for key in keys:
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                out.append(value.strip())
                break
    return out


def from_order_payload(data):
    """Product names from an order-tool result.

    get_customer_orders returns orders without line items, so there is nothing
    to remember there -- only get_order_details and the graph templates name
    actual products. Returning [] in that case is correct and leaves any
    earlier subject in place.
    """
    if not isinstance(data, dict):
        return []
    for key in ("items", "line_items", "products", "rows"):
        if isinstance(data.get(key), list):
            return from_rows(data[key])
    return []
