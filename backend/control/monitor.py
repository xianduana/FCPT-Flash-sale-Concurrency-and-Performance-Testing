"""One-second samples for the single-process local server."""
import asyncio
import math
import os
import threading
import time
from contextlib import asynccontextmanager, contextmanager, suppress

import psutil
from fastapi import Response
from prometheus_client import CollectorRegistry, Gauge, generate_latest

from backend.storage.database import connect

registry = CollectorRegistry()
fields = {
    "cpu": "API process CPU percent normalized by logical cores",
    "rss": "API RSS MiB",
    "host_cpu": "Host CPU percent",
    "memory": "Host memory percent",
    "db_sessions": "Other PostgreSQL sessions in fcpt",
    "db_waiting": "Other sessions waiting for locks in fcpt",
    "inflight": "Purchases in flight",
    "peak": "Peak simultaneous purchases since previous sample",
    "rps": "Completed purchase requests per second",
    "p95": "Server purchase latency P95 milliseconds",
    "p99": "Server purchase latency P99 milliseconds",
    "errors": "Purchase HTTP failures in sample",
    "sample_time": "Sample time in Unix seconds",
}
gauges = {k: Gauge("fcpt_" + k, v, registry=registry) for k, v in fields.items()}
lock = threading.Lock()
latest = {}
durations = []
inflight = peak = failures = 0


@contextmanager
def track_purchase():
    global inflight, peak, failures
    start = time.perf_counter()
    with lock:
        inflight += 1
        peak = max(peak, inflight)
    try:
        yield
    except Exception:
        with lock:
            failures += 1
        raise
    finally:
        with lock:
            inflight -= 1
            durations.append((time.perf_counter() - start) * 1000)


def collect(stop):
    global peak, failures, latest
    proc = psutil.Process()
    proc.cpu_percent()
    psutil.cpu_percent()
    db = None
    last = time.monotonic()
    try:
        while not stop.wait(max(0, 1 - (time.monotonic() - last))):
            row = dict(db_sessions=None, db_waiting=None)
            try:
                if db is None:
                    db = connect()
                    db.autocommit = True
                    db.execute("SET statement_timeout='500ms'")
                row = db.execute("""
                    SELECT count(*) AS db_sessions,
                        count(*) FILTER (WHERE wait_event_type='Lock') AS db_waiting
                    FROM pg_stat_activity
                    WHERE datname=current_database() AND pid<>pg_backend_pid()
                """).fetchone()
            except Exception:
                if db:
                    db.close()
                db = None
            now = time.monotonic()
            with lock:
                values = sorted(durations)
                durations.clear()
                row.update(inflight=inflight, peak=peak, errors=failures)
                peak, failures = inflight, 0
            row.update(cpu=round(proc.cpu_percent() / (os.cpu_count() or 1), 2),
                       rss=round(proc.memory_info().rss / 1048576, 1),
                       host_cpu=psutil.cpu_percent(), memory=psutil.virtual_memory().percent,
                       rps=round(len(values)/(now-last), 1), sample_time=time.time())
            last = now
            for q in (95, 99):
                row[f"p{q}"] = round(values[math.ceil(len(values)*q/100)-1], 1) if values else None
            for key, value in row.items():
                gauges[key].set(math.nan if value is None else value)
            latest = row
    finally:
        if db:
            db.close()


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(collect, stop))
    try:
        yield
    finally:
        stop.set()
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(worker, 6)


def metrics():
    return Response(generate_latest(registry), media_type="text/plain; version=0.0.4")
