"""Run from the project root: python -m tests.functional.concurrency"""
import argparse
import asyncio
import json
import os
import time
from getpass import getpass
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from tests.oracle.consistency import differences, snapshot

BASE = "http://127.0.0.1:8000/api/runs"


async def send(client, url, user, request_id):
    attempt = dict(user_id=user, request_id=request_id)
    started = time.perf_counter()
    try:
        response = await client.post(url, json=attempt)
        body, status = response.json(), response.status_code
    except (httpx.HTTPError, ValueError) as exc:
        body, status = {"error": str(exc)}, 0
    return dict(**attempt, attempt_id=str(uuid4()), status=status, body=body,
                elapsed_ms=round((time.perf_counter() - started) * 1000, 2))


async def compete(db, client, url, run_id, identities):
    # Hold this run's stock briefly to observe real server-side overlap.
    tasks = []
    participants = 0
    try:
        with db.transaction():
            db.execute("SELECT remaining FROM public.inventory WHERE run_id=%s FOR UPDATE",
                       (run_id,))
            tasks = [asyncio.create_task(send(client, url, *pair)) for pair in identities]
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                await asyncio.sleep(0.02)
                db.execute("SELECT pg_stat_clear_snapshot()")
                participants = db.execute("""
                    WITH RECURSIVE waiting(pid) AS (
                        SELECT pg_backend_pid()
                        UNION
                        SELECT a.pid FROM pg_stat_activity a JOIN waiting w
                        ON w.pid = ANY(pg_blocking_pids(a.pid))
                        WHERE a.datname=current_database()
                    )
                    SELECT count(*)-1 AS n FROM waiting
                """).fetchone()["n"]
                if participants >= 2:
                    break
    finally:
        attempts = await asyncio.gather(*tasks)
    return attempts, participants


async def run_case(db, client, case, stock, identities, expected):
    created = await client.post(BASE, json={"stock": stock, "scenario": case})
    if created.status_code == 409:
        raise SystemExit("已有活动场次，请先在页面结束或取消。")
    run_id = created.raise_for_status().json()["run_id"]
    url = f"{BASE}/{run_id}"
    folder = Path("artifacts") / run_id
    try:
        folder.mkdir(parents=True)
        (await client.post(url + "/start")).raise_for_status()
        if case == "F01":
            attempts = [await send(client, url + "/buy", *pair) for pair in identities]
            participants = None
        else:
            attempts, participants = await compete(db, client, url + "/buy", run_id, identities)
    finally:
        current = (await client.get(url)).raise_for_status().json()["status"]
        if current in ("READY", "RUNNING"):
            action = "cancel" if current == "READY" else "stop"
            (await client.post(f"{url}/{action}")).raise_for_status()

    state = snapshot(db, run_id)
    problems = differences(run_id, stock, expected, attempts, state)
    if case == "F01" and [a["body"].get("code") for a in attempts] != list(expected):
        problems.append("功能响应顺序不符")
    verdict = "FAIL" if problems else "PASS"
    if not problems and participants is not None and participants < 2:
        verdict = "INCONCLUSIVE"
    report = dict(case=case, run_id=run_id, stock=stock, expected=expected,
                  blocked_sessions=participants, verdict=verdict, problems=problems,
                  attempts=attempts, database=state)
    path = folder / "consistency.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(case, verdict, path, flush=True)
    return verdict == "PASS"


def scenarios(full):
    key = str(uuid4())
    yield "F01", 1, [("A", key), ("A", key), ("A", str(uuid4())), ("B", str(uuid4()))], {
        "CREATED": 1, "REPLAY": 1, "ALREADY_BOUGHT": 1, "SOLD_OUT": 1}
    yield "F01", 0, [("A", str(uuid4()))], {"SOLD_OUT": 1}
    for _ in range(20 if full else 1):
        yield "C01", 1, [(u, str(uuid4())) for u in "AB"], {"CREATED": 1, "SOLD_OUT": 1}
    if full:
        yield "C01", 100, [(str(i), str(uuid4())) for i in range(1000)], {
            "CREATED": 100, "SOLD_OUT": 900}
    yield "C02-same", 10, [("A", str(uuid4()))] * 50, {"CREATED": 1, "REPLAY": 49}
    yield "C02-distinct", 10, [("A", str(uuid4())) for _ in range(50)], {
        "CREATED": 1, "ALREADY_BOUGHT": 49}


async def main(full):
    password = os.getenv("FCPT_PASSWORD") or getpass("PostgreSQL password: ")
    with psycopg.connect(host="127.0.0.1", dbname="fcpt", port=5432,
                         user=os.getenv("FCPT_USER", "postgres"), password=password,
                         autocommit=True, row_factory=dict_row) as db:
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            results = [await run_case(db, client, *case) for case in scenarios(full)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args().full)))
