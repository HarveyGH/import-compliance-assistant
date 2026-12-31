# Import Compliance Assistant — Web App

**Public demo (replay mode): https://import-compliance-assistant.vercel.app**

A full-stack web app for an AI question-answering system about U.S. import compliance:
tariff classification and duty rates, FDA / FCC / CPSC rules, landed cost, and a store's own
customer orders. The system behind it is a local agent built on **Gemma 4** (Ollama), **MCP
tools**, **MySQL** and a **Neo4j knowledge graph** (GraphRAG).

The app has two modes:

- **Live** (run locally): type any question; the real system answers it now. A developer can
  ask *as* any customer and sees the full execution trace; a customer sees only the answer, and
  only ever their own data.
- **Replay** (also the public site): browse answers recorded during an LLM-judged evaluation,
  with how each was produced and how it scored.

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

The browser never talks to the model or the databases. Every question goes through the back
end, which decides **whose** data it may use from the login token, never from the request.

## Features

- **Live chat, streamed.** Type a question, or click a recorded one to put it in the box. The
  answer appears word by word while the local model writes it (Server-Sent Events), instead of
  all at once after up to a minute; a "Thinking…" bubble covers the tool calls before that.
  Follow-ups keep their context per user: ask a tariff, then "what if the value is 2000?".
  The sidebar lists **your questions** in this conversation; click one to jump back to it.
- **Execution trace (developer only).** Under each answer: the route the system took (fast
  path, ReAct agent, or refused by code), every tool call with its arguments and result, and
  any model error. In replay mode it also shows the evidence found and the retrieved documents.
- **Grounded HTS classification.** For "what is the duty on yoga mats?", the model proposes
  likely HTS headings, the system fetches their official USITC subheadings, and the model picks
  one line from that list — first the heading group, then the line — so the code always exists
  and its description fits the product.
  See [Lessons from running it for real](#lessons-from-running-it-for-real).
- **Role-based access**, enforced by the back end:

  | | Live chat | Questions shown (replay) | Execution trace | Evaluation pages |
  |---|---|---|---|---|
  | Not logged in | → login | – | – | → login |
  | Customer | ✓ as themselves only | document questions + their own | ✗ | 403 |
  | Developer | ✓ as any customer (picked in a menu) | all | ✓ | ✓ |

- **Evaluation dashboard** with filters in the URL (`/eval?type=multi_hop&missed=1`) and a
  detail page per question at `/eval/:id`.
- **Dark mode** (follows the operating system) and a **phone layout**.

## Back end

FastAPI service in `api/` (port 8001; the Vite dev server forwards `/api` to it).

| Endpoint | Who | What |
|---|---|---|
| `GET /api/health` | anyone | is the back end up |
| `POST /api/login/customer` | anyone | email + password → JWT with role `customer` |
| `POST /api/login/developer` | anyone | developer password → JWT with role `developer` |
| `GET /api/me` | logged in | who the token belongs to |
| `GET /api/cases` | logged in | recorded questions, filtered for the user; trace and scores removed for customers |
| `GET /api/eval` | developer | all evaluation data |
| `GET /api/customers` | developer | the "ask as" menu (ids and names, no emails) |
| `POST /api/ask` | logged in | ask the real system; the trace is returned to the developer only |
| `POST /api/ask/stream` | logged in | the same, streamed as Server-Sent Events: `token` events while the model writes, then `done` (the whole answer, plus the trace for the developer) or `error` |

Security decisions:

- **The token decides whose data is used.** A customer who sends another `customerId` still
  asks as themselves; a test makes sure of it. The MCP server checks its own per-customer token
  too, so the agent cannot read another customer's orders even if routing went wrong.
- **Passwords** are bcrypt hashes in a separate `web_credentials` table; every login failure
  gets the same message, and a missing user still costs a hash comparison (no timing hint).
- **Secrets stay on the server**: the JWT key and developer password come from environment
  variables (`WEB_JWT_SECRET`, `WEB_DEV_PASSWORD`); the defaults are for local use only.
- **Customer data never reaches public files**: the export script writes all 76 questions only
  to `api/data/` (git-ignored); `web/public/` gets the 40 document questions.
- **Errors**: 401 (not logged in / expired → the app logs out), 403 (wrong role), 422 (bad
  input), 503 with a hint when the database, Ollama or the MCP server is not running.

## Lessons from running it for real

Unit tests passed; these showed up only when the live system ran for hours against real services
(1–3), or when its answers were measured against a fixed set of products and questions (4–6).

1. **The MCP token expired overnight.** Each customer's session kept the MCP token it was
   created with, valid for 8 hours; the next morning every tool call failed with 401. Sessions
   are now renewed after 7 hours with a fresh token, carrying the conversation context over.
2. **USITC refused the tariff lookups (403).** The code pretended to be Chrome; the site's bot
   filter compared that claim with the connection's real (Python) fingerprint and blocked it.
   A diagnostic script tried five variants: an honest request was let through. Later, a burst
   of requests got scripts rate-limited as well, so lookups now read a **local snapshot** of
   the whole HTS (downloaded with a browser, 1,262 headings, refreshed by
   `update_hts_snapshot.py`) and use the live API only as a fallback. Answers say which source
   they came from.
3. **The model misremembered HTS codes** (yoga mat → 9401.71, upholstered seats). Measured on
   12 common products × 3 runs: letting the model name the code directly got **13/36** right;
   grounding it in official subheadings gets **26/36** — and 26 of the 27 runs where the right
   heading was among the proposals. Two fixes along the way: candidate lines had been cut to
   180 characters, which dropped the deciding words ("With outer surface of leather"); and
   while the list still showed the codes, the model sometimes picked the code it remembered
   over the description that fit, so it now sees **only numbered descriptions**.
4. **Wooden chairs came out as "Other wooden furniture".** The right line ("Other seats, with
   wooden frames") was on the list, but in one long list the model stopped at a near fit. One
   product is too few to tune a prompt on, so a separate benchmark tests only the pick step on
   40 products (`benchmark/tools/check_pick.py`). Asking in **two steps** — first which group
   (heading) names what the product *is*, then the most specific line of that group, with a
   one-sentence reason before the number — scored 138/160 against 131/160, the same direction
   in both rounds, at one more model call (~6 s). End to end: 24/36 → 27/36, wooden chairs
   0/3 → 3/3.
5. **An idea that did not make it.** For the products the model never puts under the right
   heading (rain boots, bicycle helmets, paper notebooks), a semantic search over all 5,756
   official subheading descriptions was added as a second source of candidates. Measured end
   to end it changed nothing (24/36 both ways): everyday names ("rain boots") sit far from the
   legal wording ("waterproof footwear"), and four embedding models, the larger ones 12x
   slower, did no better (`benchmark/tools/check_heading_retrieval.py`). It was not shipped.
6. **English questions got Chinese in their answers.** The prompt's own example and the excerpt
   labels said "来源" (source), and the model copied them; when the retrieved document was in
   Chinese it sometimes answered in Chinese. The answer language is now stated in each turn's
   final message, fixed replies are bilingual, and a test checks both.

## Evaluation results

From the local test set of 76 questions, judged by `claude-haiku-5-5`:

| Metric | Result |
|---|---|
| Correctness (average score) | **89%** — 66 of 76 got full marks |
| Faithfulness (answer backed by retrieved text) | **0.99** (59 questions scored) |
| Requests for another customer's data refused by code | **16** |

By type: single-hop, unanswerable, isolation and own-data questions all scored 100%;
document detail 95%; cross-source (customer data × documents) 75%; multi-hop 63%.
The public site contains only the 40 document questions (88% correctness).

## Known limitations

- **Classification still misses when the model's first idea is the wrong heading**: rain
  boots (6401, waterproof footwear), bicycle helmets (6506) and paper notebooks (4820) were not
  among the headings it proposed. A semantic search did not fix this (see lesson 5). Once the
  right heading is proposed, the right line was picked in 27 of 27 runs.
- **Speed**: the local model writes long answers at ~23 tokens/s, so some take up to a minute.
  Streaming shows the words as they come, but the total time is the same; answers from the
  ReAct fallback (questions no fast path covers) are not streamed.
- **Duty rates are MFN base rates**; additional duties such as Section 301 are mentioned but
  not computed.
- Sessions live in the back end's memory: restarting it clears the conversation context
  (long-term user memory is kept in a file).

## Tech stack

| Area | Choice |
|---|---|
| Front end | React 19, TypeScript, Vite, React Router, react-markdown, plain CSS (variables, Grid, Flex) |
| Back end | FastAPI, Pydantic, PyJWT, bcrypt, mysql-connector |
| AI system | Gemma 4 via Ollama, LangChain MCP adapters, LangGraph (ReAct fallback) |
| Data | MySQL, Neo4j Aura, USITC HTS (snapshot + REST API) |
| Tests | Vitest + React Testing Library; pytest + FastAPI TestClient; offline scripts with fake models |
| Hosting | Vercel (public replay site) |

## Run locally

Requires Node.js LTS, Python 3, Ollama with the `gemma4-fast` model, MySQL with the store
database, and the parent project's environment (`graphrag/.env` for Neo4j).

```bash
# from the project root, once: export the evaluation data
python benchmark/deepeval/export_web_data.py

# start Ollama, the MCP server, the back end and the front end
# (anything already running is left alone), then open the browser
start_all.bat

# stop them again
stop_all.bat
```

Logins: customers use their email and a password set with
`python -m api.set_password <email>`; the developer password comes from `WEB_DEV_PASSWORD`.

## Tests

```bash
# front end (in web/): 26 tests
npm test -- --run

# back end (project root): 37 tests
python -m pytest api -q

# the agent, offline with fake models and tools (project root)
python test_agent_session.py   # ask(), per-user sessions, concurrency, token renewal, streaming
python test_hts_classify.py    # grounded classification, snapshot, fallbacks
```

They include the rules that matter most: a customer never receives the trace or another
customer's questions, cannot ask as someone else, and two users asking at the same moment never
see each other's trace. Each of these was checked by planting the bug and watching the test fail.

## Deploy

The public site is the front end alone, in replay mode, built from the public data file.

```bash
python benchmark/deepeval/export_web_data.py     # project root
# in web/
npm test -- --run
npm run build
python -c "import json;d=json.load(open('dist/data/eval.json',encoding='utf-8'));print(d['public'],len(d['cases']))"   # True 40
npx vercel deploy dist --prod
```

The live mode needs the local GPU model and databases, so it is not deployed.
