#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mcp_server.py
-------------------------------------------------------------------
A raw Flask MCP server (no FastMCP) with:
  - per-user data isolation (X-User-Token / JWT)  -> local MySQL orders
  - LIVE tariff lookup from the USITC HTS REST API -> real-time data

Authentication is two-layered:
  - X-API-Key   : service-to-service secret
  - X-User-Token: per-user JWT issued at login

Tools:
  Local (static, per-user isolated):
    - get_order_status        order status by order_id
    - get_customer_orders     all orders of the logged-in user
    - get_order_details       line items of an order
  Live (public, fetched over the internet, NOT user-specific):
    - get_tariff_rate         current US import duty rate from USITC HTS
    - calculate_landed_cost   product price + duty + shipping -> landed cost

Single endpoint: POST /mcp

Run:  python mcp_server.py
"""

import os
import re
import json
import time
import uuid
import datetime
import requests
import smtplib
import mysql.connector
from email.mime.text import MIMEText
from email.utils import formatdate
from mysql.connector import Error
import settings
from flask import Flask, request, jsonify, Response
from auth import verify_token

# SMTP settings live in a separate file so credentials stay out of this module.
# If it is missing, the email tool degrades gracefully instead of crashing.
try:
    from email_config import (SMTP_HOST, SMTP_PORT, SMTP_USER,
                              SMTP_PASS, FROM_ADDR)
    EMAIL_ENABLED = True
except Exception:
    EMAIL_ENABLED = False

# Semantic HTS search is optional: it needs hts_search.py + a built index.
# If unavailable, the tool reports that instead of the server failing to start.
try:
    import hts_search
    HTS_SEARCH_AVAILABLE = True
except Exception:
    HTS_SEARCH_AVAILABLE = False

# RAG document search over company_docs (chunks + vectors stored in MySQL).
try:
    import docs_search
    DOCS_SEARCH_AVAILABLE = True
except Exception:
    DOCS_SEARCH_AVAILABLE = False

# Knowledge-graph search over Neo4j. Needs the neo4j driver and a built graph
# (see graphrag/). Read-only and template-based; building the graph is a
# separate offline job with its own environment.
try:
    import graph_search
    GRAPH_SEARCH_AVAILABLE = True
except Exception:
    GRAPH_SEARCH_AVAILABLE = False

# Model-written Cypher for questions no template covers. Public subgraph only:
# the guard in graph_generate refuses anything naming :Customer or :Order, so
# this tool cannot reach customer data by any phrasing. Questions about a
# user's own orders stay on search_graph, where customer_id comes from the JWT.
try:
    import graph_generate
    GRAPH_GENERATE_AVAILABLE = True
except Exception:
    GRAPH_GENERATE_AVAILABLE = False

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
API_KEY = settings.MCP_API_KEY          # client must send this in X-API-Key

MYSQL_CONFIG = settings.MYSQL_CONFIG    # from .env / environment, see settings.py

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO      = {"name": "ecommerce-mcp-server", "version": "1.1.0"}

# Methods that do NOT require a user token (handshake / heartbeat only)
NO_AUTH_METHODS = {"initialize", "ping", "notifications/initialized"}

# --- USITC HTS live tariff API ---------------------------------------------
HTS_API_BASE = "https://hts.usitc.gov/reststop"
HTS_TIMEOUT  = 15          # seconds; government endpoint can be slow
HTS_HEADERS  = {
    # A browser-like User-Agent avoids some basic request filtering.
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

# Local snapshot of the whole HTS (chapters 1-97), downloaded with a browser
# from USITC and converted by update_hts_snapshot.py. Lookups by HTS number
# read it first: USITC's bot filter refuses scripts after a burst of requests
# (403), which made live-only lookups fail in the middle of a demo. The live
# API stays as a fallback for anything the snapshot lacks.
HTS_SNAPSHOT_FILE = os.environ.get(
    "HTS_SNAPSHOT_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "hts_snapshot", "hts_snapshot.json"))
_snapshot = None   # loaded on first use: {"downloaded": str|None, "by_heading": {heading: [lines]}}


def build_snapshot_index(items: list) -> dict:
    """Group USITC lines by 4-digit heading. Lines without a code ("Other
    seats, with wooden frames:") belong to the heading they appear in. Some
    headings have no 4-digit line of their own (e.g. 9617 starts at 9617.00),
    so the heading is taken from each code's first 4 digits."""
    by_heading, current = {}, None
    for item in items:
        digits = re.sub(r"\D", "", item.get("htsno") or "")
        if len(digits) >= 4:
            current = digits[:4]
        if current:
            by_heading.setdefault(current, []).append(item)
    return by_heading


def _load_snapshot() -> dict:
    global _snapshot
    if _snapshot is None:
        try:
            with open(HTS_SNAPSHOT_FILE, encoding="utf-8") as f:
                doc = json.load(f)
            _snapshot = {"downloaded": doc.get("downloaded") or "unknown date",
                         "by_heading": build_snapshot_index(doc.get("items") or [])}
            print(f"[hts snapshot] {len(_snapshot['by_heading'])} headings, "
                  f"downloaded {_snapshot['downloaded']}")
        except FileNotFoundError:
            _snapshot = {"downloaded": None, "by_heading": {}}
        except Exception as e:
            print(f"[hts snapshot] could not read {HTS_SNAPSHOT_FILE}: {e!r}; using the live API")
            _snapshot = {"downloaded": None, "by_heading": {}}
    return _snapshot


def snapshot_items(heading: str):
    """The snapshot's lines for a 4-digit heading, or None if it has none."""
    return _load_snapshot()["by_heading"].get(heading)


def snapshot_covers_all() -> bool:
    """True once a full snapshot is loaded: then a heading it lacks does not
    exist in the HTS (e.g. 9501, deleted), and asking USITC is pointless."""
    return bool(_load_snapshot()["by_heading"])


def snapshot_source() -> str:
    return f"USITC HTS snapshot (downloaded {_load_snapshot()['downloaded']})"


# Simple in-memory cache for tariff lookups: key -> (value, timestamp).
# Tariff rates change rarely, so caching avoids hammering the USITC API
# (which has unpublished rate limits and no uptime guarantee).
_tariff_cache: dict = {}
TARIFF_CACHE_TTL = 3600    # 1 hour

app       = Flask(__name__)
_sessions = set()


# ---------------------------------------------------------------------------
# Database helper
# ---------------------------------------------------------------------------
def query_db(sql: str, params: tuple = ()):
    """
    Execute a parameterised query and return rows as a list of dicts.
    Parameterised queries are SQL-injection safe.
    datetime values are converted to ISO strings for JSON serialisation.
    """
    conn   = mysql.connector.connect(**MYSQL_CONFIG)
    cursor = conn.cursor(dictionary=True)
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    for row in rows:
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                row[k] = v.isoformat(sep=" ")
            elif not isinstance(v, (str, int, float, type(None))):
                row[k] = str(v)
    return rows


# ===========================================================================
# LOCAL TOOLS  (static data, per-user isolated)
# ===========================================================================

def tool_get_order_status(order_id: int, current_customer_id: int) -> dict:
    """Return status and key timestamps of a single order owned by the user."""
    rows = query_db(
        """
        SELECT o.order_id, o.order_status, o.total_usd, o.currency_code,
               o.payment_method, o.shipping_country,
               o.created_at, o.shipped_at, o.delivered_at,
               c.first_name, c.last_name, c.country_name
        FROM   orders    o
        JOIN   customers c ON o.customer_id = c.customer_id
        WHERE  o.order_id    = %s
          AND  o.customer_id = %s
        """,
        (order_id, current_customer_id),
    )
    if not rows:
        return {"found": False, "message": f"Order {order_id} not found."}
    return {"found": True, "order": rows[0]}


def tool_get_customer_orders(current_customer_id: int) -> dict:
    """Return all orders for the currently logged-in customer (from JWT)."""
    rows = query_db(
        """
        SELECT o.order_id, o.order_status, o.total_usd, o.currency_code,
               o.payment_method, o.created_at
        FROM   orders o
        WHERE  o.customer_id = %s
        ORDER  BY o.created_at DESC
        """,
        (current_customer_id,),
    )
    return {"count": len(rows), "orders": rows}


def tool_get_order_details(order_id: int, current_customer_id: int) -> dict:
    """Return line items of an order owned by the logged-in user."""
    rows = query_db(
        """
        SELECT oi.product_id, p.name AS product_name, p.category,
               oi.quantity, oi.unit_price_usd, oi.discount_pct,
               oi.line_total_usd
        FROM   order_items oi
        JOIN   products    p  ON oi.product_id = p.product_id
        JOIN   orders      o  ON oi.order_id   = o.order_id
        WHERE  oi.order_id   = %s
          AND  o.customer_id = %s
        """,
        (order_id, current_customer_id),
    )
    return {"order_id": order_id, "item_count": len(rows), "items": rows}


# ===========================================================================
# LIVE TOOLS  (public data fetched over the internet, NOT user-specific)
# ===========================================================================

def _cache_get(key: str):
    """Return a cached value if present and not expired, else None."""
    hit = _tariff_cache.get(key)
    if hit:
        value, ts = hit
        if time.time() - ts < TARIFF_CACHE_TTL:
            return value
    return None


def _cache_put(key: str, value) -> None:
    _tariff_cache[key] = (value, time.time())


def _normalise_hts_items(data) -> list:
    """
    The USITC response may be a list, or a dict with a 'results' key.
    Return a plain list of item dicts in either case.
    """
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("results", [])
    return []


def parse_duty_rate(rate_str: str) -> dict:
    """
    Parse a USITC duty-rate string into a structured form.

    Real USITC rates come in several shapes, e.g.:
      - "Free (A,AU,BH,...)"          -> free
      - "3.4%"                        -> ad valorem (a percent of value)
      - "1.7c/kg on lead content"     -> specific (by weight/quantity)
      - "2.5% + 1.7c/kg"              -> compound (percent + specific)
      - ""                            -> none / not stated at this level

    Returns a dict with:
      type           : 'free' | 'ad_valorem' | 'specific' | 'compound' | 'none'
      ad_valorem_pct : the percentage as a float when applicable, else None
      raw            : the original string

    Only 'free' and 'ad_valorem' yield an ad_valorem_pct that can be applied
    directly to a product's value. 'specific' and 'compound' rates depend on
    weight/quantity, so the caller must not silently treat them as a percent.
    """
    import re
    if not rate_str or not str(rate_str).strip():
        return {"type": "none", "ad_valorem_pct": None, "raw": rate_str}

    s = str(rate_str).strip()

    if s.lower().startswith("free"):
        return {"type": "free", "ad_valorem_pct": 0.0, "raw": s}

    # Pure percentage like "3.4%" or "25%"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", s)
    if m:
        return {"type": "ad_valorem", "ad_valorem_pct": float(m.group(1)), "raw": s}

    # Starts with a percentage but has more after it -> compound
    m2 = re.match(r"(\d+(?:\.\d+)?)\s*%", s)
    if m2:
        return {"type": "compound", "ad_valorem_pct": float(m2.group(1)), "raw": s}

    # Anything else (e.g. cents per kg) is a specific duty we cannot apply
    # to value without knowing weight/quantity.
    return {"type": "specific", "ad_valorem_pct": None, "raw": s}


def tool_search_documents(query: str = None, k: int = 5) -> dict:
    """RAG retrieval over the company policy/guidance documents. Embeds the
    query with the same multilingual sBERT and returns the top-k most similar
    chunks (cross-lingual). Public content; no user isolation. The agent uses
    these chunks as grounding to answer, citing the source document."""
    if not query:
        return {"error": "Provide a 'query'."}
    if not DOCS_SEARCH_AVAILABLE or not docs_search.is_ready():
        return {"error": "Document index not built. Run build_docs_index.py first."}
    try:
        results = docs_search.search(query, k=int(k))
    except Exception as e:
        return {"error": f"Document search failed: {e}"}
    return {"query": query, "count": len(results), "chunks": results}


def tool_search_graph(query_type: str = None, current_customer_id: int = 0,
                      **kwargs) -> dict:
    """Knowledge-graph lookup, restricted to a fixed set of server-side queries.

    Unlike the other read tools, this one touches BOTH public data (documents,
    HTS chapters) and the user's own orders, so it follows the same rule as the
    SQL tools: the query text lives here, and customer_id comes from the JWT.
    The caller chooses a template name; it cannot supply Cypher and cannot name
    a different customer.

    Templates whose scope is "isolated" return only the logged-in user's rows.
    "public" templates touch no personal data -- also_bought returns aggregate
    co-purchase counts with no customer identities attached."""
    if not GRAPH_SEARCH_AVAILABLE:
        return {"error": "Graph search unavailable: the neo4j driver or "
                         "graphrag/.env is missing."}
    if not query_type:
        return {"error": "Provide a 'query_type'.",
                "available": graph_search.list_templates()}
    if not graph_search.is_ready():
        return {"error": "Knowledge graph is empty or unreachable. Build it "
                         "with graphrag/build_graph.py and "
                         "graphrag/build_ecommerce_graph.py."}
    # Only names graph_search itself declares get through; anything else the
    # caller invents is dropped here rather than reaching the query layer.
    allowed = {k: v for k, v in kwargs.items()
               if k in graph_search.FREE_TEXT_PARAMS}
    return graph_search.search(query_type, current_customer_id, **allowed)


def tool_search_graph_generated(question: str = None) -> dict:
    """Answer a graph question that no template covers, by having the model
    write the Cypher.

    Deliberately takes no customer_id. This tool can only read the public
    document/tariff subgraph -- the guard refuses any query naming :Customer,
    :Order, or the edges that join a person to their purchases. That is not a
    limitation to be worked around later: a generated query cannot be filtered
    per user without either database-level RBAC (AuraDB Free has none) or an
    AST rewriter whose bypass surface is a standing cost. Anything about "my
    orders" belongs on search_graph, which is exact and isolated.

    Returns either rows, or a refusal the answering model can relay verbatim.
    """
    if not GRAPH_GENERATE_AVAILABLE:
        return {"error": "Generated graph search unavailable: "
                         "graph_generate or its dependencies are missing."}
    if not question:
        return {"error": "Provide the user's 'question'."}
    if not GRAPH_SEARCH_AVAILABLE or not graph_search.is_ready():
        return {"error": "Knowledge graph is empty or unreachable."}

    llm = _generation_llm()
    if llm is None:
        return {"error": "Local model unavailable (is `ollama serve` running?)"}
    return graph_generate.run(question, llm=llm)


_GEN_LLM = None


def _generation_llm():
    """The local model, loaded once. Lives here rather than in graph_generate
    so that module stays importable (and its guard testable) with no ML stack
    installed at all."""
    global _GEN_LLM
    if _GEN_LLM is not None:
        return _GEN_LLM
    # Report why, do not just return None. The first version swallowed every
    # exception here, and a missing `import os` in this module surfaced to the
    # user as "is ollama running?" while ollama was running fine. A silent
    # degrade that blames the wrong component costs more time than a crash.
    try:
        from langchain_ollama import ChatOllama
    except ImportError as e:
        print(f"[generation llm unavailable: {e}]")
        return None
    try:
        _GEN_LLM = ChatOllama(
            model=os.getenv("OLLAMA_MODEL", "gemma4-fast"),
            temperature=0,          # a query is not a place for sampling
            base_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
    except Exception as e:
        print(f"[generation llm unavailable: {type(e).__name__}: {e}]")
        return None
    return _GEN_LLM


def tool_search_hts_code(keyword: str = None, k: int = 5) -> dict:
    """Semantic (vector) search for likely HTS codes from a product description.

    Cross-lingual: a Chinese query is matched against English HTS descriptions
    by embedding similarity. Public data; no user isolation. This is the
    retrieval-based alternative to letting the model classify the code."""
    if not keyword:
        return {"error": "Provide a 'keyword' (a product description)."}
    if not HTS_SEARCH_AVAILABLE or not hts_search.is_ready():
        return {"error": "Semantic index not built. Run build_hts_index.py first."}
    try:
        results = hts_search.search(keyword, k=int(k))
    except Exception as e:
        return {"error": f"Semantic search failed: {e}"}
    return {"query": keyword, "count": len(results), "candidates": results}


def tool_get_tariff_rate(keyword: str = None, hts_number: str = None) -> dict:
    """
    Look up the CURRENT US import duty rate from the official USITC HTS REST
    API, fetched live over the internet (not from model training data).

    Provide exactly one of:
      - keyword:    a product description term, e.g. "lithium battery"
      - hts_number: a 4/6/8/10-digit HTS code, e.g. "8507"

    Results are cached for one hour to reduce load on the USITC endpoint.
    An hts_number lookup reads the local snapshot (HTS_SNAPSHOT_FILE) first
    and calls the live API only for headings the snapshot lacks; the result's
    "source" says which one answered.
    """
    if not keyword and not hts_number:
        return {"error": "Provide either 'keyword' or 'hts_number'."}

    cache_key = f"kw:{keyword}" if keyword else f"hts:{hts_number}"
    cached = _cache_get(cache_key)
    if cached is not None:
        cached = dict(cached)            # shallow copy so we can tag it
        cached["from_cache"] = True
        return cached

    # USITC exportList only accepts a dot-less 4/6/8/10-digit HTS number in
    # its from/to range (a dotted code like "4203.21.20" is rejected as
    # invalid). So we strip to digits, query the 4-digit HEADING (a form known
    # to work), and below filter the returned lines down to the requested code
    # ourselves, so a specific subheading is not lost to the result cap.
    want_prefix = None
    try:
        if hts_number:
            want_prefix = re.sub(r"\D", "", hts_number)   # "4203.21.20" -> "42032120"
            if len(want_prefix) < 4:
                return {"error": f"'{hts_number}' is not a valid HTS number; "
                                 "provide at least a 4-digit heading."}
            heading = want_prefix[:4]
            # NOTE: exportList treats from==to as an empty range (returns only
            # the heading line, no sub-lines). Use to = heading+1 so all
            # sub-lines of the heading come back; the prefix filter below then
            # narrows to the requested code and drops the next heading.
            to_heading = str(int(heading) + 1).zfill(4)
            url = f"{HTS_API_BASE}/exportList"
            params = {"from": heading, "to": to_heading,
                      "format": "JSON", "styles": "false"}
        else:
            url = f"{HTS_API_BASE}/search"
            params = {"keyword": keyword}

        # By HTS number: the local snapshot first, the live API only if the
        # snapshot lacks the heading. Keyword search is always live.
        items = snapshot_items(want_prefix[:4]) if want_prefix else None
        if items is not None:
            source = snapshot_source()
        elif want_prefix and snapshot_covers_all():
            return {"error": f"HTS heading {want_prefix[:4]} does not exist "
                             f"({snapshot_source()})."}
        else:
            resp = requests.get(url, params=params,
                                headers=HTS_HEADERS, timeout=HTS_TIMEOUT)
            resp.raise_for_status()
            items = _normalise_hts_items(resp.json())
            source = "USITC HTS live REST API"

        # For an HTS-number lookup, keep only lines under the requested code
        # (compared with dots removed). Fall back to the whole heading if the
        # exact code is not present, so the user still gets something useful.
        if want_prefix:
            matched = [it for it in items
                       if re.sub(r"\D", "", it.get("htsno", "") or "")
                       .startswith(want_prefix)]
            items = matched or items

        # Keep the fields that matter (verified against real USITC output),
        # cap to the first few matches, and pre-parse the general rate so the
        # model knows whether it is a usable percentage.
        results = []
        for item in items[:6]:
            general = item.get("general", "") or ""
            parsed  = parse_duty_rate(general)
            # statisticalSuffix completes the full 10-digit code when present
            full_code = (item.get("htsno", "") or "")
            suffix = item.get("statisticalSuffix", "") or ""
            if suffix:
                full_code = f"{full_code}.{suffix}"

            results.append({
                "hts_number":        item.get("htsno", "") or "",
                "full_code":         full_code,
                "description":       item.get("description", "") or "",
                "general_rate":      general,                       # MFN / normal
                "special_rate":      item.get("special", "") or "", # FTA / preferential
                "other_rate":        item.get("other", "") or "",   # column 2 (e.g. non-NTR)
                "additional_duties": item.get("additionalDuties", "") or "",  # e.g. Sec 301
                "units":             item.get("units", "") or [],
                "footnotes":         item.get("footnotes", []) or [],
                # Parsed view of the general rate:
                "rate_type":         parsed["type"],          # free/ad_valorem/specific/compound/none
                "ad_valorem_pct":    parsed["ad_valorem_pct"],# usable % or None
            })

        out = {
            "source":     source,
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).isoformat() + "Z",
            "query":      keyword or hts_number,
            "count":      len(results),
            "tariffs":    results,
            "note": ("rate_type tells you the duty form. Only 'free' or "
                     "'ad_valorem' give an ad_valorem_pct you can apply directly "
                     "to product value. 'specific' (e.g. cents per kg) and "
                     "'compound' rates depend on weight/quantity, so do not treat "
                     "them as a simple percentage. Also check additional_duties "
                     "(e.g. Section 301 China tariffs)."),
            "disclaimer": ("Rates are for reference only and reflect the schedule "
                           "currently published by USITC. Actual duties are "
                           "determined at customs entry; consult a licensed "
                           "customs broker for binding figures."),
            "from_cache": False,
        }
        _cache_put(cache_key, out)
        return out

    except requests.Timeout:
        return {"error": ("USITC API timed out. The government endpoint may be "
                          "slow or busy; please try again shortly.")}
    except requests.RequestException as e:
        return {"error": f"Failed to reach USITC API: {e}"}


def hts_subheadings(items: list, heading: str) -> list:
    """
    Turn USITC exportList lines into one entry per 6-digit subheading of a
    4-digit heading, each with a self-explanatory description and its rate.

    USITC lines are a tree told by "indent": a line like "Other" only makes
    sense under its parent ("Other seats, with wooden frames: > Other"), so
    each description is the path of its parents below the heading itself.
    """
    parents = {}          # indent -> description of the latest line at that depth
    out, seen = [], {}
    for item in items:
        try:
            indent = int(item.get("indent") or 0)
        except (TypeError, ValueError):
            indent = 0
        desc = (item.get("description") or "").strip().rstrip(":").strip()
        parents[indent] = desc
        for deeper in [k for k in parents if k > indent]:
            del parents[deeper]
        digits = re.sub(r"\D", "", item.get("htsno") or "")
        if len(digits) < 6 or not digits.startswith(heading):
            continue
        code = f"{digits[:4]}.{digits[4:6]}"
        general = (item.get("general") or "").strip()
        if code not in seen:
            path = [parents[k] for k in sorted(parents) if k >= 1 and parents[k]]
            # A heading with a single subheading (9617.00) has it at indent 0:
            # then the line's own description is the only one there is.
            seen[code] = {"hts": code, "description": " > ".join(path) or desc, "general_rate": general}
            out.append(seen[code])
        elif general and not seen[code]["general_rate"]:
            seen[code]["general_rate"] = general   # the rate sits on a deeper line
    return out


def tool_list_hts_subheadings(heading: str = None) -> dict:
    """
    List every 6-digit subheading of a 4-digit HTS heading, with the official
    USITC description and general rate. Used to ground classification: the
    model proposes headings, this returns the real lines, the model picks one.
    """
    digits = re.sub(r"\D", "", heading or "")[:4]
    if len(digits) != 4:
        return {"error": f"'{heading}' is not a 4-digit HTS heading."}
    cache_key = f"sub:{digits}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    items = snapshot_items(digits)
    if items is not None:
        source = snapshot_source()
    elif snapshot_covers_all():
        return {"error": f"HTS heading {digits} does not exist ({snapshot_source()})."}
    else:
        try:
            resp = requests.get(f"{HTS_API_BASE}/exportList",
                                params={"from": digits, "to": str(int(digits) + 1).zfill(4),
                                        "format": "JSON", "styles": "false"},
                                headers=HTS_HEADERS, timeout=HTS_TIMEOUT)
            resp.raise_for_status()
            items = _normalise_hts_items(resp.json())
        except requests.Timeout:
            return {"error": "USITC API timed out; please try again shortly."}
        except requests.RequestException as e:
            return {"error": f"Failed to reach USITC API: {e}"}
        source = "USITC HTS live REST API"
    heading_line = next((it for it in items
                         if re.sub(r"\D", "", it.get("htsno") or "") == digits),
                        items[0] if items else {})
    out = {
        "heading": digits,
        "heading_description": (heading_line.get("description") or "").rstrip(":"),
        "subheadings": hts_subheadings(items, digits),
        "source": source,
    }
    out["count"] = len(out["subheadings"])
    _cache_put(cache_key, out)
    return out


def tool_calculate_landed_cost(product_value_usd: float,
                               duty_rate_pct: float,
                               shipping_usd: float = 0.0,
                               insurance_usd: float = 0.0) -> dict:
    """
    Calculate an estimated landed cost given a product value, an ad valorem
    duty rate (as a percentage), and optional shipping/insurance.

    This is a pure arithmetic helper. The duty_rate_pct should come from
    get_tariff_rate's ad_valorem_pct field (live data), NOT from the model's
    own knowledge. If the product's duty is a specific or compound rate
    (e.g. cents per kg), ad_valorem_pct will be None there and this simple
    calculator does NOT apply — the caller should explain that to the user
    rather than inventing a percentage.

    Landed cost = product value
                + duty (duty_rate_pct % of product value)
                + shipping
                + insurance
    """
    try:
        value     = float(product_value_usd)
        rate      = float(duty_rate_pct)
        shipping  = float(shipping_usd or 0.0)
        insurance = float(insurance_usd or 0.0)
    except (TypeError, ValueError) as e:
        return {"error": f"Invalid numeric input: {e}. Note: this calculator "
                         "only works for ad valorem (percentage) duties."}

    duty  = round(value * rate / 100.0, 2)
    total = round(value + duty + shipping + insurance, 2)

    return {
        "product_value_usd": round(value, 2),
        "duty_rate_pct":     rate,
        "duty_usd":          duty,
        "shipping_usd":      round(shipping, 2),
        "insurance_usd":     round(insurance, 2),
        "landed_cost_usd":   total,
        "breakdown": (f"{round(value,2)} (goods) + {duty} (duty @ {rate}%) "
                      f"+ {round(shipping,2)} (shipping) "
                      f"+ {round(insurance,2)} (insurance) = {total} USD"),
        "disclaimer": ("Estimate only, and valid only for ad valorem "
                       "(percentage) duties. Real duties may include specific "
                       "or compound rates, additional Section 301/232 tariffs, "
                       "merchandise processing fees, etc. Confirm with a "
                       "licensed customs broker."),
    }


# ===========================================================================
# NOTIFICATION TOOL  (side effect: sends an email)
# ===========================================================================
def tool_send_order_notification(current_customer_id: int) -> dict:
    """Email the logged-in user's order summary to their REGISTERED address.

    The recipient is always the email on file for the session's customer_id,
    looked up server-side. It is never taken from the request, so this cannot
    be used to mail an arbitrary third party."""
    if not EMAIL_ENABLED:
        return {"sent": False,
                "error": "Email is not configured on the server (email_config.py)."}

    user_rows = query_db(
        "SELECT email, first_name FROM customers WHERE customer_id = %s",
        (current_customer_id,),
    )
    if not user_rows or not user_rows[0].get("email"):
        return {"sent": False, "error": "No registered email for this account."}
    to_email = user_rows[0]["email"]
    name     = user_rows[0].get("first_name") or "there"

    orders = query_db(
        """
        SELECT o.order_id, o.order_status, o.total_usd, o.currency_code,
               o.created_at
        FROM   orders o
        WHERE  o.customer_id = %s
        ORDER  BY o.created_at DESC
        """,
        (current_customer_id,),
    )
    if not orders:
        return {"sent": False, "error": "This account has no orders to send."}

    lines = [f"Hi {name},", "", "Here is a summary of your orders:", ""]
    for o in orders:
        lines.append(
            f"  - Order #{o['order_id']}: {o['order_status']}, "
            f"total {o['total_usd']} {o['currency_code']} "
            f"(placed {o['created_at']})"
        )
    lines += ["",
              "This is an automated notification from your local e-commerce "
              "assistant. Please do not reply."]
    body = "\n".join(lines)

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = f"Your order summary ({len(orders)} orders)"
    msg["From"]    = FROM_ADDR
    msg["To"]      = to_email
    msg["Date"]    = formatdate(localtime=True)

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
    except Exception as e:
        return {"sent": False, "error": f"SMTP send failed: {e}"}

    return {"sent": True, "to": to_email, "order_count": len(orders)}


# ---------------------------------------------------------------------------
# Tool registry
# Handler signature: (args: dict, current_customer_id: int) -> dict
# Live tools ignore current_customer_id because tariff data is public.
# ---------------------------------------------------------------------------
TOOLS = {
    "get_order_status": {
        "description": (
            "Get the current status, total amount, payment method, shipping "
            "country, and key timestamps (created / shipped / delivered) of a "
            "single order. Use this for order progress, shipping status, or "
            "delivery date. Only returns orders belonging to the logged-in user."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "integer",
                             "description": "The numeric order ID, e.g. 1001"},
            },
            "required": ["order_id"],
        },
        "handler": lambda args, cid: tool_get_order_status(int(args["order_id"]), cid),
    },

    "search_graph": {
        "description": (
            "Query the knowledge graph, which links the order database to the "
            "policy documents. Use it for questions that need BOTH, e.g. which "
            "HTS chapters the user's purchases fall under, or which of those "
            "chapters contain codes affected by tariff rules -- neither the "
            "order tools nor document search can answer those alone. "
            "Choose one query_type. Three read the logged-in user's own data: "
            "'my_product_chapters' (their products by HTS chapter), "
            "'my_regulated_products' (their products whose chapter holds a "
            "regulated code), 'my_product_requirements' (one row per purchased "
            "product with the regulations and compliance requirements known "
            "for its kind -- certificates, testing, labelling, declarations; "
            "nothing to do with duty rates; each rule carries a 'level' saying "
            "how reliably it applies to that product). "
            "Four are public: 'also_bought' (products bought alongside a given "
            "one, aggregate counts only; needs 'product'), 'chapter_rules' "
            "(known codes and rules in one chapter; needs 'chapter', e.g. "
            "'85'), 'cost_breakdown' (what a cost is made of and which rule "
            "affects each part; needs 'cost', e.g. 'landed'), "
            "'regulation_scope' (what one regulation covers, requires and "
            "binds; needs 'regulation', e.g. 'Section 301'). "
            "Note the product-to-chapter mapping is a category-level "
            "approximation, not a customs classification."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query_type": {
                    "type": "string",
                    "enum": ["my_product_chapters", "my_regulated_products",
                             "my_product_requirements", "also_bought",
                             "chapter_rules", "cost_breakdown",
                             "regulation_scope"],
                    "description": "Which predefined graph query to run",
                },
                "product": {"type": "string",
                            "description": "Product keyword, for 'also_bought'"},
                "chapter": {"type": "string",
                            "description": "HTS chapter, for 'chapter_rules', "
                                           "e.g. '85'"},
                "cost": {"type": "string",
                         "description": "Cost name, for 'cost_breakdown', "
                                        "e.g. 'landed'"},
                "regulation": {"type": "string",
                               "description": "Regulation name, for "
                                              "'regulation_scope', e.g. "
                                              "'Section 301'"},
            },
            "required": ["query_type"],
        },
        "handler": lambda args, cid: tool_search_graph(
            args.get("query_type"), cid,
            **{k: args[k] for k in graph_search.FREE_TEXT_PARAMS
               if k in args}),
    },

    "search_graph_generated": {
        "description": (
            "Answer a knowledge-graph question that none of search_graph's "
            "fixed query types covers, by generating the Cypher. Use it ONLY "
            "after search_graph has no matching query_type. "
            "It reads the PUBLIC document and tariff subgraph only -- product "
            "categories, HTS codes, regulations, compliance requirements, cost "
            "components, countries and source documents. "
            "It CANNOT see any customer or order data; questions about what a "
            "particular user bought must use search_graph instead. "
            "Pass the user's question as-is; do not rewrite it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string",
                             "description": "The user's question, verbatim"},
            },
            "required": ["question"],
        },
        "handler": lambda args, cid: tool_search_graph_generated(
            args.get("question")),
    },

    "get_customer_orders": {
        "description": (
            "Get a summary list of all orders placed by the current logged-in "
            "user. Use this for 'my orders' / 'order history'. No parameters "
            "needed; the server identifies the user from their login session."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
        "handler": lambda args, cid: tool_get_customer_orders(cid),
    },

    "get_order_details": {
        "description": (
            "Get the line items of an order: product names, categories, "
            "quantities, unit prices, discounts, and line totals. Use this when "
            "the user asks what was in an order or wants an itemised breakdown. "
            "Only returns orders belonging to the logged-in user."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "integer",
                             "description": "The numeric order ID, e.g. 1001"},
            },
            "required": ["order_id"],
        },
        "handler": lambda args, cid: tool_get_order_details(int(args["order_id"]), cid),
    },

    "send_order_notification": {
        "description": (
            "Email the logged-in user's order summary to the email address "
            "registered on their own account. Use this only when the user asks "
            "to be emailed / notified or to have their orders sent to their "
            "mailbox. No parameters: the recipient is always the user's own "
            "registered email, resolved server-side from the login session, and "
            "is never taken from the request."
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "handler": lambda args, cid: tool_send_order_notification(cid),
    },

    # ---- LIVE tariff tools -------------------------------------------------
    "search_documents": {
        "description": (
            "RAG search over company policy/guidance documents (tariff policy, "
            "import compliance, HTS classification, landed cost). Returns the "
            "top matching text chunks with their source document, for answering "
            "explanatory questions (what is / why / how / rules / compliance). "
            "Cross-lingual: a Chinese query can match English documents."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string",
                          "description": "The question or topic to search for"},
                "k": {"type": "integer",
                      "description": "How many chunks to return (default 5)"},
            },
            "required": ["query"],
        },
        "handler": lambda args, cid: tool_search_documents(
            query=args.get("query"), k=args.get("k", 5)),
    },

    "search_hts_code": {
        "description": (
            "Semantic (vector) search for likely HTS codes from a product "
            "description, including across languages (e.g. a Chinese query "
            "matches English HTS lines). Returns the top candidate codes with "
            "similarity scores. An alternative to classifying the code directly."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string",
                            "description": "Product description to search for"},
                "k": {"type": "integer",
                      "description": "How many candidates to return (default 5)"},
            },
            "required": ["keyword"],
        },
        "handler": lambda args, cid: tool_search_hts_code(
            keyword=args.get("keyword"), k=args.get("k", 5)),
    },

    "get_tariff_rate": {
        "description": (
            "Look up the CURRENT US import tariff / duty rate for a product from "
            "the official USITC Harmonized Tariff Schedule, fetched live over the "
            "internet. Use this WHENEVER the user asks about tariffs, duty rates, "
            "import taxes, or the final/landed cost of an imported product. "
            "ALWAYS use this tool for tariff questions; never rely on your own "
            "training data, which may be outdated. Provide either a product "
            "keyword (e.g. 'lithium battery') OR a known HTS number (e.g. '8507'). "
            "Each result includes rate_type (free/ad_valorem/specific/compound) "
            "and ad_valorem_pct: only use ad_valorem_pct in calculate_landed_cost "
            "when rate_type is 'free' or 'ad_valorem'. For 'specific'/'compound' "
            "rates, explain that the duty is by weight/quantity, not a flat "
            "percentage. Also report additional_duties if present (e.g. Section 301)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword":    {"type": "string",
                               "description": "Product keyword to search the HTS"},
                "hts_number": {"type": "string",
                               "description": "Known HTS code (4/6/8/10 digits)"},
            },
            "required": [],
        },
        "handler": lambda args, cid: tool_get_tariff_rate(
            keyword=args.get("keyword"), hts_number=args.get("hts_number")
        ),
    },

    "list_hts_subheadings": {
        "description": (
            "List all 6-digit subheadings of a 4-digit US HTS heading (e.g. "
            "'9506'), with the official USITC description and general duty "
            "rate of each. Use it to check which subheading really fits a "
            "product before looking up its tariff."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "heading": {"type": "string",
                            "description": "A 4-digit HTS heading, e.g. '9506'"},
            },
            "required": ["heading"],
        },
        "handler": lambda args, cid: tool_list_hts_subheadings(heading=args.get("heading")),
    },

    "calculate_landed_cost": {
        "description": (
            "Calculate the estimated landed cost of an imported product, given "
            "its value, an ad valorem duty rate (as a percentage), and optional "
            "shipping and insurance. IMPORTANT: obtain duty_rate_pct from "
            "get_tariff_rate's ad_valorem_pct field first; do not guess it. Only "
            "valid when the duty is a percentage (rate_type 'free' or "
            "'ad_valorem'); do not use it for specific/compound (per-weight) "
            "duties. Returns a full cost breakdown."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_value_usd": {"type": "number",
                                      "description": "Goods value in USD"},
                "duty_rate_pct":     {"type": "number",
                                      "description": "Duty rate as a percent, e.g. 3.4"},
                "shipping_usd":      {"type": "number",
                                      "description": "Shipping cost in USD (optional)"},
                "insurance_usd":     {"type": "number",
                                      "description": "Insurance cost in USD (optional)"},
            },
            "required": ["product_value_usd", "duty_rate_pct"],
        },
        "handler": lambda args, cid: tool_calculate_landed_cost(
            product_value_usd=args["product_value_usd"],
            duty_rate_pct=args["duty_rate_pct"],
            shipping_usd=args.get("shipping_usd", 0.0),
            insurance_usd=args.get("insurance_usd", 0.0),
        ),
    },
}


# ---------------------------------------------------------------------------
# JSON-RPC helpers
# ---------------------------------------------------------------------------
def rpc_result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def rpc_error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


# ---------------------------------------------------------------------------
# Core message dispatcher
# ---------------------------------------------------------------------------
def handle_message(msg: dict, current_customer_id: int = 0):
    """
    Process one JSON-RPC message and return the response dict.
    Returns None for notification messages that require no reply.
    """
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params", {}) or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return rpc_result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities":    {"tools": {}},
            "serverInfo":      SERVER_INFO,
        })

    if method == "ping":
        return rpc_result(req_id, {})

    if method == "tools/list":
        tool_list = [
            {
                "name":        name,
                "description": meta["description"],
                "inputSchema": meta["inputSchema"],
            }
            for name, meta in TOOLS.items()
        ]
        return rpc_result(req_id, {"tools": tool_list})

    if method == "tools/call":
        name      = params.get("name")
        arguments = params.get("arguments", {}) or {}

        if name not in TOOLS:
            return rpc_error(req_id, -32602, f"Unknown tool: {name}")

        try:
            data = TOOLS[name]["handler"](arguments, current_customer_id)
            return rpc_result(req_id, {
                "content": [
                    {"type": "text",
                     "text": json.dumps(data, ensure_ascii=False, indent=2)}
                ],
                "isError": bool(isinstance(data, dict) and data.get("error")),
            })
        except Error as e:
            return rpc_result(req_id, {
                "content": [{"type": "text", "text": f"Database error: {e}"}],
                "isError": True,
            })
        except (KeyError, ValueError) as e:
            return rpc_error(req_id, -32602, f"Invalid arguments: {e}")

    return rpc_error(req_id, -32601, f"Unknown method: {method}")


# ---------------------------------------------------------------------------
# Flask route — single /mcp endpoint
# ---------------------------------------------------------------------------
@app.route("/mcp", methods=["POST"])
def mcp_endpoint():
    # Step 1: service-to-service auth
    if request.headers.get("X-API-Key") != API_KEY:
        return jsonify({"error": "Invalid or missing X-API-Key"}), 401

    # Step 2: parse JSON-RPC body
    try:
        body = request.get_json(force=True)
    except Exception:
        return jsonify(rpc_error(None, -32700, "JSON parse error")), 400

    method = body.get("method") if isinstance(body, dict) else None

    # Step 3: per-user auth (handshake / heartbeat exempt)
    current_customer_id = 0
    if method not in NO_AUTH_METHODS:
        user_token = request.headers.get("X-User-Token")
        if not user_token:
            return jsonify({"error": "Missing X-User-Token. Please log in first."}), 401
        try:
            user_info           = verify_token(user_token)
            current_customer_id = user_info["customer_id"]
        except ValueError as e:
            return jsonify({"error": str(e)}), 401

    # Step 4: dispatch (single or batch)
    if isinstance(body, list):
        responses = [r for r in
                     (handle_message(m, current_customer_id) for m in body)
                     if r is not None]
        result = responses
    else:
        result = handle_message(body, current_customer_id)

    if result is None:
        return Response(status=202)

    # Step 5: build response; attach session id on initialize
    resp = jsonify(result)
    if isinstance(body, dict) and body.get("method") == "initialize":
        sid = uuid.uuid4().hex
        _sessions.add(sid)
        resp.headers["Mcp-Session-Id"] = sid
    return resp


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "tools": list(TOOLS.keys())})


if __name__ == "__main__":
    print("MCP server starting -> http://localhost:8000/mcp")
    print("Available tools:", ", ".join(TOOLS.keys()))
    app.run(host="127.0.0.1", port=8000, debug=True)
