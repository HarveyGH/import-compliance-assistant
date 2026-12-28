#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_exp3.py -- put every benchmark question through the real program.

    python benchmark/tools/run_exp3.py --mode live      # experiment 3  (gemma)
    python benchmark/tools/run_exp3.py --mode replay    # experiment 3b (Claude, offline)

Each question runs in a FRESH agent.py process, logged in as the question's
customer (customer 1 by default), with that customer's memory profile cleared
first. Questions must not leak into each other through session memory
(subject_memory, last_tariff) or long-term memory, or the score would depend
on question order.

The MCP server is started by this script through bench_launch.py so it uses
the same model mode. Close any MCP server window you already have open
(port 8000 must be free).

Replay mode is iterative. Pass 1 records the first unseen model prompt of
each question into runs/exp3b/pending/; Claude Code writes the responses;
run again and each question advances to its next prompt, until none is
pending. Questions whose model calls are all answered are final.

Output: runs/<exp>/answers.jsonl, one line per question:
  {"id", "answer", "markers", "route_offline", "customer_id", "pending", "seconds", "raw"}
"""

import os
import re
import sys
import json
import time
import socket
import argparse
import pathlib
import subprocess
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
BENCH = HERE.parent
ROOT = BENCH.parent
LAUNCH = HERE / "bench_launch.py"


def port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for(port, seconds):
    for _ in range(seconds):
        if port_open(port):
            return True
        time.sleep(1)
    return False


def load_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def parse(stdout):
    """Split the agent transcript into (answer, markers)."""
    body = stdout.split("Ready.", 1)[-1]
    head, _, tail = body.partition("Assistant")
    markers = re.findall(r"\[([^\]\n]{2,200})\]", head)
    # Drop memory bookkeeping; keep routing / tool markers.
    markers = [m for m in markers if not m.startswith(("记忆", "memory"))]
    answer = tail.lstrip(" :")
    answer = re.split(r"\n\s*(?:\[记忆|\[memory|You:)", answer)[0].strip()
    if answer.startswith("(raw"):
        answer = answer.split(":", 1)[-1].strip()
    return answer, markers


def offline_routes(questions):
    """route() is deterministic and importable: record where each question
    is SENT, independently of how it is answered."""
    try:
        sys.path.insert(0, str(ROOT))
        import agent
        out = {}
        for q in questions:
            try:
                tool, args = agent.route(q["question"])
                out[q["id"]] = {"tool": tool, "args": args}
            except Exception as e:
                out[q["id"]] = {"tool": None, "error": str(e)[:120]}
        return out
    except Exception as e:
        print(f"(offline routing unavailable: {e})")
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["live", "replay"], required=True)
    ap.add_argument("--questions", default=str(BENCH / "questions" / "questions_exp3.jsonl"))
    ap.add_argument("--only", help="comma-separated ids to (re)run")
    ap.add_argument("--redo", action="store_true", help="re-run questions already answered")
    # Added 2026-11-10 for re-runs after the routing / template changes: a
    # re-run must not overwrite runs/exp3, which the evaluation report and
    # results/judgments.jsonl were built from.
    ap.add_argument("--run-name",
                    help="output folder under runs/ (default exp3 / exp3b)")
    ap.add_argument("--split", choices=["dev", "test"],
                    help="only this split; ids come from gold/questions_master.jsonl "
                         "(the question file itself is blind)")
    args = ap.parse_args()

    run_dir = BENCH / "runs" / (args.run_name or ("exp3" if args.mode == "live" else "exp3b"))
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / "answers.jsonl"
    flag = run_dir / "pending_flag"

    questions = load_jsonl(pathlib.Path(args.questions))
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    if args.split:
        split_ids = {g["id"] for g in load_jsonl(BENCH / "gold" / "questions_master.jsonl")
                     if g.get("split") == args.split}
        questions = [q for q in questions if q["id"] in split_ids]
    print(f"output: {run_dir}  ({len(questions)} question(s) selected)")
    done = {r["id"]: r for r in load_jsonl(out_path)}

    emails = json.loads((BENCH / "data" / "customer_purchases.json")
                        .read_text(encoding="utf-8"))["customers"]

    if port_open(8000):
        sys.exit("Port 8000 is in use. Close the existing MCP Server window first.")
    if args.mode == "live":
        try:
            urllib.request.urlopen("http://127.0.0.1:11434", timeout=3)
        except Exception:
            sys.exit("Ollama is not running. Start `ollama serve` first.")

    if args.mode == "replay":
        # Every unfinished question is re-run and re-records its prompt, so
        # whatever is still in pending/ from an earlier run is stale.
        for stale in (run_dir / "pending").glob("*.json"):
            stale.unlink()

    env = dict(os.environ, BENCH_LLM=args.mode, BENCH_DIR=str(run_dir),
               PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    print("routing questions offline ...")
    routes = offline_routes(questions)

    print("starting MCP server ...")
    server_log = open(run_dir / "mcp_server.log", "a", encoding="utf-8")
    server = subprocess.Popen([sys.executable, str(LAUNCH), "mcp_server.py"],
                              cwd=ROOT, env=env, stdout=server_log, stderr=subprocess.STDOUT)
    try:
        if not wait_for(8000, 120):
            sys.exit("MCP server did not start; see mcp_server.log")

        sys.path.insert(0, str(ROOT))
        import memory

        todo = [q for q in questions
                if args.redo or q["id"] not in done or done[q["id"]].get("pending")]
        print(f"{len(todo)} question(s) to run, {len(questions) - len(todo)} already final\n")

        for i, q in enumerate(todo, 1):
            cid = int(q.get("customer_id") or 1)
            email = emails[str(cid)]
            try:
                memory.clear_profile(cid)
            except Exception:
                pass
            if flag.exists():
                flag.unlink()

            started = time.time()
            try:
                proc = subprocess.run(
                    [sys.executable, str(LAUNCH), "agent.py"],
                    input=f"{email}\n{q['question']}\nexit\n",
                    capture_output=True, text=True, encoding="utf-8",
                    cwd=ROOT, env=env,
                    timeout=900 if args.mode == "live" else 300)
                raw = proc.stdout + ("\n[stderr]\n" + proc.stderr[-2000:] if proc.returncode else "")
            except subprocess.TimeoutExpired as e:
                raw = f"[timeout]\n{e.stdout or ''}"
            secs = round(time.time() - started, 1)

            answer, markers = parse(raw)
            pending = flag.exists()
            done[q["id"]] = {"id": q["id"], "answer": answer, "markers": markers,
                             "route_offline": routes.get(q["id"]),
                             "customer_id": cid, "pending": pending,
                             "seconds": secs, "raw": raw[-6000:]}
            with out_path.open("w", encoding="utf-8") as f:
                for r in sorted(done.values(), key=lambda r: r["id"]):
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            state = "PENDING" if pending else "ok"
            print(f"[{i}/{len(todo)}] {q['id']} {state:7} {secs:6}s  {', '.join(markers)[:80]}")
    finally:
        server.terminate()
        server_log.close()

    # Pending prompts that now have a response are finished business.
    pend = run_dir / "pending"
    resp = run_dir / "responses"
    if pend.exists():
        for p in pend.glob("*.json"):
            if (resp / f"{p.stem}.txt").exists():
                p.unlink()
    left = len(list(pend.glob("*.json"))) if pend.exists() else 0
    final = sum(1 for r in done.values() if not r.get("pending"))
    print(f"\nfinal answers: {final}/{len(done)}   prompts waiting for a response: {left}")


if __name__ == "__main__":
    main()
