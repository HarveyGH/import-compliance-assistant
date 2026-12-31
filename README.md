# Import Compliance Assistant

[![tests](https://github.com/HarveyGH/import-compliance-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/HarveyGH/import-compliance-assistant/actions/workflows/tests.yml)

AI assistant for U.S. import compliance in e-commerce: local LLM + MCP tools + GraphRAG,
with a React/FastAPI web app, role-based access and per-customer data isolation.

**Public demo (replay mode): https://import-compliance-assistant.vercel.app**

## Who it is for

Small and mid-size cross-border sellers importing into the U.S., many of them sourcing from
China. They need quick, grounded answers to questions such as:

- Which HTS code does this product fall under, and what is the duty?
- What does a shipment land at once duty, freight and insurance are added?
- Which agency rules apply (FDA, FCC, CPSC), and what do Section 301 / 232 tariffs add?
- Where is my order, and what did I buy?

Answers come from tools and data, not from the model's memory: the official USITC tariff
schedule, the store's own order database, a set of compliance documents, and a knowledge graph
built from those documents.

## Architecture

```mermaid
flowchart LR
  B["Browser<br/>React + TypeScript"] -->|"/api (Vite proxy)"| A["FastAPI back end :8001<br/>JWT login, roles, permissions"]
  A -->|"SessionPool:<br/>one session per customer"| G["agent.py<br/>routing, memory, ask()"]
  G --> O["Ollama :11434<br/>Gemma 4"]
  G -->|"MCP, with the customer's token"| M["MCP server :8000"]
  M --> DB[("MySQL<br/>orders")]
  M --> H[("USITC HTS<br/>local snapshot + live API")]
  M --> D[("Documents<br/>vector search")]
  M --> N[("Neo4j Aura<br/>knowledge graph")]
```

| Part | Where | What it does |
|---|---|---|
| Agent | `agent.py` | Routes each question (orders, tariff, documents, graph), calls the tools, phrases the answer; per-customer sessions with memory and follow-up questions |
| HTS classification | `agent.py`, `mcp_server.py` | The model proposes headings, the tool lists the real subheadings, the model picks one by description only (codes hidden): first the heading group, then the line, so every code returned exists in the schedule |
| MCP server | `mcp_server.py`, `auth.py` | Tools for orders, tariffs, document search and the graph; each call carries a signed customer token, so a customer can only ever reach their own data |
| GraphRAG | `graph_search.py`, `graph_generate.py`, `graphrag/` | Knowledge graph built from the compliance documents (Neo4j Aura), queried with guarded Cypher |
| Web back end | `api/` | FastAPI: login, roles (customer / developer), live questions, evaluation data |
| Web front end | `web/` | React 19 + TypeScript + Vite: live chat, replay of recorded answers, evaluation dashboard. See [web/README.md](web/README.md) |
| Evaluation | `benchmark/` | Question sets, a runner for the live system, and LLM-judged scoring (DeepEval) |

The store database is a **synthetic test database** (`ecommerce_mysql_package/`): no real
customers.

## Running it locally (Windows)

Requirements: Python 3.12+ (developed on 3.14), Node.js 20+, MySQL 8, [Ollama](https://ollama.com),
and optionally a Neo4j Aura instance for the graph questions.

```bat
:: 1. Python and front-end packages
pip install -r requirements.txt
cd web && npm install && cd ..

:: 2. Settings: copy the template and fill in your own values (MySQL password etc.)
copy .env.example .env
notepad .env

:: 3. Database: load the synthetic store, then index the compliance documents
mysql -u root -p < ecommerce_mysql_package\01_create_schema.sql
::    (then 02_seed_products.sql and 04_customers_orders.sql the same way)
mysql -u root -p ecommerce_ai_test < create_doc_chunks.sql
python build_docs_index.py

:: 4. The local model
ollama pull gemma4:e4b
ollama create gemma4-fast -f gemma4-fast.Modelfile

:: 5. Optional: local copy of the tariff schedule (see update_hts_snapshot.py);
::    without it the live USITC API is used

:: 6. Start everything and open the browser
start_all.bat
```

`stop_all.bat` closes the servers again. Customer logins get a password with
`python -m api.set_password <email>`; the developer password is `WEB_DEV_PASSWORD` in `.env`.

## Tests

Every push runs the offline tests on GitHub Actions ([workflow](.github/workflows/tests.yml)): the back end,
the agent (sessions, classification, routing, memory, graph guard) and the front end (lint, tests, build).
They need no model, database or MCP server. Locally:

```bat
python -m pytest api -q          :: web back end
python test_agent_session.py     :: sessions, traces, follow-ups, concurrency
python test_hts_classify.py      :: grounded HTS classification
python test_routing.py           :: question routing
cd web && npm test -- --run      :: front end
```

## Results

- HTS classification on a 36-product check set (12 products x 3 runs): 13/36 correct with
  the model alone, 26/36 with the grounded method above. Picking the line in two steps (heading
  group first, then the line) took a later re-measurement from 24/36 to 27/36; every run in
  which the right heading was proposed now ends on the right line. Measured with
  `benchmark/tools/check_classify.py` and `check_pick.py` (40 products, the pick step alone).
- Tried and not adopted: a semantic search over all 5,756 official subheading descriptions as
  a second source of candidate headings. Four embedding models were compared
  (`benchmark/tools/check_heading_retrieval.py`); none found the missing headings reliably,
  and end to end it changed nothing (24/36 both ways).
- Answers follow the question's language: an English question gets an English answer and
  English source labels, even when the document it relies on is in Chinese.
- Answer accuracy on held-out questions, LLM-judged: raised from 35% to 84% by fixes found
  through evaluation (routing, retrieval, graph templates, per-customer isolation).

## License

Copyright (c) 2026 Harvey Chen. All rights reserved.

This repository is shared for portfolio review. No permission is granted to copy, modify or
redistribute the code.
