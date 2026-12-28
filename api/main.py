"""
api/main.py
-------------------------------------------------------------------
The web back end for the Import Compliance Assistant.

  GET  /api/health          is the back end running?
  POST /api/login/customer  log in with a customer's email and web password
  POST /api/login/developer log in with the developer password
  GET  /api/me              who am I? (needs "Authorization: Bearer <token>")
  GET  /api/cases           the questions this user may see (customers: no trace)
  GET  /api/eval            all evaluation data (developer only)
  GET  /api/customers       customers to "ask as" (developer only)
  POST /api/ask             ask the real system a question (live mode)
  POST /api/ask/stream      the same, with the answer's words sent as they are written (SSE)

Run from the project root:
    python -m uvicorn api.main:app --reload --port 8001
Interactive docs: http://127.0.0.1:8001/docs
"""

import asyncio
import hmac
import json
import time
from datetime import datetime, timezone

import mysql.connector
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import db, evaldata, live
from .config import DEVELOPER_PASSWORD, USING_DEFAULT_SECRETS
from .passwords import DUMMY_HASH, verify_password
from .security import User, create_token, get_current_user, require_developer

app = FastAPI(title="Import Compliance Assistant API", version="0.6.0")

if USING_DEFAULT_SECRETS:
    print("[api] Using the development JWT secret / developer password. Fine for this computer only.")


# ---------- Request and response shapes (FastAPI checks them for us) ----------
class CustomerLogin(BaseModel):
    email: str
    password: str


class DeveloperLogin(BaseModel):
    password: str


class LoginResult(BaseModel):
    token: str
    user: User


class AskRequest(BaseModel):
    # Field() makes FastAPI answer 422 for an empty or very long question.
    question: str = Field(min_length=1, max_length=1000)
    customerId: int | None = None  # developer only: which customer to ask as


class AskResult(BaseModel):
    answer: str
    # The rest is for the developer only; a customer gets None in all of them.
    label: str | None = None  # "Assistant", or "Assistant (LLM error: ...)"
    trace: dict | None = None  # route, tool calls and results, refusal (turn_trace.py)
    askedAs: int | None = None
    seconds: float | None = None


# ---------- Endpoints ----------
@app.get("/api/health")
def health() -> dict:
    """Answer quickly so callers know the back end is up."""
    return {
        "status": "ok",
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


@app.post("/api/login/customer")
def login_customer(body: CustomerLogin) -> LoginResult:
    """
    The email must belong to a customer who has a web password (see api/set_password.py),
    and the password must match the stored bcrypt hash.
    """
    email = body.email.strip()
    try:
        row = db.find_login(email)
    except mysql.connector.Error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database not reachable. Is MySQL running?")

    # Always run one bcrypt check, even for an unknown email or a customer without a
    # password, so every failure takes the same time and gives the same message.
    # Saying "no such email" would tell an attacker which emails are customers.
    stored_hash = row["password_hash"] if row and row["password_hash"] else DUMMY_HASH
    password_ok = verify_password(body.password, stored_hash)
    if row is None or row["password_hash"] is None or not password_ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")

    user = User(role="customer", customerId=row["customer_id"], name=row["first_name"])
    return LoginResult(token=create_token(user), user=user)


@app.post("/api/login/developer")
def login_developer(body: DeveloperLogin) -> LoginResult:
    """The developer password lives only here, on the server."""
    # compare_digest takes the same time whether the first or the last letter is wrong,
    # so the answer time gives away nothing about the password.
    if not hmac.compare_digest(body.password.encode(), DEVELOPER_PASSWORD.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong developer password.")

    user = User(role="developer", name="Developer")
    return LoginResult(token=create_token(user), user=user)


@app.get("/api/me")
def me(user: User = Depends(get_current_user)) -> User:
    """Return the user inside the token. Without a valid token this never runs (401)."""
    return user


def _load_eval() -> dict:
    """Read the exported evaluation data, or answer 503 if there is none yet."""
    try:
        return evaldata.load()
    except FileNotFoundError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "No evaluation data yet. Run: python benchmark/deepeval/export_web_data.py",
        )


@app.get("/api/cases")
def cases(user: User = Depends(get_current_user)) -> dict:
    """
    The questions for the chat page, filtered on the server:
    a customer never receives another customer's questions, and receives
    no execution trace, expected answer or scores at all.
    """
    data = _load_eval()
    visible = evaldata.visible_cases(data["cases"], user)
    if user.role != "developer":
        visible = [evaldata.for_customer(c) for c in visible]
    return {"judge": data["judge"], "public": data["public"], "cases": visible}


@app.get("/api/eval")
def eval_data(user: User = Depends(require_developer)) -> dict:
    """Everything, for the evaluation dashboard and detail pages. Developer only (else 403)."""
    return _load_eval()


@app.get("/api/customers")
def customers(user: User = Depends(require_developer)) -> list[dict]:
    """Every customer's id and name, for the developer's "ask as" menu."""
    try:
        rows = db.list_customers()
    except mysql.connector.Error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database not reachable. Is MySQL running?")
    return [
        {"customerId": r["customer_id"], "name": f"{r['first_name']} {r['last_name']}"} for r in rows
    ]


SYSTEM_DOWN = "The question-answering system is not running. Start Ollama and the MCP server (start_all.bat)."
DATABASE_DOWN = "Database not reachable. Is MySQL running?"


def _ask_as_whom(body: AskRequest, user: User) -> int:
    """
    Whose data the answer may use is decided by the token, never by the request:
    a customer always asks as themselves, even if they send another customerId.
    The developer must pick a customer, because the MCP server only answers
    for a customer.
    """
    if user.role == "developer":
        if body.customerId is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a customer to ask as.")
        return body.customerId
    return user.customerId


def _result(reply, user: User, customer_id: int, started: float) -> AskResult:
    """Only the developer receives the label (error details), the trace and the timing."""
    if user.role != "developer":
        return AskResult(answer=reply.text)
    return AskResult(
        answer=reply.text,
        label=reply.label,
        # Tool results can hold objects JSON does not know; default=str turns them into text.
        trace=json.loads(json.dumps(reply.trace, ensure_ascii=False, default=str)),
        askedAs=customer_id,
        seconds=round(time.perf_counter() - started, 1),
    )


@app.post("/api/ask")
async def ask(body: AskRequest, user: User = Depends(get_current_user)) -> AskResult:
    """Ask the real system (agent.py through MCP and the local model); one answer at the end."""
    customer_id = _ask_as_whom(body, user)
    started = time.perf_counter()
    try:
        reply = await live.ask_as(customer_id, body.question.strip())
    except live.CustomerNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No customer {customer_id}.")
    except live.SystemUnavailable as e:
        print(f"[api] live system unavailable: {e}")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, SYSTEM_DOWN)
    except mysql.connector.Error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DATABASE_DOWN)
    return _result(reply, user, customer_id, started)


def _sse(event: str, data: dict) -> str:
    """One Server-Sent Event: a name, one line of JSON, and a blank line to end it."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/ask/stream")
async def ask_stream(body: AskRequest, user: User = Depends(get_current_user)) -> StreamingResponse:
    """
    Like /api/ask, but the answer arrives while the model writes it, as
    Server-Sent Events (text/event-stream):

      event: token  data: {"text": "..."}        some more words of the answer
      event: done   data: {same as /api/ask}     the whole answer (+ trace for the developer)
      event: error  data: {"status": 503, "detail": "..."}

    Login, the 422 / 400 checks and "who may ask as whom" happen before the
    stream starts, so those still come back as ordinary HTTP errors. Problems
    found later (no such customer, system down) arrive as an error event,
    because the 200 status has already been sent by then.
    """
    customer_id = _ask_as_whom(body, user)
    question = body.question.strip()
    queue: asyncio.Queue = asyncio.Queue()

    async def answer() -> None:
        # Runs as its own task; the model's words are put in the queue as they come.
        started = time.perf_counter()
        try:
            reply = await live.ask_as(customer_id, question, on_token=lambda text: queue.put_nowait(("token", {"text": text})))
            queue.put_nowait(("done", _result(reply, user, customer_id, started).model_dump()))
        except live.CustomerNotFound:
            queue.put_nowait(("error", {"status": 404, "detail": f"No customer {customer_id}."}))
        except live.SystemUnavailable as e:
            print(f"[api] live system unavailable: {e}")
            queue.put_nowait(("error", {"status": 503, "detail": SYSTEM_DOWN}))
        except mysql.connector.Error:
            queue.put_nowait(("error", {"status": 503, "detail": DATABASE_DOWN}))
        except Exception as e:  # never leave the browser waiting for an event that will not come
            print(f"[api] stream failed: {e!r}")
            queue.put_nowait(("error", {"status": 500, "detail": "Something went wrong. Please try again."}))
        finally:
            queue.put_nowait(None)  # end of the stream

    async def events():
        # Keep a reference: if the browser goes away, the answer still finishes
        # (it holds the session lock, and its memory step should run).
        task = asyncio.create_task(answer())
        while (item := await queue.get()) is not None:
            kind, data = item
            yield _sse(kind, data)
        await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},  # no caching or buffering on the way
    )
